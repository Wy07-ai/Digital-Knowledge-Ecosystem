"""Forum: daftar thread, buat thread, detail + balasan bersarang, tandai solusi, Thread Saya, pengaturan.

Use case (Blueprint 4.x): UC-FR-01 melihat daftar thread, UC-FR-02 membuat thread (Member), UC-FR-03 melihat
detail thread, UC-FR-04 membalas (Member), UC-FR-05 menandai solusi (pemilik thread).

Aturan penting:
  * Judul, nama, dan metadata buatan pengguna dicetak lewat autoescape Jinja. Isi kaya dibersihkan dengan sanitizer
    allowlist dan dirender ulang lewat content_html(); template tidak memakai |safe. JavaScript forum.js memasang
    teks hanya lewat textContent.
  * Hak ubah/hapus balasan hanya milik penulisnya (403 untuk orang lain, termasuk pemilik thread dan admin).
    Menandai solusi hanya milik pemilik thread. Pemeriksaan dilakukan di server pada setiap rute POST, bukan
    hanya dengan menyembunyikan tombol.
  * Setiap POST memeriksa token CSRF. Semua SQL memakai parameter (?). Satu aksi = satu transaksi.
  * Balasan bersarang disimpan lewat posts.parent_post_id (tanpa batas kedalaman di database), tetapi
    DITAMPILKAN maksimal 3 tingkat (logic.MAX_DISPLAY_LEVEL).
  * Menghapus balasan yang punya anak: anak dinaikkan ke induk balasan itu, jadi jawaban orang lain tidak ikut hilang.
   * Balasan membuat notifikasi untuk penulis thread bila ia mengizinkannya (module_settings forum/notify_reply;
     belum diatur = diizinkan) dan penulis balasan bukan penulis thread sendiri.
   * @nama di balasan memberi tahu pengguna yang cocok (nama lengkap, atau nama depan yang unik). Nama yang
     tidak ada diabaikan. Penulis balasan tidak diberi tahu atas sebutan dirinya sendiri. Pengaturan
     notify_reply tidak mematikan sebutan.
  * Views bertambah satu per sesi peramban untuk tiap thread (COUNT_ONCE_PER_SESSION).
"""
import hmac
import re
import sqlite3

from flask import abort, current_app, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import RequestEntityTooLarge

from ..db import get_db
from ..editor import media
from ..editor.sanitizer import ContentTooLarge, FONT_CHOICES, SIZE_CHOICES, sanitize_html, to_text
from ..messages import MSG_API_LOGIN_REQUIRED, MSG_DATA_INVALID, MSG_JSON_REQUIRED, MSG_REQUEST_REJECTED
from ..search import related_for
from ..pagination import build_pager
from ..module_settings import get_setting, set_setting
from ..messages import MSG_CHANGE_FAILED, MSG_REACTION_OFF, MSG_REACTION_ON
from ..utils import CSRF_SESSION_KEY, MSG_CSRF, csrf_valid, log_activity, login_required, notify, now_iso
from . import bp
from . import logic as lg

MODULE_KEY = "forum"
PER_PAGE = 8
MY_PER_PAGE = 10

COUNT_ONCE_PER_SESSION = True
VIEWED_KEY = "dke_fm_viewed"
VIEWED_MAX = 100
NEW_POST_KEY = "dke_fm_new_post"   # id balasan yang baru dikirim: dianimasikan slide-up sekali di halaman berikutnya

MAX_BODY_HTML = 200_000
UPLOAD_MULTIPART_SLACK = 64 * 1024
_HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")


LIMITS = {
    "title_min": lg.TITLE_MIN, "title_max": lg.TITLE_MAX,
    "thread_min": lg.THREAD_BODY_MIN, "thread_max": lg.THREAD_BODY_MAX,
    "post_min": lg.POST_MIN, "post_max": lg.POST_MAX,
}
# --------------------------------------------------------------------------
# Pembantu data
# --------------------------------------------------------------------------
def get_categories(db):
    return db.execute(
        "SELECT id, name, slug FROM categories WHERE module_key = ? ORDER BY name COLLATE NOCASE", (MODULE_KEY,)
    ).fetchall()


def _thread_select(extra=""):
    """SELECT thread + kategori + penulis + jumlah balasan. Isi fungsi ini hanya konstanta kode."""
    return f"""
    SELECT t.id, t.title, t.is_solved, t.accepted_post_id, t.views, t.created_at, t.updated_at, t.user_id,
           t.moderation_status, t.moderation_reason{extra},
           c.name AS category_name, c.slug AS category_slug, u.full_name AS author_name,
           (SELECT COUNT(*) FROM posts p WHERE p.thread_id = t.id
             AND p.moderation_status = 'visible') AS reply_count
      FROM threads t
      LEFT JOIN categories c ON c.id = t.category_id
      JOIN users u ON u.id = t.user_id
    """


def popular_threads(db, limit=4):
    """Topik terlihat yang punya reaksi, yang paling banyak disukai dulu."""
    rows = db.execute(
        _thread_select(
            ", (SELECT COUNT(*) FROM forum_reactions r "
            "WHERE r.target_type = 'thread' AND r.target_id = t.id) AS like_count"
        ) + " WHERE t.moderation_status = 'visible' "
        "AND (SELECT COUNT(*) FROM forum_reactions r "
        "WHERE r.target_type = 'thread' AND r.target_id = t.id) > 0 "
        "ORDER BY like_count DESC, t.views DESC, t.id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    items = []
    for row in rows:
        item = _thread_view(row)
        item["metric"] = f"{int(row['like_count'])} suka"
        items.append(item)
    return items


def _thread_view(row):
    item = dict(row)
    item["initials"] = lg.initials(item.get("author_name"))
    item["date_label"] = lg.format_date(item["created_at"])
    item["time_label"] = lg.relative_time(item["created_at"])
    item["updated_label"] = lg.relative_time(item.get("updated_at"))
    item["updated_datetime_label"] = lg.format_datetime(item.get("updated_at"))
    item["replies_label"] = lg.plural_replies(item["reply_count"])
    item["is_solved"] = bool(item["is_solved"])
    return item


def _get_setting(db, user_id, key):
    return get_setting(user_id, MODULE_KEY, key, db=db)


def _save_setting(db, user_id, key, value):
    """Upsert tanpa commit (dipanggil di dalam transaksi pemanggil)."""
    set_setting(user_id, MODULE_KEY, key, value, db=db, commit=False)


def _get_thread_or_404(db, thread_id, extra=""):
    row = db.execute(_thread_select(extra) + " WHERE t.id = ?", (thread_id,)).fetchone()
    if row is None:
        abort(404)
    return row


def _get_post_or_404(db, post_id):
    row = db.execute(
        "SELECT p.id, p.thread_id, p.user_id, p.parent_post_id, p.body, p.created_at, p.updated_at, "
        "t.title AS thread_title, t.user_id AS thread_owner_id, t.accepted_post_id "
        "FROM posts p JOIN threads t ON t.id = p.thread_id WHERE p.id = ?",
        (post_id,),
    ).fetchone()
    if row is None:
        abort(404)
    return row


def _owned_post_or_403(db, post_id):
    """Balasan milik pengguna yang sedang login; selain itu 404 (tak ada) atau 403 (milik orang lain)."""
    post = _get_post_or_404(db, post_id)
    if post["user_id"] != g.user["id"]:
        abort(403)
    return post


def _owned_thread_or_403(db, thread_id, extra=""):
    thread = _get_thread_or_404(db, thread_id, ", t.body AS body" + extra)
    if thread["user_id"] != g.user["id"]:
        abort(403)
    return thread


def _image_ok(db):
    cache = {}

    def check(name):
        if name not in cache:
            cache[name] = db.execute(
                "SELECT 1 FROM media_files WHERE stored_name = ?", (name,)).fetchone() is not None
        return cache[name]

    return check


def _prepare_body(db, raw):
    """Sanitize rich HTML and return (stored value, plain text, error)."""
    raw = str(raw or "")
    rich = bool(_HTML_TAG.search(raw))
    try:
        clean_html = sanitize_html(raw, image_ok=_image_ok(db))
    except ContentTooLarge:
        return "", "", "Isi terlalu panjang. Persingkat atau hapus sebagian konten."
    plain = to_text(clean_html) if rich else lg.clean_text(raw)
    if len(clean_html) > MAX_BODY_HTML:
        return "", plain, "Isi terlalu panjang. Persingkat atau hapus sebagian konten."
    return (clean_html if rich else plain), plain, None


def _editor_body(db, value):
    """Sanitize stored/legacy content before placing it in the shared editor source textarea."""
    try:
        return sanitize_html(value, image_ok=_image_ok(db))
    except ContentTooLarge:
        current_app.logger.warning("Isi Forum terlalu besar untuk dibuka di editor")
        abort(413, description="Isi Forum terlalu besar untuk dibuka di editor. Hubungi administrator.")


def _editor_context():
    cfg = media.limits()
    return {
        "fonts": FONT_CHOICES, "sizes": SIZE_CHOICES,
        "max_image_bytes": cfg["max_bytes"], "max_image_label": media.human_size(cfg["max_bytes"]),
        "image_accept": media.ACCEPT_ATTR,
    }


def _reaction_state(db, user_id, target_type, ids):
    """{id: (jumlah, sudah disukai pengguna ini)} untuk satu jenis target."""
    if not ids:
        return {}
    marks = ",".join("?" for _ in ids)
    counts = {
        row[0]: row[1]
        for row in db.execute(
            f"SELECT target_id, COUNT(*) FROM forum_reactions "
            f"WHERE target_type = ? AND target_id IN ({marks}) GROUP BY target_id",
            (target_type, *ids),
        )
    }
    mine = set()
    if user_id is not None:
        mine = {
            row[0]
            for row in db.execute(
                f"SELECT target_id FROM forum_reactions "
                f"WHERE user_id = ? AND target_type = ? AND target_id IN ({marks})",
                (user_id, target_type, *ids),
            )
        }
    return {item_id: (counts.get(item_id, 0), item_id in mine) for item_id in ids}


def _csrf_ok():
    """True bila token sah. Bila tidak, siapkan flash galat dan kembalikan False agar pemanggil me-redirect."""
    if csrf_valid():
        return True
    flash(MSG_CSRF, "error")
    return False


def _parse_int(raw):
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def _read_thread_form(db, valid_ids):
    source = request.form.get("body") if "body_html" not in request.form else request.form.get("body_html")
    body, plain, body_error = _prepare_body(db, source)
    values, errors = lg.validate_thread(
        request.form.get("title"), plain, request.form.get("category_id"), valid_ids)
    if body_error:
        errors["body"] = body_error
    else:
        values["body"] = body
    return values, errors


def _read_post_body(db):
    source = request.form.get("body") if "body_html" not in request.form else request.form.get("body_html")
    body, plain, body_error = _prepare_body(db, source)
    _, error = lg.validate_post(plain)
    if body_error:
        error = body_error
    return (body if body_error is None else ""), error


def _short(text, limit=80):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _mention_users(db):
    return [dict(row) for row in db.execute(
        "SELECT id, full_name FROM users WHERE is_active = 1 ORDER BY id")]


def _mention_source(body):
    raw = str(body or "")
    if not _HTML_TAG.search(raw):
        return raw
    try:
        return to_text(raw)
    except ContentTooLarge:
        return ""


def _notify_mentions(db, body, author_id, author_name, thread_title, thread_id, post_id, already=()):
    """Kirim notifikasi sebutan untuk @nama yang ada. already = id yang sudah pernah disebut di balasan ini."""
    skip = set(already)
    link = url_for("forum.thread", thread_id=thread_id) + f"#balasan-{post_id}"
    sent = []
    for person in lg.resolve_mentions(_mention_source(body), _mention_users(db), exclude_ids=(author_id,)):
        if person["id"] in skip:
            continue
        notify(person["id"], f"{author_name} menyebut Anda", thread_title, link=link,
               module=MODULE_KEY, commit=False)
        sent.append(person["id"])
    return sent


def _body_excerpt(body, limit):
    try:
        return _short(to_text(body), limit)
    except ContentTooLarge:
        current_app.logger.warning("Isi Forum terlalu besar untuk cuplikan")
        return "Konten terlalu panjang untuk pratinjau."


def _count_view(db, thread_id):
    """Tambah views thread (UPDATE atomik). HEAD tidak dihitung; kegagalan DB tidak merusak halaman."""
    if request.method != "GET":
        return False
    seen = list(session.get(VIEWED_KEY, []))
    if COUNT_ONCE_PER_SESSION and thread_id in seen:
        return False
    try:
        changed = db.execute(
            "UPDATE threads SET views = views + 1 WHERE id = ? AND moderation_status = 'visible'",
            (thread_id,),
        )
        if changed.rowcount != 1:
            return False
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.warning("Gagal menambah views thread id=%s", thread_id, exc_info=True)
        return False
    if COUNT_ONCE_PER_SESSION:
        seen.append(thread_id)
        session[VIEWED_KEY] = seen[-VIEWED_MAX:]
    return True


def _pager(info, endpoint, **fixed):
    return build_pager(info["total"], info["page"], info["per_page"], endpoint, **fixed)


# --------------------------------------------------------------------------
# Daftar thread (UC-FR-01)
# --------------------------------------------------------------------------
@bp.route("/")
def index():
    db = get_db()
    categories = get_categories(db)
    by_slug = {c["slug"]: c for c in categories}

    req_cat = (request.args.get("kategori") or "").strip().lower()
    category = req_cat if req_cat in by_slug else None
    unknown_filter = bool(req_cat) and category is None

    req_sort = (request.args.get("urut") or "").strip().lower()
    sort = req_sort if req_sort in lg.SORT_CHOICES else "terbaru"
    unknown_sort = bool(req_sort) and req_sort not in lg.SORT_CHOICES

    # "Belum terjawab" = thread yang belum punya jawaban yang ditandai solusi; yang paling sedikit
    # balasannya tampil lebih dulu (paling butuh bantuan), lalu yang terbaru.
    sort_where = "t.is_solved = 0" if sort == "belum-terjawab" else ""

    count_clauses = ["t.moderation_status = 'visible'"]
    if sort_where:
        count_clauses.append(sort_where)
    counts = {row["category_id"]: row["n"] for row in db.execute(
        "SELECT t.category_id AS category_id, COUNT(*) AS n FROM threads t WHERE "
        + " AND ".join(count_clauses) + " GROUP BY t.category_id")}
    all_total = sum(counts.values())
    chips = [{"slug": c["slug"], "name": c["name"], "count": counts.get(c["id"], 0)} for c in categories]

    clauses, params = ["t.moderation_status = 'visible'"], []
    if sort_where:
        clauses.append(sort_where)
    if category:
        clauses.append("c.slug = ?")
        params.append(category)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = all_total if not category else counts.get(by_slug[category]["id"], 0)

    info = lg.paginate(total, lg.parse_page(request.args.get("halaman")), PER_PAGE)
    order = {
        "belum-terjawab": "reply_count ASC, datetime(t.created_at) DESC, t.id DESC",
        "disukai": (
            "(SELECT COUNT(*) FROM forum_reactions r "
            "WHERE r.target_type = 'thread' AND r.target_id = t.id) DESC, "
            "t.views DESC, datetime(t.created_at) DESC, t.id DESC"
        ),
    }.get(sort, "datetime(t.created_at) DESC, t.id DESC")
    rows = db.execute(_thread_select() + where + f" ORDER BY {order} LIMIT ? OFFSET ?",
                      params + [info["per_page"], info["offset"]]).fetchall() if total else []

    popular = popular_threads(db) if sort == "terbaru" and not category and info["page"] == 1 else []
    return render_template(
        "forum/index.html",
        page_title="Forum",
        threads=[_thread_view(r) for r in rows],
        popular=popular,
        chips=chips,
        all_total=all_total,
        category=category,
        category_name=by_slug[category]["name"] if category else None,
        sort=sort,
        unknown_filter=unknown_filter,
        unknown_sort=unknown_sort,
        pager=_pager(info, "forum.index", kategori=category, urut=sort if sort != "terbaru" else None),
    )


# --------------------------------------------------------------------------
# Buat thread (UC-FR-02)
# --------------------------------------------------------------------------
def _render_new_thread(categories, values, errors, status=200):
    return render_template(
        "forum/new_thread.html", page_title="Buat Topik", categories=categories,
        values=values, errors=errors, limits=LIMITS, **_editor_context()), status


def _forum_json(status, **data):
    response = jsonify(ok=status < 400, **data)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response


def _api_guard(json_body):
    if g.get("user") is None:
        return _forum_json(401, error=MSG_API_LOGIN_REQUIRED)
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return _forum_json(403, error=MSG_REQUEST_REJECTED)
    expected = session.get(CSRF_SESSION_KEY)
    sent = request.headers.get("X-CSRF-Token", "")
    if not expected or not hmac.compare_digest(str(expected), str(sent)):
        return _forum_json(403, error=MSG_CSRF)
    if json_body and not request.is_json:
        return _forum_json(415, error=MSG_JSON_REQUIRED)
    return None


@bp.route("/api/pratinjau", methods=["POST"])
def api_preview():
    bad = _api_guard(json_body=True)
    if bad:
        return bad
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("body_html", ""), str):
        return _forum_json(400, error=MSG_DATA_INVALID)
    try:
        html = sanitize_html(data.get("body_html", ""), image_ok=_image_ok(get_db()))
    except ContentTooLarge:
        return _forum_json(413, error="Isi terlalu panjang untuk dipratinjau.")
    if len(html) > MAX_BODY_HTML:
        return _forum_json(413, error="Isi terlalu panjang untuk dipratinjau.")
    return _forum_json(200, html=html, empty=not to_text(html) and "<img " not in html)


@bp.route("/api/unggah", methods=["POST"])
def api_upload():
    bad = _api_guard(json_body=False)
    if bad:
        return bad
    cfg = media.limits()
    declared = request.content_length
    if declared is not None and declared > cfg["max_bytes"] + UPLOAD_MULTIPART_SLACK:
        return _forum_json(413, error=f"Ukuran gambar melebihi batas {media.human_size(cfg['max_bytes'])}.")
    try:
        request.max_content_length = cfg["max_bytes"] + UPLOAD_MULTIPART_SLACK
    except AttributeError:
        pass
    try:
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            return _forum_json(400, error="Pilih berkas gambar terlebih dulu.")
        data = media.read_limited(upload.stream, cfg["max_bytes"])
        saved = media.save_image(get_db(), g.user["id"], upload.filename, data)
    except RequestEntityTooLarge:
        return _forum_json(413, error=f"Ukuran gambar melebihi batas {media.human_size(cfg['max_bytes'])}.")
    except media.UploadError as exc:
        return _forum_json(exc.status, error=str(exc))
    except (sqlite3.Error, OSError):
        current_app.logger.exception("Unggah gambar Forum gagal")
        return _forum_json(500, error="Gambar belum bisa disimpan. Coba lagi sebentar lagi.")
    log_activity(MODULE_KEY, "media_upload", f"{saved['name']} ({saved['size']} byte)")
    return _forum_json(201, url=url_for("editor.media_file", name=saved["name"]), name=saved["name"],
                       width=saved["width"], height=saved["height"])


@bp.route("/buat", methods=["GET", "POST"])
@login_required
def new_thread():
    db = get_db()
    categories = get_categories(db)
    valid_ids = {c["id"] for c in categories}

    if request.method == "GET":
        preset = next((c["id"] for c in categories if c["slug"] == (request.args.get("kategori") or "").lower()), None)
        return _render_new_thread(categories, {"title": "", "body": "", "category_id": preset}, {})

    if not _csrf_ok():
        return redirect(url_for("forum.new_thread"))
    values, errors = _read_thread_form(db, valid_ids)
    if errors:
        # Isian dipertahankan; kategori yang tidak sah dikosongkan agar pengguna memilih ulang.
        return _render_new_thread(categories, values, errors, status=422)

    try:
        now = now_iso()
        cur = db.execute(
            "INSERT INTO threads (category_id, user_id, title, body, is_solved, views, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 0, 0, ?, ?)",
            (values["category_id"], g.user["id"], values["title"], values["body"], now, now))
        thread_id = cur.lastrowid
        log_activity(MODULE_KEY, "create_thread", _short(values["title"], 120), commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal membuat thread user_id=%s", g.user["id"])
        flash(MSG_CHANGE_FAILED, "error")
        return _render_new_thread(categories, values, {}, status=500)

    flash("Topik berhasil dibuat. Tunggu balasan dari anggota lain.", "success")
    return redirect(url_for("forum.thread", thread_id=thread_id))


# --------------------------------------------------------------------------
# Ubah dan hapus topik: hanya penulis, dan hapus hanya sebelum ada balasan
# --------------------------------------------------------------------------
@bp.route("/thread/<int:thread_id>/ubah", methods=["GET", "POST"])
@login_required
def edit_thread(thread_id):
    db = get_db()
    thread = _owned_thread_or_403(db, thread_id, ", t.category_id AS category_id")
    categories = get_categories(db)
    valid_ids = {c["id"] for c in categories}
    values = {"title": thread["title"], "body": _editor_body(db, thread["body"]),
              "category_id": thread["category_id"]}
    errors = {}
    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for("forum.edit_thread", thread_id=thread_id))
        values, errors = _read_thread_form(db, valid_ids)
        if not errors:
            now = now_iso()
            try:
                db.execute(
                    "UPDATE threads SET category_id = ?, title = ?, body = ?, updated_at = ? "
                    "WHERE id = ? AND user_id = ?",
                    (values["category_id"], values["title"], values["body"], now, thread_id, g.user["id"]))
                log_activity(MODULE_KEY, "edit_thread", _short(values["title"], 120), commit=False)
                db.commit()
            except sqlite3.Error:
                db.rollback()
                current_app.logger.exception("Gagal mengubah thread id=%s", thread_id)
                flash(MSG_CHANGE_FAILED, "error")
                errors = {"form": MSG_CHANGE_FAILED}
                return _render_edit_thread(thread, categories, values, errors, status=500)
            flash("Topik diperbarui.", "success")
            return redirect(url_for("forum.thread", thread_id=thread_id))
    return _render_edit_thread(thread, categories, values, errors, status=422 if errors else 200)


def _render_edit_thread(thread, categories, values, errors, status=200):
    return render_template(
        "forum/edit_thread.html", page_title="Ubah Topik", thread=thread, categories=categories,
        values=values, errors=errors, limits=LIMITS, **_editor_context()), status


@bp.route("/thread/<int:thread_id>/hapus", methods=["GET", "POST"])
@login_required
def delete_thread(thread_id):
    db = get_db()
    thread = _owned_thread_or_403(db, thread_id)
    if thread["reply_count"]:
        if request.method == "POST":
            flash("Topik yang sudah memiliki balasan tidak dapat dihapus.", "error")
        else:
            flash("Topik dengan balasan tidak dapat dihapus agar kontribusi anggota lain tetap terjaga.", "error")
        return redirect(url_for("forum.thread", thread_id=thread_id))
    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for("forum.delete_thread", thread_id=thread_id))
        try:
            deleted = db.execute(
                "DELETE FROM threads WHERE id = ? AND user_id = ? "
                "AND NOT EXISTS (SELECT 1 FROM posts WHERE posts.thread_id = threads.id)",
                (thread_id, g.user["id"]))
            if deleted.rowcount != 1:
                db.rollback()
                flash("Topik yang sudah memiliki balasan tidak dapat dihapus.", "error")
                return redirect(url_for("forum.thread", thread_id=thread_id))
            log_activity(MODULE_KEY, "delete_thread", _short(thread["title"], 120), commit=False)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Gagal menghapus thread id=%s", thread_id)
            flash(MSG_CHANGE_FAILED, "error")
            return redirect(url_for("forum.thread", thread_id=thread_id))
        flash("Topik dihapus.", "success")
        return redirect(url_for("forum.index"))
    return render_template("forum/delete_thread.html", page_title="Hapus Topik", thread=thread)


# --------------------------------------------------------------------------
# Detail thread + balasan bersarang (UC-FR-03)
# --------------------------------------------------------------------------
def _post_rows(db, thread_id, viewer_id, is_admin):
    return db.execute(
        "SELECT p.id, p.parent_post_id, p.user_id, p.body, p.created_at, p.updated_at, "
        "p.moderation_status, p.moderation_reason, u.full_name AS author_name "
        "FROM posts p JOIN users u ON u.id = p.user_id "
        "WHERE p.thread_id = ? AND (p.moderation_status = 'visible' OR p.user_id = ? OR ? = 1)",
        (thread_id, viewer_id, int(is_admin))).fetchall()


def _render_thread(db, thread, *, reply_error=None, reply_body="", reply_parent_id=None, status=200,
                   pop_new=True):
    """Halaman detail. Dipakai GET dan POST balasan yang gagal validasi (isian dipertahankan)."""
    uid = g.user["id"] if g.get("user") is not None else None
    is_owner = uid is not None and uid == thread["user_id"]
    flat = lg.flatten_posts(_post_rows(db, thread["id"], uid, bool(g.user and g.user["role"] == "admin")))
    by_id = {p["id"]: p for p in flat}

    new_id = session.pop(NEW_POST_KEY, None) if pop_new else None
    directory = _mention_users(db)
    for p in flat:
        p["initials"] = lg.initials(p["author_name"])
        p["time_label"] = lg.relative_time(p["created_at"])
        p["datetime_label"] = lg.format_datetime(p["created_at"])
        p["updated_label"] = lg.relative_time(p.get("updated_at"))
        p["updated_datetime_label"] = lg.format_datetime(p.get("updated_at"))
        p["is_mine"] = uid is not None and p["user_id"] == uid
        p["is_solution"] = thread["accepted_post_id"] == p["id"]
        p["is_new"] = new_id == p["id"]
        p["excerpt"] = _body_excerpt(p["body"], 120)

    reply_parent = by_id.get(reply_parent_id) if reply_parent_id is not None else None
    post_reactions = _reaction_state(db, uid, "post", [p["id"] for p in flat])
    for p in flat:
        count, reacted = post_reactions.get(p["id"], (0, False))
        p["reaction_count"] = count
        p["reacted"] = reacted
    detail = _thread_view(thread)
    detail["body"] = thread["body"]
    detail["datetime_label"] = lg.format_datetime(thread["created_at"])
    detail["updated_datetime_label"] = lg.format_datetime(thread["updated_at"])
    detail["solution_id"] = thread["accepted_post_id"] if thread["accepted_post_id"] in by_id else None
    thread_count, thread_reacted = _reaction_state(db, uid, "thread", [thread["id"]]).get(thread["id"], (0, False))
    detail["reaction_count"] = thread_count
    detail["reacted"] = thread_reacted

    return render_template(
        "forum/thread.html",
        page_title=detail["title"],
        thread=detail,
        posts=flat,
        is_owner=is_owner,
        reply_parent=reply_parent,
        reply_error=reply_error,
        reply_body=reply_body,
        max_level=lg.MAX_DISPLAY_LEVEL,
        limits=LIMITS,
        related_items=related_for("topik", thread["id"]),
        mention_users=directory,
        **_editor_context(),
    ), status


@bp.route("/thread/<int:thread_id>")
def thread(thread_id):
    db = get_db()
    row = _get_thread_or_404(db, thread_id, ", t.body AS body")
    if row["moderation_status"] != "visible" and not (
        g.user is not None and (g.user["role"] == "admin" or g.user["id"] == row["user_id"])
    ):
        abort(404)
    if _count_view(db, thread_id):
        row = _get_thread_or_404(db, thread_id, ", t.body AS body")
    # ?balas=<id> menyiapkan formulir untuk membalas balasan tertentu (berfungsi tanpa JavaScript).
    return _render_thread(db, row, reply_parent_id=_parse_int(request.args.get("balas")))


@bp.route("/thread/<int:thread_id>/balas", methods=["POST"])
@login_required
def reply(thread_id):
    """Kirim balasan (UC-FR-04). Membuat notifikasi untuk penulis thread bila diizinkan."""
    db = get_db()
    row = _get_thread_or_404(db, thread_id, ", t.body AS body")
    if row["moderation_status"] != "visible":
        abort(404)
    if not _csrf_ok():
        return redirect(url_for("forum.thread", thread_id=thread_id))

    body, error = _read_post_body(db)
    raw_parent = (request.form.get("parent_post_id") or "").strip()
    parent_id = _parse_int(raw_parent) if raw_parent else None
    if raw_parent:
        parent = db.execute(
            "SELECT id, thread_id, moderation_status FROM posts WHERE id = ?", (parent_id,)
        ).fetchone() \
            if parent_id is not None else None
        # Induk harus balasan di thread YANG SAMA; kalau tidak, tolak (bukan diam-diam dijadikan tingkat atas).
        if parent is None or parent["thread_id"] != thread_id or parent["moderation_status"] != "visible":
            error = error or "Balasan yang dituju tidak ditemukan. Muat ulang halaman lalu coba lagi."
            parent_id = None
    if error:
        return _render_thread(db, row, reply_error=error, reply_body=body, reply_parent_id=parent_id,
                              status=422, pop_new=False)

    try:
        now = now_iso()
        cur = db.execute(
            "INSERT INTO posts (thread_id, user_id, parent_post_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, g.user["id"], parent_id, body, now, now))
        post_id = cur.lastrowid
        db.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, thread_id))
        if row["user_id"] != g.user["id"] and lg.notify_enabled(_get_setting(db, row["user_id"], lg.SETTING_NOTIFY)):
            notify(row["user_id"], f"{g.user['full_name']} membalas topik Anda", row["title"],
                   link=url_for("forum.thread", thread_id=thread_id) + f"#balasan-{post_id}",
                   module=MODULE_KEY, commit=False)
        _notify_mentions(db, body, g.user["id"], g.user["full_name"], row["title"], thread_id, post_id)
        log_activity(MODULE_KEY, "reply", _short(row["title"], 120), commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan balasan thread_id=%s", thread_id)
        flash(MSG_CHANGE_FAILED, "error")
        return _render_thread(db, row, reply_error=MSG_CHANGE_FAILED, reply_body=body, reply_parent_id=parent_id,
                              status=500, pop_new=False)

    session[NEW_POST_KEY] = post_id
    flash("Balasan terkirim.", "success")
    return redirect(url_for("forum.thread", thread_id=thread_id) + f"#balasan-{post_id}")


# --------------------------------------------------------------------------
# Tandai solusi (UC-FR-05): hanya pemilik thread
# --------------------------------------------------------------------------
@bp.route("/thread/<int:thread_id>/solusi", methods=["POST"])
@login_required
def mark_solution(thread_id):
    db = get_db()
    row = _get_thread_or_404(db, thread_id)
    if row["user_id"] != g.user["id"]:
        abort(403)  # hanya pemilik thread; tombolnya juga tidak ditampilkan untuk orang lain
    if not _csrf_ok():
        return redirect(url_for("forum.thread", thread_id=thread_id))

    action = request.form.get("action", "mark")
    if action not in ("mark", "unmark"):
        abort(400)
    post_id = None
    try:
        if action == "unmark":
            db.execute("UPDATE threads SET is_solved = 0, accepted_post_id = NULL, updated_at = ? WHERE id = ?",
                       (now_iso(), thread_id))
            log_activity(MODULE_KEY, "unmark_solution", _short(row["title"], 120), commit=False)
            message = "Tanda solusi dibatalkan. Topik kembali berstatus belum terjawab."
        else:
            post_id = _parse_int(request.form.get("post_id"))
            post = db.execute("SELECT id FROM posts WHERE id = ? AND thread_id = ?", (post_id, thread_id)).fetchone() \
                if post_id is not None else None
            if post is None:
                flash("Balasan yang dipilih tidak ditemukan di topik ini.", "error")
                return redirect(url_for("forum.thread", thread_id=thread_id))
            db.execute("UPDATE threads SET is_solved = 1, accepted_post_id = ?, updated_at = ? WHERE id = ?",
                       (post_id, now_iso(), thread_id))
            log_activity(MODULE_KEY, "mark_solution", _short(row["title"], 120), commit=False)
            message = "Balasan ditandai sebagai solusi. Topik kini berlabel Terjawab."
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal mengubah status solusi thread_id=%s", thread_id)
        flash(MSG_CHANGE_FAILED, "error")
        return redirect(url_for("forum.thread", thread_id=thread_id))

    flash(message, "success")
    anchor = f"#balasan-{post_id}" if post_id else ""
    return redirect(url_for("forum.thread", thread_id=thread_id) + anchor)


def _visible_reaction_target(db, kind, item_id):
    if kind == "thread":
        row = db.execute(
            "SELECT id, moderation_status FROM threads WHERE id = ?", (item_id,)
        ).fetchone()
        if row is None or row["moderation_status"] != "visible":
            return None, None
        return row, url_for("forum.thread", thread_id=item_id)
    row = db.execute(
        "SELECT p.id, p.moderation_status, p.thread_id, t.moderation_status AS thread_status "
        "FROM posts p JOIN threads t ON t.id = p.thread_id WHERE p.id = ?",
        (item_id,),
    ).fetchone()
    if row is None or row["moderation_status"] != "visible" or row["thread_status"] != "visible":
        return None, None
    return row, url_for("forum.thread", thread_id=row["thread_id"]) + f"#balasan-{item_id}"


def _toggle_reaction(kind, item_id):
    db = get_db()
    _row, back = _visible_reaction_target(db, kind, item_id)
    if back is None:
        abort(404)
    if not _csrf_ok():
        return redirect(back)
    user_id = g.user["id"]
    try:
        db.execute("BEGIN IMMEDIATE")
        inserted = db.execute(
            "INSERT OR IGNORE INTO forum_reactions (user_id, target_type, target_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, kind, item_id, now_iso()),
        )
        if inserted.rowcount == 1:
            added = True
        else:
            db.execute(
                "DELETE FROM forum_reactions WHERE user_id = ? AND target_type = ? AND target_id = ?",
                (user_id, kind, item_id),
            )
            added = False
        log_activity(MODULE_KEY, "react" if added else "unreact", f"{kind} #{item_id}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan suka %s id=%s", kind, item_id)
        flash(MSG_CHANGE_FAILED, "error")
        return redirect(back)
    flash(MSG_REACTION_ON if added else MSG_REACTION_OFF, "success")
    return redirect(back)


@bp.post("/thread/<int:thread_id>/suka")
@login_required
def react_thread(thread_id):
    return _toggle_reaction("thread", thread_id)


@bp.post("/balasan/<int:post_id>/suka")
@login_required
def react_post(post_id):
    return _toggle_reaction("post", post_id)


# --------------------------------------------------------------------------
# Ubah dan hapus balasan: hanya penulis balasan
# --------------------------------------------------------------------------
@bp.route("/balasan/<int:post_id>/ubah", methods=["GET", "POST"])
@login_required
def edit_post(post_id):
    db = get_db()
    post = _owned_post_or_403(db, post_id)
    body, error = _editor_body(db, post["body"]), None
    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for("forum.edit_post", post_id=post_id))
        body, error = _read_post_body(db)
        if error is None:
            try:
                now = now_iso()
                directory = _mention_users(db)
                already = [person["id"] for person in lg.resolve_mentions(
                    _mention_source(post["body"]), directory, exclude_ids=(g.user["id"],))]
                db.execute("UPDATE posts SET body = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                           (body, now, post_id, g.user["id"]))
                db.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, post["thread_id"]))
                _notify_mentions(db, body, g.user["id"], g.user["full_name"], post["thread_title"],
                                 post["thread_id"], post_id, already=already)
                log_activity(MODULE_KEY, "edit_reply", _short(post["thread_title"], 120), commit=False)
                db.commit()
            except sqlite3.Error:
                db.rollback()
                current_app.logger.exception("Gagal mengubah balasan id=%s", post_id)
                flash(MSG_CHANGE_FAILED, "error")
                return redirect(url_for("forum.edit_post", post_id=post_id))
            flash("Balasan diperbarui.", "success")
            return redirect(url_for("forum.thread", thread_id=post["thread_id"]) + f"#balasan-{post_id}")
    return render_template("forum/edit_post.html", page_title="Ubah Balasan", post=post, body=body,
                           error=error, limits=LIMITS, **_editor_context()), (422 if error else 200)


@bp.route("/balasan/<int:post_id>/hapus", methods=["GET", "POST"])
@login_required
def delete_post(post_id):
    db = get_db()
    post = _owned_post_or_403(db, post_id)
    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for("forum.delete_post", post_id=post_id))
        try:
            now = now_iso()
            # Anak langsung dinaikkan ke induk balasan ini (atau jadi tingkat atas) agar jawaban orang lain tetap ada.
            db.execute("UPDATE posts SET parent_post_id = ?, updated_at = ? WHERE parent_post_id = ?",
                       (post["parent_post_id"], now, post_id))
            if post["accepted_post_id"] == post_id:  # solusi dihapus -> thread kembali belum terjawab
                db.execute("UPDATE threads SET is_solved = 0, accepted_post_id = NULL, updated_at = ? WHERE id = ?",
                           (now, post["thread_id"]))
            else:
                db.execute("UPDATE threads SET updated_at = ? WHERE id = ?", (now, post["thread_id"]))
            db.execute("DELETE FROM posts WHERE id = ? AND user_id = ?", (post_id, g.user["id"]))
            log_activity(MODULE_KEY, "delete_reply", _short(post["thread_title"], 120), commit=False)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Gagal menghapus balasan id=%s", post_id)
            flash(MSG_CHANGE_FAILED, "error")
            return redirect(url_for("forum.thread", thread_id=post["thread_id"]))
        flash("Balasan dihapus.", "success")
        return redirect(url_for("forum.thread", thread_id=post["thread_id"]))
    child_count = db.execute("SELECT COUNT(*) FROM posts WHERE parent_post_id = ?", (post_id,)).fetchone()[0]
    return render_template("forum/delete_post.html", page_title="Hapus Balasan", post=post,
                           child_count=child_count, excerpt=_body_excerpt(post["body"], 200))


# --------------------------------------------------------------------------
# Thread Saya
# --------------------------------------------------------------------------
@bp.route("/saya")
@login_required
def my_threads():
    db = get_db()
    uid = g.user["id"]
    total = db.execute("SELECT COUNT(*) FROM threads WHERE user_id = ?", (uid,)).fetchone()[0]
    solved = db.execute("SELECT COUNT(*) FROM threads WHERE user_id = ? AND is_solved = 1", (uid,)).fetchone()[0]
    info = lg.paginate(total, lg.parse_page(request.args.get("halaman")), MY_PER_PAGE)
    rows = db.execute(
        _thread_select() + " WHERE t.user_id = ? ORDER BY datetime(t.created_at) DESC, t.id DESC LIMIT ? OFFSET ?",
        (uid, info["per_page"], info["offset"])).fetchall() if total else []
    return render_template(
        "forum/my_threads.html", page_title="Topik Saya", threads=[_thread_view(r) for r in rows],
        total=total, solved=solved, pager=_pager(info, "forum.my_threads"))


# --------------------------------------------------------------------------
# Pengaturan: privasi profil + notifikasi balasan
# --------------------------------------------------------------------------
def forum_settings_values(user_id):
    """Nilai pengaturan Forum untuk Pengaturan terpadu: (privasi, notifikasi_aktif)."""
    db = get_db()
    return (lg.normalize_privacy(_get_setting(db, user_id, lg.SETTING_PRIVACY)),
            lg.notify_enabled(_get_setting(db, user_id, lg.SETTING_NOTIFY)))


def privacy_choices():
    return [(key, *lg.PRIVACY_LABELS[key]) for key in lg.PRIVACY_CHOICES]


def save_privacy(user_id, privacy):
    """Simpan privasi profil Forum; mengembalikan False bila nilai tidak dikenal."""
    privacy = (privacy or "").strip().lower()
    if privacy not in lg.PRIVACY_CHOICES:
        return False
    db = get_db()
    _save_setting(db, user_id, lg.SETTING_PRIVACY, privacy)
    log_activity(MODULE_KEY, "forum_settings", f"Privasi profil: {privacy}", commit=False)
    db.commit()
    return True


def save_notify(user_id, value):
    """Simpan notifikasi balasan ("1" aktif, "0" nonaktif); False bila nilai tidak dikenal."""
    value = (value or "").strip()
    if value not in ("1", "0"):
        return False
    db = get_db()
    _save_setting(db, user_id, lg.SETTING_NOTIFY, value)
    log_activity(MODULE_KEY, "forum_settings",
                 f"Notifikasi balasan: {'aktif' if value == '1' else 'nonaktif'}", commit=False)
    db.commit()
    return True


@bp.route("/pengaturan", methods=["GET", "POST"])
def settings():
    """Alamat lama: Forum kini ada di Pengaturan > Notifikasi (balasan) dan Akun (privasi profil)."""
    return redirect(url_for("main.settings_section", section="notifikasi"), code=308)


# --------------------------------------------------------------------------
# Profil Forum seorang anggota (menghormati pengaturan privasi)
# --------------------------------------------------------------------------
@bp.route("/pengguna/<int:user_id>")
def profile(user_id):
    db = get_db()
    owner = db.execute(
        "SELECT id, full_name, bio, created_at FROM users WHERE id = ? AND is_active = 1", (user_id,)).fetchone()
    if owner is None:
        abort(404)
    viewer_id = g.user["id"] if g.get("user") is not None else None
    privacy = lg.normalize_privacy(_get_setting(db, user_id, lg.SETTING_PRIVACY))
    allowed = lg.can_view_profile(privacy, viewer_id, user_id)

    ctx = {"name": owner["full_name"], "initials": lg.initials(owner["full_name"]), "allowed": allowed,
           "privacy": privacy, "is_self": viewer_id == user_id, "viewer_is_guest": viewer_id is None}
    if allowed:  # data profil tidak diambil sama sekali bila tidak boleh dilihat
        ctx.update(
            bio=owner["bio"], joined=lg.format_date(owner["created_at"]),
            thread_count=db.execute("SELECT COUNT(*) FROM threads WHERE user_id = ? "
                                    "AND moderation_status = 'visible'", (user_id,)).fetchone()[0],
            reply_count=db.execute("SELECT COUNT(*) FROM posts WHERE user_id = ? "
                                   "AND moderation_status = 'visible'", (user_id,)).fetchone()[0],
            solved_count=db.execute("SELECT COUNT(*) FROM threads WHERE user_id = ? AND is_solved = 1 "
                                    "AND moderation_status = 'visible'",
                                    (user_id,)).fetchone()[0],
            completed_courses=db.execute("SELECT COUNT(*) FROM enrollments WHERE user_id = ? "
                                          "AND completed_at IS NOT NULL", (user_id,)).fetchone()[0],
            ratings_count=db.execute("SELECT COUNT(*) FROM content_ratings WHERE user_id = ?", (user_id,)).fetchone()[0],
            recent=[_thread_view(r) for r in db.execute(
                _thread_select() + " WHERE t.user_id = ? AND t.moderation_status = 'visible' "
                "ORDER BY datetime(t.created_at) DESC, t.id DESC LIMIT 5",
                (user_id,)).fetchall()])
        ctx["badges"] = [
            {"label": "Kelas pertama", "detail": "Menyelesaikan 1 kelas", "icon": "elearning"}
            for _ in range(int(ctx["completed_courses"] >= 1))
        ]
        if ctx["ratings_count"] >= 5:
            ctx["badges"].append({"label": "Pemberi 5 rating", "detail": "Memberi 5 rating", "icon": "star"})
        if ctx["thread_count"] >= 1:
            ctx["badges"].append({"label": "Topik pertama", "detail": "Membuat thread pertama", "icon": "forum"})
    return render_template("forum/profile.html", page_title=owner["full_name"], p=ctx)

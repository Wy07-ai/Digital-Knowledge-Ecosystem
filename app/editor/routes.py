"""Editor Konten: tulis, simpan draf, buka lagi, pratinjau, terbitkan, dan unggah gambar.

Rute (semua di bawah /konten):
  GET  /                      Konten terbit (publik), filter ?aplikasi=<kunci>
  GET  /baca/<slug>           Baca satu konten terbit (publik)
  GET  /saya                  Daftar konten Anda (draf + terbit); admin melihat semua
  GET/POST /baru              Buat konten
  GET/POST /<id>/sunting      Buka dan ubah konten (draf maupun terbit)
  GET  /<id>/pratinjau        Pratinjau konten tersimpan (hanya penulis/admin)
  POST /<id>/tarik            Kembalikan konten terbit menjadi draf
  GET/POST /<id>/hapus        Hapus konten (halaman konfirmasi dulu)
  POST /api/pratinjau         Pratinjau isi yang BELUM disimpan (JSON) -> HTML hasil sanitasi
  POST /api/unggah            Unggah gambar (multipart) -> URL gambar
  GET  /media/<nama>          Penyajian gambar unggahan

Aturan keamanan:
  * Semua POST memerlukan login dan CSRF; konten orang lain tetap tidak bisa dibuka (404).
  * Semua POST memeriksa CSRF (field form `csrf_token`, atau header X-CSRF-Token untuk API JSON/unggah).
  * body_html disanitasi saat disimpan (sanitize_html) DAN dibersihkan ulang saat ditampilkan
    (content_html). Template tidak memakai |safe; satu-satunya jalur HTML mentah adalah content_html().
  * Semua SQL memakai parameter (?). Nama berkas gambar hanya dari regex ketat, tidak dari input bebas.
"""
import hmac
import re
import sqlite3

from flask import (abort, current_app, flash, g, jsonify, make_response, redirect, render_template, request,
                   send_from_directory, session, url_for)
from markupsafe import Markup

from ..db import get_db
from ..infosys.panel import paginate
from ..messages import (MSG_API_LOGIN_REQUIRED, MSG_CHANGE_FAILED, MSG_DATA_INVALID, MSG_IMAGE_REQUIRED,
                        MSG_IMAGE_SAVE_FAILED, MSG_JSON_REQUIRED, MSG_REJECTION_REASON_REQUIRED,
                        MSG_REQUEST_REJECTED)
from ..utils import (CSRF_SESSION_KEY, MSG_CSRF, admin_required, csrf_valid, log_activity, now_iso,
                     notify, slugify)
from . import bp, media
from .access import CONTENT_MODULES, editor_required, user_can_edit
from .sanitizer import (ALIGN_CHOICES, ContentTooLarge, FONT_CHOICES, SIZE_CHOICES, render_safe, sanitize_html,
                        to_text)

MAX_TITLE_CHARS = 150
MAX_BODY_CHARS = 200_000
PER_PAGE = 10
EXCERPT_CHARS = 170
STATUS_LABELS = {
    "draft": "Draf",
    "pending": "Menunggu Persetujuan",
    "approved": "Terbit",
    "rejected": "Ditolak",
}
MODERATION_LABELS = {"visible": "Tayang", "hidden": "Disembunyikan admin", "deleted": "Dihapus admin"}
STATUS_FILTER = {
    "draf": "draft",
    "menunggu": "pending",
    "disetujui": "approved",
    "terbit": "approved",
    "ditolak": "rejected",
}

MSG_EMPTY_TITLE = "Judul belum diisi. Tulis judul konten."
MSG_TITLE_LONG = f"Judul konten melebihi {MAX_TITLE_CHARS} karakter. Persingkat judulnya."
MSG_PUBLISHED = "Konten diterbitkan. Sekarang bisa dibaca semua orang."
MSG_BAD_MODULE = "Pilih aplikasi tujuan konten."
MSG_BODY_LONG = "Isi konten terlalu panjang. Pecah menjadi beberapa konten."
MSG_EMPTY_BODY = "Isi konten masih kosong, jadi belum bisa diterbitkan. Simpan sebagai draf dulu atau tulis isinya."
MSG_CONFLICT = ("Konten ini sudah diubah di tab atau perangkat lain setelah Anda membukanya. "
                "Isi Anda tetap ada di editor: salin yang penting, muat ulang halaman, lalu gabungkan.")


@bp.app_template_global("content_html")
def content_html(html):
    """Isi konten untuk template: dibersihkan ulang lalu ditandai aman (tanpa |safe di template)."""
    if isinstance(html, str) and not re.search(r"</?[A-Za-z][^>]*>", html):
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", html.strip()) if part.strip()]
        html = "".join(f"<p>{part}</p>" for part in paragraphs)
    return render_safe(html)


def _linkify_mentions(safe_html, users, logic):
    def replace(text):
        spans = logic.mention_spans(text, users)
        if not spans:
            return text
        chunks = []
        cursor = 0
        for span in spans:
            chunks.append(text[cursor:span["start"]])
            label = text[span["start"]:span["end"]]
            user_id = min(user["id"] for user in span["users"])
            chunks.append(
                f'<a class="fm-mention" href="{url_for("forum.profile", user_id=user_id)}">{label}</a>')
            cursor = span["end"]
        chunks.append(text[cursor:])
        return "".join(chunks)

    return "".join(
        part if part.startswith("<") else replace(part)
        for part in re.split(r"(<[^>]*>)", safe_html))


@bp.app_template_global("mention_html")
def mention_html(html, users=None):
    """Seperti content_html, plus tautan @nama untuk pengguna yang ada."""
    rendered = content_html(html)
    if not users or "@" not in str(rendered):
        return rendered
    from ..forum import logic as forum_logic
    return Markup(_linkify_mentions(str(rendered), users, forum_logic))


@bp.app_template_global("can_edit_content")
def can_edit_content():
    """True bila pengguna yang sedang masuk boleh memakai Editor Konten (untuk menampilkan tautan)."""
    return user_can_edit(g.get("user"))


# --------------------------------------------------------------------------
# Pembantu
# --------------------------------------------------------------------------
def module_choices():
    """Applications the current creator may manage."""
    return [(key, label) for key, label in CONTENT_MODULES if user_can_edit(g.get("user"), key)]


def all_module_choices():
    return list(CONTENT_MODULES)


def module_name(key):
    return dict(all_module_choices()).get(key, key)


def _image_ok(db):
    """Pemeriksa gambar untuk sanitizer: nama harus ada di media_files."""
    cache = {}

    def check(name):
        if name not in cache:
            cache[name] = db.execute("SELECT 1 FROM media_files WHERE stored_name = ?", (name,)).fetchone() is not None
        return cache[name]

    return check


def _clean_title(raw):
    text = "".join(ch for ch in str(raw or "") if ch.isprintable() or ch in " \t")
    return " ".join(text.split())


def _has_content(html):
    return bool(to_text(html)) or "<img " in html


def _read_form(db):
    """Baca dan validasi isian formulir. Mengembalikan (nilai, daftar galat). Isi sudah disanitasi."""
    errors = []
    title = _clean_title(request.form.get("title"))
    if not title:
        errors.append(MSG_EMPTY_TITLE)
    elif len(title) > MAX_TITLE_CHARS:
        errors.append(MSG_TITLE_LONG)
    module_key = (request.form.get("module_key") or "").strip()
    if module_key not in dict(all_module_choices()):
        errors.append(MSG_BAD_MODULE)
    elif not user_can_edit(g.user, module_key):
        abort(403)
    try:
        body = sanitize_html(request.form.get("body_html", ""), image_ok=_image_ok(db))
    except ContentTooLarge:
        body = ""
        errors.append(MSG_BODY_LONG)
    if len(body) > MAX_BODY_CHARS:
        errors.append(MSG_BODY_LONG)
    return {"title": title, "module_key": module_key, "body_html": body}, errors


def _doc_row(db, doc_id):
    row = db.execute(
        "SELECT d.*, u.full_name AS author_name FROM content_documents d JOIN users u ON u.id = d.author_id "
        "WHERE d.id = ?", (doc_id,)).fetchone()
    return dict(row) if row else None


def _owned_or_404(db, doc_id):
    """Konten milik pengguna (atau admin); selain itu 404 supaya keberadaannya tidak bocor."""
    doc = _doc_row(db, doc_id)
    if (doc is None or (g.user["role"] != "admin" and doc["author_id"] != g.user["id"])
            or not user_can_edit(g.user, doc["module_key"])):
        abort(404)
    return doc


def _make_slug(title, doc_id):
    base = slugify(title, 60)
    return f"{base}-{doc_id}" if base else f"konten-{doc_id}"


def _csrf_ok():
    if csrf_valid():
        return True
    flash(MSG_CSRF, "error")
    return False


def _editor_context(doc=None, values=None, errors=None, **extra):
    """Konteks halaman editor. `values` = isian pengguna (menang atas data tersimpan saat ada galat)."""
    cfg = media.limits()
    current = {"title": "", "module_key": request.args.get("aplikasi", ""), "body_html": ""}
    if doc:
        current.update(title=doc["title"], module_key=doc["module_key"], body_html=doc["body_html"])
    if values:
        current.update(values)
    if current["module_key"] not in dict(module_choices()):
        current["module_key"] = ""
    return {
        "doc": doc, "form": current, "errors": errors or [], "modules": module_choices(),
        "fonts": FONT_CHOICES, "sizes": SIZE_CHOICES, "aligns": ALIGN_CHOICES,
        "max_image_bytes": cfg["max_bytes"], "max_image_label": media.human_size(cfg["max_bytes"]),
        "image_accept": media.ACCEPT_ATTR, "max_title": MAX_TITLE_CHARS, "status_labels": STATUS_LABELS,
        "moderation_labels": MODERATION_LABELS,
        "loaded_at": doc["updated_at"] if doc else "", **extra,
    }


def _render_editor(status=200, **kwargs):
    title = "Ubah konten" if kwargs.get("doc") else "Konten baru"
    return render_template("editor/edit.html", page_title=title, **_editor_context(**kwargs)), status


def _save_failed(doc, values):
    current_app.logger.exception("Editor Konten gagal menyimpan (doc_id=%s)", doc["id"] if doc else None)
    flash(MSG_CHANGE_FAILED, "error")
    return _render_editor(status=500, doc=doc, values=values)


# --------------------------------------------------------------------------
# Buat dan ubah (Pengguna berizin)
# --------------------------------------------------------------------------
@bp.route("/baru", methods=["GET", "POST"])
@editor_required
def new():
    db = get_db()
    if request.method == "GET":
        return _render_editor()
    if not _csrf_ok():
        return _render_editor(status=400, values={"title": _clean_title(request.form.get("title")),
                                                  "module_key": request.form.get("module_key", ""),
                                                  "body_html": request.form.get("body_html", "")[:MAX_BODY_CHARS]})
    action = request.form.get("action", "save")
    if action == "submit":
        action = "publish"
    if action not in ("save", "publish"):
        abort(400)
    values, errors = _read_form(db)
    if action == "publish" and not errors and not _has_content(values["body_html"]):
        errors.append(MSG_EMPTY_BODY)
    if errors:
        return _render_editor(status=400, values=values, errors=errors)
    now = now_iso()
    publication_status = {"save": "draft", "publish": "approved"}[action]
    legacy_status = "published" if publication_status == "approved" else "draft"
    try:
        cur = db.execute(
            "INSERT INTO content_documents "
            "(author_id, module_key, title, body_html, status, publication_status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (g.user["id"], values["module_key"], values["title"], values["body_html"],
             legacy_status, publication_status, now, now))
        doc_id = cur.lastrowid
        if publication_status == "approved":
            db.execute("UPDATE content_documents SET status = 'published', slug = ?, published_at = ? WHERE id = ?",
                       (_make_slug(values["title"], doc_id), now, doc_id))
        log_activity(
            values["module_key"],
            {"save": "content_create", "publish": "content_publish"}[action],
            f"{values['title']} (status: {publication_status})", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return _save_failed(None, values)
    if publication_status == "approved":
        flash(MSG_PUBLISHED, "success")
        return redirect(url_for("editor.view", slug=_doc_row(db, doc_id)["slug"]))
    flash("Draf tersimpan. Anda bisa membukanya lagi kapan saja dari Konten Saya.", "success")
    return redirect(url_for("editor.edit", doc_id=doc_id))


@bp.route("/<int:doc_id>/sunting", methods=["GET", "POST"])
@editor_required
def edit(doc_id):
    db = get_db()
    doc = _owned_or_404(db, doc_id)
    if request.method == "GET":
        return _render_editor(doc=doc)
    if not _csrf_ok():
        return redirect(url_for("editor.edit", doc_id=doc_id))
    action = request.form.get("action", "save")
    if action == "submit":
        action = "publish"
    if action not in ("save", "publish"):
        abort(400)
    if action == "publish" and doc["moderation_status"] != "visible":
        abort(403)
    values, errors = _read_form(db)
    if action == "publish" and not errors and not _has_content(values["body_html"]):
        errors.append(MSG_EMPTY_BODY)
    if not errors and request.form.get("loaded_at", "") != doc["updated_at"]:
        return _render_editor(status=409, doc=doc, values=values, errors=[MSG_CONFLICT])
    if errors:
        return _render_editor(status=400, doc=doc, values=values, errors=errors)
    now = now_iso()
    publication_status = {"save": "draft", "publish": "approved"}[action]
    legacy_status = "published" if publication_status == "approved" else "draft"
    try:
        db.execute(
            "UPDATE content_documents SET title = ?, module_key = ?, body_html = ?, status = ?, "
            "publication_status = ?, rejection_reason = CASE WHEN ? = 1 THEN NULL ELSE rejection_reason END, "
            "slug = CASE WHEN ? = 'approved' THEN COALESCE(slug, ?) ELSE slug END, "
            "published_at = CASE WHEN ? = 'approved' THEN ? ELSE published_at END, updated_at = ? WHERE id = ?",
            (values["title"], values["module_key"], values["body_html"], legacy_status, publication_status,
             1 if action != "save" else 0, publication_status, _make_slug(values["title"], doc_id),
             publication_status, now, now, doc_id),
        )
        log_activity(
            values["module_key"],
            {"save": "content_update", "publish": "content_publish"}[action],
            f"{values['title']} (status: {publication_status})", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        return _save_failed(doc, values)
    if publication_status == "approved":
        flash(MSG_PUBLISHED, "success")
        return redirect(url_for("editor.view", slug=_doc_row(db, doc_id)["slug"]))
    flash("Perubahan disimpan sebagai draf. Terbitkan kembali bila sudah siap.", "success")
    return redirect(url_for("editor.edit", doc_id=doc_id))


@bp.route("/<int:doc_id>/tarik", methods=["POST"])
@editor_required
def unpublish(doc_id):
    db = get_db()
    doc = _owned_or_404(db, doc_id)
    if not _csrf_ok():
        return redirect(url_for("editor.edit", doc_id=doc_id))
    try:
        db.execute(
            "UPDATE content_documents SET status = 'draft', publication_status = 'draft', updated_at = ? "
            "WHERE id = ?", (now_iso(), doc_id))
        log_activity(doc["module_key"], "content_unpublish", f"{doc['title']} (status: draft)", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menarik konten id=%s", doc_id)
        flash(MSG_CHANGE_FAILED, "error")
        return redirect(url_for("editor.edit", doc_id=doc_id))
    flash("Konten ditarik dari halaman terbit dan kembali menjadi draf.", "success")
    return redirect(url_for("editor.edit", doc_id=doc_id))


@bp.route("/<int:doc_id>/hapus", methods=["GET", "POST"])
@editor_required
def delete(doc_id):
    db = get_db()
    doc = _owned_or_404(db, doc_id)
    if request.method == "POST":
        if not _csrf_ok():
            return redirect(url_for("editor.delete", doc_id=doc_id))
        try:
            db.execute("DELETE FROM content_documents WHERE id = ?", (doc_id,))
            log_activity(doc["module_key"], "content_delete", doc["title"], commit=False)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Gagal menghapus konten id=%s", doc_id)
            flash(MSG_CHANGE_FAILED, "error")
            return redirect(url_for("editor.delete", doc_id=doc_id))
        flash("Konten dihapus.", "success")
        return redirect(url_for("editor.mine"))
    return render_template("editor/delete.html", page_title="Hapus konten", doc=doc,
                           status_labels=STATUS_LABELS)


# --------------------------------------------------------------------------
# Daftar dan baca
# --------------------------------------------------------------------------
def _page(raw):
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1


def _pager(endpoint, info, **params):
    page, pages = info["page"], info["pages"]
    shown = sorted({1, pages, page - 1, page, page + 1} & set(range(1, pages + 1)))
    numbers, prev = [], 0
    for n in shown:
        if n - prev > 1:
            numbers.append(None)
        numbers.append(n)
        prev = n
    clean = {k: v for k, v in params.items() if v}
    return {**info, "numbers": numbers,
            "url": lambda n: url_for(endpoint, **clean, **({"halaman": n} if n > 1 else {}))}


@bp.route("/saya")
@editor_required
def mine():
    db = get_db()
    is_admin = g.user["role"] == "admin"
    status_key = (request.args.get("status") or "").strip().lower()
    status = STATUS_FILTER.get(status_key)
    module_key = (request.args.get("aplikasi") or "").strip().lower()
    if module_key not in dict(module_choices()):
        module_key = ""
    clauses, params = [], []
    if not is_admin:
        clauses.append("d.author_id = ?")
        params.append(g.user["id"])
    if not is_admin:
        allowed_modules = [key for key, _label in module_choices()]
        marks = ",".join("?" for _ in allowed_modules)
        clauses.append(f"d.module_key IN ({marks})")
        params.extend(allowed_modules)
    if status:
        clauses.append("d.publication_status = ?")
        params.append(status)
    if module_key:
        clauses.append("d.module_key = ?")
        params.append(module_key)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    total = db.execute(f"SELECT COUNT(*) FROM content_documents d {where}", params).fetchone()[0]
    info = paginate(total, _page(request.args.get("halaman")), PER_PAGE)
    rows = [dict(r) for r in db.execute(
        "SELECT d.id, d.title, d.slug, d.module_key, d.status, d.publication_status, d.rejection_reason, "
        "d.moderation_status, d.moderation_reason, "
        "d.updated_at, d.published_at, u.full_name AS author_name "
        f"FROM content_documents d JOIN users u ON u.id = d.author_id {where} "
        "ORDER BY datetime(d.updated_at) DESC, d.id DESC LIMIT ? OFFSET ?",
        params + [info["per_page"], info["offset"]]).fetchall()] if total else []
    if is_admin:
        counts_where, counts_params = "", []
    else:
        allowed_modules = [key for key, _label in module_choices()]
        marks = ",".join("?" for _ in allowed_modules)
        counts_where = f"WHERE author_id = ? AND module_key IN ({marks}) "
        counts_params = [g.user["id"], *allowed_modules]
    counts = {r["status"]: r["n"] for r in db.execute(
        f"SELECT publication_status AS status, COUNT(*) AS n FROM content_documents "
        f"{counts_where}GROUP BY publication_status",
        counts_params)}
    return render_template(
        "editor/mine.html", page_title="Konten Saya" if not is_admin else "Kelola Konten", rows=rows, is_admin=is_admin,
        status_key=status_key if status else "", module_key=module_key, modules=module_choices(),
        counts=counts, module_name=module_name, status_labels=STATUS_LABELS,
        moderation_labels=MODERATION_LABELS,
        pager=_pager("editor.mine", info, status=status_key if status else "", aplikasi=module_key))


@bp.route("/admin")
@admin_required
def admin_reviews():
    rows = get_db().execute(
        "SELECT d.id, d.title, d.module_key, d.updated_at, u.full_name AS author_name "
        "FROM content_documents d JOIN users u ON u.id = d.author_id "
        "WHERE d.publication_status = 'pending' ORDER BY datetime(d.updated_at), d.id"
    ).fetchall()
    return render_template(
        "editor/reviews.html", page_title="Persetujuan Konten", rows=rows,
        module_name=module_name,
    )


@bp.route("/admin/<int:doc_id>/review", methods=["POST"])
@admin_required
def admin_review(doc_id):
    db = get_db()
    doc = db.execute(
        "SELECT id, author_id, module_key, title, publication_status FROM content_documents WHERE id = ?",
        (doc_id,),
    ).fetchone()
    if doc is None:
        abort(404)
    if not _csrf_ok():
        return redirect(url_for("editor.admin_reviews"))
    action = request.form.get("action")
    if action not in ("approve", "reject") or doc["publication_status"] != "pending":
        abort(400)
    reason = " ".join((request.form.get("rejection_reason") or "").split())[:500]
    if action == "reject" and not reason:
        flash(MSG_REJECTION_REASON_REQUIRED, "error")
        return redirect(url_for("editor.admin_reviews"))

    now = now_iso()
    approved = action == "approve"
    status = "approved" if approved else "rejected"
    try:
        cursor = db.execute(
            "UPDATE content_documents SET status = ?, publication_status = ?, rejection_reason = ?, "
            "slug = CASE WHEN ? = 1 THEN COALESCE(slug, ?) ELSE slug END, "
            "published_at = CASE WHEN ? = 1 THEN ? ELSE published_at END, updated_at = ? "
            "WHERE id = ? AND publication_status = 'pending'",
            ("published" if approved else "draft", status, None if approved else reason,
             1 if approved else 0, _make_slug(doc["title"], doc_id),
             1 if approved else 0, now, now, doc_id),
        )
        if cursor.rowcount != 1:
            abort(409)
        log_activity(
            doc["module_key"], f"content_{action}",
            f"Konten #{doc_id} {doc['title']} (status: {status})"
            + (f"; alasan: {reason}" if reason else ""), commit=False)
        notify(
            doc["author_id"], "Status pengajuan konten diperbarui",
            f"{doc['title']}: {'disetujui' if approved else 'ditolak'}."
            + (f" Alasan: {reason}" if reason else ""),
            link=url_for("editor.mine"), module=doc["module_key"], commit=False,
        )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Admin gagal meninjau konten id=%s", doc_id)
        flash(MSG_CHANGE_FAILED, "error")
        return redirect(url_for("editor.admin_reviews"))
    flash("Konten disetujui." if approved else "Konten ditolak.", "success")
    return redirect(url_for("editor.admin_reviews"))


@bp.route("/")
def index():
    db = get_db()
    module_key = (request.args.get("aplikasi") or "").strip().lower()
    if module_key not in dict(all_module_choices()):
        module_key = ""
    where, params = "WHERE d.publication_status = 'approved' AND d.moderation_status = 'visible'", []
    if module_key:
        where += " AND d.module_key = ?"
        params.append(module_key)
    total = db.execute(f"SELECT COUNT(*) FROM content_documents d {where}", params).fetchone()[0]
    info = paginate(total, _page(request.args.get("halaman")), PER_PAGE)
    rows = []
    if total:
        for r in db.execute(
                "SELECT d.id, d.title, d.slug, d.module_key, d.body_html, d.published_at, u.full_name AS author_name "
                f"FROM content_documents d JOIN users u ON u.id = d.author_id {where} "
                "ORDER BY datetime(d.published_at) DESC, d.id DESC LIMIT ? OFFSET ?",
                params + [info["per_page"], info["offset"]]):
            item = dict(r)
            item["excerpt"] = to_text(item.pop("body_html"), EXCERPT_CHARS)
            rows.append(item)
    return render_template("editor/index.html", page_title="Konten", rows=rows, module_key=module_key,
                           modules=all_module_choices(), module_name=module_name,
                           pager=_pager("editor.index", info, aplikasi=module_key))


@bp.route("/baca/<slug>")
def view(slug):
    db = get_db()
    row = db.execute(
        "SELECT d.*, u.full_name AS author_name FROM content_documents d JOIN users u ON u.id = d.author_id "
        "WHERE d.slug = ? AND d.publication_status = 'approved' AND d.moderation_status = 'visible'",
        (slug,)).fetchone()
    if row is None:
        abort(404)
    return render_template("editor/view.html", page_title=row["title"], doc=dict(row), preview=False,
                           module_name=module_name)


@bp.route("/<int:doc_id>/pratinjau")
@editor_required
def preview(doc_id):
    doc = _owned_or_404(get_db(), doc_id)
    return render_template("editor/view.html", page_title=f"Pratinjau: {doc['title']}", doc=doc, preview=True,
                           module_name=module_name, status_labels=STATUS_LABELS)


# --------------------------------------------------------------------------
# API (JSON): pratinjau tanpa menyimpan, unggah gambar
# --------------------------------------------------------------------------
def _json(status=200, **payload):
    resp = jsonify(ok=status < 400, **payload)
    resp.status_code = status
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _api_guard(json_body):
    """Pemeriksaan umum API: masuk, bukan lintas-situs, token CSRF di header. None bila lolos."""
    if g.get("user") is None:
        return _json(401, error=MSG_API_LOGIN_REQUIRED)
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        return _json(403, error=MSG_REQUEST_REJECTED)
    expected = session.get(CSRF_SESSION_KEY)
    sent = request.headers.get("X-CSRF-Token", "")
    if not expected or not hmac.compare_digest(str(expected), str(sent)):
        return _json(403, error=MSG_CSRF)
    if json_body and not request.is_json:
        return _json(415, error=MSG_JSON_REQUIRED)
    return None


@bp.route("/api/pratinjau", methods=["POST"])
def api_preview():
    bad = _api_guard(json_body=True)
    if bad:
        return bad
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _json(400, error=MSG_DATA_INVALID)
    try:
        html = sanitize_html(data.get("body_html", ""), image_ok=_image_ok(get_db()))
    except ContentTooLarge:
        return _json(413, error=MSG_BODY_LONG)
    return _json(200, html=html, empty=not _has_content(html))


@bp.route("/api/unggah", methods=["POST"])
def api_upload():
    bad = _api_guard(json_body=False)
    if bad:
        return bad
    cfg = media.limits()
    slack = 64 * 1024   # ruang untuk bagian multipart selain berkas
    declared = request.content_length
    if declared is not None and declared > cfg["max_bytes"] + slack:
        return _json(413, error=f"Ukuran gambar melebihi batas {media.human_size(cfg['max_bytes'])}.")
    try:  # Flask >= 3.1: batas per permintaan, sebelum isi dibaca
        request.max_content_length = cfg["max_bytes"] + slack
    except AttributeError:
        pass
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return _json(400, error=MSG_IMAGE_REQUIRED)
    try:
        data = media.read_limited(upload.stream, cfg["max_bytes"])
        saved = media.save_image(get_db(), g.user["id"], upload.filename, data)
    except media.UploadError as exc:
        return _json(exc.status, error=str(exc))
    except (sqlite3.Error, OSError):
        current_app.logger.exception("Unggah gambar gagal")
        return _json(500, error=MSG_IMAGE_SAVE_FAILED)
    log_activity("infosys", "media_upload", f"{saved['name']} ({saved['size']} byte)")
    return _json(201, url=url_for("editor.media_file", name=saved["name"]), name=saved["name"],
                 width=saved["width"], height=saved["height"])


@bp.route("/media/<name>")
def media_file(name):
    path = media.media_path(name)
    if path is None:
        abort(404)
    row = get_db().execute("SELECT mime_type FROM media_files WHERE stored_name = ?", (name,)).fetchone()
    if row is None:
        abort(404)
    resp = make_response(send_from_directory(media.upload_dir(), name, mimetype=row["mime_type"],
                                             conditional=True, max_age=31536000))
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return resp

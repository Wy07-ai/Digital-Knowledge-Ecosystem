"""E-Tutorial: daftar tutorial, langkah bernomor (stepper), bookmark, Tersimpan, ukuran font.

Use case (Blueprint 4.x): UC-ET-01 menelusuri daftar tutorial, UC-ET-02 mengikuti langkah
(Step 1, 2, dst.), UC-ET-03 menyalin snippet kode (static/js/copy.js), UC-ET-04 bookmark
(Member), UC-ET-05 ukuran font bacaan.

Aturan penting:
  * Isi tutorial dan kode berasal dari database, jadi SELALU lewat autoescape Jinja. Template
    modul ini tidak boleh memakai |safe, Markup, atau {% autoescape false %} (dijaga oleh tes).
  * Satu langkah = satu URL (/tutorial/<slug>/langkah/<n>), sehingga tombol Kembali browser,
    tautan yang dibagikan, dan Smart Landing (last_path) semuanya membawa ke langkah yang sama.
  * Ukuran font (sm | md | lg) disimpan di module_settings (module_key = 'etutorial',
    setting_key = 'font_size') untuk Member. Guest tidak punya baris di tabel itu (user_id wajib),
    jadi pilihannya disimpan di cookie peramban.
"""
import re
import secrets
import sqlite3

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..editor import media
from ..editor.access import editor_required
from ..editor.media import UploadError
from ..editor.sanitizer import (
    ContentTooLarge, FONT_CHOICES, MEDIA_NAME_RE, MEDIA_URL_PREFIX, SIZE_CHOICES, sanitize_html, to_text,
)
from ..search import related_for
from ..messages import MSG_CHANGE_FAILED, MSG_REJECTION_REASON_REQUIRED
from ..progress import tutorial_progress
from ..ratings import apply_rating, rating_select, save_rating, user_rating, validate_rating
from ..module_settings import MSG_SAVE_FAILED, get_setting, set_setting
from ..pagination import build_pager
from ..utils import (MSG_CSRF, admin_required, csrf_valid, is_safe_next, log_activity, login_required, now_iso,
                     notify, slugify)
from . import bp

DIFFICULTIES = (("mudah", "Mudah"), ("menengah", "Menengah"), ("sulit", "Sulit"))
DIFFICULTY_LABEL = dict(DIFFICULTIES)

# Ukuran huruf bacaan: nilai tersimpan -> label. "md" = 16 px (teks dasar Blueprint 5.4).
FONT_CHOICES = (("sm", "Kecil"), ("md", "Sedang"), ("lg", "Besar"))
FONT_LABEL = dict(FONT_CHOICES)
DEFAULT_FONT = "md"
MODULE_KEY = "etutorial"
LIST_PER_PAGE = 9
SETTING_FONT = "font_size"
FONT_COOKIE = "dke_et_font"  # hanya untuk Guest
FONT_COOKIE_MAX_AGE = 60 * 60 * 24 * 365

_LANG_OK = re.compile(r"^[a-z0-9+#.\-]{1,20}$")
MAX_TUTORIAL_TITLE = 150
MAX_TUTORIAL_SUMMARY = 500
MAX_TUTORIAL_BODY = 200_000
MAX_STEP_CODE = 30_000
PUBLICATION_LABELS = {
    "draft": "Draf",
    "pending": "Menunggu Persetujuan",
    "approved": "Terbit",
    "rejected": "Ditolak",
}


# --------------------------------------------------------------------------
# Pembantu data
# --------------------------------------------------------------------------
def _tutorial_query(extra_join="", where="WHERE t.publication_status = 'approved' AND t.moderation_status = 'visible'"):
    """SELECT tutorial + kategori + jumlah langkah. Parameter fungsi ini hanya konstanta kode."""
    return f"""
    SELECT t.*, c.name AS category_name, c.slug AS category_slug,
           (SELECT COUNT(*) FROM tutorial_steps s WHERE s.tutorial_id = t.id) AS step_count,
           {rating_select("tutorial", "t.id")}
      FROM tutorials t
      LEFT JOIN categories c ON c.id = t.category_id{extra_join}
     {where}
    """


def _tutorial_view(row):
    tutorial = dict(row)
    tutorial["cover_url"] = _safe_tutorial_cover(tutorial.get("cover_url"))
    tutorial["difficulty_label"] = DIFFICULTY_LABEL.get(
        tutorial["difficulty"], str(tutorial["difficulty"] or "").title())
    return apply_rating(tutorial)


def _safe_tutorial_cover(value):
    if not value or not value.startswith(MEDIA_URL_PREFIX):
        return None
    name = value[len(MEDIA_URL_PREFIX):]
    return value if MEDIA_NAME_RE.fullmatch(name) else None


def get_tutorial(slug):
    row = get_db().execute(
        _tutorial_query(
            where="WHERE t.slug = ? AND t.publication_status = 'approved' AND t.moderation_status = 'visible'"
        ), (slug,)
    ).fetchone()
    return _tutorial_view(row) if row else None


def get_steps(tutorial_id):
    return get_db().execute(
        "SELECT id, step_no, title, body, code_snippet, code_language "
        "FROM tutorial_steps WHERE tutorial_id = ? ORDER BY step_no ASC, id ASC",
        (tutorial_id,),
    ).fetchall()


def is_bookmarked(user_id, tutorial_id):
    return get_db().execute(
        "SELECT 1 FROM tutorial_bookmarks WHERE user_id = ? AND tutorial_id = ?",
        (user_id, tutorial_id),
    ).fetchone() is not None


def paragraphs(text):
    """Teks polos -> daftar paragraf (dipisah baris kosong). Tiap paragraf tetap teks biasa
    yang di-escape oleh Jinja; tidak ada HTML yang dibangun di sini."""
    if not text:
        return []
    return [p.strip() for p in re.split(r"\n\s*\n", str(text)) if p.strip()]


def clean_language(value):
    """Nama bahasa kode aman untuk atribut kelas dan label; selain itu None."""
    value = (value or "").strip().lower()
    return value if _LANG_OK.match(value) else None


def format_minutes(minutes):
    """20 -> '20 menit', 75 -> '1 jam 15 menit', None -> ''."""
    if not minutes:
        return ""
    minutes = int(minutes)
    if minutes < 60:
        return f"{minutes} menit"
    hours, rest = divmod(minutes, 60)
    return f"{hours} jam {rest} menit" if rest else f"{hours} jam"


# --------------------------------------------------------------------------
# Pengaturan ukuran font (UC-ET-05)
# --------------------------------------------------------------------------
def get_font_size():
    """Ukuran font aktif: Member dari module_settings, Guest dari cookie, selain itu 'md'."""
    if g.get("user") is not None:
        value = get_setting(g.user["id"], MODULE_KEY, SETTING_FONT)
    else:
        value = request.cookies.get(FONT_COOKIE)
    return value if value in FONT_LABEL else DEFAULT_FONT


def save_font_size(user_id, font):
    set_setting(user_id, MODULE_KEY, SETTING_FONT, font, commit=False)
    log_activity(MODULE_KEY, "etutorial_settings", f"Ukuran huruf bacaan: {FONT_LABEL[font].lower()}", commit=False)
    get_db().commit()


# --------------------------------------------------------------------------
# Daftar tutorial (UC-ET-01)
# --------------------------------------------------------------------------
@bp.route("/")
def index():
    db = get_db()
    rows = db.execute(_tutorial_query() + " ORDER BY datetime(t.created_at) DESC, t.id DESC").fetchall()
    everything = [_tutorial_view(r) for r in rows]

    categories = db.execute(
        "SELECT name, slug FROM categories WHERE module_key = ? ORDER BY name COLLATE NOCASE",
        (MODULE_KEY,),
    ).fetchall()
    category_slugs = {c["slug"] for c in categories}

    req_cat = (request.args.get("kategori") or "").strip().lower()
    req_diff = (request.args.get("tingkat") or "").strip().lower()
    req_sort = (request.args.get("urut") or "").strip().lower()
    category = req_cat if req_cat in category_slugs else None
    difficulty = req_diff if req_diff in DIFFICULTY_LABEL else None
    sort = req_sort if req_sort == "disukai" else "terbaru"
    unknown_filter = (bool(req_cat) and category is None) or (bool(req_diff) and difficulty is None)
    unknown_sort = bool(req_sort) and req_sort != "disukai"

    def matches(t, cat, diff):
        return (cat is None or t["category_slug"] == cat) and (diff is None or t["difficulty"] == diff)

    # Angka di tiap tombol filter = hasil bila tombol itu dipilih bersama filter lain yang aktif.
    cat_counts = {c["slug"]: sum(1 for t in everything if matches(t, c["slug"], difficulty)) for c in categories}
    diff_counts = {key: sum(1 for t in everything if matches(t, category, key)) for key, _ in DIFFICULTIES}
    filtered_tutorials = [t for t in everything if matches(t, category, difficulty)]
    if sort == "disukai":
        filtered_tutorials.sort(key=lambda t: (
            0 if t.get("rating_count") else 1,
            -(t.get("rating_avg") or 0),
            -(t.get("rating_count") or 0),
            -t["id"],
        ))
    pager = build_pager(
        len(filtered_tutorials), request.args.get("halaman"), LIST_PER_PAGE,
        "etutorial.index", kategori=category, tingkat=difficulty,
        urut="disukai" if sort == "disukai" else None,
    )
    tutorials = filtered_tutorials[pager["offset"]:pager["offset"] + pager["per_page"]]
    popular = []
    if sort == "terbaru" and not category and not difficulty and pager["page"] == 1:
        popular = sorted(
            (t for t in everything if t.get("rating_count")),
            key=lambda t: (-(t.get("rating_avg") or 0), -(t.get("rating_count") or 0), -t["id"]),
        )[:4]

    saved_ids = set()
    if g.user is not None:
        saved_ids = {
            r["tutorial_id"] for r in db.execute(
                "SELECT tutorial_id FROM tutorial_bookmarks WHERE user_id = ?", (g.user["id"],))
        }
    return render_template(
        "etutorial/index.html",
        page_title="Daftar Tutorial",
        tutorials=tutorials,
        total_count=len(everything),
        pager=pager,
        categories=categories,
        difficulties=DIFFICULTIES,
        category=category,
        difficulty=difficulty,
        sort=sort,
        unknown_filter=unknown_filter,
        unknown_sort=unknown_sort,
        popular=popular,
        cat_counts=cat_counts,
        diff_counts=diff_counts,
        all_cat_count=sum(1 for t in everything if matches(t, None, difficulty)),
        all_diff_count=sum(1 for t in everything if matches(t, category, None)),
        saved_ids=saved_ids,
        progress_map=_progress_map(tutorials),
        format_minutes=format_minutes,
    )


# --------------------------------------------------------------------------
# Halaman tutorial: satu kolom, satu langkah per halaman (UC-ET-02, UC-ET-03)
# --------------------------------------------------------------------------
def _bookmarked(tut):
    return g.user is not None and is_bookmarked(g.user["id"], tut["id"])


def _progress_map(tutorials):
    if g.user is None:
        return {}
    return {t["id"]: tutorial_progress(g.user["id"], t["id"]) for t in tutorials}


def _remember_step(tutorial_id, step_id):
    """Best-effort: halaman baca tetap terbuka walau penyimpanan gagal."""
    db = get_db()
    try:
        db.execute("INSERT INTO tutorial_last_step (user_id, tutorial_id, step_id) VALUES (?, ?, ?) "
                   "ON CONFLICT (user_id, tutorial_id) DO UPDATE SET step_id = excluded.step_id",
                   (g.user["id"], tutorial_id, step_id))
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.warning("Gagal mencatat langkah terakhir tutorial=%s", tutorial_id)


@bp.route("/tutorial/<slug>/langkah/<int:step_no>/selesai", methods=["POST"])
@login_required
def complete_step(slug, step_no):
    tut = get_tutorial(slug)
    if tut is None:
        abort(404)
    steps = get_steps(tut["id"])
    if not 1 <= step_no <= len(steps):
        abort(404)
    target = url_for("etutorial.tutorial", slug=slug, step_no=step_no)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)
    action = request.form.get("action")
    if action not in ("done", "undo"):
        abort(400)
    db = get_db()
    try:
        sql = ("INSERT OR IGNORE INTO tutorial_step_progress (user_id, step_id) VALUES (?, ?)" if action == "done"
               else "DELETE FROM tutorial_step_progress WHERE user_id = ? AND step_id = ?")
        db.execute(sql, (g.user["id"], steps[step_no - 1]["id"]))
        db.commit()
        flash("Langkah ditandai selesai." if action == "done" else "Tanda selesai dibatalkan.", "success")
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan progres tutorial=%s", tut["id"])
        flash(MSG_CHANGE_FAILED, "error")
    return redirect(target)


@bp.route("/tutorial/<slug>", defaults={"step_no": 1})
@bp.route("/tutorial/<slug>/langkah/<int:step_no>")
def tutorial(slug, step_no):
    tut = get_tutorial(slug)
    if tut is None:
        abort(404)
    steps = get_steps(tut["id"])
    total = len(steps)

    if total == 0:
        return render_template(
            "etutorial/tutorial.html", page_title=tut["title"], tutorial=tut, steps=[], step=None,
            total=0, current=0, percent=0, bookmarked=_bookmarked(tut), font=get_font_size(),
            format_minutes=format_minutes, related_items=related_for("tutorial", tut["id"]),
            rating=user_rating(get_db(), g.user["id"] if g.user else None, "tutorial", tut["id"]),
        )
    if step_no < 1 or step_no > total:  # langkah di luar rentang -> langkah terdekat yang ada
        return redirect(url_for("etutorial.tutorial", slug=slug, step_no=max(1, min(step_no, total))))

    step = dict(steps[step_no - 1])
    progress = None
    if g.user is not None:
        # /tutorial/<slug> tanpa nomor hanya pintu masuk; yang dicatat adalah halaman langkah.
        if "/langkah/" in request.path:
            _remember_step(tut["id"], step["id"])
        progress = tutorial_progress(g.user["id"], tut["id"])
    step["paragraphs"] = paragraphs(step["body"])
    step["language"] = clean_language(step["code_language"])
    return render_template(
        "etutorial/tutorial.html",
        page_title=f"{tut['title']} · Langkah {step_no}",
        tutorial=tut,
        steps=steps,
        step=step,
        total=total,
        current=step_no,
        percent=round(step_no * 100 / total),
        progress=progress,
        bookmarked=_bookmarked(tut),
        font=get_font_size(),
        format_minutes=format_minutes,
        related_items=related_for("tutorial", tut["id"]),
        rating=user_rating(get_db(), g.user["id"] if g.user else None, "tutorial", tut["id"]),
    )


@bp.route("/tutorial/<slug>/nilai", methods=["POST"])
@login_required
def rate_tutorial(slug):
    tut = get_tutorial(slug)
    if tut is None:
        abort(404)
    step_no = request.form.get("step_no", type=int)
    target = url_for("etutorial.tutorial", slug=slug, step_no=step_no) if step_no else url_for("etutorial.tutorial", slug=slug)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)
    stars, comment, error = validate_rating(request.form.get("stars"), request.form.get("comment"))
    if error:
        flash(error, "error")
        return redirect(target)
    db = get_db()
    try:
        save_rating(db, g.user["id"], "tutorial", tut["id"], stars, comment, now_iso())
        log_activity(MODULE_KEY, "rate_tutorial", tut["title"], commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan penilaian tutorial=%s", tut["id"])
        flash(MSG_CHANGE_FAILED, "error")
        return redirect(target)
    flash("Penilaian tersimpan.", "success")
    return redirect(target)


# --------------------------------------------------------------------------
# Bookmark (UC-ET-04) dan halaman Tersimpan
# --------------------------------------------------------------------------
@bp.route("/tutorial/<slug>/simpan", methods=["POST"])
@login_required
def bookmark(slug):
    tut = get_tutorial(slug)
    if tut is None:
        abort(404)
    back = request.form.get("next", "")
    target = back if is_safe_next(back) else url_for("etutorial.tutorial", slug=slug)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)

    action = request.form.get("action", "add")
    if action not in ("add", "remove"):
        abort(400)
    user_id = g.user["id"]
    db = get_db()
    try:
        if action == "add":
            cur = db.execute(
                "INSERT OR IGNORE INTO tutorial_bookmarks (user_id, tutorial_id, created_at) VALUES (?, ?, ?)",
                (user_id, tut["id"], now_iso()),
            )
            changed = cur.rowcount == 1
            if changed:
                log_activity(MODULE_KEY, "bookmark", tut["title"], commit=False)
            db.commit()
            flash("Tutorial disimpan ke Tersimpan." if changed else "Tutorial ini sudah ada di Tersimpan.",
                  "success" if changed else "info")
        else:
            cur = db.execute(
                "DELETE FROM tutorial_bookmarks WHERE user_id = ? AND tutorial_id = ?", (user_id, tut["id"]))
            changed = cur.rowcount == 1
            if changed:
                log_activity(MODULE_KEY, "unbookmark", tut["title"], commit=False)
            db.commit()
            flash("Tutorial dihapus dari Tersimpan." if changed else "Tutorial ini belum ada di Tersimpan.",
                  "success" if changed else "info")
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal mengubah tutorial tersimpan user_id=%s tutorial=%s", user_id, tut["id"])
        flash(MSG_CHANGE_FAILED, "error")
    return redirect(target)


@bp.route("/tersimpan")
@login_required
def saved():
    rows = get_db().execute(
        _tutorial_query(
            extra_join=" JOIN tutorial_bookmarks b ON b.tutorial_id = t.id",
            where="WHERE b.user_id = ? AND t.publication_status = 'approved'",
        ) + " ORDER BY datetime(b.created_at) DESC, t.id DESC",
        (g.user["id"],),
    ).fetchall()
    tutorials = [_tutorial_view(r) for r in rows]
    return render_template(
        "etutorial/saved.html", page_title="Tersimpan",
        tutorials=tutorials, progress_map=_progress_map(tutorials), format_minutes=format_minutes,
    )


# --------------------------------------------------------------------------
# Pengaturan: ukuran font bacaan (UC-ET-05)
# --------------------------------------------------------------------------
def set_font_cookie(response, font):
    """Pasang cookie ukuran huruf untuk Guest (Member memakai pengaturan akun)."""
    response.set_cookie(FONT_COOKIE, font, max_age=FONT_COOKIE_MAX_AGE, samesite="Lax", httponly=True,
                        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")))
    return response


@bp.route("/pengaturan", methods=["GET", "POST"])
def settings():
    """Alamat lama: ukuran huruf tutorial kini ada di Pengaturan > Tampilan (308 menjaga metode POST)."""
    return redirect(url_for("main.settings_section", section="tampilan", _anchor="ukuran-huruf-tutorial"), code=308)


# --------------------------------------------------------------------------
# CMS tutorial dan langkah (Editor Konten Terpadu)
# --------------------------------------------------------------------------
def _creator_tutorial_or_404(tutorial_id):
    row = get_db().execute("SELECT * FROM tutorials WHERE id = ?", (tutorial_id,)).fetchone()
    if row is None or (g.user["role"] != "admin" and row["creator_id"] != g.user["id"]):
        abort(404)
    return dict(row)


def _tutorial_form_values(tutorial=None):
    return {
        "title": tutorial["title"] if tutorial else "",
        "summary": tutorial["summary"] if tutorial else "",
        "category_id": str(tutorial["category_id"] or "") if tutorial else "",
        "difficulty": tutorial["difficulty"] if tutorial else DIFFICULTIES[0][0],
        "est_minutes": str(tutorial["est_minutes"] or "") if tutorial else "",
    }


def _read_tutorial_form():
    values = {
        "title": " ".join((request.form.get("title") or "").split()),
        "summary": (request.form.get("summary") or "").strip(),
        "category_id": (request.form.get("category_id") or "").strip(),
        "difficulty": (request.form.get("difficulty") or "").strip(),
        "est_minutes": (request.form.get("est_minutes") or "").strip(),
    }
    errors = {}
    if not values["title"]:
        errors["title"] = "Judul tutorial belum diisi. Masukkan judul tutorial terlebih dulu."
    elif len(values["title"]) > MAX_TUTORIAL_TITLE:
        errors["title"] = f"Judul maksimal {MAX_TUTORIAL_TITLE} karakter."
    if len(values["summary"]) > MAX_TUTORIAL_SUMMARY:
        errors["summary"] = f"Ringkasan maksimal {MAX_TUTORIAL_SUMMARY} karakter."
    categories = get_db().execute(
        "SELECT id FROM categories WHERE module_key = ?", (MODULE_KEY,)
    ).fetchall()
    if values["category_id"] not in {str(row["id"]) for row in categories}:
        errors["category_id"] = "Pilih kategori E-Tutorial yang tersedia."
    if values["difficulty"] not in DIFFICULTY_LABEL:
        errors["difficulty"] = "Pilih tingkat kesulitan yang tersedia."
    duration = values["est_minutes"]
    if duration and (not duration.isdigit() or len(duration) > 3 or not 1 <= int(duration) <= 999):
        errors["est_minutes"] = "Perkiraan waktu harus berupa angka antara 1 dan 999 menit."
    else:
        values["est_minutes"] = int(duration) if duration else None
    return values, errors


def _tutorial_slug(title, tutorial_id):
    return f"{slugify(title, 55) or 'tutorial'}-{tutorial_id}"


def _save_tutorial_thumbnail(upload, current_url=None, remove=False):
    if remove:
        return None
    if upload is None or not upload.filename:
        return current_url
    data = media.read_limited(upload.stream, media.limits()["max_bytes"])
    saved = media.save_image(get_db(), g.user["id"], upload.filename, data)
    return url_for("editor.media_file", name=saved["name"])


def _tutorial_cms_render(tutorial=None, values=None, errors=None, status=200):
    db = get_db()
    categories = db.execute(
        "SELECT id, name FROM categories WHERE module_key = ? ORDER BY name COLLATE NOCASE",
        (MODULE_KEY,),
    ).fetchall()
    steps = get_steps(tutorial["id"]) if tutorial else []
    cfg = media.limits()
    return render_template(
        "etutorial/tutorial_edit.html", page_title="Kelola Tutorial",
        tutorial=tutorial, values=values or _tutorial_form_values(tutorial), errors=errors or {},
        categories=categories, difficulties=DIFFICULTIES, steps=steps,
        status_labels=PUBLICATION_LABELS, image_accept=media.ACCEPT_ATTR,
        max_image_label=media.human_size(cfg["max_bytes"]),
        current_cover_url=_safe_tutorial_cover(tutorial.get("cover_url")) if tutorial else None,
    ), status


def _tutorials_for_creator(db, user):
    if user["role"] == "admin":
        where, params = "", ()
    else:
        where, params = "WHERE t.creator_id = ?", (user["id"],)
    return db.execute(
        "SELECT t.id, t.title, t.slug, t.summary, t.publication_status, t.rejection_reason, "
        "t.moderation_status, t.moderation_reason, t.created_at, "
        "(SELECT COUNT(*) FROM tutorial_steps s WHERE s.tutorial_id = t.id) AS step_count "
        f"FROM tutorials t {where} ORDER BY t.id DESC",
        params,
    ).fetchall()


@bp.route("/kreator/tutorial")
@editor_required("etutorial")
def creator_tutorials():
    return render_template(
        "etutorial/tutorial_mine.html", page_title="Kelola Tutorial",
        tutorials=_tutorials_for_creator(get_db(), g.user), status_labels=PUBLICATION_LABELS,
    )


@bp.route("/kreator/tutorial/baru", methods=["GET", "POST"])
@editor_required("etutorial")
def creator_new_tutorial():
    if request.method == "GET":
        return _tutorial_cms_render()
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("etutorial.creator_new_tutorial"))
    if request.form.get("action", "save") != "save":
        abort(400)
    values, errors = _read_tutorial_form()
    cover_url = None
    if not errors:
        try:
            cover_url = _save_tutorial_thumbnail(request.files.get("thumbnail"))
        except UploadError as exc:
            errors["thumbnail"] = str(exc)
    if errors:
        return _tutorial_cms_render(values=values, errors=errors, status=400)

    db = get_db()
    try:
        cursor = db.execute(
            "INSERT INTO tutorials (category_id, title, slug, summary, difficulty, est_minutes, "
            "creator_id, cover_url, publication_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft')",
            (int(values["category_id"]), values["title"],
             f"draft-{g.user['id']}-{secrets.token_hex(6)}", values["summary"], values["difficulty"],
             values["est_minutes"], g.user["id"], cover_url),
        )
        tutorial_id = cursor.lastrowid
        db.execute("UPDATE tutorials SET slug = ? WHERE id = ?",
                   (_tutorial_slug(values["title"], tutorial_id), tutorial_id))
        log_activity(MODULE_KEY, "creator_tutorial_create",
                     f"Tutorial #{tutorial_id} berstatus draft", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal membuat tutorial creator_id=%s", g.user["id"])
        flash(MSG_SAVE_FAILED, "error")
        return _tutorial_cms_render(values=values, status=500)
    flash("Draft tutorial dibuat. Tambahkan langkah sebelum mengajukan.", "success")
    return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))


@bp.route("/kreator/tutorial/<int:tutorial_id>/sunting", methods=["GET", "POST"])
@editor_required("etutorial")
def creator_edit_tutorial(tutorial_id):
    tutorial = _creator_tutorial_or_404(tutorial_id)
    if request.method == "GET":
        return _tutorial_cms_render(tutorial=tutorial)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))
    action = request.form.get("action", "save")
    if action not in ("save", "submit", "publish"):
        abort(400)
    values, errors = _read_tutorial_form()
    publish = action in ("submit", "publish")
    if publish and tutorial["moderation_status"] != "visible":
        flash("Tutorial yang dimoderasi admin hanya dapat ditampilkan kembali oleh admin.", "error")
        return redirect(url_for("etutorial.creator_tutorials"))
    if publish and not get_steps(tutorial_id):
        errors["steps"] = "Tambahkan minimal satu langkah sebelum menerbitkan tutorial."
    cover_url = tutorial["cover_url"]
    if not errors:
        try:
            cover_url = _save_tutorial_thumbnail(
                request.files.get("thumbnail"), cover_url,
                remove=request.form.get("remove_thumbnail") == "1",
            )
        except UploadError as exc:
            errors["thumbnail"] = str(exc)
    if errors:
        return _tutorial_cms_render(tutorial=tutorial, values=values, errors=errors, status=400)

    db = get_db()
    publication_status = "approved" if publish else "draft"
    try:
        db.execute(
            "UPDATE tutorials SET category_id = ?, title = ?, summary = ?, difficulty = ?, est_minutes = ?, "
            "cover_url = ?, publication_status = ?, rejection_reason = NULL "
            "WHERE id = ? AND (creator_id = ? OR ? = 'admin')",
            (int(values["category_id"]), values["title"], values["summary"], values["difficulty"],
             values["est_minutes"], cover_url, publication_status, tutorial_id, g.user["id"], g.user["role"]),
        )
        log_activity(MODULE_KEY, "creator_tutorial_publish" if publish else "creator_tutorial_edit",
                     f"Tutorial #{tutorial_id} berstatus {publication_status}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan tutorial id=%s", tutorial_id)
        flash(MSG_SAVE_FAILED, "error")
        return _tutorial_cms_render(tutorial=tutorial, values=values, status=500)
    flash("Tutorial berhasil diterbitkan." if publish else "Draft tutorial disimpan.", "success")
    return redirect(url_for("etutorial.creator_tutorials"))


def _content_image_checker(db):
    cache = {}

    def exists(name):
        if name not in cache:
            cache[name] = db.execute(
                "SELECT 1 FROM media_files WHERE stored_name = ?", (name,)
            ).fetchone() is not None
        return cache[name]

    return exists


def _step_form_values(step=None):
    return {
        "title": step["title"] if step else "",
        "body": step["body"] if step else "",
        "code_snippet": step["code_snippet"] if step else "",
        "code_language": step["code_language"] if step else "python",
    }


def _read_step_form(db):
    values = {
        "title": " ".join((request.form.get("title") or "").split()),
        "body": request.form.get("body_html") or "",
        "code_snippet": (request.form.get("code_snippet") or "").strip(),
        "code_language": (request.form.get("code_language") or "").strip().lower(),
    }
    errors = {}
    if not values["title"]:
        errors["title"] = "Judul langkah belum diisi. Masukkan judul langkah terlebih dulu."
    elif len(values["title"]) > 150:
        errors["title"] = "Judul langkah maksimal 150 karakter."
    try:
        values["body"] = sanitize_html(values["body"], image_ok=_content_image_checker(db))
    except ContentTooLarge:
        values["body"] = ""
        errors["body"] = "Isi langkah terlalu panjang."
    if len(values["body"]) > MAX_TUTORIAL_BODY:
        errors["body"] = "Isi langkah maksimal 200.000 karakter."
    if not to_text(values["body"]) and "<img " not in values["body"] and not values["code_snippet"]:
        errors["body"] = "Isi langkah belum diisi. Tambahkan teks, gambar, atau kode."
    if len(values["code_snippet"]) > MAX_STEP_CODE:
        errors["code_snippet"] = "Kode langkah maksimal 30.000 karakter."
    if values["code_language"] and not clean_language(values["code_language"]):
        errors["code_language"] = "Nama bahasa kode belum sesuai. Pilih bahasa yang tersedia."
    return values, errors


def _step_editor_render(tutorial, values=None, errors=None, step=None, status=200):
    cfg = media.limits()
    values = values or _step_form_values(step)
    if values.get("body"):
        values = dict(values)
        values["body"] = sanitize_html(
            values["body"], image_ok=_content_image_checker(get_db())
        )
    return render_template(
        "etutorial/step_edit.html", page_title="Langkah Tutorial",
        tutorial=tutorial, step=step, values=values, errors=errors or [],
        fonts=FONT_CHOICES, sizes=SIZE_CHOICES,
        image_accept=media.ACCEPT_ATTR, max_image_bytes=cfg["max_bytes"],
        max_image_label=media.human_size(cfg["max_bytes"]),
    ), status


def _mark_tutorial_draft(db, tutorial_id):
    row = db.execute(
        "SELECT publication_status FROM tutorials WHERE id = ?", (tutorial_id,)
    ).fetchone()
    db.execute(
        "UPDATE tutorials SET publication_status = 'draft', rejection_reason = NULL WHERE id = ?",
        (tutorial_id,),
    )
    if row and row["publication_status"] != "draft":
        log_activity(
            MODULE_KEY, "creator_tutorial_status",
            f"Tutorial #{tutorial_id}: {row['publication_status']} -> draft", commit=False)


@bp.route("/kreator/tutorial/<int:tutorial_id>/langkah/baru", methods=["GET", "POST"])
@editor_required("etutorial")
def creator_new_step(tutorial_id):
    tutorial = _creator_tutorial_or_404(tutorial_id)
    if request.method == "GET":
        return _step_editor_render(tutorial)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))
    values, errors = _read_step_form(get_db())
    if errors:
        return _step_editor_render(tutorial, values=values, errors=errors, status=400)
    db = get_db()
    try:
        step_no = db.execute(
            "SELECT COALESCE(MAX(step_no), 0) + 1 FROM tutorial_steps WHERE tutorial_id = ?",
            (tutorial_id,),
        ).fetchone()[0]
        db.execute(
            "INSERT INTO tutorial_steps (tutorial_id, step_no, title, body, code_snippet, code_language) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (tutorial_id, step_no, values["title"], values["body"], values["code_snippet"] or None,
             values["code_language"] or None),
        )
        _mark_tutorial_draft(db, tutorial_id)
        log_activity(MODULE_KEY, "creator_tutorial_step_create",
                     f"Langkah {step_no} tutorial #{tutorial_id}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menambah langkah tutorial_id=%s", tutorial_id)
        flash(MSG_SAVE_FAILED, "error")
        return _step_editor_render(tutorial, values=values, status=500)
    flash("Langkah tutorial disimpan.", "success")
    return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))


@bp.route("/kreator/tutorial/<int:tutorial_id>/langkah/<int:step_id>/sunting", methods=["GET", "POST"])
@editor_required("etutorial")
def creator_edit_step(tutorial_id, step_id):
    tutorial = _creator_tutorial_or_404(tutorial_id)
    row = get_db().execute(
        "SELECT * FROM tutorial_steps WHERE id = ? AND tutorial_id = ?", (step_id, tutorial_id)
    ).fetchone()
    if row is None:
        abort(404)
    step = dict(row)
    if request.method == "GET":
        return _step_editor_render(tutorial, step=step)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("etutorial.creator_edit_step", tutorial_id=tutorial_id, step_id=step_id))
    values, errors = _read_step_form(get_db())
    if errors:
        return _step_editor_render(tutorial, step=step, values=values, errors=errors, status=400)
    db = get_db()
    try:
        db.execute(
            "UPDATE tutorial_steps SET title = ?, body = ?, code_snippet = ?, code_language = ? "
            "WHERE id = ? AND tutorial_id = ?",
            (values["title"], values["body"], values["code_snippet"] or None,
             values["code_language"] or None, step_id, tutorial_id),
        )
        _mark_tutorial_draft(db, tutorial_id)
        log_activity(MODULE_KEY, "creator_tutorial_step_edit",
                     f"Mengubah langkah #{step_id} tutorial #{tutorial_id}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan langkah id=%s", step_id)
        flash(MSG_SAVE_FAILED, "error")
        return _step_editor_render(tutorial, step=step, values=values, status=500)
    flash("Perubahan langkah disimpan.", "success")
    return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))


def _renumber_steps(db, steps):
    db.execute("UPDATE tutorial_steps SET step_no = -step_no WHERE tutorial_id = ?",
               (steps[0]["tutorial_id"],))
    for step_no, step in enumerate(steps, 1):
        db.execute("UPDATE tutorial_steps SET step_no = ? WHERE id = ?", (step_no, step["id"]))


@bp.route("/kreator/tutorial/<int:tutorial_id>/langkah/<int:step_id>/geser/<direction>", methods=["POST"])
@editor_required("etutorial")
def creator_move_step(tutorial_id, step_id, direction):
    _creator_tutorial_or_404(tutorial_id)
    if direction not in ("naik", "turun"):
        abort(400)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))
    db = get_db()
    steps = [dict(row) for row in db.execute(
        "SELECT id, tutorial_id FROM tutorial_steps WHERE tutorial_id = ? ORDER BY step_no, id",
        (tutorial_id,),
    ).fetchall()]
    index = next((i for i, step in enumerate(steps) if step["id"] == step_id), None)
    if index is None:
        abort(404)
    other = index - 1 if direction == "naik" else index + 1
    if 0 <= other < len(steps):
        steps[index], steps[other] = steps[other], steps[index]
        try:
            _renumber_steps(db, steps)
            _mark_tutorial_draft(db, tutorial_id)
            log_activity(MODULE_KEY, "creator_tutorial_step_move",
                         f"Mengurutkan langkah tutorial #{tutorial_id}", commit=False)
            db.commit()
        except sqlite3.Error:
            db.rollback()
            current_app.logger.exception("Gagal mengurutkan langkah tutorial_id=%s", tutorial_id)
            flash(MSG_CHANGE_FAILED, "error")
    return redirect(url_for("etutorial.creator_edit_tutorial", tutorial_id=tutorial_id))


@bp.route("/admin/tutorial")
@admin_required
def admin_tutorial_reviews():
    rows = get_db().execute(
        "SELECT t.id, t.title, t.summary, t.cover_url, t.created_at, c.name AS category_name, "
        "u.full_name AS creator_name, "
        "(SELECT COUNT(*) FROM tutorial_steps s WHERE s.tutorial_id = t.id) AS step_count "
        "FROM tutorials t LEFT JOIN categories c ON c.id = t.category_id "
        "LEFT JOIN users u ON u.id = t.creator_id "
        "WHERE t.publication_status = 'pending' ORDER BY t.id",
    ).fetchall()
    return render_template(
        "etutorial/tutorial_reviews.html", page_title="Persetujuan Tutorial",
        tutorials=rows,
    )


@bp.route("/admin/tutorial/<int:tutorial_id>", methods=["POST"])
@admin_required
def admin_review_tutorial(tutorial_id):
    db = get_db()
    tutorial = db.execute(
        "SELECT id, title, creator_id, publication_status FROM tutorials WHERE id = ?",
        (tutorial_id,),
    ).fetchone()
    if tutorial is None:
        abort(404)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("etutorial.admin_tutorial_reviews"))
    action = request.form.get("action")
    reason = " ".join((request.form.get("rejection_reason") or "").split())[:500]
    if tutorial["publication_status"] != "pending" or action not in ("approve", "reject"):
        abort(400)
    if action == "approve" and not get_steps(tutorial_id):
        flash("Tutorial harus memiliki minimal satu langkah sebelum disetujui.", "error")
        return redirect(url_for("etutorial.admin_tutorial_reviews"))
    if action == "reject" and not reason:
        flash(MSG_REJECTION_REASON_REQUIRED, "error")
        return redirect(url_for("etutorial.admin_tutorial_reviews"))
    status = "approved" if action == "approve" else "rejected"
    try:
        db.execute(
            "UPDATE tutorials SET publication_status = ?, rejection_reason = ? WHERE id = ?",
            (status, None if action == "approve" else reason, tutorial_id),
        )
        log_activity(MODULE_KEY, "admin_tutorial_" + action,
                     f"Tutorial #{tutorial_id}: {reason or status}", commit=False)
        if tutorial["creator_id"] is not None:
            notify(
                tutorial["creator_id"], "Status pengajuan tutorial diperbarui",
                f"{tutorial['title']}: {'disetujui' if action == 'approve' else 'ditolak'}. "
                + (f"Alasan: {reason}" if reason else ""),
                link=url_for("etutorial.creator_tutorials"), module=MODULE_KEY, commit=False,
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal meninjau tutorial id=%s", tutorial_id)
        flash(MSG_SAVE_FAILED, "error")
        return redirect(url_for("etutorial.admin_tutorial_reviews"))
    flash("Tutorial disetujui." if action == "approve" else "Tutorial ditolak.", "success")
    return redirect(url_for("etutorial.admin_tutorial_reviews"))

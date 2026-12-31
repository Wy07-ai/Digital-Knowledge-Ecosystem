"""Portal: beranda (featured + kartu), filter kategori, detail artikel, preferensi kategori.

Use case (Blueprint 4.x): UC-PT-01 membaca artikel featured dan daftar artikel, UC-PT-02 memfilter
artikel per kategori, UC-PT-03 membaca detail artikel, UC-PT-04 mengatur preferensi kategori (Member).

Aturan penting:
  * Metadata artikel berasal dari database dan memakai autoescape Jinja. Isi HTML melewati sanitizer
    allowlist Editor Konten Terpadu saat disimpan dan ditampilkan; template tidak memakai |safe/Markup.
  * Filter dan halaman memakai query string (?kategori=<slug>&halaman=<n>), sehingga tautan bisa
    dibagikan dan tombol Kembali peramban bekerja. Nilai yang tidak dikenal diabaikan, bukan error,
    dan nomor halaman dijepit ke rentang sah.
  * Preferensi kategori disimpan di module_settings (module_key = 'portal', setting_key =
    'preferred_categories', nilai = slug dipisah koma). Preferensi hanya MENGURUTKAN: kategori
    favorit tampil lebih dulu di beranda, tidak ada artikel yang disembunyikan.
  * Views bertambah satu per sesi peramban untuk tiap artikel (COUNT_ONCE_PER_SESSION), agar muat ulang
    halaman tidak menggelembungkan angka. Ubah konstanta itu ke False bila ingin menghitung tiap kunjungan.
  * Gambar sampul memakai berkas lokal (static/img/portal) atau URL http(s) dari database; nilai lain
    (mis. javascript:) ditolak dan diganti sampul bawaan.
"""
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from flask import abort, current_app, flash, g, redirect, render_template, request, session, url_for

from ..db import get_db
from ..editor import media
from ..editor.access import editor_required
from ..editor.media import UploadError
from ..editor.sanitizer import (
    ContentTooLarge, FONT_CHOICES, MEDIA_NAME_RE, MEDIA_URL_PREFIX, SIZE_CHOICES, sanitize_html, to_text,
)
from ..saves import is_saved, toggle_save
from ..search import related_for
from ..module_settings import MSG_SAVE_FAILED, get_setting, set_setting
from ..ratings import apply_rating, rating_select, save_rating, user_rating, validate_rating
from ..utils import (MSG_CSRF, admin_required, csrf_valid, is_safe_next, log_activity, login_required,
                     now_iso, notify, slugify)
from . import bp

MODULE_KEY = "portal"
SETTING_CATEGORIES = "preferred_categories"

PER_PAGE = 6          # kartu per halaman (artikel featured ditampilkan terpisah di atas)
RELATED_LIMIT = 3     # jumlah artikel terkait di halaman detail
WORDS_PER_MINUTE = 200
CHARS_PER_WORD = 6    # perkiraan kasar untuk teks Indonesia (termasuk spasi)

COUNT_ONCE_PER_SESSION = True
VIEWED_KEY = "dke_pt_viewed"
VIEWED_MAX = 100      # batas daftar artikel yang diingat sesi (cookie sesi tidak boleh membengkak)

DEFAULT_COVER = "img/portal/default.svg"
COVER_WIDTH, COVER_HEIGHT = 1200, 630
ANON_AUTHOR = "Redaksi DKE"


WIB = timezone(timedelta(hours=7))
_BULAN = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
_STATIC_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")
MAX_ARTICLE_TITLE = 150
MAX_ARTICLE_EXCERPT = 500
MAX_ARTICLE_BODY = 200_000
PUBLICATION_LABELS = {
    "draft": "Draf",
    "pending": "Menunggu Persetujuan",
    "approved": "Terbit",
    "rejected": "Ditolak",
}


# --------------------------------------------------------------------------
# Pembantu tampilan (tanpa akses database, mudah diuji)
# --------------------------------------------------------------------------
def parse_page(raw):
    """Nomor halaman dari query string; nilai buruk jadi 1."""
    try:
        return max(1, int(raw))
    except (TypeError, ValueError):
        return 1


def paginate(total, page, per_page=PER_PAGE):
    """Halaman dijepit ke rentang sah, sehingga ?halaman=999 menampilkan halaman terakhir."""
    pages = max(1, -(-total // per_page))
    page = min(max(1, page), pages)
    return {"page": page, "pages": pages, "total": total, "per_page": per_page,
            "offset": (page - 1) * per_page,
            "first": (page - 1) * per_page + 1 if total else 0,
            "last": min(page * per_page, total)}


def parse_time(value):
    """ISO-8601 (tanpa zona dianggap UTC) -> datetime WIB, atau None bila tak terbaca."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(WIB)


def format_date(value):
    """'13 Nov 2026' (WIB); teks asli bila tidak bisa dibaca."""
    dt = parse_time(value)
    if dt is None:
        return value or ""
    return f"{dt.day} {_BULAN[dt.month - 1]} {dt.year}"


def format_views(count):
    """1248 -> '1.248' (pemisah ribuan gaya Indonesia)."""
    return f"{int(count or 0):,}".replace(",", ".")


def estimate_minutes(char_count):
    """Waktu baca perkiraan (menit, minimal 1) dari jumlah karakter isi artikel."""
    words = (char_count or 0) / CHARS_PER_WORD
    return max(1, round(words / WORDS_PER_MINUTE))


def paragraphs(text):
    """Teks polos -> daftar paragraf (dipisah baris kosong). Tiap paragraf tetap teks biasa
    yang di-escape oleh Jinja; tidak ada HTML yang dibangun di sini."""
    if not text:
        return []
    return [p.strip() for p in re.split(r"\n\s*\n", str(text).replace("\r\n", "\n")) if p.strip()]


def cover_src(cover_url):
    """URL gambar sampul yang aman dipakai di <img src>.

    Diterima: http(s)://..., atau jalur relatif di folder static (mis. img/portal/x.svg).
    Selain itu (kosong, javascript:, data:, '..') diganti sampul bawaan.
    """
    value = (cover_url or "").strip()
    if value.lower().startswith(("http://", "https://")) and not any(ch in value for ch in " \r\n\t\"'<>"):
        return value
    if value.startswith(MEDIA_URL_PREFIX):
        name = value[len(MEDIA_URL_PREFIX):]
        if MEDIA_NAME_RE.fullmatch(name):
            return value
    if value and _STATIC_PATH.match(value) and ".." not in value and not value.startswith(("/", ".")):
        return url_for("static", filename=value)
    return url_for("static", filename=DEFAULT_COVER)


# --------------------------------------------------------------------------
# Pembantu data
# --------------------------------------------------------------------------
def _select(extra_columns=""):
    """SELECT artikel + kategori + penulis. Parameter fungsi ini hanya konstanta kode."""
    return f"""
    SELECT a.id, a.title, a.slug, a.excerpt, a.cover_url, a.is_featured, a.read_minutes, a.views,
           a.published_at, LENGTH(a.body) AS body_len{extra_columns},
           {rating_select("article", "a.id")},
           c.name AS category_name, c.slug AS category_slug, u.full_name AS author_name
      FROM articles a
      LEFT JOIN categories c ON c.id = a.category_id
      LEFT JOIN users u ON u.id = a.author_id
    """


def _view(row):
    """Baris database -> dict siap tampil (sampul, alt, tanggal, waktu baca, penulis)."""
    article = dict(row)
    published = parse_time(article["published_at"])
    article["cover_src"] = cover_src(article.get("cover_url"))
    article["cover_alt"] = f"Sampul artikel: {article['title']}"
    article["read_minutes"] = article.get("read_minutes") or estimate_minutes(article.get("body_len"))
    article["date_label"] = format_date(article["published_at"])
    article["date_iso"] = published.date().isoformat() if published else ""
    article["author_label"] = article.get("author_name") or ANON_AUTHOR
    article["views_label"] = format_views(article["views"])
    return apply_rating(article)


def get_categories(db):
    """Kategori Portal + jumlah artikelnya (kategori kosong tetap muncul dengan jumlah 0)."""
    return db.execute(
        "SELECT c.id, c.name, c.slug, COUNT(a.id) AS article_count "
        "FROM categories c LEFT JOIN articles a ON a.category_id = c.id "
        "AND a.publication_status = 'approved' AND a.moderation_status = 'visible' "
        "WHERE c.module_key = ? GROUP BY c.id ORDER BY c.name COLLATE NOCASE",
        (MODULE_KEY,),
    ).fetchall()


def get_preferred(valid_slugs):
    """Slug kategori favorit Member (hanya yang masih ada), selain itu daftar kosong. Guest: kosong."""
    if g.get("user") is None:
        return []
    stored = get_setting(g.user["id"], MODULE_KEY, SETTING_CATEGORIES, "")
    chosen = []
    for part in stored.split(","):
        slug = part.strip().lower()
        if slug in valid_slugs and slug not in chosen:
            chosen.append(slug)
    return chosen


def save_preferred(user_id, slugs):
    """Simpan (atau hapus bila kosong) preferensi kategori di module_settings."""
    set_setting(user_id, MODULE_KEY, SETTING_CATEGORIES, ",".join(slugs) if slugs else None, commit=False)
    log_activity(MODULE_KEY, "portal_preferences",
                 ("Kategori favorit: " + ", ".join(slugs)) if slugs else "Preferensi kategori dihapus",
                 commit=False)
    get_db().commit()


def _preference_rank(preferred):
    """Suku ORDER BY (diakhiri koma): kategori favorit = 0, lainnya = 1. Mengembalikan (SQL, parameter);
    SQL kosong bila tidak ada favorit. Hanya jumlah tanda tanya yang dibangun dari kode; nilai slug
    selalu lewat parameter."""
    if not preferred:
        return "", []
    marks = ", ".join("?" for _ in preferred)
    return f"CASE WHEN c.slug IN ({marks}) THEN 0 ELSE 1 END,", list(preferred)


def pick_featured(db, category, preferred):
    """Artikel besar di atas: yang is_featured lebih dulu, lalu kategori favorit, lalu terbaru.
    Bila tidak ada yang featured, artikel terbaru (favorit lebih dulu) dipakai sebagai gantinya."""
    clauses, params = ["a.publication_status = 'approved'", "a.moderation_status = 'visible'"], []
    if category:
        clauses.append("c.slug = ?")
        params.append(category)
    rank, rank_params = _preference_rank(preferred)
    row = db.execute(
        _select() + f" WHERE {' AND '.join(clauses)} "
        f"ORDER BY a.is_featured DESC, {rank} datetime(a.published_at) DESC, a.id DESC LIMIT 1",
        params + rank_params,
    ).fetchone()
    return _view(row) if row else None


def list_cards(db, category, preferred, exclude_id, limit, offset, sort="terbaru"):
    """Kartu artikel. Bawaan: kategori favorit dulu, lalu terbaru. `dilihat`: views terbanyak."""
    clauses, params = ["a.publication_status = 'approved'", "a.moderation_status = 'visible'"], []
    if category:
        clauses.append("c.slug = ?")
        params.append(category)
    if exclude_id is not None:
        clauses.append("a.id <> ?")
        params.append(exclude_id)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    if sort == "dilihat":
        order, rank_params = "a.views DESC, a.id DESC", []
    else:
        rank, rank_params = _preference_rank(preferred)
        order = f"{rank} datetime(a.published_at) DESC, a.id DESC"
    rows = db.execute(
        _select() + f" {where} ORDER BY {order} LIMIT ? OFFSET ?",
        params + rank_params + [limit, offset],
    ).fetchall()
    return [_view(r) for r in rows]


def popular_articles(db, limit=4):
    """Artikel terbit dengan views terbanyak. Kosong bila belum ada yang dibaca."""
    rows = db.execute(
        _select() + " WHERE a.publication_status = 'approved' AND a.moderation_status = 'visible' "
        "AND a.views > 0 ORDER BY a.views DESC, a.id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [_view(r) for r in rows]


def related_articles(db, article, limit=RELATED_LIMIT):
    """Artikel lain di kategori yang sama, terbaru dulu. Artikel tanpa kategori tidak punya terkait."""
    if not article.get("category_slug"):
        return []
    rows = db.execute(
        _select() + " WHERE c.slug = ? AND a.id <> ? AND a.publication_status = 'approved' "
        "AND a.moderation_status = 'visible' "
        "ORDER BY datetime(a.published_at) DESC, a.id DESC LIMIT ?",
        (article["category_slug"], article["id"], limit),
    ).fetchall()
    return [_view(r) for r in rows]


def _count_view(db, article_id):
    """Tambah views artikel (UPDATE atomik). True bila benar-benar ditambah.

    HEAD tidak dihitung. Bila COUNT_ONCE_PER_SESSION, tiap artikel dihitung sekali per sesi peramban.
    Kegagalan database tidak boleh merusak halaman: dicatat lalu dilewati."""
    if request.method != "GET":
        return False
    seen = list(session.get(VIEWED_KEY, []))
    if COUNT_ONCE_PER_SESSION and article_id in seen:
        return False
    try:
        cur = db.execute(
            "UPDATE articles SET views = views + 1 WHERE id = ? AND publication_status = 'approved' "
            "AND moderation_status = 'visible'",
            (article_id,),
        )
        if cur.rowcount != 1:
            db.rollback()
            return False
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.warning("Gagal menambah views artikel id=%s", article_id, exc_info=True)
        return False
    if COUNT_ONCE_PER_SESSION:
        seen.append(article_id)
        session[VIEWED_KEY] = seen[-VIEWED_MAX:]
    return True


def _pager(info, category, sort="terbaru"):
    """Tautan halaman sebelumnya/berikutnya + nomor yang ditampilkan (dengan elipsis)."""
    page, pages = info["page"], info["pages"]
    shown = sorted({1, pages, page - 1, page, page + 1} & set(range(1, pages + 1)))
    numbers, prev = [], 0
    for n in shown:
        if n - prev > 1:
            numbers.append(None)  # elipsis
        numbers.append(n)
        prev = n
    urut = sort if sort != "terbaru" else None
    return {**info, "numbers": numbers,
            "url": lambda n: url_for("portal.index", kategori=category or None, urut=urut,
                                     halaman=n if n > 1 else None)}


# --------------------------------------------------------------------------
# Beranda Portal (UC-PT-01, UC-PT-02)
# --------------------------------------------------------------------------
@bp.route("/")
def index():
    db = get_db()
    categories = get_categories(db)
    by_slug = {c["slug"]: c for c in categories}
    all_total = db.execute(
        "SELECT COUNT(*) FROM articles WHERE publication_status = 'approved' AND moderation_status = 'visible'"
    ).fetchone()[0]

    req_cat = (request.args.get("kategori") or "").strip().lower()
    category = req_cat if req_cat in by_slug else None
    unknown_filter = bool(req_cat) and category is None
    req_sort = (request.args.get("urut") or "").strip().lower()
    sort = req_sort if req_sort == "dilihat" else "terbaru"
    unknown_sort = bool(req_sort) and req_sort != "dilihat"

    preferred = get_preferred(set(by_slug))
    featured = None if sort == "dilihat" else pick_featured(db, category, preferred)
    in_filter = by_slug[category]["article_count"] if category else all_total
    card_total = in_filter if sort == "dilihat" else max(0, in_filter - (1 if featured else 0))
    info = paginate(card_total, parse_page(request.args.get("halaman")))
    cards = list_cards(db, category, preferred, featured["id"] if featured else None,
                       info["per_page"], info["offset"], sort) if card_total else []
    popular = popular_articles(db) if sort == "terbaru" and not category and info["page"] == 1 else []

    # Chip: favorit lebih dulu (urutan nama tetap di dalam tiap kelompok).
    chips = sorted(
        ({"slug": c["slug"], "name": c["name"], "count": c["article_count"], "preferred": c["slug"] in preferred}
         for c in categories),
        key=lambda chip: not chip["preferred"],
    )
    return render_template(
        "portal/index.html",
        page_title="Portal",
        featured=featured if info["page"] == 1 else None,
        cards=cards,
        chips=chips,
        all_total=all_total,
        category=category,
        category_name=by_slug[category]["name"] if category else None,
        unknown_filter=unknown_filter,
        sort=sort,
        unknown_sort=unknown_sort,
        popular=popular,
        preferred_names=[by_slug[s]["name"] for s in preferred],
        pager=_pager(info, category, sort),
        cover_size=(COVER_WIDTH, COVER_HEIGHT),
    )


# --------------------------------------------------------------------------
# Detail artikel (UC-PT-03)
# --------------------------------------------------------------------------
@bp.route("/artikel/<slug>")
def article(slug):
    db = get_db()
    row = db.execute(
        _select(", a.body AS body") + " WHERE a.slug = ? AND a.publication_status = 'approved' "
        "AND a.moderation_status = 'visible'", (slug,)
    ).fetchone()
    if row is None:
        abort(404)
    if _count_view(db, row["id"]):
        # Baca ulang agar angka yang tampil sama dengan database (termasuk kunjungan serentak).
        row = db.execute(
            _select(", a.body AS body")
            + " WHERE a.id = ? AND a.publication_status = 'approved' AND a.moderation_status = 'visible'",
            (row["id"],)
        ).fetchone()
        if row is None:
            abort(404)
    item = _view(row)
    item["body"] = row["body"]
    return render_template(
        "portal/article.html",
        page_title=item["title"],
        article=item,
        related=related_articles(db, item),
        related_items=related_for("artikel", item["id"]),
        cover_size=(COVER_WIDTH, COVER_HEIGHT),
        rating=user_rating(db, g.user["id"] if g.user else None, "article", item["id"]),
        saved=is_saved(db, g.user["id"] if g.user else None, "article", item["id"]),
    )


@bp.route("/artikel/<slug>/simpan", methods=["POST"])
@login_required
def save_article(slug):
    db = get_db()
    row = db.execute(
        "SELECT id, title FROM articles WHERE slug = ? AND publication_status = 'approved' "
        "AND moderation_status = 'visible'",
        (slug,),
    ).fetchone()
    if row is None:
        abort(404)
    back = request.form.get("next", "")
    target = back if is_safe_next(back) else url_for("portal.article", slug=slug)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)
    action = request.form.get("action", "add")
    if action not in ("add", "remove"):
        abort(400)
    try:
        changed = toggle_save(db, g.user["id"], "article", row["id"], action, now_iso())
        if changed:
            log_activity("portal", "save_article" if action == "add" else "unsave_article",
                         row["title"], commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan artikel id=%s", row["id"])
        flash("Perubahan belum bisa disimpan. Coba lagi sebentar lagi.", "error")
        return redirect(target)
    if action == "add":
        flash("Artikel disimpan." if changed else "Artikel ini sudah tersimpan.",
              "success" if changed else "info")
    else:
        flash("Artikel dihapus dari Tersimpan." if changed else "Artikel ini belum tersimpan.",
              "success" if changed else "info")
    return redirect(target)


@bp.route("/artikel/<slug>/nilai", methods=["POST"])
@login_required
def rate_article(slug):
    db = get_db()
    row = db.execute(
        "SELECT id, title FROM articles WHERE slug = ? AND publication_status = 'approved' "
        "AND moderation_status = 'visible'",
        (slug,),
    ).fetchone()
    if row is None:
        abort(404)
    target = url_for("portal.article", slug=slug)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(target)
    stars, comment, error = validate_rating(request.form.get("stars"), request.form.get("comment"))
    if error:
        flash(error, "error")
        return redirect(target)
    try:
        save_rating(db, g.user["id"], "article", row["id"], stars, comment, now_iso())
        log_activity(MODULE_KEY, "rate_article", row["title"], commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan penilaian artikel=%s", row["id"])
        flash("Perubahan belum bisa disimpan. Coba lagi sebentar lagi.", "error")
        return redirect(target)
    flash("Penilaian tersimpan.", "success")
    return redirect(target)


# --------------------------------------------------------------------------
# Pengaturan: preferensi kategori (UC-PT-04, Member)
# --------------------------------------------------------------------------
@bp.route("/pengaturan", methods=["GET", "POST"])
def settings():
    """Alamat lama: kategori favorit Portal kini ada di Pengaturan > Konten (308 menjaga metode POST)."""
    return redirect(url_for("main.settings_section", section="konten"), code=308)


# --------------------------------------------------------------------------
# CMS artikel dan persetujuan
# --------------------------------------------------------------------------
def _creator_article_or_404(article_id):
    row = get_db().execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
    if row is None or (g.user["role"] != "admin" and row["creator_id"] != g.user["id"]):
        abort(404)
    return dict(row)


def _article_form_values(article=None):
    return {
        "title": article["title"] if article else "",
        "excerpt": article["excerpt"] if article else "",
        "category_id": str(article["category_id"] or "") if article else "",
        "body": article["body"] if article else "",
    }


def _article_image_checker(db):
    cache = {}

    def exists(name):
        if name not in cache:
            cache[name] = db.execute(
                "SELECT 1 FROM media_files WHERE stored_name = ?", (name,)
            ).fetchone() is not None
        return cache[name]

    return exists


def _read_article_form(db):
    values = {
        "title": " ".join((request.form.get("title") or "").split()),
        "excerpt": " ".join((request.form.get("excerpt") or "").split()),
        "category_id": (request.form.get("category_id") or "").strip(),
        "body": request.form.get("body_html") or "",
    }
    errors = {}
    if not values["title"]:
        errors["title"] = "Judul artikel wajib diisi."
    elif len(values["title"]) > MAX_ARTICLE_TITLE:
        errors["title"] = f"Judul maksimal {MAX_ARTICLE_TITLE} karakter."
    if not values["excerpt"]:
        errors["excerpt"] = "Ringkasan artikel wajib diisi."
    elif len(values["excerpt"]) > MAX_ARTICLE_EXCERPT:
        errors["excerpt"] = f"Ringkasan maksimal {MAX_ARTICLE_EXCERPT} karakter."
    categories = db.execute(
        "SELECT id FROM categories WHERE module_key = ?", (MODULE_KEY,)
    ).fetchall()
    if values["category_id"] not in {str(row["id"]) for row in categories}:
        errors["category_id"] = "Pilih kategori Portal yang tersedia."
    try:
        values["body"] = sanitize_html(values["body"], image_ok=_article_image_checker(db))
    except ContentTooLarge:
        values["body"] = ""
        errors["body"] = "Isi artikel terlalu panjang."
    if len(values["body"]) > MAX_ARTICLE_BODY:
        errors["body"] = "Isi artikel maksimal 200.000 karakter."
    if not to_text(values["body"]) and "<img " not in values["body"]:
        errors["body"] = "Isi artikel wajib diisi."
    return values, errors


def _article_slug(title, article_id):
    return f"{slugify(title, 55) or 'artikel'}-{article_id}"


def _save_article_cover(upload, current_url=None, remove=False):
    if remove:
        return None
    if upload is None or not upload.filename:
        return current_url
    data = media.read_limited(upload.stream, media.limits()["max_bytes"])
    saved = media.save_image(get_db(), g.user["id"], upload.filename, data)
    return url_for("editor.media_file", name=saved["name"])


def _article_cms_render(article=None, values=None, errors=None, status=200):
    db = get_db()
    categories = db.execute(
        "SELECT id, name FROM categories WHERE module_key = ? ORDER BY name COLLATE NOCASE",
        (MODULE_KEY,),
    ).fetchall()
    cfg = media.limits()
    values = dict(values or _article_form_values(article))
    if values.get("body"):
        values["body"] = sanitize_html(
            values["body"], image_ok=_article_image_checker(db)
        )
    return render_template(
        "portal/article_edit.html", page_title="Kelola Artikel", article=article,
        values=values, errors=errors or {}, categories=categories,
        status_labels=PUBLICATION_LABELS, fonts=FONT_CHOICES, sizes=SIZE_CHOICES,
        image_accept=media.ACCEPT_ATTR, max_image_bytes=cfg["max_bytes"],
        max_image_label=media.human_size(cfg["max_bytes"]),
        current_cover_url=cover_src(article["cover_url"]) if article and article["cover_url"] else None,
    ), status


def _articles_for_creator(db, user):
    if user["role"] == "admin":
        where, params = "", ()
    else:
        where, params = "WHERE a.creator_id = ?", (user["id"],)
    return db.execute(
        "SELECT a.id, a.title, a.slug, a.excerpt, a.publication_status, a.rejection_reason, "
        "a.moderation_status, a.moderation_reason, "
        "a.published_at AS created_at, "
        "c.name AS category_name FROM articles a LEFT JOIN categories c ON c.id = a.category_id "
        f"{where} ORDER BY a.id DESC",
        params,
    ).fetchall()


@bp.route("/kreator/artikel")
@editor_required("portal")
def creator_articles():
    return render_template(
        "portal/article_mine.html", page_title="Kelola Artikel",
        articles=_articles_for_creator(get_db(), g.user), status_labels=PUBLICATION_LABELS,
    )


@bp.route("/kreator/artikel/baru", methods=["GET", "POST"])
@editor_required("portal")
def creator_new_article():
    if request.method == "GET":
        return _article_cms_render()
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("portal.creator_new_article"))
    action = request.form.get("action", "save")
    if action not in ("save", "submit", "publish"):
        abort(400)
    values, errors = _read_article_form(get_db())
    cover_url = None
    if not errors:
        try:
            cover_url = _save_article_cover(request.files.get("thumbnail"))
        except UploadError as exc:
            errors["thumbnail"] = str(exc)
    if errors:
        return _article_cms_render(values=values, errors=errors, status=400)

    db = get_db()
    publish = action in ("submit", "publish")
    publication_status = "approved" if publish else "draft"
    now = now_iso()
    try:
        cursor = db.execute(
            "INSERT INTO articles (category_id, author_id, title, slug, excerpt, body, cover_url, "
            "read_minutes, published_at, creator_id, publication_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (int(values["category_id"]), g.user["id"], values["title"],
             f"draft-{g.user['id']}-{secrets.token_hex(6)}", values["excerpt"], values["body"],
             cover_url, estimate_minutes(len(to_text(values["body"]))), now, g.user["id"],
             publication_status),
        )
        article_id = cursor.lastrowid
        db.execute("UPDATE articles SET slug = ? WHERE id = ?",
                   (_article_slug(values["title"], article_id), article_id))
        log_activity(MODULE_KEY, "creator_article_create",
                     f"Artikel #{article_id} berstatus {publication_status}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal membuat artikel creator_id=%s", g.user["id"])
        flash(MSG_SAVE_FAILED, "error")
        return _article_cms_render(values=values, status=500)
    flash("Artikel berhasil diterbitkan." if publish else "Draft artikel disimpan.", "success")
    return redirect(url_for("portal.creator_articles"))


@bp.route("/kreator/artikel/<int:article_id>/sunting", methods=["GET", "POST"])
@editor_required("portal")
def creator_edit_article(article_id):
    article_row = _creator_article_or_404(article_id)
    if request.method == "GET":
        return _article_cms_render(article=article_row)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("portal.creator_edit_article", article_id=article_id))
    action = request.form.get("action", "save")
    if action not in ("save", "submit", "publish"):
        abort(400)
    values, errors = _read_article_form(get_db())
    publish = action in ("submit", "publish")
    if publish and article_row["moderation_status"] != "visible":
        flash("Artikel yang dimoderasi admin hanya dapat ditampilkan kembali oleh admin.", "error")
        return redirect(url_for("portal.creator_articles"))
    cover_url = article_row["cover_url"]
    if not errors:
        try:
            cover_url = _save_article_cover(
                request.files.get("thumbnail"), cover_url,
                remove=request.form.get("remove_thumbnail") == "1",
            )
        except UploadError as exc:
            errors["thumbnail"] = str(exc)
    if errors:
        return _article_cms_render(article=article_row, values=values, errors=errors, status=400)

    db = get_db()
    publication_status = "approved" if publish else "draft"
    try:
        db.execute(
            "UPDATE articles SET category_id = ?, title = ?, excerpt = ?, body = ?, cover_url = ?, "
            "read_minutes = ?, publication_status = ?, rejection_reason = NULL, "
            "published_at = CASE WHEN ? = 1 THEN COALESCE(published_at, ?) ELSE published_at END "
            "WHERE id = ? AND (creator_id = ? OR ? = 'admin')",
            (int(values["category_id"]), values["title"], values["excerpt"], values["body"], cover_url,
             estimate_minutes(len(to_text(values["body"]))), publication_status, int(publish), now_iso(), article_id,
             g.user["id"], g.user["role"]),
        )
        log_activity(MODULE_KEY, "creator_article_publish" if publish else "creator_article_edit",
                     f"Artikel #{article_id} berstatus {publication_status}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan artikel id=%s", article_id)
        flash(MSG_SAVE_FAILED, "error")
        return _article_cms_render(article=article_row, values=values, status=500)
    flash("Artikel berhasil diterbitkan." if publish else "Draft artikel disimpan.", "success")
    return redirect(url_for("portal.creator_articles"))


@bp.route("/admin/artikel")
@admin_required
def admin_article_reviews():
    rows = get_db().execute(
        "SELECT a.id, a.title, a.excerpt, a.body, a.cover_url, a.published_at AS created_at, "
        "c.name AS category_name, u.full_name AS creator_name "
        "FROM articles a LEFT JOIN categories c ON c.id = a.category_id "
        "LEFT JOIN users u ON u.id = a.creator_id "
        "WHERE a.publication_status = 'pending' ORDER BY a.id",
    ).fetchall()
    return render_template(
        "portal/article_reviews.html", page_title="Persetujuan Artikel", articles=rows, cover_src=cover_src,
    )


@bp.route("/admin/artikel/<int:article_id>", methods=["POST"])
@admin_required
def admin_review_article(article_id):
    db = get_db()
    article_row = db.execute(
        "SELECT id, title, creator_id, publication_status FROM articles WHERE id = ?", (article_id,)
    ).fetchone()
    if article_row is None:
        abort(404)
    if not csrf_valid():
        flash(MSG_CSRF, "error")
        return redirect(url_for("portal.admin_article_reviews"))
    action = request.form.get("action")
    reason = " ".join((request.form.get("rejection_reason") or "").split())[:500]
    if article_row["publication_status"] != "pending" or action not in ("approve", "reject"):
        abort(400)
    if action == "reject" and not reason:
        flash("Alasan penolakan wajib diisi.", "error")
        return redirect(url_for("portal.admin_article_reviews"))
    status = "approved" if action == "approve" else "rejected"
    try:
        db.execute(
            "UPDATE articles SET publication_status = ?, rejection_reason = ?, "
            "published_at = CASE WHEN ? = 'approved' THEN ? ELSE published_at END WHERE id = ?",
            (status, None if action == "approve" else reason, status, now_iso(), article_id),
        )
        log_activity(MODULE_KEY, "admin_article_" + action,
                     f"Artikel #{article_id}: {reason or status}", commit=False)
        if article_row["creator_id"] is not None:
            notify(
                article_row["creator_id"], "Status pengajuan artikel diperbarui",
                f"{article_row['title']}: {'disetujui' if action == 'approve' else 'ditolak'}. "
                + (f"Alasan: {reason}" if reason else ""),
                link=url_for("portal.creator_articles"), module=MODULE_KEY, commit=False,
            )
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal meninjau artikel id=%s", article_id)
        flash(MSG_SAVE_FAILED, "error")
        return redirect(url_for("portal.admin_article_reviews"))
    flash("Artikel disetujui." if action == "approve" else "Artikel ditolak.", "success")
    return redirect(url_for("portal.admin_article_reviews"))

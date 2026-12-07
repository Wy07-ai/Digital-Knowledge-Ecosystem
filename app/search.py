"""Pencarian terpadu DKE: kelas, produk, tutorial, artikel, dan topik Forum (halaman /cari) + konten terkait.

Mesin: SQLite FTS5 (tabel virtual `search_index`, schema.sql dan migrations/004). Semuanya lokal di berkas
database yang sama, tanpa layanan luar, sehingga bekerja di jaringan tertutup/tanpa internet. Bila indeks belum ada
(database belum dimigrasi, atau SQLite tanpa FTS5), pencarian otomatis memakai cadangan LIKE (`SEARCHERS`).

Aturan keamanan:

  * Semua nilai dari pengguna masuk lewat parameter (`?`), tidak pernah digabung ke teks SQL. Nama tabel dan
    kolom di bawah adalah konstanta kode.
  * Kata kunci TIDAK diteruskan mentah ke MATCH (sintaks FTS5 punya operator `AND/OR/NOT`, `NEAR`, `kolom:`, `*`,
    kutip, dan kurung; masukan mentah bisa menimbulkan galat atau mengubah arti kueri). `query_terms` mengambil kata
    saja (huruf/angka), maksimal 8 kata, lalu `fts_query` mengutip tiap kata ("kata"), jadi AND/OR/NEAR/`kolom:`
    hanyalah kata biasa. Hasilnya berupa kata-kata yang dikutip dan digabung spasi (AND implisit).
  * Cuplikan dikembalikan sebagai potongan teks biasa (`highlight_parts`), bukan HTML. Template mencetaknya lewat
    autoescape Jinja dan membungkus potongan yang cocok dengan <mark>.

Cara mencocokkan: per kata (bukan substring), tanpa membedakan huruf besar/kecil dan aksen; kata yang diketik
di akhir kueri dianggap awalan ("pyth" menemukan "Python"), kata lain harus utuh. Tanda baca diabaikan ("snake_case"
= "snake case", "100%" = "100"; "100" tidak mencocokkan "1000"). Urutan: bm25 dengan bobot judul 10x isi.

Hak akses dan visibilitas (satu tempat: `INDEXED_KINDS`, dan trigger di schema.sql yang harus sejalan):

  * Kelas harus terbit; produk harus aktif dan disetujui serta, bila bertipe kursus, kelasnya juga harus terbit
    dan disetujui. Tutorial, artikel, dan topik tidak punya kolom status, jadi semuanya publik.
    Aturan ini dipakai DUA kali: trigger hanya mengindeks baris yang boleh tampil,
    dan setiap kueri menggabungkan kembali ke tabel aslinya dengan penyaring yang sama (tidak percaya indeks begitu saja,
    mis. bila baris diubah lewat jalur lain).
  * Yang diindeks hanya judul + deskripsi/ringkasan/kutipan (topik: judul + isi). Isi pelajaran, soal kuis dan kunci
    jawabannya, langkah tutorial, isi artikel, balasan, dan data akun tidak ada di indeks.
  * Hasil identik untuk semua pengunjung (Tamu maupun Member): tidak ada konten per-pengguna di indeks.
"""
import re
import unicodedata

from flask import url_for

from . import MODULE_BY_KEY

MIN_QUERY_CHARS = 2
MAX_QUERY_CHARS = 100
LIMIT_PER_KIND = 5        # hasil per jenis pada tampilan semua jenis
LIMIT_SINGLE_KIND = 20    # hasil bila satu jenis dipilih lewat ?jenis=
SNIPPET_CHARS = 140
MAX_TERMS = 8             # kata yang dipakai dari satu kueri (batas kerja FTS)
TITLE_WEIGHT = 10.0       # bobot bm25 kolom judul dibanding isi
RELATED_LIMIT = 6         # konten terkait per halaman
RELATED_PER_KIND = 2      # maksimum per jenis, agar satu aplikasi tidak memenuhi daftar

# Urutan = urutan kelompok di halaman. "app" = kunci aplikasi (aksen, nama, halaman utama).
KINDS = (
    {"key": "kelas", "label": "Kelas", "app": "elearning"},
    {"key": "produk", "label": "Produk", "app": "ecommerce"},
    {"key": "tutorial", "label": "Tutorial", "app": "etutorial"},
    {"key": "artikel", "label": "Artikel", "app": "portal"},
    {"key": "topik", "label": "Topik", "app": "forum"},
)
KIND_BY_KEY = {k["key"]: k for k in KINDS}


# --------------------------------------------------------------------------
# Kata kunci
# --------------------------------------------------------------------------
def normalize_query(raw):
    """Rapikan kata kunci: buang spasi tepi dan potong maksimal 100 karakter."""
    return (raw or "").strip()[:MAX_QUERY_CHARS].strip()


def like_pattern(q):
    """Pola LIKE `%q%` dengan \\, %, dan _ di-escape (pakai bersama `ESCAPE '\\'`)."""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --------------------------------------------------------------------------
# Cuplikan
# --------------------------------------------------------------------------
def _pattern(q):
    """Regex penanda kecocokan. `q` berupa teks (dicari apa adanya, jalur cadangan LIKE) atau daftar kata
    (jalur FTS5: kata dicocokkan di awal kata, jadi "pyth" menandai "Python" tetapi tidak "olympython")."""
    if isinstance(q, str):
        return re.compile(re.escape(q), re.IGNORECASE) if q else None
    # Tiap unsur: kata (utuh) atau (kata, awalan). Kata awalan disorot sampai akhir kata ("Python" untuk "pyth");
    # kata utuh hanya disorot bila berdiri sendiri ("100" tidak menyorot bagian dari "1000").
    parts = {}
    for item in q:
        word, prefix = item if isinstance(item, tuple) else (item, False)
        if word:
            parts[word] = parts.get(word, False) or prefix
    if not parts:
        return None
    alternatives = [re.escape(w) + (r"[^\W_]*" if prefix else r"(?![^\W_])")
                    for w, prefix in sorted(parts.items(), key=lambda kv: len(kv[0]), reverse=True)]
    return re.compile(r"(?<![^\W_])(?:" + "|".join(alternatives) + ")", re.IGNORECASE)


def make_snippet(text, q, width=SNIPPET_CHARS):
    """Potongan teks sepanjang `width` di sekitar kecocokan pertama (awal teks bila tak ada)."""
    flat = " ".join((text or "").split())
    if len(flat) <= width:
        return flat
    pattern = _pattern(q)
    hit = pattern.search(flat) if pattern else None
    start = 0 if hit is None else max(0, hit.start() - width // 4)
    end = start + width
    piece = flat[start:end].strip()
    return ("\u2026" if start > 0 else "") + piece + ("\u2026" if end < len(flat) else "")


def highlight_parts(text, q):
    """Pecah teks menjadi [(potongan, cocok)]; potongan cocok = kata kunci (huruf besar/kecil diabaikan).

    `q`: teks kata kunci utuh, atau daftar dari `query_terms` (jalur FTS5; unsur berupa kata atau (kata, awalan)).

    Hasilnya teks biasa. Template yang memberi <mark>, sehingga tidak perlu |safe.
    """
    text = text or ""
    pattern = _pattern(q)
    if pattern is None:
        return [(text, False)] if text else []
    parts, pos = [], 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            parts.append((text[pos:m.start()], False))
        parts.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        parts.append((text[pos:], False))
    return parts


def _display_text(kind, text):
    if kind != "topik":
        return text or ""
    from .editor.sanitizer import ContentTooLarge, to_text

    try:
        return to_text(text)
    except ContentTooLarge:
        return ""


# --------------------------------------------------------------------------
# Kueri per aplikasi
# --------------------------------------------------------------------------
def _search(db, *, table, id_col, title_col, text_col, where, order_by, q, limit, extra_cols=""):
    """Hitung semua kecocokan dan ambil `limit` baris teratas (judul cocok dulu, lalu terbaru).

    Semua argumen kecuali `q` dan `limit` adalah konstanta dari kode; `q` selalu parameter.
    Mengembalikan (total, [baris]); limit 0 hanya menghitung.
    """
    pattern = like_pattern(q)
    title_like = f"{title_col} LIKE ? ESCAPE '\\'"
    match = f"({title_like} OR {text_col} LIKE ? ESCAPE '\\')"
    base = f"FROM {table} WHERE {where} AND {match}"
    total = db.execute(f"SELECT COUNT(*) {base}", (pattern, pattern)).fetchone()[0]
    if not limit or not total:
        return total, []
    rows = db.execute(
        f"SELECT {id_col} AS id, {title_col} AS title, {text_col} AS text{extra_cols} {base} "
        f"ORDER BY CASE WHEN {title_like} THEN 0 ELSE 1 END, {order_by} LIMIT ?",
        (pattern, pattern, pattern, limit),
    ).fetchall()
    return total, rows


def search_courses(db, q, limit):
    """E-Learning: judul dan deskripsi kelas yang terbit."""
    return _search(db, table="courses", id_col="id", title_col="title", text_col="description",
                   where=("is_published = 1 AND publication_status = 'approved' "
                          "AND moderation_status = 'visible'"),
                   order_by="created_at DESC, id DESC", q=q, limit=limit)


def search_products(db, q, limit):
    """E-Commerce: nama dan deskripsi produk aktif yang sudah disetujui."""
    return _search(db, table="products", id_col="id", title_col="name", text_col="description",
                   where=("is_active = 1 AND publication_status = 'approved' AND moderation_status = 'visible' AND "
                          "(product_type != 'course' OR course_id IS NULL OR EXISTS "
                          "(SELECT 1 FROM courses c WHERE c.id = products.course_id "
                          "AND c.is_published = 1 AND c.publication_status = 'approved' "
                          "AND c.moderation_status = 'visible'))"),
                   order_by="created_at DESC, id DESC", q=q, limit=limit,
                   extra_cols=", slug")


def search_tutorials(db, q, limit):
    """E-Tutorial: judul dan ringkasan tutorial yang disetujui."""
    return _search(db, table="tutorials", id_col="id", title_col="title", text_col="summary",
                   where="publication_status = 'approved' AND moderation_status = 'visible'",
                   order_by="created_at DESC, id DESC", q=q, limit=limit,
                   extra_cols=", slug")


def search_articles(db, q, limit):
    """Portal: judul dan kutipan artikel yang disetujui."""
    return _search(db, table="articles", id_col="id", title_col="title", text_col="excerpt",
                   where="publication_status = 'approved' AND moderation_status = 'visible'",
                   order_by="published_at DESC, id DESC", q=q, limit=limit,
                   extra_cols=", slug")


def search_threads(db, q, limit):
    """Forum: judul dan isi topik."""
    return _search(db, table="threads", id_col="id", title_col="title", text_col="body",
                   where="moderation_status = 'visible'",
                   order_by="created_at DESC, id DESC", q=q, limit=limit)


SEARCHERS = {
    "kelas": search_courses,
    "produk": search_products,
    "tutorial": search_tutorials,
    "artikel": search_articles,
    "topik": search_threads,
}


def _url(kind, row):
    """Halaman detail yang sudah ada untuk satu hasil."""
    if kind == "kelas":
        return url_for("elearning.course_detail", course_id=row["id"])
    if kind == "produk":
        return url_for("ecommerce.product", slug=row["slug"])
    if kind == "tutorial":
        return url_for("etutorial.tutorial", slug=row["slug"])
    if kind == "artikel":
        return url_for("portal.article", slug=row["slug"])
    return url_for("forum.thread", thread_id=row["id"])


# --------------------------------------------------------------------------
# FTS5
# --------------------------------------------------------------------------
# Satu baris per jenis. `code` = kode di rowid indeks (id * 8 + code, sama dengan trigger di schema.sql).
# `visible` = penyaring hak tampil pada tabel asli (alias t); harus sama dengan syarat di trigger indeks.
# `slug`: kolom tambahan untuk membentuk URL; `category`: kolom kategori; `order`: urutan seri bm25.
INDEXED_KINDS = {
    "kelas":    {"code": 1, "table": "courses",   "title": "title", "text": "description",
                 "visible": "t.is_published = 1 AND t.publication_status = 'approved' AND t.moderation_status = 'visible'",
                 "slug": False, "order": "t.created_at DESC, t.id DESC"},
    "produk":   {"code": 2, "table": "products",  "title": "name",  "text": "description",
                 "visible": ("t.is_active = 1 AND t.publication_status = 'approved' "
                             "AND t.moderation_status = 'visible' AND "
                             "(t.product_type != 'course' OR t.course_id IS NULL OR EXISTS "
                             "(SELECT 1 FROM courses c WHERE c.id = t.course_id "
                             "AND c.is_published = 1 AND c.publication_status = 'approved' "
                             "AND c.moderation_status = 'visible'))"),
                 "slug": True,  "order": "t.created_at DESC, t.id DESC"},
    "tutorial": {"code": 3, "table": "tutorials", "title": "title", "text": "summary",
                 "visible": "t.publication_status = 'approved' AND t.moderation_status = 'visible'",
                 "slug": True,  "order": "t.created_at DESC, t.id DESC"},
    "artikel":  {"code": 4, "table": "articles",  "title": "title", "text": "excerpt",
                 "visible": "t.publication_status = 'approved' AND t.moderation_status = 'visible'",
                 "slug": True,  "order": "t.published_at DESC, t.id DESC"},
    "topik":    {"code": 5, "table": "threads",   "title": "title", "text": "body",
                 "visible": "t.moderation_status = 'visible'",
                 "slug": False, "order": "t.created_at DESC, t.id DESC"},
}
KIND_BY_CODE = {spec["code"]: key for key, spec in INDEXED_KINDS.items()}

_TERM_RE = re.compile(r"[^\W_]+")        # huruf/angka Unicode; "_" dan tanda baca memisahkan kata (seperti tokenizer FTS5)


def query_terms(q):
    """Kata-kata kueri sebagai [(kata, awalan)]; maksimal MAX_TERMS.

    Hanya huruf dan angka yang dipertahankan, jadi tidak ada karakter sintaks FTS5 yang lolos. Kata terakhir
    dianggap awalan (pencarian saat mengetik) hanya bila kueri benar-benar berakhir pada kata itu; "100%" tetap
    mencari kata "100" utuh.
    """
    q = normalize_query(q).lower()
    found = _TERM_RE.findall(q)
    terms = [(t, False) for t in found[:MAX_TERMS]]
    if terms and len(found) <= MAX_TERMS and q.endswith(found[-1]):
        terms[-1] = (found[-1], True)
    return terms


def fts_query(terms):
    """Teks MATCH aman dari [(kata, awalan)]: tiap kata dikutip, digabung spasi (AND). Kosong bila tak ada kata."""
    return " ".join('"' + t.replace('"', '""') + '"' + ("*" if prefix else "") for t, prefix in terms)


def fts_available(db):
    """True bila tabel indeks `search_index` ada (database sudah dimigrasi ke versi 4 dan SQLite mendukung FTS5)."""
    return db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'search_index'").fetchone() is not None


def _fts_from(spec):
    return (f"FROM search_index s JOIN {spec['table']} t ON t.id = s.ref_id "
            f"WHERE search_index MATCH ? AND s.kind = ? AND {spec['visible']}")


def _search_fts(db, key, match, limit):
    """(total, [baris]) satu jenis lewat FTS5, digabung ulang ke tabel asli dengan penyaring visibilitas."""
    spec = INDEXED_KINDS[key]
    base = _fts_from(spec)
    total = db.execute(f"SELECT COUNT(*) {base}", (match, key)).fetchone()[0]
    if not limit or not total:
        return total, []
    slug = ", t.slug AS slug" if spec["slug"] else ""
    rows = db.execute(
        f"SELECT t.id AS id, t.{spec['title']} AS title, t.{spec['text']} AS text{slug} {base} "
        f"ORDER BY bm25(search_index, {TITLE_WEIGHT}, 1.0), {spec['order']} LIMIT ?",
        (match, key, limit),
    ).fetchall()
    return total, rows


def rebuild_index(db):
    """Bangun ulang seluruh indeks dari tabel asli (untuk pemulihan atau setelah impor data massal).

    Hanya konten yang boleh tampil yang dimasukkan. Mengembalikan jumlah baris indeks per jenis.
    """
    db.execute("DELETE FROM search_index")
    for key, spec in INDEXED_KINDS.items():
        where = "" if spec["visible"] == "1 = 1" else " WHERE " + spec["visible"]
        db.execute(
            f"INSERT INTO search_index(rowid, title, body, kind, ref_id) "
            f"SELECT t.id * 8 + {spec['code']}, t.{spec['title']}, COALESCE(t.{spec['text']}, ''), ?, t.id "
            f"FROM {spec['table']} t{where}", (key,))
    db.commit()
    return index_counts(db)


def index_counts(db):
    """{jenis: jumlah baris di indeks}; untuk pemeriksaan dan diagnosis."""
    counts = {key: 0 for key in INDEXED_KINDS}
    for kind, n in db.execute("SELECT kind, COUNT(*) FROM search_index GROUP BY kind"):
        counts[kind] = n
    return counts


def search_all(db, q, kind=None):
    """Cari di semua jenis; mengembalikan satu kelompok per jenis (urutan KINDS).

    Tiap kelompok: {"key", "label", "app" (dict aplikasi), "total", "results"}. Jumlah (`total`) selalu
    dihitung untuk semua jenis. Baris hanya diambil untuk jenis terpilih (`kind`, maks. 20) atau,
    tanpa `kind`, untuk semua jenis (maks. 5 per jenis). Tiap hasil: {"title_parts", "snippet_parts", "url"}.
    """
    use_fts = fts_available(db)
    terms = query_terms(q)
    match = fts_query(terms)
    groups = []
    for spec in KINDS:
        key = spec["key"]
        wanted = kind is None or kind == key
        limit = (LIMIT_SINGLE_KIND if kind else LIMIT_PER_KIND) if wanted else 0
        if use_fts:
            total, rows = _search_fts(db, key, match, limit) if match else (0, [])
            mark = terms
        else:
            total, rows = SEARCHERS[key](db, q, limit)
            mark = q
        results = [
            {
                "title_parts": highlight_parts(row["title"], mark),
                "snippet_parts": highlight_parts(make_snippet(_display_text(key, row["text"]), mark), mark),
                "url": _url(key, row),
            }
            for row in rows
        ]
        groups.append({"key": key, "label": spec["label"], "app": MODULE_BY_KEY[spec["app"]],
                       "total": total, "results": results})
    return groups


# --------------------------------------------------------------------------
# Konten terkait (halaman kelas, tutorial, artikel, dan topik)
# --------------------------------------------------------------------------
# Kata umum yang tidak membedakan topik. Daftar kecil sengaja: kata kunci diambil dari judul, bukan dari kamus.
_STOPWORDS = frozenset(
    "dan atau yang di ke dari untuk pada dengan dalam ini itu adalah akan juga serta bagi oleh agar saat ketika "
    "cara tips tentang lebih semua kita anda bukan sekadar apa saja bisa harus sebuah jadi the and for with from this that are you your how what why".split())


def _fold(text):
    """Huruf kecil tanpa aksen, sama seperti tokenizer FTS5 (remove_diacritics)."""
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def keywords_for(title, category_name=""):
    """Kata kunci dari judul dan nama kategori (unik, urutan kemunculan, maks. MAX_TERMS)."""
    seen, out = set(), []
    for source in (title, category_name):
        for word in _TERM_RE.findall(_fold(source)):
            if len(word) >= 3 and not word.isdigit() and word not in _STOPWORDS and word not in seen:
                seen.add(word)
                out.append(word)
    return out[:MAX_TERMS]


def _related_rows(db, key, ids):
    """Baris tampil untuk `ids` satu jenis. Penyaring visibilitas dipakai lagi di sini (jangan percaya indeks)."""
    spec = INDEXED_KINDS[key]
    if not ids:
        return {}
    slug = ", t.slug AS slug" if spec["slug"] else ""
    marks = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT t.id AS id, t.{spec['title']} AS title, t.{spec['text']} AS text, t.category_id AS cid{slug} "
        f"FROM {spec['table']} t WHERE t.id IN ({marks}) AND {spec['visible']}", tuple(ids)).fetchall()
    return {row["id"]: row for row in rows}


def related_content(db, kind, ref_id, limit=RELATED_LIMIT):
    """Konten dari SEMUA aplikasi yang berkaitan dengan satu konten, berdasarkan kata kunci judul + kategori.

    Urutan: jumlah kata kunci yang sama (terbanyak dulu), lalu kategori yang sama, lalu bm25. Maksimal
    RELATED_PER_KIND per jenis supaya satu aplikasi tidak memenuhi daftar. Bila kata kunci kurang, dilengkapi
    konten sekategori di aplikasi yang sama. Konten itu sendiri dan konten yang tidak boleh tampil (kelas belum
    terbit, produk nonaktif) tidak pernah ikut. Tiap item: {"kind", "label", "app", "title", "snippet", "url", "reason"}.
    """
    if kind not in INDEXED_KINDS or not fts_available(db):
        return []
    spec = INDEXED_KINDS[kind]
    src = db.execute(
        f"SELECT t.{spec['title']} AS title, t.category_id AS cid, c.name AS cname "
        f"FROM {spec['table']} t LEFT JOIN categories c ON c.id = t.category_id WHERE t.id = ?", (ref_id,)).fetchone()
    if src is None:
        return []
    keywords = keywords_for(src["title"], src["cname"])
    scored = {}                                   # (jenis, id) -> skor bm25
    if keywords:
        match = " OR ".join('"' + k.replace('"', '""') + '"' for k in keywords)
        for row in db.execute(
                f"SELECT kind, ref_id, bm25(search_index, {TITLE_WEIGHT}, 1.0) AS score FROM search_index "
                "WHERE search_index MATCH ? AND rowid != ? ORDER BY score LIMIT 60",
                (match, ref_id * 8 + spec["code"])):
            scored[(row["kind"], row["ref_id"])] = row["score"]

    candidates = []
    by_kind = {}
    for (k, rid) in scored:
        by_kind.setdefault(k, []).append(rid)
    for k, ids in by_kind.items():
        for rid, row in _related_rows(db, k, ids).items():
            text = _display_text(k, row["text"])
            words = set(_TERM_RE.findall(_fold(f"{row['title']} {text}")))
            matched = [w for w in keywords if w in words]
            same_cat = row["cid"] == src["cid"] and k == kind
            candidates.append((-len(matched), 0 if same_cat else 1, scored[(k, rid)], k, rid, row, matched, same_cat))
    candidates.sort(key=lambda c: c[:5])

    items, per_kind, seen = [], {}, {(kind, ref_id)}

    def add(k, row, matched, same_cat):
        kind_spec = KIND_BY_KEY[k]
        reason = []
        if matched:
            reason.append("Kata kunci sama: " + ", ".join(matched[:3]))
        if same_cat:
            reason.append("Kategori sama" + (f": {src['cname']}" if src["cname"] else ""))
        items.append({
            "kind": k, "label": kind_spec["label"], "app": MODULE_BY_KEY[kind_spec["app"]],
            "title": row["title"], "snippet": make_snippet(_display_text(k, row["text"]), matched, width=110),
            "url": _url(k, row), "reason": " \u00b7 ".join(reason),
        })
        per_kind[k] = per_kind.get(k, 0) + 1
        seen.add((k, row["id"]))

    for _neg, _cat, _score, k, rid, row, matched, same_cat in candidates:
        if len(items) >= limit:
            break
        if per_kind.get(k, 0) < RELATED_PER_KIND and (k, rid) not in seen:
            add(k, row, matched, same_cat)

    # Lengkapi dengan konten sekategori di aplikasi yang sama bila masih kurang.
    if len(items) < limit and src["cid"] is not None and per_kind.get(kind, 0) < RELATED_PER_KIND:
        slug = ", t.slug AS slug" if spec["slug"] else ""
        rows = db.execute(
            f"SELECT t.id AS id, t.{spec['title']} AS title, t.{spec['text']} AS text, t.category_id AS cid{slug} "
            f"FROM {spec['table']} t WHERE t.category_id = ? AND t.id != ? AND {spec['visible']} "
            f"ORDER BY {spec['order']} LIMIT ?", (src["cid"], ref_id, RELATED_PER_KIND + 3)).fetchall()
        for row in rows:
            if len(items) >= limit or per_kind.get(kind, 0) >= RELATED_PER_KIND:
                break
            if (kind, row["id"]) not in seen:
                add(kind, row, [], True)
    return items


def related_for(kind, ref_id):
    """`related_content` untuk halaman detail: memakai koneksi permintaan dan tidak pernah menjatuhkan halaman.

    Konten terkait hanyalah pelengkap; bila indeks bermasalah, halaman tetap tampil tanpa bagian itu.
    """
    import sqlite3
    from .db import get_db
    try:
        return related_content(get_db(), kind, ref_id)
    except sqlite3.Error:
        return []

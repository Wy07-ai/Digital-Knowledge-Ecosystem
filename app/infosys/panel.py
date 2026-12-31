"""Kueri dan pembantu Control Panel Information System (UC-IS-04..08).

ATURAN KEAMANAN: setiap fungsi di sini menerima `user_id` dari sesi (g.user["id"]), tidak pernah
dari query string/form, dan SETIAP kueri memakai `WHERE user_id = ?`. Dengan begitu tidak ada
jalur untuk membaca data milik pengguna lain (IDOR).
"""
import csv
import io
from datetime import datetime, timedelta, timezone

from .. import MODULE_BY_KEY, MODULES
from ..module_settings import get_setting

PER_PAGE = 10
WIB = timezone(timedelta(hours=7))

# Label tampilan untuk kolom `action` di activity_logs (bahasa Indonesia, ramah).
ACTION_LABELS = {
    "register": "Daftar akun",
    "login": "Masuk",
    "login_failed": "Gagal masuk",
    "logout": "Keluar",
    "update_profile": "Ubah profil",
    "change_password": "Ubah kata sandi",
    "password_change_failed": "Gagal mengubah kata sandi",
    "enroll": "Ikut kelas",
    "lesson_complete": "Menyelesaikan materi",
    "checkout": "Bayar pesanan",
    "order_paid": "Tandai pesanan lunas",
    "order_completed": "Tandai pesanan selesai",
    "quiz_passed": "Lulus kuis",
    "quiz_failed": "Kuis belum lulus",
    "quiz_create": "Membuat kuis",
    "quiz_save": "Menyimpan pengaturan kuis",
    "quiz_publish": "Menerbitkan kuis",
    "quiz_unpublish": "Menarik kuis ke draft",
    "quiz_delete": "Menghapus kuis",
    "quiz_question_save": "Menyimpan pertanyaan kuis",
    "quiz_question_up": "Mengubah urutan pertanyaan",
    "quiz_question_down": "Mengubah urutan pertanyaan",
    "quiz_question_delete": "Menghapus pertanyaan kuis",
    "create_thread": "Buat topik",
    "edit_thread": "Ubah topik",
    "delete_thread": "Hapus topik",
    "reply": "Balas topik",
    "edit_reply": "Ubah balasan",
    "delete_reply": "Hapus balasan",
    "mark_solution": "Tandai solusi",
    "unmark_solution": "Batalkan tanda solusi",
    "react": "Menyukai topik atau balasan",
    "unreact": "Membatalkan suka",
    "forum_settings": "Ubah pengaturan Forum",
    "admin_delete_thread": "Admin: hapus topik",
    "admin_delete_reply": "Admin: hapus balasan",
    "admin_deactivate_user": "Admin: nonaktifkan akun",
    "admin_activate_user": "Admin: aktifkan akun",
    "bookmark": "Simpan tutorial",
    "unbookmark": "Hapus tutorial tersimpan",
    "save_article": "Simpan artikel",
    "unsave_article": "Hapus artikel tersimpan",
    "save_course": "Simpan kelas",
    "unsave_course": "Hapus kelas tersimpan",
    "portal_preferences": "Ubah preferensi Portal",
    "ecommerce_settings": "Ubah pengaturan E-Commerce",
    "elearning_settings": "Ubah pengaturan E-Learning",
    "etutorial_settings": "Ubah pengaturan E-Tutorial",
    "content_create": "Simpan draf konten",
    "content_update": "Ubah konten",
    "content_publish": "Terbitkan konten",
    "content_submit": "Terbitkan konten",
    "content_approve": "Setujui dan terbitkan konten",
    "content_reject": "Tolak pengajuan konten",
    "content_unpublish": "Tarik konten ke draf",
    "content_delete": "Hapus konten",
    "creator_course_create": "Kreator: buat kelas",
    "creator_course_submit": "Kreator: ajukan kelas",
    "creator_course_edit": "Kreator: ubah kelas",
    "creator_course_status": "Kreator: ubah status kelas",
    "creator_tutorial_create": "Kreator: buat tutorial",
    "creator_tutorial_submit": "Kreator: ajukan tutorial",
    "creator_tutorial_edit": "Kreator: ubah tutorial",
    "creator_tutorial_status": "Kreator: ubah status tutorial",
    "media_upload": "Unggah gambar",
    "admin_grant_editor": "Admin: beri izin Editor Konten",
    "admin_revoke_editor": "Admin: cabut izin Editor Konten",
    "admin_grant_creator_access": "Admin: beri akses kreator",
    "admin_revoke_creator_access": "Admin: cabut akses kreator",
}


def action_label(action):
    if not action:
        return "-"
    return ACTION_LABELS.get(action) or action.replace("_", " ").capitalize()


def parse_time(value):
    """ISO-8601 (dengan/tanpa zona; tanpa zona dianggap UTC) -> datetime WIB, atau None."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(WIB)


_BULAN = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")


def format_time(value):
    """'13 Nov 2026, 10:05 WIB'; teks asli bila tidak bisa dibaca."""
    dt = parse_time(value)
    if dt is None:
        return value or "-"
    return f"{dt.day} {_BULAN[dt.month - 1]} {dt.year}, {dt:%H:%M} WIB"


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


# --------------------------------------------------------------------------
# Log aktivitas dan riwayat login
# --------------------------------------------------------------------------
def count_logs(db, user_id, module=None, action=None):
    sql, params = "SELECT COUNT(*) FROM activity_logs WHERE user_id = ?", [user_id]
    if module:
        sql += " AND module_key = ?"
        params.append(module)
    if action:
        sql += " AND action = ?"
        params.append(action)
    return db.execute(sql, params).fetchone()[0]


FEED_LIMIT = 5
FEED_ACTIONS = (
    "lesson_complete", "enroll", "checkout", "order_paid", "order_completed",
    "reply", "create_thread", "quiz_passed", "quiz_failed", "bookmark", "mark_solution",
)


def recent_feed(db, user_id, limit=FEED_LIMIT):
    """Aktivitas lintas aplikasi milik user_id, terbaru dulu, paling banyak FEED_LIMIT item."""
    limit = min(max(int(limit or FEED_LIMIT), 1), FEED_LIMIT)
    marks = ",".join("?" for _ in FEED_ACTIONS)
    return db.execute(
        "SELECT id, module_key, action, detail, created_at FROM activity_logs "
        f"WHERE user_id = ? AND action IN ({marks}) "
        "ORDER BY created_at DESC, id DESC LIMIT ?",
        (user_id, *FEED_ACTIONS, limit),
    ).fetchall()


def fetch_logs(db, user_id, limit, offset=0, module=None, action=None):
    sql = ("SELECT id, module_key, action, detail, ip_address, created_at "
           "FROM activity_logs WHERE user_id = ?")
    params = [user_id]
    if module:
        sql += " AND module_key = ?"
        params.append(module)
    if action:
        sql += " AND action = ?"
        params.append(action)
    sql += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    return db.execute(sql, params).fetchall()


def module_counts(db, user_id):
    """Jumlah log per modul milik pengguna (untuk label filter)."""
    rows = db.execute("SELECT module_key, COUNT(*) AS n FROM activity_logs "
                      "WHERE user_id = ? GROUP BY module_key", (user_id,)).fetchall()
    return {r["module_key"]: r["n"] for r in rows}


# --------------------------------------------------------------------------
# Statistik lintas modul
# --------------------------------------------------------------------------
def course_progress(db, user_id):
    """Progres tiap kelas yang diikuti: [{id, title, total, done, percent}]."""
    rows = db.execute(
        "SELECT c.id, c.title, "
        "  (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id) AS total, "
        "  (SELECT COUNT(*) FROM lesson_progress lp JOIN lessons l ON l.id = lp.lesson_id "
        "    WHERE lp.user_id = e.user_id AND l.course_id = c.id) AS done "
        "FROM enrollments e JOIN courses c ON c.id = e.course_id "
        "WHERE e.user_id = ? ORDER BY e.enrolled_at DESC, e.id DESC", (user_id,)).fetchall()
    result = []
    for r in rows:
        total, done = r["total"], min(r["done"], r["total"])
        result.append({"id": r["id"], "title": r["title"], "total": total, "done": done,
                       "percent": round(done * 100 / total) if total else None})
    return result


def module_activity(db, user_id):
    """Jumlah log aktivitas akun ini untuk KEENAM modul (0 bila belum ada): [(modul, jumlah)]."""
    counts = module_counts(db, user_id)
    return [(m, counts.get(m["key"], 0)) for m in MODULES]


_ORDER_SERIES = (
    ("paid", "Lunas", "#047857"),
    ("pending", "Menunggu", "#F59E0B"),
    ("cancelled", "Dibatalkan", "#64748B"),
    ("completed", "Selesai", "#4F46E5"),
)


def _chart_series(key, labels, values, colors, unit="", maximum=None, accent=False):
    labels, values = list(labels), [int(v) for v in values]
    return {
        "id": key,
        "labels": labels,
        "values": values,
        "colors": list(colors),
        "unit": unit,
        "max": maximum,
        "accent": accent,
        "points": [{"label": label, "value": value} for label, value in zip(labels, values)],
    }


def chart_data(db, user_id):
    """Deret grafik milik satu pengguna. `user_id` hanya dari sesi, tidak pernah dari permintaan."""
    courses = [c for c in course_progress(db, user_id) if c["percent"] is not None]
    by_status = {r["status"]: r["n"] for r in db.execute(
        "SELECT status, COUNT(*) AS n FROM orders WHERE user_id = ? GROUP BY status", (user_id,))}
    threads = db.execute("SELECT COUNT(*) FROM threads WHERE user_id = ?", (user_id,)).fetchone()[0]
    posts = db.execute("SELECT COUNT(*) FROM posts WHERE user_id = ?", (user_id,)).fetchone()[0]
    activity = module_activity(db, user_id)
    forum = MODULE_BY_KEY["forum"]["accent"]
    return {
        "progress": _chart_series(
            "progress", [c["title"] for c in courses], [c["percent"] for c in courses],
            [MODULE_BY_KEY["infosys"]["accent"]], "%", 100, accent=True),
        "orders": _chart_series(
            "orders", [label for _, label, _c in _ORDER_SERIES],
            [by_status.get(key, 0) for key, _label, _c in _ORDER_SERIES],
            [color for _key, _label, color in _ORDER_SERIES], "pesanan"),
        "forum": _chart_series("forum", ["Topik dibuat", "Balasan"], [threads, posts], [forum, "#115E59"]),
        "modules": _chart_series(
            "modules", [m["name"] for m, _n in activity], [n for _m, n in activity],
            [m["accent"] for m, _n in activity], "aktivitas"),
    }


def user_stats(db, user_id):
    """Angka statistik lintas modul milik satu pengguna."""
    orders = db.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN status IN ('paid', 'completed') THEN total END), 0) AS spent "
        "FROM orders WHERE user_id = ?", (user_id,)).fetchone()
    courses = course_progress(db, user_id)
    measurable = [c["percent"] for c in courses if c["percent"] is not None]
    one = lambda sql: db.execute(sql, (user_id,)).fetchone()[0]  # noqa: E731 (sql tetap, bukan input)
    stats = {
        "orders": orders["n"],
        "spent": orders["spent"],
        "courses": len(courses),
        "avg_progress": round(sum(measurable) / len(measurable)) if measurable else None,
        "bookmarks": one("SELECT COUNT(*) FROM tutorial_bookmarks WHERE user_id = ?"),
        "threads": one("SELECT COUNT(*) FROM threads WHERE user_id = ?"),
        "posts": one("SELECT COUNT(*) FROM posts WHERE user_id = ?"),
        # E-Learning: kuis yang sudah lulus (dihitung per kuis, bukan per percobaan)
        "quizzes_passed": one("SELECT COUNT(DISTINCT quiz_id) FROM quiz_attempts WHERE user_id = ? AND passed = 1"),
        # Portal: artikel itu konten publik (bukan data pribadi), kategori favorit milik sendiri
        "articles": db.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
        "fav_categories": len([s for s in get_setting(user_id, "portal", "preferred_categories", "", db=db).split(",") if s.strip()]),
        # Information System: seluruh aktivitas dan jumlah login akun ini
        "activities": count_logs(db, user_id),
        "logins": count_logs(db, user_id, action="login"),
    }
    stats["is_empty"] = not any(stats[k] for k in ("orders", "courses", "bookmarks", "threads", "posts"))
    return stats, courses


def _csv_cell(value):
    text = "-" if value is None or value == "" else str(value)
    if text.lstrip()[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _csv_text(rows):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    for row in rows:
        writer.writerow([_csv_cell(cell) for cell in row])
    return buf.getvalue()


def logs_csv(db, user_id, module=None):
    """CSV seluruh log akun ini (bukan satu halaman). `module` hanya kunci aplikasi yang sah."""
    rows = [["Waktu", "Aplikasi", "Aktivitas", "Detail", "IP"]]
    sql = ("SELECT module_key, action, detail, ip_address, created_at "
           "FROM activity_logs WHERE user_id = ?")
    params = [user_id]
    if module:
        sql += " AND module_key = ?"
        params.append(module)
    sql += " ORDER BY created_at DESC, id DESC"
    for row in db.execute(sql, params):
        name = MODULE_BY_KEY.get(row["module_key"], {}).get("name") or "-"
        rows.append([
            format_time(row["created_at"]),
            name,
            action_label(row["action"]),
            row["detail"],
            row["ip_address"],
        ])
    return _csv_text(rows)


def stats_csv(db, user_id):
    """CSV angka, progres kelas, dan aktivitas aplikasi milik satu akun."""
    stats, courses = user_stats(db, user_id)
    rows = [["bagian", "label", "nilai"]]
    summary = (
        ("Jumlah pesanan", stats["orders"]),
        ("Total belanja", stats["spent"]),
        ("Kelas diikuti", stats["courses"]),
        ("Rata-rata progres", "-" if stats["avg_progress"] is None else stats["avg_progress"]),
        ("Tutorial tersimpan", stats["bookmarks"]),
        ("Topik dibuat", stats["threads"]),
        ("Balasan", stats["posts"]),
        ("Kuis lulus", stats["quizzes_passed"]),
        ("Kategori favorit", stats["fav_categories"]),
        ("Aktivitas tercatat", stats["activities"]),
        ("Riwayat masuk", stats["logins"]),
    )
    rows.extend(["ringkasan", label, value] for label, value in summary)
    for course in courses:
        rows.append(["progres", course["title"], "-" if course["percent"] is None else course["percent"]])
    rows.extend(["aktivitas", module["name"], count] for module, count in module_activity(db, user_id))
    return _csv_text(rows)


def initials(name):
    parts = (name or "").split()
    if not parts:
        return "?"
    return (parts[0][0] + (parts[-1][0] if len(parts) > 1 else "")).upper()

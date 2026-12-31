"""Simpan artikel Portal dan kelas E-Learning. Satu baris per pengguna per item."""
from flask import url_for

KINDS = ("article", "course")


def is_saved(db, user_id, kind, ref_id):
    if user_id is None or kind not in KINDS:
        return False
    return db.execute(
        "SELECT 1 FROM saved_items WHERE user_id = ? AND target_type = ? AND target_id = ?",
        (user_id, kind, ref_id),
    ).fetchone() is not None


def toggle_save(db, user_id, kind, ref_id, action, now):
    """Tambah atau hapus simpan. Mengembalikan True bila baris benar-benar berubah."""
    if action == "add":
        cur = db.execute(
            "INSERT OR IGNORE INTO saved_items (user_id, target_type, target_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, kind, ref_id, now),
        )
    else:
        cur = db.execute(
            "DELETE FROM saved_items WHERE user_id = ? AND target_type = ? AND target_id = ?",
            (user_id, kind, ref_id),
        )
    return cur.rowcount == 1


def list_saved(db, user_id):
    """Item tersimpan yang masih boleh tampil, terbaru dulu."""
    rows = db.execute(
        "SELECT s.target_type AS kind, s.target_id AS id, s.created_at AS saved_at, "
        "a.title AS title, a.slug AS slug "
        "FROM saved_items s "
        "JOIN articles a ON a.id = s.target_id "
        "WHERE s.user_id = ? AND s.target_type = 'article' "
        "AND a.publication_status = 'approved' AND a.moderation_status = 'visible' "
        "UNION ALL "
        "SELECT s.target_type, s.target_id, s.created_at, c.title, NULL "
        "FROM saved_items s "
        "JOIN courses c ON c.id = s.target_id "
        "WHERE s.user_id = ? AND s.target_type = 'course' "
        "AND c.is_published = 1 AND c.publication_status = 'approved' "
        "AND c.moderation_status = 'visible' "
        "ORDER BY saved_at DESC, kind, id DESC",
        (user_id, user_id),
    ).fetchall()
    items = []
    for row in rows:
        kind = row["kind"]
        items.append({
            "kind": kind,
            "id": row["id"],
            "title": row["title"],
            "label": "Artikel" if kind == "article" else "Kelas",
            "url": url_for("portal.article", slug=row["slug"]) if kind == "article"
            else url_for("elearning.course_detail", course_id=row["id"]),
            "remove_url": url_for("portal.save_article", slug=row["slug"]) if kind == "article"
            else url_for("elearning.save_course", course_id=row["id"]),
        })
    return items

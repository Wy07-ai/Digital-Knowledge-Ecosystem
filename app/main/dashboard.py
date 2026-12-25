"""Bagian isi Beranda: Lanjutkan belajar, artikel terbaru, topik belum terjawab, tutorial tersimpan.

Semua kueri hanya mengambil konten terbit dan tidak dimoderasi. Data pribadi (kelas dan tutorial tersimpan)
hanya dibaca untuk Member; untuk Guest nilainya tidak disertakan sama sekali. Bagian yang gagal dimuat bernilai
None sehingga bagian lain tetap tampil.
"""
import sqlite3

from flask import current_app, g, url_for

from ..db import get_db
from ..elearning.routes import progress_percent, resume_lessons
from .launcher import friendly_when

LEARNING_LIMIT = 3
ARTICLE_LIMIT = 3
THREAD_LIMIT = 4
TUTORIAL_LIMIT = 3


def _continue_learning(db, user_id):
    """Kelas yang diikuti dan belum selesai, yang terakhir dipelajari lebih dulu."""
    rows = db.execute(
        """
        SELECT id, title, total, done FROM (
          SELECT c.id, c.title, e.id AS enrollment_id,
                 (SELECT COUNT(*) FROM lessons l WHERE l.course_id = c.id
                   AND l.moderation_status = 'visible') AS total,
                 (SELECT COUNT(*) FROM lesson_progress lp JOIN lessons l ON l.id = lp.lesson_id
                   WHERE lp.user_id = e.user_id AND l.course_id = c.id
                     AND l.moderation_status = 'visible') AS done,
                 COALESCE((SELECT MAX(datetime(lp.completed_at)) FROM lesson_progress lp
                            JOIN lessons l ON l.id = lp.lesson_id
                            WHERE lp.user_id = e.user_id AND l.course_id = c.id),
                          datetime(e.enrolled_at)) AS last_activity
            FROM enrollments e JOIN courses c ON c.id = e.course_id
           WHERE e.user_id = ? AND c.is_published = 1 AND c.publication_status = 'approved'
             AND c.moderation_status = 'visible'
        ) WHERE total = 0 OR done < total
        ORDER BY last_activity DESC, enrollment_id DESC LIMIT ?
        """,
        (user_id, LEARNING_LIMIT),
    ).fetchall()
    targets = resume_lessons(user_id, [row["id"] for row in rows])
    items = []
    for row in rows:
        lesson = targets[row["id"]]
        url = (url_for("elearning.lesson", course_id=row["id"], order_no=lesson["order_no"]) if lesson
               else url_for("elearning.course_detail", course_id=row["id"]))
        items.append({"title": row["title"], "url": url, "percent": progress_percent(row["done"], row["total"])})
    return items


def _has_enrollment(db, user_id):
    return db.execute(
        "SELECT 1 FROM enrollments e JOIN courses c ON c.id = e.course_id WHERE e.user_id = ? "
        "AND c.is_published = 1 AND c.publication_status = 'approved' AND c.moderation_status = 'visible' LIMIT 1",
        (user_id,),
    ).fetchone() is not None


def _latest_articles(db):
    rows = db.execute(
        "SELECT title, slug, published_at FROM articles "
        "WHERE publication_status = 'approved' AND moderation_status = 'visible' "
        "ORDER BY datetime(published_at) DESC, id DESC LIMIT ?",
        (ARTICLE_LIMIT,),
    ).fetchall()
    return [{"title": r["title"], "url": url_for("portal.article", slug=r["slug"]),
             "meta": friendly_when(r["published_at"])} for r in rows]


def _unanswered_threads(db):
    """Sama dengan urutan "Belum terjawab" di Forum: belum ada solusi, balasan paling sedikit lebih dulu."""
    rows = db.execute(
        "SELECT t.id, t.title, (SELECT COUNT(*) FROM posts p WHERE p.thread_id = t.id "
        "AND p.moderation_status = 'visible') AS reply_count FROM threads t "
        "WHERE t.moderation_status = 'visible' AND t.is_solved = 0 "
        "ORDER BY reply_count ASC, datetime(t.created_at) DESC, t.id DESC LIMIT ?",
        (THREAD_LIMIT,),
    ).fetchall()
    return [{"title": r["title"], "url": url_for("forum.thread", thread_id=r["id"]),
             "meta": f"{r['reply_count']} balasan" if r["reply_count"] else "Belum ada balasan"} for r in rows]


def _saved_tutorials(db, user_id):
    rows = db.execute(
        "SELECT t.title, t.slug FROM tutorial_bookmarks b JOIN tutorials t ON t.id = b.tutorial_id "
        "WHERE b.user_id = ? AND t.publication_status = 'approved' AND t.moderation_status = 'visible' "
        "ORDER BY datetime(b.created_at) DESC, t.id DESC LIMIT ?",
        (user_id, TUTORIAL_LIMIT),
    ).fetchall()
    return [{"title": r["title"], "url": url_for("etutorial.tutorial", slug=r["slug"]), "meta": None} for r in rows]


def _safe(name, builder, *args):
    try:
        return builder(get_db(), *args)
    except sqlite3.Error:
        current_app.logger.warning("Bagian Beranda %s gagal dimuat", name, exc_info=True)
        return None


def build_sections():
    """Daftar bagian siap tampil. `items` = None berarti gagal dimuat, [] berarti kosong."""
    user = g.get("user")
    sections = []

    if user is not None:
        uid = user["id"]
        finished = _safe("kelas", _has_enrollment, uid)
        sections.append({
            "key": "belajar", "title": "Lanjutkan belajar",
            "items": _safe("belajar", _continue_learning, uid),
            "empty": "Semua kelas Anda sudah selesai." if finished else "Anda belum mengikuti kelas.",
            "action": "Pilih kelas baru" if finished else "Pilih kelas pertama",
            "url": url_for("elearning.index"),
        })

    sections.append({
        "key": "artikel", "title": "Artikel terbaru", "items": _safe("artikel", _latest_articles),
        "empty": "Belum ada artikel yang terbit.", "action": "Buka Portal", "url": url_for("portal.index"),
    })
    sections.append({
        "key": "topik", "title": "Topik belum terjawab", "items": _safe("topik", _unanswered_threads),
        "empty": "Tidak ada topik yang menunggu jawaban.",
        "action": "Buat topik baru" if user is not None else "Buka Forum",
        "url": url_for("forum.new_thread" if user is not None else "forum.index"),
    })

    if user is not None:
        sections.append({
            "key": "tersimpan", "title": "Tutorial tersimpan",
            "items": _safe("tersimpan", _saved_tutorials, user["id"]),
            "empty": "Belum ada tutorial yang Anda simpan.", "action": "Cari tutorial",
            "url": url_for("etutorial.index"),
        })
    return sections

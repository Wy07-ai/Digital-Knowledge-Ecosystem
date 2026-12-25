"""Progres belajar: langkah tutorial dan materi kelas."""
from .db import get_db


def tutorial_progress(user_id, tutorial_id):
    """{done: set nomor langkah selesai, total, percent, last: nomor langkah terakhir dibuka | None}."""
    db = get_db()
    rows = db.execute(
        "SELECT s.id, p.step_id IS NOT NULL AS done FROM tutorial_steps s "
        "LEFT JOIN tutorial_step_progress p ON p.step_id = s.id AND p.user_id = ? "
        "WHERE s.tutorial_id = ? ORDER BY s.step_no, s.id", (user_id, tutorial_id)).fetchall()
    last = db.execute("SELECT step_id FROM tutorial_last_step WHERE user_id = ? AND tutorial_id = ?",
                      (user_id, tutorial_id)).fetchone()
    done = {n for n, row in enumerate(rows, 1) if row["done"]}
    return {
        "done": done, "total": len(rows),
        "percent": len(done) * 100 // len(rows) if rows else 0,
        "last": next((n for n, row in enumerate(rows, 1) if last and row["id"] == last["step_id"]), None),
    }


def course_percent(user_id, course_id):
    total, done = get_db().execute(
        "SELECT COUNT(*), COUNT(p.lesson_id) FROM lessons l "
        "LEFT JOIN lesson_progress p ON p.lesson_id = l.id AND p.user_id = ? "
        "WHERE l.course_id = ? AND l.moderation_status = 'visible'", (user_id, course_id)).fetchone()
    return done * 100 // total if total else 0

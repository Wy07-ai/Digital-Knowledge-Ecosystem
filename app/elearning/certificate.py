"""Sertifikat kelas: hanya bila seluruh materi selesai dan semua kuis terbit sudah lulus."""
from datetime import datetime, timedelta, timezone

from ..ecommerce.invoice import build_invoice_pdf

WIB = timezone(timedelta(hours=7))
_BULAN = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")


def format_award_date(value):
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(WIB)
    return f"{dt.day} {_BULAN[dt.month - 1]} {dt.year}"


def award(db, user_id, course_id, course_title):
    """Data sertifikat, atau None bila syarat belum terpenuhi."""
    enrollment = db.execute(
        "SELECT completed_at FROM enrollments WHERE user_id = ? AND course_id = ?",
        (user_id, course_id),
    ).fetchone()
    if enrollment is None:
        return None
    lessons = db.execute(
        "SELECT COUNT(*) FROM lessons WHERE course_id = ? AND moderation_status = 'visible'",
        (course_id,),
    ).fetchone()[0]
    if not lessons:
        return None
    done = db.execute(
        "SELECT COUNT(*) FROM lesson_progress lp JOIN lessons l ON l.id = lp.lesson_id "
        "WHERE lp.user_id = ? AND l.course_id = ? AND l.moderation_status = 'visible'",
        (user_id, course_id),
    ).fetchone()[0]
    if done < lessons:
        return None
    quizzes = db.execute(
        "SELECT z.id, EXISTS ("
        "  SELECT 1 FROM quiz_attempts a WHERE a.quiz_id = z.id AND a.user_id = ? "
        "  AND a.passed = 1 AND a.status = 'submitted'"
        ") AS passed FROM quizzes z "
        "WHERE z.course_id = ? AND z.status = 'published' AND z.deleted_at IS NULL "
        "AND EXISTS (SELECT 1 FROM quiz_questions q WHERE q.quiz_id = z.id)",
        (user_id, course_id),
    ).fetchall()
    if not quizzes or any(not row["passed"] for row in quizzes):
        return None
    awarded_at = enrollment["completed_at"]
    if not awarded_at:
        awarded_at = db.execute(
            "SELECT MIN(COALESCE(a.submitted_at, a.taken_at)) FROM quiz_attempts a "
            "JOIN quizzes z ON z.id = a.quiz_id "
            "WHERE a.user_id = ? AND z.course_id = ? AND a.passed = 1 AND a.status = 'submitted'",
            (user_id, course_id),
        ).fetchone()[0]
    name = db.execute("SELECT full_name FROM users WHERE id = ?", (user_id,)).fetchone()["full_name"]
    return {
        "name": name,
        "title": course_title,
        "awarded_at": awarded_at or "",
        "date_label": format_award_date(awarded_at),
    }


def pdf_bytes(certificate):
    return build_invoice_pdf([
        "SERTIFIKAT PENYELESAIAN",
        "Digital Knowledge Ecosystem",
        "",
        "Diberikan kepada",
        certificate["name"],
        "",
        "atas penyelesaian kelas",
        certificate["title"],
        "",
        f"Tanggal: {certificate['date_label']}",
    ])

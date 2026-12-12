"""Riwayat pengerjaan kuis: untuk peserta (milik sendiri) dan untuk pengajar pemilik kelas.

Aturan akses:
  * Peserta hanya melihat percobaan miliknya sendiri.
  * Pengajar hanya melihat hasil kuis di kelas yang courses.creator_id-nya dirinya (lewat
    quiz_manage._owned, juga berlaku untuk admin). Bukan pemilik -> 404 tanpa membocorkan keberadaannya.
  * Semua halaman ini hanya MEMBACA percobaan; tidak ada jalan mengubah jawaban, waktu, atau nilai.
"""
from flask import abort, g, make_response, render_template, request

from ..db import get_db
from ..editor.access import editor_required
from ..utils import login_required
from . import bp, quiz as quizlib, quiz_flow as quizflow
from .quiz_manage import _owned

HISTORY_PAGE = 20
RESULTS_PAGE = 50


def _page():
    raw = request.args.get("hal", "1")
    return min(int(raw), 10000) if raw.isascii() and raw.isdigit() and int(raw) >= 1 else 1


def _rows(rows):
    """Tambahkan teks lama pengerjaan ke tiap baris (dict) untuk template."""
    out = []
    for row in rows:
        item = dict(row)
        item["duration"] = quizlib.format_duration(quizlib.duration_seconds(row))
        item["summary"] = quizlib.attempt_summary(row)
        out.append(item)
    return out


def _no_store(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/riwayat-kuis")
@login_required
def quiz_history():
    """Semua percobaan kuis milik pengguna yang login, di semua kelas."""
    db, user_id, page = get_db(), g.user["id"], _page()
    quizflow.expire_attempts(db, user_id, user_id=user_id)   # percobaan yang waktunya habis ditutup dulu
    rows, total = quizlib.history_for_user(db, user_id, HISTORY_PAGE, (page - 1) * HISTORY_PAGE)
    return _no_store(make_response(render_template(
        "elearning/quiz_history.html", page_title="Riwayat Kuis", attempts=_rows(rows), total=total,
        page=page, pages=max(1, -(-total // HISTORY_PAGE)))))


@bp.route("/kreator/kelas/<int:course_id>/kuis/<int:quiz_id>/hasil")
@editor_required("elearning")
def quiz_results(course_id, quiz_id):
    """Hasil semua peserta pada satu kuis di kelas milik pengajar."""
    course, quiz_row = _owned(course_id, quiz_id)
    db, page = get_db(), _page()
    quizflow.expire_attempts(db, g.user["id"], quiz_id=quiz_id)
    rows, total = quizlib.results_for_quiz(db, quiz_id, RESULTS_PAGE, (page - 1) * RESULTS_PAGE)
    return _no_store(make_response(render_template(
        "elearning/quiz_results.html", page_title=f"Hasil {quiz_row['title']}", course=course, quiz=quiz_row,
        stats=quizlib.quiz_stats(db, quiz_id), attempts=_rows(rows), total=total, page=page,
        pages=max(1, -(-total // RESULTS_PAGE)))))


@bp.route("/kreator/kelas/<int:course_id>/kuis/<int:quiz_id>/hasil/<int:attempt_id>")
@editor_required("elearning")
def quiz_result_detail(course_id, quiz_id, attempt_id):
    """Tinjauan satu percobaan peserta (hanya baca). Pengajar selalu melihat kunci dan pembahasan."""
    course, quiz_row = _owned(course_id, quiz_id)
    db = get_db()
    attempt = quizlib.get_attempt_for_quiz(db, quiz_id, attempt_id)
    if attempt is None:
        abort(404)
    snap, graded = quizlib.grade_attempt(db, attempt)
    return _no_store(make_response(render_template(
        "elearning/quiz_result_detail.html", page_title=f"Hasil {attempt['full_name']}", course=course,
        quiz=quiz_row, attempt=attempt, stats=quizlib.attempt_summary(attempt, graded), graded=graded,
        duration=quizlib.format_duration(quizlib.duration_seconds(attempt)),
        review=quizlib.build_review(snap, graded, True, True))))

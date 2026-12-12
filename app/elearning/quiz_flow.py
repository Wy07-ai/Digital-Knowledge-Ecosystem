"""Alur penutupan percobaan kuis: menilai, menyimpan, dan efek sampingnya (log, kelas selesai, notifikasi).

Tidak mengimpor routes.py. Dipakai oleh halaman pengerjaan, simpan otomatis, riwayat, dan tampilan pengajar.

Prinsip waktu habis: batas akhir hanya ditentukan server (quiz_attempts.deadline_at). Peserta yang tidak
pernah kembali tetap dinilai: percobaan yang lewat batas ditutup oleh expire_attempts() saat ada yang
membuka halaman terkait (peserta sendiri, daftar kelas, riwayat, atau hasil pengajar), memakai jawaban
terakhir yang tersimpan di server.
"""
import json
import sqlite3

from flask import current_app, url_for

from ..utils import log_activity, notify, now_iso
from . import quiz as quizlib
from .scoring import score_quiz

GRACE_SECONDS = quizlib.GRACE_SECONDS


def record_result(db, user_id, course_id, course_title, quiz_title, result, taken_at, system=False):
    """Efek setelah percobaan tersimpan: log, penyelesaian kelas, notifikasi (tanpa commit).

    system=True bila yang menutup bukan peserta itu sendiri (penyapu): log ditulis tanpa alamat IP
    penutupnya, supaya riwayat aktivitas peserta tidak memuat IP orang lain.
    """
    detail = f"{quiz_title}: skor {result['score']}" + (" (waktu habis)" if system else "")
    action = "quiz_passed" if result["passed"] else "quiz_failed"
    if system:
        db.execute("INSERT INTO activity_logs (user_id, module_key, action, detail, ip_address, created_at) "
                   "VALUES (?, 'elearning', ?, ?, NULL, ?)", (user_id, action, detail, now_iso()))
    else:
        log_activity("elearning", action, detail, user_id=user_id, commit=False)
    if not result["passed"]:
        return
    # Kelas selesai hanya bila SEMUA kuis terbit di kelas ini sudah lulus.
    if all(s["passed"] for s in quizlib.quiz_summaries(db, user_id, course_id)):
        if quizlib.complete_course(db, user_id, course_id, taken_at):
            notify(user_id, "Kelas selesai", f"Anda lulus kuis dan menyelesaikan kelas {course_title}.",
                   link=url_for("elearning.course_detail", course_id=course_id),
                   module="elearning", commit=False)


def close_attempt(db, attempt, responses, auto=False, system=False):
    """Nilai dan tutup satu percobaan terbuka. True bila kita yang menutupnya (bukan kiriman ganda).

    Tanpa commit. responses = jawaban mentah {id soal: jawaban}; penilaian memakai salinan soal
    percobaan ini, bukan soal terkini.
    """
    snap = json.loads(attempt["snapshot_json"])
    result = score_quiz(snap["questions"], responses, snap["pass_score"])
    if not quizlib.finish_attempt(db, attempt, result, auto=auto):
        return False
    info = db.execute("SELECT z.title AS quiz_title, z.course_id, c.title AS course_title FROM quizzes z "
                      "JOIN courses c ON c.id = z.course_id WHERE z.id = ?", (attempt["quiz_id"],)).fetchone()
    taken_at = db.execute("SELECT taken_at FROM quiz_attempts WHERE id = ?", (attempt["id"],)).fetchone()[0]
    record_result(db, attempt["user_id"], info["course_id"], info["course_title"], info["quiz_title"],
                  result, taken_at, system=system)
    return True


def close_with_saved_answers(db, attempt, system=False):
    """Tutup karena waktu habis memakai jawaban yang sudah tersimpan di server. Tanpa commit."""
    return close_attempt(db, attempt, quizlib.answers_from_json(attempt["answers_json"]), auto=True, system=system)


def expire_attempts(db, actor_id, user_id=None, course_id=None, quiz_id=None):
    """Tutup semua percobaan terbuka yang sudah lewat batas waktu (di luar toleransi), lalu COMMIT.

    Aman dipanggil berulang dan dari banyak permintaan sekaligus: tiap percobaan hanya ditutup
    sekali (UPDATE bersyarat status). Mengembalikan jumlah percobaan yang ditutup.
    """
    closed = 0
    try:
        for attempt in quizlib.open_attempts(db, user_id=user_id, course_id=course_id, quiz_id=quiz_id):
            left = quizlib.seconds_left(attempt)
            if left is not None and left < -GRACE_SECONDS:
                if close_with_saved_answers(db, attempt, system=attempt["user_id"] != actor_id):
                    closed += 1
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menutup percobaan kuis yang kedaluwarsa")
        return 0
    return closed

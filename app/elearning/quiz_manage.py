"""Pengelolaan kuis oleh pemilik kelas.

Satu pintu izin: _owned() menuntut courses.creator_id = pengguna aktif, juga untuk admin
(admin hanya mengelola kuis di kelas miliknya sendiri). Bukan pemilik -> 404, tanpa membocorkan
keberadaan kuis. Semua perubahan lewat POST ber-CSRF.
"""
import json
import secrets
import sqlite3

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..editor.access import editor_required
from ..module_settings import MSG_SAVE_FAILED
from ..utils import MSG_CSRF, csrf_valid, log_activity, now_iso
from . import bp, quiz as quizlib
from .scoring import RULES, TYPES, normalize_text, parse_number

MAX_QUESTIONS = 100
ROWS_MIN, ROWS_MAX = 6, 10
TYPE_LABELS = {"single": "Pilihan ganda", "multiple": "Pilihan ganda kompleks",
               "order": "Mengurutkan jawaban", "match": "Mencocokkan pasangan", "short": "Isian singkat"}
RULE_LABELS = {"partial_penalty": "Sebagian, pilihan salah mengurangi",
               "partial_strict": "Sebagian, hangus bila ada pilihan salah",
               "per_item": "Sebagian, per butir yang tepat", "all_or_nothing": "Harus benar semua"}


def _owned(course_id, quiz_id=None):
    db = get_db()
    course = db.execute("SELECT id, title FROM courses WHERE id = ? AND creator_id = ?",
                        (course_id, g.user["id"])).fetchone()
    if course is None:
        abort(404)
    if quiz_id is None:
        return course, None
    row = db.execute("SELECT * FROM quizzes WHERE id = ? AND course_id = ? AND deleted_at IS NULL",
                     (quiz_id, course_id)).fetchone()
    if row is None:
        abort(404)
    return course, row


def _int(text, low, high):
    text = (text or "").strip()
    if text.isascii() and text.isdigit() and len(text) <= 6 and low <= int(text) <= high:
        return int(text)
    return None


def _read_settings(form):
    values = {
        "title": " ".join(form.get("title", "").split()),
        "description": form.get("description", "").strip(),
        "duration_min": form.get("duration_min", "").strip(),
        "max_attempts": form.get("max_attempts", "").strip(),
        "pass_score": form.get("pass_score", "").strip(),
        "show_explanation": 1 if form.get("show_explanation") else 0,
        "show_answers": 1 if form.get("show_answers") else 0,
    }
    errors = []
    if not 1 <= len(values["title"]) <= 150:
        errors.append("Judul kuis harus 1 sampai 150 karakter.")
    if len(values["description"]) > 2000:
        errors.append("Deskripsi kuis maksimal 2.000 karakter.")
    duration = _int(values["duration_min"], 1, 60)
    if duration is None:
        errors.append("Durasi pengerjaan harus 1 sampai 60 menit.")
    attempts = _int(values["max_attempts"], 1, 20)
    if values["max_attempts"] and attempts is None:
        errors.append("Jumlah percobaan harus 1 sampai 20, atau kosongkan agar tanpa batas.")
    pass_score = _int(values["pass_score"], 0, 100)
    if pass_score is None:
        errors.append("Nilai lulus harus 0 sampai 100.")
    row = (values["title"], values["description"], duration, attempts, pass_score,
           values["show_explanation"], values["show_answers"])
    return values, row, errors


def _read_question(qtype, form):
    """(nilai kolom, daftar galat). Id butir acak agar tidak membocorkan kunci atau urutan."""
    errors = []
    text = form.get("question", "").strip()
    explanation = form.get("explanation", "").strip()
    points = _int(form.get("points"), 1, 100)
    if not 1 <= len(text) <= 2000:
        errors.append("Teks pertanyaan harus 1 sampai 2.000 karakter.")
    if len(explanation) > 2000:
        errors.append("Pembahasan maksimal 2.000 karakter.")
    if points is None:
        errors.append("Poin harus angka 1 sampai 100.")

    def field(name):
        value = form.get(name, "").strip()
        if len(value) > 500:
            errors.append("Setiap pilihan atau jawaban maksimal 500 karakter.")
        return value

    def new_id():
        return secrets.token_hex(4)

    def unique(values, message):
        if len({normalize_text(v) for v in values}) != len(values):
            errors.append(message)

    rule = form.get("rule", "")
    if qtype in RULES and rule not in RULES[qtype]:
        rule = RULES[qtype][0]
    data = {"rule": rule} if qtype in RULES else {}
    indexes = range(ROWS_MAX)
    if qtype in ("single", "multiple"):
        correct = set(form.getlist("correct"))
        options = [{"id": new_id(), "text": field(f"opt_{i}"), "correct": str(i) in correct} for i in indexes]
        if any(o["correct"] and not o["text"] for o in options):
            errors.append("Pilihan yang ditandai benar tidak boleh kosong.")
        data["options"] = [o for o in options if o["text"]]
        keys = sum(o["correct"] for o in data["options"])
        if len(data["options"]) < 2:
            errors.append("Isi minimal 2 pilihan jawaban.")
        unique([o["text"] for o in data["options"]], "Pilihan jawaban tidak boleh sama.")
        if qtype == "single" and keys != 1:
            errors.append("Pilihan ganda harus punya tepat satu jawaban benar.")
        if qtype == "multiple" and keys < 1:
            errors.append("Tandai minimal satu jawaban benar.")
    elif qtype == "order":
        data["items"] = [{"id": new_id(), "text": t} for t in (field(f"opt_{i}") for i in indexes) if t]
        if len(data["items"]) < 2:
            errors.append("Isi minimal 2 butir sesuai urutan yang benar.")
        unique([x["text"] for x in data["items"]], "Butir urutan tidak boleh sama.")
    elif qtype == "match":
        pairs = [(field(f"opt_{i}"), field(f"right_{i}")) for i in indexes]
        if any(bool(a) != bool(b) for a, b in pairs):
            errors.append("Setiap pasangan harus terisi di kedua sisi.")
        data["pairs"] = [{"id": new_id(), "left": a, "rid": new_id(), "right": b} for a, b in pairs if a and b]
        if len(data["pairs"]) < 2:
            errors.append("Isi minimal 2 pasangan.")
        unique([p["left"] for p in data["pairs"]], "Sisi kiri pasangan tidak boleh sama.")
        unique([p["right"] for p in data["pairs"]], "Sisi kanan pasangan tidak boleh sama.")
    else:
        data["answers"] = [t for t in (field(f"opt_{i}") for i in indexes) if t]
        data["mode"] = "number" if form.get("mode") == "number" else "text"
        data["case_sensitive"] = bool(form.get("case_sensitive"))
        data["ignore_punct"] = bool(form.get("ignore_punct"))
        data["tolerance"] = form.get("tolerance", "").strip()
        if not data["answers"]:
            errors.append("Isi minimal satu kunci jawaban.")
        if data["mode"] == "number":
            tolerance = parse_number(data["tolerance"] or "0")
            if any(parse_number(a) is None for a in data["answers"]) or tolerance is None or tolerance < 0:
                errors.append("Mode angka: kunci dan toleransi harus berupa angka, tanpa pemisah ribuan.")
        elif data["ignore_punct"] and any(not normalize_text(a, False, True) for a in data["answers"]):
            errors.append("Kunci jawaban tidak boleh hanya berisi tanda baca.")
    return (text, points, explanation or None, data), errors


def _save(quiz_id, course_id, action, work, message):
    """Jalankan perubahan dalam satu transaksi, catat log, beri pesan."""
    db = get_db()
    try:
        work(db)
        log_activity("elearning", action, f"Kuis #{quiz_id} di kelas #{course_id}", commit=False)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        current_app.logger.exception("Gagal menyimpan kuis id=%s", quiz_id)
        flash(MSG_SAVE_FAILED, "error")
        return False
    flash(message, "success")
    return True


def _editor_url(course_id, quiz_id):
    return url_for("elearning.quiz_manage_edit", course_id=course_id, quiz_id=quiz_id)


def _csrf_or_back(target):
    if csrf_valid():
        return None
    flash(MSG_CSRF, "error")
    return redirect(target)


BLANK = {"title": "", "description": "", "duration_min": 15, "max_attempts": 1, "pass_score": 70,
         "show_explanation": 1, "show_answers": 0}


@bp.route("/kreator/kelas/<int:course_id>/kuis", methods=["GET", "POST"])
@editor_required("elearning")
def quiz_manage_list(course_id):
    course, _ = _owned(course_id)
    values, errors = BLANK, []
    if request.method == "POST":
        back = _csrf_or_back(url_for("elearning.quiz_manage_list", course_id=course_id))
        if back:
            return back
        values, row, errors = _read_settings(request.form)
        if not errors:
            db = get_db()
            try:
                quiz_id = db.execute(
                    "INSERT INTO quizzes (course_id, title, description, duration_min, max_attempts, "
                    "pass_score, show_explanation, show_answers, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft')",
                    (course_id, *row)).lastrowid
                log_activity("elearning", "quiz_create", f"Kuis #{quiz_id} di kelas #{course_id}", commit=False)
                db.commit()
            except sqlite3.Error:
                db.rollback()
                current_app.logger.exception("Gagal membuat kuis di kelas id=%s", course_id)
                flash(MSG_SAVE_FAILED, "error")
                return redirect(url_for("elearning.quiz_manage_list", course_id=course_id))
            flash("Draft kuis dibuat. Tambahkan pertanyaan, lalu terbitkan.", "success")
            return redirect(_editor_url(course_id, quiz_id))
    quizzes = get_db().execute(
        "SELECT z.*, (SELECT COUNT(*) FROM quiz_questions q WHERE q.quiz_id = z.id) AS question_count "
        "FROM quizzes z WHERE z.course_id = ? AND z.deleted_at IS NULL ORDER BY z.id", (course_id,)).fetchall()
    return render_template("elearning/quiz_manage_list.html", page_title="Kelola Kuis", course=course,
                           quizzes=quizzes, values=values, errors=errors), 400 if errors else 200


@bp.route("/kreator/kelas/<int:course_id>/kuis/<int:quiz_id>", methods=["GET", "POST"])
@editor_required("elearning")
def quiz_manage_edit(course_id, quiz_id):
    course, quiz_row = _owned(course_id, quiz_id)
    questions = quizlib.get_questions(get_db(), quiz_id)
    values, errors = dict(quiz_row), []
    if request.method == "POST":
        back = _csrf_or_back(_editor_url(course_id, quiz_id))
        if back:
            return back
        action = request.form.get("action", "save")
        if action == "delete":
            # Hapus lunak: riwayat pengerjaan peserta tetap utuh.
            _save(quiz_id, course_id, "quiz_delete", lambda db: db.execute(
                "UPDATE quizzes SET deleted_at = ?, status = 'draft' WHERE id = ?", (now_iso(), quiz_id)),
                "Kuis dihapus. Riwayat pengerjaan tetap tersimpan.")
            return redirect(url_for("elearning.quiz_manage_list", course_id=course_id))
        if action not in ("save", "publish", "unpublish"):
            abort(400)
        values, row, errors = _read_settings(request.form)
        if action == "publish" and not questions:
            errors.append("Tambahkan minimal satu pertanyaan sebelum menerbitkan kuis.")
        if not errors:
            status = {"publish": "published", "unpublish": "draft"}.get(action, quiz_row["status"])
            message = {"publish": "Kuis diterbitkan.", "unpublish": "Kuis dikembalikan ke draft."}.get(
                action, "Pengaturan kuis disimpan.")
            _save(quiz_id, course_id, "quiz_" + action, lambda db: db.execute(
                "UPDATE quizzes SET title = ?, description = ?, duration_min = ?, max_attempts = ?, "
                "pass_score = ?, show_explanation = ?, show_answers = ?, status = ? WHERE id = ?",
                (*row, status, quiz_id)), message)
            return redirect(_editor_url(course_id, quiz_id))
    return render_template(
        "elearning/quiz_manage_edit.html", page_title="Edit Kuis", course=course, quiz=quiz_row,
        questions=questions, values=values, errors=errors, type_labels=TYPE_LABELS,
        total_points=sum(q["points"] for q in questions)), 400 if errors else 200


def _form_values(question):
    """Isi formulir dari soal tersimpan."""
    data = question["data"]
    values = {"question": question["question"], "points": question["points"],
              "explanation": question["explanation"] or "", "rule": data.get("rule", ""),
              "mode": data.get("mode", "text"), "tolerance": data.get("tolerance", ""),
              "case_sensitive": data.get("case_sensitive"), "ignore_punct": data.get("ignore_punct")}
    rows = data.get("options") or data.get("items")
    if rows:
        values.update({f"opt_{i}": o["text"] for i, o in enumerate(rows)})
        values["correct"] = [str(i) for i, o in enumerate(rows) if o.get("correct")]
    for i, pair in enumerate(data.get("pairs", [])):
        values[f"opt_{i}"], values[f"right_{i}"] = pair["left"], pair["right"]
    values.update({f"opt_{i}": a for i, a in enumerate(data.get("answers", []))})
    return values


@bp.route("/kreator/kelas/<int:course_id>/kuis/<int:quiz_id>/soal/baru/<qtype>", methods=["GET", "POST"])
@bp.route("/kreator/kelas/<int:course_id>/kuis/<int:quiz_id>/soal/<int:question_id>", methods=["GET", "POST"])
@editor_required("elearning")
def quiz_manage_question(course_id, quiz_id, qtype=None, question_id=None):
    course, quiz_row = _owned(course_id, quiz_id)
    questions = quizlib.get_questions(get_db(), quiz_id)
    current = None
    if question_id is not None:
        current = next((q for q in questions if q["id"] == question_id), None)
        if current is None:
            abort(404)
        qtype = current["qtype"]
    if qtype not in TYPES:
        abort(404)
    values = _form_values(current) if current else {"points": 1}
    errors = []
    if request.method == "POST":
        back = _csrf_or_back(request.path)
        if back:
            return back
        (text, points, explanation, data), errors = _read_question(qtype, request.form)
        if current is None and len(questions) >= MAX_QUESTIONS:
            errors.append(f"Satu kuis maksimal {MAX_QUESTIONS} pertanyaan.")
        if not errors:
            def work(db):
                quizlib.freeze_history(db, quiz_row)
                row = (text, points, explanation, json.dumps(data, ensure_ascii=False))
                if current:
                    # Kolom format lama dikosongkan; data_json menjadi satu-satunya sumber.
                    db.execute("UPDATE quiz_questions SET question = ?, points = ?, explanation = ?, data_json = ?, "
                               "option_a = NULL, option_b = NULL, option_c = NULL, option_d = NULL, "
                               "correct_option = NULL WHERE id = ? AND quiz_id = ?", (*row, question_id, quiz_id))
                else:
                    db.execute(
                        "INSERT INTO quiz_questions (question, points, explanation, data_json, qtype, quiz_id, "
                        "position) VALUES (?, ?, ?, ?, ?, ?, "
                        "(SELECT COALESCE(MAX(position), 0) + 1 FROM quiz_questions WHERE quiz_id = ?))",
                        (*row, qtype, quiz_id, quiz_id))
            _save(quiz_id, course_id, "quiz_question_save", work, "Pertanyaan disimpan.")
            return redirect(_editor_url(course_id, quiz_id))
        values = request.form.to_dict()
        values["correct"] = request.form.getlist("correct")
    filled = [int(k.split("_")[1]) for k, v in values.items() if k.startswith(("opt_", "right_")) and v]
    rows = min(ROWS_MAX, max([ROWS_MIN] + [i + 3 for i in filled]))
    return render_template(
        "elearning/quiz_manage_question.html", page_title="Pertanyaan Kuis", course=course, quiz=quiz_row,
        qtype=qtype, type_label=TYPE_LABELS[qtype], values=values, errors=errors, rows=rows,
        rules=[(r, RULE_LABELS[r]) for r in RULES.get(qtype, ())]), 400 if errors else 200


@bp.post("/kreator/kelas/<int:course_id>/kuis/<int:quiz_id>/soal/<int:question_id>/<action>")
@editor_required("elearning")
def quiz_manage_question_action(course_id, quiz_id, question_id, action):
    _course, quiz_row = _owned(course_id, quiz_id)
    ids = [q["id"] for q in quizlib.get_questions(get_db(), quiz_id)]
    if question_id not in ids or action not in ("up", "down", "delete"):
        abort(404)
    back = _csrf_or_back(_editor_url(course_id, quiz_id))
    if back:
        return back
    if action == "delete" and len(ids) == 1 and quiz_row["status"] == "published":
        flash("Kuis terbit harus punya pertanyaan. Kembalikan ke draft dulu.", "error")
        return redirect(_editor_url(course_id, quiz_id))

    def work(db):
        quizlib.freeze_history(db, quiz_row)
        index = ids.index(question_id)
        if action == "delete":
            db.execute("DELETE FROM quiz_questions WHERE id = ? AND quiz_id = ?", (question_id, quiz_id))
            ids.pop(index)
        else:
            other = index + (-1 if action == "up" else 1)
            if 0 <= other < len(ids):
                ids[index], ids[other] = ids[other], ids[index]
        db.executemany("UPDATE quiz_questions SET position = ? WHERE id = ?",
                       [(pos, qid) for pos, qid in enumerate(ids, 1)])

    _save(quiz_id, course_id, "quiz_question_" + action, work,
          "Pertanyaan dihapus." if action == "delete" else "Urutan diperbarui.")
    return redirect(_editor_url(course_id, quiz_id))

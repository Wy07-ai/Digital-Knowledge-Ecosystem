"""Logika kuis E-Learning (UC-EL-05 mengerjakan kuis, UC-EL-06 melihat hasil).

Modul ini sengaja TIDAK mengimpor routes.py: isinya fungsi murni (grade) dan akses data,
sehingga mudah diuji dan tidak membuat impor melingkar. View-nya ada di routes.py.

Aturan keamanan yang dijaga di sini:
  * Penilaian hanya terjadi di server lewat grade(). Server tidak pernah menerima skor dari klien;
    yang diterima hanya pilihan jawaban (a/b/c/d) per soal.
  * Kueri untuk halaman pengerjaan (get_public_questions) TIDAK mengambil correct_option dan
    explanation, jadi kunci jawaban tidak mungkin ikut ke HTML sebelum kuis dikumpulkan.
"""
import json
import math
import random
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from .scoring import clean_response, score_question, score_quiz

OPTION_KEYS = ("a", "b", "c", "d")
DEFAULT_PASS_SCORE = 70
# Toleransi (detik) untuk pengiriman otomatis yang tiba terlambat karena jaringan. Lewat dari ini,
# isi kiriman diabaikan dan yang dinilai adalah jawaban terakhir yang sudah tersimpan di server.
GRACE_SECONDS = 5
MAX_SAVE_BYTES = 64 * 1024


# --------------------------------------------------------------------------
# Penilaian (fungsi murni)
# --------------------------------------------------------------------------
def _norm(value):
    """Pilihan jawaban -> huruf kecil tanpa spasi; bukan teks -> ''."""
    return value.strip().lower() if isinstance(value, str) else ""


def question_options(question):
    """[(kunci, teks), ...] untuk opsi yang terisi. Opsi a dan b wajib; c dan d boleh kosong."""
    q = dict(question)
    options = []
    for key in OPTION_KEYS:
        text = q.get(f"option_{key}")
        if text is not None and str(text).strip() != "":
            options.append((key, text))
    return options


def _clamp_pass_score(pass_score):
    try:
        value = int(pass_score)
    except (TypeError, ValueError):
        return DEFAULT_PASS_SCORE
    return max(0, min(100, value))


def grade(questions, answers, pass_score):
    """Nilai satu percobaan kuis. Fungsi murni: tanpa database, tanpa Flask.

    questions  : iterable soal (dict/Row) dengan kunci id, correct_option, option_a..option_d.
    answers    : mapping id soal -> pilihan peserta ('a'..'d'). Kunci boleh int atau str.
                 Soal tanpa jawaban, jawaban di luar opsi yang ada, atau bukan teks dihitung salah.
    pass_score : nilai minimal lulus (0-100); nilai di luar rentang dipotong ke rentang itu.

    score = persen benar dibulatkan KE BAWAH, supaya `score >= pass_score` selalu sama dengan
    "benar/total >= pass_score%". Pembulatan biasa bisa meluluskan 69,5% sebagai 70.
    Kuis tanpa soal tidak pernah lulus.

    Mengembalikan dict: total, correct, score, passed, pass_score, results. Setiap elemen results:
    question_id, chosen (None bila kosong/tidak valid), correct_option, answered, is_correct.
    """
    pass_score = _clamp_pass_score(pass_score)
    answers = answers if isinstance(answers, dict) else {}
    normalized = {str(k): v for k, v in answers.items()}

    results, correct = [], 0
    for question in questions:
        q = dict(question)
        qid = q["id"]
        allowed = {key for key, _text in question_options(q)}
        chosen = _norm(normalized.get(str(qid)))
        chosen = chosen if chosen in allowed else None
        right = _norm(q.get("correct_option"))
        item = {"id": qid, "qtype": "single", "points": 1,
                "data": {"options": [{"id": k, "correct": k == right} for k in allowed]}}
        is_correct = score_question(item, chosen)["status"] == "correct"
        correct += is_correct
        results.append({
            "question_id": qid,
            "chosen": chosen,
            "correct_option": right,
            "answered": chosen is not None,
            "is_correct": is_correct,
        })

    total = len(results)
    score = (correct * 100) // total if total else 0
    passed = total > 0 and correct * 100 >= pass_score * total
    return {"total": total, "correct": correct, "score": score, "passed": passed,
            "pass_score": pass_score, "results": results}


def answers_to_json(results):
    """Jawaban tersimpan: {"<id soal>": "a"} hanya untuk soal yang dijawab (format sama dengan seed)."""
    return json.dumps({str(r["question_id"]): r["chosen"] for r in results if r["chosen"]},
                      ensure_ascii=False, sort_keys=True)


def answers_from_json(text):
    """answers_json -> dict; data rusak/kosong menghasilkan {} (tidak membuat halaman hasil error)."""
    try:
        data = json.loads(text) if text else {}
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# --------------------------------------------------------------------------
# Akses data
# --------------------------------------------------------------------------
def get_quiz(db, course_id, quiz_id=None):
    """Kuis terbit milik kelas ini yang punya soal. Tanpa quiz_id: yang pertama dibuat."""
    extra, params = (" AND z.id = ?", (course_id, quiz_id)) if quiz_id else ("", (course_id,))
    return db.execute(
        "SELECT z.* FROM quizzes z WHERE z.course_id = ? AND z.status = 'published' AND z.deleted_at IS NULL "
        "AND EXISTS (SELECT 1 FROM quiz_questions q WHERE q.quiz_id = z.id)" + extra + " ORDER BY z.id LIMIT 1",
        params,
    ).fetchone()


def get_questions(db, quiz_id):
    """Soal lengkap BESERTA kunci, bentuk baku scoring.py. Jangan kirim langsung ke peramban."""
    rows = db.execute("SELECT * FROM quiz_questions WHERE quiz_id = ? ORDER BY position, id", (quiz_id,))
    questions = []
    for row in rows.fetchall():
        data = json.loads(row["data_json"]) if row["data_json"] else {"options": [
            {"id": key, "text": text, "correct": key == row["correct_option"]}
            for key, text in question_options(row)]}
        questions.append({"id": row["id"], "qtype": row["qtype"], "question": row["question"],
                          "points": row["points"], "explanation": row["explanation"], "data": data})
    return questions


def snapshot(db, quiz, shuffle=True):
    """Salinan beku soal untuk satu percobaan; urutan tampil butir urutan/pasangan diacak di sini."""
    questions = get_questions(db, quiz["id"])
    for q in questions:
        if q["qtype"] in ("order", "match"):
            key = "id" if q["qtype"] == "order" else "rid"
            correct = [x[key] for x in q["data"]["items" if q["qtype"] == "order" else "pairs"]]
            shown = list(correct)
            if shuffle:
                random.SystemRandom().shuffle(shown)
                if shown == correct:
                    shown = shown[1:] + shown[:1]
            q["display"] = shown
    return {"title": quiz["title"], "pass_score": quiz["pass_score"], "questions": questions}


def public_questions(snap):
    """Daftar putih untuk halaman pengerjaan: tanpa kunci, aturan, atau pembahasan."""
    out = []
    for q in snap["questions"]:
        data, item = q["data"], {"id": q["id"], "qtype": q["qtype"], "question": q["question"],
                                 "points": q["points"]}
        if q["qtype"] in ("single", "multiple"):
            item["options"] = [(o["id"], o["text"]) for o in data["options"]]
        elif q["qtype"] == "order":
            texts = {x["id"]: x["text"] for x in data["items"]}
            item["items"] = [(i, texts[i]) for i in q["display"]]
        elif q["qtype"] == "match":
            texts = {p["rid"]: p["right"] for p in data["pairs"]}
            item["lefts"] = [(p["id"], p["left"]) for p in data["pairs"]]
            item["rights"] = [(i, texts[i]) for i in q["display"]]
        else:
            item["numeric"] = data.get("mode") == "number"
        out.append(item)
    return out


def freeze_history(db, quiz):
    """Panggil SEBELUM soal diubah/dihapus: percobaan lama tanpa salinan diberi salinan saat ini."""
    db.execute("UPDATE quiz_attempts SET snapshot_json = ? WHERE quiz_id = ? AND snapshot_json IS NULL",
               (json.dumps(snapshot(db, quiz, shuffle=False), ensure_ascii=False), quiz["id"]))


def attempt_count(db, user_id, quiz_id):
    return db.execute("SELECT COUNT(*) FROM quiz_attempts WHERE user_id = ? AND quiz_id = ?",
                      (user_id, quiz_id)).fetchone()[0]


def open_attempt(db, user_id, quiz_id):
    return db.execute("SELECT * FROM quiz_attempts WHERE user_id = ? AND quiz_id = ? AND status = 'in_progress'",
                      (user_id, quiz_id)).fetchone()


def start_attempt(db, user_id, quiz):
    """Mulai percobaan (atau lanjutkan yang masih terbuka). None bila jatah habis. Tanpa commit."""
    current = open_attempt(db, user_id, quiz["id"])
    if current is not None:
        return current
    if quiz["max_attempts"] and attempt_count(db, user_id, quiz["id"]) >= quiz["max_attempts"]:
        return None
    now = datetime.now(timezone.utc)
    deadline = (now + timedelta(minutes=quiz["duration_min"])).isoformat() if quiz["duration_min"] else None
    db.execute(
        "INSERT INTO quiz_attempts (user_id, quiz_id, score, passed, taken_at, status, deadline_at, snapshot_json, "
        "started_at) VALUES (?, ?, 0, 0, ?, 'in_progress', ?, ?, ?)",
        (user_id, quiz["id"], now.isoformat(timespec="seconds"), deadline,
         json.dumps(snapshot(db, quiz), ensure_ascii=False), now.isoformat(timespec="seconds")))
    return open_attempt(db, user_id, quiz["id"])


def parse_ts(text):
    """Stempel waktu tersimpan -> datetime UTC, atau None bila kosong/rusak. Tanpa zona dianggap UTC."""
    try:
        value = datetime.fromisoformat(str(text).replace(" ", "T", 1)) if text else None
    except ValueError:
        return None
    if value is not None and value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value


def seconds_left(attempt, now=None):
    """Sisa detik menurut jam SERVER (dibulatkan ke atas); None bila kuis tanpa batas waktu.

    <= 0 berarti waktu sudah habis. Satu-satunya sumber kebenaran waktu: peramban hanya menampilkan.
    """
    deadline = parse_ts(attempt["deadline_at"])
    if deadline is None:
        return None
    return math.ceil((deadline - (now or datetime.now(timezone.utc))).total_seconds())


def saved_responses(snap, attempt):
    """Jawaban yang tersimpan di server untuk percobaan ini, sudah dibersihkan menurut soalnya."""
    stored = answers_from_json(attempt["answers_json"])
    out = {}
    for q in snap["questions"]:
        value = clean_response(q, stored.get(str(q["id"])))
        if value is not None:
            out[str(q["id"])] = value
    return out


def save_answers(db, attempt, snap, raw_answers, now=None):
    """Simpan jawaban sementara (menggantikan isi sebelumnya). Tanpa commit.

    Hanya jawaban untuk soal percobaan ini yang diterima; id asing dibuang, bentuk jawaban dibersihkan
    seperti saat penilaian. Mengembalikan (jumlah soal terjawab, tersimpan?) - tersimpan False bila
    percobaan sudah ditutup di antara pemeriksaan dan penulisan.
    """
    raw_answers = raw_answers if isinstance(raw_answers, dict) else {}
    cleaned = {}
    for q in snap["questions"]:
        value = clean_response(q, raw_answers.get(str(q["id"])))
        if value is not None:
            cleaned[str(q["id"])] = value
    stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    saved = db.execute(
        "UPDATE quiz_attempts SET answers_json = ?, last_saved_at = ? WHERE id = ? AND status = 'in_progress'",
        (json.dumps(cleaned, ensure_ascii=False, sort_keys=True), stamp, attempt["id"])).rowcount == 1
    return len(cleaned), saved


def summarize(result):
    """Ringkasan hasil untuk result_json: jumlah per status dan poin (teks agar pecahan tidak hilang)."""
    counts = {"correct": 0, "partial": 0, "wrong": 0, "unanswered": 0}
    for r in result["results"]:
        if r["response"] is None:
            counts["unanswered"] += 1
        elif r["status"] == "correct":
            counts["correct"] += 1
        elif r["status"] == "partial":
            counts["partial"] += 1
        else:
            counts["wrong"] += 1
    return {**counts, "total": result["total"], "earned": str(result["earned"]), "max": int(result["max"])}


def fmt_points(value):
    """Fraction/angka -> teks poin: 3, 2.5, 0.33 (maksimal dua desimal, tanpa nol di belakang)."""
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def attempt_summary(attempt, graded=None):
    """Ringkasan tersimpan (result_json) atau, untuk percobaan lama, dihitung dari hasil penilaian ulang."""
    try:
        data = json.loads(attempt["result_json"]) if attempt["result_json"] else None
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict) and {"correct", "partial", "wrong", "unanswered", "earned", "max"} <= data.keys():
        try:
            return {**data, "earned_text": fmt_points(Fraction(str(data["earned"])))}
        except (ValueError, ZeroDivisionError):
            pass
    if graded is None:
        return None
    data = summarize(graded)
    return {**data, "earned_text": fmt_points(graded["earned"])}


def duration_seconds(attempt):
    """Lama pengerjaan dalam detik; None bila tidak tercatat (percobaan lama atau belum selesai)."""
    if not attempt["result_json"]:
        return None
    start, end = parse_ts(attempt["started_at"]), parse_ts(attempt["submitted_at"])
    if start is None or end is None:
        return None
    return max(0, int((end - start).total_seconds()))


def format_duration(seconds):
    if seconds is None:
        return "Tidak tercatat"
    minutes, rest = divmod(int(seconds), 60)
    if not minutes:
        return f"{rest} detik"
    return f"{minutes} menit" + (f" {rest} detik" if rest else "")


def finish_attempt(db, attempt, result, auto=False, now=None):
    """Tutup percobaan terbuka. False bila sudah ditutup (kirim ganda). Tanpa commit.

    Waktu selesai dicatat tidak melebihi batas akhir, jadi percobaan yang ditutup belakangan oleh
    penyapu (peserta tidak pernah kembali) tetap menunjukkan lama pengerjaan yang benar.
    Jawaban yang disimpan adalah bentuk baku hasil penilaian, bukan kiriman mentah.
    """
    ended = now or datetime.now(timezone.utc)
    deadline = parse_ts(attempt["deadline_at"])
    if deadline is not None:
        ended = min(ended, deadline)
    stamp = ended.isoformat(timespec="seconds")
    answers = {str(r["question_id"]): r["response"] for r in result["results"] if r["response"] is not None}
    return db.execute(
        "UPDATE quiz_attempts SET status = 'submitted', score = ?, passed = ?, answers_json = ?, taken_at = ?, "
        "submitted_at = ?, auto_submitted = ?, result_json = ? WHERE id = ? AND status = 'in_progress'",
        (result["score"], int(result["passed"]), json.dumps(answers, ensure_ascii=False, sort_keys=True), stamp,
         stamp, int(bool(auto)), json.dumps(summarize(result)), attempt["id"])).rowcount == 1


def open_attempts(db, user_id=None, course_id=None, quiz_id=None):
    """Percobaan yang masih terbuka, disaring per peserta, kelas, atau kuis (minimal satu saringan)."""
    assert user_id or course_id or quiz_id
    where, params = ["a.status = 'in_progress'"], []
    for column, value in (("a.user_id", user_id), ("z.course_id", course_id), ("a.quiz_id", quiz_id)):
        if value:
            where.append(f"{column} = ?")
            params.append(value)
    return db.execute("SELECT a.* FROM quiz_attempts a JOIN quizzes z ON z.id = a.quiz_id WHERE " + " AND ".join(where),
                      params).fetchall()


def get_attempt(db, user_id, course_id, attempt_id):
    """Percobaan SELESAI milik user_id untuk kelas ini, atau None."""
    return db.execute(
        "SELECT a.*, q.title AS quiz_title, q.pass_score AS pass_score, q.show_answers, q.show_explanation, "
        "q.max_attempts, q.status AS quiz_status, q.deleted_at "
        "FROM quiz_attempts a JOIN quizzes q ON q.id = a.quiz_id "
        "WHERE a.id = ? AND a.user_id = ? AND q.course_id = ? AND a.status = 'submitted'",
        (attempt_id, user_id, course_id),
    ).fetchone()


def grade_attempt(db, attempt):
    """(salinan soal, hasil) untuk percobaan selesai; memakai salinan beku bila ada."""
    if attempt["snapshot_json"]:
        snap = json.loads(attempt["snapshot_json"])
    else:
        quiz = db.execute("SELECT * FROM quizzes WHERE id = ?", (attempt["quiz_id"],)).fetchone()
        snap = snapshot(db, quiz, shuffle=False)
    return snap, score_quiz(snap["questions"], answers_from_json(attempt["answers_json"]), snap["pass_score"])


def quiz_summaries(db, user_id, course_id):
    """Ringkasan tiap kuis terbit di kelas ini untuk tombol di detail kelas dan Ruang Belajar."""
    rows = db.execute(
        "SELECT z.id, z.title, z.description, z.pass_score, z.duration_min, z.max_attempts, "
        "(SELECT COUNT(*) FROM quiz_questions q WHERE q.quiz_id = z.id) AS question_count, "
        "(SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id = z.id AND a.user_id = ?) AS used, "
        "(SELECT COUNT(*) FROM quiz_attempts a WHERE a.quiz_id = z.id AND a.user_id = ? "
        "  AND a.status = 'submitted') AS attempts, "
        "(SELECT MAX(score) FROM quiz_attempts a WHERE a.quiz_id = z.id AND a.user_id = ? "
        "  AND a.status = 'submitted') AS best_score, "
        "EXISTS (SELECT 1 FROM quiz_attempts a WHERE a.quiz_id = z.id AND a.user_id = ? AND a.passed = 1) AS passed, "
        "EXISTS (SELECT 1 FROM quiz_attempts a WHERE a.quiz_id = z.id AND a.user_id = ? "
        "  AND a.status = 'in_progress') AS in_progress "
        "FROM quizzes z WHERE z.course_id = ? AND z.status = 'published' AND z.deleted_at IS NULL ORDER BY z.id",
        (user_id, user_id, user_id, user_id, user_id, course_id),
    ).fetchall()
    return [dict(r) for r in rows if r["question_count"]]


def complete_course(db, user_id, course_id, completed_at):
    """Tandai kelas selesai setelah lulus kuis (tanpa commit).

    * enrollments.completed_at diisi sekali; kelulusan berikutnya tidak menimpa tanggal pertama.
    * progress_percent tidak punya kolom sendiri (selalu dihitung dari lesson_progress), jadi progres
      100% dicapai dengan menandai semua materi selesai. INSERT OR IGNORE menjaga tanggal selesai
      materi yang sudah ada.
    Mengembalikan True bila ini kelulusan pertama yang menyelesaikan kelas.
    """
    cur = db.execute(
        "UPDATE enrollments SET completed_at = ? "
        "WHERE user_id = ? AND course_id = ? AND completed_at IS NULL",
        (completed_at, user_id, course_id),
    )
    db.execute(
        "INSERT OR IGNORE INTO lesson_progress (user_id, lesson_id, completed_at) "
        "SELECT ?, id, ? FROM lessons WHERE course_id = ?",
        (user_id, completed_at, course_id),
    )
    return cur.rowcount > 0


# --------------------------------------------------------------------------
# Tinjauan jawaban (dipakai halaman hasil peserta dan tampilan pengajar)
# --------------------------------------------------------------------------
def _review_rows(question, response):
    """Baris tampilan satu soal urutan/pasangan: (teks, jawaban peserta, kunci)."""
    qtype, data = question["qtype"], question["data"]
    if qtype == "order":
        return [(item["text"], (response or {}).get(item["id"]), pos)
                for pos, item in enumerate(data["items"], 1)]
    if qtype == "match":
        rights = {p["rid"]: p["right"] for p in data["pairs"]}
        return [(p["left"], rights.get((response or {}).get(p["id"])), p["right"]) for p in data["pairs"]]
    return []


def build_review(snap, graded, show_keys, show_explanation):
    """Daftar tinjauan per soal. Kunci hanya ikut bila show_keys; pembahasan hanya bila show_explanation.

    Status benar/salah/sebagian per soal selalu ada. Pemanggil yang memutuskan boleh tidaknya kunci tampil.
    """
    review = []
    for number, (q, r) in enumerate(zip(snap["questions"], graded["results"]), start=1):
        rows = _review_rows(q, r["response"])
        if q["qtype"] == "order":
            rows.sort(key=lambda row: row[1] or 99)
        if not show_keys:
            rows = [(text, mine, None) for text, mine, _key in rows]
            if q["qtype"] == "order":
                rows.sort(key=lambda row: (row[1] or 99, row[0]))
        chosen = r["response"] if q["qtype"] == "multiple" else [r["response"]]
        review.append({
            "number": number, "qtype": q["qtype"], "question": q["question"], "rows": rows,
            "options": [(o["id"], o["text"], o["id"] in (chosen or []), show_keys and o["correct"])
                        for o in q["data"].get("options", [])],
            "typed": r["response"] if q["qtype"] == "short" else None,
            "accepted": q["data"].get("answers") if show_keys and q["qtype"] == "short" else None,
            "status": r["status"], "answered": r["response"] is not None,
            "earned": fmt_points(r["earned"]), "points": r["points"],
            "explanation": q["explanation"] if show_explanation else None,
        })
    return review


# --------------------------------------------------------------------------
# Riwayat dan hasil peserta
# --------------------------------------------------------------------------
_ATTEMPT_COLUMNS = ("a.id, a.user_id, a.quiz_id, a.status, a.score, a.passed, a.started_at, a.submitted_at, "
                    "a.taken_at, a.auto_submitted, a.result_json")


def history_for_user(db, user_id, limit=20, offset=0):
    """(baris, total) percobaan milik peserta ini di semua kelas, terbaru dulu. 'number' = percobaan ke-n."""
    rows = db.execute(
        "SELECT * FROM (SELECT " + _ATTEMPT_COLUMNS + ", z.title AS quiz_title, z.course_id, c.title AS course_title, "
        "z.status AS quiz_status, z.deleted_at, ROW_NUMBER() OVER (PARTITION BY a.quiz_id ORDER BY a.id) AS number "
        "FROM quiz_attempts a JOIN quizzes z ON z.id = a.quiz_id JOIN courses c ON c.id = z.course_id "
        "WHERE a.user_id = ?) ORDER BY id DESC LIMIT ? OFFSET ?", (user_id, limit, offset)).fetchall()
    total = db.execute("SELECT COUNT(*) FROM quiz_attempts WHERE user_id = ?", (user_id,)).fetchone()[0]
    return rows, total


def results_for_quiz(db, quiz_id, limit=50, offset=0):
    """(baris, total) semua percobaan peserta pada satu kuis, terbaru dulu (tampilan pengajar)."""
    rows = db.execute(
        "SELECT * FROM (SELECT " + _ATTEMPT_COLUMNS + ", u.full_name, "
        "ROW_NUMBER() OVER (PARTITION BY a.user_id ORDER BY a.id) AS number "
        "FROM quiz_attempts a JOIN users u ON u.id = a.user_id WHERE a.quiz_id = ?) "
        "ORDER BY id DESC LIMIT ? OFFSET ?", (quiz_id, limit, offset)).fetchall()
    total = db.execute("SELECT COUNT(*) FROM quiz_attempts WHERE quiz_id = ?", (quiz_id,)).fetchone()[0]
    return rows, total


def quiz_stats(db, quiz_id):
    row = db.execute(
        "SELECT COUNT(*) AS attempts, COUNT(DISTINCT user_id) AS participants, AVG(score) AS average, "
        "MAX(score) AS best, COALESCE(SUM(passed), 0) AS passed FROM quiz_attempts "
        "WHERE quiz_id = ? AND status = 'submitted'", (quiz_id,)).fetchone()
    working = db.execute("SELECT COUNT(*) FROM quiz_attempts WHERE quiz_id = ? AND status = 'in_progress'",
                         (quiz_id,)).fetchone()[0]
    return {"attempts": row["attempts"], "participants": row["participants"], "working": working,
            "average": round(row["average"]) if row["average"] is not None else None,
            "best": row["best"], "pass_rate": round(100 * row["passed"] / row["attempts"]) if row["attempts"] else None}


def get_attempt_for_quiz(db, quiz_id, attempt_id):
    """Percobaan SELESAI pada kuis ini beserta nama pesertanya (untuk pengajar pemilik kelas)."""
    return db.execute(
        "SELECT a.*, u.full_name, q.title AS quiz_title, q.pass_score AS pass_score FROM quiz_attempts a "
        "JOIN users u ON u.id = a.user_id JOIN quizzes q ON q.id = a.quiz_id "
        "WHERE a.id = ? AND a.quiz_id = ? AND a.status = 'submitted'", (attempt_id, quiz_id)).fetchone()

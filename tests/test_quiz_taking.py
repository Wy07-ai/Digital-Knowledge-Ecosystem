"""Tes sistem pengerjaan kuis: simpan jawaban di server, timer server, penutupan otomatis, hasil,
riwayat, tampilan pengajar, dan percobaan manipulasi.

Skenario: normal, waktu habis, refresh halaman, pengiriman ganda, dan manipulasi data.
"""
import json
import re
import shutil
import sqlite3
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone

import migrate
from app.elearning import quiz as quizlib
from tests.test_quiz_manage import ADMIN, OTHER, OWNER, STUDENT, ManageBase


def iso(seconds_from_now):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds_from_now)).isoformat(timespec="seconds")


class TakingBase(ManageBase):
    """Kuis campuran 5 soal (masing-masing 2 poin, lulus 60) yang sudah terbit, siap dikerjakan."""

    def setUp(self):
        super().setUp()
        self.quiz_id = self.full_quiz()
        self.publish(self.quiz_id, show_answers="1", show_explanation="1", max_attempts="20")
        self.base = f"/elearning/kelas/1/kuis/{self.quiz_id}"
        self.sql("INSERT INTO users (id, full_name, email, password_hash, role) VALUES (5, 'U5', 'u5@dke.test', 'x', 'member')")

    # ---- pembantu ----
    def questions(self, attempt_id):
        snap = json.loads(self.sql("SELECT snapshot_json FROM quiz_attempts WHERE id = ?", (attempt_id,))[0][0])
        return {q["qtype"]: q for q in snap["questions"]}

    def perfect(self, attempt_id):
        """Jawaban sempurna dalam bentuk JSON simpan otomatis: {id soal: jawaban}."""
        out = {}
        for q in self.questions(attempt_id).values():
            d = q["data"]
            if q["qtype"] in ("single", "multiple"):
                keys = [o["id"] for o in d["options"] if o["correct"]]
                out[str(q["id"])] = keys[0] if q["qtype"] == "single" else keys
            elif q["qtype"] == "order":
                out[str(q["id"])] = {x["id"]: i for i, x in enumerate(d["items"], 1)}
            elif q["qtype"] == "match":
                out[str(q["id"])] = {p["id"]: p["rid"] for p in d["pairs"]}
            else:
                out[str(q["id"])] = d["answers"][0]
        return out

    def only_single(self, attempt_id):
        q = self.questions(attempt_id)["single"]
        return {str(q["id"]): next(o["id"] for o in q["data"]["options"] if o["correct"])}

    def save(self, client, attempt_id, answers, quiz_id=None, token="tok", url=None, **kw):
        headers = {"X-CSRF-Token": token} if token is not None else {}
        headers.update(kw.pop("headers", {}))
        return client.post(url or f"/elearning/kelas/1/kuis/{quiz_id or self.quiz_id}/simpan", headers=headers,
                           json={"attempt_id": attempt_id, "answers": answers}, **kw)

    def begin(self, client=None, user=None):
        """Mulai percobaan untuk peserta; kembalikan id percobaan."""
        client = client or self.student
        before = {r[0] for r in self.sql("SELECT id FROM quiz_attempts")}
        self.post(client, self.base + "/mulai")
        new = [r[0] for r in self.sql("SELECT id FROM quiz_attempts WHERE status = 'in_progress'") if r[0] not in before]
        self.assertEqual(len(new), 1)
        return new[0]

    def attempt(self, attempt_id):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute("SELECT * FROM quiz_attempts WHERE id = ?", (attempt_id,)).fetchone()
        finally:
            conn.close()

    def expire(self, attempt_id, seconds_ago=60):
        self.sql("UPDATE quiz_attempts SET deadline_at = ? WHERE id = ?", (iso(-seconds_ago), attempt_id))

    def submit(self, client, attempt, /, **extra):
        fields = {"attempt_id": str(attempt), **extra}
        return self.post(client, self.base + "/kumpul", **fields)

    def opt(self, q, correct=None, index=0):
        """Id opsi nyata (id opsi dibuat acak oleh pengelola kuis)."""
        options = q["data"]["options"]
        return next(o["id"] for o in options if o["correct"]) if correct else options[index]["id"]

    def enroll(self, user_id):
        self.sql("INSERT INTO enrollments (user_id, course_id, source) VALUES (?, 1, 'free')", (user_id,))


class AutosaveTests(TakingBase):
    def test_saved_answers_are_restored_from_server_after_refresh(self):
        attempt = self.begin()
        qs = self.questions(attempt)
        answers = {
            str(qs["single"]["id"]): self.opt(qs["single"], index=1),
            str(qs["multiple"]["id"]): [self.opt(qs["multiple"], index=0), self.opt(qs["multiple"], index=2)],
            str(qs["order"]["id"]): {x["id"]: 4 - i for i, x in enumerate(qs["order"]["data"]["items"], 1)},
            str(qs["short"]["id"]): "jawaban saya",
        }
        reply = self.save(self.student, attempt, answers)
        self.assertEqual((reply.status_code, reply.get_json()["ok"], reply.get_json()["answered"]), (200, True, 4))
        self.assertIsNotNone(self.attempt(attempt)["last_saved_at"])
        for _ in range(2):  # refresh berkali-kali: jawaban tetap ada, berasal dari server (tanpa localStorage)
            html = self.student.get(self.base).get_data(as_text=True)
            self.assertIn('value="jawaban saya"', html)
            self.assertEqual(len(re.findall(r'type="radio"[^>]*value="%s" checked' % answers[str(qs["single"]["id"])], html)), 1)
            self.assertEqual(len(re.findall(r'type="checkbox"[^>]*checked', html)), 2)
            self.assertEqual(html.count(" selected>"), 3)    # tiga butir soal urutan terisi
            self.assertIn("Jawaban tersimpan di server", html)
        self.assertEqual(self.attempt(attempt)["status"], "in_progress")

    def test_each_save_replaces_the_previous_one_and_clearing_removes_the_answer(self):
        attempt = self.begin()
        single = str(self.questions(attempt)["single"]["id"])
        self.save(self.student, attempt, self.perfect(attempt))
        self.save(self.student, attempt, {single: ""})
        self.assertEqual(json.loads(self.attempt(attempt)["answers_json"]), {})

    def test_junk_and_unknown_questions_are_dropped(self):
        attempt = self.begin()
        qs = self.questions(attempt)
        single, multiple = str(qs["single"]["id"]), str(qs["multiple"]["id"])
        first = self.opt(qs["multiple"], index=0)
        self.save(self.student, attempt, {"999": "a", single: "z", multiple: [first, first, "zz", 5],
                                          str(qs["short"]["id"]): "x" * 900, "abc": {"x": 1}})
        saved = json.loads(self.attempt(attempt)["answers_json"])
        self.assertEqual(saved[multiple], [first])
        self.assertEqual(len(saved[str(qs["short"]["id"])]), 500)
        self.assertEqual(set(saved), {multiple, str(qs["short"]["id"])})

    def test_request_checks(self):
        attempt = self.begin()
        good = self.perfect(attempt)
        url = f"{self.base}/simpan"
        self.assertEqual(self.save(self.app.test_client(), attempt, good, token=None).status_code, 401)
        self.assertEqual(self.save(self.student, attempt, good, token=None).status_code, 403)
        self.assertEqual(self.save(self.student, attempt, good, token="salah").status_code, 403)
        self.assertEqual(self.student.post(url, headers={"X-CSRF-Token": "tok"}, data={"attempt_id": attempt}).status_code, 415)
        self.assertEqual(self.save(self.student, attempt, good, headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        for body in ({"attempt_id": str(attempt), "answers": {}}, {"attempt_id": True, "answers": {}},
                     {"attempt_id": attempt, "answers": []}, {"attempt_id": attempt}, [1, 2]):
            reply = self.student.post(url, headers={"X-CSRF-Token": "tok"}, json=body)
            self.assertEqual(reply.status_code, 400, body)
        self.assertEqual(self.student.post(url, headers={"X-CSRF-Token": "tok"}, data="{rusak",
                                           content_type="application/json").status_code, 400)
        self.assertIsNone(self.attempt(attempt)["answers_json"])
        self.assertEqual(self.save(self.student, attempt, good).status_code, 200)

    def test_not_enrolled_and_unknown_quiz(self):
        attempt = self.begin()
        outsider = self.as_user(OTHER)
        self.assertEqual(self.save(outsider, attempt, self.perfect(attempt)).status_code, 403)
        self.assertEqual(self.save(self.student, attempt, {}, quiz_id=9999).status_code, 404)
        self.assertIsNone(self.attempt(attempt)["answers_json"])

    def test_oversized_payload_is_rejected(self):
        attempt = self.begin()
        reply = self.save(self.student, attempt, {"1": "x" * (quizlib.MAX_SAVE_BYTES + 10)})
        self.assertEqual(reply.status_code, 413)
        self.assertIsNone(self.attempt(attempt)["answers_json"])

    def test_cannot_save_into_another_users_attempt(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.only_single(attempt))
        before = self.attempt(attempt)["answers_json"]
        self.enroll(OTHER)
        intruder = self.as_user(OTHER)
        reply = self.save(intruder, attempt, self.perfect(attempt))
        self.assertEqual(reply.status_code, 409)
        self.assertEqual(self.attempt(attempt)["answers_json"], before)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts WHERE user_id = ?", (OTHER,))[0][0], 0)

    def test_saving_after_submit_is_refused_and_answers_stay_frozen(self):
        attempt = self.begin()
        result_url = self.submit(self.student, attempt, **{}).headers["Location"]
        frozen = self.attempt(attempt)["answers_json"]
        reply = self.save(self.student, attempt, self.perfect(attempt))
        self.assertEqual(reply.status_code, 409)
        self.assertTrue(reply.get_json()["result_url"].endswith(result_url.rsplit("/elearning", 1)[1]))
        self.assertEqual(self.attempt(attempt)["answers_json"], frozen)

    def test_save_after_deadline_closes_the_attempt_and_does_not_store_the_payload(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.only_single(attempt))
        self.expire(attempt, 30)
        reply = self.save(self.student, attempt, self.perfect(attempt))
        body = reply.get_json()
        self.assertEqual((reply.status_code, body["ok"], body["expired"]), (409, False, True))
        row = self.attempt(attempt)
        self.assertEqual((row["status"], row["auto_submitted"], row["score"]), ("submitted", 1, 20))
        self.assertEqual(len(json.loads(row["answers_json"])), 1)
        self.assertEqual(self.student.get(body["result_url"]).status_code, 200)


class TimerTests(TakingBase):
    def test_start_is_recorded_by_server_and_cannot_be_forged(self):
        self.post(self.student, self.base + "/mulai", deadline_at="2099-01-01T00:00:00+00:00",
                  started_at="2000-01-01T00:00:00+00:00", duration_min="60", user_id="1")
        row = self.sql("SELECT user_id, started_at, deadline_at FROM quiz_attempts")[0]
        self.assertEqual(row[0], STUDENT)
        started = datetime.fromisoformat(row[1])
        self.assertLess(abs((datetime.now(timezone.utc) - started).total_seconds()), 10)
        self.assertAlmostEqual((datetime.fromisoformat(row[2]) - started).total_seconds(), 600, delta=2)   # SETTINGS: 10 menit

    def test_refresh_does_not_reset_the_timer(self):
        attempt = self.begin()
        deadline = self.attempt(attempt)["deadline_at"]
        self.sql("UPDATE quiz_attempts SET deadline_at = ? WHERE id = ?", (iso(120), attempt))
        fixed = self.attempt(attempt)["deadline_at"]
        for _ in range(3):
            html = self.student.get(self.base).get_data(as_text=True)
            seconds = int(re.search(r'data-seconds="(\d+)"', html).group(1))
            self.assertTrue(110 <= seconds <= 120, seconds)       # bukan 600 lagi
            self.assertEqual(self.attempt(attempt)["deadline_at"], fixed)
        self.assertNotEqual(deadline, fixed)
        self.post(self.student, self.base + "/mulai")              # menekan Mulai lagi tidak membuat percobaan baru
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts")[0][0], 1)
        self.assertEqual(self.attempt(attempt)["deadline_at"], fixed)

    def test_page_opened_after_deadline_grades_saved_answers(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.perfect(attempt))
        self.expire(attempt)
        response = self.student.get(self.base)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith(f"/kuis/hasil/{attempt}"))
        row = self.attempt(attempt)
        self.assertEqual((row["status"], row["score"], row["passed"], row["auto_submitted"]), ("submitted", 100, 1, 1))
        html = self.student.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("Waktu pengerjaan habis", html)

    def test_expired_attempt_without_saved_answers_scores_zero(self):
        attempt = self.begin()
        self.expire(attempt)
        self.student.get(self.base)
        row = self.attempt(attempt)
        self.assertEqual((row["status"], row["score"], row["passed"]), ("submitted", 0, 0))
        stats = json.loads(row["result_json"])
        self.assertEqual((stats["unanswered"], stats["correct"]), (5, 0))

    def test_late_submit_ignores_payload_and_uses_saved_answers(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.only_single(attempt))
        self.expire(attempt, 30)
        data = self.perfect_answers(attempt)
        self.post(self.student, self.base + "/kumpul", **data)
        row = self.attempt(attempt)
        self.assertEqual((row["score"], row["auto_submitted"]), (20, 1))      # hanya satu soal tersimpan (2 dari 10 poin)

    def test_submit_within_grace_uses_payload_and_marks_auto(self):
        attempt = self.begin()
        self.expire(attempt, 1)                        # baru lewat 1 detik: pengiriman otomatis peramban
        self.post(self.student, self.base + "/kumpul", **self.perfect_answers(attempt))
        row = self.attempt(attempt)
        self.assertEqual((row["score"], row["auto_submitted"]), (100, 1))

    def test_normal_submit_before_deadline_is_not_auto(self):
        attempt = self.begin()
        self.post(self.student, self.base + "/kumpul", **self.perfect_answers(attempt))
        row = self.attempt(attempt)
        self.assertEqual((row["score"], row["auto_submitted"]), (100, 0))

    def test_end_time_never_exceeds_deadline_so_duration_is_correct(self):
        attempt = self.begin()
        self.sql("UPDATE quiz_attempts SET started_at = '2020-01-01T00:00:00+00:00', "
                 "deadline_at = '2020-01-01T00:10:00+00:00' WHERE id = ?", (attempt,))
        self.student.get(self.base)
        row = self.attempt(attempt)
        self.assertEqual(row["submitted_at"], "2020-01-01T00:10:00+00:00")
        self.assertEqual(quizlib.duration_seconds(row), 600)
        html = self.student.get(f"/elearning/kelas/1/kuis/hasil/{attempt}").get_data(as_text=True)
        self.assertIn("10 menit", html)

    def test_expired_attempt_still_uses_its_slot(self):
        self.publish(self.quiz_id, max_attempts="1")
        attempt = self.begin()
        self.expire(attempt)
        self.post(self.student, self.base + "/mulai")
        self.assertEqual(self.sql("SELECT COUNT(*), MIN(status) FROM quiz_attempts")[0], (1, "submitted"))
        self.assertIn("sudah habis", self.student.get(self.base).get_data(as_text=True))

    def test_closed_attempt_cannot_be_reopened_or_changed(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.only_single(attempt))
        self.expire(attempt)
        self.student.get(self.base)
        frozen = self.attempt(attempt)
        self.submit(self.student, attempt, **self.perfect_answers_from(frozen))
        self.assertEqual(self.save(self.student, attempt, {}).status_code, 409)
        after = self.attempt(attempt)
        self.assertEqual((after["answers_json"], after["score"], after["submitted_at"]),
                         (frozen["answers_json"], frozen["score"], frozen["submitted_at"]))

    def perfect_answers_from(self, row):
        snap = json.loads(row["snapshot_json"])
        data = {}
        for q in snap["questions"]:
            if q["qtype"] == "single":
                data[f"q_{q['id']}"] = next(o["id"] for o in q["data"]["options"] if o["correct"])
        return data

    def test_html_page_has_timer_and_save_wiring_without_secrets(self):
        attempt = self.begin()
        html = self.student.get(self.base).get_data(as_text=True)
        for needle in ("data-timer", f'data-save-url="{self.base}/simpan"', f'data-attempt="{attempt}"',
                       'data-csrf="tok"', "data-qnav", "data-save-status"):
            self.assertIn(needle, html)
        for secret in ("KUNCI-RAHASIA", "BAHAS-RAHASIA", "correct"):
            self.assertNotIn(secret, html)


class SweepTests(TakingBase):
    def test_expired_attempts_are_closed_by_list_pages_even_if_student_never_returns(self):
        for url in ("/elearning/kelas/1", "/elearning/kelas-saya", "/elearning/riwayat-kuis"):
            attempt = self.begin()
            self.save(self.student, attempt, self.only_single(attempt))
            self.expire(attempt)
            self.assertEqual(self.student.get(url).status_code, 200, url)
            row = self.attempt(attempt)
            self.assertEqual((row["status"], row["score"], row["auto_submitted"]), ("submitted", 20, 1), url)

    def test_attempt_inside_grace_is_left_alone(self):
        attempt = self.begin()
        self.expire(attempt, 2)
        self.student.get("/elearning/kelas/1")
        self.assertEqual(self.attempt(attempt)["status"], "in_progress")

    def test_teacher_view_closes_students_expired_attempts_without_borrowing_their_identity(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.perfect(attempt))
        self.expire(attempt)
        self.assertEqual(self.owner.get(f"{self.BASE}/{self.quiz_id}/hasil").status_code, 200)
        self.assertEqual(self.attempt(attempt)["status"], "submitted")
        logs = self.sql("SELECT user_id, action, detail, ip_address FROM activity_logs WHERE module_key = 'elearning' "
                        "AND action IN ('quiz_passed', 'quiz_failed')")
        self.assertEqual([(l[0], l[1]) for l in logs], [(STUDENT, "quiz_passed")])
        self.assertIn("waktu habis", logs[0][2])
        self.assertIsNone(logs[0][3])                                  # tanpa IP pengajar

    def test_auto_close_applies_pass_effects_once(self):
        attempt = self.begin()
        self.save(self.student, attempt, self.perfect(attempt))
        self.expire(attempt)
        self.student.get("/elearning/kelas/1")
        self.student.get("/elearning/kelas/1")
        self.assertIsNotNone(self.sql("SELECT completed_at FROM enrollments WHERE user_id = ?", (STUDENT,))[0][0])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM notifications WHERE user_id = ?", (STUDENT,))[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity_logs WHERE action = 'quiz_passed'")[0][0], 1)


class ResultTests(TakingBase):
    def test_result_page_reports_every_metric(self):
        attempt = self.begin()
        qs = self.questions(attempt)
        keys = [o["id"] for o in qs["multiple"]["data"]["options"] if o["correct"]]
        data = {
            f"q_{qs['single']['id']}": self.opt(qs["single"], correct=True),   # benar
            f"q_{qs['multiple']['id']}": keys[:1],                              # sebagian (1 dari 2 kunci)
        }
        for item in qs["order"]["data"]["items"]:       # semua nomor sama -> salah
            data[f"q_{qs['order']['id']}_{item['id']}"] = "1"
        # soal pasangan dan isian dibiarkan kosong -> tidak dijawab
        self.submit(self.student, attempt, **data)
        html = self.student.get(f"/elearning/kelas/1/kuis/hasil/{attempt}").get_data(as_text=True)
        def stat(label):
            return re.search(rf"<dt>{label}</dt><dd[^>]*>([^<]+)</dd>", html).group(1)
        self.assertEqual([stat(x) for x in ("Soal benar", "Soal salah", "Soal sebagian benar", "Soal tanpa jawaban")],
                         ["1", "1", "1", "2"])
        self.assertEqual((stat("Nilai akhir"), stat("Poin diperoleh"), stat("Poin maksimal")), ("30", "3", "10"))
        self.assertRegex(stat("Waktu pengerjaan"), r"^\d+ (detik|menit)")
        self.assertIn("Tidak dijawab", html)
        self.assertIn("Sebagian benar", html)

    def test_review_follows_teacher_settings(self):
        attempt = self.begin()
        self.submit(self.student, attempt)
        url = f"/elearning/kelas/1/kuis/hasil/{attempt}"
        html = self.student.get(url).get_data(as_text=True)
        self.assertIn("BAHAS-RAHASIA", html)
        self.sql("UPDATE quizzes SET show_answers = 0, show_explanation = 0")
        html = self.student.get(url).get_data(as_text=True)
        for secret in ("BAHAS-RAHASIA", "KUNCI-RAHASIA", "Jawaban benar"):
            self.assertNotIn(secret, html)
        self.assertIn("Soal tanpa jawaban", html)                  # ringkasan tetap tampil


class HistoryTests(TakingBase):
    def test_student_sees_only_own_attempts_including_unfinished(self):
        self.enroll(OTHER)
        mine = self.begin()
        self.submit(self.student, mine, **self.perfect_answers(mine))
        again = self.begin()
        theirs_client = self.as_user(OTHER)
        theirs = self.begin(theirs_client)
        self.submit(theirs_client, theirs)
        html = self.student.get("/elearning/riwayat-kuis").get_data(as_text=True)
        self.assertIn("percobaan ke-1", html)
        self.assertIn("percobaan ke-2", html)
        self.assertIn("Sedang dikerjakan", html)
        self.assertIn("Lanjutkan kuis", html)
        self.assertIn(f"/kuis/hasil/{mine}", html)
        self.assertNotIn(f"/kuis/hasil/{theirs}", html)
        self.assertIn("2 percobaan tersimpan", html)
        other_html = theirs_client.get("/elearning/riwayat-kuis").get_data(as_text=True)
        self.assertIn("1 percobaan tersimpan", other_html)
        self.assertIsNotNone(again)

    def test_history_requires_login_and_result_stays_private(self):
        self.assertIn("/infosys/login", self.app.test_client().get("/elearning/riwayat-kuis").headers["Location"])
        attempt = self.begin()
        self.submit(self.student, attempt)
        self.enroll(OTHER)
        self.assertEqual(self.as_user(OTHER).get(f"/elearning/kelas/1/kuis/hasil/{attempt}").status_code, 404)

    def test_teacher_sees_all_participants_and_can_review_but_not_change(self):
        self.enroll(OTHER)
        self.enroll(5)
        for client in (self.student, self.as_user(OTHER)):
            attempt = self.begin(client)
            self.submit(client, attempt, **self.perfect_answers(attempt))
        working = self.begin(self.as_user(5))
        self.assertIsNotNone(working)
        before = self.sql("SELECT * FROM quiz_attempts")
        page = self.owner.get(f"{self.BASE}/{self.quiz_id}/hasil")
        html = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        for name in ("U2", "U4", "U5"):
            self.assertIn(f"<td>{name}</td>", html)
        self.assertIn("Sedang dikerjakan", html)
        self.assertRegex(html, r"<dt>Peserta</dt><dd>2</dd>")
        self.assertRegex(html, r"<dt>Rata-rata nilai</dt><dd>100</dd>")
        first = self.sql("SELECT id FROM quiz_attempts WHERE status = 'submitted' ORDER BY id")[0][0]
        detail_url = f"{self.BASE}/{self.quiz_id}/hasil/{first}"
        detail = self.owner.get(detail_url).get_data(as_text=True)
        self.assertIn("Jawaban benar", detail)                       # pengajar melihat kunci
        self.assertIn("BAHAS-RAHASIA", detail)
        for method in (self.owner.post, self.owner.put, self.owner.delete):
            self.assertEqual(method(detail_url, data={"csrf_token": "tok", "score": "0"}).status_code, 405)
        self.assertEqual(self.sql("SELECT * FROM quiz_attempts"), before)

    def test_in_progress_attempt_has_no_detail_page(self):
        attempt = self.begin()
        self.assertEqual(self.owner.get(f"{self.BASE}/{self.quiz_id}/hasil/{attempt}").status_code, 404)

    def test_only_the_course_owner_can_see_results(self):
        attempt = self.begin()
        self.submit(self.student, attempt)
        urls = (f"{self.BASE}/{self.quiz_id}/hasil", f"{self.BASE}/{self.quiz_id}/hasil/{attempt}")
        for uid in (STUDENT, ADMIN, OTHER):
            client = self.as_user(uid)
            for url in urls:
                self.assertEqual(client.get(url).status_code, 404, (uid, url))
        self.assertIn("/infosys/login", self.app.test_client().get(urls[0]).headers["Location"])

    def test_teacher_cannot_reach_another_courses_results_by_mixing_ids(self):
        attempt = self.begin()
        self.submit(self.student, attempt)
        self.sql("INSERT INTO courses (id, title, slug, creator_id) VALUES (2, 'Kelas B', 'b', ?)", (OTHER,))
        self.sql("INSERT INTO quizzes (id, course_id, title) VALUES (50, 2, 'Kuis B')")
        other = self.as_user(OTHER)
        base_b = "/elearning/kreator/kelas/2/kuis"
        self.assertEqual(other.get(f"{base_b}/{self.quiz_id}/hasil").status_code, 404)           # kuis milik kelas lain
        self.assertEqual(other.get(f"/elearning/kreator/kelas/1/kuis/{self.quiz_id}/hasil").status_code, 404)
        self.assertEqual(other.get(f"{base_b}/50/hasil/{attempt}").status_code, 404)              # percobaan kuis lain
        self.assertEqual(self.owner.get(f"{self.BASE}/50/hasil").status_code, 404)

    def test_owner_pages_link_to_results(self):
        html = self.owner.get(self.BASE).get_data(as_text=True)
        self.assertIn(f"{self.BASE}/{self.quiz_id}/hasil", html)


class TamperTests(TakingBase):
    def test_cannot_submit_for_another_user(self):
        victim = self.begin()
        self.save(self.student, victim, self.only_single(victim))
        before = self.attempt(victim)["answers_json"]
        self.enroll(OTHER)
        intruder = self.as_user(OTHER)
        self.submit(intruder, victim, user_id=str(STUDENT),
                  **self.perfect_answers(victim))
        row = self.attempt(victim)
        self.assertEqual((row["status"], row["answers_json"], row["user_id"]), ("in_progress", before, STUDENT))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts WHERE user_id = ?", (OTHER,))[0][0], 0)

    def test_client_cannot_inject_score_time_or_identity(self):
        attempt = self.begin()
        started = self.attempt(attempt)["started_at"]
        self.post(self.student, self.base + "/kumpul", attempt_id=str(attempt), score="100", passed="1",
                  started_at="2000-01-01T00:00:00+00:00", submitted_at="2000-01-01T00:00:01+00:00",
                  deadline_at="2099-01-01T00:00:00+00:00", auto_submitted="0", user_id="1", pass_score="0")
        row = self.attempt(attempt)
        self.assertEqual((row["score"], row["passed"], row["user_id"], row["started_at"]), (0, 0, STUDENT, started))
        self.assertNotEqual(row["submitted_at"], "2000-01-01T00:00:01+00:00")
        self.assertTrue(row["submitted_at"].startswith(str(datetime.now(timezone.utc).year)))

    def test_double_submit_is_handled_safely(self):
        attempt = self.begin()
        data = self.perfect_answers(attempt)
        first = self.submit(self.student, attempt, **data)
        second = self.submit(self.student, attempt, **data)
        self.assertEqual(first.headers["Location"], second.headers["Location"])         # klik kedua -> hasil yang sama
        self.assertEqual(self.sql("SELECT COUNT(*), SUM(status = 'submitted') FROM quiz_attempts")[0], (1, 1))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity_logs WHERE action = 'quiz_passed'")[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM notifications")[0][0], 1)

    def test_parallel_double_submit_creates_one_result(self):
        attempt = self.begin()
        data = self.perfect_answers(attempt)
        results = []

        def fire():
            client = self.as_user(STUDENT)
            results.append(self.submit(client, attempt, **data).status_code)
        threads = [threading.Thread(target=fire) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(results, [302] * 4)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts")[0][0], 1)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM activity_logs WHERE action = 'quiz_passed'")[0][0], 1)

    def test_parallel_start_cannot_exceed_attempt_limit(self):
        self.publish(self.quiz_id, max_attempts="1")
        def fire():
            self.post(self.as_user(STUDENT), self.base + "/mulai")
        threads = [threading.Thread(target=fire) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts")[0][0], 1)

    def test_answer_key_not_reachable_while_attempt_is_open(self):
        attempt = self.begin()
        for url in (self.base, f"/elearning/kelas/1/kuis/hasil/{attempt}"):
            html = self.student.get(url).get_data(as_text=True)
            for secret in ("KUNCI-RAHASIA", "BAHAS-RAHASIA", "partial_penalty"):
                self.assertNotIn(secret, html, url)
        saved = self.save(self.student, attempt, self.perfect(attempt))
        self.assertNotIn("KUNCI-RAHASIA", saved.get_data(as_text=True))
        self.assertEqual(self.student.get(f"/elearning/kelas/1/kuis/hasil/{attempt}").status_code, 404)

    def test_unpublished_quiz_cannot_be_saved_or_started(self):
        attempt = self.begin()
        self.post(self.owner, f"{self.BASE}/{self.quiz_id}", action="unpublish", **self.SETTINGS)
        self.sql("UPDATE quizzes SET status = 'draft'")
        self.assertEqual(self.save(self.student, attempt, self.perfect(attempt)).status_code, 404)
        self.assertEqual(self.student.get(self.base).status_code, 404)


class UnitTests(unittest.TestCase):
    def test_format_duration(self):
        self.assertEqual([quizlib.format_duration(x) for x in (None, 0, 45, 60, 125, 600)],
                         ["Tidak tercatat", "0 detik", "45 detik", "1 menit", "2 menit 5 detik", "10 menit"])

    def test_parse_ts_tolerates_formats(self):
        self.assertEqual(quizlib.parse_ts("2026-01-02 03:04:05"), datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc))
        self.assertEqual(quizlib.parse_ts("2026-01-02T03:04:05+07:00").utcoffset(), timedelta(hours=7))
        self.assertIsNone(quizlib.parse_ts("bukan tanggal"))
        self.assertIsNone(quizlib.parse_ts(None))

    def test_seconds_left_uses_server_clock_and_rounds_up(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        row = {"deadline_at": (now + timedelta(seconds=10.2)).isoformat()}
        self.assertEqual(quizlib.seconds_left(row, now), 11)
        self.assertEqual(quizlib.seconds_left({"deadline_at": None}, now), None)
        self.assertLessEqual(quizlib.seconds_left({"deadline_at": (now - timedelta(seconds=1)).isoformat()}, now), 0)

    def test_attempt_summary_falls_back_for_legacy_rows(self):
        self.assertIsNone(quizlib.attempt_summary({"result_json": None}))
        self.assertIsNone(quizlib.attempt_summary({"result_json": "{rusak"}))
        stored = json.dumps({"correct": 1, "partial": 1, "wrong": 0, "unanswered": 0, "total": 2, "earned": "7/3", "max": 4})
        self.assertEqual(quizlib.attempt_summary({"result_json": stored})["earned_text"], "2.33")

    def test_duration_is_unknown_for_legacy_attempts(self):
        legacy = {"result_json": None, "started_at": "2026-01-01T00:00:00+00:00", "submitted_at": "2026-01-01T00:00:00+00:00"}
        self.assertIsNone(quizlib.duration_seconds(legacy))


class MigrationTests(unittest.TestCase):
    def test_015_keeps_old_attempts_and_backfills_times(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for item in migrate.discover_migrations()[:14]:
            shutil.copy(item.path, tmp)
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        migrate.migrate(conn, tmp)
        conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'a', 'a@b.c', 'x')")
        conn.execute("INSERT INTO courses (id, title, slug) VALUES (1, 'K', 'k')")
        conn.execute("INSERT INTO quizzes (id, course_id, title) VALUES (1, 1, 'Q')")
        conn.execute("INSERT INTO quiz_attempts (id, user_id, quiz_id, score, passed, answers_json, taken_at, status) "
                     "VALUES (3, 1, 1, 80, 1, '{\"1\": \"a\"}', '2026-01-01T10:00:00+00:00', 'submitted')")
        conn.execute("INSERT INTO quiz_attempts (id, user_id, quiz_id, score, passed, taken_at, status, deadline_at) "
                     "VALUES (4, 1, 1, 0, 0, '2026-01-02T10:00:00+00:00', 'in_progress', '2026-01-02T10:30:00+00:00')")
        conn.commit()
        self.assertEqual(migrate.migrate(conn), [15, 16])
        rows = conn.execute("SELECT id, score, answers_json, started_at, submitted_at, auto_submitted, result_json "
                            "FROM quiz_attempts ORDER BY id").fetchall()
        self.assertEqual(rows[0], (3, 80, '{"1": "a"}', "2026-01-01T10:00:00+00:00", "2026-01-01T10:00:00+00:00", 0, None))
        self.assertEqual(rows[1][3:], ("2026-01-02T10:00:00+00:00", None, 0, None))
        self.assertEqual(migrate.get_version(conn), 16)


del ManageBase, TakingBase  # jangan dikumpulkan ulang sebagai kasus uji

if __name__ == "__main__":
    unittest.main()

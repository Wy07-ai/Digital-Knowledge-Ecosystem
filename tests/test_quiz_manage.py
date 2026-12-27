"""Tes pengelolaan kuis oleh pemilik kelas, aturan penilaian, integritas riwayat, dan migrasi 014."""
import json
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

import migrate
from app import create_app
from app.elearning.scoring import score_question, score_quiz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER, STUDENT, ADMIN, OTHER = 1, 2, 3, 4


def choice(qtype, keys, rule=None, points=1):
    return {"id": 1, "qtype": qtype, "points": points,
            "data": {"rule": rule, "options": [{"id": i, "correct": i in keys} for i in "abcd"]}}


class ScoringTests(unittest.TestCase):
    def value(self, question, response):
        return float(score_question(question, response)["earned"])

    def test_single(self):
        q = choice("single", "b", points=4)
        self.assertEqual([self.value(q, x) for x in ("b", "a", None, "zz", ["b"])], [4, 0, 0, 0, 0])

    def test_multiple_rules(self):
        penalty, strict, exact = (choice("multiple", "abc", r, 6) for r in
                                  ("partial_penalty", "partial_strict", "all_or_nothing"))
        for response, expected in ((["a", "b", "c"], (6, 6, 6)), (["a", "b"], (4, 4, 0)),
                                   (["a", "b", "d"], (2, 0, 0)), (list("abcd"), (4, 0, 0)),
                                   (["d"], (0, 0, 0)), ([], (0, 0, 0))):
            self.assertEqual(tuple(self.value(q, response) for q in (penalty, strict, exact)), expected, response)

    def test_order_and_match(self):
        order = {"id": 1, "qtype": "order", "points": 4,
                 "data": {"rule": "per_item", "items": [{"id": i} for i in "wxyz"]}}
        self.assertEqual(self.value(order, {"w": "1", "x": "2", "y": "4", "z": "3"}), 2)
        self.assertEqual(self.value(order, {i: "1" for i in "wxyz"}), 0)   # nomor ganda tidak dihitung
        match = {"id": 1, "qtype": "match", "points": 2,
                 "data": {"rule": "per_item", "pairs": [{"id": "l1", "rid": "r1"}, {"id": "l2", "rid": "r2"}]}}
        self.assertEqual(self.value(match, {"l1": "r1", "l2": "salah"}), 1)
        self.assertEqual(self.value(match, {"l1": "r1", "l2": "r1"}), 0)
        match["data"]["rule"] = "all_or_nothing"
        self.assertEqual(self.value(match, {"l1": "r1"}), 0)

    def test_short(self):
        q = {"id": 1, "qtype": "short", "points": 1, "data": {"answers": ["Hyper Text"], "mode": "text"}}
        self.assertEqual(self.value(q, "  hyper   TEXT "), 1)
        self.assertEqual(self.value(q, "hyper-text"), 0)
        q["data"]["ignore_punct"] = True
        self.assertEqual(self.value(q, "hyper-text."), 1)
        q["data"]["case_sensitive"] = True
        self.assertEqual(self.value(q, "hyper text"), 0)
        number = {"id": 1, "qtype": "short", "points": 1,
                  "data": {"answers": ["3,14"], "mode": "number", "tolerance": "0.01"}}
        self.assertEqual([self.value(number, x) for x in ("3.15", "3,2", "pi", "NaN")], [1, 0, 0, 0])

    def test_final_score_is_weighted_and_floored(self):
        questions = [dict(choice("single", "a", points=2)), dict(choice("single", "a", points=1), id=2)]
        result = score_quiz(questions, {1: "a"}, 67)
        self.assertEqual((result["score"], result["passed"]), (66, False))
        self.assertFalse(score_quiz([], {}, 0)["passed"])


class ManageBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "t.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as f:
            conn.executescript(f.read())
        for uid, role in ((OWNER, "member"), (STUDENT, "member"), (ADMIN, "admin"), (OTHER, "member")):
            conn.execute("INSERT INTO users (id, full_name, email, password_hash, role) VALUES (?, ?, ?, 'x', ?)",
                         (uid, f"U{uid}", f"u{uid}@dke.test", role))
        conn.execute("INSERT INTO courses (id, title, slug, creator_id) VALUES (1, 'Kelas A', 'a', ?)", (OWNER,))
        conn.execute("INSERT INTO lessons (course_id, order_no, title) VALUES (1, 1, 'M')")
        conn.execute("INSERT INTO enrollments (user_id, course_id, source) VALUES (?, 1, 'free')", (STUDENT,))
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.owner, self.student = self.as_user(OWNER), self.as_user(STUDENT)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def as_user(self, uid):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = uid
            session["_csrf_token"] = "tok"
        return client

    def post(self, client, url, **data):
        return client.post(url, data={"csrf_token": "tok", **data})

    def sql(self, query, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(query, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    BASE = "/elearning/kreator/kelas/1/kuis"
    SETTINGS = {"title": "Kuis Campuran", "duration_min": "10", "max_attempts": "2", "pass_score": "60"}

    def make_quiz(self):
        response = self.post(self.owner, self.BASE, **self.SETTINGS)
        self.assertEqual(response.status_code, 302)
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def add(self, quiz_id, qtype, **data):
        data = {"question": f"Soal {qtype}", "points": "2", "explanation": "BAHAS-RAHASIA", **data}
        return self.post(self.owner, f"{self.BASE}/{quiz_id}/soal/baru/{qtype}", **data)

    def full_quiz(self):
        quiz_id = self.make_quiz()
        for qtype, data in (
                ("single", {"opt_0": "satu", "opt_1": "dua", "correct": "1"}),
                ("multiple", {"opt_0": "x", "opt_1": "y", "opt_2": "z", "correct": ["0", "1"]}),
                ("order", {"opt_0": "pertama", "opt_1": "kedua", "opt_2": "ketiga"}),
                ("match", {"opt_0": "kiri1", "right_0": "kanan1", "opt_1": "kiri2", "right_1": "kanan2"}),
                ("short", {"opt_0": "KUNCI-RAHASIA"})):
            self.assertEqual(self.add(quiz_id, qtype, **data).status_code, 302, qtype)
        return quiz_id

    def publish(self, quiz_id, **extra):
        return self.post(self.owner, f"{self.BASE}/{quiz_id}", action="publish", **{**self.SETTINGS, **extra})

    def perfect_answers(self, attempt_id):
        snap = json.loads(self.sql("SELECT snapshot_json FROM quiz_attempts WHERE id = ?", (attempt_id,))[0][0])
        data = {"attempt_id": str(attempt_id)}
        for q in snap["questions"]:
            name, d = f"q_{q['id']}", q["data"]
            if q["qtype"] in ("single", "multiple"):
                data[name] = [o["id"] for o in d["options"] if o["correct"]]
            elif q["qtype"] == "order":
                data.update({f"{name}_{x['id']}": str(i) for i, x in enumerate(d["items"], 1)})
            elif q["qtype"] == "match":
                data.update({f"{name}_{p['id']}": p["rid"] for p in d["pairs"]})
            else:
                data[name] = d["answers"][0]
        return data

    def start(self, quiz_id):
        url = f"/elearning/kelas/1/kuis/{quiz_id}"
        self.post(self.student, url + "/mulai")
        row = self.sql("SELECT id FROM quiz_attempts WHERE status = 'in_progress'")
        return url, row[0][0] if row else None


class PermissionTests(ManageBase):
    def test_non_owner_including_admin_cannot_manage(self):
        quiz_id = self.full_quiz()
        question = self.sql("SELECT id FROM quiz_questions")[0][0]
        before = self.sql("SELECT * FROM quizzes"), self.sql("SELECT * FROM quiz_questions")
        urls = (self.BASE, f"{self.BASE}/{quiz_id}", f"{self.BASE}/{quiz_id}/soal/baru/short",
                f"{self.BASE}/{quiz_id}/soal/{question}")
        for uid in (STUDENT, ADMIN, OTHER):
            client = self.as_user(uid)
            for url in urls:
                self.assertEqual(client.get(url).status_code, 404, (uid, url))
                self.assertEqual(self.post(client, url, action="delete", **self.SETTINGS).status_code, 404)
            for action in ("up", "down", "delete"):
                url = f"{self.BASE}/{quiz_id}/soal/{question}/{action}"
                self.assertEqual(self.post(client, url).status_code, 404)
        self.assertEqual((self.sql("SELECT * FROM quizzes"), self.sql("SELECT * FROM quiz_questions")), before)

    def test_guest_and_missing_csrf(self):
        self.assertIn("/infosys/login", self.app.test_client().get(self.BASE).headers["Location"])
        self.owner.post(self.BASE, data=self.SETTINGS)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quizzes")[0][0], 0)

    def test_admin_manages_own_course(self):
        self.sql("UPDATE courses SET creator_id = ?", (ADMIN,))
        self.assertEqual(self.as_user(ADMIN).get(self.BASE).status_code, 200)


class ManagementTests(ManageBase):
    def test_duration_limits(self):
        for bad in ("", "0", "61", "-1", "1.5", "²"):
            response = self.post(self.owner, self.BASE, **{**self.SETTINGS, "duration_min": bad})
            self.assertEqual(response.status_code, 400, bad)
        for good in ("1", "60"):
            response = self.post(self.owner, self.BASE, **{**self.SETTINGS, "duration_min": good})
            self.assertEqual(response.status_code, 302, good)

    def test_draft_is_hidden_and_empty_quiz_cannot_publish(self):
        quiz_id = self.make_quiz()
        self.assertEqual(self.publish(quiz_id).status_code, 400)
        self.add(quiz_id, "short", opt_0="ya")
        self.assertEqual(self.student.get(f"/elearning/kelas/1/kuis/{quiz_id}").status_code, 404)
        self.publish(quiz_id)
        self.assertEqual(self.student.get(f"/elearning/kelas/1/kuis/{quiz_id}").status_code, 200)

    def test_invalid_questions_rejected(self):
        quiz_id = self.make_quiz()
        for qtype, data in (("single", {"opt_0": "a", "opt_1": "b", "correct": ["0", "1"]}),
                            ("multiple", {"opt_0": "a", "opt_1": "b"}),
                            ("order", {"opt_0": "a"}),
                            ("match", {"opt_0": "a", "right_0": "b", "opt_1": "c"}),
                            ("short", {"opt_0": "abc", "mode": "number"})):
            self.assertEqual(self.add(quiz_id, qtype, **data).status_code, 400, qtype)
        self.assertEqual(self.add(quiz_id, "short", opt_0="a", points="0").status_code, 400)

    def test_reorder_edit_and_delete_question(self):
        quiz_id = self.full_quiz()

        def ids():
            return [r[0] for r in self.sql("SELECT id FROM quiz_questions ORDER BY position, id")]
        first, second = ids()[:2]
        self.post(self.owner, f"{self.BASE}/{quiz_id}/soal/{second}/up")
        self.assertEqual(ids()[:2], [second, first])
        url = f"{self.BASE}/{quiz_id}/soal/{first}"
        self.assertIn('value="dua"', self.owner.get(url).get_data(as_text=True))
        self.post(self.owner, url, question="Baru", points="7", opt_0="p", opt_1="q", correct="0")
        self.assertEqual(self.sql("SELECT question, points FROM quiz_questions WHERE id = ?", (first,)),
                         [("Baru", 7)])
        self.post(self.owner, url + "/delete")
        self.assertNotIn(first, ids())


class TakingTests(ManageBase):
    def test_keys_never_sent_before_finish_and_perfect_score(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id)
        url, attempt = self.start(quiz_id)
        html = self.student.get(url).get_data(as_text=True)
        for secret in ("KUNCI-RAHASIA", "BAHAS-RAHASIA", "correct", "partial_penalty"):
            self.assertNotIn(secret, html)
        self.assertIn("data-seconds=", html)
        response = self.post(self.student, url + "/kumpul", **self.perfect_answers(attempt))
        result = self.student.get(response.headers["Location"]).get_data(as_text=True)
        self.assertEqual(self.sql("SELECT score, passed, status FROM quiz_attempts"), [(100, 1, "submitted")])
        # bawaan formulir uji: kunci dan pembahasan tidak ditampilkan
        self.assertNotIn("Jawaban benar", result)
        self.assertNotIn("BAHAS-RAHASIA", result)
        self.sql("UPDATE quizzes SET show_answers = 1, show_explanation = 1")
        result = self.student.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("Jawaban benar", result)
        self.assertIn("BAHAS-RAHASIA", result)

    def test_attempt_limit_and_double_submit(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id, max_attempts="1")
        url, attempt = self.start(quiz_id)
        answers = self.perfect_answers(attempt)
        self.post(self.student, url + "/kumpul", **answers)
        self.post(self.student, url + "/kumpul", **answers)
        self.post(self.student, url + "/mulai")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts")[0][0], 1)
        self.assertIn("sudah habis", self.student.get(url).get_data(as_text=True))

    def test_submit_without_start_and_late_submit(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id)
        url = f"/elearning/kelas/1/kuis/{quiz_id}"
        self.post(self.student, url + "/kumpul")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM quiz_attempts")[0][0], 0)
        url, attempt = self.start(quiz_id)
        self.sql("UPDATE quiz_attempts SET deadline_at = '2000-01-01T00:00:00+00:00'")
        self.post(self.student, url + "/kumpul", **self.perfect_answers(attempt))
        self.assertEqual(self.sql("SELECT score, status FROM quiz_attempts"), [(0, "submitted")])

    def test_editing_and_deleting_keeps_history(self):
        quiz_id = self.full_quiz()
        self.publish(quiz_id, show_answers="1")
        url, attempt = self.start(quiz_id)
        result_url = self.post(self.student, url + "/kumpul", **self.perfect_answers(attempt)).headers["Location"]
        for (question,) in self.sql("SELECT id FROM quiz_questions WHERE qtype != 'short'"):
            self.post(self.owner, f"{self.BASE}/{quiz_id}/soal/{question}/delete")
        self.post(self.owner, f"{self.BASE}/{quiz_id}", action="delete")
        html = self.student.get(result_url).get_data(as_text=True)
        self.assertIn("Soal multiple", html)
        self.assertIn("10 dari 10 poin", html)
        self.assertNotIn("Coba Lagi", html)
        self.assertEqual(self.student.get(url).status_code, 404)

    def test_legacy_attempt_is_frozen_before_first_edit(self):
        self.sql("INSERT INTO quizzes (id, course_id, title) VALUES (9, 1, 'Lama')")
        self.sql("INSERT INTO quiz_questions (id, quiz_id, question, option_a, option_b, correct_option) "
                 "VALUES (90, 9, 'Soal lama', 'A', 'B', 'a')")
        self.sql("INSERT INTO quiz_attempts (id, user_id, quiz_id, score, passed, answers_json) "
                 "VALUES (5, ?, 9, 100, 1, ?)", (STUDENT, '{"90": "a"}'))
        self.post(self.owner, f"{self.BASE}/9/soal/90", question="Diubah", points="1",
                  opt_0="C", opt_1="D", correct="1")
        html = self.student.get("/elearning/kelas/1/kuis/hasil/5").get_data(as_text=True)
        self.assertIn("Soal lama", html)
        self.assertNotIn("Diubah", html)
        self.assertEqual(len(re.findall("el-verdict is-right", html)), 1)


class MigrationTests(unittest.TestCase):
    def test_014_keeps_old_quiz_data(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for item in migrate.discover_migrations()[:13]:
            shutil.copy(item.path, tmp)
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        migrate.migrate(conn, tmp)
        conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'a', 'a@b.c', 'x')")
        conn.execute("INSERT INTO courses (id, title, slug) VALUES (1, 'K', 'k')")
        conn.execute("INSERT INTO quizzes (id, course_id, title) VALUES (1, 1, 'Q')")
        conn.execute("INSERT INTO quiz_questions (id, quiz_id, question, option_a, option_b, correct_option, "
                     "explanation) VALUES (7, 1, 's', 'A', 'B', 'b', 'e')")
        conn.execute("INSERT INTO quiz_attempts (id, user_id, quiz_id, score, passed) VALUES (3, 1, 1, 80, 1)")
        conn.commit()
        self.assertEqual(migrate.migrate(conn), list(range(14, migrate.latest_version() + 1)))
        self.assertEqual(conn.execute("SELECT id, correct_option, explanation, qtype, points "
                                      "FROM quiz_questions").fetchall(), [(7, "b", "e", "single", 1)])
        self.assertEqual(conn.execute("SELECT status, duration_min FROM quizzes").fetchone(), ("published", None))
        self.assertEqual(conn.execute("SELECT score, status FROM quiz_attempts").fetchone(), (80, "submitted"))


if __name__ == "__main__":
    unittest.main()

"""Sertifikat hanya untuk peserta yang menyelesaikan semua materi dan lulus kuis."""
import os
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CertificateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            conn.executescript(schema.read())
        conn.executemany(
            "INSERT INTO users (id, full_name, email, password_hash) VALUES (?, ?, ?, ?)",
            (
                (1, "Demo Pengguna", "demo@dke.test", generate_password_hash("Demo12345")),
                (2, "Orang Lain", "lain@dke.test", generate_password_hash("Lain12345")),
            ),
        )
        conn.execute(
            "INSERT INTO courses (id, title, slug) VALUES (1, 'Desain Dasar', 'desain-dasar')"
        )
        conn.executemany(
            "INSERT INTO lessons (id, course_id, order_no, title) VALUES (?, 1, ?, ?)",
            ((1, 1, "Materi satu"), (2, 2, "Materi dua")),
        )
        conn.execute(
            "INSERT INTO quizzes (id, course_id, title, pass_score, status) VALUES (1, 1, 'Kuis akhir', 70, 'published')"
        )
        conn.execute(
            "INSERT INTO quiz_questions (quiz_id, question, option_a, option_b, correct_option) "
            "VALUES (1, 'Soal', 'A', 'B', 'a')"
        )
        conn.execute(
            "INSERT INTO enrollments (user_id, course_id, source) VALUES (1, 1, 'free')"
        )
        conn.executemany(
            "INSERT INTO lesson_progress (user_id, lesson_id, completed_at) VALUES (1, ?, '2026-12-01T01:00:00+00:00')",
            ((1,), (2,)),
        )
        conn.execute(
            "INSERT INTO quiz_attempts (user_id, quiz_id, score, passed, status, taken_at) "
            "VALUES (1, 1, 40, 0, 'submitted', '2026-12-01T03:00:00+00:00')"
        )
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sql(self, statement, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            result = conn.execute(statement, params).fetchall()
            conn.commit()
            return result
        finally:
            conn.close()

    def login(self, user_id=1):
        with self.client.session_transaction() as session:
            session["user_id"] = user_id

    def test_failed_quiz_hides_certificate_even_when_lessons_are_complete(self):
        self.login()
        self.assertEqual(self.client.get("/elearning/kelas/1/sertifikat").status_code, 404)
        self.assertEqual(self.client.get("/elearning/kelas/1/sertifikat.pdf").status_code, 404)
        detail = self.client.get("/elearning/kelas/1").get_data(as_text=True)
        self.assertNotIn("Lihat sertifikat", detail)
        self.assertNotIn("data-certificate-link", detail)

    def test_incomplete_progress_hides_certificate_even_when_quiz_is_passed(self):
        self.sql("UPDATE quiz_attempts SET passed = 1, score = 80 WHERE user_id = 1")
        self.sql("DELETE FROM lesson_progress WHERE lesson_id = 2")
        self.login()
        self.assertEqual(self.client.get("/elearning/kelas/1/sertifikat").status_code, 404)
        self.assertNotIn("Lihat sertifikat", self.client.get("/elearning/kelas/1").get_data(as_text=True))

    def test_passed_quiz_and_full_progress_shows_page_and_pdf(self):
        self.sql(
            "UPDATE quiz_attempts SET passed = 1, score = 90, taken_at = '2026-12-01T03:00:00+00:00' "
            "WHERE user_id = 1"
        )
        self.sql(
            "UPDATE enrollments SET completed_at = '2026-12-01T03:00:00+00:00' WHERE user_id = 1"
        )
        self.login()
        page = self.client.get("/elearning/kelas/1/sertifikat")
        html = page.get_data(as_text=True)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Demo Pengguna", html)
        self.assertIn("Desain Dasar", html)
        self.assertIn("1 Des 2026", html)
        self.assertIn("Unduh sertifikat PDF", html)
        self.assertIn("data-certificate-link", self.client.get("/elearning/kelas/1").get_data(as_text=True))

        pdf = self.client.get("/elearning/kelas/1/sertifikat.pdf")
        self.assertEqual(pdf.status_code, 200)
        self.assertEqual(pdf.mimetype, "application/pdf")
        self.assertIn("attachment", pdf.headers["Content-Disposition"])
        body = pdf.data.decode("latin-1")
        self.assertTrue(body.startswith("%PDF"))
        self.assertIn("Demo Pengguna", body)
        self.assertIn("Desain Dasar", body)
        self.assertIn("1 Des 2026", body)

    def test_other_user_and_guest_cannot_open_someone_elses_certificate(self):
        self.sql("UPDATE quiz_attempts SET passed = 1, score = 90 WHERE user_id = 1")
        self.login(2)
        self.assertEqual(self.client.get("/elearning/kelas/1/sertifikat").status_code, 404)
        guest = self.app.test_client()
        response = guest.get("/elearning/kelas/1/sertifikat")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/infosys/login", response.headers["Location"])

    def test_one_failed_quiz_among_several_blocks_the_certificate(self):
        self.sql("UPDATE quiz_attempts SET passed = 1, score = 90 WHERE user_id = 1")
        self.sql(
            "INSERT INTO quizzes (id, course_id, title, status) VALUES (2, 1, 'Kuis kedua', 'published')"
        )
        self.sql(
            "INSERT INTO quiz_questions (quiz_id, question, option_a, option_b, correct_option) "
            "VALUES (2, 'Soal dua', 'A', 'B', 'a')"
        )
        self.sql(
            "INSERT INTO quiz_attempts (user_id, quiz_id, score, passed, status, taken_at) "
            "VALUES (1, 2, 10, 0, 'submitted', '2026-12-02T03:00:00+00:00')"
        )
        self.login()
        self.assertEqual(self.client.get("/elearning/kelas/1/sertifikat").status_code, 404)
        self.sql("UPDATE quiz_attempts SET passed = 1, score = 100 WHERE quiz_id = 2")
        self.assertEqual(self.client.get("/elearning/kelas/1/sertifikat").status_code, 200)

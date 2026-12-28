"""Rating bintang tutorial dan artikel: satu nilai per pengguna, rata-rata di daftar dan detail."""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class RatingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            conn.executescript(schema.read())
        conn.executemany(
            "INSERT INTO users (id, full_name, email, password_hash) VALUES (?, ?, ?, ?)",
            ((1, "Demo", "demo@dke.test", generate_password_hash("Demo12345")),
             (2, "Lain", "lain@dke.test", generate_password_hash("Lain12345"))),
        )
        conn.execute(
            "INSERT INTO tutorials (id, title, slug, summary, created_at) VALUES (1, 'Flask', 'flask', 'Ringkas', '2026-01-01')")
        conn.execute(
            "INSERT INTO articles (id, title, slug, body, published_at) VALUES (1, 'Artikel', 'artikel', 'Isi artikel.', '2026-01-01')")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sql(self, statement, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            rows = conn.execute(statement, params).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def login(self, user_id):
        with self.client.session_transaction() as session:
            session["user_id"] = user_id

    def csrf(self):
        html = self.client.get("/pengaturan/tampilan").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def rate(self, path, stars="4", comment="Bagus"):
        return self.client.post(path, data={"csrf_token": self.csrf(), "stars": stars, "comment": comment})

    def test_guest_sees_form_prompt_and_cannot_save(self):
        html = self.client.get("/etutorial/tutorial/flask").get_data(as_text=True)
        self.assertIn("Belum dinilai", html)
        self.assertIn("Masuk untuk menilai", html)
        response = self.client.post("/etutorial/tutorial/flask/nilai", data={"stars": "5"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/infosys/login", response.headers["Location"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM content_ratings")[0][0], 0)

    def test_one_rating_per_user_and_average_on_list_and_detail(self):
        self.login(1)
        self.assertEqual(self.rate("/etutorial/tutorial/flask/nilai", "5", "Jelas").status_code, 302)
        self.assertEqual(self.rate("/portal/artikel/artikel/nilai", "4", "Ringkas").status_code, 302)
        self.login(2)
        self.rate("/etutorial/tutorial/flask/nilai", "3", "Cukup")
        self.rate("/etutorial/tutorial/flask/nilai", "1", "Diubah")
        rows = self.sql(
            "SELECT user_id, target_type, stars, comment FROM content_ratings ORDER BY target_type, user_id")
        self.assertEqual(rows, [(1, "article", 4, "Ringkas"), (1, "tutorial", 5, "Jelas"), (2, "tutorial", 1, "Diubah")])
        tutorial = self.client.get("/etutorial/").get_data(as_text=True)
        self.assertIn("3,0 / 5 (2 penilaian)", tutorial)
        detail = self.client.get("/etutorial/tutorial/flask").get_data(as_text=True)
        self.assertIn("3,0 / 5 (2 penilaian)", detail)
        self.assertIn('name="stars"', detail)
        articles = self.client.get("/portal/").get_data(as_text=True)
        self.assertIn("4,0 / 5 (1 penilaian)", articles)

    def test_invalid_rating_is_rejected(self):
        self.login(1)
        self.rate("/portal/artikel/artikel/nilai", "9", "x" * 281)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM content_ratings")[0][0], 0)
        self.rate("/portal/artikel/hilang/nilai", "5", "Ada")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM content_ratings")[0][0], 0)

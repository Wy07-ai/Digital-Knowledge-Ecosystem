"""Simpan artikel Portal dan kelas E-Learning: satu simpan per item, daftar Tersimpan."""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SaveTests(unittest.TestCase):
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
            "INSERT INTO articles (id, title, slug, body, publication_status, moderation_status) "
            "VALUES (1, 'Artikel Simpan', 'artikel-simpan', 'isi', 'approved', 'visible')")
        conn.execute(
            "INSERT INTO articles (id, title, slug, body, moderation_status) "
            "VALUES (2, 'Artikel Tersembunyi', 'sembunyi', 'isi', 'hidden')")
        conn.execute(
            "INSERT INTO courses (id, title, slug, is_published, publication_status, moderation_status) "
            "VALUES (1, 'Kelas Simpan', 'kelas-simpan', 1, 'approved', 'visible')")
        conn.execute(
            "INSERT INTO courses (id, title, slug, is_published) "
            "VALUES (2, 'Kelas Draf', 'kelas-draf', 0)")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self, user_id=1):
        with self.client.session_transaction() as session:
            session["user_id"] = user_id

    def csrf(self):
        html = self.client.get("/portal/artikel/artikel-simpan").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post_save(self, path, action="add", token=None, **extra):
        data = {"csrf_token": self.csrf() if token is None else token, "action": action, **extra}
        return self.client.post(path, data=data)

    def count(self, user_id=None):
        conn = sqlite3.connect(self.db_path)
        try:
            if user_id is None:
                return conn.execute("SELECT COUNT(*) FROM saved_items").fetchone()[0]
            return conn.execute(
                "SELECT target_type, target_id FROM saved_items WHERE user_id = ? ORDER BY target_type",
                (user_id,),
            ).fetchall()
        finally:
            conn.close()

    def test_tamu_tidak_bisa_menyimpan_dan_daftar_minta_masuk(self):
        response = self.client.post("/portal/artikel/artikel-simpan/simpan", data={"action": "add"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/infosys/login", response.location)
        self.assertEqual(self.count(), 0)
        saved = self.client.get("/tersimpan")
        self.assertEqual(saved.status_code, 302)
        self.assertIn("/infosys/login", saved.location)

    def test_artikel_dan_kelas_bisa_disimpan_sekali(self):
        self.login()
        first = self.post_save("/portal/artikel/artikel-simpan/simpan")
        self.assertEqual(first.status_code, 302)
        again = self.post_save("/portal/artikel/artikel-simpan/simpan")
        self.assertEqual(again.status_code, 302)
        self.post_save("/elearning/kelas/1/simpan")
        self.assertEqual(self.count(1), [("article", 1), ("course", 1)])
        html = self.client.get("/tersimpan").get_data(as_text=True)
        self.assertIn("Artikel Simpan", html)
        self.assertIn("Kelas Simpan", html)
        self.assertIn('data-kind="article"', html)
        self.assertIn('data-kind="course"', html)
        self.assertEqual(self.client.get("/portal/artikel/artikel-simpan").status_code, 200)
        self.assertEqual(self.client.get("/elearning/kelas/1").status_code, 200)

    def test_simpan_milik_pengguna_lain_tidak_ikut(self):
        self.login(1)
        self.post_save("/portal/artikel/artikel-simpan/simpan")
        self.login(2)
        html = self.client.get("/tersimpan").get_data(as_text=True)
        self.assertIn("Belum ada yang tersimpan", html)
        self.assertNotIn("Artikel Simpan", html)

    def test_hapus_dan_konten_tak_tampil_ditolak(self):
        self.login()
        self.post_save("/portal/artikel/artikel-simpan/simpan")
        self.post_save("/portal/artikel/artikel-simpan/simpan", action="remove")
        self.assertEqual(self.count(1), [])
        self.assertEqual(self.post_save("/portal/artikel/sembunyi/simpan").status_code, 404)
        self.assertEqual(self.post_save("/elearning/kelas/2/simpan").status_code, 404)
        self.assertEqual(self.post_save("/portal/artikel/artikel-simpan/simpan", action="hapus").status_code, 400)

    def test_csrf_salah_tidak_menyimpan(self):
        self.login()
        self.post_save("/elearning/kelas/1/simpan", token="salah")
        self.assertEqual(self.count(), 0)

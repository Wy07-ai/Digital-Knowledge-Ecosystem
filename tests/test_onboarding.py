"""Banner Mulai dari sini: hanya untuk yang belum beraktivitas, dan bisa ditutup."""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class OnboardingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            conn.executescript(schema.read())
        conn.execute(
            "INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'Rina Baru', 'rina@dke.test', ?)",
            (generate_password_hash("Demo12345"),),
        )
        conn.execute(
            "INSERT INTO activity_logs (user_id, module_key, action, detail) VALUES (1, 'infosys', 'register', 'Akun baru')")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self):
        with self.client.session_transaction() as session:
            session["user_id"] = 1

    def csrf(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def test_tamu_melihat_tautan_dan_bisa_menutup(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("data-onboarding", html)
        self.assertIn("Mulai dari sini", html)
        self.assertIn('href="/elearning/"', html)
        self.assertIn('href="/forum/"', html)
        self.assertIn('href="/portal/"', html)
        closed = self.client.post("/onboarding/tutup", data={"csrf_token": self.csrf()})
        self.assertEqual(closed.status_code, 302)
        again = self.client.get("/")
        self.assertNotIn("data-onboarding", again.get_data(as_text=True))
        self.assertEqual(again.headers.get("Set-Cookie", "").count("dke_onboarding"), 0)

    def test_anggota_baru_melihat_dan_anggota_aktif_tidak(self):
        self.login()
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("data-onboarding", html)
        self.assertIn('href="/forum/buat"', html)
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "INSERT INTO activity_logs (user_id, module_key, action, detail) VALUES (1, 'elearning', 'enroll', 'Ikut kelas')")
        conn.commit()
        conn.close()
        self.assertNotIn("data-onboarding", self.client.get("/").get_data(as_text=True))

    def test_tutup_anggota_tidak_muncul_lagi(self):
        self.login()
        token = self.csrf()
        self.client.post("/onboarding/tutup", data={"csrf_token": token})
        self.assertNotIn("data-onboarding", self.client.get("/").get_data(as_text=True))
        self.client.post("/onboarding/tutup", data={"csrf_token": "salah"})
        conn = sqlite3.connect(self.db_path)
        try:
            value = conn.execute(
                "SELECT setting_value FROM module_settings WHERE user_id = 1 AND setting_key = 'onboarding_dismissed'"
            ).fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(value, "1")

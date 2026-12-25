import os
import sqlite3
import tempfile
import unittest

import seed
from app import create_app
from app.utils import CSRF_SESSION_KEY


class ProgresJalurTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(self.tmp.name, "t.db")
        seed.main(["--db", path])
        self.app = create_app({"TESTING": True, "SECRET_KEY": "test", "DATABASE": path})
        self.db = sqlite3.connect(path)
        self.client = self.app.test_client()
        self.uid = self.db.execute("SELECT id FROM users WHERE role <> 'admin' LIMIT 1").fetchone()[0]
        with self.client.session_transaction() as s:
            s["user_id"] = self.uid
            s[CSRF_SESSION_KEY] = "x"
        self.tid, self.slug = self.db.execute("SELECT id, slug FROM tutorials ORDER BY id LIMIT 1").fetchone()
        self.url = f"/etutorial/tutorial/{self.slug}/langkah/"

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def count(self):
        return self.db.execute("SELECT COUNT(*) FROM tutorial_step_progress WHERE user_id = ?", (self.uid,)).fetchone()[0]

    def test_tandai_dan_batalkan(self):
        self.client.post(self.url + "1/selesai", data={"csrf_token": "x", "action": "done"})
        self.assertEqual(self.count(), 1)
        self.client.post(self.url + "1/selesai", data={"csrf_token": "x", "action": "undo"})
        self.assertEqual(self.count(), 0)

    def test_tanpa_csrf_ditolak(self):
        self.client.post(self.url + "1/selesai", data={"action": "done"})
        self.assertEqual(self.count(), 0)

    def test_lanjutkan_ke_langkah_terakhir(self):
        self.client.get(self.url + "2")
        page = self.client.get("/etutorial/").get_data(as_text=True)
        self.assertIn(f'href="{self.url}2" class="btn btn--primary">Lanjutkan', page)

    def test_dua_jalur_dan_progres_tutorial(self):
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM learning_paths").fetchone()[0], 2)
        page = self.client.get("/jalur").get_data(as_text=True)
        self.assertIn("Web Developer Pemula", page)
        detail = self.client.get("/jalur/web-developer-pemula")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(self.client.get("/jalur/tidak-ada").status_code, 404)

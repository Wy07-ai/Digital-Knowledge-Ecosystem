"""Empty state daftar utama: komponen yang sama, satu kalimat, satu tombol."""
import os
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EmptyStateTests(unittest.TestCase):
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
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def block(self, path, login=False):
        if login:
            with self.client.session_transaction() as session:
                session["user_id"] = 1
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        html = response.get_data(as_text=True)
        self.assertIn('class="empty-state ', html, path)
        return html.split('class="empty-state ', 1)[1].split("</section>", 1)[0]

    def test_daftar_utama_enam_modul_punya_empty_state_dan_tombol(self):
        expected = {
            "/ecommerce/": ("Belum ada produk", 'href="/elearning/"'),
            "/elearning/": ("Belum ada kelas", 'href="/etutorial/"'),
            "/etutorial/": ("Belum ada tutorial", 'href="/portal/"'),
            "/portal/": ("Belum ada artikel", 'href="/elearning/"'),
            "/forum/": ("Belum ada topik", 'href="/forum/buat"'),
            "/infosys/": ("Belum ada aktivitas", 'href="/elearning/"'),
        }
        for path, (title, href) in expected.items():
            html = self.client.get(path).get_data(as_text=True) if path != "/infosys/" else None
            if path == "/infosys/":
                with self.client.session_transaction() as session:
                    session["user_id"] = 1
                html = self.client.get(path).get_data(as_text=True)
            self.assertEqual(self.client.get(path).status_code, 200, path)
            blocks = html.split('class="empty-state ')[1:]
            self.assertGreaterEqual(len(blocks), 1, path)
            self.assertIn(title, html, path)
            for block in blocks:
                section = block.split("</section>", 1)[0]
                self.assertEqual(section.count("btn-primary"), 1, path)
                self.assertNotIn("modul", section.lower(), path)
            self.assertIn(href, html, path)

    def test_pesanan_kosong_punya_tombol_katalog(self):
        block = self.block("/ecommerce/pesanan", login=True)
        self.assertIn("Belum ada pesanan", block)
        self.assertIn('href="/ecommerce/"', block)
        self.assertEqual(block.count("btn-primary"), 1)

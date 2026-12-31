"""Daftar populer: Portal (views), Forum (reaksi), E-Tutorial (penilaian)."""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PopularTests(unittest.TestCase):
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
        conn.executemany(
            "INSERT INTO articles (id, title, slug, body, views, publication_status, moderation_status) "
            "VALUES (?, ?, ?, 'isi', ?, 'approved', ?)",
            ((1, "Artikel Ramai", "ramai", 30, "visible"),
             (2, "Artikel Sepi", "sepi", 5, "visible"),
             (3, "Artikel Nol", "nol", 0, "visible"),
             (4, "Artikel Tersembunyi", "sembunyi", 99, "hidden")),
        )
        conn.executemany(
            "INSERT INTO threads (id, user_id, title, body, views, moderation_status) VALUES (?, 1, ?, 'isi', ?, ?)",
            ((1, "Topik Dua Suka", 4, "visible"),
             (2, "Topik Satu Suka", 9, "visible"),
             (3, "Topik Tanpa Suka", 1, "visible"),
             (4, "Topik Tersembunyi", 1, "hidden")),
        )
        conn.executemany(
            "INSERT INTO forum_reactions (user_id, target_type, target_id) VALUES (?, 'thread', ?)",
            ((1, 1), (2, 1), (1, 2), (1, 4)),
        )
        conn.executemany(
            "INSERT INTO tutorials (id, title, slug, summary, publication_status, moderation_status) "
            "VALUES (?, ?, ?, 'ringkas', ?, 'visible')",
            ((1, "Tutorial Tinggi", "tinggi", "approved"),
             (2, "Tutorial Sedang", "sedang", "approved"),
             (3, "Tutorial Belum Dinilai", "belum", "approved"),
             (4, "Tutorial Draf", "draf", "draft")),
        )
        conn.executemany(
            "INSERT INTO content_ratings (user_id, target_type, target_id, stars) VALUES (?, 'tutorial', ?, ?)",
            ((1, 1, 5), (1, 2, 3), (2, 2, 3), (1, 4, 5)),
        )
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def html(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200, path)
        return response.get_data(as_text=True)

    @staticmethod
    def popular_titles(html):
        section = html.split('data-popular', 1)[1].split("</section>", 1)[0]
        return [re.sub(r"\s+", " ", t).strip()
                for t in re.findall(r'data-popular-item>\s*<a[^>]*>(.*?)</a>', section, re.S)]

    def test_portal_menampilkan_artikel_paling_banyak_dilihat(self):
        html = self.html("/portal/")
        self.assertEqual(self.popular_titles(html), ["Artikel Ramai", "Artikel Sepi"])
        self.assertNotIn("Artikel Tersembunyi", html.split('data-popular', 1)[1].split("</section>", 1)[0])
        self.assertNotIn("Artikel Nol", self.popular_titles(html))
        self.assertEqual(self.client.get("/portal/artikel/ramai").status_code, 200)

    def test_portal_filter_dilihat_mengurutkan_daftar(self):
        html = self.html("/portal/?urut=dilihat")
        titles = re.findall(r'<h3[^>]*>\s*<a[^>]*>(.*?)</a>', html, re.S)
        self.assertEqual(titles[:2], ["Artikel Ramai", "Artikel Sepi"])
        self.assertNotIn("Artikel Tersembunyi", titles)
        self.assertIn("Paling banyak dilihat", html)
        self.assertIn("Urutan itu tidak dikenal", self.html("/portal/?urut=ngawur"))

    def test_forum_menampilkan_topik_paling_disukai(self):
        html = self.html("/forum/")
        self.assertEqual(self.popular_titles(html), ["Topik Dua Suka", "Topik Satu Suka"])
        section = html.split('data-popular', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("Topik Tersembunyi", section)
        self.assertNotIn("Topik Tanpa Suka", section)
        self.assertEqual(self.client.get("/forum/thread/1").status_code, 200)

    def test_forum_filter_disukai_mengurutkan_daftar(self):
        html = self.html("/forum/?urut=disukai")
        titles = re.findall(r'<h3[^>]*>\s*<a[^>]*class="card-link"[^>]*>(.*?)</a>', html, re.S)
        self.assertEqual(titles, ["Topik Dua Suka", "Topik Satu Suka", "Topik Tanpa Suka"])
        self.assertNotIn("Topik Tersembunyi", titles)

    def test_tutorial_menampilkan_yang_paling_disukai(self):
        html = self.html("/etutorial/")
        self.assertEqual(self.popular_titles(html), ["Tutorial Tinggi", "Tutorial Sedang"])
        section = html.split('data-popular', 1)[1].split("</section>", 1)[0]
        self.assertNotIn("Tutorial Draf", section)
        self.assertNotIn("Tutorial Belum Dinilai", section)
        self.assertEqual(self.client.get("/etutorial/tutorial/tinggi").status_code, 200)

    def test_tutorial_filter_disukai_mengurutkan_daftar(self):
        html = self.html("/etutorial/?urut=disukai")
        titles = re.findall(r'<h2[^>]*>\s*<a[^>]*>(.*?)</a>', html, re.S)
        self.assertEqual(titles[:2], ["Tutorial Tinggi", "Tutorial Sedang"])
        self.assertNotIn("Tutorial Draf", titles)

    def test_bagian_populer_tidak_muncul_bila_belum_ada_data(self):
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE articles SET views = 0")
        conn.execute("DELETE FROM forum_reactions")
        conn.execute("DELETE FROM content_ratings")
        conn.commit()
        conn.close()
        for path in ("/portal/", "/forum/", "/etutorial/"):
            self.assertNotIn("data-popular", self.html(path), path)

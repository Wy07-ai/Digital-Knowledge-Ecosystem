"""Tes isi Beranda: batas jumlah item, ajakan saat kosong, dan konten untuk Guest."""
import os
import shutil
import sqlite3
import tempfile
import unittest

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HomeSectionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as schema:
            self.run_sql(schema.read(), script=True)
        self.run_sql("INSERT INTO users (id, full_name, email, password_hash) VALUES "
                     "(1, 'Ani', 'a@dke.test', 'h'), (2, 'Budi', 'b@dke.test', 'h')", script=True)
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_sql(self, sql, script=False):
        conn = sqlite3.connect(self.db_path)
        conn.executescript(sql) if script else conn.execute(sql)
        conn.commit()
        conn.close()

    def seed(self):
        for i in range(1, 7):
            self.run_sql(f"""
                INSERT INTO courses (id, title, slug) VALUES ({i}, 'Kelas-{i}', 'k{i}');
                INSERT INTO lessons (id, course_id, order_no, title) VALUES ({i}, {i}, 1, 'M');
                INSERT INTO enrollments (user_id, course_id, enrolled_at) VALUES (1, {i}, '2026-01-0{i}');
                INSERT INTO articles (id, title, slug, body, published_at)
                  VALUES ({i}, 'Artikel-{i}', 'a{i}', 'x', '2026-01-0{i}');
                INSERT INTO threads (id, user_id, title, body, created_at)
                  VALUES ({i}, 2, 'Topik-{i}', 'x', '2026-01-0{i}');
                INSERT INTO tutorials (id, title, slug) VALUES ({i}, 'Tutorial-{i}', 't{i}');
                INSERT INTO tutorial_bookmarks (user_id, tutorial_id, created_at) VALUES (1, {i}, '2026-01-0{i}');
            """, script=True)

    def sections(self, user_id=None):
        client = self.app.test_client()
        if user_id:
            with client.session_transaction() as session:
                session["user_id"] = user_id
        response = client.get("/")
        self.assertEqual(response.status_code, 200)
        parts = response.get_data(as_text=True).split('data-home-section="')[1:]
        return {p.split('"', 1)[0]: p.split("</section>", 1)[0] for p in parts}

    def test_tiap_bagian_dibatasi_dan_terbaru_lebih_dulu(self):
        self.seed()
        found = self.sections(1)
        for key, prefix, limit in (("belajar", "Kelas", 3), ("artikel", "Artikel", 3),
                                   ("topik", "Topik", 4), ("tersimpan", "Tutorial", 3)):
            with self.subTest(key=key):
                self.assertEqual(found[key].count("<li>"), limit)
                self.assertIn(f"{prefix}-6", found[key])
                self.assertNotIn(f"{prefix}-1<", found[key])

    def test_bagian_kosong_memberi_ajakan(self):
        found = self.sections(1)
        self.assertEqual(list(found), ["belajar", "artikel", "topik", "tersimpan"])
        for key, action in (("belajar", "Pilih kelas pertama"), ("artikel", "Buka Portal"),
                            ("topik", "Buat topik baru"), ("tersimpan", "Cari tutorial")):
            self.assertIn(action, found[key])

    def test_guest_hanya_melihat_konten_publik(self):
        self.seed()
        found = self.sections()
        self.assertEqual(list(found), ["artikel", "topik"])
        self.assertNotIn("Kelas-6", "".join(found.values()))
        self.assertNotIn("Tutorial-6", "".join(found.values()))

    def test_konten_draf_dan_dimoderasi_disembunyikan(self):
        self.seed()
        self.run_sql("""
            UPDATE courses SET moderation_status = 'hidden' WHERE id = 6;
            UPDATE articles SET publication_status = 'draft' WHERE id = 6;
            UPDATE threads SET moderation_status = 'deleted' WHERE id = 6;
            UPDATE threads SET is_solved = 1 WHERE id = 5;
            UPDATE tutorials SET moderation_status = 'hidden' WHERE id = 6;
        """, script=True)
        html = "".join(self.sections(1).values())
        for title in ("Kelas-6", "Artikel-6", "Topik-6", "Topik-5", "Tutorial-6"):
            self.assertNotIn(title, html)

    def test_kelas_selesai_tidak_ditawarkan_dan_data_anggota_lain_tertutup(self):
        self.seed()
        for i in range(1, 7):
            self.run_sql(f"INSERT INTO lesson_progress (user_id, lesson_id) VALUES (1, {i})")
        self.assertIn("sudah selesai", self.sections(1)["belajar"])
        other = self.sections(2)
        self.assertNotIn("Tutorial-6", other["tersimpan"])
        self.assertNotIn("Kelas-6", other["belajar"])


if __name__ == "__main__":
    unittest.main()

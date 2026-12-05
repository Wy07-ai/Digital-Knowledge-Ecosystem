"""Tes pencarian terpadu berbasis SQLite FTS5: indeks dan trigger, penyusunan kueri aman, hak tampil, konten terkait.

Jalankan:  python -m unittest tests.test_search_fts -v
Perilaku antarmuka halaman /cari (kelompok, jumlah, XSS, batas) ada di tests/test_search.py; uji manual: docs/UJI_MANUAL_PENCARIAN.md.
"""
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import unittest
from unittest import mock

from werkzeug.security import generate_password_hash

import migrate
import seed
from app import create_app
from app.search import (
    INDEXED_KINDS, KINDS, MAX_TERMS, RELATED_LIMIT, RELATED_PER_KIND, fts_available, fts_query, index_counts,
    keywords_for, query_terms, rebuild_index, related_content, search_all,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "schema.sql")


class FtsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        with open(SCHEMA, encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'Rina Putri', 'rina@dke.test', ?)",
                     (generate_password_hash("Rahasia123"),))
        conn.execute("INSERT INTO user_settings (user_id) VALUES (1)")
        for cid, module, name, slug in ((1, "elearning", "Pemrograman", "pemrograman"), (2, "etutorial", "Python", "python"),
                                        (3, "portal", "Teknologi", "teknologi"), (4, "forum", "Tanya Jawab", "tanya-jawab"),
                                        (5, "ecommerce", "Kursus Digital", "kursus-digital")):
            conn.execute("INSERT INTO categories (id, module_key, name, slug) VALUES (?,?,?,?)", (cid, module, name, slug))
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ---- akses database ----
    def conn(self):
        c = sqlite3.connect(self.db_path)
        c.row_factory = sqlite3.Row
        return c

    def sql(self, statement, params=()):
        c = self.conn()
        try:
            c.execute(statement, params)
            c.commit()
        finally:
            c.close()

    def rows(self, statement, params=()):
        c = self.conn()
        try:
            return [tuple(r) for r in c.execute(statement, params).fetchall()]
        finally:
            c.close()

    def index_rows(self):
        return self.rows("SELECT rowid, title, body, kind, ref_id FROM search_index ORDER BY rowid")

    def login(self):
        with self.client.session_transaction() as s:
            s["user_id"] = 1

    def html(self, path, status=200):
        r = self.client.get(path)
        self.assertEqual(r.status_code, status, path)
        return r.get_data(as_text=True)

    def search(self, q, kind=None):
        """search_all pada database uji: {jenis: (total, [url])}."""
        with self.app.test_request_context():
            from app.db import get_db
            groups = search_all(get_db(), q, kind)
        return {g["key"]: (g["total"], [r["url"] for r in g["results"]]) for g in groups}

    def related(self, kind, ref_id):
        with self.app.test_request_context():
            from app.db import get_db
            return related_content(get_db(), kind, ref_id)

    # ---- data contoh ----
    def course(self, n, title="Kelas Pelangi", desc="Belajar dasar", published=1, cat=None):
        self.sql("INSERT INTO courses (id, category_id, title, slug, description, is_published) VALUES (?,?,?,?,?,?)",
                 (n, cat, title, f"kelas-{n}", desc, published))

    def product(self, n, name="Produk Pelangi", desc="Paket belajar", active=1, cat=None):
        self.sql("INSERT INTO products (id, category_id, name, slug, description, price, is_active) VALUES (?,?,?,?,?,?,?)",
                 (n, cat, name, f"produk-{n}", desc, 50000, active))

    def tutorial(self, n, title="Tutorial Pelangi", summary="Langkah awal", cat=None):
        self.sql("INSERT INTO tutorials (id, category_id, title, slug, summary) VALUES (?,?,?,?,?)",
                 (n, cat, title, f"tutorial-{n}", summary))

    def article(self, n, title="Artikel Pelangi", excerpt="Ringkasan berita", body="Isi artikel lengkap.", cat=None):
        self.sql("INSERT INTO articles (id, category_id, title, slug, excerpt, body) VALUES (?,?,?,?,?,?)",
                 (n, cat, title, f"artikel-{n}", excerpt, body))

    def thread(self, n, title="Topik Pelangi", body="Isi pertanyaan", cat=None):
        self.sql("INSERT INTO threads (id, category_id, user_id, title, body) VALUES (?,?,1,?,?)", (n, cat, title, body))


# --------------------------------------------------------------------------
class SchemaTest(FtsCase):
    def test_fts5_tersedia_dan_indeks_ada_di_skema_baru(self):
        with self.app.test_request_context():
            from app.db import get_db
            self.assertTrue(fts_available(get_db()))
        self.assertEqual(self.rows("PRAGMA user_version")[0][0], migrate.latest_version())
        self.assertGreaterEqual(migrate.latest_version(), 4)

    def test_semua_trigger_penjaga_indeks_ada(self):
        names = {r[0] for r in self.rows("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
        for spec in INDEXED_KINDS.values():
            for suffix in ("ai", "au", "ad"):
                self.assertIn(f"trg_search_{spec['table']}_{suffix}", names)

    def test_trigger_update_hanya_memantau_kolom_yang_diindeks(self):
        """Penghitung `views` berubah di tiap kunjungan; tidak boleh menulis ulang indeks."""
        for table, cols in (("articles", "title, excerpt, publication_status"), ("threads", "title, body"),
                            ("tutorials", "title, summary, publication_status"),
                            ("courses", "title, description, is_published"),
                            ("products", "name, description, is_active, publication_status, product_type, course_id")):
            sql = self.rows("SELECT sql FROM sqlite_master WHERE name = ?", (f"trg_search_{table}_au",))[0][0]
            self.assertIn(f"AFTER UPDATE OF {cols} ON {table}", " ".join(sql.split()))

    def test_aturan_tampil_di_trigger_sama_dengan_di_kode(self):
        """INDEXED_KINDS[...]['visible'] (dipakai kueri) harus sejalan dengan syarat WHERE pada trigger INSERT."""
        for key, spec in INDEXED_KINDS.items():
            sql = " ".join(self.rows("SELECT sql FROM sqlite_master WHERE name = ?", (f"trg_search_{spec['table']}_ai",))[0][0].split())
            if spec["visible"] == "1 = 1":
                self.assertNotIn("WHERE", sql, key)
            else:
                self.assertIn("WHERE " + spec["visible"].replace("t.", "NEW."), sql, key)
            self.assertIn(f"NEW.id * 8 + {spec['code']}", sql, key)

    def test_kode_jenis_unik_dan_sesuai_urutan_halaman(self):
        self.assertEqual(sorted(s["code"] for s in INDEXED_KINDS.values()), [1, 2, 3, 4, 5])
        self.assertEqual([k["key"] for k in KINDS], list(INDEXED_KINDS))


class IndexMaintenanceTest(FtsCase):
    def test_baris_baru_masuk_indeks_dengan_rowid_id_kali_8_plus_kode(self):
        self.course(3, title="Kelas Biru", desc="Deskripsi biru")
        self.product(4, name="Produk Biru")
        self.tutorial(5)
        self.article(6)
        self.thread(7)
        self.assertEqual({r[0]: (r[3], r[4]) for r in self.index_rows()},
                         {3 * 8 + 1: ("kelas", 3), 4 * 8 + 2: ("produk", 4), 5 * 8 + 3: ("tutorial", 5),
                          6 * 8 + 4: ("artikel", 6), 7 * 8 + 5: ("topik", 7)})

    def test_kelas_belum_terbit_dan_produk_nonaktif_tidak_diindeks(self):
        self.course(1, published=0)
        self.product(1, active=0)
        self.assertEqual(self.index_rows(), [])

    def test_ubah_status_menambah_atau_mencabut_dari_indeks(self):
        self.course(1, title="Kelas Merah", published=0)
        self.product(1, name="Produk Merah", active=0)
        self.sql("UPDATE courses SET is_published = 1 WHERE id = 1")
        self.sql("UPDATE products SET is_active = 1 WHERE id = 1")
        self.assertEqual(index_counts_of(self), {"kelas": 1, "produk": 1})

    def test_produk_kursus_mengikuti_status_kelas_di_indeks(self):
        self.course(1, title="Kelas Kursus", published=0)
        self.sql(
            "INSERT INTO products (id, name, slug, description, price, product_type, course_id, is_active) "
            "VALUES (1, 'Produk Kelas', 'produk-kelas', 'Paket kelas', 50000, 'course', 1, 1)"
        )
        self.assertEqual(self.index_rows(), [])
        self.sql("UPDATE courses SET is_published = 1 WHERE id = 1")
        self.assertEqual(index_counts_of(self), {"kelas": 1, "produk": 1})
        self.sql("UPDATE courses SET publication_status = 'pending' WHERE id = 1")
        counts = index_counts_of(self)
        self.assertEqual(counts.get("kelas"), 1)
        self.assertEqual(counts.get("produk", 0), 0)
        self.sql("UPDATE courses SET is_published = 0 WHERE id = 1")
        self.sql("UPDATE products SET is_active = 0 WHERE id = 1")
        self.assertEqual(self.index_rows(), [])

    def test_ubah_judul_dan_isi_memperbarui_indeks_tanpa_menggandakan(self):
        self.course(1, title="Judul Lama", desc="isi lama")
        self.thread(1, title="Topik Lama", body="isi lama")
        self.sql("UPDATE courses SET title = 'Judul Baru', description = 'isi baru' WHERE id = 1")
        self.sql("UPDATE threads SET title = 'Topik Baru' WHERE id = 1")
        rows = {r[3]: r for r in self.index_rows()}
        self.assertEqual(len(self.index_rows()), 2)
        self.assertEqual((rows["kelas"][1], rows["kelas"][2]), ("Judul Baru", "isi baru"))
        self.assertEqual(rows["topik"][1], "Topik Baru")
        self.assertEqual(self.search("lama")["kelas"][0], 0)
        self.assertEqual(self.search("baru")["kelas"][0], 1)

    def test_hapus_baris_mencabutnya_dari_indeks(self):
        self.course(1)
        self.article(1)
        self.sql("DELETE FROM courses WHERE id = 1")
        self.sql("DELETE FROM articles WHERE id = 1")
        self.assertEqual(self.index_rows(), [])

    def test_menambah_views_tidak_menyentuh_indeks(self):
        self.article(1, title="Artikel Populer")
        self.thread(1, title="Topik Populer")
        before = self.index_rows()
        for _ in range(3):
            self.sql("UPDATE articles SET views = views + 1 WHERE id = 1")
            self.sql("UPDATE threads SET views = views + 1, is_solved = 1, updated_at = '2030-01-01' WHERE id = 1")
        self.assertEqual(self.index_rows(), before)

    def test_insert_or_replace_tidak_gagal_dan_tidak_menggandakan(self):
        self.course(1, title="Satu")
        self.sql("INSERT OR REPLACE INTO courses (id, title, slug, description, is_published) VALUES (1, 'Dua', 'kelas-1', 'd', 1)")
        self.assertEqual([(r[1], r[3]) for r in self.index_rows()], [("Dua", "kelas")])

    def test_deskripsi_kosong_tidak_menggagalkan_insert(self):
        self.sql("INSERT INTO courses (id, title, slug, description, is_published) VALUES (1, 'Tanpa Deskripsi', 'k1', NULL, 1)")
        self.assertEqual(self.search("tanpa")["kelas"][0], 1)

    def test_isi_yang_tidak_boleh_dicari_tidak_pernah_diindeks(self):
        """Pelajaran, kuis, langkah tutorial, isi artikel, dan balasan Forum bukan bagian pencarian."""
        self.course(1, title="Kelas Rahasia")
        self.sql("INSERT INTO lessons (id, course_id, order_no, title, content_type, content_body) VALUES (1, 1, 1, 'Judul pelajaran unikpelajaran', 'text', 'isi unikpelajaran')")
        self.sql("INSERT INTO quizzes (id, course_id, title, pass_score) VALUES (1, 1, 'Kuis unikkuis', 70)")
        self.sql("INSERT INTO quiz_questions (id, quiz_id, question, option_a, option_b, option_c, option_d, correct_option, explanation) "
                 "VALUES (1, 1, 'Soal unikkuis', 'a', 'b', 'c', 'd', 'a', 'pembahasan unikkuis')")
        self.tutorial(1)
        self.sql("INSERT INTO tutorial_steps (id, tutorial_id, step_no, title, body) VALUES (1, 1, 1, 'Langkah unikstep', 'isi unikstep')")
        self.article(1, body="isi panjang unikartikel")
        self.thread(1)
        self.sql("INSERT INTO posts (id, thread_id, user_id, body) VALUES (1, 1, 1, 'balasan unikbalasan')")
        for word in ("unikpelajaran", "unikkuis", "unikstep", "unikartikel", "unikbalasan"):
            with self.subTest(word=word):
                self.assertEqual(sum(t for t, _ in self.search(word).values()), 0)
        self.assertEqual({r[3] for r in self.index_rows()}, {"kelas", "tutorial", "artikel", "topik"})

    def test_data_akun_tidak_ada_di_indeks(self):
        self.thread(1)
        text = " ".join(" ".join(str(v) for v in row) for row in self.index_rows()).lower()
        for secret in ("rina", "putri", "dke.test", "password", "pbkdf2", "scrypt"):
            self.assertNotIn(secret, text)


def index_counts_of(case):
    counts = {}
    for row in case.index_rows():
        counts[row[3]] = counts.get(row[3], 0) + 1
    return counts


class RebuildTest(FtsCase):
    def populate(self):
        self.course(1, title="Kelas A")
        self.course(2, title="Kelas Draf", published=0)
        self.product(1, name="Produk A")
        self.product(2, name="Produk Mati", active=0)
        self.tutorial(1)
        self.article(1)
        self.thread(1)

    def test_rebuild_menghasilkan_isi_yang_sama_dengan_trigger(self):
        self.populate()
        by_trigger = self.index_rows()
        c = self.conn()
        try:
            counts = rebuild_index(c)
        finally:
            c.close()
        self.assertEqual(self.index_rows(), by_trigger)
        self.assertEqual(counts, {"kelas": 1, "produk": 1, "tutorial": 1, "artikel": 1, "topik": 1})

    def test_rebuild_memulihkan_indeks_yang_rusak_atau_basi(self):
        self.populate()
        self.sql("DELETE FROM search_index")                                                       # hilang
        self.sql("INSERT INTO search_index(rowid, title, body, kind, ref_id) VALUES (2 * 8 + 1, 'Kelas Draf', '', 'kelas', 2)")   # bocor
        c = self.conn()
        try:
            rebuild_index(c)
        finally:
            c.close()
        self.assertEqual(index_counts_of(self), {"kelas": 1, "produk": 1, "tutorial": 1, "artikel": 1, "topik": 1})
        self.assertNotIn(("kelas", 2), [(r[3], r[4]) for r in self.index_rows()])

    def test_index_counts_nol_untuk_jenis_kosong(self):
        c = self.conn()
        try:
            self.assertEqual(index_counts(c), {k: 0 for k in INDEXED_KINDS})
        finally:
            c.close()

    def test_perintah_seed_reindex(self):
        self.populate()
        self.sql("DELETE FROM search_index")
        out = tempfile.TemporaryFile("w+")
        with mock.patch("sys.stdout", out):
            self.assertEqual(seed.main(["--db", self.db_path, "--reindex"]), 0)
        self.assertEqual(index_counts_of(self), {"kelas": 1, "produk": 1, "tutorial": 1, "artikel": 1, "topik": 1})

    def test_seed_reindex_tanpa_indeks_memberi_petunjuk(self):
        c = sqlite3.connect(self.db_path)
        c.execute("DROP TABLE search_index")
        c.commit()
        c.close()
        err = tempfile.TemporaryFile("w+")
        with mock.patch("sys.stderr", err):
            self.assertEqual(seed.main(["--db", self.db_path, "--reindex"]), 1)
        err.seek(0)
        self.assertIn("--migrate", err.read())


class MigrationTest(unittest.TestCase):
    def test_migrasi_004_mengisi_indeks_dari_data_lama_dan_hanya_yang_boleh_tampil(self):
        tmp = tempfile.mkdtemp()
        try:
            old = os.path.join(tmp, "migrations")
            os.makedirs(old)
            for name in sorted(os.listdir(os.path.join(ROOT, "migrations"))):
                if name[:3] in ("001", "002", "003"):
                    shutil.copy(os.path.join(ROOT, "migrations", name), old)
            conn = sqlite3.connect(os.path.join(tmp, "lama.db"))
            self.assertEqual(migrate.migrate(conn, directory=old), [1, 2, 3])
            conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'A', 'a@dke.test', 'x')")
            conn.execute("INSERT INTO courses (id, title, slug, description, is_published) VALUES (1, 'Kelas Lama', 'k1', 'x', 1), (2, 'Draf Lama', 'k2', 'x', 0)")
            conn.execute("INSERT INTO products (id, name, slug, description, price, is_active) VALUES (1, 'Produk Lama', 'p1', 'x', 1, 1), (2, 'Mati Lama', 'p2', 'x', 1, 0)")
            conn.execute(
                "INSERT INTO products (id, name, slug, description, price, product_type, course_id, is_active) "
                "VALUES (3, 'Produk Draf Kelas', 'p3', 'x', 1, 'course', 2, 1)"
            )
            conn.execute("INSERT INTO threads (id, user_id, title, body) VALUES (1, 1, 'Topik Lama', 'x')")
            conn.commit()
            self.assertEqual(migrate.migrate(conn), list(range(4, migrate.latest_version() + 1)))
            rows = conn.execute("SELECT kind, ref_id FROM search_index ORDER BY rowid").fetchall()
            self.assertEqual(rows, [("kelas", 1), ("produk", 1), ("topik", 1)])
            self.assertEqual(migrate.get_version(conn), migrate.latest_version())
            conn.execute("UPDATE courses SET is_published = 1 WHERE id = 2")           # trigger aktif setelah migrasi
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM search_index WHERE kind = 'kelas'").fetchone()[0], 2)
            conn.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_skema_baru_dan_hasil_migrasi_sama_termasuk_trigger(self):
        tmp = tempfile.mkdtemp()
        try:
            a = sqlite3.connect(os.path.join(tmp, "a.db"))
            with open(SCHEMA, encoding="utf-8") as f:
                a.executescript(f.read())
            b = sqlite3.connect(os.path.join(tmp, "b.db"))
            migrate.migrate(b)
            sig_a, sig_b = migrate.schema_signature(a), migrate.schema_signature(b)
            self.assertEqual(migrate.schema_differences(sig_b, sig_a), [])
            self.assertEqual(migrate.schema_differences(sig_a, sig_b), [])
            self.assertIn(("trigger", "trg_search_courses_au"), sig_a)
            self.assertIn(("table", "search_index"), sig_a)
            a.close()
            b.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tabel_fts_tidak_dihitung_sebagai_tabel_aplikasi(self):
        tmp = tempfile.mkdtemp()
        try:
            c = sqlite3.connect(os.path.join(tmp, "a.db"))
            with open(SCHEMA, encoding="utf-8") as f:
                c.executescript(f.read())
            names = migrate.user_tables(c)
            self.assertEqual(set(names), set(seed.EXPECTED_TABLES))
            self.assertFalse([n for n in names if n.startswith("search_index")])
            seed.drop_all_tables(c)                                                    # tabel virtual tidak boleh membuat reset gagal
            self.assertEqual(c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'search_index%'").fetchone()[0], 0)
            c.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------
class QueryTermsTest(unittest.TestCase):
    def test_kata_diambil_dan_huruf_kecil(self):
        self.assertEqual(query_terms("Belajar PYTHON"), [("belajar", False), ("python", True)])

    def test_hanya_kata_terakhir_yang_awalan_dan_hanya_bila_kueri_berakhir_di_kata_itu(self):
        self.assertEqual(query_terms("pyth"), [("pyth", True)])
        self.assertEqual(query_terms("pyth "), [("pyth", True)])          # spasi tepi dibuang
        self.assertEqual(query_terms("100%"), [("100", False)])
        self.assertEqual(query_terms("python?"), [("python", False)])
        self.assertEqual(query_terms("snake_case"), [("snake", False), ("case", True)])

    def test_tanda_baca_dan_garis_bawah_memisahkan_kata(self):
        self.assertEqual([t for t, _ in query_terms("kata-ajaib")], ["kata", "ajaib"])
        self.assertEqual([t for t, _ in query_terms("C:\\data\\file")], ["c", "data", "file"])
        self.assertEqual([t for t, _ in query_terms("a.b,c;d")], ["a", "b", "c", "d"])

    def test_tanpa_huruf_atau_angka_tidak_ada_kata(self):
        for q in ("", "   ", "%%", "__", "%_", '"', "***", "()", "--", "\x00", "!@#$"):
            with self.subTest(q=q):
                self.assertEqual(query_terms(q), [])
                self.assertEqual(fts_query(query_terms(q)), "")

    def test_batas_jumlah_kata(self):
        terms = query_terms(" ".join(f"k{n}" for n in range(30)))
        self.assertEqual(len(terms), MAX_TERMS)
        self.assertFalse(any(prefix for _, prefix in terms))               # kata terakhir kueri terpotong: bukan awalan

    def test_huruf_unicode_dipertahankan(self):
        self.assertEqual([t for t, _ in query_terms("café Müller 日本語")], ["café", "müller", "日本語"])

    def test_fts_query_mengutip_tiap_kata(self):
        self.assertEqual(fts_query([("belajar", False), ("pyth", True)]), '"belajar" "pyth"*')

    def test_operator_fts5_hanyalah_kata_biasa(self):
        payloads = ["python OR java", "python NOT java", "python AND java", "NEAR(python java)", "title:python",
                    "{title body}: python", "python*", '"python"', "^python", "python + java", "(python)", "-python",
                    "' OR 1=1 --", '"; DROP TABLE courses; --', "a\" OR \"b", "\\", "'", "`", "\x00python"]
        safe = re.compile(r'^("[^"]+"\*?)( "[^"]+"\*?)*$')
        for q in payloads:
            with self.subTest(q=q):
                match = fts_query(query_terms(q))
                if match:
                    self.assertRegex(match, safe)
                    self.assertNotRegex(re.sub(r'"[^"]*"\*?', "", match), r"\S")     # di luar kutip hanya spasi

    def test_kata_kunci_operator_dikutip(self):
        self.assertEqual(fts_query(query_terms("python OR java")), '"python" "or" "java"*')
        self.assertEqual(fts_query(query_terms("title:python")), '"title" "python"*')


class QuerySecurityTest(FtsCase):
    PAYLOADS = ["'", '"', '")', "*", "a OR", "OR", "NOT", "NEAR(", "NEAR(a b)", "title:python", "{title}: x", "^x", "x +",
                "' OR 1=1 --", '"; DROP TABLE courses; --', "'; DELETE FROM search_index; --", "1; ATTACH DATABASE 'x' AS y",
                "\\", "%", "_", "\x00", "<script>alert(1)</script>", "😀" * 30, "a" * 500, "x " * 300]

    def setUp(self):
        super().setUp()
        self.course(1, title="Python lanjut", desc="belajar python")
        self.thread(1, title="Python dasar", body="tanya python")

    def test_semua_muatan_tidak_menjatuhkan_halaman_dan_tidak_merusak_data(self):
        for q in self.PAYLOADS:
            for path in ("/cari?q=", "/cari?jenis=kelas&q="):
                with self.subTest(q=q[:20], path=path):
                    r = self.client.get(path + __import__("urllib.parse", fromlist=["quote"]).quote(q))
                    self.assertEqual(r.status_code, 200)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM courses")[0][0], 1)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM threads")[0][0], 1)
        self.assertEqual(index_counts_of(self), {"kelas": 1, "topik": 1})
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sqlite_master WHERE name = 'users'")[0][0], 1)

    def test_operator_tidak_diinterpretasikan(self):
        # Jika OR/NOT/kolom: diperlakukan sebagai operator, kueri-kueri ini akan menemukan kelas "Python lanjut".
        for q in ("python OR zzzz", "python NOT lanjut", "python AND zzzz", "title:python", "NEAR(python zzzz)", "zzzz OR python"):
            with self.subTest(q=q):
                self.assertEqual(self.search(q)["kelas"][0], 0, q)
        self.assertEqual(self.search("python lanjut")["kelas"][0], 1)          # dua kata biasa tetap AND

    def test_kata_pada_kutip_dan_kurung_tetap_dicari_sebagai_kata(self):
        for q in ('"python"', "(python)", "python*", "'python'"):
            with self.subTest(q=q):
                self.assertEqual(self.search(q)["kelas"][0], 1)

    def test_masukan_pengguna_tidak_pernah_menjadi_bagian_teks_sql(self):
        """Semua SQL pencarian adalah konstanta; kata kunci hanya ada di parameter (bukan di teks pernyataan)."""
        seen = []

        class Spy:
            def __init__(self, inner):
                self.inner = inner

            def execute(self, sql, params=()):
                seen.append((sql, params))
                return self.inner.execute(sql, params)

            def __getattr__(self, name):
                return getattr(self.inner, name)

        payload = "zqx'quote\"canary; DROP TABLE courses--"
        with self.app.test_request_context():
            from app.db import get_db
            search_all(Spy(get_db()), payload)
            related_content(Spy(get_db()), "kelas", 1)
        self.assertTrue(seen)
        for sql, params in seen:
            self.assertNotIn("zqx", sql)
            self.assertNotIn("canary", sql)
            self.assertNotIn("DROP TABLE", sql.upper())
        matches = [p[0] for _, p in seen if p and isinstance(p[0], str) and "zqx" in p[0]]
        self.assertTrue(matches)
        self.assertTrue(all(re.fullmatch(r'("[^"]+"\*?)( "[^"]+"\*?)*', m) for m in matches), matches)

    def test_kueri_ekstrem_tetap_cepat_dan_terbatas(self):
        r = self.client.get("/cari?q=" + "kata+" * 200)
        self.assertEqual(r.status_code, 200)

    def test_pencarian_tidak_membuka_koneksi_jaringan(self):
        """Mesin pencarian lokal: tetap bekerja di jaringan tertutup/tanpa internet."""
        def no_network(*a, **k):
            raise AssertionError("pencarian tidak boleh memakai jaringan")
        with mock.patch.object(socket.socket, "connect", no_network), mock.patch("socket.create_connection", no_network), \
                mock.patch("socket.getaddrinfo", no_network):
            html = self.html("/cari?q=python")
        self.assertIn("2 hasil untuk", html)


class MatchingTest(FtsCase):
    def test_per_kata_dengan_awalan_pada_kata_terakhir(self):
        self.course(1, title="Dasar Pemrograman Python")
        self.assertEqual(self.search("pyth")["kelas"][0], 1)             # awalan
        self.assertEqual(self.search("pemrograman pyth")["kelas"][0], 1)
        self.assertEqual(self.search("pemrog python")["kelas"][0], 0)    # kata bukan-terakhir harus utuh
        self.assertEqual(self.search("thon")["kelas"][0], 0)             # bukan pencarian substring

    def test_semua_kata_harus_ada_di_judul_atau_isi(self):
        self.course(1, title="Python", desc="untuk analisis data")
        self.course(2, title="Python", desc="untuk web")
        self.assertEqual(self.search("python data")["kelas"][0], 1)
        self.assertEqual(self.search("python data web")["kelas"][0], 0)

    def test_huruf_besar_kecil_dan_aksen_diabaikan(self):
        self.course(1, title="Kafe Café Menu")
        self.assertEqual(self.search("CAFE")["kelas"][0], 1)
        self.assertEqual(self.search("café")["kelas"][0], 1)

    def test_tanda_baca_diabaikan_tetapi_angka_utuh(self):
        self.course(1, title="Diskon 100% Hemat")
        self.course(2, title="Diskon 1000 Hemat")
        self.assertEqual(self.search("100%")["kelas"][1], [self.search("100%")["kelas"][1][0]])
        self.assertEqual(self.search("100%")["kelas"][0], 1)

    def test_judul_dan_isi_dicari_kata_di_isi_saja_cukup(self):
        self.thread(1, title="Tanya biasa", body="Kenapa galat nebulosa muncul?")
        self.assertEqual(self.search("nebulosa")["topik"][0], 1)

    def test_judul_lebih_diutamakan_daripada_isi(self):
        self.course(1, title="Lain", desc="membahas nebula " * 3)
        self.course(2, title="Nebula Lanjut", desc="x")
        self.assertEqual(self.search("nebula")["kelas"][1], ["/elearning/kelas/2", "/elearning/kelas/1"])

    def test_hasil_dikelompokkan_per_aplikasi_dan_membawa_jenis(self):
        for build in (self.course, self.product, self.tutorial, self.article, self.thread):
            build(1, **{{"course": "title", "product": "name"}.get(build.__name__, "title"): "Bintang Terang"})
        with self.app.test_request_context():
            from app.db import get_db
            groups = search_all(get_db(), "bintang")
        self.assertEqual([(g["key"], g["app"]["key"], g["total"]) for g in groups],
                         [("kelas", "elearning", 1), ("produk", "ecommerce", 1), ("tutorial", "etutorial", 1),
                          ("artikel", "portal", 1), ("topik", "forum", 1)])

    def test_halaman_menampilkan_jenis_dan_aplikasi_tiap_kelompok(self):
        self.course(1, title="Bintang Terang")
        self.thread(1, title="Bintang Terang")
        html = self.html("/cari?q=bintang")
        for key, label, app in (("kelas", "Kelas", "E-Learning"), ("topik", "Topik", "Forum")):
            section = html.split(f'data-search-group="{key}"')[1].split("</section>")[0]
            self.assertIn(f"<span>{label}</span>", section)
            self.assertIn(f">{app}</a>", section)

    def test_jumlah_dan_batas_tetap_benar_pada_data_banyak(self):
        for n in range(1, 31):
            self.course(n, title=f"Kelas Galaksi {n}")
        total, urls = self.search("galaksi")["kelas"]
        self.assertEqual((total, len(urls)), (30, 5))
        total, urls = self.search("galaksi", kind="kelas")["kelas"]
        self.assertEqual((total, len(urls)), (30, 20))


class HighlightTest(unittest.TestCase):
    def test_kata_awalan_disorot_sampai_akhir_kata(self):
        from app.search import highlight_parts
        self.assertEqual(highlight_parts("Belajar Python dasar", query_terms("pyth")),
                         [("Belajar ", False), ("Python", True), (" dasar", False)])

    def test_kata_utuh_tidak_disorot_di_dalam_kata_lain(self):
        from app.search import highlight_parts
        self.assertEqual(highlight_parts("Diskon 100% dan 1000", query_terms("100%")),
                         [("Diskon ", False), ("100", True), ("% dan 1000", False)])

    def test_tanpa_kata_tidak_ada_sorotan(self):
        from app.search import highlight_parts
        self.assertEqual(highlight_parts("apa saja", query_terms("%%")), [("apa saja", False)])


class IndexUsageTest(FtsCase):
    def test_kueri_memakai_indeks_fts_bukan_pindai_tabel(self):
        for n in range(1, 301):
            self.course(n, title=f"Kelas nomor {n}", desc="isi")
        c = self.conn()
        try:
            plan = " ".join(str(r[3]) for r in c.execute(
                "EXPLAIN QUERY PLAN SELECT COUNT(*) FROM search_index s JOIN courses t ON t.id = s.ref_id "
                "WHERE search_index MATCH ? AND s.kind = ? AND t.is_published = 1", ('"nomor"', "kelas")))
        finally:
            c.close()
        self.assertIn("VIRTUAL TABLE INDEX", plan)
        self.assertNotIn("SCAN s", plan.replace("SCAN s VIRTUAL", ""))


# --------------------------------------------------------------------------
class VisibilityTest(FtsCase):
    def test_kelas_belum_terbit_dan_produk_nonaktif_tidak_pernah_muncul_di_hasil_maupun_jumlah(self):
        self.course(1, title="Merah Terbit")
        self.course(2, title="Merah Draf", published=0)
        self.product(1, name="Merah Aktif")
        self.product(2, name="Merah Mati", active=0)
        result = self.search("merah")
        self.assertEqual(result["kelas"], (1, ["/elearning/kelas/1"]))
        self.assertEqual(result["produk"], (1, ["/ecommerce/produk/produk-1"]))
        html = self.html("/cari?q=merah")
        self.assertNotIn("Draf", html)
        self.assertNotIn("Mati", html)

    def test_status_diubah_langsung_di_database_langsung_berlaku(self):
        self.course(1, title="Biru Awal")
        self.assertEqual(self.search("biru")["kelas"][0], 1)
        self.sql("UPDATE courses SET is_published = 0 WHERE id = 1")
        self.assertEqual(self.search("biru")["kelas"][0], 0)
        self.sql("UPDATE courses SET is_published = 1 WHERE id = 1")
        self.assertEqual(self.search("biru")["kelas"][0], 1)

    def test_indeks_basi_atau_diubah_pihak_lain_tidak_membocorkan_konten_terlarang(self):
        """Pertahanan berlapis: setiap kueri menggabungkan ulang ke tabel asli dan memeriksa status terkini."""
        self.course(1, title="Rahasia Draf", published=0)
        self.product(1, name="Rahasia Mati", active=0)
        self.sql("INSERT INTO search_index(rowid, title, body, kind, ref_id) VALUES (1 * 8 + 1, 'Rahasia Draf', '', 'kelas', 1)")
        self.sql("INSERT INTO search_index(rowid, title, body, kind, ref_id) VALUES (1 * 8 + 2, 'Rahasia Mati', '', 'produk', 1)")
        self.assertEqual(index_counts_of(self), {"kelas": 1, "produk": 1})        # indeks memang bocor
        for q in ("rahasia", "draf", "mati"):
            self.assertEqual(sum(t for t, _ in self.search(q).values()), 0, q)
        self.assertNotIn("Rahasia", self.html("/cari?q=rahasia"))

    def test_hasil_sama_untuk_tamu_dan_member(self):
        self.course(1, title="Sama Untuk Semua")
        self.course(2, title="Sama Draf", published=0)
        self.thread(1, title="Sama Topik")
        guest = self.html("/cari?q=sama")
        self.login()
        member = self.html("/cari?q=sama")
        pick = lambda h: re.findall(r'<a href="([^"]+)" class="card-link', h)      # noqa: E731
        self.assertEqual(pick(guest), pick(member))
        self.assertEqual(len(pick(member)), 2)

    def test_data_akun_tidak_dapat_dicari(self):
        self.thread(1)
        self.login()
        for q in ("rina@dke.test", "Rina", "Putri", "dke test"):
            with self.subTest(q=q):
                self.assertEqual(sum(t for t, _ in self.search(q).values()), 0)
                self.assertNotIn("data-search-result", self.html("/cari?q=" + q.replace(" ", "+")))

    def test_pencarian_tidak_mengubah_data(self):
        self.course(1, title="Hanya Baca")
        before = (self.index_rows(), self.rows("SELECT * FROM courses"))
        self.html("/cari?q=hanya")
        self.assertEqual((self.index_rows(), self.rows("SELECT * FROM courses")), before)


class FallbackTest(FtsCase):
    """Database yang belum dimigrasi (atau SQLite tanpa FTS5): pencarian tetap jalan lewat LIKE, bukan galat 500."""

    def setUp(self):
        super().setUp()
        self.course(1, title="Cadangan Python")
        self.product(1, name="Produk Cadangan")
        self.course(2, title="Cadangan Draf", published=0)
        # Meniru database versi 3: tidak ada tabel indeks dan tidak ada trigger penjaganya.
        c = sqlite3.connect(self.db_path)
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'trg_search_%'").fetchall():
            c.execute(f"DROP TRIGGER {name}")
        c.execute("DROP TABLE search_index")
        c.commit()
        c.close()

    def test_pencarian_memakai_like_dan_tetap_menghormati_visibilitas(self):
        with self.app.test_request_context():
            from app.db import get_db
            self.assertFalse(fts_available(get_db()))
        html = self.html("/cari?q=cadangan")
        self.assertIn("2 hasil untuk", html)
        self.assertNotIn("Draf", html)

    def test_konten_terkait_kosong_dan_halaman_detail_tetap_terbuka(self):
        self.assertEqual(self.related("kelas", 1), [])
        html = self.html("/elearning/kelas/1")
        self.assertNotIn("data-related-content", html)

    def test_perubahan_data_tanpa_indeks_tidak_gagal(self):
        self.sql("UPDATE courses SET title = 'Baru' WHERE id = 1")      # tanpa trigger/indeks: penulisan tetap aman
        self.assertEqual(self.html("/cari?q=baru").count("data-search-result"), 1)


# --------------------------------------------------------------------------
class KeywordsTest(unittest.TestCase):
    def test_kata_kunci_dari_judul_dan_kategori_tanpa_kata_umum(self):
        self.assertEqual(keywords_for("Cara Belajar Python untuk Pemula", "Pemrograman"),
                         ["belajar", "python", "pemula", "pemrograman"])

    def test_angka_dan_kata_pendek_dibuang_dan_aksen_dilipat(self):
        self.assertEqual(keywords_for("Di 2026 ke AI: Café Menu", ""), ["cafe", "menu"])

    def test_dibatasi_jumlah_dan_unik(self):
        out = keywords_for(" ".join(f"kata{n}" for n in range(20)) + " kata0", "")
        self.assertEqual(len(out), MAX_TERMS)
        self.assertEqual(len(set(out)), len(out))


class RelatedContentTest(FtsCase):
    def setUp(self):
        super().setUp()
        self.course(1, title="Belajar Flask Dasar", desc="Kelas web", cat=1)
        self.tutorial(1, title="Membuat Aplikasi Flask", summary="Langkah awal Flask", cat=2)
        self.article(1, title="Flask untuk Pemula", excerpt="Mengenal framework Flask", cat=3)
        self.thread(1, title="Tanya Flask galat", body="Kenapa Flask galat?", cat=4)
        self.product(1, name="Kursus Flask Lengkap", desc="Paket Flask", cat=5)

    def keys(self, items):
        return [(i["kind"], i["url"]) for i in items]

    def test_menghubungkan_konten_lintas_aplikasi_berdasarkan_kata_kunci(self):
        items = self.related("tutorial", 1)
        self.assertEqual({i["kind"] for i in items}, {"kelas", "produk", "artikel", "topik"})
        self.assertEqual({i["app"]["key"] for i in items}, {"elearning", "ecommerce", "portal", "forum"})
        for item in items:
            self.assertIn("flask", item["reason"].lower())
            self.assertTrue(item["title"] and item["url"].startswith("/"))
            self.assertIn(item["label"], {k["label"] for k in KINDS})

    def test_konten_itu_sendiri_tidak_ikut(self):
        for kind, rid in (("kelas", 1), ("tutorial", 1), ("artikel", 1), ("topik", 1)):
            urls = [i["url"] for i in self.related(kind, rid)]
            self_urls = {"kelas": "/elearning/kelas/1", "tutorial": "/etutorial/tutorial/tutorial-1",
                         "artikel": "/portal/artikel/artikel-1", "topik": "/forum/thread/1"}
            self.assertNotIn(self_urls[kind], urls, kind)

    def test_urutan_jumlah_kata_kunci_sama_terbanyak_dulu(self):
        self.course(2, title="Aplikasi Flask Lanjut", desc="x", cat=1)         # 2 kata sama dengan "Membuat Aplikasi Flask"
        items = self.related("tutorial", 1)
        self.assertEqual(items[0]["url"], "/elearning/kelas/2")

    def test_maksimum_dua_per_jenis_dan_enam_total(self):
        for n in range(10, 20):
            self.course(n, title=f"Flask Seri {n}", desc="x")
            self.thread(n, title=f"Flask Diskusi {n}", body="x")
            self.article(n, title=f"Flask Berita {n}", excerpt="x")
        items = self.related("tutorial", 1)
        counts = {}
        for i in items:
            counts[i["kind"]] = counts.get(i["kind"], 0) + 1
        self.assertLessEqual(len(items), RELATED_LIMIT)
        self.assertTrue(all(c <= RELATED_PER_KIND for c in counts.values()), counts)
        self.assertGreaterEqual(len(counts), 3)                                 # beragam, bukan satu aplikasi saja

    def test_kategori_sama_melengkapi_bila_kata_kunci_tidak_cukup(self):
        self.tutorial(2, title="Teknik Rahasia Lain", summary="x", cat=2)     # kategori sama (Python), tanpa kata sama
        reasons = {i["url"]: i["reason"] for i in self.related("tutorial", 1)}
        self.assertIn("Kategori sama: Python", reasons["/etutorial/tutorial/tutorial-2"])

    def test_kata_umum_saja_tidak_membuat_dua_konten_terkait(self):
        c = self.conn()
        try:
            c.execute("DELETE FROM courses")
            c.execute("DELETE FROM tutorials")
            c.execute("DELETE FROM articles")
            c.execute("DELETE FROM threads")
            c.execute("DELETE FROM products")
            c.commit()
        finally:
            c.close()
        self.thread(1, title="Cara untuk dan yang", body="x")
        self.article(1, title="Tentang dan untuk cara", excerpt="x")
        self.assertEqual(self.related("topik", 1), [])

    def test_kelas_belum_terbit_dan_produk_nonaktif_tidak_pernah_menjadi_konten_terkait(self):
        self.course(2, title="Flask Dasar Draf", published=0)
        self.product(2, name="Flask Mati", active=0)
        self.sql("INSERT INTO search_index(rowid, title, body, kind, ref_id) VALUES (2*8+1, 'Flask Dasar Draf', 'flask', 'kelas', 2)")   # indeks bocor
        for kind, rid in (("tutorial", 1), ("kelas", 1), ("artikel", 1), ("topik", 1)):
            urls = [i["url"] for i in self.related(kind, rid)]
            self.assertNotIn("/elearning/kelas/2", urls, kind)
            self.assertNotIn("/ecommerce/produk/produk-2", urls, kind)

    def test_jenis_tak_dikenal_atau_id_tak_ada_menghasilkan_daftar_kosong(self):
        self.assertEqual(self.related("hantu", 1), [])
        self.assertEqual(self.related("kelas", 999), [])

    def test_judul_dari_database_di_escape_di_halaman(self):
        self.thread(2, title='Flask <script>alert("x")</script> dasar', body="x")
        html = self.html("/etutorial/tutorial/tutorial-1")
        self.assertNotIn('<script>alert("x")</script>', html)
        self.assertIn("&lt;script&gt;", html)

    def test_bagian_tampil_di_halaman_kelas_tutorial_artikel_dan_topik(self):
        pages = {"/elearning/kelas/1": "Belajar Flask Dasar", "/etutorial/tutorial/tutorial-1": "Membuat Aplikasi Flask",
                 "/portal/artikel/artikel-1": "Flask untuk Pemula", "/forum/thread/1": "Tanya Flask galat"}
        for path, own_title in pages.items():
            with self.subTest(path=path):
                html = self.html(path)
                self.assertIn('<h2 id="related-heading" class="text-lg font-semibold">Konten terkait</h2>', html)
                section = html.split("data-related-content")[1].split("</section>")[0]
                self.assertGreaterEqual(section.count("data-related-item"), 2)
                self.assertNotIn(f">{own_title}</a>", section)
                self.assertIn("badge--accent", section)                            # nama aplikasi
                self.assertRegex(section, r"Kata kunci sama: ")

    def test_kartu_menampilkan_jenis_dan_aplikasi(self):
        html = self.html("/etutorial/tutorial/tutorial-1")
        section = html.split("data-related-content")[1].split("</section>")[0]
        self.assertRegex(section, re.compile(r'data-kind="produk".*?E-Commerce.*?Produk', re.DOTALL))
        self.assertRegex(section, re.compile(r'data-kind="topik".*?Forum.*?Topik', re.DOTALL))

    def test_bagian_disembunyikan_bila_tidak_ada_yang_terkait(self):
        c = self.conn()
        try:
            c.execute("DELETE FROM courses WHERE id != 1")
            c.execute("DELETE FROM tutorials")
            c.execute("DELETE FROM articles")
            c.execute("DELETE FROM threads")
            c.execute("DELETE FROM products")
            c.commit()
        finally:
            c.close()
        html = self.html("/elearning/kelas/1")
        self.assertNotIn("data-related-content", html)
        self.assertNotIn("Konten terkait", html)

    def test_halaman_artikel_tetap_memuat_artikel_terkait_lama(self):
        self.article(2, title="Berita lain", excerpt="x", cat=3)
        self.assertIn("Konten terkait", self.html("/portal/artikel/artikel-1"))

    def test_tautan_konten_terkait_bisa_dibuka(self):
        for item in self.related("tutorial", 1):
            with self.subTest(url=item["url"]):
                self.assertEqual(self.client.get(item["url"]).status_code, 200)

    def test_menambah_views_artikel_tidak_mengubah_hasil_terkait(self):
        before = self.keys(self.related("tutorial", 1))
        self.html("/portal/artikel/artikel-1")
        self.assertEqual(self.keys(self.related("tutorial", 1)), before)

    def test_galat_database_pada_konten_terkait_tidak_menjatuhkan_halaman(self):
        with mock.patch("app.search.related_content", side_effect=sqlite3.OperationalError("boom")):
            html = self.html("/elearning/kelas/1")
        self.assertNotIn("data-related-content", html)
        self.assertIn("Belajar Flask Dasar", html)


class HeaderAndTabTest(FtsCase):
    def test_jalur_pencarian_dari_ikon_header_dan_tab_cari(self):
        html = self.html("/")
        self.assertRegex(html, r'<a href="/cari" class="[^"]*dke-show-mobile[^"]*" aria-label="Cari"')      # ikon di header
        nav = re.search(r'<nav[^>]*aria-label="Navigasi bawah".*?</nav>', html, re.DOTALL).group(0)
        self.assertIn('href="/cari"', nav)                                                                   # tab Cari
        self.assertIn("Cari", nav)
        self.assertIn('role="search"', html)                                                                 # kolom di header desktop
        self.assertIn('action="/cari"', html)


if __name__ == "__main__":
    unittest.main()

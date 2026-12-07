"""Tes Editor Konten: akses login, sanitasi XSS, draf, terbit, pratinjau, unggah gambar, CSP.

Jalankan:  python -m unittest tests.test_editor
"""
import os
import re
import shutil
import sqlite3
import struct
import tempfile
import unittest
import zlib
from io import BytesIO

from werkzeug.security import generate_password_hash

from app import create_app
from app.editor import media
from app.editor.sanitizer import ContentTooLarge, render_safe, sanitize_html, to_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PW = "Passw0rd!x"
NAME = "a" * 32


def png_bytes(w=3, h=2):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


XSS_PAYLOADS = [
    "<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "<svg onload=alert(1)>", "<iframe src=//evil></iframe>",
    '<a href="javascript:alert(1)">x</a>', '<a href=" jav&#x09;ascript:alert(1)">x</a>', '<a href="data:text/html,<script>1</script>">x</a>',
    '<p onclick="alert(1)">x</p>', '<p style="background:url(javascript:alert(1))">x</p>', "<object data=x></object>",
    "<style>*{display:none}</style>", '<form action=//evil><input name=x></form>', "<math><mi xlink:href=javascript:alert(1)>x",
    '<img src="/konten/media/../../etc/passwd">', '<img src="https://evil.test/p.png">', '<img src="data:image/png;base64,AAAA">',
    "<b><script>alert(1)</script></b>", "<<script>script>alert(1)<</script>/script>", '<a href="//evil.test">x</a>',
    '<span class="ce-font-serif" onmouseover="alert(1)">x</span>', "<base href=//evil>", "<meta http-equiv=refresh content=0;url=//evil>",
    '<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>', "<video src=x onerror=alert(1)>", "<button onclick=alert(1)>x</button>",
]
DANGEROUS = re.compile(r"<script|<iframe|<svg|<object|<style|<form|<input|<math|<base|<meta|<video|<button|javascript:|vbscript:|data:|"
                       r"\son\w+\s*=|\sstyle\s*=|srcdoc|https?://evil", re.I)


class SanitizerTests(unittest.TestCase):
    def test_payload_xss_dinetralkan_dan_idempoten(self):
        for payload in XSS_PAYLOADS:
            out = sanitize_html(payload)
            self.assertIsNone(DANGEROUS.search(out), (payload, out))
            self.assertEqual(sanitize_html(out), out, payload)

    def test_teks_yang_di_escape_tetap_teks(self):
        self.assertEqual(sanitize_html("<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>"),
                         "<p>&lt;script&gt;alert(1)&lt;/script&gt;</p>")

    def test_format_dasar_dipertahankan(self):
        out = sanitize_html("<h1>J</h1><p>a <b>b</b> <i>i</i> <u>u</u></p><ul><li>x</li></ul><ol><li>y</li></ol>")
        self.assertEqual(out, "<h2>J</h2><p>a <strong>b</strong> <em>i</em> <u>u</u></p><ul><li>x</li></ul><ol><li>y</li></ol>")

    def test_font_ukuran_perataan_lewat_kelas_daftar_putih(self):
        out = sanitize_html('<p style="text-align:center"><span class="ce-font-serif ce-size-lg evil">x</span></p>')
        self.assertEqual(out, '<p class="ce-align-center"><span class="ce-font-serif ce-size-lg">x</span></p>')
        self.assertNotIn("evil", sanitize_html('<span class="evil ce-size-huge">x</span>'))
        self.assertNotIn("font-size", sanitize_html('<span style="font-size:99px">x</span>'))

    def test_style_selain_text_align_dibuang(self):
        out = sanitize_html('<p style="text-align:right;position:fixed;top:0">x</p>')
        self.assertEqual(out, '<p class="ce-align-right">x</p>')

    def test_tautan_aman(self):
        self.assertIn('href="https://ok.test/a?b=1&amp;c=2"', sanitize_html('<a href="https://ok.test/a?b=1&c=2">x</a>'))
        self.assertIn('rel="noopener noreferrer nofollow"', sanitize_html('<a href="https://ok.test">x</a>'))
        self.assertIn('href="/portal/"', sanitize_html('<a href="/portal/">x</a>'))
        self.assertNotIn("href", sanitize_html('<a href="//evil.test">x</a>'))

    def test_gambar_hanya_dari_penyimpanan_sendiri(self):
        ok = f'<img src="/konten/media/{NAME}.png" alt="foto">'
        self.assertIn(f"/konten/media/{NAME}.png", sanitize_html(ok))
        self.assertNotIn("<img", sanitize_html('<img src="https://x.test/a.png">'))
        self.assertNotIn("<img", sanitize_html(f'<img src="/konten/media/{NAME}.svg">'))
        self.assertNotIn("<img", sanitize_html(ok, image_ok=lambda name: False))   # tidak ada di media_files
        self.assertIn("<img", sanitize_html(ok, image_ok=lambda name: True))

    def test_alt_di_escape(self):
        out = sanitize_html(f'<img src="/konten/media/{NAME}.png" alt=\'"><script>x</script>\'>')
        self.assertNotIn("<script", out)

    def test_struktur_diperbaiki(self):
        self.assertEqual(sanitize_html("teks langsung"), "<p>teks langsung</p>")
        self.assertEqual(sanitize_html("<p>a<p>b"), "<p>a</p><p>b</p>")
        self.assertEqual(sanitize_html("<ul><li>a<li>b</ul>"), "<ul><li>a</li><li>b</li></ul>")
        self.assertEqual(sanitize_html("<p></p><p><br></p>"), "")

    def test_batas_ukuran_dan_kedalaman(self):
        with self.assertRaises(ContentTooLarge):
            sanitize_html("x" * 700_000)
        deep = "<blockquote>" * 200 + "x" + "</blockquote>" * 200
        self.assertIn("x", sanitize_html(deep))
        self.assertLessEqual(sanitize_html(deep).count("<blockquote>"), 15)

    def test_render_safe_dan_to_text(self):
        self.assertEqual(str(render_safe("<p>a</p><script>x</script>")), "<p>a</p>")
        self.assertEqual(to_text("<h2>Judul</h2><p>isi <b>penting</b></p>"), "Judul isi penting")
        self.assertTrue(to_text("<p>" + "kata " * 100 + "</p>", 50).endswith("…"))


class EditorBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "t.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as f:
            conn.executescript(f.read())
        pw = generate_password_hash(PW)
        conn.executemany(
            "INSERT INTO users (id, full_name, email, password_hash, role, can_edit_content) VALUES (?, ?, ?, ?, ?, ?)",
            [(1, "Penulis Satu", "p1@x.test", pw, "member", 1), (2, "Penulis Dua", "p2@x.test", pw, "member", 1),
             (3, "Member Biasa", "biasa@x.test", pw, "member", 0), (4, "Admin", "admin@x.test", pw, "admin", 0)])
        conn.executemany(
            "INSERT INTO creator_permissions (user_id, module_key) VALUES (?, ?)",
            ((user_id, module_key) for user_id in (1, 2)
             for module_key in ("ecommerce", "elearning", "etutorial", "portal", "forum")),
        )
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test",
                               "UPLOAD_FOLDER": os.path.join(self.tmp, "uploads")})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def client(self, email=None):
        cl = self.app.test_client()
        if email:
            page = cl.get("/infosys/login").get_data(as_text=True)
            resp = cl.post("/infosys/login", data={"email": email, "password": PW, "csrf_token": self.token(page)})
            self.assertEqual(resp.status_code, 302, "login gagal")
        return cl

    @staticmethod
    def token(html):
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def csrf(self, cl):
        return self.token(cl.get("/konten/baru").get_data(as_text=True))

    def db(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def create(self, cl, title="Judul Uji", module="portal", body="<p>Isi</p>", action="save"):
        resp = cl.post("/konten/baru", data={"csrf_token": self.csrf(cl), "title": title, "module_key": module,
                                              "body_html": body, "action": action})
        self.assertEqual(resp.status_code, 302, resp.get_data(as_text=True)[:400])
        return resp

    def upload(self, cl, data, name="a.png", token=None, headers=None):
        hdr = {"X-CSRF-Token": token if token is not None else self.csrf(cl)}
        hdr.update(headers or {})
        return cl.post("/konten/api/unggah", data={"file": (BytesIO(data), name)}, headers=hdr,
                       content_type="multipart/form-data")

    def approve_content(self, doc_id, action="approve", reason=""):
        admin = self.client("admin@x.test")
        path = "/konten/admin"
        token = self.token(admin.get(path).get_data(as_text=True))
        return admin.post(
            f"/konten/admin/{doc_id}/review",
            data={"csrf_token": token, "action": action, "rejection_reason": reason},
        )

    def submit_and_approve(self, cl, **values):
        response = self.create(cl, action="publish", **values)
        doc_id = self.db().execute("SELECT id FROM content_documents ORDER BY id DESC LIMIT 1").fetchone()["id"]
        return response, doc_id


class PermissionTests(EditorBase):
    def test_guest_diarahkan_ke_login(self):
        cl = self.client()
        for path in ("/konten/baru", "/konten/saya", "/konten/1/sunting"):
            resp = cl.get(path)
            self.assertEqual(resp.status_code, 302, path)
            self.assertIn("/infosys/login", resp.headers["Location"])

    def test_semua_member_login_otomatis_mendapat_akses_editor(self):
        cl = self.client("biasa@x.test")
        for path in ("/konten/baru", "/konten/saya"):
            self.assertEqual(cl.get(path).status_code, 200, path)
        new_page = cl.get("/konten/baru").get_data(as_text=True)
        for module in ("ecommerce", "elearning", "etutorial", "portal", "forum"):
            self.assertIn(f'value="{module}"', new_page)
        self.assertIn("Konten Saya", cl.get("/infosys/").get_data(as_text=True))

    def test_member_tanpa_izin_dan_admin_boleh_membuka_editor(self):
        for email in ("biasa@x.test", "admin@x.test"):
            self.assertEqual(self.client(email).get("/konten/baru").status_code, 200, email)
        self.assertEqual(self.client("biasa@x.test").get("/ecommerce/kreator/produk").status_code, 200)

    def test_tautan_konten_tampil_untuk_semua_member_login(self):
        self.assertIn("Konten Saya", self.client("biasa@x.test").get("/infosys/").get_data(as_text=True))

    def test_konten_orang_lain_tidak_bisa_dibuka(self):
        self.create(self.client("p1@x.test"))
        other = self.client("p2@x.test")
        for path in ("/konten/1/sunting", "/konten/1/pratinjau", "/konten/1/hapus"):
            self.assertEqual(other.get(path).status_code, 404, path)
        token = self.csrf(other)
        self.assertEqual(other.post("/konten/1/sunting", data={"csrf_token": token, "title": "x", "module_key": "portal",
                                                               "body_html": "<p>x</p>"}).status_code, 404)
        self.assertEqual(other.post("/konten/1/hapus", data={"csrf_token": token}).status_code, 404)
        self.assertEqual(self.client("admin@x.test").get("/konten/1/sunting").status_code, 200)   # admin boleh

    def test_404_tidak_membocorkan_judul_di_breadcrumb(self):
        self.create(self.client("p1@x.test"), title="Rahasia Draf Satu")
        html = self.client("p2@x.test").get("/konten/1/sunting").get_data(as_text=True)
        self.assertNotIn("Rahasia Draf Satu", html)

    def test_akses_editor_tidak_lagi_dikelola_dari_halaman_akun(self):
        admin = self.client("admin@x.test")
        page = admin.get("/infosys/admin?tab=akun").get_data(as_text=True)
        self.assertNotIn("Beri akses", page)
        self.assertIn("Editor Konten: semua aplikasi", page)
        self.assertEqual(admin.post("/infosys/admin/akun/3/izin-editor", data={
            "csrf_token": self.token(page), "module_key": "portal", "izin": "beri",
        }).status_code, 404)
        self.assertEqual(self.client("biasa@x.test").get("/konten/baru").status_code, 200)

    def test_member_login_dapat_membuka_cms_lima_aplikasi(self):
        member = self.client("biasa@x.test")
        for path in (
            "/ecommerce/kreator/produk", "/elearning/kreator/kelas",
            "/etutorial/kreator/tutorial", "/portal/kreator/artikel",
        ):
            self.assertEqual(member.get(path).status_code, 200, path)


class DraftFlowTests(EditorBase):
    def test_terbitkan_langsung_tanpa_tinjauan_admin(self):
        creator = self.client("biasa@x.test")
        self.create(creator, title="Konten Diajukan", action="publish")
        self.assertEqual(self.db().execute(
            "SELECT publication_status FROM content_documents WHERE id = 1").fetchone()[0], "approved")
        self.assertEqual(creator.get("/konten/baca/konten-diajukan-1").status_code, 200)

    def test_member_tanpa_izin_dapat_menerbitkan_langsung_di_lima_aplikasi(self):
        member = self.client("biasa@x.test")
        for module in ("ecommerce", "elearning", "etutorial", "portal", "forum"):
            title = f"Terbit {module}"
            self.create(member, title=title, module=module, action="publish")
        rows = self.db().execute(
            "SELECT module_key, publication_status, status, slug FROM content_documents ORDER BY id"
        ).fetchall()
        self.assertEqual(len(rows), 5)
        for module, row in zip(("ecommerce", "elearning", "etutorial", "portal", "forum"), rows):
            self.assertEqual((row["module_key"], row["publication_status"], row["status"]),
                             (module, "approved", "published"))
            self.assertIsNotNone(row["slug"])
            self.assertEqual(self.client().get(f"/konten/baca/{row['slug']}").status_code, 200)
        actions = [row[0] for row in self.db().execute(
            "SELECT action FROM activity_logs WHERE user_id = 3"
        )]
        self.assertEqual(actions.count("content_publish"), 5)

    def test_buat_draf_simpan_buka_dan_ubah(self):
        cl = self.client("p1@x.test")
        resp = self.create(cl, body="<p>Satu</p>")
        self.assertEqual(resp.headers["Location"], "/konten/1/sunting")
        page = cl.get("/konten/1/sunting").get_data(as_text=True)
        self.assertIn("Judul Uji", page)
        self.assertIn("&lt;p&gt;Satu&lt;/p&gt;", page)          # isi draf kembali ke editor
        self.assertIn("Draf", page)
        # ubah tanpa menyentuh kode
        loaded = re.search(r'name="loaded_at" value="([^"]*)"', page).group(1)
        resp = cl.post("/konten/1/sunting", data={"csrf_token": self.token(page), "loaded_at": loaded, "title": "Judul Baru",
                                                  "module_key": "forum", "body_html": "<p>Dua</p>", "action": "save"})
        self.assertEqual(resp.status_code, 302)
        row = self.db().execute("SELECT * FROM content_documents WHERE id = 1").fetchone()
        self.assertEqual((row["title"], row["module_key"], row["body_html"], row["status"]),
                         ("Judul Baru", "forum", "<p>Dua</p>", "draft"))
        self.assertIsNone(row["slug"])

    def test_draf_tidak_tampil_publik(self):
        self.create(self.client("p1@x.test"))
        guest = self.client()
        self.assertNotIn("Judul Uji", guest.get("/konten/").get_data(as_text=True))
        self.assertEqual(guest.get("/konten/baca/judul-uji-1").status_code, 404)

    def test_terbit_tampil_publik_dengan_format(self):
        cl = self.client("p1@x.test")
        body = ('<h2>Bagian</h2><p class="ce-align-center"><span class="ce-font-serif ce-size-lg">Besar</span> '
                '<strong>tebal</strong></p><ul><li>satu</li></ul>')
        self.submit_and_approve(cl, title="Panduan Flask", body=body)
        html = self.client().get("/konten/baca/panduan-flask-1").get_data(as_text=True)
        for fragment in ('<h2>Bagian</h2>', 'class="ce-align-center"', 'class="ce-font-serif ce-size-lg"',
                         "<strong>tebal</strong>", "<ul><li>satu</li></ul>", "Panduan Flask"):
            self.assertIn(fragment, html)
        self.assertIn("Panduan Flask", self.client().get("/konten/").get_data(as_text=True))
        self.assertIn("Panduan Flask", self.client().get("/konten/?aplikasi=portal").get_data(as_text=True))
        self.assertNotIn("Panduan Flask", self.client().get("/konten/?aplikasi=forum").get_data(as_text=True))

    def test_konten_dimoderasi_tidak_tampil_publik_dan_pemilik_tidak_bisa_menerbitkan_ulang(self):
        creator = self.client("p1@x.test")
        self.create(creator, title="Konten Dimoderasi", action="publish")
        db = self.db()
        db.execute(
            "UPDATE content_documents SET moderation_status = 'hidden', moderation_reason = ? WHERE id = 1",
            ("Alasan uji",),
        )
        db.commit()

        guest = self.client()
        self.assertNotIn("Konten Dimoderasi", guest.get("/konten/").get_data(as_text=True))
        self.assertEqual(guest.get("/konten/baca/konten-dimoderasi-1").status_code, 404)

        mine = creator.get("/konten/saya").get_data(as_text=True)
        self.assertIn("Konten Dimoderasi", mine)
        self.assertIn("Alasan uji", mine)
        page = creator.get("/konten/1/sunting").get_data(as_text=True)
        self.assertIn("Disembunyikan admin", page)
        self.assertNotIn(">Terbitkan</button>", page)
        loaded = re.search(r'name="loaded_at" value="([^"]*)"', page).group(1)
        response = creator.post(
            "/konten/1/sunting",
            data={"csrf_token": self.token(page), "loaded_at": loaded, "title": "Konten Dimoderasi",
                  "module_key": "portal", "body_html": "<p>Isi</p>", "action": "publish"},
        )
        self.assertEqual(response.status_code, 403)

    def test_terbit_butuh_isi(self):
        cl = self.client("p1@x.test")
        resp = cl.post("/konten/baru", data={"csrf_token": self.csrf(cl), "title": "Kosong", "module_key": "portal",
                                             "body_html": "<p><br></p>", "action": "submit"})
        self.assertEqual(resp.status_code, 400)
        self.assertIn("masih kosong", resp.get_data(as_text=True))
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM content_documents").fetchone()[0], 0)

    def test_validasi_dan_isi_tidak_hilang_saat_galat(self):
        cl = self.client("p1@x.test")
        resp = cl.post("/konten/baru", data={"csrf_token": self.csrf(cl), "title": "", "module_key": "tidak-ada",
                                             "body_html": "<p>Jangan hilang</p>", "action": "save"})
        self.assertEqual(resp.status_code, 400)
        html = resp.get_data(as_text=True)
        self.assertIn("Judul belum diisi", html)
        self.assertIn("Pilih aplikasi tujuan", html)
        self.assertIn("Jangan hilang", html)
        long_title = cl.post("/konten/baru", data={"csrf_token": self.csrf(cl), "title": "x" * 151, "module_key": "portal",
                                                   "body_html": "<p>a</p>"})
        self.assertEqual(long_title.status_code, 400)

    def test_perubahan_konten_terbit_tayang_langsung(self):
        cl = self.client("p1@x.test")
        self.submit_and_approve(cl, title="Terbit", body="<p>Lama</p>")
        page = cl.get("/konten/1/sunting").get_data(as_text=True)
        self.assertIn("Kembalikan ke draf", page)
        loaded = re.search(r'name="loaded_at" value="([^"]*)"', page).group(1)
        cl.post("/konten/1/sunting", data={"csrf_token": self.token(page), "loaded_at": loaded, "title": "Terbit",
                                           "module_key": "portal", "body_html": "<p>Baru</p>", "action": "publish"})
        self.assertEqual(self.db().execute(
            "SELECT publication_status FROM content_documents WHERE id = 1").fetchone()[0], "approved")
        self.assertIn("Baru", self.client().get("/konten/baca/terbit-1").get_data(as_text=True))
        page = cl.get("/konten/1/sunting").get_data(as_text=True)
        cl.post("/konten/1/tarik", data={"csrf_token": self.token(page)})
        self.assertEqual(self.client().get("/konten/baca/terbit-1").status_code, 404)

    def test_konflik_edit_di_dua_tab(self):
        cl = self.client("p1@x.test")
        self.create(cl)
        page = cl.get("/konten/1/sunting").get_data(as_text=True)
        resp = cl.post("/konten/1/sunting", data={"csrf_token": self.token(page), "loaded_at": "2000-01-01T00:00:00+00:00",
                                                  "title": "T", "module_key": "portal", "body_html": "<p>x</p>"})
        self.assertEqual(resp.status_code, 409)
        self.assertIn("sudah diubah di tab atau perangkat lain", resp.get_data(as_text=True))

    def test_hapus_dengan_konfirmasi(self):
        cl = self.client("p1@x.test")
        self.create(cl)
        page = cl.get("/konten/1/hapus").get_data(as_text=True)
        self.assertIn("Hapus konten ini?", page)
        cl.post("/konten/1/hapus", data={"csrf_token": self.token(page)})
        self.assertIsNone(self.db().execute("SELECT 1 FROM content_documents").fetchone())

    def test_daftar_konten_saya_dan_filter(self):
        cl = self.client("p1@x.test")
        self.create(cl, title="Draf A")
        self.submit_and_approve(cl, title="Terbit B")
        self.client("p2@x.test")
        page = cl.get("/konten/saya").get_data(as_text=True)
        self.assertIn("Draf A", page)
        self.assertIn("Terbit B", page)
        draft_page = cl.get("/konten/saya?status=draf").get_data(as_text=True)
        approved_page = cl.get("/konten/saya?status=disetujui").get_data(as_text=True)
        self.assertNotRegex(draft_page, r'<td class="ce-cell-title"><a[^>]*>Terbit B</a>')
        self.assertNotRegex(approved_page, r'<td class="ce-cell-title"><a[^>]*>Draf A</a>')
        self.assertNotIn("Draf A", self.client("p2@x.test").get("/konten/saya").get_data(as_text=True))
        self.assertEqual(cl.get("/konten/saya?status=ngawur&aplikasi=ngawur&halaman=abc").status_code, 200)

    def test_xss_di_judul_dan_isi_tidak_lolos_ke_halaman_baca(self):
        cl = self.client("p1@x.test")
        self.create(cl, title='<img src=x onerror=alert(1)>', body='<p>a</p><script>alert(2)</script><img src=x onerror=alert(3)>',
                    action="publish")
        slug = self.db().execute("SELECT slug FROM content_documents").fetchone()["slug"]
        for url in (f"/konten/baca/{slug}", "/konten/", "/konten/saya", "/konten/1/sunting", "/konten/1/pratinjau"):
            html = cl.get(url).get_data(as_text=True)
            self.assertNotIn("<script>alert", html, url)
            self.assertNotIn("<img src=x", html, url)
            self.assertNotIn("<img src=x onerror", html, url)

    def test_isi_database_yang_dirusak_tetap_dibersihkan_saat_tampil(self):
        self.create(self.client("p1@x.test"), action="publish", title="Rusak")
        conn = self.db()
        conn.execute("UPDATE content_documents SET body_html = '<p>ok</p><script>alert(9)</script><img src=x onerror=alert(8)>'")
        conn.commit()
        html = self.client().get("/konten/baca/rusak-1").get_data(as_text=True)
        self.assertIn("<p>ok</p>", html)
        self.assertNotIn("alert(9)", html)
        self.assertNotIn("onerror", html)

    def test_csrf_wajib(self):
        cl = self.client("p1@x.test")
        self.assertEqual(cl.post("/konten/baru", data={"title": "x", "module_key": "portal", "body_html": "<p>x</p>"}).status_code, 400)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM content_documents").fetchone()[0], 0)
        self.create(cl)
        cl.post("/konten/1/hapus", data={"csrf_token": "salah"})
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM content_documents").fetchone()[0], 1)

    def test_aksi_tidak_dikenal_ditolak(self):
        cl = self.client("p1@x.test")
        resp = cl.post("/konten/baru", data={"csrf_token": self.csrf(cl), "title": "x", "module_key": "portal", "action": "hack"})
        self.assertEqual(resp.status_code, 400)

    def test_module_key_harus_salah_satu_lima_aplikasi(self):
        cl = self.client("p1@x.test")
        resp = cl.post("/konten/baru", data={"csrf_token": self.csrf(cl), "title": "x", "module_key": "infosys", "body_html": "<p>x</p>"})
        self.assertEqual(resp.status_code, 400)


class ApiTests(EditorBase):
    def test_pratinjau_menyanitasi(self):
        cl = self.client("p1@x.test")
        resp = cl.post("/konten/api/pratinjau", json={"body_html": "<p onclick=x>a</p><script>b</script>"},
                       headers={"X-CSRF-Token": self.csrf(cl)})
        data = resp.get_json()
        self.assertEqual((resp.status_code, data["ok"], data["html"]), (200, True, "<p>a</p>"))

    def test_pratinjau_tanpa_csrf_izin_atau_json(self):
        cl = self.client("p1@x.test")
        self.assertEqual(cl.post("/konten/api/pratinjau", json={"body_html": "x"}).status_code, 403)
        self.assertEqual(self.client().post("/konten/api/pratinjau", json={}).status_code, 401)
        biasa = self.client("biasa@x.test")
        preview = biasa.post("/konten/api/pratinjau", json={"body_html": "<p>ok</p>"},
                             headers={"X-CSRF-Token": self.csrf(biasa)})
        self.assertEqual(preview.status_code, 200)
        resp = cl.post("/konten/api/pratinjau", data="x", headers={"X-CSRF-Token": self.csrf(cl)})
        self.assertEqual(resp.status_code, 415)

    def test_cross_site_ditolak(self):
        cl = self.client("p1@x.test")
        resp = cl.post("/konten/api/pratinjau", json={"body_html": "x"},
                       headers={"X-CSRF-Token": self.csrf(cl), "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(resp.status_code, 403)


class UploadTests(EditorBase):
    def test_unggah_png_sah_berkas_di_disk_metadata_di_db(self):
        cl = self.client("p1@x.test")
        data = png_bytes(4, 3)
        resp = self.upload(cl, data)
        body = resp.get_json()
        self.assertEqual(resp.status_code, 201, body)
        name = body["name"]
        self.assertRegex(name, r"^[0-9a-f]{32}\.png$")
        self.assertEqual(body["url"], f"/konten/media/{name}")
        with open(os.path.join(self.tmp, "uploads", name), "rb") as f:
            self.assertEqual(f.read(), data)                        # berkas di penyimpanan berkas
        row = self.db().execute("SELECT * FROM media_files").fetchone()
        self.assertEqual((row["owner_id"], row["mime_type"], row["size_bytes"], row["width"], row["height"]),
                         (1, "image/png", len(data), 4, 3))
        self.assertEqual(len(row["sha256"]), 64)
        cols = [c[1] for c in self.db().execute("PRAGMA table_info(media_files)")]
        self.assertFalse(any(c in cols for c in ("data", "blob", "content")))   # bukan blob di SQLite

    def test_gambar_tersaji_dengan_header_aman(self):
        cl = self.client("p1@x.test")
        name = self.upload(cl, png_bytes()).get_json()["name"]
        resp = self.client().get(f"/konten/media/{name}")                      # publik
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.mimetype, "image/png")
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", resp.headers["Content-Security-Policy"])
        self.assertIn("default-src 'none'", resp.headers["Content-Security-Policy"])

    def test_gambar_masuk_ke_konten_terbit(self):
        cl = self.client("p1@x.test")
        name = self.upload(cl, png_bytes()).get_json()["name"]
        self.create(cl, title="Bergambar", body=f'<p><img src="/konten/media/{name}" alt="Contoh"></p>', action="publish")
        html = self.client().get("/konten/baca/bergambar-1").get_data(as_text=True)
        self.assertIn(f'src="/konten/media/{name}"', html)
        self.assertIn('alt="Contoh"', html)
        # gambar yang tidak pernah diunggah dibuang
        self.create(cl, title="Palsu", body=f'<p>x</p><img src="/konten/media/{NAME}.png">', action="publish")
        self.assertNotIn(NAME, self.client().get("/konten/baca/palsu-2").get_data(as_text=True))

    def test_penolakan_format_dan_isi(self):
        cl = self.client("p1@x.test")
        cases = [
            (b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>", "x.svg", 415),
            (b"<svg xmlns='http://www.w3.org/2000/svg' onload='alert(1)'/>", "x.png", 415),
            (b"<?php system($_GET['c']); ?>", "shell.php", 415),
            (b"<html><script>alert(1)</script></html>", "x.png", 415),
            (b"GIF89a", "x.gif", 415),
            (png_bytes(), "x.jpg", 415),                    # ekstensi tidak cocok dengan isi
            (png_bytes(), "x.png.php", 415),
            (png_bytes(), "tanpa-ekstensi", 415),
            (b"", "kosong.png", 400),
        ]
        for data, name, status in cases:
            resp = self.upload(cl, data, name)
            self.assertEqual(resp.status_code, status, (name, resp.get_json()))
            self.assertFalse(resp.get_json()["ok"])
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM media_files").fetchone()[0], 0)
        self.assertEqual(os.listdir(os.path.join(self.tmp, "uploads")) if os.path.isdir(os.path.join(self.tmp, "uploads")) else [], [])

    def test_batas_ukuran(self):
        self.app.config["EDITOR_MAX_IMAGE_BYTES"] = 1000
        cl = self.client("p1@x.test")
        big = png_bytes(2, 2) + b"\x00" * 2000
        self.assertGreater(len(big), 1000)
        resp = self.upload(cl, big)
        self.assertEqual(resp.status_code, 413)
        self.assertIn("melebihi batas", resp.get_json()["error"])
        self.assertEqual(self.upload(cl, png_bytes(2, 2)).status_code, 201)

    def test_batas_dimensi(self):
        cl = self.client("p1@x.test")
        resp = self.upload(cl, png_bytes(20000, 1)[:60] + b"")   # header PNG menyatakan 20000 px
        self.assertIn(resp.status_code, (413, 415))

    def test_kuota_dan_laju(self):
        self.app.config["EDITOR_UPLOADS_PER_10_MIN"] = 2
        cl = self.client("p1@x.test")
        token = self.csrf(cl)
        self.assertEqual(self.upload(cl, png_bytes(), token=token).status_code, 201)
        self.assertEqual(self.upload(cl, png_bytes(), token=token).status_code, 201)
        self.assertEqual(self.upload(cl, png_bytes(), token=token).status_code, 429)
        self.app.config["EDITOR_UPLOADS_PER_10_MIN"] = 99
        self.app.config["EDITOR_USER_QUOTA_BYTES"] = 10
        self.assertEqual(self.upload(cl, png_bytes(), token=token).status_code, 413)

    def test_unggah_butuh_login_dan_csrf(self):
        self.assertEqual(self.upload(self.client(), png_bytes(), token="x").status_code, 401)
        biasa = self.client("biasa@x.test")
        self.assertEqual(self.upload(biasa, png_bytes(), token="x").status_code, 403)
        self.assertEqual(self.upload(biasa, png_bytes()).status_code, 201)
        cl = self.client("p1@x.test")
        self.assertEqual(self.upload(cl, png_bytes(), token="salah").status_code, 403)
        self.assertEqual(self.upload(cl, png_bytes(), token="").status_code, 403)
        self.assertEqual(cl.post("/konten/api/unggah", headers={"X-CSRF-Token": self.csrf(cl)}).status_code, 400)

    def test_nama_asli_tidak_dipakai_di_disk(self):
        cl = self.client("p1@x.test")
        resp = self.upload(cl, png_bytes(), name="../../../etc/passwd<b>.png")
        self.assertEqual(resp.status_code, 201)
        row = self.db().execute("SELECT stored_name, original_name FROM media_files").fetchone()
        self.assertNotIn("/", row["original_name"])
        self.assertNotIn("<", row["original_name"])
        self.assertRegex(row["stored_name"], r"^[0-9a-f]{32}\.png$")

    def test_penyajian_menolak_nama_tidak_sah(self):
        cl = self.client("p1@x.test")
        self.upload(cl, png_bytes())
        for name in ("..%2F..%2Fdke.db", "abc.png", NAME + ".png", "x" * 32 + ".svg"):
            self.assertEqual(cl.get(f"/konten/media/{name}").status_code, 404, name)

    def test_deteksi_jpeg_gif_webp(self):
        jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xc0\x00\x0b\x08\x00\x07\x00\x09\x01\x01\x11\x00\xff\xd9"
        gif = b"GIF89a" + struct.pack("<HH", 5, 6) + b"\x00" * 10
        webp = b"RIFF" + struct.pack("<I", 22) + b"WEBPVP8X" + struct.pack("<I", 10) + b"\x00" * 4 + (4).to_bytes(3, "little") + (5).to_bytes(3, "little")
        self.assertEqual(media.sniff_image(jpg), ("image/jpeg", 9, 7))
        self.assertEqual(media.sniff_image(gif), ("image/gif", 5, 6))
        self.assertEqual(media.sniff_image(webp), ("image/webp", 5, 6))


class CspAndTemplateTests(EditorBase):
    def test_csp_tidak_dilonggarkan_dan_halaman_editor_tanpa_skrip_inline(self):
        cl = self.client("p1@x.test")
        resp = cl.get("/konten/baru")
        csp = resp.headers["Content-Security-Policy"]
        script_src = re.search(r"script-src ([^;]+)", csp).group(1)
        self.assertNotIn("unsafe-inline", script_src)
        self.assertNotIn("unsafe-eval", script_src)
        self.assertIn("connect-src 'self'", csp)
        html = resp.get_data(as_text=True)
        self.assertNotRegex(html, r"\son(click|change|submit|load|error|input)\s*=")
        for tag in re.findall(r"<script\b[^>]*>", html):
            self.assertTrue("src=" in tag or "nonce=" in tag or 'type="application/json"' in tag, tag)
        self.assertIn("js/editor.js", html)
        self.assertIn("css/editor.css", html)

    def test_template_dan_js_editor_tanpa_jalur_html_mentah(self):
        folder = os.path.join(ROOT, "app", "templates", "editor")
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                text = f.read()
            self.assertNotRegex(text, r"\|\s*safe\b", name)
            self.assertNotIn("autoescape false", text, name)
            self.assertNotIn("Markup(", text, name)
        with open(os.path.join(ROOT, "app", "static", "js", "editor.js"), encoding="utf-8") as f:
            code = f.read()
        for banned in ("eval(", "document.write", "insertAdjacentHTML", "outerHTML", "new Function"):
            self.assertNotIn(banned, code)
        self.assertEqual(code.count(".innerHTML ="), 3)   # isi awal, ruang kosong, hasil pratinjau (semua tersanitasi server)

    def test_editor_menyediakan_font_ukuran_dan_kontrol_format(self):
        html = self.client("p1@x.test").get("/konten/baru").get_data(as_text=True)
        for needle in ('data-ce-select="font"', 'data-ce-select="size"', 'data-ce-select="block"', 'data-cmd="bold"',
                       'data-cmd="italic"', 'data-cmd="underline"', 'data-cmd="insertUnorderedList"',
                       'data-cmd="insertOrderedList"', 'data-cmd="justifyCenter"', "data-ce-image", 'accept="image/png,image/jpeg,image/gif,image/webp"',
                       'value="serif"', 'value="mono"', 'value="xxl"', "Pratinjau", "Simpan draf",
                       "Terbitkan"):
            self.assertIn(needle, html, needle)
        self.assertNotIn("Ajukan tinjauan admin", html)

    def test_log_aktivitas_dan_navigasi(self):
        cl = self.client("p1@x.test")
        self.create(cl, action="publish")
        actions = [r[0] for r in self.db().execute("SELECT action FROM activity_logs WHERE user_id = 1")]
        self.assertIn("content_publish", actions)
        self.assertIn("Terbitkan konten", cl.get("/infosys/log").get_data(as_text=True))
        crumbs = cl.get("/konten/1/sunting").get_data(as_text=True)
        self.assertIn("Konten Saya", crumbs)

    def test_galat_api_konten_berbentuk_json(self):
        resp = self.client().get("/konten/api/tidak-ada")
        self.assertEqual(resp.status_code, 404)
        self.assertTrue(resp.is_json)


if __name__ == "__main__":
    unittest.main()

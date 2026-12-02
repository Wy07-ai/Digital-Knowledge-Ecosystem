"""Tes bilah atas di layar sempit: nama halaman diprioritaskan, aksi jarang pakai pindah ke Menu lainnya.

Jalankan:  python -m unittest tests.test_topbar_mobile -v
Tampil/sembunyi dan ukuran ditentukan CSS yang tidak bisa dijalankan di sini, jadi tes memeriksa markup server dan teks
aturan CSS. Ukuran nyata pada 320-414 px diuji di peramban: scripts/audit_mobile.py dan docs/UJI_MANUAL_HEADER_MOBILE.md.
"""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import MODULES, create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS_PATH = os.path.join(ROOT, "app", "static", "css", "custom.css")
HEADER_RE = re.compile(r'<header class="topbar.*?</header>', re.DOTALL)


def css():
    with open(CSS_PATH, encoding="utf-8") as f:
        return f.read().replace("\r\n", "\n")


def media_block(source, start):
    """Isi blok yang diawali `start` (sampai kurung kurawal penutup yang seimbang)."""
    i = source.index(start) + len(start)
    depth, j = 1, i
    while depth:
        depth += {"{": 1, "}": -1}.get(source[j], 0)
        j += 1
    return source[i:j - 1]


class TopbarCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'Rina Putri', 'rina@dke.test', ?)",
                     (generate_password_hash("Rahasia123"),))
        conn.execute("INSERT INTO user_settings (user_id) VALUES (1)")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": db_path, "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def login(self):
        with self.client.session_transaction() as s:
            s["user_id"] = 1

    def header(self, path="/"):
        r = self.client.get(path)
        self.assertEqual(r.status_code, 200, path)
        m = HEADER_RE.search(r.get_data(as_text=True))
        self.assertIsNotNone(m, "bilah atas tidak ditemukan di " + path)
        return m.group(0)


class MarkupTest(TopbarCase):
    def test_menu_lainnya_ada_untuk_guest_dan_member(self):
        for member in (False, True):
            with self.subTest(member=member):
                if member:
                    self.login()
                head = self.header()
                self.assertIn('data-more-toggle', head)
                self.assertIn('aria-controls="more-panel"', head)
                self.assertIn('aria-label="Menu lainnya"', head)
                self.assertIn('id="more-panel"', head)

    def test_menu_lainnya_hanya_tampil_di_layar_sempit(self):
        head = self.header()
        wrapper = re.search(r'<div class="([^"]*)" data-popover>\s*<button[^>]*data-more-toggle', head)
        self.assertIsNotNone(wrapper)
        self.assertIn("dke-show-mobile", wrapper.group(1))

    def test_aksi_desktop_disembunyikan_di_layar_sempit(self):
        """Daftar aplikasi, tema, pengaturan tampilan, dan tombol Mobile pindah ke Menu lainnya."""
        head = self.header()
        for needle in (r'<a href="/aplikasi" class="tb-btn dke-hide-mobile"',
                       r'<div class="relative dke-hide-mobile" data-popover>\s*<button[^>]*data-theme-toggle',
                       r'<button type="button" class="tb-btn view-toggle dke-hide-mobile" data-view-toggle'):
            with self.subTest(needle=needle):
                self.assertRegex(head, needle)

    def test_header_desktop_minimalis_tanpa_tulisan_dke_dan_tombol_t(self):
        """Issue header: tulisan DKE dan tombol T (ukuran teks) dihapus; ikon Beranda jadi satu-satunya tautan ke '/'."""
        for member in (False, True):
            with self.subTest(member=member):
                if member:
                    self.login()
                head = self.header()
                self.assertNotIn("brand-text", head)
                self.assertNotIn("brand-mark", head)
                self.assertNotRegex(re.sub(r"<[^>]+>", " ", head), r"\bDKE\b")      # tidak ada teks DKE yang terlihat
                home = re.search(r'<a href="/" class="tb-btn brand-link"[^>]*>(.*?)</a>', head, re.DOTALL)
                self.assertIsNotNone(home)
                self.assertIn('aria-label="Beranda DKE"', home.group(0))
                self.assertEqual(len(re.findall(r"<svg", home.group(1))), 1)           # hanya ikon
                self.assertNotIn("<span", home.group(1))
                # Tombol T: tidak ada ikon text-size dan tidak ada tombol Pengaturan tampilan yang terlihat di bilah.
                self.assertNotIn('d="M4 7V4h16v3"', head.split('id="more-panel"')[0])
                toggle = re.search(r'<button[^>]*data-display-toggle[^>]*>', head).group(0)
                self.assertIn(" hidden", toggle)
                self.assertIn('tabindex="-1"', toggle)

    def test_beranda_aktif_ditandai_dan_pencarian_serta_tema_tetap_ada(self):
        head = self.header("/")
        self.assertRegex(head, r'class="tb-btn brand-link"[^>]*aria-current="page"')
        self.assertIn('role="search"', head)
        self.assertIn("data-theme-toggle", head)
        self.assertIn("data-view-toggle", head)
        self.assertNotRegex(self.header("/aplikasi"), r'class="tb-btn brand-link"[^>]*aria-current="page"')

    def test_guest_menu_berisi_daftar_dan_tanpa_keluar(self):
        head = self.header()
        panel = head[head.index('id="more-panel"'):]
        self.assertIn(">Daftar</span>", panel)
        self.assertIn("Daftar aplikasi", panel)
        self.assertIn("Pengaturan tampilan", panel)
        self.assertNotIn("Keluar", panel)
        self.assertNotIn("rina@dke.test", head)

    def test_member_menu_berisi_profil_dan_keluar_dengan_csrf(self):
        self.login()
        head = self.header()
        panel = head[head.index('id="more-panel"'):]
        self.assertIn("Profil &amp; Pengaturan", panel)
        self.assertIn(">Keluar</span>", panel)
        self.assertRegex(panel, r'<form method="post" action="/infosys/logout">\s*<input type="hidden" name="csrf_token" value="[^"]+">')
        self.assertNotIn(">Daftar</span>", panel)

    def test_tombol_masuk_dan_cari_tetap_ada_di_bilah(self):
        head = self.header()
        self.assertRegex(head, r'<a href="[^"]*" class="tb-btn auth-action auth-login">Masuk</a>')
        self.assertIn('aria-label="Cari"', head)
        self.login()
        head = self.header()
        self.assertIn("data-notif-bell", head)       # lonceng tidak dipindah: badge belum dibaca harus terlihat

    def test_opsi_tema_di_menu_memakai_atribut_yang_sama_dengan_menu_tema(self):
        head = self.header()
        panel = head[head.index('id="more-panel"'):]
        for value in ("light", "dark", "system"):
            self.assertIn(f'data-theme-option="{value}"', panel)
        self.assertIn('role="radiogroup"', panel)
        self.assertEqual(len(re.findall(r'role="radio" aria-checked="false"', panel)), 3)

    def test_pengaturan_tampilan_membuka_panel_yang_sama_tanpa_menggandakan_isi(self):
        head = self.header()
        self.assertRegex(head, r'data-popover-open\s+aria-haspopup="true" aria-expanded="false" aria-controls="display-panel"')
        self.assertEqual(head.count('id="display-panel"'), 1)
        self.assertIn('data-popover-fallback="[data-more-toggle]"', head)

    def test_id_di_bilah_atas_tidak_ganda(self):
        for member in (False, True):
            with self.subTest(member=member):
                if member:
                    self.login()
                ids = re.findall(r'\bid="([^"]+)"', self.header())
                self.assertEqual(sorted(ids), sorted(set(ids)))

    def test_judul_halaman_ada_di_bilah_untuk_semua_aplikasi_dan_tidak_pecah_di_tanda_hubung(self):
        head = self.header("/ecommerce/")
        self.assertIn('<span class="topbar-nowrap">E-Commerce</span>', head)
        for module in MODULES:
            with self.subTest(app=module["key"]):
                head = self.header(module["prefix"] + "/")
                title = re.search(r'<span class="topbar-title truncate">(.*?)</span>\s*</p>', head, re.DOTALL).group(1)
                text = re.sub(r"<[^>]+>", "", title)
                self.assertEqual(text, module["name"])

    def test_judul_beranda_dan_pencarian_tampil_utuh(self):
        for path, name in (("/", "Beranda"), ("/aplikasi", "Aplikasi"), ("/cari", "Pencarian")):
            with self.subTest(path=path):
                head = self.header(path)
                self.assertRegex(head, r'<span class="topbar-title truncate">\s*' + name + r"\s*</span>")


class CssRulesTest(unittest.TestCase):
    def setUp(self):
        self.css = css()
        self.narrow = media_block(self.css, "@media (max-width: 767px) {\n.topbar .topbar-row")

    def test_judul_boleh_dua_baris_dan_tidak_lagi_disembunyikan(self):
        self.assertRegex(self.narrow, r"\.topbar \.topbar-current > \.topbar-title \{[^}]*-webkit-line-clamp: 2")
        self.assertIn("white-space: normal", self.narrow)
        self.assertNotRegex(self.css, r"\.topbar-current > \.truncate \{\s*position: absolute")

    def test_judul_tidak_disusutkan_di_bawah_kata_terpanjang(self):
        self.assertIn("min-width: min-content", self.narrow)
        self.assertNotIn("min-width: 4rem", self.css)

    def test_label_sekunder_disembunyikan_di_bawah_480_dan_mobile_view(self):
        block = media_block(self.css, "@media (max-width: 479px) {\n")
        self.assertIn(".topbar .topbar-module-icon { display: none; }", block)
        self.assertIn("html[data-view='mobile'] .topbar .topbar-module-icon", self.css)

    def test_ponsel_320_menyembunyikan_ikon_beranda_karena_ada_tab_beranda(self):
        block = media_block(self.css, "@media (max-width: 359px) {\n")
        self.assertIn(".topbar .brand-link { display: none; }", block)

    def test_tombol_masuk_tetap_44px(self):
        self.assertRegex(self.css, r"\.auth-action \{ min-height: 44px;")
        self.assertRegex(self.css, r"\.tb-btn \{[^}]*min-width: var\(--tap\); min-height: var\(--tap\)")

    def test_mobile_view_punya_aturan_setara(self):
        for fragment in ("html[data-view='mobile'] .topbar .topbar-row",
                         "html[data-view='mobile'] .topbar .topbar-current > .topbar-title",
                         "html[data-view='mobile'] .topbar .auth-action"):
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, self.css)

    def test_kata_bertanda_hubung_tidak_patah(self):
        self.assertIn(".topbar-nowrap { white-space: nowrap; }", self.css)

    def test_panel_menu_lainnya_tidak_melewati_layar(self):
        self.assertRegex(self.css, r"\.more-panel \{[^}]*max-width: calc\(100vw - 1rem\)")
        self.assertRegex(self.css, r"\.more-panel \{[^}]*overflow-y: auto")


class SwitcherScriptTest(unittest.TestCase):
    def test_fokus_cadangan_untuk_popover_yang_tombolnya_tersembunyi(self):
        with open(os.path.join(ROOT, "app", "static", "js", "switcher.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn("data-popover-fallback", js)
        self.assertIn("offsetParent === null", js)


if __name__ == "__main__":
    unittest.main()

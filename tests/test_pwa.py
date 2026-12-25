"""Tes PWA: manifest, service worker, halaman /offline, penanda aman-simpan, dan CSP.

Jalankan:  python -m unittest tests.test_pwa -v
Perilaku di peramban (pemasangan, offline, isi cache) diuji manual: docs/UJI_MANUAL_PWA.md.
"""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app
from app.pwa import CACHEABLE_HEADER, cache_version, precache_urls

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PwaCase(unittest.TestCase):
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

    def csp(self, resp):
        return {d.split(" ", 1)[0]: d.split(" ", 1)[1] if " " in d else ""
                for d in resp.headers["Content-Security-Policy"].split("; ")}


class ManifestTest(PwaCase):
    def test_manifest_valid_dan_installable(self):
        r = self.client.get("/manifest.webmanifest")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "application/manifest+json")
        m = r.get_json(force=True)
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["start_url"], "/")
        self.assertEqual(m["scope"], "/")
        self.assertEqual(m["lang"], "id")
        self.assertTrue(m["name"] and m["short_name"])
        self.assertRegex(m["theme_color"], r"^#[0-9A-Fa-f]{6}$")
        self.assertRegex(m["background_color"], r"^#[0-9A-Fa-f]{6}$")

    def test_ikon_192_512_dan_maskable_ada_dan_bisa_diunduh(self):
        icons = self.client.get("/manifest.webmanifest").get_json(force=True)["icons"]
        sizes = {(i["sizes"], i["purpose"]) for i in icons}
        self.assertIn(("192x192", "any"), sizes)
        self.assertIn(("512x512", "any"), sizes)
        self.assertIn(("512x512", "maskable"), sizes)
        for icon in icons:
            with self.subTest(src=icon["src"]):
                r = self.client.get(icon["src"])
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.mimetype, "image/png")
                self.assertTrue(r.data.startswith(b"\x89PNG"))

    def test_pintasan_manifest_menuju_halaman_yang_ada(self):
        for shortcut in self.client.get("/manifest.webmanifest").get_json(force=True)["shortcuts"]:
            with self.subTest(url=shortcut["url"]):
                self.assertEqual(self.client.get(shortcut["url"]).status_code, 200)

    def test_halaman_menautkan_manifest_ikon_dan_warna_tema(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('<link rel="manifest" href="/manifest.webmanifest">', html)
        self.assertRegex(html, r'<meta name="theme-color" content="#[0-9A-Fa-f]{6}">')
        self.assertIn('rel="apple-touch-icon"', html)
        self.assertIn('data-sw-url="/sw.js"', html)
        self.assertIn("js/pwa.js", html)

    def test_manifest_tidak_membuat_sesi(self):
        r = self.client.get("/manifest.webmanifest")
        self.assertNotIn("Set-Cookie", r.headers)


class ServiceWorkerTest(PwaCase):
    def test_sw_dilayani_dari_akar_dengan_header_benar(self):
        r = self.client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, "text/javascript")
        self.assertEqual(r.headers["Cache-Control"], "no-cache")
        self.assertEqual(r.headers["Service-Worker-Allowed"], "/")
        self.assertNotIn("Set-Cookie", r.headers)

    def test_sw_memuat_versi_dan_semua_berkas_statis_yang_diprecache(self):
        body = self.client.get("/sw.js").get_data(as_text=True)
        self.assertIn(cache_version(self.app), body)
        with self.app.app_context():
            urls = precache_urls(self.app)
        self.assertGreater(len(urls), 10)
        for needed in ("/static/css/tailwind.css", "/static/css/custom.css", "/static/js/pwa.js",
                       "/static/fonts/inter-latin-400-normal.woff2", "/static/img/pwa/icon-192.png"):
            self.assertIn(needed, urls)
            self.assertIn(needed, body)
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_precache_tidak_memuat_halaman_akun_atau_transaksi(self):
        with self.app.app_context():
            urls = precache_urls(self.app)
        for url in urls:
            self.assertTrue(url.startswith("/static/"), url)

    def test_versi_cache_berubah_bila_berkas_statis_berubah(self):
        before = cache_version(self.app)
        path = os.path.join(self.app.static_folder, "js", "pwa.js")
        original = os.stat(path)
        try:
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns + 5_000_000_000))
            self.assertNotEqual(before, cache_version(self.app))
        finally:
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(before, cache_version(self.app))

    def test_sw_hanya_menyimpan_static_dan_salinan_tamu(self):
        """Aturan keamanan di kode service worker: GET saja, satu asal, hanya /static/, navigasi tidak disimpan."""
        js = self.client.get("/sw.js").get_data(as_text=True)
        self.assertIn("request.method !== 'GET'", js)
        self.assertIn("url.origin !== self.location.origin", js)
        self.assertIn("url.pathname.indexOf('/static/') === 0", js)
        self.assertIn("credentials: 'omit'", js)                       # salinan Beranda tanpa cookie sesi
        self.assertIn("res.headers.get(MARK) !== '1'", js)             # tolak respons tanpa penanda server
        # cache.put hanya di dua tempat: salinan tamu (storeAnonymousPage) dan berkas statis (staticFirst)
        self.assertEqual(len(re.findall(r"cache\.put\(", js)), 2)
        code = re.sub(r"/\*.*?\*/", "", js, flags=re.DOTALL)            # komentar boleh menyebut contoh halaman akun
        code = re.sub(r"//[^\n]*", "", code)
        for forbidden in ("/infosys", "/ecommerce", "/api/", "keranjang", "pesanan", "checkout"):
            self.assertNotIn(forbidden, code, forbidden)
        # respons navigasi nyata tidak pernah disalin
        navigate = js[js.index("function navigate"):js.index("self.addEventListener('fetch'")]
        self.assertNotIn("put(", navigate)
        self.assertNotIn("res.clone()", navigate)

    def test_sw_menyajikan_offline_untuk_navigasi_gagal(self):
        js = self.client.get("/sw.js").get_data(as_text=True)
        self.assertIn("pageFromCache(OFFLINE)", js)
        self.assertIn('var OFFLINE = "/offline"', js)
        self.assertIn('var HOME = "/"', js)

    def test_sw_tidak_dirender_dengan_nonce_atau_data_pengguna(self):
        self.login()
        js = self.client.get("/sw.js").get_data(as_text=True)
        self.assertNotIn("rina@dke.test", js)
        self.assertNotIn("Rina", js)
        self.assertNotIn("nonce", js.lower())


class OfflinePageTest(PwaCase):
    def test_halaman_offline_menampilkan_pesan_dan_aksi(self):
        r = self.client.get("/offline")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("<title>Sedang offline", html)
        self.assertIn("Sedang offline</h2>", html)
        self.assertIn("data-reload", html)
        self.assertIn('href="/"', html)

    def test_halaman_offline_tidak_memuat_data_akun_walau_member_masuk(self):
        self.login()
        html = self.client.get("/offline").get_data(as_text=True)
        self.assertNotIn("Rina", html)
        self.assertNotIn("rina@dke.test", html)
        self.assertNotIn("csrf_token", html)
        self.assertNotIn('class="topbar', html)                  # tidak ada bilah atas yang bisa menyebut "Masuk" atau akun

    def test_halaman_offline_tidak_menarik_aset_luar(self):
        html = self.client.get("/offline").get_data(as_text=True)
        self.assertNotRegex(html, r'(src|href)="https?://')
        self.assertNotIn("<script>", html)                       # tanpa skrip inline

    def test_banner_offline_ada_di_halaman_biasa_dan_tersembunyi_bawaan(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertRegex(html, r'<p id="offline-banner" class="offline-banner" role="status" hidden>Sedang offline\.')


class CacheableMarkTest(PwaCase):
    """Penanda X-DKE-Cacheable: dasar keputusan service worker menyimpan salinan halaman."""

    def test_beranda_tamu_tanpa_cookie_ditandai(self):
        self.assertEqual(self.client.get("/").headers.get(CACHEABLE_HEADER), "1")

    def test_offline_tamu_tanpa_cookie_ditandai(self):
        self.assertEqual(self.client.get("/offline").headers.get(CACHEABLE_HEADER), "1")

    def test_beranda_member_tidak_pernah_ditandai(self):
        self.login()
        self.assertIsNone(self.client.get("/").headers.get(CACHEABLE_HEADER))

    def test_permintaan_dengan_cookie_sesi_tidak_ditandai_walau_belum_masuk(self):
        with self.client.session_transaction() as s:
            s["apa_saja"] = 1
        self.assertIsNone(self.client.get("/").headers.get(CACHEABLE_HEADER))
        self.assertIsNone(self.client.get("/offline").headers.get(CACHEABLE_HEADER))

    def test_halaman_lain_tidak_pernah_ditandai(self):
        paths = ["/aplikasi", "/cari", "/forum/", "/ecommerce/", "/elearning/", "/etutorial/", "/portal/",
                 "/infosys/login", "/ecommerce/keranjang", "/manifest.webmanifest", "/sw.js"]
        for path in paths:
            with self.subTest(path=path):
                self.assertIsNone(self.client.get(path).headers.get(CACHEABLE_HEADER))
        self.login()
        for path in ("/infosys/", "/pengaturan/akun", "/ecommerce/pesanan", "/ecommerce/keranjang", "/forum/saya"):
            with self.subTest(path=path, member=True):
                self.assertIsNone(self.client.get(path).headers.get(CACHEABLE_HEADER))

    def test_respons_galat_tidak_ditandai(self):
        self.assertIsNone(self.client.get("/halaman-tidak-ada").headers.get(CACHEABLE_HEADER))


class NoUserEndpointsTest(PwaCase):
    def test_sw_manifest_offline_tidak_menyentuh_sesi_member(self):
        """Permintaan ini tidak memuat pengguna: tidak ada kueri akun dan tidak ada cookie baru."""
        self.login()
        for path in ("/sw.js", "/manifest.webmanifest", "/offline"):
            with self.subTest(path=path):
                r = self.client.get(path)
                self.assertEqual(r.status_code, 200)
                self.assertNotIn("Set-Cookie", r.headers)

    def test_member_tetap_dikenali_di_halaman_biasa_setelah_mengambil_sw(self):
        self.login()
        self.client.get("/sw.js")
        self.assertIn("Rina", self.client.get("/").get_data(as_text=True))


class CspTest(PwaCase):
    def test_csp_memuat_worker_dan_manifest_hanya_dari_situs_sendiri(self):
        csp = self.csp(self.client.get("/"))
        self.assertEqual(csp["worker-src"], "'self'")
        self.assertEqual(csp["manifest-src"], "'self'")
        self.assertEqual(csp["connect-src"], "'self'")

    def test_csp_tidak_dilonggarkan_oleh_pwa(self):
        csp = self.csp(self.client.get("/"))
        self.assertNotIn("'unsafe-inline'", csp["script-src"])
        self.assertNotIn("'unsafe-eval'", csp["script-src"])
        self.assertEqual(csp["default-src"], "'self'")
        self.assertEqual(csp["frame-ancestors"], "'none'")
        self.assertEqual(csp["object-src"], "'none'")
        for directive in ("script-src", "worker-src", "connect-src", "manifest-src"):
            self.assertNotIn("*", csp[directive].replace("'self'", ""))

    def test_semua_titik_masuk_pwa_membawa_header_keamanan(self):
        for path in ("/sw.js", "/manifest.webmanifest", "/offline"):
            with self.subTest(path=path):
                r = self.client.get(path)
                self.assertIn("Content-Security-Policy", r.headers)
                self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")
                self.assertEqual(r.headers["X-Frame-Options"], "DENY")


if __name__ == "__main__":
    unittest.main()

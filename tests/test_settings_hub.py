"""Tes halaman Pengaturan terpadu (app/main/settings_hub.py) dan perbaikan ikon galat.

Kriteria selesai yang diperiksa:
  * semua opsi lama tersedia di halaman baru (7 bagian);
  * tab Pengaturan di tiap aplikasi menjadi tautan ke bagian terkait;
  * alamat lama dialihkan ke bagian yang sesuai (308 menjaga metode POST);
  * form ganti kata sandi ada di bagian Keamanan;
  * Ukuran teks dan ukuran huruf tutorial berdekatan dan dijelaskan bedanya;
  * ikon galat tidak tampil saat form baru dibuka, tetap tampil saat input salah.
Jalankan:  python -m unittest tests.test_settings_hub -v
"""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECTIONS = ("akun", "keamanan", "tampilan", "notifikasi", "belajar", "belanja", "konten")


class HubCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "t.db")
        conn = sqlite3.connect(self.db_path)
        with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as f:
            conn.executescript(f.read())
        conn.execute("INSERT INTO users (id, full_name, email, password_hash, created_at) VALUES "
                     "(1,'Rina Putri','rina@dke.test',?,'2026-11-01T03:00:00+00:00')", (generate_password_hash("Rina12345"),))
        conn.execute("INSERT INTO user_settings (user_id) VALUES (1)")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.guest = self.app.test_client()
        self.member = self.app.test_client()
        with self.member.session_transaction() as s:
            s["user_id"] = 1

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def html(self, path, client=None, status=200):
        r = (client or self.member).get(path)
        self.assertEqual(r.status_code, status, path)
        return r.get_data(as_text=True)

    def token(self, path="/pengaturan/akun"):
        return re.search(r'name="csrf_token" value="([^"]+)"', self.html(path)).group(1)


class SectionsTest(HubCase):
    def test_tujuh_bagian_ada_di_sidebar_dan_terbuka_untuk_member(self):
        for key in SECTIONS:
            html = self.html(f"/pengaturan/{key}")
            for other in SECTIONS:
                self.assertIn(f'data-settings-tab="{other}"', html, (key, other))
            self.assertRegex(html, rf'data-settings-tab="{key}"\s+class="cp-tab is-active"')

    def test_bagian_tidak_dikenal_404(self):
        self.html("/pengaturan/zzz", status=404)

    def test_guest_hanya_membuka_tampilan_sisanya_ke_login(self):
        self.assertIn("data-settings-page", self.html("/pengaturan", self.guest))
        self.assertIn("data-settings-page", self.html("/pengaturan/tampilan", self.guest))
        for key in SECTIONS:
            if key == "tampilan":
                continue
            r = self.guest.get(f"/pengaturan/{key}")
            self.assertEqual(r.status_code, 302, key)
            self.assertIn(f"next=/pengaturan/{key}", r.headers["Location"])

    def test_opsi_lama_tersedia(self):
        akun = self.html("/pengaturan/akun")
        for needle in ('name="name"', 'name="bio"', 'name="avatar_url"', 'name="profile_privacy"'):
            self.assertIn(needle, akun)
        keamanan = self.html("/pengaturan/keamanan")
        for needle in ('name="current_password"', 'name="new_password"', 'name="confirm_password"', "Riwayat masuk"):
            self.assertIn(needle, keamanan)
        tampilan = self.html("/pengaturan/tampilan")
        for needle in ("data-display-theme", "data-display-size", "data-display-density", "data-display-motion",
                       "data-display-contrast", "data-view-toggle", "data-landing-option", 'name="font_size"'):
            self.assertIn(needle, tampilan)
        self.assertIn('name="notify_reply"', self.html("/pengaturan/notifikasi"))
        belajar = self.html("/pengaturan/belajar")
        self.assertIn('name="playback_speed"', belajar)
        self.assertIn('name="daily_goal_min"', belajar)
        belanja = self.html("/pengaturan/belanja")
        self.assertIn('name="address"', belanja)
        self.assertIn('name="payment_method"', belanja)

    def test_form_ganti_kata_sandi_ada_di_keamanan_dan_tidak_di_akun(self):
        self.assertIn('data-panel-form="password"', self.html("/pengaturan/keamanan"))
        self.assertNotIn('data-panel-form="password"', self.html("/pengaturan/akun"))


class FontSizeTest(HubCase):
    def test_ukuran_teks_dan_huruf_tutorial_berdekatan_dan_dijelaskan(self):
        html = self.html("/pengaturan/tampilan")
        size = html.index("Ukuran teks</p>")
        tutorial = html.index('id="ukuran-huruf-tutorial"')
        density = html.index("Kerapatan</p>")
        self.assertLess(size, tutorial)
        self.assertLess(tutorial, density)      # tepat di bawah Ukuran teks, sebelum pengaturan lain
        note = re.search(r'data-font-diff>(.*?)</p>', html, re.S).group(1)
        self.assertIn("seluruh DKE", note)
        self.assertIn("E-Tutorial", note)

    def test_dialog_pengaturan_cepat_tidak_memuat_ukuran_huruf_tutorial(self):
        html = self.html("/pengaturan/akun")
        self.assertNotIn("ukuran-huruf-tutorial", html.split('id="settings-dialog"')[1])

    def test_belajar_menunjuk_ke_ukuran_huruf_tutorial(self):
        html = self.html("/pengaturan/belajar")
        self.assertIn("/pengaturan/tampilan#ukuran-huruf-tutorial", html)

    def test_guest_menyimpan_ukuran_huruf_tutorial_di_cookie(self):
        token = self.token("/pengaturan/tampilan") if False else re.search(
            r'name="csrf_token" value="([^"]+)"', self.html("/pengaturan/tampilan", self.guest)).group(1)
        r = self.guest.post("/pengaturan/tampilan", data={"font_size": "lg", "csrf_token": token})
        self.assertEqual(r.status_code, 302)
        self.assertIn("dke_et_font=lg", r.headers.get("Set-Cookie", ""))

class RedirectTest(HubCase):
    def test_alamat_lama_dialihkan_ke_bagian_yang_sesuai(self):
        cases = {
            "/infosys/profil": "/pengaturan/akun",
            "/infosys/keamanan": "/pengaturan/keamanan",
            "/infosys/keamanan?halaman=2": "/pengaturan/keamanan?halaman=2",
            "/ecommerce/pengaturan": "/pengaturan/belanja",
            "/elearning/pengaturan": "/pengaturan/belajar",
            "/etutorial/pengaturan": "/pengaturan/tampilan#ukuran-huruf-tutorial",
            "/portal/pengaturan": "/pengaturan/konten",
            "/forum/pengaturan": "/pengaturan/notifikasi",
        }
        for old, new in cases.items():
            for client in (self.member, self.guest):
                r = client.get(old)
                self.assertIn(r.status_code, (301, 308), old)
                self.assertEqual(r.headers["Location"], new, old)

    def test_post_ke_alamat_lama_tetap_sampai_karena_308(self):
        token = self.token("/pengaturan/belajar")
        r = self.member.post("/elearning/pengaturan", data={"csrf_token": token, "playback_speed": "1.5",
                                                            "daily_goal_min": "45"}, follow_redirects=True)
        self.assertEqual(r.status_code, 200)
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT setting_value FROM module_settings WHERE setting_key='playback_speed'").fetchone()[0], "1.5")
        conn.close()

    def test_tab_pengaturan_tiap_aplikasi_menjadi_tautan_ke_bagian_terkait(self):
        expected = {"/ecommerce/": "/pengaturan/belanja", "/elearning/": "/pengaturan/belajar",
                    "/etutorial/": "/pengaturan/tampilan#ukuran-huruf-tutorial", "/portal/": "/pengaturan/konten",
                    "/forum/": "/pengaturan/notifikasi"}
        for page, target in expected.items():
            html = self.html(page)
            self.assertIn(f'href="{target}"', html, page)
            self.assertIn("data-settings-link", html, page)
            self.assertNotRegex(html, r'href="/(ecommerce|elearning|etutorial|portal|forum)/pengaturan"')


class SavingTest(HubCase):
    def post(self, path, data):
        return self.member.post(path, data={**data, "csrf_token": self.token(path)})

    def setting(self, module, key):
        conn = sqlite3.connect(self.db_path)
        row = conn.execute("SELECT setting_value FROM module_settings WHERE module_key=? AND setting_key=?", (module, key)).fetchone()
        conn.close()
        return row[0] if row else None

    def test_preferensi_notifikasi_modul_tampil_dan_tersimpan(self):
        html = self.html("/pengaturan/notifikasi")
        self.assertIn('name="notifications_forum"', html)
        self.assertIn('name="notifications_elearning"', html)
        response = self.member.post("/pengaturan/notifikasi", data={
            "csrf_token": self.token("/pengaturan/notifikasi"), "notify_reply": "1",
            "notifications_forum": "0", "notifications_elearning": "1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.setting("forum", "notifications_enabled"), "0")
        self.assertEqual(self.setting("elearning", "notifications_enabled"), "1")

    def test_notify_menghormati_preferensi_modul(self):
        from app.utils import notify
        from app.module_settings import set_setting
        from flask import g
        with self.app.test_request_context("/"):
            g.user = {"id": 1}
            set_setting(1, "forum", "notifications_enabled", "0")
            notify(1, "Jangan masuk", module="forum")
            notify(1, "Masuk", module="elearning")
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM notifications WHERE user_id=1").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT module_key FROM notifications WHERE user_id=1").fetchone()[0], "elearning")
        conn.close()

    def test_setiap_bagian_menyimpan_dan_validasi_tetap_berlaku(self):
        self.assertEqual(self.post("/pengaturan/belajar", {"playback_speed": "2", "daily_goal_min": "60"}).status_code, 302)
        self.assertEqual(self.setting("elearning", "daily_goal_min"), "60")
        self.assertEqual(self.post("/pengaturan/belajar", {"playback_speed": "9", "daily_goal_min": "x"}).status_code, 400)
        self.assertEqual(self.setting("elearning", "playback_speed"), "2")

        self.assertEqual(self.post("/pengaturan/belanja", {"address": "Jl. Mawar 1", "payment_method": "transfer"}).status_code, 302)
        self.assertEqual(self.setting("ecommerce", "preferred_payment_method"), "transfer")
        self.assertEqual(self.post("/pengaturan/belanja", {"address": "x", "payment_method": ""}).status_code, 400)

        self.assertEqual(self.post("/pengaturan/tampilan", {"font_size": "lg"}).status_code, 302)
        self.assertEqual(self.setting("etutorial", "font_size"), "lg")
        self.assertEqual(self.post("/pengaturan/tampilan", {"font_size": "xl"}).status_code, 400)

        self.assertEqual(self.post("/pengaturan/notifikasi", {"notify_reply": "0"}).status_code, 302)
        self.assertEqual(self.setting("forum", "notify_reply"), "0")

    def test_profil_dan_kata_sandi(self):
        self.assertEqual(self.post("/pengaturan/akun", {"form": "profil", "name": "Rina P", "bio": "", "avatar_url": ""}).status_code, 302)
        r = self.post("/pengaturan/akun", {"form": "profil", "name": "", "bio": "", "avatar_url": ""})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Nama lengkap belum diisi", r.get_data(as_text=True))
        bad = self.post("/pengaturan/keamanan", {"form": "sandi", "current_password": "salah", "new_password": "Baru12345",
                                                 "confirm_password": "Baru12345"})
        self.assertEqual(bad.status_code, 400)
        ok = self.post("/pengaturan/keamanan", {"form": "sandi", "current_password": "Rina12345", "new_password": "Baru12345",
                                                "confirm_password": "Baru12345"})
        self.assertEqual((ok.status_code, ok.headers["Location"]), (302, "/pengaturan/keamanan#sandi"))

    def test_tanpa_csrf_tidak_menyimpan(self):
        r = self.member.post("/pengaturan/belajar", data={"playback_speed": "2", "daily_goal_min": "60"})
        self.assertEqual(r.status_code, 302)
        self.assertIsNone(self.setting("elearning", "daily_goal_min"))


class ErrorIconTest(HubCase):
    """Masalah 1: ikon galat merah tampil di semua kolom karena class `flex` menimpa atribut `hidden`."""
    def test_css_menyembunyikan_pesan_galat_berstatus_hidden(self):
        with open(os.path.join(ROOT, "app", "static", "css", "custom.css"), encoding="utf-8") as f:
            self.assertIn("[data-error-for][hidden] { display: none; }", f.read())

    def test_form_baru_membuka_semua_pesan_galat_berstatus_hidden(self):
        for path in ("/pengaturan/akun", "/pengaturan/keamanan"):
            html = self.html(path)
            slots = re.findall(r'<p id="err-[a-z_]+" data-error-for="[a-z_]+"([^>]*)>', html)
            self.assertGreaterEqual(len(slots), 3, path)
            for attrs in slots:
                self.assertIn("hidden", attrs, path)

    def test_input_salah_menampilkan_ikon_dan_pesan(self):
        token = self.token()
        html = self.member.post("/pengaturan/akun", data={"form": "profil", "name": "", "bio": "", "avatar_url": "",
                                                         "csrf_token": token}).get_data(as_text=True)
        slot = re.search(r'<p id="err-name" data-error-for="name"([^>]*)>(.*?)</p>', html, re.S)
        self.assertNotIn("hidden", slot.group(1))
        self.assertIn("<svg", slot.group(2))
        self.assertIn("Nama lengkap belum diisi", slot.group(2))


if __name__ == "__main__":
    unittest.main()

"""Tes Pengaturan Tampilan (ukuran teks, tema, kerapatan, kurangi animasi, kembalikan ke bawaan).

Jalankan dari akar proyek:   python -m unittest tests.test_display_prefs -v

Tiga lapis:
1. Server (Flask test client): kolom akun, API POST /api/settings/global, atribut data-pref-* di <html>,
   skrip awal di <head> (berkas statis, sinkron, tanpa inline), panel di bilah atas.
2. Berkas: skema/migrasi, CSS (kerapatan, kurangi animasi), blok kerapatan hasil skrip sama dengan custom.css.
3. Eksekusi nyata prefs-init.js dan display.js di Node dengan DOM tiruan (dilewati bila Node tidak ada):
   penyimpanan ke localStorage (dke:prefs), penerapan langsung, Member ke API, batal bila gagal, reset.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
JS = os.path.join(ROOT, "app", "static", "js")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class DisplayPrefsServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "test.db")
        conn = sqlite3.connect(self.db_path)
        conn.executescript(read("schema.sql"))
        conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'Demo', 'demo@dke.test', ?)",
                     (generate_password_hash("Demo12345"),))
        conn.execute("INSERT INTO user_settings (user_id, theme, view_mode, landing_mode) "
                     "VALUES (1, 'system', 'desktop', 'launcher')")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": self.db_path, "SECRET_KEY": "test"})
        self.guest = self.app.test_client()
        self.member = self.app.test_client()
        with self.member.session_transaction() as s:
            s["user_id"] = 1

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def row(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            return dict(conn.execute("SELECT * FROM user_settings WHERE user_id = 1").fetchone())
        finally:
            conn.close()

    def post(self, body, client=None):
        return (client or self.member).post("/api/settings/global", json=body)

    def html_attrs(self, client):
        html = client.get("/").get_data(as_text=True)
        tag = re.search(r"<html\b[^>]*>", html, re.S).group(0)
        return html, {k: v for k, v in re.findall(r'(data-pref-[a-z]+)="([^"]*)"', tag)}

    # ---- API ----
    def test_api_menyimpan_dan_menolak_nilai_kontras(self):
        self.assertEqual(self.post({"high_contrast": True}).status_code, 200)
        self.assertEqual(self.row()["high_contrast"], 1)
        for bad in (1, "ya", None, "true"):
            self.assertEqual(self.post({"high_contrast": bad}).status_code, 400, bad)
        self.assertEqual(self.row()["high_contrast"], 1)                         # nilai tak sah tidak mengubah apa pun

    def test_guest_ditolak_api(self):
        self.assertEqual(self.post({"text_size": "large"}, self.guest).status_code, 401)

    def test_member_menyimpan_ketiga_pengaturan(self):
        r = self.post({"text_size": "xlarge", "density": "compact", "reduce_motion": True})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        row = self.row()
        self.assertEqual((row["text_size"], row["density"], row["reduce_motion"]), ("xlarge", "compact", 1))
        self.assertEqual(row["theme"], "system")                 # kolom lain tidak tersentuh
        self.post({"reduce_motion": False})
        self.assertEqual(self.row()["reduce_motion"], 0)

    def test_semua_ukuran_dan_kerapatan_diterima(self):
        for size in ("small", "normal", "large", "xlarge"):
            self.assertEqual(self.post({"text_size": size}).status_code, 200, size)
            self.assertEqual(self.row()["text_size"], size)
        for density in ("comfortable", "compact"):
            self.assertEqual(self.post({"density": density}).status_code, 200, density)
            self.assertEqual(self.row()["density"], density)

    def test_nilai_tidak_sah_ditolak_dan_tidak_menyimpan(self):
        bad = [{"text_size": "huge"}, {"text_size": 125}, {"text_size": None}, {"text_size": ["large"]},
               {"density": "padat"}, {"density": True},
               {"reduce_motion": 1}, {"reduce_motion": "true"}, {"reduce_motion": "1"}, {"reduce_motion": None},
               {"font_size": "large"}, {"text_size": "large", "kolom_asing": 1}]
        for body in bad:
            r = self.post(body)
            self.assertEqual(r.status_code, 400, body)
            self.assertFalse(r.get_json()["ok"])
        row = self.row()
        self.assertEqual((row["text_size"], row["density"], row["reduce_motion"]), (None, None, None))

    def test_kolom_database_menolak_nilai_di_luar_daftar(self):
        conn = sqlite3.connect(self.db_path)
        for sql in ("UPDATE user_settings SET text_size = 'huge'", "UPDATE user_settings SET density = 'x'",
                    "UPDATE user_settings SET reduce_motion = 2"):
            with self.assertRaises(sqlite3.IntegrityError, msg=sql):
                conn.execute(sql)
        conn.close()

    def test_tema_dan_tampilan_lama_tetap_berfungsi(self):
        self.assertEqual(self.post({"theme": "dark"}).status_code, 200)
        self.assertEqual(self.row()["theme"], "dark")
        self.assertEqual(self.post({"theme": "biru"}).status_code, 400)

    # ---- atribut di <html> ----
    def test_guest_tanpa_nilai_akun(self):
        _, attrs = self.html_attrs(self.guest)
        self.assertEqual(attrs, {"data-pref-size": "", "data-pref-density": "", "data-pref-motion": "", "data-pref-contrast": ""})

    def test_member_belum_mengatur_dianggap_kosong(self):
        _, attrs = self.html_attrs(self.member)
        self.assertEqual(attrs, {"data-pref-size": "", "data-pref-density": "", "data-pref-motion": "", "data-pref-contrast": ""})

    def test_member_nilai_akun_dirender_ke_html(self):
        self.post({"text_size": "large", "density": "compact", "reduce_motion": True, "high_contrast": True})
        _, attrs = self.html_attrs(self.member)
        self.assertEqual(attrs, {"data-pref-size": "large", "data-pref-density": "compact", "data-pref-motion": "1",
                                 "data-pref-contrast": "1"})
        self.post({"reduce_motion": False, "high_contrast": False})
        attrs = self.html_attrs(self.member)[1]
        self.assertEqual((attrs["data-pref-motion"], attrs["data-pref-contrast"]), ("0", "0"))   # 0 beda dari "belum diatur"

    def test_nilai_akun_untuk_perangkat_lain(self):
        """Akun yang sama di klien lain (perangkat lain) langsung memuat nilai tersimpan."""
        self.post({"text_size": "small", "density": "compact"})
        other = self.app.test_client()
        with other.session_transaction() as s:
            s["user_id"] = 1
        _, attrs = self.html_attrs(other)
        self.assertEqual((attrs["data-pref-size"], attrs["data-pref-density"]), ("small", "compact"))

    # ---- skrip awal dan panel ----
    def test_skrip_awal_statis_sinkron_sebelum_stylesheet(self):
        html, _ = self.html_attrs(self.guest)
        tag = re.search(r'<script src="[^"]*js/prefs-init\.js"></script>', html)
        self.assertIsNotNone(tag, "prefs-init.js harus <script src> tanpa defer/async")
        self.assertLess(tag.start(), html.index("css/custom.css"))
        self.assertLess(tag.start(), html.index("css/tailwind.css"))
        self.assertLess(tag.start(), html.index("<body"))
        inline = [a for a in re.findall(r"<script(?![^>]*\bsrc=)([^>]*)>", html) if "application/json" not in a]
        self.assertEqual(inline, [], "tidak boleh ada skrip inline (CSP)")
        self.assertIn("js/display.js", html)

    def test_panel_pengaturan_ada_satu_kali_dengan_semua_opsi(self):
        for client in (self.guest, self.member):
            html = client.get("/").get_data(as_text=True)
            self.assertEqual(html.count('id="settings-dialog"'), 1)
            dialog = html[html.index('id="settings-dialog"'):html.index("</dialog>")]
            for needle in ('data-display-size="small"', 'data-display-size="normal"', 'data-display-size="large"',
                           'data-display-size="xlarge"', 'data-display-theme="light"', 'data-display-theme="dark"',
                           'data-display-theme="system"', 'data-display-density="comfortable"',
                           'data-display-density="compact"', "data-display-motion", "data-display-contrast",
                           "data-display-reset", "data-view-toggle"):
                self.assertEqual(dialog.count(needle), 1, needle)          # tidak ada kontrol ganda
            # Istilah baku (docs/GLOSARIUM_TEKS.md)
            for label in ("Ukuran teks", "Kecil", "Normal", "Besar", "Sangat besar", "Terang", "Gelap",
                          "Ikuti perangkat", "Kerapatan", "Nyaman", "Ringkas", "Kurangi animasi", "Kontras tinggi",
                          "Kembalikan ke bawaan"):
                self.assertIn(label, dialog)

    def test_tidak_ada_salinan_pengaturan_tampilan_di_halaman_lain(self):
        """Akun, Masuk, dan Beranda tidak lagi memuat kontrol sendiri; hanya jalan pintas ke Pengaturan."""
        for client, path in ((self.guest, "/infosys/login"), (self.guest, "/infosys/"), (self.member, "/infosys/"),
                             (self.member, "/")):
            html = client.get(path).get_data(as_text=True)
            outside = html[:html.index('<dialog')] + html[html.index("</dialog>"):]
            for needle in ("data-display-size", "data-display-theme", "data-display-density", "data-display-motion",
                           "data-landing-option", "data-view-toggle", "data-theme-option", "display-fab", "id=\"display-panel\""):
                self.assertNotIn(needle, outside, f"{needle} di {path}")
        html = self.member.get("/infosys/").get_data(as_text=True)
        self.assertIn('data-settings-open', html)

    def test_kontrol_pengaturan_memenuhi_target_sentuh(self):
        css = read("app", "static", "css", "custom.css")
        self.assertIn("--tap:           44px", css)
        for selector in (".settings-close", ".settings-reset"):
            rule = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
            self.assertIsNotNone(rule, selector)
            self.assertRegex(rule.group(1), r"min-height: var\(--tap\)|height: var\(--tap\)", selector)
        for selector, minimum in ((".settings-seg > button", "3rem"), (".settings-switch", "3.25rem")):
            rule = re.search(r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
            self.assertIsNotNone(rule, selector)
            self.assertIn("min-height: " + minimum, rule.group(1), selector)      # 3rem = 48 px pada ukuran dasar

    def test_panel_dapat_dijangkau_keyboard(self):
        html = self.guest.get("/").get_data(as_text=True)
        dialog = html[html.index('id="settings-dialog"'):html.index("</dialog>")]
        self.assertIn('role="radiogroup"', dialog)
        self.assertIn('role="switch"', dialog)
        self.assertNotIn("tabindex", dialog)                                     # urutan Tab wajar; roving diatur settings.js
        for button in re.findall(r"<button\b[^>]*>", dialog):
            self.assertIn('type="button"', button)
        self.assertIn('aria-label="Tutup Pengaturan"', dialog)
        self.assertIn('aria-labelledby="settings-dialog-title"', dialog)

    def test_berkas_statis_dilayani(self):
        for name in ("prefs-init.js", "display.js", "settings.js"):
            self.assertEqual(self.guest.get(f"/static/js/{name}").status_code, 200)


class DisplayPrefsFilesTests(unittest.TestCase):
    def test_skema_dan_migrasi_memuat_kolom(self):
        schema = read("schema.sql")
        mig = read("migrations", "003_pengaturan_tampilan.sql")
        for col in ("text_size", "density", "reduce_motion"):
            self.assertIn(col, schema)
            self.assertIn(col, mig)
        self.assertIn("high_contrast", schema)
        self.assertIn("high_contrast", read("migrations", "005_kontras_tinggi.sql"))

    def test_css_kerapatan_dan_kurangi_animasi(self):
        css = read("app", "static", "css", "custom.css")
        self.assertIn("html[data-density='compact']", css)
        self.assertIn("html[data-reduce-motion='1']", css)
        self.assertIn("animation: none !important", css)
        self.assertIn(".settings-dialog", css)
        self.assertIn("html[data-contrast='high']", css)

    def test_blok_kerapatan_sama_dengan_hasil_skrip(self):
        """Bila tailwind.css berubah (kelas jarak baru), jalankan: python scripts/gen_kerapatan_css.py --tulis"""
        import gen_kerapatan_css as g
        css = read("app", "static", "css", "custom.css").replace("\r\n", "\n")
        block = g.build(read("app", "static", "css", "tailwind.css").replace("\r\n", "\n"))
        self.assertIn(block, css)
        self.assertGreater(block.count("main#konten"), 40)

    def test_kerapatan_tidak_menyentuh_bilah_atas_dan_bawah(self):
        css = read("app", "static", "css", "custom.css")
        generated = css[css.index("GENERATED:kerapatan-ringkas BEGIN"):css.index("GENERATED:kerapatan-ringkas END")]
        for line in generated.splitlines():
            if line.startswith("html[data-density"):
                self.assertTrue(line.startswith("html[data-density='compact'] main#konten "), line)

    def test_pengguna_tanpa_js_tidak_rusak_kilatan_dijaga_skrip_head(self):
        init = read("app", "static", "js", "prefs-init.js")
        self.assertIn("dke:prefs", init)
        self.assertIn("style.fontSize", init)
        self.assertNotIn("defer", read("app", "templates", "base.html").split("prefs-init.js")[0].splitlines()[-1])

    def test_konsumen_gerak_ikut_pilihan_pengguna(self):
        for name in ("carousel.js", "theme.js", "switcher.js"):
            self.assertIn("data-reduce-motion", read("app", "static", "js", name), name)

    def test_glosarium_memuat_istilah_baru(self):
        g = read("docs", "GLOSARIUM_TEKS.md")
        for term in ("ukuran teks", "kerapatan", "Kurangi animasi", "Kembalikan ke bawaan"):
            self.assertIn(term, g)


HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[2];
const sc = JSON.parse(process.argv[3]);

function make() {
  const log = { fetches: [], toasts: [], events: [], themes: [] };
  const store = Object.assign({}, sc.local || {});
  const attrs = {};
  const ds = { member: sc.member ? '1' : '0', theme: 'system', view: 'desktop',
               prefSize: (sc.server || {}).size || '', prefDensity: (sc.server || {}).density || '',
               prefMotion: (sc.server || {}).motion || '', prefContrast: (sc.server || {}).contrast || '' };
  const html = { dataset: ds, style: { fontSize: '' }, classList: { toggle() {} },
                 setAttribute(k, v) { attrs[k] = String(v); }, getAttribute(k) { return k in attrs ? attrs[k] : null; } };
  const handlers = {};
  const buttons = {};
  const document = {
    documentElement: html,
    querySelectorAll: () => [],
    addEventListener(t, fn) { (handlers[t] = handlers[t] || []).push(fn); },
    dispatchEvent(e) { log.events.push(e.detail); }
  };
  const winListeners = {};
  const win = {
    document, matchMedia: () => ({ matches: false }),
    localStorage: { getItem: k => (k in store ? store[k] : null), setItem(k, v) { if (sc.lsBroken) throw new Error('x'); store[k] = v; } },
    addEventListener(t, fn) { winListeners[t] = fn; },
    CustomEvent: function (t, o) { this.type = t; this.detail = o && o.detail; },
    fetch: (u, o) => { log.fetches.push({ u, body: JSON.parse(o.body) });
                       return sc.fail ? Promise.resolve({ ok: false, status: sc.fail }) : Promise.resolve({ ok: true }); },
    toast: (m, t) => log.toasts.push([m, t])
  };
  win.window = win;
  const ctx = vm.createContext(win);
  vm.runInContext(fs.readFileSync(dir + '/prefs-init.js', 'utf8'), ctx);
  win.DKE.prefs = { getTheme: () => 'dark', setTheme: t => log.themes.push(t) };
  if (sc.display) vm.runInContext(fs.readFileSync(dir + '/display.js', 'utf8'), ctx);
  function click(attr, value) {
    const el = { dataset: {}, hasAttribute: a => a === attr };
    if (value !== undefined) {
      const key = attr.replace('data-', '').replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      el.dataset[key] = value;
    }
    const ev = { target: { closest: () => el } };
    (handlers.click || []).forEach(fn => fn(ev));
  }
  return { log, store, attrs, html, win, click, winListeners };
}
const tick = () => new Promise(r => setTimeout(r, 0));
(async () => {
  const e = make();
  const out = { attrs: e.attrs, fontSize: e.html.style.fontSize, store: e.store };
  if (sc.api) out.api = e.win.DKE.displayPrefs.normalize(sc.api);
  if (sc.resolve) out.resolve = e.win.DKE.displayPrefs.resolve();
  for (const step of (sc.steps || [])) { e.click(step[0], step[1]); await tick(); }
  await tick();
  out.after = { attrs: Object.assign({}, e.attrs), fontSize: e.html.style.fontSize, store: Object.assign({}, e.store) };
  out.fetches = e.log.fetches; out.toasts = e.log.toasts; out.events = e.log.events; out.themes = e.log.themes;
  if (sc.display) out.state = e.win.DKE.display.get();
  console.log(JSON.stringify(out));
})().catch(err => { console.error(err); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "Node tidak terpasang")
class DisplayPrefsBehaviourTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.harness = os.path.join(cls.tmp, "harness.js")
        with open(cls.harness, "w", encoding="utf-8") as f:
            f.write(HARNESS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_js(self, **scenario):
        res = subprocess.run(["node", self.harness, JS, json.dumps(scenario)], capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    def test_bawaan_tanpa_apa_pun_tersimpan(self):
        r = self.run_js()
        self.assertEqual(r["attrs"], {"data-text-size": "normal", "data-density": "comfortable", "data-reduce-motion": "0", "data-contrast": "normal"})
        self.assertEqual(r["fontSize"], "")                    # normal = tanpa gaya inline, tak ada kilatan
        self.assertEqual(r["store"], {})                       # prefs-init.js tidak menulis apa pun

    def test_ukuran_teks_diterapkan_sebagai_persen_font_html(self):
        for key, pct in (("small", "87.5%"), ("normal", ""), ("large", "112.5%"), ("xlarge", "125%")):
            r = self.run_js(local={"dke:prefs": json.dumps({"textSize": key})})
            self.assertEqual(r["fontSize"], pct, key)
            self.assertEqual(r["attrs"]["data-text-size"], key)

    def test_nilai_lokal_diterapkan_sebelum_render(self):
        r = self.run_js(local={"dke:prefs": json.dumps({"textSize": "large", "density": "compact", "reduceMotion": True})})
        self.assertEqual(r["attrs"], {"data-text-size": "large", "data-density": "compact", "data-reduce-motion": "1", "data-contrast": "normal"})

    def test_nilai_rusak_atau_asing_diabaikan(self):
        for raw in ("{bukan json", "null", "[]", '"teks"', json.dumps({"textSize": "gigantic", "density": "x", "reduceMotion": "1"}),
                    json.dumps({"textSize": 125, "density": 5, "reduceMotion": 1}), json.dumps({"textSize": "__proto__"}),
                    json.dumps({"textSize": "toString"})):
            r = self.run_js(local={"dke:prefs": raw})
            self.assertEqual(r["attrs"], {"data-text-size": "normal", "data-density": "comfortable", "data-reduce-motion": "0", "data-contrast": "normal"}, raw)
            self.assertEqual(r["fontSize"], "", raw)

    def test_nilai_sebagian_dilengkapi_bawaan(self):
        r = self.run_js(local={"dke:prefs": json.dumps({"density": "compact"})})
        self.assertEqual(r["attrs"], {"data-text-size": "normal", "data-density": "compact", "data-reduce-motion": "0", "data-contrast": "normal"})

    def test_nilai_akun_mengalahkan_perangkat_per_pengaturan(self):
        r = self.run_js(member=True, server={"size": "xlarge", "motion": "0"},
                        local={"dke:prefs": json.dumps({"textSize": "small", "density": "compact", "reduceMotion": True})})
        # ukuran dan gerak dari akun; kerapatan belum diatur di akun -> nilai perangkat
        self.assertEqual(r["attrs"], {"data-text-size": "xlarge", "data-density": "compact", "data-reduce-motion": "0", "data-contrast": "normal"})

    def test_nilai_akun_tak_sah_diabaikan(self):
        r = self.run_js(member=True, server={"size": "<script>", "density": "x", "motion": "2"})
        self.assertEqual(r["attrs"]["data-text-size"], "normal")
        self.assertEqual(r["attrs"]["data-density"], "comfortable")

    def test_localstorage_terblokir_tidak_menjatuhkan_halaman(self):
        r = self.run_js(display=True, lsBroken=True, steps=[["data-display-size", "large"]])
        self.assertEqual(r["after"]["attrs"]["data-text-size"], "large")      # tetap berlaku di sesi ini

    # ---- display.js: Guest ----
    def test_guest_ubah_langsung_tanpa_muat_ulang_dan_tersimpan(self):
        r = self.run_js(display=True, steps=[
            ["data-display-size", "xlarge"], ["data-display-density", "compact"], ["data-display-motion", None]])
        a = r["after"]
        self.assertEqual(a["attrs"], {"data-text-size": "xlarge", "data-density": "compact", "data-reduce-motion": "1", "data-contrast": "normal"})
        self.assertEqual(a["fontSize"], "125%")
        self.assertEqual(json.loads(a["store"]["dke:prefs"]), {"textSize": "xlarge", "density": "compact", "reduceMotion": True, "highContrast": False})
        self.assertEqual(r["fetches"], [])                     # Guest tidak memanggil API
        self.assertEqual(r["events"][-1], {"textSize": "xlarge", "density": "compact", "reduceMotion": True, "highContrast": False})

    def test_sakelar_kurangi_animasi_bisa_dimatikan_lagi(self):
        r = self.run_js(display=True, local={"dke:prefs": json.dumps({"reduceMotion": True})},
                        steps=[["data-display-motion", None]])
        self.assertEqual(r["after"]["attrs"]["data-reduce-motion"], "0")
        self.assertFalse(r["state"]["reduceMotion"])

    def test_tema_memakai_fitur_tema_yang_ada(self):
        r = self.run_js(display=True, steps=[["data-display-theme", "dark"]])
        self.assertEqual(r["themes"], ["dark"])
        self.assertNotIn("theme", json.loads(r["after"]["store"].get("dke:prefs", "{}")))

    def test_nilai_tak_dikenal_dari_tombol_diabaikan(self):
        r = self.run_js(display=True, steps=[["data-display-size", "raksasa"], ["data-display-density", "x"]])
        self.assertEqual(r["state"], {"textSize": "normal", "density": "comfortable", "reduceMotion": False, "highContrast": False})

    def test_kembalikan_ke_bawaan(self):
        r = self.run_js(display=True,
                        local={"dke:prefs": json.dumps({"textSize": "xlarge", "density": "compact", "reduceMotion": True})},
                        steps=[["data-display-reset", None]])
        a = r["after"]
        self.assertEqual(a["attrs"], {"data-text-size": "normal", "data-density": "comfortable", "data-reduce-motion": "0", "data-contrast": "normal"})
        self.assertEqual(a["fontSize"], "")
        self.assertEqual(json.loads(a["store"]["dke:prefs"]), {"textSize": "normal", "density": "comfortable", "reduceMotion": False, "highContrast": False})
        self.assertEqual(r["themes"], ["system"])              # tema ikut kembali ke "Ikuti perangkat"
        self.assertEqual(r["toasts"][-1], ["Tampilan dikembalikan ke bawaan.", "success"])

    # ---- display.js: Member ----
    def test_member_menyimpan_ke_api_dengan_kolom_yang_benar(self):
        r = self.run_js(display=True, member=True, server={"size": "normal", "density": "comfortable", "motion": "0", "contrast": "0"},
                        steps=[["data-display-size", "large"], ["data-display-density", "compact"], ["data-display-motion", None]])
        bodies = [f["body"] for f in r["fetches"]]
        self.assertEqual(bodies, [{"text_size": "large"}, {"density": "compact"}, {"reduce_motion": True}])
        self.assertTrue(all(f["u"] == "/api/settings/global" for f in r["fetches"]))
        self.assertIn("dke:prefs", r["after"]["store"])        # tetap dicadangkan di perangkat

    def test_member_gagal_simpan_dibatalkan_dengan_toast(self):
        r = self.run_js(display=True, member=True, fail=500,
                        server={"size": "normal", "density": "comfortable", "motion": "0", "contrast": "0"},
                        steps=[["data-display-size", "xlarge"]])
        self.assertEqual(r["state"]["textSize"], "normal")
        self.assertEqual(r["after"]["attrs"]["data-text-size"], "normal")
        self.assertEqual(r["after"]["fontSize"], "")
        self.assertEqual(r["toasts"][-1][1], "error")
        self.assertIn("Periksa koneksi", r["toasts"][-1][0])

    def test_member_sesi_berakhir_memberi_pesan_masuk_lagi(self):
        r = self.run_js(display=True, member=True, fail=401,
                        server={"size": "normal", "density": "comfortable", "motion": "0", "contrast": "0"},
                        steps=[["data-display-density", "compact"]])
        self.assertIn("Masuk lagi", r["toasts"][-1][0])
        self.assertEqual(r["state"]["density"], "comfortable")

    def test_member_baru_mengirim_nilai_perangkat_sekali(self):
        r = self.run_js(display=True, member=True,
                        local={"dke:prefs": json.dumps({"textSize": "large", "density": "compact", "reduceMotion": True})})
        self.assertEqual(len(r["fetches"]), 1)
        self.assertEqual(r["fetches"][0]["body"], {"text_size": "large", "density": "compact", "reduce_motion": True, "high_contrast": False})

    def test_member_yang_sudah_lengkap_tidak_mengirim_apa_apa_saat_muat(self):
        r = self.run_js(display=True, member=True, server={"size": "large", "density": "compact", "motion": "1", "contrast": "0"})
        self.assertEqual(r["fetches"], [])

    def test_member_reset_mengirim_nilai_bawaan_eksplisit(self):
        r = self.run_js(display=True, member=True, server={"size": "xlarge", "density": "compact", "motion": "1", "contrast": "0"},
                        steps=[["data-display-reset", None]])
        # Hanya nilai yang berubah yang dikirim: kontras di akun sudah mati, jadi tidak ikut.
        self.assertEqual(r["fetches"][-1]["body"], {"text_size": "normal", "density": "comfortable", "reduce_motion": False})

    # ---- Kontras tinggi ----
    def test_kontras_tinggi_diterapkan_dan_tersimpan_di_perangkat(self):
        r = self.run_js(display=True, steps=[["data-display-contrast", None]])
        a = r["after"]
        self.assertEqual(a["attrs"]["data-contrast"], "high")
        self.assertTrue(json.loads(a["store"]["dke:prefs"])["highContrast"])
        self.assertEqual(r["fetches"], [])                                       # Guest tidak memanggil API

    def test_kontras_tinggi_dari_perangkat_diterapkan_sebelum_render(self):
        r = self.run_js(local={"dke:prefs": json.dumps({"highContrast": True})})
        self.assertEqual(r["attrs"]["data-contrast"], "high")

    def test_kontras_tinggi_member_dikirim_ke_kolom_high_contrast(self):
        r = self.run_js(display=True, member=True, server={"size": "normal", "density": "comfortable", "motion": "0", "contrast": "0"},
                        steps=[["data-display-contrast", None]])
        self.assertEqual([f["body"] for f in r["fetches"]], [{"high_contrast": True}])

    def test_kontras_tinggi_dari_akun_mengalahkan_perangkat(self):
        r = self.run_js(member=True, server={"contrast": "1"}, local={"dke:prefs": json.dumps({"highContrast": False})})
        self.assertEqual(r["attrs"]["data-contrast"], "high")


if __name__ == "__main__":
    unittest.main()

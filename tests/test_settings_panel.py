"""Tes panel Pengaturan terpadu (desktop dan mobile): satu komponen, kategori, tanpa kontrol ganda, keyboard, penyimpanan.

Jalankan dari akar proyek:   python -m unittest tests.test_settings_panel -v
Perilaku visual (panel samping vs lembar bawah, fokus, sentuh) diuji manual: docs/UJI_MANUAL_PENGATURAN.md

Dua lapis:
1. Server (Flask test client) dan berkas: dialog + halaman /pengaturan, kategori, id unik, jalan pintas, CSS, PWA.
2. Eksekusi nyata settings.js di Node dengan DOM tiruan (dilewati bila Node tidak ada): buka/tutup dialog, fokus kembali,
   panah keyboard pada pilihan tunggal, halaman awal ke API (dan dibatalkan bila gagal), Kembalikan ke bawaan.
"""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "app", "static", "js")

CONTROLS = ("data-display-theme", "data-display-size", "data-display-density", "data-display-motion",
            "data-display-contrast", "data-view-toggle", "data-landing-option")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class SettingsPanelServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        db = os.path.join(self.tmp, "t.db")
        conn = sqlite3.connect(db)
        conn.executescript(read("schema.sql"))
        conn.execute("INSERT INTO users (id, full_name, email, password_hash) VALUES (1, 'Demo', 'demo@dke.test', ?)",
                     (generate_password_hash("Demo12345"),))
        conn.execute("INSERT INTO user_settings (user_id, theme, view_mode, landing_mode) VALUES (1, 'system', 'desktop', 'launcher')")
        conn.commit()
        conn.close()
        self.app = create_app({"TESTING": True, "DATABASE": db, "SECRET_KEY": "t"})
        self.guest = self.app.test_client()
        self.member = self.app.test_client()
        with self.member.session_transaction() as s:
            s["user_id"] = 1

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def html(self, client, path="/"):
        r = client.get(path)
        self.assertEqual(r.status_code, 200, path)
        return r.get_data(as_text=True)

    def dialog(self, client, path="/"):
        html = self.html(client, path)
        self.assertEqual(html.count("<dialog"), 1, path)
        return html[html.index("<dialog"):html.index("</dialog>")]

    # ---- struktur ----
    def test_kategori_berurutan_tampilan_aksesibilitas_navigasi(self):
        for client in (self.guest, self.member):
            d = self.dialog(client)
            titles = re.findall(r'class="settings-section-title">([^<]+)<', d)
            self.assertEqual(titles, ["Tampilan", "Aksesibilitas", "Tata letak dan navigasi"])

    def test_ukuran_teks_pindah_dari_tombol_t_ke_pengaturan(self):
        d = self.dialog(self.guest)
        self.assertEqual(d.count('data-display-size='), 4)
        head = self.html(self.guest)
        head = head[head.index("<header"):head.index("</header>")]
        self.assertNotIn("data-display-size", head)
        self.assertNotIn('d="M4 7V4h16v3"', head)              # ikon "T"

    def test_tema_kerapatan_dan_animasi_tetap_ada(self):
        d = self.dialog(self.guest)
        for needle in ('data-display-theme="light"', 'data-display-theme="dark"', 'data-display-theme="system"',
                       'data-display-density="comfortable"', 'data-display-density="compact"', "data-display-motion"):
            self.assertEqual(d.count(needle), 1, needle)
        for label in ("Terang", "Gelap", "Ikuti perangkat", "Nyaman", "Ringkas", "Kurangi animasi"):
            self.assertIn(label, d)

    def test_preferensi_tambahan_kontras_tampilan_mobile_dan_halaman_awal(self):
        guest, member = self.dialog(self.guest), self.dialog(self.member)
        for d in (guest, member):
            self.assertEqual(d.count("data-display-contrast"), 1)
            self.assertEqual(d.count("data-view-toggle"), 1)
        self.assertNotIn("data-landing-option", guest)                 # tanpa akun, halaman awal tidak berarti
        self.assertIn("Masuk untuk memilih halaman", guest)
        self.assertEqual(member.count("data-landing-option"), 2)
        self.assertIn("Tersimpan di akun Anda", member)
        self.assertIn("Tersimpan di perangkat ini.", guest)

    def test_halaman_awal_tercermin_di_dialog(self):
        with sqlite3.connect(self.app.config["DATABASE"]) as conn:
            conn.execute("UPDATE user_settings SET landing_mode = 'last_module' WHERE user_id = 1")
        d = self.dialog(self.member)
        self.assertRegex(d, r'aria-checked="true" data-landing-option="last_module"')
        self.assertRegex(d, r'aria-checked="false" data-landing-option="launcher"')

    # ---- tanpa duplikat ----
    def test_kontrol_hanya_ada_di_dialog_pada_semua_halaman(self):
        paths = ("/", "/aplikasi", "/cari", "/infosys/", "/infosys/login", "/forum/", "/elearning/")
        for client in (self.guest, self.member):
            for path in paths:
                response = client.get(path)
                if response.status_code == 302:        # Member yang membuka /infosys/login dialihkan ke Akun
                    continue
                self.assertEqual(response.status_code, 200, path)
                html = response.get_data(as_text=True)
                if "<dialog" not in html:
                    continue
                outside = html[:html.index("<dialog")] + html[html.index("</dialog>"):]
                for control in CONTROLS + ("display-fab", "display-panel", "data-theme-option", "data-theme-toggle"):
                    self.assertNotIn(control, outside, f"{control} di luar dialog pada {path}")

    def test_id_unik_di_halaman_dengan_dialog(self):
        for client in (self.guest, self.member):
            for path in ("/", "/pengaturan", "/infosys/"):
                ids = re.findall(r'\bid="([^"]+)"', self.html(client, path))
                self.assertEqual(sorted(ids), sorted(set(ids)), path)

    # ---- halaman /pengaturan ----
    def test_halaman_pengaturan_memuat_panel_yang_sama_tanpa_dialog(self):
        for client in (self.guest, self.member):
            html = self.html(client, "/pengaturan")
            self.assertIn("data-settings-page", html)
            self.assertNotIn("<dialog", html)                           # tidak ada salinan kedua kontrol
            for control in ("data-display-theme", "data-display-size", "data-display-density", "data-display-motion",
                            "data-display-contrast", "data-view-toggle"):
                self.assertIn(control, html)
            self.assertEqual(html.count("data-display-size="), 4)
            self.assertEqual(html.count("data-display-reset"), 1)
            self.assertIn("<title>Pengaturan · DKE</title>", html)

    def test_halaman_pengaturan_masuk_hierarki_navigasi(self):
        html = self.html(self.guest, "/pengaturan")
        self.assertIn("Beranda", html[html.index('<main'):])           # breadcrumb/tombol Kembali ke Beranda

    def test_pemicu_pengaturan_menaut_ke_halaman_cadangan(self):
        for client in (self.guest, self.member):
            html = self.html(client, "/")
            triggers = re.findall(r'<a href="/pengaturan"[^>]*data-settings-open[^>]*>', html)
            self.assertGreaterEqual(len(triggers), 2)                   # bilah atas (desktop) dan Menu lainnya (sempit)
            for t in triggers:
                self.assertIn('aria-haspopup="dialog"', t)

    def test_akun_hanya_punya_jalan_pintas(self):
        html = self.html(self.member, "/infosys/")
        self.assertIn("Buka Pengaturan", html)
        self.assertNotIn("display-settings-section", html)

    def test_beranda_tanpa_bagian_landing_sendiri(self):
        self.assertNotIn("data-landing-section", self.html(self.member, "/"))

    # ---- berkas ----
    def test_berkas_lama_dihapus(self):
        for name in ("display_fab.html", "display_panel.html", "display_panel_body.html", "display_settings_section.html"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, "app", "templates", "_components", name)), name)
        self.assertFalse(os.path.exists(os.path.join(JS, "launcher.js")))

    def test_settings_js_dilayani_dan_masuk_precache(self):
        self.assertEqual(self.guest.get("/static/js/settings.js").status_code, 200)
        from app.pwa import precache_urls
        self.assertIn("/static/js/settings.js", precache_urls(self.app))

    def test_pengaturan_dikenali_pwa_tanpa_data_akun(self):
        r = self.guest.get("/pengaturan")
        self.assertNotIn("demo@dke.test", r.get_data(as_text=True))

    def test_css_panel_samping_desktop_dan_lembar_bawah_mobile(self):
        css = read("app", "static", "css", "custom.css")
        self.assertIn(".settings-dialog", css)
        self.assertRegex(css, r"@media \(min-width: 768px\) \{\s*html:not\(\[data-view='mobile'\]\) \.settings-sheet")
        self.assertIn("border-radius: 1rem 1rem 0 0", css)                 # lembar bawah = bawaan layar sempit dan Mobile View
        self.assertIn("html[data-reduce-motion='1'] .settings-sheet { animation: none; }", css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("html.dark[data-contrast='high']", css)
        self.assertIn("::backdrop", css)

    def test_glosarium_dan_tek_memuat_istilah_baru(self):
        g = read("docs", "GLOSARIUM_TEKS.md")
        for term in ("Pengaturan", "Kontras tinggi", "Tampilan Mobile", "Saat membuka DKE"):
            self.assertIn(term, g)

    def test_keluar_dari_dialog_tidak_butuh_javascript_untuk_tautan(self):
        """Tanpa JavaScript tombol Pengaturan tetap tautan biasa ke /pengaturan (bukan tombol mati)."""
        html = self.html(self.guest, "/")
        self.assertRegex(html, r'<a href="/pengaturan" class="tb-btn dke-hide-mobile" data-settings-open')


HARNESS = r"""
const fs = require('fs'), vm = require('vm');
const dir = process.argv[2];
const sc = JSON.parse(process.argv[3]);
const log = { fetches: [], toasts: [], focus: [], clicks: [], prevented: 0, views: [], classes: [] };

function match(el, sel) {
  return sel.split(',').some(part => {
    const groups = part.trim().match(/\[[^\]]+\]/g);
    if (!groups || groups.join('') !== part.trim()) return false;
    return groups.every(g => {
      const m = g.match(/^\[([a-z-]+)(?:="([^"]*)")?\]$/);
      return m && m[1] in el.attrs && (m[2] === undefined || el.attrs[m[1]] === m[2]);
    });
  });
}
function el(name, attrs, parent) {
  const e = { name, attrs: Object.assign({}, attrs), parent: parent || null, dataset: {}, children: [], tabIndex: 0,
    isConnected: true, offsetParent: {} };
  Object.keys(e.attrs).forEach(k => {
    const camel = k.replace(/^data-/, '').replace(/-([a-z])/g, (_, c) => c.toUpperCase());
    if (k.startsWith('data-')) e.dataset[camel] = e.attrs[k];
  });
  e.getAttribute = k => (k in e.attrs ? e.attrs[k] : null);
  e.setAttribute = (k, v) => { e.attrs[k] = String(v); };
  e.hasAttribute = k => k in e.attrs;
  e.closest = sel => { for (let n = e; n; n = n.parent) if (match(n, sel)) return n; return null; };
  e.focus = () => { log.focus.push(name); doc.activeName = name; };
  e.click = () => { log.clicks.push(name); fire('click', { target: e, preventDefault() { log.prevented++; } }); };
  if (parent) parent.children.push(e);
  return e;
}
const listeners = {};
function fire(type, ev) { (listeners[type] || []).forEach(fn => fn(ev)); }

const all = [];
function add(e) { all.push(e); return e; }

const htmlAttrs = { 'data-member': sc.member ? '1' : '0', 'data-settings-url': '/api/settings/global' };
const html = el('html', htmlAttrs);
html.classList = { add: c => log.classes.push('+' + c), remove: c => log.classes.push('-' + c) };

const dialogListeners = {};
const dialog = add(el('dialog', { 'data-settings-dialog': '' }));
dialog.open = false;
dialog.showModal = () => { dialog.open = true; };
dialog.close = () => { dialog.open = false; (dialogListeners.close || []).forEach(fn => fn()); };
dialog.addEventListener = (t, fn) => { (dialogListeners[t] = dialogListeners[t] || []).push(fn); };

const opener = add(el('opener', { 'data-settings-open': '', 'aria-expanded': 'false' }));
const closeBtn = add(el('close', { 'data-settings-close': '' }, dialog));
const resetBtn = add(el('reset', { 'data-settings-reset': '' }, dialog));

function group(prefix, labels, checked) {
  const g = add(el(prefix + '-group', { role: 'radiogroup' }, dialog));
  const radios = labels.map((l, i) => add(el(prefix + '-' + l, { role: 'radio', 'aria-checked': String(i === checked) }, g)));
  g.radios = radios;
  return g;
}
const groups = [group('size', ['small', 'normal', 'large', 'xlarge'], 1)];
const landing = group('landing', ['launcher', 'last_module'], 0);
landing.radios.forEach((r, i) => { r.attrs['data-landing-option'] = ['launcher', 'last_module'][i]; r.dataset.landingOption = ['launcher', 'last_module'][i]; });
groups.push(landing);
if (sc.page) add(el('page', { 'data-settings-page': '' }));

function sel(s) { return all.filter(e => match(e, s)); }
const doc = {
  documentElement: html,
  querySelector: s => sel(s)[0] || null,
  querySelectorAll: s => {
    if (s === '[role="radiogroup"]') return groups;
    return sel(s);
  },
  addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
  activeName: null
};
groups.forEach(g => { g.querySelectorAll = s => (s === '[role="radio"]' ? g.radios : []); });
dialog.querySelector = s => (s.includes('aria-checked="true"') ? (all.filter(e => e.attrs.role === 'radio' && e.attrs['aria-checked'] === 'true')[0] || null) : closeBtn);

const win = {
  document: doc,
  setTimeout: (fn) => { fn(); return 0; },
  fetch: (u, o) => { log.fetches.push({ u, body: JSON.parse(o.body) });
                     return Promise.resolve(sc.fail ? { ok: false, status: sc.fail } : { ok: true }); },
  toast: (m, t) => log.toasts.push([m, t]),
  DKE: { switcher: { closeAll() {} }, prefs: { setView: v => log.views.push(v) } }
};
win.window = win;
vm.runInContext(fs.readFileSync(dir + '/settings.js', 'utf8'), vm.createContext(win));

const tick = () => new Promise(r => setTimeout(r, 0));
(async () => {
  for (const step of sc.steps) {
    const kind = step[0];
    if (kind === 'click') {
      const target = all.filter(e => e.name === step[1])[0];
      const ev = Object.assign({ target, button: 0, detail: 1, preventDefault() { log.prevented++; } }, step[2] || {});
      if (target.closest('[data-settings-dialog]')) (dialogListeners.click || []).forEach(fn => fn(ev));   // gelembung: dialog dulu, lalu document
      fire('click', ev);
    } else if (kind === 'key') {
      const target = all.filter(e => e.name === step[1])[0];
      fire('keydown', { key: step[2], target, preventDefault() { log.prevented++; } });
    } else if (kind === 'dialogClose') {
      dialog.close();
    }
    await tick();
  }
  await tick();
  const checked = {};
  groups.forEach(g => { checked[g.name] = g.radios.map(r => r.attrs['aria-checked']); });
  console.log(JSON.stringify({ log, open: dialog.open, expanded: opener.attrs['aria-expanded'], checked,
                               tab: groups.map(g => g.radios.map(r => r.tabIndex)) }));
})().catch(err => { console.error(err); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "Node tidak terpasang")
class SettingsJsBehaviourTests(unittest.TestCase):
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

    def test_pemicu_membuka_dialog_dan_menahan_navigasi(self):
        r = self.run_js(steps=[["click", "opener"]])
        self.assertTrue(r["open"])
        self.assertEqual(r["expanded"], "true")
        self.assertEqual(r["log"]["prevented"], 1)                 # tautan /pengaturan tidak diikuti
        self.assertIn("+settings-open", r["log"]["classes"])        # latar tidak bergulir

    def test_tombol_tutup_menutup_dan_fokus_kembali_ke_pemicu(self):
        r = self.run_js(steps=[["click", "opener"], ["click", "close"]])
        self.assertFalse(r["open"])
        self.assertEqual(r["expanded"], "false")
        self.assertEqual(r["log"]["focus"][-1], "opener")
        self.assertIn("-settings-open", r["log"]["classes"])

    def test_esc_dan_penutupan_asli_dialog_juga_mengembalikan_fokus(self):
        r = self.run_js(steps=[["click", "opener"], ["dialogClose"]])           # Esc memicu event close pada <dialog>
        self.assertEqual(r["log"]["focus"][-1], "opener")
        self.assertEqual(r["expanded"], "false")

    def test_klik_di_latar_menutup(self):
        r = self.run_js(steps=[["click", "opener"], ["click", "dialog"]])      # target = dialog sendiri = latar
        self.assertFalse(r["open"])

    def test_di_halaman_pengaturan_tautan_dibiarkan_bekerja(self):
        r = self.run_js(page=True, steps=[["click", "opener"]])
        self.assertFalse(r["open"])
        self.assertEqual(r["log"]["prevented"], 0)

    def test_tautan_dengan_ctrl_atau_klik_tengah_tidak_dicegat(self):
        r = self.run_js(steps=[["click", "opener", {"ctrlKey": True}]])
        self.assertFalse(r["open"])
        self.assertEqual(r["log"]["prevented"], 0)

    def test_fokus_awal_pada_pilihan_aktif(self):
        r = self.run_js(steps=[["click", "opener"]])
        self.assertEqual(r["log"]["focus"][0], "size-normal")

    def test_panah_memindahkan_dan_memilih(self):
        r = self.run_js(steps=[["key", "size-normal", "ArrowRight"], ["key", "size-large", "End"],
                               ["key", "size-xlarge", "ArrowRight"], ["key", "size-small", "ArrowLeft"]])
        self.assertEqual(r["log"]["clicks"], ["size-large", "size-xlarge", "size-small", "size-xlarge"])   # melingkar

    def test_tab_hanya_berhenti_di_pilihan_aktif(self):
        r = self.run_js(steps=[["click", "opener"]])
        self.assertEqual(r["tab"][0], [-1, 0, -1, -1])
        self.assertEqual(r["tab"][1], [0, -1])

    def test_halaman_awal_member_dikirim_ke_api(self):
        r = self.run_js(member=True, steps=[["click", "landing-last_module"]])
        self.assertEqual(r["log"]["fetches"], [{"u": "/api/settings/global", "body": {"landing_mode": "last_module"}}])
        self.assertEqual(r["checked"]["landing-group"], ["false", "true"])
        self.assertEqual(r["log"]["toasts"][-1][1], "success")

    def test_halaman_awal_dibatalkan_bila_gagal_simpan(self):
        r = self.run_js(member=True, fail=500, steps=[["click", "landing-last_module"]])
        self.assertEqual(r["checked"]["landing-group"], ["true", "false"])
        self.assertEqual(r["log"]["toasts"][-1][1], "error")

    def test_sesi_berakhir_memberi_pesan_masuk_lagi(self):
        r = self.run_js(member=True, fail=401, steps=[["click", "landing-last_module"]])
        self.assertIn("Masuk lagi", r["log"]["toasts"][-1][0])

    def test_guest_tidak_memanggil_api(self):
        r = self.run_js(member=False, steps=[["click", "landing-last_module"]])
        self.assertEqual(r["log"]["fetches"], [])

    def test_kembalikan_ke_bawaan_juga_menutup_tampilan_mobile_dan_halaman_awal(self):
        r = self.run_js(member=True, steps=[["click", "landing-last_module"], ["click", "reset"]])
        self.assertEqual(r["log"]["views"], ["desktop"])
        self.assertEqual([f["body"] for f in r["log"]["fetches"]], [{"landing_mode": "last_module"}, {"landing_mode": "launcher"}])


if __name__ == "__main__":
    unittest.main()

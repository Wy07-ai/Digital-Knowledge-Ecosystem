"""Tes tombol mengambang Pengaturan tampilan (Issue 6).

Jalankan dari akar proyek:   python -m unittest tests.test_display_fab -v
Perilaku visual (posisi, jendela pendek, mobile) diuji manual: docs/UJI_MANUAL_PENGATURAN_MENGAMBANG.md
"""
import os
import re
import shutil
import sqlite3
import tempfile
import unittest

from app import create_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class DisplayFabTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        db = os.path.join(self.tmp, "t.db")
        conn = sqlite3.connect(db)
        conn.executescript(read("schema.sql"))
        conn.commit()
        conn.close()
        self.client = create_app({"TESTING": True, "DATABASE": db, "SECRET_KEY": "t"}).test_client()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fab(self, path="/"):
        html = self.client.get(path).get_data(as_text=True)
        start = html.find('<div class="display-fab"')
        self.assertGreaterEqual(start, 0, f"tombol mengambang tidak ada di {path}")
        end = html.index("Kembalikan ke bawaan", start)
        return html, html[start:end]

    def test_ada_di_semua_aplikasi(self):
        for path in ("/", "/apps", "/portal/", "/forum/", "/elearning/", "/etutorial/", "/ecommerce/", "/infosys/login"):
            r = self.client.get(path)
            if r.status_code != 200:
                continue
            self.assertIn("display-fab-btn", r.get_data(as_text=True), path)

    def test_aksesibilitas_tombol(self):
        _, fab = self.fab()
        self.assertIn('aria-label="Pengaturan tampilan"', fab)
        self.assertIn('aria-expanded="false"', fab)
        self.assertIn('aria-controls="display-fab-panel"', fab)
        self.assertIn("data-popover-focus", fab)
        self.assertIn("data-popover-toggle", fab)

    def test_panel_berisi_semua_pengaturan_issue_5(self):
        _, fab = self.fab()
        for needle in ('data-display-size="small"', 'data-display-size="xlarge"', 'data-display-theme="dark"',
                       'data-display-density="compact"', "data-display-motion", "data-display-reset"):
            self.assertIn(needle, fab)

    def test_id_unik_tidak_bentrok_dengan_panel_bilah_atas(self):
        html, _ = self.fab()
        ids = re.findall(r'\bid="([^"]+)"', html)
        dup = {i for i in ids if ids.count(i) > 1}
        self.assertEqual(dup, set())
        self.assertIn('id="display-panel"', html)          # panel bilah atas (dipakai Mobile View) tetap ada

    def test_css_desktop_saja_dan_tidak_terpotong(self):
        css = read("app", "static", "css", "custom.css")
        self.assertIn(".display-fab { display: none; }", css)
        self.assertIn("(min-width: 768px)", css[css.index("9b. Tombol mengambang"):])
        self.assertIn("html:not([data-view='mobile']) .display-fab", css)
        fab = css[css.index(".display-fab-panel {"):]
        fab = fab[:fab.index("}")]
        self.assertIn("max-height", fab)
        self.assertIn("overflow-y: auto", fab)

    def test_switcher_memindahkan_fokus_dan_mengembalikannya(self):
        js = read("app", "static", "js", "switcher.js")
        self.assertIn("data-popover-focus", js)
        self.assertIn("focusTargetOf", js)


if __name__ == "__main__":
    unittest.main()

"""Skala tipografi dan target sentuh mobile (token --fs-*, docs/SKALA_MOBILE.md).

Tes statis (tanpa peramban): memeriksa token, pemetaan Tailwind, lantai ukuran, dan bahwa aturan Beranda tidak
lagi tersarang di @media (hover: hover). Pemeriksaan di peramban pada 320/360/390/414 px: scripts/audit_mobile.py.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSS = open(os.path.join(ROOT, "app", "static", "css", "custom.css"), encoding="utf-8").read()
TW = open(os.path.join(ROOT, "tailwind.config.js"), encoding="utf-8").read()


def rem(v):
    return float(v.replace("rem", "")) * 16


def tokens(block):
    return {k: v.strip() for k, v in re.findall(r"(--fs-[a-z-]+):\s*([^;]+);", block)}


def media_block(header):
    i = CSS.index(header)
    j = CSS.index("{", i)
    depth, k = 0, j
    while True:
        depth += CSS[k] == "{"
        depth -= CSS[k] == "}"
        if depth == 0:
            return CSS[j + 1:k]
        k += 1


class SkalaMobileTest(unittest.TestCase):
    def setUp(self):
        self.base = tokens(re.search(r"/\* -+ 1b\..*?\*/\s*:root \{(.*?)\n\}", CSS, re.S).group(1))
        self.mobile = dict(self.base, **tokens(media_block("@media (max-width: 767px) {\n  :root")))
        self.mobile_view = dict(self.base, **tokens(re.search(r"html\[data-view='mobile'\] \{(.*?)\n\}", CSS, re.S).group(1)))

    def test_semua_token_skala_ada(self):
        for name in ("display-xl", "display", "title", "title-sm", "heading", "subtitle", "body", "ui", "small",
                     "label", "caption", "micro", "read"):
            self.assertIn(f"--fs-{name}", self.base)

    def test_lantai_ukuran_mobile(self):
        for scale in (self.mobile, self.mobile_view):
            self.assertGreaterEqual(rem(scale["--fs-small"]), 14, "teks isi sekunder minimal 14 px")
            self.assertGreaterEqual(rem(scale["--fs-body"]), 14)
            self.assertGreaterEqual(rem(scale["--fs-ui"]), 14)
            self.assertGreaterEqual(rem(scale["--fs-read"]), 15)
            for t in ("label", "caption", "micro"):
                self.assertGreaterEqual(rem(scale[f"--fs-{t}"]), 11, f"label {t} minimal 11 px")

    def test_label_navigasi_bawah_minimal_11_12_px(self):
        self.assertIn("font-size: var(--fs-nav-label)", CSS)
        self.assertRegex(CSS, r"--fs-nav-label:\s*var\(--fs-caption\)")
        self.assertGreaterEqual(rem(self.mobile["--fs-caption"]), 12)

    def test_skala_mobile_lebih_kecil_dari_desktop_untuk_judul(self):
        for t in ("display-xl", "display", "title", "title-sm", "heading", "subtitle", "body"):
            self.assertLess(rem(self.mobile[f"--fs-{t}"]), rem(self.base[f"--fs-{t}"]), t)

    def test_hierarki_mobile_berurutan(self):
        order = ["display-xl", "display", "title", "title-sm", "heading", "subtitle", "body", "small", "label", "caption", "micro"]
        sizes = [rem(self.mobile[f"--fs-{t}"]) for t in order]
        self.assertEqual(sizes, sorted(sizes, reverse=True))

    def test_mobile_view_sama_dengan_layar_sempit(self):
        for k, v in self.mobile.items():
            self.assertEqual(self.mobile_view.get(k), v, k)

    def test_tailwind_memetakan_ukuran_ke_token(self):
        for cls, tok in (("xs", "caption"), ("sm", "small"), ("base", "body"), ("lg", "subtitle"), ("xl", "heading"),
                         ("'2xl'", "title-sm"), ("'3xl'", "title"), ("'4xl'", "display"), ("'5xl'", "display-xl"),
                         ("'2xs'", "micro")):
            self.assertRegex(TW, rf"{cls}:\s*\['var\(--fs-{tok}\)'")

    def test_tidak_ada_ukuran_teks_acak_di_templat_dan_js(self):
        found = []
        for base in ("templates", os.path.join("static", "js")):
            for folder, _, files in os.walk(os.path.join(ROOT, "app", base)):
                for f in files:
                    if f.endswith((".html", ".js")):
                        with open(os.path.join(folder, f), encoding="utf-8") as fh:
                            text = fh.read()
                        for m in re.finditer(r"text-\[[0-9.]+(px|rem|em)\]", text):
                            found.append(f"{f}: {m.group(0)}")
        self.assertEqual(found, [], "Pakai kelas skala (text-2xs ... text-5xl), bukan ukuran acak")

    def test_font_size_literal_di_css_tidak_di_bawah_lantai(self):
        bad = [v for v in re.findall(r"font-size:\s*([\d.]+)rem", CSS) if float(v) * 16 < 11]
        self.assertEqual(bad, [])
        self.assertEqual(re.findall(r"font-size:\s*\d+(?:\.\d+)?px", CSS), [])

    def test_aturan_beranda_tidak_tersarang_di_blok_hover(self):
        for m in re.finditer(r"@media \(hover: hover\) \{", CSS):
            depth, k = 0, m.end() - 1
            while True:
                depth += CSS[k] == "{"
                depth -= CSS[k] == "}"
                if depth == 0:
                    break
                k += 1
            body = CSS[m.end():k]
            for sel in (".home-eyebrow", ".home-section-heading", ".page-title", ".home-apps", ".empty-state"):
                self.assertNotIn(sel + " ", body, f"{sel} harus berlaku di layar sentuh juga")

    def test_tombol_banner_mobile_ringkas_dan_tetap_44px(self):
        body = re.search(re.escape("html[data-view='mobile'] .hero-slide-cta") + r" \{([^}]*)\}", CSS).group(1)
        self.assertIn("min-height: 44px", body)
        self.assertIn("width: auto", body)
        m = media_block("@media (max-width: 767px) {\n  .hero-carousel.carousel-js .hero-carousel-track")
        self.assertRegex(m, r"\.hero-slide-cta \{ display: inline-flex; width: auto;")
        self.assertIn("font-size: var(--fs-small)", m)

    def test_target_sentuh_token_44(self):
        self.assertRegex(CSS, r"--tap:\s*44px")
        for sel in (".btn {", ".chip {", ".ecommerce-nav-link {", ".el-nav-link {", ".fm-seg a {"):
            i = CSS.index(sel)
            self.assertIn("min-height: var(--tap)", CSS[i:i + 400], sel)

    def test_form_16px_di_layar_sempit(self):
        self.assertRegex(media_block("@media (max-width: 767px) {\n  input:not"), r"font-size: 1rem !important")

    def test_label_aplikasi_topbar_tampil_utuh_di_ponsel(self):
        """Sebelumnya label disembunyikan (sr-only) karena terpotong menjadi "Be...". Kini ruangnya dibebaskan
        (Menu lainnya), jadi label harus tampil; aturan lengkapnya dijaga tests/test_topbar_mobile.py."""
        self.assertNotRegex(CSS, r"\.topbar-current > \.truncate \{\s*position: absolute; width: 1px")
        self.assertIn("-webkit-line-clamp: 2", CSS)


if __name__ == "__main__":
    unittest.main()

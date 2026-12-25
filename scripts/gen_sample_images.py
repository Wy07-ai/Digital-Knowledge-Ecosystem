#!/usr/bin/env python3
"""Buat gambar SVG lokal (karya sendiri) untuk produk, kelas, dan artikel contoh."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import seed  # noqa: E402

COLORS = ["#1e3a8a", "#0f766e", "#7c2d12", "#5b21b6", "#9d174d", "#14532d", "#334155", "#854d0e"]
MOTIFS = {
    "course": '<rect x="190" y="70" width="260" height="170" rx="14"/><path d="M290 120l70 35-70 35z"/>',
    "ebook": '<path d="M320 100q-55-35-125-18v145q70-17 125 18 55-35 125-18V82q-70-17-125 18v145"/>',
    "template": '<rect x="180" y="65" width="280" height="190" rx="14"/><path d="M180 112h280M270 112v143M295 150h130M295 190h90"/>',
    "article": '<rect x="220" y="55" width="200" height="220" rx="12"/><path d="M250 105h140M250 145h140M250 185h90"/>',
}


def make(folder, slug, kind, i):
    # Label diambil dari slug agar tiap gambar berbeda; sudut kiri bawah dibiarkan tenang untuk teks kartu.
    label = slug.replace("kursus-", "").replace("-", " ")[:30]
    out = ROOT / "app/static/img" / folder / f"{slug}.svg"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">'
        f'<rect width="640" height="360" fill="{COLORS[i % len(COLORS)]}"/>'
        f'<circle cx="{80 + i * 67 % 480}" cy="40" r="150" fill="#fff" opacity=".08"/>'
        f'<g fill="none" stroke="#fff" stroke-width="8" stroke-linejoin="round">{MOTIFS[kind]}</g>'
        + ('' if folder == 'kelas' else f'<text x="320" y="312" fill="#fff" font-family="sans-serif" font-size="24" text-anchor="middle">{label}</text>') +
        '</svg>\n', encoding="utf-8")


for i, p in enumerate(seed.PRODUCTS):
    make("produk", p[0], p[3], i)
for i, c in enumerate(seed.COURSES):
    make("kelas", c["slug"], "course", i + 3)
for i, a in enumerate(seed.ARTICLES):
    path = ROOT / f"app/static/img/portal/{a[0]}.svg"
    if not path.exists():
        make("portal", a[0], "article", i)

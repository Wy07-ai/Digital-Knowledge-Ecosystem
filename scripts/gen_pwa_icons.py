#!/usr/bin/env python3
"""Buat ulang ikon PNG PWA dari SVG sumber (opsional; butuh `pip install playwright` dan Chromium).

Hasil (di-commit, jadi menjalankan aplikasi tidak butuh skrip ini):
    app/static/img/pwa/icon-192.png, icon-512.png            (purpose any)
    app/static/img/pwa/icon-maskable-512.png                 (purpose maskable, area aman 80%)
    app/static/img/pwa/apple-touch-icon.png (180 px), favicon-32.png

Pemakaian:  python scripts/gen_pwa_icons.py
"""
import os
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "app", "static", "img", "pwa")
JOBS = [("icon.svg", "icon-192.png", 192), ("icon.svg", "icon-512.png", 512),
        ("icon-maskable.svg", "icon-maskable-512.png", 512),
        ("icon.svg", "apple-touch-icon.png", 180), ("icon.svg", "favicon-32.png", 32)]

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for src, out, size in JOBS:
        page = browser.new_page(viewport={"width": size, "height": size})
        svg = open(os.path.join(DIR, src), encoding="utf-8").read()
        page.set_content(f'<body style="margin:0;background:transparent">'
                         f'<div style="width:{size}px;height:{size}px">{svg.replace("width=\"512\" height=\"512\"", f"width=\"{size}\" height=\"{size}\"")}</div></body>')
        page.screenshot(path=os.path.join(DIR, out), omit_background=True)
        page.close()
    browser.close()
print("ikon dibuat di", DIR)

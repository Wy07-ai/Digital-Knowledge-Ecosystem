#!/usr/bin/env python3
"""Audit mobile DKE di peramban (opsional; butuh `pip install playwright` dan `playwright install chromium`).

Memuat semua halaman semua aplikasi pada lebar 320, 360, 390, dan 414 px (emulasi layar sentuh) sebagai Guest,
Member demo, dan admin, lalu melaporkan: geseran horizontal, teks di bawah 14 px, target sentuh < 44 px,
dan teks terpotong. Contoh:

    DKE_SECRET_KEY=x PORT=5055 python run.py &
    BASE=http://127.0.0.1:5055 DKE_ADMIN_PASSWORD=<sandi admin seed> python scripts/audit_mobile.py hasil.json

ID halaman (kelas 1/3, tutorial, artikel, thread, pesanan DKE-20261105-0001, percobaan kuis ATT) mengikuti `seed.py`;
`ATT` = id percobaan kuis milik akun demo (buat satu percobaan dulu). Ringkasan: lihat docs/SKALA_MOBILE.md.
"""
import json, sys, os
from playwright.sync_api import sync_playwright

BASE = os.environ.get("BASE", "http://127.0.0.1:5055")
WIDTHS = [320, 360, 390, 414]
OUT = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/audit/result.json"
ATT = os.environ.get("ATT", "3")

GUEST = ["/", "/aplikasi", "/cari", "/cari?q=python", "/infosys/login", "/infosys/register",
         "/ecommerce/", "/ecommerce/produk/ebook-latihan-soal-sql", "/ecommerce/keranjang",
         "/elearning/", "/elearning/kelas/1",
         "/etutorial/", "/etutorial/tutorial/dasar-git-commit-branch-merge",
         "/etutorial/tutorial/dasar-git-commit-branch-merge/langkah/2",
         "/portal/", "/portal/artikel/antarmuka-ramah-pengguna-prinsip-imk",
         "/forum/", "/forum/thread/3", "/forum/thread/1", "/halaman-tidak-ada", "/dev/ui-test"]
MEMBER = ["/", "/infosys/", "/infosys/profil", "/infosys/log", "/infosys/statistik", "/infosys/keamanan",
          "/ecommerce/keranjang", "/ecommerce/checkout", "/ecommerce/pesanan",
          "/ecommerce/pesanan/DKE-20261105-0001", "/ecommerce/pengaturan",
          "/elearning/kelas-saya", "/elearning/kelas/3", "/elearning/kelas/3/materi/1",
          "/elearning/kelas/3/kuis", f"/elearning/kelas/3/kuis/hasil/{ATT}", "/elearning/pengaturan",
          "/etutorial/tersimpan", "/etutorial/pengaturan", "/portal/pengaturan",
          "/forum/buat", "/forum/saya", "/forum/pengguna/3", "/forum/pengaturan"]
ADMIN = ["/infosys/admin"]

JS = r"""
() => {
  const vw = innerWidth;
  const res = {vw, scrollW: document.documentElement.scrollWidth, bodyScrollW: document.body.scrollWidth,
               small: [], targets: [], clipped: [], ellipsis: [], wide: []};
  const vis = el => { const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0'; };
  const sel = el => { let s = el.tagName.toLowerCase(); if (el.id) s += '#' + el.id;
    if (el.className && typeof el.className === 'string') s += '.' + el.className.trim().split(/\s+/).slice(0,4).join('.'); return s; };
  const all = document.querySelectorAll('body *');
  for (const el of all) {
    if (['SCRIPT','STYLE','NOSCRIPT','SVG','PATH'].includes(el.tagName.toUpperCase())) continue;
    if (!vis(el)) continue;
    // elemen di dalam <details> tertutup / dialog tertutup / hidden
    if (el.closest('[hidden], dialog:not([open])')) continue;
    let own = '';
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.textContent;
    own = own.replace(/\s+/g, ' ').trim();
    const cs = getComputedStyle(el);
    if (own && /[A-Za-z0-9]/.test(own)) {
      const fs = parseFloat(cs.fontSize);
      // dilewati bila offscreen sepenuhnya oleh sr-only (1px)
      const r = el.getBoundingClientRect();
      if (r.width > 2 && r.height > 2 && fs < 14) {
        res.small.push({fs: Math.round(fs*100)/100, text: own.slice(0, 60), len: own.length, sel: sel(el), tag: el.tagName});
      }
      res.small_all = res.small_all || {};
      res.small_all[Math.round(fs*100)/100] = (res.small_all[Math.round(fs*100)/100] || 0) + 1;
    }
    // area sentuh
    if (el.matches('a[href], button, input:not([type=hidden]):not([type=radio]):not([type=checkbox]), select, textarea, summary, [role=button], [role=tab], label.cursor-pointer')) {
      const r = el.getBoundingClientRect();
      // tautan sebaris dalam paragraf dikecualikan (WCAG 2.5.8 pengecualian inline)
      const inline = el.matches('a') && cs.display === 'inline' && el.closest('p, li, dd, td, span, h1, h2, h3, div') && el.parentElement && getComputedStyle(el.parentElement).display !== 'flex' && getComputedStyle(el.parentElement).display !== 'grid' && el.parentElement.textContent.trim().length > el.textContent.trim().length + 3;
      const af = getComputedStyle(el, '::after');   // area sentuh diperluas lewat ::after (lencana, penulis, kartu klikable)
      const ext = af.content !== 'none' && af.position === 'absolute' && parseFloat(af.width) >= 43.5 && parseFloat(af.height) >= 43.5;
      if (!ext && (r.width < 43.5 || r.height < 43.5) && !el.closest('.sr-only') && !(el.className && String(el.className).includes('skip-link'))) {
        res.targets.push({w: Math.round(r.width), h: Math.round(r.height), text: (el.innerText || el.getAttribute('aria-label') || el.value || '').trim().slice(0, 40), sel: sel(el), inline});
      }
    }
    // teks terpotong
    const ox = cs.overflowX, oy = cs.overflowY;
    if ((ox === 'hidden' || ox === 'clip' || oy === 'hidden' || oy === 'clip') && own) {
      const clipX = el.scrollWidth > el.clientWidth + 1;
      const clipY = el.scrollHeight > el.clientHeight + 1;
      if (clipX || clipY) {
        const lc = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
        const rec = {text: (el.innerText||'').trim().slice(0,70), sel: sel(el), sw: el.scrollWidth, cw: el.clientWidth, sh: el.scrollHeight, ch: el.clientHeight, ellipsis: cs.textOverflow === 'ellipsis', clamp: lc};
        if (cs.textOverflow === 'ellipsis' || lc) res.ellipsis.push(rec); else res.clipped.push(rec);
      }
    }
    // elemen yang melewati tepi kanan viewport
    const r2 = el.getBoundingClientRect();
    if (r2.right > vw + 1 && !el.closest('.cp-tabs, pre, .overflow-x-auto, .hero-carousel-track, [class*=overflow-x]') ) {
      res.wide.push({sel: sel(el), right: Math.round(r2.right), text: (el.innerText||'').trim().slice(0,40)});
    }
  }
  return res;
}
"""

def login(page, email, pw):
    page.goto(BASE + "/infosys/login")
    page.fill('input[name=email]', email)
    page.fill('input[name=password]', pw)
    page.click('button[data-submit]')
    page.wait_for_load_state("networkidle")

def run(ctxs, pages, label, results):
    for w in WIDTHS:
        ctx = ctxs[w]
        page = ctx.new_page()
        for path in pages:
            try:
                page.goto(BASE + path, wait_until="networkidle")
            except Exception as e:
                results.append({"role": label, "w": w, "path": path, "error": str(e)}); continue
            page.add_style_tag(content="*{animation:none!important;transition:none!important}")
            page.wait_for_timeout(120)
            r = page.evaluate(JS)
            r.update({"role": label, "w": w, "path": path, "status_url": page.url.replace(BASE, "")})
            results.append(r)
        page.close()

with sync_playwright() as p:
    b = p.chromium.launch()
    results = []
    for label, pages, creds in [("guest", GUEST, None), ("member", MEMBER, ("demo@dke.test", "Demo12345")),
                                ("admin", ADMIN, ("admin@dke.test", os.environ["DKE_ADMIN_PASSWORD"]))]:
        ctxs = {}
        for w in WIDTHS:
            ctx = b.new_context(viewport={"width": w, "height": 800}, device_scale_factor=2, has_touch=True, is_mobile=True)
            if creds:
                pg = ctx.new_page(); login(pg, *creds); pg.close()
            ctxs[w] = ctx
        run(ctxs, pages, label, results)
        for c in ctxs.values(): c.close()
    json.dump(results, open(OUT, "w"), ensure_ascii=False)
    b.close()
print("ok", len(results))

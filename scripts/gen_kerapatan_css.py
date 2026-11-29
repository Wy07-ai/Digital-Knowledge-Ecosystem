#!/usr/bin/env python3
"""Hasilkan blok CSS "Ringkas" (kerapatan) dari utilitas jarak yang ada di tailwind.css.

Tailwind memakai satuan rem tetap, jadi kerapatan tidak bisa diatur lewat satu variabel tanpa membangun
ulang CSS. Skrip ini membaca kelas jarak yang SUDAH ada (p-*, px-*, py-*, pt/pb/pl/pr-*, gap-*, gap-x/y-*,
space-x/y-*, m*-*, termasuk varian sm:/md:/lg:) dan menulis versi 75% di bawah html[data-density='compact'],
dibatasi ke main#konten supaya bilah atas dan bilah navigasi bawah (target sentuh 44 px) tidak ikut menyempit.
Nilai <= 0,25 rem dibiarkan (sudah rapat). Jarak negatif ikut diskalakan agar tetap seimbang dengan pasangannya.

Pakai (dari akar proyek) setiap kali `npm run build:css` menambah kelas jarak baru:
    python scripts/gen_kerapatan_css.py            # cetak ke layar
    python scripts/gen_kerapatan_css.py --tulis    # ganti blok di custom.css (di antara penanda GENERATED)
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAILWIND = os.path.join(ROOT, "app", "static", "css", "tailwind.css")
CUSTOM = os.path.join(ROOT, "app", "static", "css", "custom.css")
BEGIN = "/* GENERATED:kerapatan-ringkas BEGIN (python scripts/gen_kerapatan_css.py --tulis; jangan sunting tangan) */"
END = "/* GENERATED:kerapatan-ringkas END */"
SCALE = 0.75
MIN_REM = 0.3          # nilai di bawah ini tidak diskalakan
SCOPE = "html[data-density='compact'] main#konten"
MEDIA = {"": None, "sm": 640, "md": 768, "lg": 1024, "xl": 1280}
PROP = re.compile(r"(padding|margin|gap|column-gap|row-gap)(-[a-z]+)?:")
NAME = re.compile(r"^-?(p[xytblr]?|m[xytblr]?|gap(-[xy])?)-[0-9.]+$")
SPACE = re.compile(r"^space-[xy]-[0-9.]+$")


def scale_value(m):
    v = float(m.group(1))
    if abs(v) < MIN_REM:
        return m.group(0)
    n = round(v * SCALE * 16) / 16          # kelipatan 1/16 rem (1 px)
    out = f"{n:.4f}".rstrip("0").rstrip(".")
    if out.startswith("0."):
        out = out[1:]
    elif out.startswith("-0."):
        out = "-" + out[2:]
    return out + "rem"


REM = re.compile(r"(-?[0-9]*\.?[0-9]+)rem")


def collect(css):
    """[(min_width|None, selector_utuh, deklarasi_diskalakan)] dari aturan jarak sederhana."""
    rules = []
    for m in re.finditer(r"\.((?:(sm|md|lg|xl)\\:)?)([^{}\s,>:]+?)(\s*>[^{]*)?\{([^{}]*)\}", css):
        prefix, bp, name, tail, body = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        raw = name.replace("\\", "")
        is_space = SPACE.match(raw)
        if not (NAME.match(raw) or is_space):
            continue
        if is_space and not tail:
            continue
        if not is_space and tail:
            continue
        if "rem" not in body:
            continue
        # buang awalan vendor (-moz-column-gap) agar tidak ganda
        decls = [d for d in body.split(";") if d and not d.startswith("-moz-") and not d.startswith("-webkit-")]
        scaled = ";".join(REM.sub(scale_value, d) for d in decls)
        if scaled == ";".join(decls):
            continue                         # tak ada yang berubah (semua <= batas)
        cls = "." + (bp + "\\:" if bp else "") + name
        rules.append((MEDIA[bp or ""], cls + (tail or ""), scaled))
    return rules


def build(css):
    rules = collect(css)
    by_media = {}
    for mw, sel, decl in rules:
        by_media.setdefault(mw, set()).add((sel, decl))
    out = [BEGIN]
    for mw in sorted(by_media, key=lambda x: -1 if x is None else x):
        lines = [f"{SCOPE} {sel}{{{decl}}}" for sel, decl in sorted(by_media[mw])]
        if mw is None:
            out.extend(lines)
        else:
            out.append(f"@media (min-width: {mw}px) {{")
            out.extend("  " + ln for ln in lines)
            out.append("}")
    out.append(END)
    return "\n".join(out)


def main(argv):
    with open(TAILWIND, encoding="utf-8") as f:
        block = build(f.read())
    if "--tulis" not in argv:
        print(block)
        return 0
    with open(CUSTOM, encoding="utf-8", newline="") as f:
        text = f.read()
    nl = "\r\n" if "\r\n" in text else "\n"
    block = block.replace("\n", nl)
    if BEGIN in text and END in text:
        a, b = text.index(BEGIN), text.index(END) + len(END)
        text = text[:a] + block + text[b:]
    else:
        print("Penanda GENERATED tidak ditemukan di custom.css", file=sys.stderr)
        return 1
    with open(CUSTOM, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print("custom.css diperbarui.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

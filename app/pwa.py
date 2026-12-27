"""PWA DKE: manifest, service worker, dan halaman \"Sedang offline\" (tanpa CDN).

Prinsip keamanan (dijelaskan juga di docs/ARSITEKTUR_DAN_KEAMANAN.md, bagian PWA):

  * Service worker HANYA menyimpan dua jenis hal: (1) berkas statis publik di /static/ dan (2) salinan
    Beranda serta halaman /offline versi TAMU. Respons halaman lain (akun, pesanan, keranjang, Forum, dst.),
    semua POST, dan semua /api/ tidak pernah disimpan.
  * Salinan Beranda diambil lewat `fetch('/', {credentials: 'omit'})`, jadi tanpa cookie sesi dan tidak
    mungkin memuat data akun. Server menandai respons yang aman disimpan dengan header X-DKE-Cacheable: 1
    (hanya untuk permintaan tanpa cookie sesi dan tanpa pengguna masuk); service worker menolak menyimpan
    respons tanpa tanda itu. Respons Beranda milik Member tidak pernah ditandai dan tidak pernah disimpan.
"""
import hashlib
import os

from flask import current_app, g, request, url_for

THEME_COLOR = "#132755"        # sama dengan --c-header-deep (custom.css)
BACKGROUND_COLOR = "#F8FAFC"   # sama dengan --c-page tema Terang
CACHEABLE_HEADER = "X-DKE-Cacheable"
# Titik masuk yang tidak membutuhkan pengguna/sesi: tidak ada kueri database dan tidak ada cookie baru.
NO_USER_ENDPOINTS = frozenset({"static", "main.service_worker", "main.web_manifest", "main.offline"})

# Berkas statis yang disimpan saat service worker dipasang (semuanya publik).
PRECACHE_DIRS = (("css", (".css",)), ("fonts", (".woff2",)), ("js", (".js",)), ("vendor", (".js",)),
                  (os.path.join("img", "pwa"), (".png", ".svg")))


def _static_files(app):
    """[(path URL, path berkas)] terurut, untuk semua berkas statis yang diprecache."""
    out = []
    for folder, suffixes in PRECACHE_DIRS:
        base = os.path.join(app.static_folder, folder)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(suffixes) and not name.endswith(".src.css"):   # .src.css = sumber Tailwind, tidak dimuat halaman
                rel = (folder + "/" + name).replace(os.sep, "/")
                out.append((rel, os.path.join(base, name)))
    return out


def precache_urls(app):
    """Daftar URL statis (path, tanpa host) yang disimpan saat service worker dipasang."""
    with app.test_request_context():
        return [url_for("static", filename=rel) for rel, _ in _static_files(app)]


def cache_version(app):
    """Versi cache: berubah bila berkas statis atau templat service worker berubah, supaya cache lama dibuang."""
    digest = hashlib.sha1()
    paths = [p for _, p in _static_files(app)]
    paths.append(os.path.join(app.root_path, "templates", "pwa", "sw.js"))
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            continue
        digest.update(f"{os.path.basename(path)}:{st.st_size}:{st.st_mtime_ns}".encode())
    return digest.hexdigest()[:12]


def build_manifest():
    """Isi manifest.webmanifest. Dipanggil di dalam konteks permintaan (memakai url_for)."""
    icon = lambda name: url_for("static", filename="img/pwa/" + name)  # noqa: E731
    return {
        "id": "/",
        "name": "Digital Knowledge Ecosystem",
        "short_name": "DKE",
        "description": "Satu akun untuk belajar, berbelanja, membaca, dan berdiskusi di enam aplikasi.",
        "lang": "id",
        "dir": "ltr",
        "start_url": url_for("main.index"),
        "scope": "/",
        "display": "standalone",
        "theme_color": THEME_COLOR,
        "background_color": BACKGROUND_COLOR,
        "categories": ["education", "productivity"],
        "icons": [
            {"src": icon("icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": icon("icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": icon("icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Cari", "short_name": "Cari", "url": url_for("main.search")},
            {"name": "Daftar aplikasi", "short_name": "Aplikasi", "url": url_for("main.apps")},
        ],
    }


def sw_context(app):
    return {
        "version": cache_version(app),
        "precache": precache_urls(app),
        "home_url": url_for("main.index"),
        "offline_url": url_for("main.offline"),
        "cacheable_header": CACHEABLE_HEADER,
    }


def init_pwa(app):
    """Tandai respons yang boleh disimpan service worker (hanya Beranda dan /offline versi anonim)."""

    @app.after_request
    def mark_cacheable(response):
        if (
            request.method == "GET"
            and response.status_code == 200
            and request.endpoint in ("main.index", "main.offline")
            and g.get("user") is None
            and request.cookies.get(current_app.config.get("SESSION_COOKIE_NAME", "session")) is None
        ):
            response.headers[CACHEABLE_HEADER] = "1"
        return response

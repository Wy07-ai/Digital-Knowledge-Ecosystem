# Digital Knowledge Ecosystem (DKE)

Tugas Besar IMK · Teknik Informatika, Universitas Bale Bandung.

Platform web berbasis **Flask** dan **SQLite** yang mengintegrasikan 6 aplikasi (**Information System**, **E-Commerce**, **E-Learning**, **E-Tutorial**, **Portal**, dan **Forum**) dalam satu database dan satu sistem autentikasi terpadu. Seluruh aset (Tailwind CSS, font Inter) dilayani dari berkas sendiri, jadi aplikasi berjalan secara offline tanpa CDN dan tanpa internet.

## Daftar isi

- [Aplikasi](#aplikasi)
- [Tech stack](#tech-stack)
- [Quick Start (Menjalankan)](#quick-start-menjalankan)
- [Environment variables](#environment-variables)
- [Menjalankan tes](#menjalankan-tes)
- [Struktur folder](#struktur-folder)
- [Dokumentasi](#dokumentasi)
- [Kontribusi, lisensi, dan kode etik](#kontribusi-lisensi-dan-kode-etik)
- [Roadmap](#roadmap)

## Aplikasi

Untuk pengguna, tiap bagian DKE disebut **aplikasi** (bukan "modul"). Di kode tetap `module_key`, `MODULES`,
dan sejenisnya. Istilah baku ada di [`docs/GLOSARIUM_TEKS.md`](docs/GLOSARIUM_TEKS.md).

| Aplikasi | URL | Aksen | Fungsi singkat |
|----------|-----|-------|----------------|
| Information System | `/infosys/` | `#4F46E5` | Akun Saya: login, profil, log aktivitas, statistik, keamanan, admin minimal |
| E-Commerce | `/ecommerce/` | `#F59E0B` | Katalog, keranjang, checkout simulasi, riwayat pesanan |
| E-Learning | `/elearning/` | `#2563EB` | Kelas, Ruang Belajar, progres, kuis ber-timer dinilai di server ([rincian](docs/PENGERJAAN_KUIS.md)) |
| E-Tutorial | `/etutorial/` | `#7C3AED` | Tutorial langkah demi langkah, blok kode, bookmark |
| Portal | `/portal/` | `#E11D48` | Artikel, kategori, preferensi kategori favorit |
| Forum | `/forum/` | `#0D9488` | Thread, balasan bersarang, tandai solusi, notifikasi |

### Editor Konten (`/konten/`)

Fondasi bersama untuk menulis konten E-Learning, E-Commerce, E-Tutorial, Portal, dan Forum **lewat website, tanpa
mengubah kode**. Bukan aplikasi ke-7 (tidak masuk `MODULES`), melainkan blueprint `editor` di `app/editor/`.

- Editor teks berbasis web: font, ukuran teks, tebal/miring/garis bawah, heading dan paragraf, daftar bernomor/berpoin,
  perataan teks, unggah gambar dari perangkat, pratinjau sebelum terbit, simpan draf, dan buka lagi draf untuk diubah.
- **Izin**: admin, atau Kreator yang diberi izin per aplikasi oleh admin (Admin > Akun). Tab "Konten Saya" muncul bagi Kreator yang memiliki izin untuk aplikasi terkait.
- **Gambar** disimpan sebagai berkas di `instance/uploads/` (metadata di tabel `media_files`, bukan blob di SQLite).
  Hanya PNG, JPG, GIF, WebP yang divalidasi dari isi berkas; batas 5 MB per gambar, 50 MB per pengguna.
- **Keamanan**: isi disanitasi dengan daftar putih (`app/editor/sanitizer.py`, pustaka standar saja) saat disimpan dan
  dibersihkan ulang saat ditampilkan; tanpa `|safe`; CSP tidak dilonggarkan (JS berupa berkas statis, tanpa skrip inline).
- Batas bisa diubah lewat config: `EDITOR_MAX_IMAGE_BYTES`, `EDITOR_USER_QUOTA_BYTES`, `EDITOR_UPLOADS_PER_10_MIN`, `UPLOAD_FOLDER`.
- Pada database lama jalankan `python migrate.py` untuk menerapkan migrasi hingga versi skema 16 tanpa menghapus data. Rincian: [`docs/PANDUAN_FITUR_APLIKASI.md`](docs/PANDUAN_FITUR_APLIKASI.md#editor-konten) dan
  uji manual [`docs/UJI_MANUAL_EDITOR.md`](docs/UJI_MANUAL_EDITOR.md).

Beranda ada di `/` (blueprint `main`). Setelah server berjalan, buka http://127.0.0.1:5000.
Rincian fitur dan rute: [`docs/PANDUAN_FITUR_APLIKASI.md`](docs/PANDUAN_FITUR_APLIKASI.md).

## Tech stack

Python 3.10+, Flask (Blueprint), sqlite3, Jinja2, HTML5, Tailwind CSS (hasil build statis, tanpa CDN),
JavaScript biasa. Node.js hanya dibutuhkan untuk membangun ulang CSS.

## Quick Start (Menjalankan)

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python seed.py        # membuat instance/dke.db, 28 tabel, data contoh, akun demo + admin (catat kata sandi admin yang dicetak)
export DKE_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
python run.py
```

Windows PowerShell:

```powershell
$env:DKE_SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
python run.py
```

Buka http://127.0.0.1:5000.

- `DKE_SECRET_KEY` **wajib** saat mode debug mati (bawaan); tanpa itu `python run.py` berhenti dengan pesan penjelasan.
- Untuk pengembangan lokal: `FLASK_DEBUG=1 python run.py` (PowerShell: `$env:FLASK_DEBUG="1"; python run.py`).
  Jangan menyalakan debug pada aplikasi yang terjangkau jaringan.
- Akun demo: `demo@dke.test` / `Demo12345` (**hanya untuk lokal**). Akun admin: `admin@dke.test`, kata sandi dari
  `DKE_ADMIN_PASSWORD` atau acak dan dicetak sekali oleh `seed.py`. Akun `budi`, `citra`, `dewi`, dan `eko` hanya
  pengisi konten, tidak bisa dipakai masuk. Seed mengisi enam modul (kelas, produk, tutorial, artikel, topik, plus
  pesanan, progres, penilaian, dan suka), termasuk beberapa draf. Rincian:
  [Database dan akun seed](docs/PANDUAN_FITUR_APLIKASI.md#database-dan-data-contoh).
- Reset database dari nol: `python seed.py --reset` (data lama hilang).
- Memperbarui database lama tanpa kehilangan data: `python migrate.py` (atau `python seed.py --migrate`). Secara bawaan
  keduanya memakai `instance/dke.db`, sama dengan aplikasi. Versi skema disimpan di `PRAGMA user_version`, dan langkah
  migrasinya ada di folder `migrations/`. Bila aplikasi melaporkan kolom belum ada, hentikan server lalu jalankan
  perintah migrasi tersebut (salin berkas database lebih dulu sebagai cadangan). Menjalankannya
  berulang aman. Database lama tanpa nomor versi yang bentuknya cocok hanya ditandai versi 1, datanya tidak diubah.
  `--reset` hanya diperlukan bila datanya memang boleh hilang. Cara menambah migrasi: lihat
  [`CONTRIBUTING.md`](CONTRIBUTING.md#mengubah-skema-database-migrasi).

## Environment variables

| Variabel | Bawaan | Fungsi |
|----------|--------|--------|
| `DKE_SECRET_KEY` | (tidak ada) | Kunci sesi. Wajib saat debug mati; hasilkan dengan `secrets.token_hex(32)` |
| `FLASK_DEBUG` | `0` | `1` menyalakan mode debug (hanya untuk komputer sendiri) |
| `HOST`, `PORT` | `127.0.0.1`, `5000` | Alamat dan port server pengembangan |
| `DKE_HTTPS` | `0` | `1` menambahkan atribut `Secure` pada cookie; nyalakan hanya bila dilayani lewat `https://` |
| `DKE_BEHIND_PROXY` | `0` | `1` memasang `ProxyFix` untuk IP klien di belakang reverse proxy |
| `DKE_PROXY_HOPS` | `1` | Jumlah proxy tepercaya (bersama `DKE_BEHIND_PROXY=1`) |
| `DKE_ADMIN_PASSWORD` | (acak) | Kata sandi admin saat `seed.py` membuat akunnya |
| `DKE_DEMO_PASSWORD` | `Demo12345` | Kata sandi akun demo saat `seed.py` membuat akunnya |
| `DKE_UI_TEST` | `1` | `0` mematikan halaman uji `/dev/ui-test` di produksi |

Nilai aktif untuk variabel bertanda `1`: `1`, `true`, `yes`, atau `on`. Penjelasan lengkap setiap variabel:
[`docs/ARSITEKTUR_DAN_KEAMANAN.md`](docs/ARSITEKTUR_DAN_KEAMANAN.md#konfigurasi-lingkungan).

## Menjalankan tes

```bash
python -m unittest discover -s tests          # semua tes (tambahkan -v untuk rinci)
python -m unittest tests.test_security        # satu berkas tes
```

Tes tidak membutuhkan `DKE_SECRET_KEY` karena tiap tes memberi `SECRET_KEY` sendiri lewat `create_app(test_config)`.
Skenario uji manual ada di [`docs/`](docs/) (berkas `UJI_MANUAL_*.md`).

### Integrasi berkelanjutan (CI)

Workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) berjalan pada setiap pull request dan push ke
cabang utama, dengan dua job paralel:

- **Tes**: `python -m unittest discover -s tests` pada Python 3.10 (batas minimal) dan 3.13.
- **CSS**: menjalankan `npm ci` dan `npm run build:css`, lalu gagal bila `app/static/css/tailwind.css` yang
  di-commit berbeda dari hasil build. Perbaikannya: jalankan `npm run build:css` dan commit hasilnya.

Lencana status (ganti `OWNER/REPO` dengan milik repositori ini):
`[![CI](https://github.com/OWNER/REPO/actions/workflows/ci.yml/badge.svg)](https://github.com/OWNER/REPO/actions/workflows/ci.yml)`

## Struktur folder

```
.
├── run.py                  # titik masuk aplikasi
├── migrate.py, seed.py     # migrasi skema dan data contoh
├── schema.sql              # skema baru (28 tabel)
├── requirements.txt
├── package.json, tailwind.config.js, scripts/   # hanya untuk build CSS dan alat bantu teks
├── app/
│   ├── __init__.py         # create_app, registrasi blueprint, hook, context processor
│   ├── security.py, errors.py, messages.py, navigation.py, utils.py, db.py, pwa.py
│   ├── main/               # Beranda dan API pengaturan global
│   ├── editor/             # Editor Konten: sanitizer.py, media.py, routes.py, access.py
│   ├── infosys/ ecommerce/ elearning/ etutorial/ portal/ forum/
│   ├── templates/          # base.html, _components/, satu folder per aplikasi
│   └── static/             # css (tailwind.css hasil build), fonts, js, img
├── tests/                  # unit test (unittest)
└── docs/                   # dokumentasi detail
```

Struktur lengkap beserta fungsi tiap berkas:
[`docs/ARSITEKTUR_DAN_KEAMANAN.md`](docs/ARSITEKTUR_DAN_KEAMANAN.md#struktur-folder-lengkap).

## Dokumentasi

| Dokumen | Isi |
|---------|-----|
| [`docs/ARSITEKTUR_DAN_KEAMANAN.md`](docs/ARSITEKTUR_DAN_KEAMANAN.md) | Cara kerja inti, konfigurasi lingkungan, cookie sesi dan header keamanan (CSP), PWA dan mode offline, pencarian FTS5, pembatas login, halaman galat, fondasi tampilan, build Tailwind offline |
| [`docs/PANDUAN_FITUR_APLIKASI.md`](docs/PANDUAN_FITUR_APLIKASI.md) | Fitur dan rute tiap aplikasi, navigasi 3 level, integrasi lintas modul, admin minimal, database dan akun seed |
| [`docs/GLOSARIUM_TEKS.md`](docs/GLOSARIUM_TEKS.md) | Panduan gaya teks antarmuka, istilah baku dan istilah terlarang, katalog pesan |
| [`docs/PERANCANGAN_ANTARMUKA.md`](docs/PERANCANGAN_ANTARMUKA.md) | Perancangan antarmuka (micro-interactions, token visual) |
| [`docs/SKALA_MOBILE.md`](docs/SKALA_MOBILE.md) | Skala tipografi, jarak, dan target sentuh mobile (token `--fs-*`, lantai ukuran, audit 320-414 px) |
| [`docs/PERUBAHAN_INTEGRASI.md`](docs/PERUBAHAN_INTEGRASI.md) | Rincian perubahan integrasi lintas modul |
| [`docs/TEKS_SEBELUM_SESUDAH.md`](docs/TEKS_SEBELUM_SESUDAH.md) | Perbandingan teks antarmuka sebelum dan sesudah penulisan ulang (Issue 5.5) |
| [`docs/INVENTARIS_TEKS.csv`](docs/INVENTARIS_TEKS.csv) | Inventaris seluruh teks tampilan (dibuat oleh `scripts/inventaris_teks.py`) |

Panduan uji manual: [Auth](docs/UJI_MANUAL_AUTH.md) ·
[Panel](docs/UJI_MANUAL_PANEL.md) · [Admin](docs/UJI_MANUAL_ADMIN.md) ·
[E-Learning](docs/UJI_MANUAL_ELEARNING.md) · [Kuis](docs/UJI_MANUAL_KUIS.md) ·
[E-Tutorial](docs/UJI_MANUAL_ETUTORIAL.md) · [Portal](docs/UJI_MANUAL_PORTAL.md) ·
[Forum](docs/UJI_MANUAL_FORUM.md) · [Integrasi](docs/UJI_MANUAL_INTEGRASI.md) ·
[Tema](docs/UJI_MANUAL_TEMA.md) · [Offline](docs/UJI_MANUAL_OFFLINE.md) ·
[Pencarian (FTS5, konten terkait)](docs/UJI_MANUAL_PENCARIAN.md) ·
[Navigasi mobile](docs/UJI_MANUAL_NAV_MOBILE.md) ·

[Header mobile](docs/UJI_MANUAL_HEADER_MOBILE.md) ·

[PWA dan offline](docs/UJI_MANUAL_PWA.md)

Untuk meninjau semua teks tampilan: `python scripts/inventaris_teks.py --cari "kata"` atau
`python scripts/inventaris_teks.py --csv docs/INVENTARIS_TEKS.csv`.

## Kontribusi, lisensi, dan kode etik

- Panduan kontribusi: [`CONTRIBUTING.md`](CONTRIBUTING.md)
- Kode etik: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)
- Lisensi: [MIT](LICENSE) © 2026 Wyo Nugraha

## Roadmap

Fase 0 skeleton (selesai) → `schema.sql` + `seed.py` (selesai) → Fase 1 fondasi tampilan dan autentikasi (selesai) →
Fase 2: Akun Saya Information System (selesai) → E-Commerce, E-Learning, E-Tutorial, Portal, Forum (selesai) →
Tailwind statis/offline dan Admin minimal (selesai) → Fase 6 QA dan laporan.

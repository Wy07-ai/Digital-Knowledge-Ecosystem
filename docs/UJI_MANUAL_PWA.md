# Uji manual: PWA dan mode offline dasar

Prasyarat: `python seed.py --reset && python run.py`, buka http://127.0.0.1:5000/ di Chrome atau Edge. Service worker hanya aktif di
`localhost`/`127.0.0.1` atau `https://` (bukan `http://` alamat IP jaringan). Tes otomatis: `python -m unittest tests.test_pwa -v`.
Rincian desain dan aturan keamanan: [`ARSITEKTUR_DAN_KEAMANAN.md`](ARSITEKTUR_DAN_KEAMANAN.md#pwa-dan-mode-offline-apppwapy).

Setiap kali mengubah berkas statis, tutup tab lalu buka lagi (atau DevTools > Application > Service Workers > centang *Update on reload*).

## Installable (Lighthouse)

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | DevTools > Application > Manifest | Tanpa galat atau peringatan. Nama "Digital Knowledge Ecosystem", Short name "DKE", Display `standalone`, Start URL `/`, Theme color biru tua, ikon 192, 512, dan maskable tampil |
| 2 | Application > Manifest > bagian *Installability* | Tidak ada galat. Tombol pasang (ikon monitor/plus di kolom alamat) muncul |
| 3 | Application > Service Workers | `/sw.js` berstatus *activated and is running* |
| 4 | Lighthouse (mode Navigation, kategori PWA bila tersedia; Lighthouse 11 ke bawah) | `installable-manifest`, `splash-screen`, `themed-omnibox`, `maskable-icon` lulus. Pada Lighthouse 12 ke atas kategori PWA sudah dihapus; gunakan baris 2 sebagai acuan |
| 5 | Pasang ke layar utama (menu Chrome > Instal DKE) | Terbuka sebagai jendela mandiri tanpa bilah alamat; ikon sesuai |
| 6 | Android: menu Chrome > Tambahkan ke layar utama | Ikon bundar/bergaya mengikuti perangkat (ikon maskable), nama DKE |

## Offline: Beranda dan aset statis

Buka Beranda sekali saat online (service worker terpasang). Lalu DevTools > Network > *Offline* (atau mode pesawat).

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 7 | Muat ulang `/` | Beranda terbuka lengkap dengan gaya dan font; banner "Sedang offline..." tampil di bawah bilah atas |
| 8 | Tab Network saat baris 7 | `css/tailwind.css`, `css/custom.css`, font, dan JS dilayani *(ServiceWorker)* |
| 9 | Buka `/forum/`, `/elearning/kelas/1`, `/cari` | Semuanya menampilkan halaman **"Sedang offline"** (judul tab sama), lengkap dengan tombol "Buka Beranda" dan "Coba lagi"; bukan halaman galat peramban |
| 10 | Klik "Buka Beranda" di halaman offline | Beranda tersimpan terbuka |
| 11 | Klik "Coba lagi" saat masih offline | Tetap di halaman offline, tanpa galat |
| 12 | Matikan mode Offline (jaringan kembali) saat berada di halaman offline | Halaman memuat ulang sendiri ke halaman yang diminta |
| 13 | Tema Gelap dipilih saat online, lalu offline dan buka `/` serta halaman offline | Tema gelap tetap dipakai (disimpan di perangkat) |

## Data akun dan transaksi tidak disimpan

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 14 | Masuk sebagai Member (akun demo). Buka `/infosys/profil`, `/ecommerce/keranjang`, `/ecommerce/pesanan`, `/forum/saya` | Halaman biasa |
| 15 | DevTools > Application > Cache storage | Hanya dua cache: `dke-static-...` (semua `/static/...`) dan `dke-pages-...` dengan tepat dua entri: `/` dan `/offline`. Tidak ada rute akun, keranjang, pesanan |
| 16 | Klik entri `/` di `dke-pages-...`, lihat Preview | Beranda **tamu**: tombol "Masuk", tanpa nama dan email Anda |
| 17 | Masih sebagai Member, ubah ke mode Offline, buka `/infosys/profil` | Halaman "Sedang offline", bukan salinan halaman akun |
| 18 | Masih offline, buka `/` | Beranda tamu tersimpan (tanpa nama Member), disertai banner offline |
| 19 | Keluar (online), kembali offline, buka `/` | Beranda tamu yang sama |
| 20 | DevTools > Network (online) saat mengirim formulir (mis. tambah ke keranjang) | Permintaan POST tidak melewati cache; tetap berhasil seperti biasa |

## Keamanan dan CSP

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 21 | Periksa header `/sw.js` | `Content-Type: text/javascript`, `Cache-Control: no-cache`, `Service-Worker-Allowed: /`, ada `Content-Security-Policy`; tidak ada `Set-Cookie` |
| 22 | Periksa header CSP halaman apa pun | Memuat `worker-src 'self'` dan `manifest-src 'self'`; `script-src` tanpa `'unsafe-inline'` |
| 23 | Konsol peramban saat memuat Beranda dan halaman offline | Tidak ada galat CSP |
| 24 | Sumber halaman `/offline` | Tidak ada `<script>` inline dan tidak ada `src`/`href` ke `http(s)://` luar |
| 25 | `curl -i http://127.0.0.1:5000/` | Header `X-DKE-Cacheable: 1`. Dengan cookie sesi (`-H 'Cookie: session=x'`) header itu tidak ada |

## Pembaruan

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 26 | Ubah satu berkas di `app/static/js/` lalu muat ulang dua kali | Muncul cache `dke-static-<versi baru>`; cache lama terhapus; tidak ada dua versi menumpuk |

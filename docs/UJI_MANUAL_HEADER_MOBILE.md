# Uji manual: bilah atas (header) di layar sempit

Prasyarat: `python seed.py --reset && python run.py`, buka http://127.0.0.1:5000/ di Chrome/Edge. Uji sebagai Guest dan Member
(akun seed: [`PANDUAN_FITUR_APLIKASI.md`](PANDUAN_FITUR_APLIKASI.md#database-dan-data-contoh)). Berkas terkait:
`app/templates/_components/topbar.html`, `display_panel.html`, `app/static/css/custom.css` (bagian 17a), `app/static/js/switcher.js`.

Tes otomatis: `python -m unittest tests.test_topbar_mobile -v`. Ukuran nyata hanya bisa dicek di peramban: DevTools > Device Toolbar
(matikan Mobile View dulu), atau `scripts/audit_mobile.py` (butuh Playwright).

Latar belakang: nama halaman di bilah atas dulu terpotong menjadi "Be..." karena ruangnya habis oleh ikon dan tombol. Kini aksi yang
jarang dipakai pindah ke **Menu lainnya** (tombol tiga titik), dan nama halaman tampil utuh.

## Nama halaman utuh (kriteria penerimaan 1)

Ukuran teks harus **Normal** (Pengaturan > Tampilan > Ukuran teks). Ulangi pada 320, 360, 375, 390, dan 414 px, sebagai Guest dan Member.

| # | Halaman | Nama di bilah atas | Hasil yang diharapkan |
|---|---------|--------------------|-----------------------|
| 1 | `/` | Beranda | Terbaca utuh, satu baris, tanpa elipsis |
| 2 | `/aplikasi` | Aplikasi | Utuh |
| 3 | `/cari` | Pencarian | Utuh |
| 4 | `/forum/`, `/portal/` | Forum, Portal | Utuh |
| 5 | `/elearning/`, `/etutorial/` | E-Learning, E-Tutorial | Utuh; tidak patah di tanda hubung ("E-" / "Learning") |
| 6 | `/ecommerce/` (ada tombol Keranjang) | E-Commerce | Utuh dan satu baris pada 320-414 px, Guest maupun Member |
| 7 | `/infosys/login` (Guest), `/infosys/` (Member) | Information System | Utuh; pada 320 px boleh dua baris ("Information" / "System"), tidak dipotong di tengah kata |
| 8 | Semua baris di atas | -- | Tinggi bilah satu baris (sekitar 56 px), tidak ada gulir horizontal |

## Isi bilah dan Menu lainnya (kriteria penerimaan 2)

| # | Lebar | Akun | Langkah | Hasil yang diharapkan |
|---|-------|------|---------|-----------------------|
| 9 | 360 px | Guest | Buka `/` | Terlihat: ikon Beranda, nama halaman, ikon Cari, tombol **Masuk**, tombol tiga titik. Tidak terlihat: ikon grid, tema, Mobile, Daftar |
| 10 | 360 px | Member | Buka `/forum/` | Terlihat: ikon Beranda, nama halaman, Cari, lonceng (badge angka tetap tampak), tiga titik. Avatar tidak ada di bilah |
| 11 | 320 px | Guest | Buka `/ecommerce/` | Ikon Beranda tidak ada di bilah (tab Beranda di bilah bawah), tombol Keranjang tampil, nama halaman utuh |
| 12 | 320-414 px | Guest dan Member | Ukur tombol di bilah (DevTools) | Masuk, Cari, Keranjang, lonceng, dan tiga titik masing-masing minimal 44 x 44 px |
| 13 | 360 px | Guest | Ketuk tiga titik | Panel terbuka di bawah tombol, seluruhnya di dalam layar. Isi berurutan: Daftar, Daftar aplikasi, Tema terang/gelap/Ikuti perangkat, Pengaturan tampilan. Tidak ada Keluar dan tidak ada "Tampilan Mobile" (ponsel sungguhan) |
| 14 | 360 px | Member | Ketuk tiga titik | Nama dan email, Profil & Pengaturan, Daftar aplikasi, tema, Pengaturan tampilan, Keluar. Tidak ada Daftar |
| 15 | 360 px | Guest | Di menu, pilih Tema gelap | Tema berubah, menu menutup. Buka lagi: Tema gelap bertanda centang |
| 16 | 360 px | Guest | Di menu, pilih Pengaturan tampilan | Menu menutup, panel Pengaturan tampilan terbuka seluruhnya di dalam layar; pilihan ukuran teks berfungsi |
| 17 | 360 px | Guest | Setelah baris 16 tekan Esc (keyboard eksternal) | Panel menutup, fokus kembali ke tombol tiga titik |
| 18 | 360 px | Member | Di menu, ketuk Keluar | Keluar berhasil (kembali sebagai Guest); tombol Masuk muncul |
| 19 | 360 px | Guest | Ketuk di luar panel saat terbuka | Panel menutup |
| 20 | 360 px | Guest | Navigasi keyboard: Tab ke tiga titik, Enter, panah bawah/atas | Fokus berpindah antar-butir menu; Esc menutup |

## Mobile View dan desktop

| # | Lebar | Mode | Langkah | Hasil yang diharapkan |
|---|-------|------|---------|-----------------------|
| 21 | 1280 px | Desktop | Buka `/` | Bilah atas tidak berubah: ikon grid, ikon Beranda (tanpa tulisan DKE), nama halaman, kolom cari, tema, Mobile, Masuk, Daftar. Tidak ada tombol T (ukuran teks; pengaturannya ada di Profil & Pengaturan dan tombol mengambang) dan tidak ada tombol tiga titik |
| 22 | 1280 px | Klik "Mobile" | Lihat bilah | Muncul tombol tiga titik; tombol Mobile hilang dari bilah; nama halaman utuh |
| 23 | 1280 px | Mobile View | Ketuk tiga titik | Ada butir **Tampilan Mobile** dalam keadaan aktif (`aria-pressed=true`) |
| 24 | 1280 px | Mobile View | Ketuk Tampilan Mobile | Kembali ke Desktop; bilah atas desktop kembali |
| 25 | 768-1024 px | Mobile View mati | Buka `/` | Bilah desktop (tiga titik tidak muncul) tanpa gulir horizontal |

## Ukuran teks besar (perilaku cadangan)

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 26 | Pada 320 px, set Ukuran teks = Sangat besar, buka `/ecommerce/` | Bila tidak muat satu baris, tombol terbungkus ke baris kedua; nama halaman tetap utuh dan tidak ada gulir horizontal |
| 27 | Set kembali ke Normal | Bilah kembali satu baris |

## Tema dan tampilan

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 28 | Tema Gelap, buka Menu lainnya | Teks panel terbaca; centang tema terlihat |
| 29 | Aktifkan Kurangi animasi, buka dan tutup Menu lainnya | Panel muncul/hilang tanpa animasi |

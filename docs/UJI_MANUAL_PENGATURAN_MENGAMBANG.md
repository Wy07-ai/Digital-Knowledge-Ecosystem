# Uji manual tombol mengambang Pengaturan tampilan (desktop)

Prasyarat: `python seed.py --reset`, lalu `DKE_SECRET_KEY=x python run.py` (PowerShell: `$env:DKE_SECRET_KEY="x"; python run.py`), buka http://127.0.0.1:5000/ di Chrome/Edge dengan lebar jendela >= 1024 px. Akun demo: `demo@dke.test` / `Demo12345`.

Berkas terkait: `app/templates/_components/display_fab.html`, `display_panel_body.html` (isi panel, dipakai juga bilah atas), `custom.css` bagian 9b, `app/static/js/switcher.js` (`data-popover-focus`).

Tes otomatis: `python -m unittest tests.test_display_fab -v`

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Buka Beranda, Daftar aplikasi, Portal, Forum, E-Learning, E-Tutorial, E-Commerce (daftar, produk, keranjang, checkout), Information System | Tombol bulat (ikon slider) terlihat di pojok kanan bawah di semua halaman, jarak sekitar 24 px dari tepi |
| 2 | Gulir halaman panjang (artikel, forum) | Tombol tetap di pojok kanan bawah |
| 3 | Gulir ke dasar halaman yang punya tombol aksi di kanan bawah (keranjang, checkout, kuis, formulir) | Konten terakhir dan tombol aksi halaman tidak tertimpa tombol mengambang (ada ruang kosong di bawah) |
| 4 | Klik tombol | Panel terbuka ke atas, rata kanan tombol, berisi Ukuran teks, Tema, Kerapatan, Kurangi animasi, Kembalikan ke bawaan; `aria-expanded="true"` |
| 5 | Ubah Ukuran teks, Tema, Kerapatan, Kurangi animasi | Berlaku langsung; centang di panel bilah atas ikut sinkron; Member: POST `/api/settings/global` status 200 |
| 6 | Dengan panel terbuka, klik di luar panel | Panel tertutup, `aria-expanded="false"` |
| 7 | Buka lagi, tekan Esc | Panel tertutup dan fokus kembali ke tombol mengambang |
| 8 | Buka lagi, klik tombol sekali lagi | Panel tertutup dan fokus tetap di tombol |
| 9 | Keyboard: Tab sampai tombol (ada cincin fokus jelas), tekan Enter atau Spasi | Fokus pindah ke pilihan aktif di dalam panel; panah, Home, End berpindah antar pilihan |
| 10 | Dengan fokus di panel, tekan Esc | Panel tertutup, fokus kembali ke tombol |
| 11 | Pembaca layar atau DevTools > Accessibility | Tombol bernama "Pengaturan tampilan", status `expanded` berubah saat panel dibuka/ditutup |
| 12 | Perkecil tinggi jendela jadi sekitar 400 px, buka panel | Panel tidak terpotong: tingginya dibatasi dan bisa digulir di dalam panel; tombol Kembalikan ke bawaan bisa dijangkau |
| 13 | Ukuran teks Sangat besar, buka panel | Panel tetap di dalam layar (tidak keluar di kiri/atas) dan bisa digulir |
| 14 | Perkecil lebar jendela di bawah 768 px | Tombol mengambang hilang (mobile memakai Issue 7); ikon Pengaturan tampilan di bilah atas tetap bisa dipakai |
| 15 | Aktifkan Mobile View di desktop (tombol Mobile) | Tombol mengambang hilang; nonaktifkan: muncul lagi |
| 16 | Mode Gelap | Tombol dan panel terbaca jelas (kontras cukup) |
| 17 | Aktifkan Kurangi animasi | Tombol tanpa transisi hover; panel muncul/hilang tanpa animasi |
| 18 | Picu toast (mis. tambah ke keranjang) | Toast di kanan atas, tidak bertumpuk dengan tombol mengambang |
| 19 | Konsol peramban | Tanpa galat dan tanpa pelanggaran CSP |

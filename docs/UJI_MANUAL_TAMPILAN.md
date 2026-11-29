# Uji manual Pengaturan Tampilan

Prasyarat: `python seed.py --reset`, lalu `DKE_SECRET_KEY=x python run.py` (PowerShell: `$env:DKE_SECRET_KEY="x"; python run.py`) dan buka http://127.0.0.1:5000/ di Chrome/Edge. Akun demo: `demo@dke.test` / `Demo12345`.

Berkas terkait: `app/static/js/prefs-init.js` (penerap awal, dimuat sinkron di `<head>`), `app/static/js/display.js` (panel), `app/templates/_components/display_panel.html`, `custom.css` bagian 9, `POST /api/settings/global`.

Tes otomatis: `python -m unittest tests.test_display_prefs -v` (bagian perilaku memakai Node, dilewati bila Node tidak ada).

Panel dibuka dari ikon "Pengaturan tampilan" (huruf T) di bilah atas, di desktop maupun Mobile View. Di layar mobile,
opsi yang sama juga tersedia pada tab Akun untuk Guest (`/infosys/login`) dan Member (`/infosys/`).

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Guest. Buka panel | Ada: Ukuran teks (Kecil, Normal, Besar, Sangat besar), Tema (Terang, Gelap, Ikuti perangkat), Kerapatan (Nyaman, Ringkas), Kurangi animasi, Kembalikan ke bawaan. Pilihan aktif: Normal, Ikuti perangkat, Nyaman, animasi nonaktif |
| 2 | Pilih Kecil, Besar, Sangat besar bergantian | Teks dan jarak berbasis rem berubah langsung tanpa muat ulang; skala 87,5 / 112,5 / 125% |
| 3 | Pilih Sangat besar, tekan F5 | Ukuran bertahan; tidak ada kilatan ukuran lama saat halaman dimuat |
| 4 | Pilih Gelap, tekan F5 | Halaman langsung gelap tanpa kilatan terang |
| 5 | Pilih Ringkas | Jarak antar-kartu, bagian, dan padding konten merapat langsung; bilah atas dan bawah tidak berubah. Pilih Nyaman: kembali |
| 6 | Di Beranda, aktifkan Kurangi animasi | Carousel berhenti geser otomatis; animasi masuk halaman dan popover mati; ganti tema tanpa lingkaran |
| 7 | Matikan Kurangi animasi | Geser otomatis jalan lagi tanpa muat ulang |
| 8 | DevTools > Application > Local Storage | Kunci `dke:prefs` berisi `{"textSize":...,"density":...,"reduceMotion":...}`; tema di `dke-theme` |
| 9 | Ubah nilai `dke:prefs` jadi teks rusak atau `{"textSize":"raksasa"}`, muat ulang | Halaman memakai nilai bawaan, tanpa galat di konsol |
| 10 | Klik Kembalikan ke bawaan | Ukuran Normal, Nyaman, animasi nonaktif, tema Ikuti perangkat; toast "Tampilan dikembalikan ke bawaan." |
| 11 | Lebar 360 px (DevTools), ukuran Sangat besar, buka Beranda, semua aplikasi, Keranjang, halaman masuk | Tidak ada geseran horizontal; bilah atas turun ke baris kedua bila tidak muat; panel tetap di dalam layar dan bisa digulir |
| 12 | Ulangi langkah 11 dengan Ringkas | Layout tetap utuh; tombol tetap setinggi minimal 44 px |
| 13 | Member (`demo@dke.test`). Ubah ukuran, kerapatan, Kurangi animasi | Tiga `POST /api/settings/global` dengan `text_size`, `density`, `reduce_motion` (true/false); status 200 |
| 14 | Masuk di peramban/profil lain dengan akun sama | Pengaturan yang sama langsung berlaku (nilai akun mengalahkan perangkat) |
| 15 | Member: DevTools > Offline, ubah ukuran | Setelah gagal simpan, ukuran kembali ke nilai sebelumnya dan toast merah muncul |
| 16 | Guest sudah mengatur Besar, lalu masuk dengan akun yang belum pernah mengatur | Besar tetap berlaku dan dikirim ke akun satu kali (satu POST) |
| 17 | Keyboard: Tab ke ikon panel, Enter, panah, spasi/Enter pada pilihan, Esc | Fokus masuk panel, panah berpindah antar pilihan, Esc menutup dan fokus kembali ke ikon |
| 18 | Aktifkan Mobile View, ulangi langkah 2, 5, 6 | Sama seperti desktop; panel selebar bingkai |
| 19 | Pemeriksaan CSP: konsol saat memuat halaman | Tidak ada pelanggaran CSP; tidak ada skrip inline |

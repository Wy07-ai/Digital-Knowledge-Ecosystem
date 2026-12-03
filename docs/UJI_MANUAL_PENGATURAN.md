# Uji manual: Pengaturan

Satu panel Pengaturan untuk desktop dan mobile. Pemicu: tombol roda gigi di bilah atas (desktop) atau Menu lainnya (layar sempit);
cadangan tanpa JavaScript: halaman `/pengaturan`. Kode: `_components/settings_panel.html`, `settings_dialog.html`, `static/js/settings.js`,
`display.js`, `theme.js`. Tes otomatis: `tests/test_settings_panel.py`, `tests/test_display_prefs.py`.

Isi (berurutan): **Tampilan** (Tema, Ukuran teks, Kerapatan), **Aksesibilitas** (Kurangi animasi, Kontras tinggi),
**Tata letak dan navigasi** (Tampilan Mobile; Saat membuka DKE khusus Member), lalu Kembalikan ke bawaan dan Selesai.

| # | Perangkat | Langkah | Hasil yang diharapkan |
|---|-----------|---------|-----------------------|
| 1 | Desktop 1280 px | Buka `/` | Bilah atas: tidak ada tombol T, tidak ada ikon tema dan tombol Mobile; ada satu tombol Pengaturan (roda gigi) |
| 2 | Desktop | Klik Pengaturan | Panel samping kanan terbuka (lebar sekitar 26rem), latar digelapkan, fokus di tema aktif, halaman di belakang tidak bergulir |
| 3 | Desktop | Pilih Gelap lalu Terang | Efek lingkaran tumbuh dari tombol yang diklik; dengan Kurangi animasi aktif, tema berganti tanpa efek |
| 4 | Desktop | Pilih Kecil, Normal, Besar, Sangat besar | Ukuran seluruh halaman berubah seketika, termasuk panel; pilihan aktif bertanda |
| 5 | Desktop | Pilih Ringkas | Jarak di isi halaman merapat; bilah atas dan bawah tidak berubah |
| 6 | Desktop | Aktifkan Kontras tinggi | Teks sekunder dan garis tepi lebih tegas di Terang dan Gelap; sorotan fokus keyboard lebih tebal |
| 7 | Desktop | Aktifkan Kurangi animasi | Carousel berhenti geser otomatis; panel tidak beranimasi |
| 8 | Desktop | Tab dan Shift+Tab | Fokus terkunci di dalam panel; tiap kelompok pilihan = satu perhentian Tab |
| 9 | Desktop | Panah kiri/kanan pada pilihan | Fokus pindah dan pilihan langsung berlaku; Home/End ke ujung kelompok |
| 10 | Desktop | Tekan Esc, klik latar, atau Selesai | Panel menutup; fokus kembali ke tombol Pengaturan |
| 11 | Desktop | Muat ulang (F5) | Semua pilihan tetap |
| 12 | Desktop | Aktifkan Tampilan Mobile | Halaman menjadi bingkai ponsel; panel menjadi lembar dari bawah berlebar bingkai |
| 13 | Desktop | Klik Kembalikan ke bawaan | Tema Ikuti perangkat, Normal, Nyaman, animasi dan kontras mati, Tampilan Mobile mati, halaman awal Beranda; ada notifikasi |
| 14 | Ponsel 390 px | Ketuk tiga titik, lalu Pengaturan | Menu menutup; lembar Pengaturan naik dari bawah selebar layar, isi sama persis dengan desktop |
| 15 | Ponsel | Ketuk semua kontrol | Setiap kontrol minimal 44 px, tanpa geser horizontal, juga di ukuran Sangat besar |
| 16 | Ponsel | Ketuk X atau gesek ke area gelap di atas | Lembar menutup |
| 17 | Guest | Buka panel | Tidak ada pilihan "Saat membuka DKE" (diganti ajakan masuk); catatan "Tersimpan di perangkat ini." |
| 18 | Member | Ubah ukuran teks, kontras, Saat membuka DKE | Notifikasi tersimpan; masuk di perangkat lain: pilihan ikut |
| 19 | Member | Matikan koneksi lalu ubah Saat membuka DKE | Pilihan kembali ke semula dan muncul pesan gagal simpan |
| 20 | Guest atau Member | Buka Akun (`/infosys/`) dan halaman Masuk | Tidak ada kontrol pengaturan ganda; hanya tombol Buka Pengaturan |
| 21 | Tanpa JavaScript | Klik tombol Pengaturan | Berpindah ke halaman `/pengaturan` dengan isi panel yang sama |
| 22 | Pembaca layar | Buka panel | Judul "Pengaturan", kelompok bernama (Tema, Ukuran teks, Kerapatan), sakelar dibaca hidup/mati |

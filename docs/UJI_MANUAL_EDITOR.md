# Uji manual: Editor Konten

Prasyarat: `python seed.py --migrate` (versi skema 11), login `admin@dke.test`, dan akun Member uji.

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Sebagai Guest, buka `/konten/baru` dan `/konten/saya` | Dialihkan ke login |
| 2 | Masuk sebagai Member biasa tanpa izin kreator, buka `/konten/baru` dan `/konten/saya` | Keduanya terbuka; tautan "Buat Konten" dan "Konten Saya" tampil |
| 3 | Buka halaman pengelolaan E-Commerce, E-Learning, E-Tutorial, dan Portal sebagai Member tersebut | Halaman terbuka tanpa pengaturan izin per aplikasi |
| 4 | Isi judul, pilih Portal, ketik teks | Toolbar muncul, hitungan kata berubah |
| 5 | Pilih teks, ubah Font ke Serif dan Ukuran ke Besar | Teks berubah; di Pratinjau tetap sama |
| 6 | Terapkan Tebal, Miring, Garis bawah, H2, daftar berpoin dan bernomor, rata tengah | Semua tampil di editor dan Pratinjau |
| 7 | Klik Gambar, pilih PNG kecil, isi teks pengganti | Gambar tersisip; ada di Pratinjau |
| 8 | Coba unggah `.svg`, berkas teks diberi nama `.png`, dan gambar > 5 MB | Ditolak dengan pesan jelas |
| 9 | Tempel (Ctrl+V) teks dari halaman web berformat | Masuk sebagai teks polos |
| 10 | Klik "Simpan draf", lalu buka lewat Konten Saya | Isi dan format kembali utuh; tidak tampil publik |
| 11 | Terbitkan konten langsung | Status Disetujui; konten segera tampil di `/konten/` sebagai Guest |
| 12 | Buat konten lain, pilih "Ajukan tinjauan admin", lalu tolak melalui `/konten/admin` | Alur tinjauan tetap opsional; penulis melihat status Ditolak dan alasan, konten tidak tampil publik |
| 13 | Perbaiki konten ditolak dan ajukan ulang; setujui sebagai Admin | Status Disetujui dan konten tampil publik |
| 14 | Coba sunting konten Member lain dan akses URL langsung | 404; Admin tetap dapat mengelola semua konten |
| 15 | Buka dua tab untuk konten yang sama, simpan di keduanya | Tab kedua mendapat pesan konflik tanpa kehilangan isi |

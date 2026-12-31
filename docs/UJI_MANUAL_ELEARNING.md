# Uji manual E-Learning bagian 1 (UC-EL-01..04, 07)

Prasyarat: `python seed.py --reset && python run.py` (kunci sesi: lihat README, bagian Menjalankan), buka http://127.0.0.1:5000/elearning/ .
Akun: `demo@dke.test` / `Demo12345` (sudah terdaftar di kelas gratis "Prinsip Desain Antarmuka", 2 dari 5 materi).

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Sebagai Guest buka `/elearning/` lalu klik filter Pemula / Menengah / Lanjut | Kartu tersaring; tiap filter menampilkan jumlah; level kosong menampilkanKonten terkait lintas modul #136

Tujuan

Memperkuat rasa ekosistem, bukan 6 aplikasi terpisah.

Usulan

Di halaman detail, tampilkan rekomendasi konten terkait dari modul lain (artikel → kelas/tutorial/thread, kelas → tutorial, dll.). Bisa berdasarkan kategori atau kata kunci sederhana.

Kriteria selesai

     Minimal 2 modul menampilkan konten terkait
     Tautan berfungsi dan relevan
     Empty state jika tidak ada terkait
     Tes dasar


 empty state |
| 2 | Ubah URL menjadi `?level=ngawur` | Catatan "Filter level tidak dikenal", semua kelas tampil |
| 3 | Guest buka detail kelas, klik "Masuk untuk mengikuti kelas" | Diarahkan ke halaman masuk, setelah masuk kembali ke detail kelas |
| 4 | Guest buka langsung `/elearning/kelas/1/materi/1` | Diarahkan ke halaman masuk (`?next=`) |
| 5 | Masuk sebagai demo, buka detail kelas berbayar | Tombol "Beli di E-Commerce"; tidak ada tombol enroll gratis |
| 6 | Buka `/elearning/kelas/<id kelas yang belum diikuti>/materi/1` | Kembali ke detail kelas + toast merah "Anda belum terdaftar di kelas ini..." |
| 7 | Daftar Kelas: kartu kelas yang sudah diikuti | Menampilkan progress bar dan tombol Lanjutkan belajar |
| 8 | Buka Kelas Saya | Kartu kelas + progres, kartu "Target belajar hari ini" |
| 9 | Ruang Belajar materi 3: klik Tandai Selesai | Tanpa reload: tombol jadi "Selesai · Batalkan", bab 3 tercentang, progress bar naik 40% → 60% dalam 240 ms, toast hijau |
| 10 | Klik tombol sekali lagi | Tanda selesai dibatalkan, progres kembali 40%, toast biru |
| 11 | Klik Sebelumnya / Berikutnya, lalu materi pertama dan terakhir | Tombol di ujung menjadi nonaktif ("Ini materi terakhir") |
| 12 | Muat ulang halaman setelah menandai selesai | Progres dan centang bab bertahan (dibaca dari database) |
| 13 | Beli kursus Python lewat E-Commerce (pembayaran simulasi), klik "Mulai belajar di Kelas Saya" | Kursus langsung ada di Kelas Saya; materi 2 berupa video (embed) |
| 14 | Pengaturan: pilih 1,5× dan target 45 menit, Simpan | Toast hijau; data bertahan; materi video memakai kecepatan 1,5× (upaya terbaik untuk YouTube/Vimeo) |
| 15 | Pengaturan: target 0 atau "abc" | Pesan inline, data tidak tersimpan |
| 16 | Mobile View / layar sempit | Satu kolom; daftar bab menjadi tombol "Daftar bab" yang bisa dibuka |
| 17 | Mode gelap | Semua kartu, sidebar, dan progress bar tetap terbaca |
| 18 | Aktifkan Reduce motion di sistem/peramban lalu buka Mobile View | Kartu, progress, centang, dan popover tidak bergerak; tombol, Escape, dan klik di luar popover tetap langsung berfungsi |

## CMS Kelas Kreator

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 19 | Masuk sebagai Member, buka `/elearning/kreator/kelas`, buat kelas dengan judul, deskripsi, kategori, harga, dan thumbnail | Kelas tersimpan sebagai Draft; tidak muncul pada Daftar Kelas atau katalog E-Commerce |
| 20 | Tambahkan beberapa materi teks, unggah gambar, lalu gunakan tombol Naik/Turun | Materi dan gambar tersimpan; urutan materi berubah dan tampil di Ruang Belajar setelah kelas terbit |
| 21 | Terbitkan kelas tanpa materi | Publikasi ditolak dengan petunjuk menambahkan materi |
| 22 | Tambahkan minimal satu materi dan klik Terbitkan | Kelas langsung muncul di Daftar Kelas tanpa antrean admin |
| 23 | Terbitkan kelas berbayar dan buka E-Commerce | Produk resmi kelas otomatis aktif; checkout tetap membuat enrollment |
| 24 | Buat dan terbitkan kelas gratis dengan harga 0 | Detail kelas menawarkan enrollment gratis dan produk tidak muncul sebagai barang berbayar |
| 25 | Ubah kelas terbit dan simpan sebagai draft | Kelas dan produk terkait ditarik dari katalog; enrollment yang sudah tercatat tetap ada |
| 26 | Coba mengedit kelas dari akun kreator lain | Halaman edit mengembalikan 404; kreator hanya dapat mengelola kelas miliknya |
| 27 | Buat produk Kursus Digital di E-Commerce dengan kelas milik kreator lain | Ditolak; harga kelas tidak berubah |

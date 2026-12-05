# Uji manual: CMS Produk E-Commerce

Persiapan: jalankan migrasi (`python seed.py --migrate`), `python run.py`, dan masuk sebagai Member yang diberi izin
Editor Konten oleh admin (`/infosys/admin?tab=akun`). Akun admin tersedia dari seed.

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Sebagai Member tanpa izin editor buka `/ecommerce/kreator/produk` | Server menolak akses (403); menu Kelola Produk tidak tampil |
| 2 | Sebagai Member berizin buka `/ecommerce/kreator/produk`, lalu buat produk dengan kategori, nama, deskripsi, harga dan thumbnail | Produk tersimpan sebagai Draft, pemilik melihatnya di Kelola Produk, produk belum ada di katalog publik |
| 3 | Tambahkan beberapa gambar pendukung, simpan draft, lalu buka edit produk | Thumbnail dan gambar galeri tersimpan; gambar format tidak didukung atau berkas palsu ditolak |
| 4 | Buka URL slug produk draft dan cari namanya dari Beranda | Detail tidak ditemukan dan produk tidak muncul pada pencarian |
| 5 | Ubah produk menjadi Ajukan Persetujuan | Status Menunggu Persetujuan dan masuk ke halaman admin |
| 6 | Sebagai admin buka `/ecommerce/admin/produk`, tinjau deskripsi dan gambar, lalu tolak dengan alasan | Produk tetap nonaktif; pemilik melihat alasan penolakan |
| 7 | Perbaiki produk yang ditolak dan ajukan ulang | Status kembali Menunggu Persetujuan dan alasan lama dibersihkan |
| 8 | Setujui produk dari halaman admin | Produk aktif dan muncul di katalog, detail, galeri, dan pencarian publik |
| 9 | Tambahkan produk yang disetujui ke keranjang dan selesaikan checkout | Order, item, notifikasi, log, dan riwayat transaksi tetap berfungsi |
| 10 | Edit produk yang sudah disetujui dan simpan sebagai draft | Produk langsung tersembunyi dan tidak dapat dibeli sampai disetujui ulang |
| 11 | Coba edit produk milik Member lain menggunakan URL edit langsung | 404; admin tetap dapat mengelola produk |
| 12 | Ajukan produk Kursus Digital yang terkait kelas belum disetujui | Admin tidak dapat menyetujui produk sampai kelas E-Learning disetujui; `course_id` tetap terhubung |

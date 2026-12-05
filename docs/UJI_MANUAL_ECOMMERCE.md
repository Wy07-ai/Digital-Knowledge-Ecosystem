# Uji manual: CMS Produk E-Commerce

Persiapan: jalankan migrasi (`python seed.py --migrate`), `python run.py`, dan masuk sebagai Member yang diberi
izin kreator **E-Commerce** oleh admin (`/infosys/admin?tab=akun`). Akun admin tersedia dari seed.

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Sebagai Member tanpa izin E-Commerce buka `/ecommerce/kreator/produk` | Server menolak akses (403); menu Kelola Produk tidak tampil |
| 2 | Beri akun izin Portal saja, lalu buka `/ecommerce/kreator/produk` | Server tetap menolak akses (403) |
| 3 | Sebagai Kreator berizin E-Commerce buka `/ecommerce/kreator/produk`, lalu buat produk dengan kategori, nama, deskripsi, harga dan thumbnail | Produk tersimpan sebagai Draft, pemilik melihatnya di Kelola Produk, produk belum ada di katalog publik |
| 4 | Tambahkan beberapa gambar pendukung, simpan draft, lalu buka edit produk | Thumbnail dan gambar galeri tersimpan; gambar format tidak didukung atau berkas palsu ditolak |
| 5 | Buka URL slug produk draft dan cari namanya dari Beranda | Detail tidak ditemukan dan produk tidak muncul pada pencarian |
| 6 | Ubah produk menjadi Ajukan Persetujuan | Status Menunggu Persetujuan dan masuk ke halaman admin |
| 7 | Sebagai admin buka `/ecommerce/admin/produk`, tinjau deskripsi dan gambar, lalu tolak dengan alasan | Produk tetap nonaktif; pemilik melihat alasan penolakan |
| 8 | Perbaiki produk yang ditolak dan ajukan ulang | Status kembali Menunggu Persetujuan dan alasan lama dibersihkan |
| 9 | Setujui produk dari halaman admin | Produk aktif dan muncul di katalog, detail, galeri, dan pencarian publik |
| 10 | Tambahkan produk yang disetujui ke keranjang dan selesaikan checkout | Order, item, notifikasi, log, dan riwayat transaksi tetap berfungsi |
| 11 | Edit produk yang sudah disetujui dan simpan sebagai draft | Produk langsung tersembunyi dan tidak dapat dibeli sampai disetujui ulang |
| 12 | Coba edit produk milik Kreator lain menggunakan URL edit langsung | 404; admin tetap dapat mengelola produk |
| 13 | Ajukan produk Kursus Digital yang terkait kelas belum disetujui | Admin tidak dapat menyetujui produk sampai kelas E-Learning disetujui; `course_id` tetap terhubung |

# Uji manual: CMS Produk E-Commerce

Persiapan: jalankan migrasi (`python seed.py --migrate`), `python run.py`, dan masuk sebagai Member biasa.
Menu Kelola Produk tersedia bagi semua akun yang masuk.

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Sebagai Member tanpa izin khusus buka `/ecommerce/kreator/produk` | Halaman Kelola Produk terbuka |
| 2 | Buat produk dengan kategori, nama, deskripsi, harga dan thumbnail; klik Terbitkan | Produk langsung aktif dan muncul di katalog, detail, serta pencarian |
| 3 | Tambahkan beberapa gambar pendukung, simpan draft, lalu buka edit produk | Thumbnail dan gambar galeri tersimpan; gambar format tidak didukung atau berkas palsu ditolak |
| 4 | Buka URL slug produk draft dan cari namanya dari Beranda | Detail tidak ditemukan dan produk tidak muncul pada pencarian |
| 5 | Tambahkan produk terbit ke keranjang dan selesaikan checkout | Order, item, notifikasi, log, dan riwayat transaksi tetap berfungsi |
| 6 | Edit produk terbit dan simpan sebagai draft | Produk langsung tersembunyi dan tidak dapat dibeli |
| 7 | Coba edit produk milik pengguna lain menggunakan URL edit langsung | 404; admin tetap dapat mengelola produk |
| 8 | Pilih kelas milik kreator lain saat membuat produk Kursus Digital | Form menolak produk; tidak ada perubahan pada kelas atau harga pemilik lain |
| 9 | Terbitkan produk Kursus Digital untuk kelas milik sendiri | Produk aktif hanya jika kelas telah terbit dan harganya lebih dari nol |

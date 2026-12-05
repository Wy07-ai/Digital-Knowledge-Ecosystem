# Uji Manual CMS E-Tutorial dan Portal

## Persiapan

1. Migrasikan database lama dengan `python seed.py --migrate`; database kosong memakai skema terbaru.
2. Siapkan akun Kreator dengan izin **E-Tutorial** dan **Portal** yang diberikan Admin > Akun; siapkan satu Member tanpa izin dan satu akun admin.
3. Login menggunakan akun kreator. Tautan CMS tersedia pada menu E-Tutorial dan Portal.

## E-Tutorial

1. Buka `/etutorial/kreator/tutorial`, buat tutorial, lalu isi judul, ringkasan, kategori, dan thumbnail.
2. Simpan sebagai draf. Pastikan tutorial muncul di daftar kreator dengan status **Draf**, tetapi tidak muncul di daftar publik atau pencarian.
3. Buka pengelolaan langkah, tambahkan setidaknya dua langkah. Gunakan editor terpadu untuk teks dan gambar; simpan.
4. Ubah urutan langkah dengan tombol **Naik/Turun**, lalu pastikan urutannya sesuai pada daftar langkah dan pratinjau.
5. Ajukan tutorial. Pastikan status menjadi **Menunggu Persetujuan** dan konten tetap tersembunyi untuk pengunjung.
6. Sebagai admin, buka `/etutorial/admin/tutorial`, tolak pengajuan dengan alasan, lalu pastikan alasan terlihat oleh kreator.
7. Sebagai kreator, perbaiki tutorial dan ajukan kembali. Setujui sebagai admin.
8. Pastikan tutorial, thumbnail, gambar langkah, urutan, dan bookmark tampil di halaman publik. Coba akses pengelolaan tutorial dari akun kreator lain; perubahan harus ditolak.

## Portal

1. Buka `/portal/kreator/artikel`, buat artikel dan isi judul, ringkasan, kategori, serta thumbnail.
2. Simpan sebagai draf. Pastikan artikel terlihat pada daftar kreator, tetapi tidak muncul di Portal, detail publik, kategori, atau hasil pencarian.
3. Isi artikel dengan editor terpadu, sisipkan gambar melalui tombol unggah, lalu simpan.
4. Ajukan artikel. Sebagai admin, buka `/portal/admin/artikel`, tolak dengan alasan, lalu pastikan kreator dapat memperbaiki dan mengajukan ulang.
5. Setujui pengajuan sebagai admin. Pastikan artikel beserta thumbnail dan gambar isi muncul di Portal dan halaman detail.
6. Coba mengedit artikel menggunakan akun kreator lain; perubahan harus ditolak.

## Pemeriksaan tambahan

- Unggah berkas yang bukan gambar sebagai thumbnail dan gambar isi; server harus menolak unggahan dengan pesan kesalahan.
- Periksa konten yang belum disetujui melalui pencarian langsung; hasil tidak boleh mengungkap judul atau ringkasan.
- Jalankan tes otomatis terkait: `python -m unittest tests.test_content_cms_tutorial_portal tests.test_etutorial tests.test_portal tests.test_search tests.test_search_fts tests.test_migrations`.

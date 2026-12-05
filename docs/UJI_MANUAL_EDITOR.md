# Uji manual: Editor Konten

Prasyarat: `python seed.py --migrate` (versi skema 11), login `admin@dke.test`, dan akun Member uji.

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Login sebagai Member biasa, buka `/konten/baru` | 403 (tidak ada tab "Konten Saya") |
| 2 | Admin > Akun, pilih Portal, lalu "Beri akses" untuk Member itu | Peran efektif menjadi Kreator-Portal; `/konten/baru` terbuka |
| 3 | Coba buka `/ecommerce/kreator/produk` dan `/etutorial/kreator/tutorial` dengan akun itu | Keduanya mendapat 403; izin Portal tidak memberi akses ke aplikasi lain |
| 4 | Isi judul, pilih Portal, ketik teks | Toolbar muncul, hitungan kata berubah |
| 5 | Pilih teks, ubah Font ke Serif dan Ukuran ke Besar | Teks berubah; di Pratinjau tetap sama |
| 6 | Terapkan Tebal, Miring, Garis bawah, H2, daftar berpoin dan bernomor, rata tengah | Semua tampil di editor dan Pratinjau |
| 7 | Klik Gambar, pilih PNG kecil, isi teks pengganti | Gambar tersisip; ada di Pratinjau |
| 8 | Coba unggah `.svg`, berkas teks diberi nama `.png`, dan gambar > 5 MB | Ditolak dengan pesan jelas |
| 9 | Tempel (Ctrl+V) teks dari halaman web berformat | Masuk sebagai teks polos |
| 10 | Klik "Simpan draf", lalu buka lewat Konten Saya | Isi dan format kembali utuh; tidak tampil publik |
| 11 | Ajukan persetujuan lalu buka `/konten/admin` sebagai Admin dan tolak dengan alasan | Kreator melihat status Ditolak dan alasan; konten tidak tampil publik |
| 12 | Perbaiki konten, ajukan ulang, lalu setujui sebagai Admin | Status Disetujui; konten tampil di `/konten/` sebagai Guest |
| 13 | Sebagai Kreator kirim `action=publish` langsung, lalu coba sunting konten orang lain | Terbit langsung mendapat 403; konten orang lain mendapat 404 |
| 14 | Sunting konten Disetujui sebagai Kreator dan simpan/ajukan perubahan | Konten langsung ditarik dari publik sampai disetujui ulang |
| 15 | Buka dua tab untuk konten yang sama, simpan di keduanya | Tab kedua mendapat pesan konflik tanpa kehilangan isi |

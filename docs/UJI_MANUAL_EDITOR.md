# Uji manual: Editor Konten

Prasyarat: `python seed.py --migrate` (versi skema 6), login `admin@dke.test`, atau Member yang diberi izin di Admin > Akun.

| # | Langkah | Hasil yang diharapkan |
|---|---------|-----------------------|
| 1 | Login sebagai Member biasa, buka `/konten/baru` | 403 (tidak ada tab "Konten Saya") |
| 2 | Admin > Akun > "Beri izin editor" pada Member itu, login ulang | Tab "Konten Saya" muncul; `/konten/baru` terbuka |
| 3 | Isi judul, pilih aplikasi, ketik teks | Toolbar muncul, hitungan kata berubah |
| 4 | Pilih teks, ubah Font ke Serif dan Ukuran ke Besar | Teks berubah; di Pratinjau tetap sama |
| 5 | Terapkan Tebal, Miring, Garis bawah, H2, daftar berpoin dan bernomor, rata tengah | Semua tampil di editor dan Pratinjau |
| 6 | Klik Gambar, pilih PNG kecil, isi teks pengganti | Gambar tersisip; ada di Pratinjau |
| 7 | Coba unggah `.svg`, berkas teks diberi nama `.png`, dan gambar > 5 MB | Ditolak dengan pesan jelas |
| 8 | Tempel (Ctrl+V) teks dari halaman web berformat | Masuk sebagai teks polos |
| 9 | Klik "Simpan draf", lalu buka lewat Konten Saya | Isi dan format kembali utuh |
| 10 | Ubah dan simpan lagi, lalu "Terbitkan" | Pindah ke halaman baca; tampil di `/konten/` sebagai Guest |
| 11 | Sunting konten terbit, simpan; "Kembalikan ke draf" | Perubahan langsung tampil; setelah ditarik, Guest mendapat 404 |
| 12 | Buka dua tab untuk konten yang sama, simpan di keduanya | Tab kedua mendapat pesan konflik tanpa kehilangan isi |
| 13 | Member lain membuka `/konten/<id>/sunting` milik Anda | 404 |

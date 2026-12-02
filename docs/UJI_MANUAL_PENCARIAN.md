# Uji manual pencarian terpadu (/cari)

Prasyarat: `python seed.py --reset && python run.py`, buka http://127.0.0.1:5000/ di Chrome/Edge. Uji sebagai Guest dan sebagai Member
(akun seed, lihat [`PANDUAN_FITUR_APLIKASI.md`](PANDUAN_FITUR_APLIKASI.md#database-dan-data-contoh)). Berkas terkait:
`app/search.py` (kueri), rute `main.search` di `app/main/routes.py`, `app/templates/main/search.html`,
`app/templates/_components/search_trigger.html`, `app/static/js/search.js`, dan `app/static/css/custom.css` (bagian 6 dan 6a).

Mesin pencarian: **SQLite FTS5** (tabel `search_index`, migrasi `004_pencarian_fts5.sql`). Database lama perlu `python seed.py --migrate` sekali;
`python seed.py --reindex` membangun ulang indeks bila perlu. Aturan mencocokkan: **per kata** (bukan substring), huruf besar/kecil dan aksen
diabaikan, kata yang diketik **di akhir** kueri dianggap awalan ("pyth" menemukan "Python"), tanda baca diabaikan. Rincian: `ARSITEKTUR_DAN_KEAMANAN.md`.

Tes otomatis: `python -m unittest tests.test_search tests.test_search_fts -v`, lalu `python -m unittest discover -s tests` sebelum PR.

Cara menguji dua mode tampilan:
- **Layar sempit**: biarkan Mobile View mati, lalu atur lebar jendela atau DevTools Device Toolbar (di bawah 768 px).
- **Mobile View di desktop**: jendela 1280 px, klik tombol "Mobile" di bilah atas (`data-view='mobile'`). Lebar viewport tetap 1280 px,
  jadi kelas responsif Tailwind (`md:`) tidak berlaku; karena itu pencarian memakai `dke-hide-mobile` dan `dke-show-mobile`.

Daftar periksa untuk setiap baris: tidak ada teks yang saling menimpa atau terpotong, tidak ada gulir horizontal, target sentuh
minimal 44 px, dan kontras terbaca di tema Terang dan Gelap.

## Bilah atas

| # | Lebar | Mode tampilan | Akun | Langkah | Hasil yang diharapkan |
|---|-------|---------------|------|---------|-----------------------|
| 1 | 1280 px | Mobile View mati | Guest | Buka `/` | Di bilah atas, sebelum tombol tema, ada kolom pencarian dengan ikon kaca pembesar dan petunjuk "Cari kelas, produk, tutorial..."; tidak ada tombol ikon terpisah |
| 2 | 1280 px | Mobile View mati | Member | Buka `/` | Kolom pencarian sama; tombol tema, Mobile, lonceng, dan profil tetap tampil dan tidak terdorong keluar bilah |
| 3 | 1280 px | Mobile View mati | Guest | Klik kolom pencarian | Kolom melebar dengan halus, latar menjadi putih, ada cincin fokus putih; petunjuk tetap terbaca |
| 4 | 1280 px | Mobile View mati | Guest | Tekan Tab dari ikon Beranda sampai ke kolom | Kolom bisa difokus keyboard; cincin fokus tampak jelas |
| 5 | 1280 px | Mobile View mati | Guest | Tekan `/` di halaman mana pun (fokus di luar kolom isian) | Fokus pindah ke kolom pencarian dan isinya terpilih |
| 6 | 1280 px | Mobile View mati | Member | Buka `/forum/buat`, klik kolom judul topik, ketik `/` | Karakter `/` masuk ke kolom judul; fokus tidak direbut |
| 7 | 1280 px | Mobile View mati | Guest | Ketik `kelas` lalu tekan Enter | Peramban membuka `/cari?q=kelas`; kolom di bilah atas tetap berisi `kelas` |
| 8 | 1280 px | Mobile View mati | Guest | Buka `/ecommerce/` | Kolom pencarian tampil dan menuju `/cari`; judul aplikasi di bilah atas tetap terbaca (terpotong dengan elipsis bila sempit) |
| 9 | 1280 px | Mobile View nyala | Guest | Klik "Mobile" | Kolom pencarian hilang; muncul tombol ikon kaca pembesar di sisi kanan, sebelum tombol tema |
| 10 | 1280 px | Mobile View nyala | Guest | Klik tombol ikon | Membuka `/cari` dengan kata kunci kosong; kursor langsung berada di kolom pencarian halaman |
| 11 | 1280 px | Mobile View nyala | Guest | Tekan `/` di luar kolom isian | Karakter tidak diambil alih (kolom bilah atas tersembunyi), tidak ada galat |
| 12 | 360, 390, 430 px | Layar sempit | Guest dan Member | Buka `/` | Hanya tombol ikon yang tampil (tanpa kolom); tingginya minimal 44 px; bilah atas tidak meluap |
| 13 | 360 px | Layar sempit | Guest | Buka `/cari` | Di atas hasil ada kolom pencarian halaman dengan tombol "Cari"; kursor sudah di dalam kolom (autofokus) |
| 14 | 1280 px | Mobile View nyala lalu mati | Guest | Klik "Mobile" dua kali | Bilah atas kembali menampilkan kolom pencarian |
| 15 | 1280 px | Mobile View mati | Guest | Aktifkan pembaca layar, buka `/` | Kolom diumumkan sebagai pencarian dengan label "Cari kelas, produk, tutorial, artikel, atau topik"; tombol ikon (mobile) diumumkan "Cari" |

## Halaman hasil

Siapkan data dengan kata kunci yang ada di seed, mis. `python` (kelas, tutorial, topik) atau `belajar`.

| # | Skenario | Langkah | Hasil yang diharapkan |
|---|----------|---------|-----------------------|
| 16 | Guest bisa mencari | Tanpa masuk, buka `/cari?q=python` | Status 200; hasil dikelompokkan per jenis; tiap kelompok punya ikon dan warna aksen aplikasinya |
| 17 | Member bisa mencari | Masuk, ulangi baris 16 | Hasil sama dengan Guest |
| 18 | Label kelompok | Cari kata yang ada di semua jenis | Label berturut-turut: Kelas (E-Learning), Produk (E-Commerce), Tutorial (E-Tutorial), Artikel (Portal), Topik (Forum). Forum berlabel "Topik", bukan nama lain |
| 19 | Tiap hasil menaut ke detail | Klik satu hasil per jenis | Kelas membuka `/elearning/kelas/<id>`, produk `/ecommerce/produk/<slug>`, tutorial `/etutorial/tutorial/<slug>`, artikel `/portal/artikel/<slug>`, topik `/forum/thread/<id>`; semuanya status 200 |
| 20 | Kata kunci disorot | Cari `python` | Kata yang cocok pada judul dan cuplikan tampil tebal dengan latar aksen; huruf besar/kecil tidak berpengaruh |
| 21 | Kata kunci kosong | Buka `/cari` atau `/cari?q=` | Empty state "Cari di seluruh DKE" dengan satu kalimat dan satu tombol; tidak ada hasil |
| 22 | Hanya spasi | Buka `/cari?q=%20%20` | Sama seperti baris 21 |
| 23 | Kata kunci terlalu pendek | Cari `a` | Empty state "Kata kunci terlalu pendek" dengan petunjuk minimal 2 karakter; tidak ada hasil |
| 24 | Tanpa hasil | Cari `zzqxkv` | Empty state "Tidak ada hasil untuk “zzqxkv”" dengan saran mengganti kata kunci; hanya satu empty state |
| 25 | Pembatasan jumlah | Cari kata yang cocok dengan lebih dari 5 kelas (mis. `belajar`) | Tiap jenis menampilkan maksimal 5 hasil; ada tautan "Lihat semua N hasil <jenis>" bila lebih |
| 26 | Filter jenis | Klik chip "Kelas" (atau buka `/cari?q=belajar&jenis=kelas`) | Hanya kelompok Kelas yang tampil, sampai 20 hasil; chip "Kelas" bertanda aktif; angka di chip tetap jumlah sebenarnya |
| 27 | Jenis tak dikenal | Buka `/cari?q=python&jenis=hantu` | Catatan "Jenis hasil itu tidak dikenal, jadi semua jenis dicari."; semua kelompok tampil |
| 28 | Jenis tanpa kecocokan | Cari `python` dengan `jenis=produk` (bila produk tidak cocok) | Empty state "Tidak ada produk yang cocok" dengan tombol "Lihat semua hasil" |
| 29 | Kata kunci panjang | Tempel 150 karakter ke kolom lalu kirim | Kolom hanya menerima 100 karakter (`maxlength`); `/cari?q=` dengan 150 karakter tetap berhasil dan dipotong di server |
| 30 | Breadcrumb dan Kembali | Buka `/cari?q=python` | Di atas judul ada tombol "Kembali ke Beranda" dan jejak halaman "Beranda > Pencarian"; tombol Kembali membuka `/` |
| 31 | Tanpa JavaScript | Matikan JavaScript di peramban, ketik kata di kolom bilah atas, tekan Enter | Pencarian tetap berjalan (formulir GET); halaman hasil tampil lengkap |

## Konten tersembunyi dan keamanan

| # | Skenario | Langkah | Hasil yang diharapkan |
|---|----------|---------|-----------------------|
| 32 | Kelas belum terbit | Di `instance/dke.db`: `UPDATE courses SET is_published = 0 WHERE id = 1;` lalu cari judul kelas itu | Kelas tidak muncul di hasil, tidak ikut terhitung di chip dan jumlah. Kembalikan: `SET is_published = 1` |
| 33 | Produk tidak aktif | `UPDATE products SET is_active = 0 WHERE id = 1;` lalu cari namanya | Produk tidak muncul dan tidak terhitung. Kembalikan: `SET is_active = 1` |
| 34 | Persen bukan wildcard | Buat kelas berjudul `Diskon 100% Hemat` dan `Diskon 1000 Hemat`, cari `100%` | Hanya yang berjudul `100` yang muncul; `1000` tidak ikut (angka dicocokkan utuh bila kueri tidak berakhir pada angka itu) |
| 35 | Garis bawah memisahkan kata | Buat judul `snake_case` dan `snakeXcase`, cari `snake_case` | Hanya `snake_case` yang muncul (kata `snake` dan `case`); `snakeXcase` adalah satu kata lain |
| 36 | Garis miring terbalik | Cari `c:\data` | Tidak ada galat 500. Tanda baca memisahkan kata, jadi yang dicari kata `c` dan `data`: judul `Path C:\data` maupun `Path C:data` cocok |
| 37 | Hanya tanda baca | Cari `%%`, `__`, `%_`, `""`, `***`, dan `()` | Tidak ada hasil (bukan semua data) dan tidak ada galat 500 |
| 38 | Skrip tidak dijalankan | Cari `<script>alert(1)</script>` | Tidak ada kotak peringatan; kata kunci tampil sebagai teks di kolom, judul "Tidak ada hasil untuk ...", dan catatan jumlah; sumber halaman memuat `&lt;script&gt;` |
| 39 | Skrip dari konten | Buat topik Forum berisi `<script>alert(1)</script>` lalu cari `alert` | Cuplikan menampilkan teks tag apa adanya; tidak ada kotak peringatan |
| 40 | Kutip di kata kunci | Cari `" autofocus onfocus=alert(1) x="` | Kolom hanya berisi teks tersebut; tidak ada kotak peringatan dan atribut baru tidak muncul |
| 41 | Tanpa data akun | Cari email seed (mis. `rina@dke.test`) dan nama pengguna | Tidak ada hasil; email dan data akun tidak pernah tampil |
| 42 | Isi artikel tidak dicari | Cari kata yang hanya ada di isi artikel (bukan judul atau kutipan) | Artikel itu tidak muncul |
| 43 | Tema Gelap | Ganti ke tema Gelap, ulangi baris 16, 20, dan 3 | Teks, sorotan, chip, dan kolom pencarian bilah atas terbaca; tidak ada teks gelap di atas latar gelap |
| 44 | Reduce motion | Aktifkan "Reduce motion" di OS, fokuskan kolom bilah atas | Kolom langsung berubah tanpa animasi lebar |

## Mencocokkan per kata (FTS5)

Siapkan beberapa kelas/produk/topik dengan judul dan isi yang dikenal (atau pakai seed: `python`, `flask`, `belajar`).

| # | Skenario | Langkah | Hasil yang diharapkan |
|---|----------|---------|-----------------------|
| 45 | Awalan kata terakhir | Cari `pyth` | Menemukan konten berisi "Python" |
| 46 | Kata lain harus utuh | Cari `pemrog python` (kata pertama dipotong) | Tidak menemukan "Pemrograman Python" (hanya kata terakhir yang awalan) |
| 47 | Bukan substring | Cari `thon` | Tidak menemukan "Python" |
| 48 | Semua kata harus ada | Cari `python flask` lalu `python zzqxkv` | Baris pertama: hanya konten yang memuat keduanya; kedua: tidak ada hasil |
| 49 | Operator hanyalah kata | Cari `python OR zzqxkv`, `python NOT flask`, `title:python`, `NEAR(python flask)` | Tidak ada galat. `OR`, `NOT`, `title:`, dan `NEAR` diperlakukan sebagai kata biasa, jadi tidak menemukan apa-apa (bukan "python atau ...") |
| 50 | Aksen dan huruf besar | Buat judul `Café Menu`, cari `CAFE` dan `café` | Keduanya menemukannya |
| 51 | Judul diutamakan | Buat dua kelas: judul `Nebula Lanjut` dan judul lain yang isinya menyebut `nebula` 3 kali; cari `nebula` | `Nebula Lanjut` berada di atas |
| 52 | Muatan SQL/FTS | Cari `' OR 1=1 --`, `"; DROP TABLE courses; --`, `NEAR(`, `*`, `"`, dan 500 karakter `a` | Tidak ada galat 500, tabel tetap utuh (`SELECT COUNT(*) FROM courses`), hasil kosong atau wajar |
| 53 | Indeks terbarui otomatis | Ubah judul sebuah topik lewat `UPDATE threads SET title = 'Judul Baru Xyz' WHERE id = 1;`, cari `xyz` | Topik itu langsung muncul; judul lama tidak lagi menemukannya |
| 54 | Kunjungan tidak mengubah indeks | Buka sebuah artikel berkali-kali | Hasil pencarian tetap; (opsional) `SELECT * FROM search_index WHERE kind = 'artikel'` tidak berubah |
| 55 | Indeks basi tidak membocorkan | `INSERT INTO search_index(rowid,title,body,kind,ref_id) VALUES (8*1+1,'Bocor Uji','','kelas',1);` setelah `UPDATE courses SET is_published=0 WHERE id=1;`, cari `bocor` | Tidak ada hasil (setiap kueri memeriksa ulang status di tabel asli). Pulihkan: `python seed.py --reindex` dan `SET is_published=1` |
| 56 | Pemulihan indeks | `DELETE FROM search_index;` lalu `python seed.py --reindex` | Keluar "Indeks pencarian dibangun ulang: kelas N, produk N, ..."; pencarian pulih |
| 57 | Database lama | Pada salinan database versi 3 (belum migrasi), buka `/cari?q=python` | Tetap berfungsi (cadangan LIKE), bukan galat 500; `python seed.py --migrate` lalu mengaktifkan FTS5 |
| 58 | Lokal tanpa internet | Putuskan jaringan (mode pesawat) dengan server berjalan di komputer yang sama, cari `python` | Pencarian tetap bekerja: mesin ada di berkas SQLite lokal, tanpa layanan luar |

## Satu jalur pencarian: ikon header dan tab "Cari"

| # | Lebar | Langkah | Hasil yang diharapkan |
|---|-------|---------|-----------------------|
| 59 | 360 px | Di bilah atas ketuk ikon kaca pembesar | Membuka `/cari`, kolom pencarian halaman terfokus |
| 60 | 360 px | Ketuk tab "Cari" di bilah navigasi bawah | Membuka `/cari` yang sama; tab "Cari" bertanda aktif |
| 61 | 360 px | Cari `python` dari kedua jalur | Hasil identik: dikelompokkan per aplikasi, tiap kelompok menyebut jenis (Kelas, Produk, ...) dan nama aplikasinya (E-Learning, ...) |
| 62 | 1280 px | Ketik di kolom bilah atas lalu Enter | `/cari?q=...` dengan hasil yang sama |

## Konten terkait

Muncul di halaman kelas, tutorial, artikel, dan topik. Mencari konten dari **semua aplikasi** berdasarkan kata kunci judul dan nama kategori;
kata umum ("cara", "untuk", ...) diabaikan. Maksimal 6 item, maksimal 2 per jenis, konten itu sendiri tidak ikut.

| # | Skenario | Langkah | Hasil yang diharapkan |
|---|----------|---------|-----------------------|
| 63 | Kelas | Buka `/elearning/kelas/1` (Dasar Pemrograman Python...) | Di bawah isi ada "Konten terkait": mis. produk kursus yang sama (E-Commerce), kelas, artikel, dan tutorial lain; tiap kartu menyebut aplikasi, jenis, judul, dan alasan ("Kata kunci sama: ...") |
| 64 | Tutorial | Buka tutorial Flask | Memuat produk E-Book Flask (E-Commerce), topik Forum, dan artikel yang menyebut Flask |
| 65 | Artikel | Buka salah satu artikel | Bagian "Konten terkait" tampil di bawah "Artikel terkait" yang sudah ada; alasan bisa memuat "Kategori sama" |
| 66 | Topik | Buka `/forum/thread/1` | Memuat konten dengan kata kunci sama; bila kurang, topik sekategori dilengkapi ("Kategori sama: ...") |
| 67 | Tidak ada duplikat | Perhatikan daftar | Konten yang sedang dibuka tidak muncul; tidak ada jenis yang lebih dari 2 kartu |
| 68 | Tautan | Klik tiap kartu | Membuka halaman detail dengan status 200 |
| 69 | Layar sempit | 360 px | Kartu satu kolom, nama aplikasi dan jenis terbaca, tidak ada gulir horizontal; di 640 px ke atas dua kolom |
| 70 | Konten terlarang | `UPDATE courses SET is_published=0 WHERE id=2;` lalu buka halaman yang tadinya menampilkan kelas 2 sebagai terkait | Kelas 2 tidak lagi muncul. Pulihkan `SET is_published=1` |
| 71 | Produk nonaktif | `UPDATE products SET is_active=0 WHERE id=1;` lalu buka halaman kelas 1 | Produk itu hilang dari "Konten terkait". Pulihkan `SET is_active=1` |
| 72 | Tanpa keterkaitan | Buat topik berjudul hanya kata umum ("Cara untuk dan yang") tanpa kategori sama | Halaman tidak memuat judul "Konten terkait" sama sekali (bukan bagian kosong) |
| 73 | Judul berbahaya | Buat topik berjudul `Flask <script>alert(1)</script>` | Di kartu terkait tampil sebagai teks; tidak ada kotak peringatan |
| 74 | Tema Gelap | Ganti tema Gelap | Kartu, lencana aplikasi, dan alasan terbaca |

# Pengerjaan Kuis E-Learning

Melanjutkan [Pengelolaan Kuis](PENGELOLAAN_KUIS.md). Struktur kuis, bank soal, dan aturan penilaian
(`app/elearning/scoring.py`) tidak diubah.

## Memperbarui database lama
Cadangkan `instance/dke.db`, lalu `python migrate.py` (versi skema 15). Migrasi 015 menambah kolom
`started_at`, `submitted_at`, `auto_submitted`, `last_saved_at`, `result_json` pada `quiz_attempts`.
Percobaan lama dipertahankan; waktu mulainya tidak pernah tercatat, jadi lama pengerjaannya tampil
"Tidak tercatat".

## Alur
1. Detail kelas > **Kerjakan kuis**. Hanya peserta terdaftar. Halaman awal memuat judul, deskripsi, jumlah soal,
   durasi, nilai lulus, dan sisa percobaan. Kuis draf atau terhapus tidak bisa dibuka (404).
2. **Mulai kuis** (POST ber-CSRF) membuat percobaan: server mencatat `started_at` dan `deadline_at`
   (= mulai + durasi 1-60 menit). Batas percobaan diperiksa dalam transaksi `BEGIN IMMEDIATE`.
3. Antarmuka: satu soal per layar, nomor soal dengan penanda terjawab/belum, countdown, tombol Kumpulkan.
4. **Simpan otomatis**: `POST .../kuis/<id>/simpan` (JSON, header `X-CSRF-Token`) tiap jawaban berubah
   (tunda 1,5 detik) dan tiap 15 detik bila ada yang belum terkirim. Jawaban disimpan di
   `quiz_attempts.answers_json` dan dipulihkan dari server saat halaman dimuat ulang.
5. **Kumpulkan** atau waktu habis -> dinilai di server -> diarahkan ke halaman hasil.

## Aturan waktu (semua di server)
- Countdown di peramban hanya tampilan; sisa waktu disinkronkan dari server di tiap simpan otomatis.
- Memuat ulang halaman tidak mereset waktu. Menekan Mulai lagi hanya melanjutkan percobaan yang terbuka.
- Toleransi `GRACE_SECONDS = 5` detik untuk pengiriman otomatis yang terlambat karena jaringan.
  Kiriman dalam toleransi dinilai (ditandai `auto_submitted`). Lewat toleransi, isi kiriman diabaikan dan
  yang dinilai adalah **jawaban terakhir yang tersimpan di server**. Simpan otomatis ditolak (409) begitu waktu habis.
- Peserta yang menutup peramban tetap dinilai: percobaan yang lewat batas ditutup oleh `expire_attempts()`
  (`quiz_flow.py`) saat salah satu halaman ini dibuka: kuis itu, detail kelas, Kelas Saya, Riwayat Kuis, atau
  hasil peserta milik pengajar. Tidak butuh proses latar belakang. Waktu selesai dicatat paling lambat
  `deadline_at`, jadi lama pengerjaan tetap benar walau ditutup belakangan.
- Percobaan kedaluwarsa tetap memakai jatah percobaan.

## Halaman hasil
Nilai akhir, poin diperoleh/maksimal, jumlah soal benar, salah, sebagian benar, tanpa jawaban, waktu pengerjaan,
dan penanda bila dikumpulkan otomatis. Tinjauan per soal: status selalu tampil; kunci mengikuti
**show_answers** dan pembahasan mengikuti **show_explanation** pada kuis.

## Riwayat dan hasil pengajar
- `/elearning/riwayat-kuis`: semua percobaan milik pengguna (termasuk yang sedang dikerjakan).
- `/elearning/kreator/kelas/<kelas>/kuis/<kuis>/hasil`: ringkasan (peserta, rata-rata, tertinggi, tingkat lulus)
  dan daftar percobaan semua peserta; `.../hasil/<percobaan>` meninjau satu percobaan lengkap dengan kunci.
  Hanya baca. Hanya `courses.creator_id` (juga bagi admin); selain itu 404.

## Keamanan
Pengguna diambil dari sesi, bukan dari kiriman; `attempt_id` harus percobaan terbuka milik pengguna itu.
Skor, waktu, dan batas akhir tidak pernah dibaca dari klien. Jawaban dibersihkan menurut salinan soal percobaan,
kiriman dibatasi 64 KB, dan setelah dikumpulkan/waktu habis jawaban tidak bisa diubah (UPDATE bersyarat
`status = 'in_progress'`). Kirim ganda diarahkan ke hasil yang sama tanpa membuat percobaan atau efek ganda.
Halaman pengerjaan dan hasil memakai `Cache-Control: no-store`; kunci dan pembahasan tidak ada di HTML selama pengerjaan.

## Tes
`python -m unittest tests.test_quiz_taking tests.test_quiz_browser` (tes peramban butuh Playwright, bila tidak ada dilewati).

# Pengelolaan Kuis E-Learning

## Memperbarui database lama
Cadangkan `instance/dke.db`, lalu jalankan `python migrate.py` (versi skema 15 sejak fitur pengerjaan kuis). Data lama dipertahankan;
kuis lama tetap terbit tanpa batas waktu/percobaan.

## Pemakaian
Detail kelas (atau halaman edit kelas) > **Kelola kuis**. Buat draft, tambah pertanyaan, lalu **Terbitkan**.

## Hak akses
Hanya `courses.creator_id` yang bisa mengelola kuis, termasuk bagi admin. Kelas contoh dari `seed.py`
tidak punya pemilik; untuk memberi pemilik: `UPDATE courses SET creator_id = <id pengguna> WHERE id = <id kelas>;`

## Aturan penilaian
Nilai = pembulatan ke bawah dari 100 x poin diperoleh / poin maksimal. Rincian per tipe ada di
`app/elearning/scoring.py`.

## Perilaku penting
- Tiap percobaan menyimpan salinan soal, jadi edit/hapus tidak mengubah riwayat. Hapus kuis bersifat lunak.
- Batas waktu diperiksa server. Jawaban tersimpan di server selama pengerjaan dan dinilai saat waktu habis;
  rincian di [Pengerjaan Kuis](PENGERJAAN_KUIS.md).
- Kunci dan pembahasan mengikuti pengaturan kuis saat halaman hasil dibuka. Status benar/salah per soal selalu tampil.
- Kelas dianggap selesai bila semua kuis terbit di kelas itu lulus.
- Batas: 100 pertanyaan per kuis, 10 baris pilihan per pertanyaan.

## Tes
`python -m unittest tests.test_quiz_manage tests.test_quiz tests.test_quiz_browser`
(tes peramban butuh `pip install playwright && playwright install chromium`; bila tidak ada, dilewati).

# Skala tipografi, jarak, dan target sentuh mobile

Sumber tunggal: token `--fs-*`, `--space-*`, `--tap` di `app/static/css/custom.css` (bagian 1b). `tailwind.config.js`
memetakan `text-2xs ... text-5xl` ke token itu, jadi kelas Tailwind di templat otomatis ikut skala. Layar sempit
(< 768 px) dan Mobile View paksa memakai nilai mobile; desktop tidak berubah.

| Peran | Token (kelas) | Desktop | Mobile |
|-------|---------------|---------|--------|
| Judul | `--fs-title` (`text-3xl`): h1, judul banner | 30 | 22 |
| | `--fs-title-sm` (`text-2xl`), `--fs-display` (`text-4xl`), `--fs-display-xl` (`text-5xl`) | 24 / 36 / 48 | 20 / 26 / 36 |
| Subjudul | `--fs-heading` (`text-xl`): judul bagian; `--fs-subtitle` (`text-lg`): judul kartu | 20 / 18 | 18 / 17 |
| Isi | `--fs-body` (`text-base`), `--fs-ui` (menu, tab), `--fs-small` (`text-sm`) | 16 / 15 / 14 | 15 / 15 / 14 |
| Keterangan | `--fs-label` 13, `--fs-caption` (`text-xs`) 12, `--fs-micro` (`text-2xs`) 11 | sama | sama |
| Bacaan panjang | `--fs-read`: artikel, thread | 17 | 16 |

Lantai: teks isi >= 14 px, label apa pun >= 11 px (label navigasi bawah 12 px), kontrol form 16 px di layar sempit
(mencegah zoom otomatis iOS), semua kontrol sentuh >= 44 px (`--tap`). Tautan di tengah kalimat dikecualikan; tautan
mandiri memakai `.link-tap`, lencana dan nama penulis memperluas area sentuh lewat `::after`.

Aturan kerja: jangan menulis `text-[13px]` atau `font-size` literal untuk peran di atas; ubah token. Dijaga
`tests/test_skala_mobile.py`. Pemeriksaan di peramban pada 320/360/390/414 px: `scripts/audit_mobile.py`.

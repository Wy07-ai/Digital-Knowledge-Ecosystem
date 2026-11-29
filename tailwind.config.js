/** Konfigurasi Tailwind DKE (Blueprint 5.4 dan 6.7).
 *  Nilai warna sebenarnya ada di app/static/css/custom.css (variabel --c-*), sehingga satu kelas
 *  berlaku untuk Light dan Dark. Build: `npm run build:css` (lihat README). */
module.exports = {
  darkMode: 'class',
  content: [
    './app/templates/**/*.html',
    './app/static/js/**/*.js',
    // Kelas yang dirangkai di Python (mis. kelas badge/status yang dikirim ke templat)
    './app/**/*.py',
  ],
  // Kelas yang dibangun dinamis (string digabung di JS/Python) tidak terdeteksi pemindai; daftarkan di sini.
  safelist: [],
  theme: {
    extend: {
      fontFamily: { sans: ['Inter', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'sans-serif'] },
      // Skala tipografi: SEMUA ukuran teks berasal dari token --fs-* di custom.css (bagian 1b), yang punya nilai
      // desktop dan nilai mobile. Nilai desktop sama dengan bawaan Tailwind; tinggi baris tak berunit (rasio bawaan
      // Tailwind) supaya ikut mengecil bersama ukuran. Jangan memakai text-[13px] dan sejenisnya: tambah/ubah token.
      fontSize: {
        '2xs':  ['var(--fs-micro)',      { lineHeight: '1.4545' }],  // 11 px: titik hitung (lantai label)
        xs:     ['var(--fs-caption)',    { lineHeight: '1.3333' }],  // 12 px: lencana, hitungan, keterangan
        sm:     ['var(--fs-small)',      { lineHeight: '1.4286' }],  // 14 px: isi sekunder (lantai teks isi)
        base:   ['var(--fs-body)',       { lineHeight: '1.5' }],     // 16 px (mobile 15): isi
        lg:     ['var(--fs-subtitle)',   { lineHeight: '1.5556' }],  // 18 px (mobile 17): subjudul, judul kartu
        xl:     ['var(--fs-heading)',    { lineHeight: '1.4' }],     // 20 px (mobile 18): judul bagian
        '2xl':  ['var(--fs-title-sm)',   { lineHeight: '1.3333' }],  // 24 px (mobile 20)
        '3xl':  ['var(--fs-title)',      { lineHeight: '1.2' }],     // 30 px (mobile 22): judul halaman
        '4xl':  ['var(--fs-display)',    { lineHeight: '1.1111' }],  // 36 px (mobile 26)
        '5xl':  ['var(--fs-display-xl)', { lineHeight: '1' }],       // 48 px (mobile 36)
      },
      colors: {
        page:    'rgb(var(--c-page) / <alpha-value>)',
        surface: 'rgb(var(--c-surface) / <alpha-value>)',
        ink:     'rgb(var(--c-ink) / <alpha-value>)',
        muted:   'rgb(var(--c-muted) / <alpha-value>)',
        line:    'rgb(var(--c-border) / <alpha-value>)',
        primary: 'rgb(var(--c-primary) / <alpha-value>)',
        'on-primary':   'rgb(var(--c-on-primary) / <alpha-value>)',
        header:  'rgb(var(--c-header) / <alpha-value>)',
        success: 'rgb(var(--c-success) / <alpha-value>)',
        'success-fill': 'rgb(var(--c-success-fill) / <alpha-value>)',
      },
    },
  },
  plugins: [],
};

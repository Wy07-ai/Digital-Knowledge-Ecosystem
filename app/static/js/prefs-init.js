/* DKE - prefs-init.js
   Penerap awal preferensi tampilan. Dimuat SINKRON di <head> base.html (tanpa defer/async), sebelum
   stylesheet, supaya ukuran teks, kerapatan, animasi, dan tema sudah benar sebelum halaman digambar
   (tidak ada kilatan tampilan lama). Berkas statis, bukan skrip inline: CSP tidak perlu nonce.

   Isi:
   1. Tema + tampilan (dulu skrip inline di base.html): Member = database, Guest = localStorage.
   2. Preferensi Tampilan dan Aksesibilitas: ukuran teks, kerapatan, kurangi animasi, kontras tinggi.

   Sumber nilai tiap pengaturan Tampilan (urutan menang):
     a. akun   : atribut data-pref-* di <html>, diisi server dari user_settings (Member; kosong = belum diatur)
     b. perangkat: localStorage kunci "dke:prefs" (JSON: {"textSize","density","reduceMotion","highContrast"})
     c. bawaan : normal / comfortable / false
   Semua nilai divalidasi daftar putih; nilai tak dikenal diabaikan (tidak pernah dipakai apa adanya).

   API (dipakai display.js dan tes): window.DKE.displayPrefs
     KEY, SIZES, DENSITIES, DEFAULTS, normalize(obj), readLocal(), writeLocal(prefs),
     serverValues(), resolve(), apply(prefs), isDefault(prefs) */
(function (global) {
  'use strict';

  var doc = global.document;
  var d = doc.documentElement;

  /* ---------- 1. Tema dan tampilan (perilaku sama dengan skrip inline sebelumnya) ---------- */
  function ls(k) { try { return global.localStorage.getItem(k); } catch (e) { return null; } }

  var member = d.dataset.member === '1';
  // Member: database (dari server) menang. Guest: localStorage, lalu nilai bawaan server.
  var t = member ? d.dataset.theme : (ls('dke-theme') || d.dataset.theme);
  var v = member ? d.dataset.view : (ls('dke-view') || d.dataset.view);
  if (['light', 'dark', 'system'].indexOf(t) < 0) t = 'system';
  if (['desktop', 'mobile'].indexOf(v) < 0) v = 'desktop';
  var dark = t === 'dark' || (t === 'system' && !!global.matchMedia && global.matchMedia('(prefers-color-scheme: dark)').matches);
  d.classList.toggle('dark', dark);
  d.dataset.theme = t;
  d.dataset.view = v;

  /* ---------- 2. Pengaturan Tampilan ---------- */
  var KEY = 'dke:prefs';
  var SIZES = { small: 87.5, normal: 100, large: 112.5, xlarge: 125 };   // persen dari ukuran dasar peramban
  var DENSITIES = ['comfortable', 'compact'];
  var DEFAULTS = { textSize: 'normal', density: 'comfortable', reduceMotion: false, highContrast: false };

  function has(obj, key) { return Object.prototype.hasOwnProperty.call(obj, key); }

  // Ambil hanya nilai yang sah; kunci yang hilang/tidak sah tidak ikut (bukan diganti bawaan).
  function normalize(obj) {
    var out = {};
    if (!obj || typeof obj !== 'object') return out;
    if (typeof obj.textSize === 'string' && has(SIZES, obj.textSize)) out.textSize = obj.textSize;
    if (typeof obj.density === 'string' && DENSITIES.indexOf(obj.density) >= 0) out.density = obj.density;
    if (typeof obj.reduceMotion === 'boolean') out.reduceMotion = obj.reduceMotion;
    if (typeof obj.highContrast === 'boolean') out.highContrast = obj.highContrast;
    return out;
  }

  function readLocal() {
    var raw = ls(KEY);
    if (!raw) return {};
    try { return normalize(JSON.parse(raw)); } catch (e) { return {}; }
  }

  function writeLocal(prefs) {
    var clean = normalize(prefs);
    try { global.localStorage.setItem(KEY, JSON.stringify(clean)); return true; } catch (e) { return false; }
  }

  // Nilai dari akun (atribut data-pref-*). "" = belum diatur di akun.
  function serverValues() {
    var out = {};
    if (d.dataset.prefSize) out.textSize = d.dataset.prefSize;
    if (d.dataset.prefDensity) out.density = d.dataset.prefDensity;
    if (d.dataset.prefMotion === '1' || d.dataset.prefMotion === '0') out.reduceMotion = d.dataset.prefMotion === '1';
    if (d.dataset.prefContrast === '1' || d.dataset.prefContrast === '0') out.highContrast = d.dataset.prefContrast === '1';
    return normalize(out);
  }

  function resolve() {
    var local = readLocal();
    var server = serverValues();
    var out = {};
    Object.keys(DEFAULTS).forEach(function (k) {
      out[k] = has(server, k) ? server[k] : (has(local, k) ? local[k] : DEFAULTS[k]);
    });
    return out;
  }

  function apply(prefs) {
    var p = {};
    Object.keys(DEFAULTS).forEach(function (k) {
      p[k] = has(normalize(prefs), k) ? normalize(prefs)[k] : DEFAULTS[k];
    });
    // Tailwind memakai rem: mengubah font-size elemen html menskalakan hampir semua ukuran.
    d.style.fontSize = p.textSize === 'normal' ? '' : SIZES[p.textSize] + '%';
    d.setAttribute('data-text-size', p.textSize);
    d.setAttribute('data-density', p.density);
    d.setAttribute('data-reduce-motion', p.reduceMotion ? '1' : '0');
    d.setAttribute('data-contrast', p.highContrast ? 'high' : 'normal');
    return p;
  }

  function isDefault(prefs) {
    var p = normalize(prefs);
    return Object.keys(DEFAULTS).every(function (k) { return !has(p, k) || p[k] === DEFAULTS[k]; });
  }

  global.DKE = global.DKE || {};
  global.DKE.displayPrefs = {
    KEY: KEY, SIZES: SIZES, DENSITIES: DENSITIES, DEFAULTS: DEFAULTS,
    normalize: normalize, readLocal: readLocal, writeLocal: writeLocal,
    serverValues: serverValues, resolve: resolve, apply: apply, isDefault: isDefault
  };

  apply(resolve());
})(window);

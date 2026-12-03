/* DKE - display.js
   Preferensi panel Pengaturan: ukuran teks, tema, kerapatan, kurangi animasi, kontras tinggi, dan "Kembalikan ke bawaan".
   Satu modul untuk desktop dan mobile; panelnya satu saja (_components/settings_panel.html), dibuka oleh settings.js.
   Penerapan awal (sebelum halaman digambar) dikerjakan prefs-init.js; berkas ini hanya mengurus interaksi.

   Perilaku:
   - Perubahan berlaku langsung tanpa muat ulang (atribut di <html>, lihat custom.css bagian 9).
   - Perangkat : selalu ditulis ke localStorage "dke:prefs", jadi Guest juga tersimpan.
   - Member    : ditambah POST /api/settings/global ({text_size, density, reduce_motion, high_contrast}). Bila gagal,
                 perubahan dibatalkan dan toast error tampil (sama seperti tema di theme.js).
   - Tema tidak disimpan di sini: memakai fitur tema yang sudah ada (DKE.prefs.setTheme di theme.js).
   - Member yang akunnya belum punya nilai (baru masuk di perangkat yang sudah diatur) mengirim nilai
     yang berlaku di perangkat ke akun satu kali, supaya ikut ke perangkat lain.
   Menyiarkan event document "dke:displaychange" (detail = pengaturan aktif) untuk skrip lain (carousel.js).
   API: DKE.display.get(), set(patch), reset() */
(function (global) {
  'use strict';

  var doc = global.document;
  var root = doc.documentElement;
  var P = global.DKE && global.DKE.displayPrefs;
  if (!P) return;                                        // prefs-init.js tidak termuat: tidak ada yang bisa dikerjakan

  var isMember = root.dataset.member === '1';
  var settingsUrl = root.dataset.settingsUrl || '/api/settings/global';
  var FIELD = { textSize: 'text_size', density: 'density', reduceMotion: 'reduce_motion', highContrast: 'high_contrast' };   // nama kolom user_settings
  var MSG_SAVE_FAILED = 'Tampilan belum tersimpan ke akun Anda. Periksa koneksi lalu coba lagi.';
  var MSG_SESSION_ENDED = 'Sesi Anda berakhir. Masuk lagi untuk menyimpan tampilan.';
  var MSG_RESET_DONE = 'Tampilan dikembalikan ke bawaan.';

  var state = P.resolve();

  function copy(o) { return { textSize: o.textSize, density: o.density, reduceMotion: o.reduceMotion, highContrast: o.highContrast }; }

  function announce() {
    doc.dispatchEvent(new CustomEvent('dke:displaychange', { detail: copy(state) }));
  }

  function toast(message, type) {
    if (global.toast) global.toast(message, type, type === 'error' ? 5000 : 3000);
  }

  /* ---------- penyimpanan ---------- */
  function saveMember(patch, onFail) {
    var body = {};
    Object.keys(patch).forEach(function (k) { body[FIELD[k]] = patch[k]; });
    return global.fetch(settingsUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify(body)
    }).then(function (res) {
      if (res.ok) return true;
      var err = new Error('HTTP ' + res.status);
      err.status = res.status;
      throw err;
    }).catch(function (err) {
      if (onFail) onFail(err && err.status === 401 ? MSG_SESSION_ENDED : MSG_SAVE_FAILED);
      return false;
    });
  }

  /* ---------- perubahan ---------- */
  function commit(next) {
    state = P.apply(next);
    P.writeLocal(state);
    syncUI();
    announce();
  }

  function change(patch, opts) {
    var clean = P.normalize(patch);
    var keys = Object.keys(clean).filter(function (k) { return clean[k] !== state[k]; });
    if (!keys.length) return;
    var previous = copy(state);
    var next = copy(state);
    var sent = {};
    keys.forEach(function (k) { next[k] = clean[k]; sent[k] = clean[k]; });
    commit(next);

    if (isMember) {
      saveMember(sent, function (message) {
        // Batalkan hanya bila nilai itu belum diubah lagi oleh pengguna.
        var back = copy(state);
        keys.forEach(function (k) { if (state[k] === sent[k]) back[k] = previous[k]; });
        commit(back);
        toast(message, 'error');
      });
    }
    if (opts && opts.message) toast(opts.message, 'success');
  }

  function reset() {
    change(P.DEFAULTS, { message: MSG_RESET_DONE });
    if (global.DKE && global.DKE.prefs) global.DKE.prefs.setTheme('system');   // tema bawaan = ikuti perangkat
  }

  /* ---------- UI ---------- */
  function each(sel, fn) { Array.prototype.forEach.call(doc.querySelectorAll(sel), fn); }

  function syncUI() {
    each('[data-display-size]', function (b) {
      b.setAttribute('aria-checked', String(b.dataset.displaySize === state.textSize));
    });
    each('[data-display-density]', function (b) {
      b.setAttribute('aria-checked', String(b.dataset.displayDensity === state.density));
    });
    each('[data-display-motion]', function (b) {
      b.setAttribute('aria-checked', String(state.reduceMotion));
    });
    var theme = global.DKE && global.DKE.prefs ? global.DKE.prefs.getTheme() : root.dataset.theme;
    each('[data-display-contrast]', function (b) {
      b.setAttribute('aria-checked', String(state.highContrast));
    });
    each('[data-display-theme]', function (b) {
      b.setAttribute('aria-checked', String(b.dataset.displayTheme === theme));
    });
    each('[data-display-reset]', function (b) { b.disabled = false; });
  }

  doc.addEventListener('click', function (e) {
    var el = e.target.closest ? e.target.closest('[data-display-size], [data-display-density], [data-display-motion], [data-display-contrast], [data-display-theme], [data-display-reset]') : null;
    if (!el) return;
    if (el.hasAttribute('data-display-size')) change({ textSize: el.dataset.displaySize });
    else if (el.hasAttribute('data-display-density')) change({ density: el.dataset.displayDensity });
    else if (el.hasAttribute('data-display-motion')) change({ reduceMotion: !state.reduceMotion });
    else if (el.hasAttribute('data-display-contrast')) change({ highContrast: !state.highContrast });
    else if (el.hasAttribute('data-display-theme')) { if (global.DKE && global.DKE.prefs) global.DKE.prefs.setTheme(el.dataset.displayTheme, true); }
    else reset();
  });

  // Tema bisa berubah dari tempat lain (menu tema di bilah atas, mode Sistem): jaga centang tetap benar.
  doc.addEventListener('dke:prefschange', syncUI);

  // Sinkron antartab (juga Member: tab lain sudah menyimpan ke akun, perangkat ini cukup mengikuti).
  global.addEventListener('storage', function (e) {
    if (e.key !== P.KEY) return;
    var next = copy(P.DEFAULTS);
    var local = P.readLocal();
    Object.keys(local).forEach(function (k) { next[k] = local[k]; });
    state = P.apply(next);
    syncUI();
    announce();
  });

  // Member baru di perangkat yang sudah diatur: kirim nilai perangkat ke akun satu kali.
  function pushLocalToAccount() {
    if (!isMember) return;
    var server = P.serverValues();
    var patch = {};
    Object.keys(state).forEach(function (k) { if (!(k in server)) patch[k] = state[k]; });
    if (Object.keys(patch).length) saveMember(patch);          // diam-diam: gagal pun nilai perangkat tetap berlaku
  }

  global.DKE = global.DKE || {};
  global.DKE.display = {
    get: function () { return copy(state); },
    set: function (patch) { change(patch); },
    reset: reset
  };

  state = P.apply(state);
  if (isMember) P.writeLocal(state);                    // Member: simpan nilai akun sebagai cadangan perangkat
  syncUI();
  pushLocalToAccount();
  announce();
})(window);

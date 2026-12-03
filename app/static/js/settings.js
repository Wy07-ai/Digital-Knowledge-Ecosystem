/* DKE - settings.js
   Panel Pengaturan: membuka/menutup dialog, halaman awal (landing_mode), dan keyboard pada pilihan tunggal.
   Satu panel untuk desktop dan mobile (_components/settings_dialog.html); di /pengaturan isinya sama tetapi tampil
   sebagai halaman (ada [data-settings-page]), jadi skrip ini tidak membuka dialog di sana.

   Pemicu   : <a|button data-settings-open href="/pengaturan"> di mana saja. Tanpa JavaScript (atau peramban tanpa
              <dialog>) tautan ke /pengaturan berjalan seperti biasa.
   Dialog   : <dialog data-settings-dialog>. Esc, tombol Tutup/Selesai, dan klik di latar menutupnya; fokus kembali ke pemicu.
   Keyboard : pada kelompok role=radiogroup, panah berpindah dan memilih (Home/End ke ujung); hanya pilihan aktif yang
              masuk urutan Tab, jadi satu kelompok = satu perhentian Tab.
   Halaman awal (Member): [data-landing-option] -> POST /api/settings/global {landing_mode}, optimis dan dibatalkan
              dengan toast bila gagal (pola sama dengan theme.js dan display.js).
   Tombol "Kembalikan ke bawaan" ([data-settings-reset]) dikerjakan display.js untuk tampilan dan aksesibilitas;
   di sini ditambah Tampilan Mobile (mati) dan halaman awal (Beranda). */
(function (global) {
  'use strict';

  var doc = global.document;
  var root = doc.documentElement;
  var isMember = root.dataset.member === '1';
  var settingsUrl = root.dataset.settingsUrl || '/api/settings/global';
  var dialog = doc.querySelector('[data-settings-dialog]');
  var onPage = !!doc.querySelector('[data-settings-page]');
  var opener = null;

  function each(sel, fn) { Array.prototype.forEach.call(doc.querySelectorAll(sel), fn); }
  function toast(message, type) { if (global.toast) global.toast(message, type, type === 'error' ? 5000 : 3500); }

  /* ---------- dialog ---------- */
  function canModal() { return !!dialog && typeof dialog.showModal === 'function'; }

  function setExpanded(on) {
    each('[data-settings-open]', function (b) { b.setAttribute('aria-expanded', String(on)); });
  }

  function openDialog(from) {
    if (!canModal() || dialog.open) return;
    opener = from || null;
    if (global.DKE && global.DKE.switcher) global.DKE.switcher.closeAll(false);
    dialog.showModal();
    root.classList.add('settings-open');
    setExpanded(true);
    rove();
    // Fokus awal: pilihan tema yang aktif (ringkas bagi pengguna keyboard dan pembaca layar).
    var first = dialog.querySelector('[role="radio"][aria-checked="true"]') || dialog.querySelector('[data-settings-close]');
    if (first) first.focus();
  }

  function closeDialog() {
    if (canModal() && dialog.open) dialog.close();
  }

  if (dialog) {
    dialog.addEventListener('close', function () {
      root.classList.remove('settings-open');
      setExpanded(false);
      var back = opener && opener.isConnected && opener.offsetParent !== null ? opener : doc.querySelector('[data-settings-open]');
      opener = null;
      if (back && back.focus) back.focus();
    });
    // Klik di latar (di luar lembar) menutup. Klik di dalam lembar tidak sampai ke target dialog.
    dialog.addEventListener('click', function (e) { if (e.target === dialog) closeDialog(); });
  }

  doc.addEventListener('click', function (e) {
    var open = e.target.closest ? e.target.closest('[data-settings-open]') : null;
    if (open) {
      if (onPage || !canModal() || e.ctrlKey || e.metaKey || e.shiftKey || e.button === 1) return;   // biarkan tautan bekerja
      e.preventDefault();
      if (dialog.open) closeDialog(); else openDialog(open);
      return;
    }
    if (e.target.closest && e.target.closest('[data-settings-close]')) closeDialog();
  });

  // Pindah ke Mobile View/desktop mengubah tata letak lembar; tidak ada yang perlu dihitung ulang (CSS saja).

  /* ---------- keyboard: pilihan tunggal ---------- */
  function radiosOf(group) {
    return Array.prototype.slice.call(group.querySelectorAll('[role="radio"]'));
  }

  function rove() {
    each('[role="radiogroup"]', function (g) {
      var radios = radiosOf(g);
      if (!radios.length) return;
      var on = radios.filter(function (r) { return r.getAttribute('aria-checked') === 'true'; })[0] || radios[0];
      radios.forEach(function (r) { r.tabIndex = r === on ? 0 : -1; });
    });
  }

  doc.addEventListener('keydown', function (e) {
    var radio = e.target.closest ? e.target.closest('[role="radio"]') : null;
    if (!radio) return;
    var group = radio.closest('[role="radiogroup"]');
    if (!group) return;
    var radios = radiosOf(group);
    var i = radios.indexOf(radio);
    var next = null;
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') next = radios[(i + 1) % radios.length];
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') next = radios[(i - 1 + radios.length) % radios.length];
    else if (e.key === 'Home') next = radios[0];
    else if (e.key === 'End') next = radios[radios.length - 1];
    if (!next || next === radio) return;
    e.preventDefault();
    next.focus();
    next.click();                       // memilih = klik, sehingga penyimpanan lewat jalur yang sama dengan mouse/sentuh
  });

  function rovePending() { global.setTimeout(rove, 0); }
  doc.addEventListener('click', rovePending);
  doc.addEventListener('dke:displaychange', rovePending);
  doc.addEventListener('dke:prefschange', rovePending);

  /* ---------- halaman awal (landing_mode) ---------- */
  var busy = false;

  function currentLanding() {
    var on = doc.querySelector('[data-landing-option][aria-checked="true"]');
    return on ? on.dataset.landingOption : 'launcher';
  }

  function showLanding(value) {
    each('[data-landing-option]', function (b) {
      b.setAttribute('aria-checked', String(b.dataset.landingOption === value));
    });
    rove();
  }

  function postLanding(value, quiet) {
    var previous = currentLanding();
    if (value === previous) return;
    busy = true;
    showLanding(value);
    global.fetch(settingsUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
      body: JSON.stringify({ landing_mode: value })
    }).then(function (res) {
      if (!res.ok) { var err = new Error('HTTP ' + res.status); err.status = res.status; throw err; }
      if (!quiet) toast(value === 'last_module'
        ? 'Tersimpan. Berikutnya DKE membuka aplikasi terakhir Anda.'
        : 'Tersimpan. Berikutnya DKE membuka Beranda.', 'success');
    }).catch(function (err) {
      showLanding(previous);
      toast(err && err.status === 401
        ? 'Sesi Anda berakhir. Masuk lagi untuk menyimpan pengaturan.'
        : 'Pengaturan belum tersimpan. Periksa koneksi lalu coba lagi.', 'error');
    }).then(function () { busy = false; });
  }

  doc.addEventListener('click', function (e) {
    var btn = e.target.closest ? e.target.closest('[data-landing-option]') : null;
    if (btn && isMember && !busy) { postLanding(btn.dataset.landingOption, false); return; }
    if (e.target.closest && e.target.closest('[data-settings-reset]')) {
      if (global.DKE && global.DKE.prefs) global.DKE.prefs.setView('desktop');
      if (isMember && !busy) postLanding('launcher', true);
    }
  });

  rove();
  global.DKE = global.DKE || {};
  global.DKE.settings = { open: function () { openDialog(null); }, close: closeDialog };
})(window);

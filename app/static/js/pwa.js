/* DKE - pwa.js
   1. Mendaftarkan service worker (alamatnya dari <html data-sw-url>), hanya di konteks aman (HTTPS atau localhost).
   2. Banner status "Sedang offline" (#offline-banner) mengikuti peristiwa online/offline peramban.
   3. Halaman /offline: tombol [data-reload] memuat ulang; saat jaringan kembali, halaman memuat ulang sendiri.
   Tanpa berkas ini aplikasi tetap berfungsi seperti biasa. */
(function () {
  'use strict';

  var root = document.documentElement;
  var swUrl = root.getAttribute('data-sw-url');
  var secure = location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1';
  if (swUrl && secure && 'serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register(swUrl, { scope: '/' }).catch(function () { /* gagal mendaftar: abaikan */ });
    });
  }

  var banner = document.getElementById('offline-banner');
  function syncBanner() {
    if (banner) banner.hidden = navigator.onLine !== false;
  }
  window.addEventListener('online', function () {
    syncBanner();
    if (document.body.hasAttribute('data-offline-page')) location.reload();
  });
  window.addEventListener('offline', syncBanner);
  syncBanner();

  document.addEventListener('click', function (e) {
    if (e.target.closest && e.target.closest('[data-reload]')) location.reload();
  });
})();

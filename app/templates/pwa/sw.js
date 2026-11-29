/* DKE - service worker (dirender oleh app/pwa.py; versi cache berubah bila berkas statis berubah).

   Yang disimpan (hanya ini):
     1. Berkas statis publik di /static/ (CSS, font, JS, ikon): cache-first.
     2. Salinan Beranda dan halaman /offline versi TAMU, diambil tanpa cookie (credentials: 'omit') dan hanya
        bila server menandainya {{ cacheable_header }}: 1.
   Yang TIDAK pernah disimpan: halaman lain, respons yang memuat akun atau transaksi (Akun Saya, keranjang,
   pembayaran, pesanan, ...), semua permintaan selain GET, dan semua /api/. Respons Beranda milik Member
   langsung diteruskan ke halaman tanpa disalin. Navigasi yang gagal karena offline diganti halaman /offline. */
'use strict';

var VERSION = {{ version|tojson }};
var STATIC_CACHE = 'dke-static-' + VERSION;
var PAGES_CACHE = 'dke-pages-' + VERSION;
var PRECACHE = {{ precache|tojson }};
var HOME = {{ home_url|tojson }};
var OFFLINE = {{ offline_url|tojson }};
var MARK = {{ cacheable_header|tojson }};

/* Ambil halaman tamu (tanpa cookie) dan simpan hanya bila server menandainya aman. */
function storeAnonymousPage(url) {
  return fetch(new Request(url, { credentials: 'omit', cache: 'no-store' })).then(function (res) {
    if (!res.ok || res.type !== 'basic' || res.headers.get(MARK) !== '1') {
      throw new Error('halaman tidak boleh disimpan: ' + url);
    }
    return caches.open(PAGES_CACHE).then(function (cache) { return cache.put(url, res); });
  });
}

self.addEventListener('install', function (event) {
  event.waitUntil(
    Promise.all([
      caches.open(STATIC_CACHE).then(function (cache) {
        return cache.addAll(PRECACHE.map(function (u) { return new Request(u, { cache: 'reload' }); }));
      }),
      storeAnonymousPage(OFFLINE),                              // wajib: tanpa ini fallback tidak ada
      storeAnonymousPage(HOME).catch(function () {})            // Beranda: dicoba lagi pada kunjungan berikutnya
    ]).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (names) {
      return Promise.all(names.filter(function (n) {
        return n.indexOf('dke-') === 0 && n !== STATIC_CACHE && n !== PAGES_CACHE;
      }).map(function (n) { return caches.delete(n); }));
    }).then(function () { return self.clients.claim(); })
  );
});

function staticFirst(request) {
  return caches.open(STATIC_CACHE).then(function (cache) {
    return cache.match(request, { ignoreSearch: true }).then(function (hit) {
      if (hit) return hit;
      return fetch(request).then(function (res) {
        if (res.ok && res.type === 'basic') cache.put(request, res.clone());
        return res;
      });
    });
  });
}

function pageFromCache(url) {
  return caches.open(PAGES_CACHE).then(function (cache) {
    return cache.match(url, { ignoreSearch: true, ignoreVary: true });
  });
}

function navigate(event) {
  var url = new URL(event.request.url);
  return fetch(event.request).then(function (res) {
    // Beranda dibuka online: segarkan salinan tamu di latar belakang (bukan respons ini, yang bisa milik Member).
    if (url.pathname === HOME) event.waitUntil(storeAnonymousPage(HOME).catch(function () {}));
    return res;
  }, function () {
    var home = url.pathname === HOME ? pageFromCache(HOME) : Promise.resolve(null);
    return home.then(function (hit) {
      return hit || pageFromCache(OFFLINE);
    }).then(function (hit) {
      return hit || new Response('Sedang offline', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } });
    });
  });
}

self.addEventListener('fetch', function (event) {
  var request = event.request;
  if (request.method !== 'GET' || request.headers.has('range')) return;
  var url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.indexOf('/static/') === 0) { event.respondWith(staticFirst(request)); return; }
  if (request.mode === 'navigate') { event.respondWith(navigate(event)); return; }
  // Selain itu (mis. /api/, JSON): tidak dicegat, langsung ke jaringan.
});

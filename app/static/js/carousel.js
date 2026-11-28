/* DKE - carousel.js
   Beranda: carousel hero lima aplikasi (markup: templates/_components/hero_carousel.html, gaya: custom.css bagian 8c).
   Berkas eksternal tanpa skrip inline dan tanpa atribut event, sehingga CSP tidak dilonggarkan.

   Perilaku:
   - Geser otomatis memakai jeda dari data-interval pada elemen carousel.
     Bila atribut hilang atau bukan angka positif, tidak ada geser otomatis.
   - Berhenti sementara saat hover, fokus, sentuhan, atau tab tersembunyi.
   - prefers-reduced-motion: reduce mematikan geser otomatis; perubahan pengaturan dipantau lewat matchMedia.
   - Keyboard pada kontrol: ArrowLeft/ArrowRight, Home, End. Geser sentuh (swipe) dengan ambang 40 px.
   - aria-live "off" saat geser otomatis, "polite" saat dijeda atau dipindah manual.
   - Tanpa JavaScript: slide pertama tampil dan kontrol tersembunyi; kelas .carousel-js memunculkan kontrol. */
(function () {
  'use strict';

  var root = document.querySelector('[data-carousel]');
  if (!root) return;

  var track = root.querySelector('[data-carousel-track]');
  var controls = root.querySelector('[data-carousel-controls]');
  var slides = Array.prototype.slice.call(root.querySelectorAll('[data-carousel-slide]'));
  var dots = Array.prototype.slice.call(root.querySelectorAll('[data-carousel-dot]'));
  var prevBtn = root.querySelector('[data-carousel-prev]');
  var nextBtn = root.querySelector('[data-carousel-next]');
  if (!track || slides.length < 2) return;

  var SWIPE_PX = 40;

  var interval = parseInt(root.getAttribute('data-interval'), 10);
  var canAuto = interval > 0;                      // NaN > 0 bernilai false
  var reducedQuery = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  var state = {
    index: 0,
    hover: false,
    focus: false,
    touch: false,
    hidden: !!document.hidden,
    reduced: !!(reducedQuery && reducedQuery.matches),
    manual: false                                  // slide baru saja dipindah manual (untuk aria-live)
  };
  var timer = null;

  slides.forEach(function (slide, i) {
    if (slide.classList.contains('is-active')) state.index = i;
  });

  function shouldRun() {
    return canAuto && !state.hover && !state.focus && !state.touch && !state.hidden && !state.reduced;
  }

  function syncLive() {
    track.setAttribute('aria-live', shouldRun() && !state.manual ? 'off' : 'polite');
  }

  function show(index) {
    var count = slides.length;
    state.index = ((index % count) + count) % count;
    slides.forEach(function (slide, i) {
      slide.classList.toggle('is-active', i === state.index);
    });
    dots.forEach(function (dot, i) {
      var active = i === state.index;
      if (active) dot.setAttribute('aria-current', 'true'); else dot.removeAttribute('aria-current');
      dot.setAttribute('tabindex', active ? '0' : '-1');   // satu perhentian Tab; panah memindahkan slide
    });
  }

  function schedule() {
    if (timer) { clearTimeout(timer); timer = null; }
    if (shouldRun()) {
      timer = setTimeout(function () {
        timer = null;
        state.manual = false;
        syncLive();                                // pastikan "off" sebelum isi slide berubah
        show(state.index + 1);
        schedule();
      }, interval);
    }
    syncLive();
  }

  function goTo(index, focusDot) {
    state.manual = true;
    track.setAttribute('aria-live', 'polite');     // pindah manual: umumkan slide baru
    show(index);
    if (focusDot && dots[state.index]) dots[state.index].focus();
    schedule();
  }

  // ---- kontrol ----
  root.addEventListener('click', function (e) {
    var dot = e.target.closest('[data-carousel-dot]');
    if (dot && root.contains(dot)) { goTo(parseInt(dot.getAttribute('data-carousel-dot'), 10), false); return; }
    if (e.target.closest('[data-carousel-prev]')) { goTo(state.index - 1, false); return; }
    if (e.target.closest('[data-carousel-next]')) { goTo(state.index + 1, false); return; }
  });

  if (controls) {
    controls.addEventListener('keydown', function (e) {
      var target;
      if (e.key === 'ArrowRight') target = state.index + 1;
      else if (e.key === 'ArrowLeft') target = state.index - 1;
      else if (e.key === 'Home') target = 0;
      else if (e.key === 'End') target = slides.length - 1;
      else return;
      e.preventDefault();
      goTo(target, !!e.target.closest('[data-carousel-dot]'));
    });
  }

  // ---- jeda sementara: hover, fokus, sentuhan, tab tersembunyi ----
  root.addEventListener('mouseenter', function () { state.hover = true; schedule(); });
  root.addEventListener('mouseleave', function () { state.hover = false; schedule(); });
  root.addEventListener('focusin', function () { state.focus = true; schedule(); });
  root.addEventListener('focusout', function () {
    // Lanjut hanya bila fokus sudah keluar dari carousel (bukan berpindah antar kontrol di dalamnya).
    setTimeout(function () {
      state.focus = root.contains(document.activeElement);
      schedule();
    }, 0);
  });
  root.addEventListener('touchstart', function () {
    state.touch = true;
    schedule();
  }, { passive: true });
  root.addEventListener('touchend', function (e) {
    state.touch = e.touches.length > 0;
    schedule();
  }, { passive: true });
  root.addEventListener('touchcancel', function (e) {
    state.touch = e.touches.length > 0;
    schedule();
  }, { passive: true });
  document.addEventListener('visibilitychange', function () {
    state.hidden = !!document.hidden;
    schedule();
  });

  // ---- prefers-reduced-motion: dipantau terus, bukan hanya saat muat ----
  if (reducedQuery) {
    var onReducedChange = function (e) {
      state.reduced = !!e.matches;
      schedule();
    };
    if (reducedQuery.addEventListener) reducedQuery.addEventListener('change', onReducedChange);
    else if (reducedQuery.addListener) reducedQuery.addListener(onReducedChange);
  }

  // ---- geser sentuh (swipe) ----
  var startX = null;
  var startY = null;
  track.addEventListener('touchstart', function (e) {
    var t = e.changedTouches[0];
    startX = t.clientX;
    startY = t.clientY;
  }, { passive: true });
  track.addEventListener('touchend', function (e) {
    if (startX === null) return;
    var t = e.changedTouches[0];
    var dx = t.clientX - startX;
    var dy = t.clientY - startY;
    startX = null;
    startY = null;
    if (Math.abs(dx) >= SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.5) {
      goTo(dx < 0 ? state.index + 1 : state.index - 1, false);
    }
  }, { passive: true });

  // ---- mulai ----
  root.classList.add('carousel-js');               // memunculkan kontrol (tersembunyi tanpa JavaScript)
  show(state.index);
  schedule();
})();

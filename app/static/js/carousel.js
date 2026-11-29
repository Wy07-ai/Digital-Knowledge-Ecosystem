/* DKE - carousel.js
   Beranda: carousel hero lima aplikasi (markup: templates/_components/hero_carousel.html, gaya: custom.css bagian 8c).
   Berkas eksternal tanpa skrip inline dan tanpa atribut event, sehingga CSP tidak dilonggarkan.

   Perilaku:
   - Geser otomatis memakai jeda dari data-interval pada elemen carousel.
     Bila atribut hilang atau bukan angka positif, tidak ada geser otomatis.
   - Berhenti sementara saat hover, fokus, sentuhan, atau tab tersembunyi.
   - prefers-reduced-motion: reduce atau pilihan "Kurangi animasi" (data-reduce-motion) mematikan geser otomatis;
     perubahan dipantau lewat matchMedia dan event dke:displaychange.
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
  var mobileQuery = window.matchMedia ? window.matchMedia('(max-width: 767px)') : null;

  var interval = parseInt(root.getAttribute('data-interval'), 10);
  var canAuto = interval > 0;                      // NaN > 0 bernilai false
  var reducedQuery = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;

  // "Kurangi animasi" di Pengaturan Tampilan (display.js) menandai <html data-reduce-motion="1">.
  function userReduced() {
    return document.documentElement.getAttribute('data-reduce-motion') === '1';
  }

  var state = {
    index: 0,
    hover: false,
    focus: false,
    touch: false,
    hidden: !!document.hidden,
    reduced: userReduced() || !!(reducedQuery && reducedQuery.matches),
    manual: false                                  // slide baru saja dipindah manual (untuk aria-live)
  };
  var timer = null;
  var scrollFrame = null;
  var programmaticScroll = false;
  var programmaticScrollTimer = null;

  slides.forEach(function (slide, i) {
    if (slide.classList.contains('is-active')) state.index = i;
  });

  function isMobileLayout() {
    return document.documentElement.getAttribute('data-view') === 'mobile' ||
      !!(mobileQuery && mobileQuery.matches);
  }

  function shouldRun() {
    return canAuto && !state.hover && !state.focus && !state.touch && !state.hidden && !state.reduced;
  }

  function syncLive() {
    track.setAttribute('aria-live', shouldRun() && !state.manual ? 'off' : 'polite');
  }

  function setActive(index) {
    var count = slides.length;
    state.index = ((index % count) + count) % count;
    slides.forEach(function (slide, i) {
      var active = i === state.index;
      slide.classList.toggle('is-active', active);
      slide.setAttribute('aria-hidden', active ? 'false' : 'true');
      slide.toggleAttribute('inert', !active);
    });
    dots.forEach(function (dot, i) {
      var active = i === state.index;
      if (active) dot.setAttribute('aria-current', 'true'); else dot.removeAttribute('aria-current');
      dot.setAttribute('tabindex', active ? '0' : '-1');   // satu perhentian Tab; panah memindahkan slide
    });
  }

  function stopProgrammaticScroll() {
    programmaticScroll = false;
    if (programmaticScrollTimer) {
      clearTimeout(programmaticScrollTimer);
      programmaticScrollTimer = null;
    }
  }

  function scrollToActive() {
    if (!isMobileLayout() || !track.clientWidth) return;
    var left = state.index * track.clientWidth;
    if (Math.abs(track.scrollLeft - left) < 1) return;
    programmaticScroll = true;
    if (programmaticScrollTimer) clearTimeout(programmaticScrollTimer);
    track.scrollTo({ left: left, behavior: state.reduced ? 'auto' : 'smooth' });
    programmaticScrollTimer = setTimeout(stopProgrammaticScroll, 1500);
  }

  function show(index) {
    setActive(index);
    scrollToActive();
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
    stopProgrammaticScroll();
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
      state.reduced = userReduced() || !!e.matches;
      schedule();
    };
    if (reducedQuery.addEventListener) reducedQuery.addEventListener('change', onReducedChange);
    else if (reducedQuery.addListener) reducedQuery.addListener(onReducedChange);
  }

  // Pilihan "Kurangi animasi" berubah tanpa muat ulang halaman: geser otomatis berhenti/berjalan lagi saat itu juga.
  document.addEventListener('dke:displaychange', function () {
    state.reduced = userReduced() || !!(reducedQuery && reducedQuery.matches);
    schedule();
  });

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
    if (!isMobileLayout() && Math.abs(dx) >= SWIPE_PX && Math.abs(dx) > Math.abs(dy) * 1.5) {
      goTo(dx < 0 ? state.index + 1 : state.index - 1, false);
    }
  }, { passive: true });
  track.addEventListener('touchcancel', function () {
    startX = null;
    startY = null;
  }, { passive: true });

  track.addEventListener('scroll', function () {
    if (!isMobileLayout() || scrollFrame !== null) return;
    scrollFrame = window.requestAnimationFrame(function () {
      scrollFrame = null;
      if (!track.clientWidth) return;
      var index = Math.max(0, Math.min(slides.length - 1, Math.round(track.scrollLeft / track.clientWidth)));
      if (index === state.index) return;
      setActive(index);
      if (!programmaticScroll) {
        state.manual = true;
        track.setAttribute('aria-live', 'polite');
        schedule();
      }
    });
  }, { passive: true });
  track.addEventListener('scrollend', stopProgrammaticScroll, { passive: true });

  // ---- mulai ----
  root.classList.add('carousel-js');               // memunculkan kontrol (tersembunyi tanpa JavaScript)
  show(state.index);
  schedule();
  window.addEventListener('resize', scrollToActive);
  if (window.MutationObserver) {
    var viewObserver = new MutationObserver(scrollToActive);
    viewObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-view'] });
  }
})();

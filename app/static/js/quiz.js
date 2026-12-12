/* DKE - quiz.js
   Kuis E-Learning (UC-EL-05/06).
   Halaman pengerjaan: satu soal per layar, indikator nomor, countdown, dan penyimpanan jawaban.

   Penyimpanan (kuis dengan percobaan di server, yaitu semua kuis baru):
     * Jawaban dikirim ke server tiap kali berubah (ditunda 1,5 detik) dan tiap 15 detik selama masih ada
       yang belum tersimpan. Server menyimpan jawaban, memeriksa waktu, dan menjadi sumber kebenaran:
       memuat ulang halaman menampilkan jawaban dari server, dan bila waktu habis server menilai
       jawaban yang sudah tersimpan itu, juga bila peramban sudah ditutup.
     * localStorage hanya cadangan untuk perubahan yang belum sempat tersimpan (jaringan putus) dan
       untuk nomor soal terakhir.
   Kuis lama tanpa percobaan di server: jawaban disimpan di localStorage seperti sebelumnya.

   Countdown hanya tampilan. Server menentukan batas waktu dan memperbarui sisa waktu di tiap
   respons simpan, jadi mengubah jam peramban tidak memengaruhi apa pun selain angka yang tampil.
   Yang dikirim ke server HANYA jawaban; skor dihitung server.
   Tanpa JavaScript formulir tetap bisa dikumpulkan (semua soal tampil berurutan).
   Halaman hasil: membersihkan cadangan lokal setelah percobaan tersimpan di server. */
(function () {
  'use strict';

  // localStorage bisa tidak tersedia (mode privat, kuota, kebijakan): semua akses dibungkus try/catch.
  function readStore(key) {
    try { return JSON.parse(window.localStorage.getItem(key) || 'null'); } catch (e) { return null; }
  }
  function writeStore(key, value) {
    try { window.localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* abaikan */ }
  }
  function clearStore(key) {
    try { window.localStorage.removeItem(key); } catch (e) { /* abaikan */ }
  }

  // ---------- Halaman hasil ----------
  var result = document.querySelector('[data-quiz-result]');
  if (result) {
    clearStore(result.getAttribute('data-storage-key'));
    return;
  }

  // ---------- Halaman pengerjaan ----------
  var form = document.querySelector('[data-quiz]');
  if (!form) return;

  var storageKey = form.getAttribute('data-storage-key');
  var saveUrl = form.getAttribute('data-save-url');       // ada bila percobaan tercatat di server
  var csrf = form.getAttribute('data-csrf');
  var attemptId = parseInt(form.getAttribute('data-attempt'), 10);
  var serverMode = !!(saveUrl && csrf && attemptId);
  var steps = Array.prototype.slice.call(form.querySelectorAll('[data-q]'));
  var dots = Array.prototype.slice.call(form.querySelectorAll('[data-goto]'));
  var nav = form.querySelector('[data-qnav]');
  var answeredText = form.querySelector('[data-answered-text]');
  var saveStatus = form.querySelector('[data-save-status]');
  var controls = form.querySelector('[data-controls]');
  var fallback = form.querySelector('[data-fallback]');
  var prevBtn = form.querySelector('[data-prev]');
  var nextBtn = form.querySelector('[data-next]');
  var finishBtn = form.querySelector('[data-finish]');
  var dialog = form.querySelector('[data-confirm]');
  var total = steps.length;
  var current = 0;
  var submitting = false;
  var dirty = false;        // ada perubahan yang belum sampai ke server
  var version = 0;          // naik tiap perubahan; menandai apakah simpanan terbaru sudah mencakup semuanya
  var inFlight = false;
  var debounceHandle = null;
  var endsAt = null;        // waktu habis menurut jam peramban, disetel ulang dari jawaban server
  if (!total) return;

  function fieldsOf(step) { return Array.prototype.slice.call(step.querySelectorAll('input, select')); }
  function isChoice(el) { return el.type === 'radio' || el.type === 'checkbox'; }
  function isAnswered(step) {
    return fieldsOf(step).some(function (el) { return isChoice(el) ? el.checked : el.value.trim() !== ''; });
  }
  function unansweredNumbers() {
    var out = [];
    steps.forEach(function (step, i) { if (!isAnswered(step)) out.push(i + 1); });
    return out;
  }

  // ---------- Cadangan lokal ----------
  function saveLocal() {
    var answers = {};
    steps.forEach(function (step) {
      fieldsOf(step).forEach(function (el) {
        if (!isChoice(el)) answers[el.name] = el.value;
        else if (el.checked) (answers[el.name] = answers[el.name] || []).push(el.value);
      });
    });
    writeStore(storageKey, { answers: answers, current: current, dirty: dirty });
  }

  function restore() {
    var saved = readStore(storageKey);
    if (!saved || typeof saved !== 'object') return;
    // Di mode server, jawaban dari server (sudah tercetak di halaman) menang, kecuali ada perubahan
    // yang belum sempat terkirim: itu lebih baru daripada server.
    if (!serverMode || saved.dirty) {
      var answers = saved.answers && typeof saved.answers === 'object' ? saved.answers : {};
      steps.forEach(function (step) {
        fieldsOf(step).forEach(function (el) {
          var value = answers[el.name];
          if (isChoice(el)) el.checked = Array.isArray(value) && value.indexOf(el.value) !== -1;
          else if (typeof value === 'string') el.value = value;
        });
      });
      if (serverMode && saved.dirty) dirty = true;
    }
    var index = parseInt(saved.current, 10);
    if (index >= 0 && index < total) current = index;
  }

  // ---------- Kirim jawaban ke server ----------
  function collect() {
    var out = {};
    steps.forEach(function (step) {
      var type = step.getAttribute('data-qtype');
      var fields = fieldsOf(step);
      var picked = fields.filter(function (el) { return el.checked; });
      var value;
      if (type === 'single') value = picked.length ? picked[0].value : '';
      else if (type === 'multiple') value = picked.map(function (el) { return el.value; });
      else if (type === 'short') value = fields.length ? fields[0].value : '';
      else {
        value = {};
        fields.forEach(function (el) { value[el.getAttribute('data-item')] = el.value; });
      }
      out[step.getAttribute('data-qid')] = value;
    });
    return out;
  }

  function status(text, isError) {
    if (!saveStatus) return;
    saveStatus.textContent = text;
    saveStatus.classList.toggle('is-error', !!isError);
  }

  function clock() {
    var d = new Date();
    return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2) + ':' + ('0' + d.getSeconds()).slice(-2);
  }

  function leaveTo(url) {
    submitting = true;
    window.location.href = url;
  }

  function sync() {
    if (!serverMode || submitting) return;
    if (inFlight) return;           // dijadwalkan ulang oleh finally bila masih ada perubahan
    var sentVersion = version;
    inFlight = true;
    status('Menyimpan…', false);
    fetch(saveUrl, {
      method: 'POST',
      credentials: 'same-origin',
      keepalive: true,
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ attempt_id: attemptId, answers: collect() })
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) { return { status: res.status, data: data }; });
    }).then(function (reply) {
      var data = reply.data || {};
      if (reply.status === 200 && data.ok) {
        if (version === sentVersion) { dirty = false; saveLocal(); }
        if (typeof data.seconds_left === 'number') endsAt = Date.now() + data.seconds_left * 1000;
        status('Tersimpan di server ' + clock() + '.', false);
      } else if (reply.status === 409 && data.result_url) {
        leaveTo(data.result_url);   // waktu habis atau sudah dikumpulkan di tempat lain
      } else if (reply.status === 401 || reply.status === 403) {
        status('Sesi Anda berakhir, jawaban belum tersimpan. Muat ulang halaman atau masuk lagi.', true);
      } else {
        status('Belum tersimpan di server. Mencoba lagi…', true);
      }
    }).catch(function () {
      status('Tidak ada koneksi, jawaban belum tersimpan di server. Mencoba lagi…', true);
    }).then(function () {
      inFlight = false;
      if (dirty && version !== sentVersion && !submitting) scheduleSync(300);
    });
  }

  function scheduleSync(delay) {
    if (!serverMode || submitting) return;
    window.clearTimeout(debounceHandle);
    debounceHandle = window.setTimeout(sync, delay);
  }

  function changed() {
    dirty = true;
    version += 1;
    paint();
    saveLocal();
    scheduleSync(1500);
  }

  // ---------- Tampilan ----------
  function paint() {
    steps.forEach(function (step, i) { step.hidden = i !== current; });
    dots.forEach(function (dot, i) {
      dot.classList.toggle('is-current', i === current);
      dot.classList.toggle('is-answered', isAnswered(steps[i]));
      if (i === current) dot.setAttribute('aria-current', 'step'); else dot.removeAttribute('aria-current');
      dot.setAttribute('aria-label', 'Soal ' + (i + 1) + (isAnswered(steps[i]) ? ', sudah dijawab' : ', belum dijawab'));
    });
    var answered = total - unansweredNumbers().length;
    if (answeredText) answeredText.textContent = 'Soal ' + (current + 1) + ' dari ' + total + ' · terjawab ' + answered + ' dari ' + total;
    var last = current === total - 1;
    if (prevBtn) prevBtn.disabled = current === 0;
    if (nextBtn) nextBtn.hidden = last;
    if (finishBtn) finishBtn.hidden = !last;
  }

  function go(index, focus) {
    current = Math.max(0, Math.min(total - 1, index));
    paint();
    saveLocal();
    if (focus) {
      steps[current].focus({ preventScroll: true });
      steps[current].scrollIntoView({ block: 'nearest' });
    }
  }

  // ---------- Kumpulkan ----------
  function reallySubmit() {
    if (submitting) return;
    submitting = true;
    window.clearTimeout(debounceHandle);
    [finishBtn, nextBtn, prevBtn].forEach(function (b) { if (b) b.disabled = true; });
    if (finishBtn) finishBtn.setAttribute('aria-busy', 'true');
    form.submit(); // tidak memicu event submit lagi
  }

  function requestSubmit() {
    var missing = unansweredNumbers();
    if (!missing.length) { reallySubmit(); return; }
    var text = missing.length === 1
      ? 'Soal nomor ' + missing[0] + ' belum dijawab.'
      : missing.length + ' soal belum dijawab: nomor ' + missing.join(', ') + '.';
    if (dialog && typeof dialog.showModal === 'function') {
      dialog.querySelector('[data-confirm-text]').textContent = text;
      dialog.showModal();
      dialog.querySelector('[data-confirm-back]').focus();
    } else if (window.confirm(text + ' Soal kosong dihitung salah. Kumpulkan sekarang?')) {
      reallySubmit();
    } else {
      go(missing[0] - 1, true);
    }
  }

  // ---------- Pasang perilaku ----------
  restore();
  form.classList.add('is-enhanced');
  [nav, answeredText, controls, saveStatus].forEach(function (el) { if (el) el.hidden = false; });
  if (fallback) fallback.hidden = true;
  paint();

  steps.forEach(function (step) {
    step.addEventListener('change', changed);
    step.addEventListener('input', changed);
  });

  // Countdown: hanya tampilan. Batas waktu sebenarnya dan sisa waktunya milik server.
  var timer = document.querySelector('[data-timer]');
  if (timer && form.hasAttribute('data-seconds')) {
    endsAt = Date.now() + parseInt(form.getAttribute('data-seconds'), 10) * 1000;
    var handle = null;
    var tick = function () {
      var left = Math.max(0, Math.ceil((endsAt - Date.now()) / 1000));
      timer.textContent = 'Sisa waktu ' + Math.floor(left / 60) + ':' + ('0' + (left % 60)).slice(-2);
      timer.classList.toggle('is-low', left <= 60);
      if (left === 0) {
        window.clearInterval(handle);
        status('Waktu habis. Jawaban dikumpulkan otomatis…', false);
        reallySubmit();
      }
    };
    handle = window.setInterval(tick, 1000);
    tick();
  }

  if (serverMode) {
    // Berkala: kirim bila masih ada yang belum tersimpan (mis. setelah jaringan putus).
    window.setInterval(function () { if (dirty) sync(); }, 15000);
    // Kirim segera saat tab disembunyikan atau ditutup.
    document.addEventListener('visibilitychange', function () { if (document.hidden && dirty) sync(); });
    window.addEventListener('pagehide', function () { if (dirty) sync(); });
    if (dirty) scheduleSync(300);   // perubahan lokal yang belum terkirim dari kunjungan sebelumnya
  }

  dots.forEach(function (dot) {
    dot.addEventListener('click', function () { go(parseInt(dot.getAttribute('data-goto'), 10), true); });
  });
  if (prevBtn) prevBtn.addEventListener('click', function () { go(current - 1, true); });
  if (nextBtn) nextBtn.addEventListener('click', function () { go(current + 1, true); });

  // Enter pada pilihan atau tombol Kumpulkan memicu submit: kita ambil alih agar dialog selalu diperiksa.
  form.addEventListener('submit', function (event) {
    event.preventDefault();
    if (!submitting) requestSubmit();
  });

  if (dialog) {
    dialog.querySelector('[data-confirm-back]').addEventListener('click', function () {
      dialog.close();
      var missing = unansweredNumbers();
      if (missing.length) go(missing[0] - 1, true);
    });
    dialog.querySelector('[data-confirm-submit]').addEventListener('click', function () {
      dialog.close();
      reallySubmit();
    });
  }
})();

/* Editor Konten (/konten/baru, /konten/<id>/sunting). Tanpa dependensi, tanpa eval, tanpa skrip inline (CSP).
 *
 * Cara kerja:
 *   - Permukaan sunting = <div contenteditable>. Perintah memakai document.execCommand (didukung semua peramban).
 *   - Jenis font dan ukuran dibuat lewat trik <font> lalu DIUBAH menjadi <span class="ce-font-* / ce-size-*">,
 *     jadi yang tersimpan hanya kelas dari daftar putih server (bukan atribut style).
 *   - Saat formulir dikirim, isi permukaan disalin ke <textarea name="body_html">. Server tetap menyanitasi
 *     ulang semuanya; kode di sini hanya kenyamanan, BUKAN batas keamanan.
 *   - Tempel dan seret-lepas hanya memasukkan teks polos (tidak ada HTML dari luar).
 *   - innerHTML hanya dipakai di dua tempat, keduanya berisi HTML yang SUDAH disanitasi server:
 *     isi awal dari <textarea> dan hasil /api/pratinjau.
 */
(function () {
  'use strict';

  var root = document.querySelector('[data-ce]');
  if (!root) return;

  var form = document.getElementById('ce-form');
  var source = root.querySelector('[data-ce-source]');
  var surface = root.querySelector('[data-ce-surface]');
  var preview = root.querySelector('[data-ce-preview]');
  var previewBody = root.querySelector('[data-ce-preview-body]');
  var previewTitle = root.querySelector('[data-ce-preview-title]');
  var toolbar = root.querySelector('[data-ce-toolbar]');
  var tabs = root.querySelector('[data-ce-tabs]');
  var help = root.querySelector('[data-ce-help]');
  var titleInput = document.getElementById('ce-title');
  var dialog = document.querySelector('[data-ce-dialog]');
  if (!form || !source || !surface || !preview || !toolbar || !tabs || !titleInput ||
      typeof document.execCommand !== 'function') return; // tetap memakai <textarea> biasa
  var statusEl = form.querySelector('[data-ce-status]');

  var csrf = root.getAttribute('data-csrf') || '';
  var uploadUrl = root.getAttribute('data-upload-url');
  var previewUrl = root.getAttribute('data-preview-url');
  var maxBytes = parseInt(root.getAttribute('data-max-bytes'), 10) || 0;
  var maxLabel = root.getAttribute('data-max-label') || '';

  var FONTS = { inter: 1, sans: 1, serif: 1, mono: 1 };
  // fontSize 1-7 hanya "penanda" untuk trik <font>; 3 = ukuran normal (kelas dihapus).
  var SIZE_BY_NUM = { '2': 'ce-size-sm', '5': 'ce-size-lg', '6': 'ce-size-xl', '7': 'ce-size-xxl' };
  var NUM_BY_SIZE = { sm: 2, md: 3, lg: 5, xl: 6, xxl: 7 };
  var ALIGNS = { left: 1, center: 1, right: 1, justify: 1 };
  var STATE_CMDS = ['bold', 'italic', 'underline', 'insertUnorderedList', 'insertOrderedList',
                    'justifyLeft', 'justifyCenter', 'justifyRight', 'justifyFull'];

  var dirty = false;
  var saved = null;      // rentang seleksi terakhir di dalam permukaan
  var mode = 'edit';

  // ---------- util ----------
  function say(text, isError) {
    statusEl.textContent = text || '';
    statusEl.classList.toggle('is-error', !!isError);
  }
  function each(list, fn) { Array.prototype.forEach.call(list, fn); }
  function inSurface(node) {
    if (!node) return false;
    return surface.contains(node.nodeType === 1 ? node : node.parentNode);
  }
  function unwrap(el) {
    var parent = el.parentNode;
    if (!parent) return;
    while (el.firstChild) parent.insertBefore(el.firstChild, el);
    parent.removeChild(el);
  }
  function stripClasses(el, prefix) {
    var keep = [];
    each(el.classList, function (c) { if (c.indexOf(prefix) !== 0) keep.push(c); });
    if (keep.length) { el.className = keep.join(' '); } else { el.removeAttribute('class'); }
  }

  // ---------- inisialisasi ----------
  surface.innerHTML = source.value;            // sudah disanitasi server
  if (!surface.firstElementChild) surface.innerHTML = '<p><br></p>';
  source.hidden = true;
  surface.hidden = false;
  toolbar.hidden = false;
  tabs.hidden = false;
  if (help) help.hidden = false;
  try {
    document.execCommand('defaultParagraphSeparator', false, 'p');
    document.execCommand('styleWithCSS', false, false);
  } catch (e) { /* abaikan */ }

  // ---------- seleksi ----------
  document.addEventListener('selectionchange', function () {
    var sel = document.getSelection();
    if (sel && sel.rangeCount && inSurface(sel.anchorNode) && inSurface(sel.focusNode)) {
      saved = sel.getRangeAt(0).cloneRange();
      syncToolbar();
    }
  });
  function restore() {
    surface.focus({ preventScroll: true });
    if (saved) {
      var sel = document.getSelection();
      sel.removeAllRanges();
      sel.addRange(saved);
    }
  }

  // ---------- normalisasi: <font>/style -> kelas daftar putih ----------
  function normalizeFonts() {
    var created = [];
    each(surface.querySelectorAll('font'), function (f) {
      var face = f.getAttribute('face') || '';
      var size = f.getAttribute('size');
      var classes = [];
      var hasFace = face.indexOf('ce-font-') === 0;
      if (hasFace && FONTS[face.slice(8)]) classes.push(face);
      if (size && SIZE_BY_NUM[size]) classes.push(SIZE_BY_NUM[size]);
      var touchesSize = size !== null;
      // Bersihkan format sejenis di dalamnya supaya pilihan baru menang atas yang lama.
      each(f.querySelectorAll('span[class]'), function (inner) {
        if (hasFace) stripClasses(inner, 'ce-font-');
        if (touchesSize) stripClasses(inner, 'ce-size-');
        if (!inner.getAttribute('class')) unwrap(inner);
      });
      if (!classes.length) { unwrap(f); return; }
      var span = document.createElement('span');
      span.className = classes.join(' ');
      while (f.firstChild) span.appendChild(f.firstChild);
      f.parentNode.replaceChild(span, f);
      created.push(span);
    });
    return created;
  }
  function normalizeAlign() {
    each(surface.querySelectorAll('[style], [align]'), function (el) {
      var value = (el.style && el.style.textAlign) || el.getAttribute('align') || '';
      value = String(value).toLowerCase();
      if (value === 'start') value = 'left';
      if (ALIGNS[value]) {
        stripClasses(el, 'ce-align-');
        el.classList.add('ce-align-' + value);
      }
      el.removeAttribute('style');
      el.removeAttribute('align');
    });
  }
  function normalize() {
    var created = normalizeFonts();
    normalizeAlign();
    return created;
  }
  function html() {
    normalize();
    return surface.innerHTML;
  }

  // ---------- perintah ----------
  function exec(cmd, value) {
    restore();
    try { document.execCommand(cmd, false, value === undefined ? null : value); } catch (e) { return; }
    afterEdit();
  }
  function afterEdit() {
    var created = normalize();
    if (created.length) {            // pilihan teks tetap terlihat setelah <font> diganti <span>
      var sel = document.getSelection();
      var range = document.createRange();
      range.setStartBefore(created[0]);
      range.setEndAfter(created[created.length - 1]);
      sel.removeAllRanges();
      sel.addRange(range);
      saved = range.cloneRange();
    }
    markDirty();
    updateCount();
    syncToolbar();
  }
  function markDirty() { dirty = true; }

  function syncToolbar() {
    each(toolbar.querySelectorAll('[data-cmd]'), function (btn) {
      var cmd = btn.getAttribute('data-cmd');
      if (STATE_CMDS.indexOf(cmd) === -1) return;
      var on = false;
      try { on = document.queryCommandState(cmd); } catch (e) { on = false; }
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    var block = 'p';
    try { block = String(document.queryCommandValue('formatBlock') || '').toLowerCase().replace(/[<>]/g, ''); } catch (e) { /* abaikan */ }
    var blockSel = toolbar.querySelector('[data-ce-select="block"]');
    blockSel.value = /^h[2-4]$/.test(block) ? block : (block === 'h1' ? 'h2' : (/^h[56]$/.test(block) ? 'h4' : 'p'));
    var font = '', size = '';
    var sel = document.getSelection();
    var node = sel && sel.anchorNode;
    if (node && node.nodeType === 3) node = node.parentNode;
    while (node && node !== surface && node.nodeType === 1) {
      each(node.classList, function (c) {
        if (!font && c.indexOf('ce-font-') === 0) font = c.slice(8);
        if (!size && c.indexOf('ce-size-') === 0) size = c.slice(8);
      });
      node = node.parentNode;
    }
    toolbar.querySelector('[data-ce-select="font"]').value = FONTS[font] ? font : '';
    toolbar.querySelector('[data-ce-select="size"]').value = size || '';
  }

  // Tombol: mousedown dicegah agar seleksi di editor tidak hilang.
  toolbar.addEventListener('mousedown', function (e) {
    if (e.target.closest('button')) e.preventDefault();
  });
  toolbar.addEventListener('click', function (e) {
    var btn = e.target.closest('button');
    if (!btn || mode !== 'edit') return;
    if (btn.hasAttribute('data-ce-image')) { openImageDialog(); return; }
    var cmd = btn.getAttribute('data-cmd');
    if (cmd) exec(cmd);
  });
  toolbar.addEventListener('change', function (e) {
    var sel = e.target.closest('select');
    if (!sel || mode !== 'edit') return;
    var kind = sel.getAttribute('data-ce-select');
    var value = sel.value;
    if (kind === 'block') {
      exec('formatBlock', value);
    } else if (kind === 'font') {
      if (value === '') value = 'inter';   // "Font bawaan" = kembali ke Inter
      if (FONTS[value]) exec('fontName', 'ce-font-' + value);
    } else if (kind === 'size') {
      if (NUM_BY_SIZE[value]) exec('fontSize', String(NUM_BY_SIZE[value]));
    }
  });

  // ---------- teks polos untuk tempel dan seret-lepas ----------
  surface.addEventListener('paste', function (e) {
    e.preventDefault();
    var data = e.clipboardData || window.clipboardData;
    var text = data ? data.getData('text/plain') : '';
    if (text) {
      restore();
      document.execCommand('insertText', false, text);
      afterEdit();
    } else if (data && data.files && data.files.length) {
      say('Untuk menambahkan gambar, pakai tombol Gambar di toolbar.', true);
    }
  });
  surface.addEventListener('drop', function (e) { e.preventDefault(); });
  surface.addEventListener('input', function () { markDirty(); updateCount(); });
  surface.addEventListener('keyup', function () { normalize(); });
  surface.addEventListener('blur', function () { normalize(); });

  function updateCount() {
    var text = (surface.innerText || '').replace(/\s+/g, ' ').trim();
    var words = text ? text.split(' ').length : 0;
    say(words + ' kata');
  }

  // ---------- Sunting / Pratinjau ----------
  function setMode(next) {
    mode = next;
    each(tabs.querySelectorAll('[data-ce-tab]'), function (t) {
      var on = t.getAttribute('data-ce-tab') === next;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.tabIndex = on ? 0 : -1;
    });
    surface.hidden = next !== 'edit';
    preview.hidden = next !== 'preview';
    toolbar.setAttribute('data-disabled', next === 'edit' ? 'false' : 'true');
  }
  function showPreview() {
    setMode('preview');
    previewTitle.textContent = titleInput.value.trim() || '(Tanpa judul)';
    previewBody.textContent = 'Memuat pratinjau…';
    fetch(previewUrl, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ body_html: html() })
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) { return { res: res, data: data }; });
    }).then(function (out) {
      if (!out.res.ok || !out.data || !out.data.ok) {
        previewBody.textContent = (out.data && out.data.error) || 'Pratinjau belum bisa dimuat. Coba lagi.';
        return;
      }
      if (out.data.empty) { previewBody.textContent = 'Belum ada isi untuk dipratinjau.'; return; }
      previewBody.innerHTML = out.data.html;     // sudah disanitasi server (sanitize_html)
    }).catch(function () {
      previewBody.textContent = 'Koneksi terputus. Pratinjau belum bisa dimuat.';
    });
  }
  tabs.addEventListener('click', function (e) {
    var tab = e.target.closest('[data-ce-tab]');
    if (!tab) return;
    if (tab.getAttribute('data-ce-tab') === 'preview') {
      if (mode !== 'preview') showPreview();
    } else {
      setMode('edit');
      surface.focus({ preventScroll: true });
    }
  });
  tabs.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    var target = tabs.querySelector('[data-ce-tab="' + (mode === 'edit' ? 'preview' : 'edit') + '"]');
    target.click();
    target.focus();
  });

  // ---------- Gambar ----------
  var fileInput, altInput, errorEl, imgForm, submitBtn;
  if (dialog && typeof dialog.showModal === 'function') {
    fileInput = dialog.querySelector('[data-ce-file]');
    altInput = dialog.querySelector('[data-ce-alt]');
    errorEl = dialog.querySelector('[data-ce-image-error]');
    imgForm = document.getElementById('ce-image-form');
    submitBtn = dialog.querySelector('[data-ce-image-submit]');
    dialog.querySelector('[data-ce-image-cancel]').addEventListener('click', function () { dialog.close(); });
    imgForm.addEventListener('submit', onImageSubmit);
  } else {
    var imageBtn = toolbar.querySelector('[data-ce-image]');
    if (imageBtn) imageBtn.hidden = true;     // peramban lama tanpa <dialog>: tombol disembunyikan
  }
  function imageError(text) {
    errorEl.textContent = text || '';
    errorEl.hidden = !text;
  }
  function openImageDialog() {
    if (!dialog) return;
    fileInput.value = '';
    altInput.value = '';
    imageError('');
    submitBtn.disabled = false;
    dialog.showModal();
    fileInput.focus();
  }
  function onImageSubmit(e) {
    e.preventDefault();
    var file = fileInput.files && fileInput.files[0];
    if (!file) { imageError('Pilih gambar terlebih dulu.'); return; }
    if (!/^image\/(png|jpeg|gif|webp)$/.test(file.type)) { imageError('Format tidak didukung. Pakai gambar PNG, JPG, GIF, atau WebP.'); return; }
    if (maxBytes && file.size > maxBytes) { imageError('Ukuran gambar melebihi batas ' + maxLabel + '.'); return; }
    var body = new FormData();
    body.append('file', file);
    imageError('');
    submitBtn.disabled = true;
    submitBtn.setAttribute('aria-busy', 'true');
    fetch(uploadUrl, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Accept': 'application/json', 'X-CSRF-Token': csrf },
      body: body
    }).then(function (res) {
      return res.json().catch(function () { return null; }).then(function (data) { return { res: res, data: data }; });
    }).then(function (out) {
      if (!out.res.ok || !out.data || !out.data.ok) {
        imageError((out.data && out.data.error) || 'Gambar belum bisa diunggah. Coba lagi.');
        return;
      }
      var alt = altInput.value.trim();
      var url = out.data.url;
      dialog.close();
      restore();
      document.execCommand('insertImage', false, url);
      each(surface.querySelectorAll('img'), function (img) {
        if (img.getAttribute('src') === url && !img.hasAttribute('alt')) img.setAttribute('alt', alt);
      });
      afterEdit();
      say('Gambar disisipkan.');
    }).catch(function () {
      imageError('Koneksi terputus. Gambar belum terunggah. Coba lagi.');
    }).then(function () {
      submitBtn.disabled = false;
      submitBtn.removeAttribute('aria-busy');
    });
  }

  // ---------- kirim formulir ----------
  form.addEventListener('submit', function (e) {
    var action = e.submitter && e.submitter.value;
    if (action === 'publish' && !(surface.innerText || '').trim() && !surface.querySelector('img')) {
      e.preventDefault();
      say('Isi konten masih kosong, jadi belum bisa diterbitkan.', true);
      surface.focus();
      return;
    }
    source.value = html();
    dirty = false;
  });
  titleInput.addEventListener('input', markDirty);
  var moduleSel = document.getElementById('ce-module');
  if (moduleSel) moduleSel.addEventListener('change', markDirty);
  window.addEventListener('beforeunload', function (e) {
    if (!dirty) return;
    e.preventDefault();
    e.returnValue = '';
  });

  setMode('edit');
  updateCount();
})();

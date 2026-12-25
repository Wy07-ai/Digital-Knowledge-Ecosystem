// Buka/tutup filter katalog di layar kecil.
(function () {
  var form = document.querySelector('[data-katalog-filter]');
  if (!form) return;
  var button = form.querySelector('.katalog-toggle');
  form.classList.add('is-collapsible');
  button.addEventListener('click', function () {
    button.setAttribute('aria-expanded', form.classList.toggle('is-open'));
  });
})();

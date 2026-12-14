/*
 * The errors page (dashboard/templates/dashboard/errors.html). A filter that changes submits its form, so the
 * address always says what the page shows; a click anywhere on a row opens its error in the panel; the copy button
 * copies a PHOR- reference. Without this script the page still works: the search submits with Enter and every row
 * carries its link. Adapted from ds-hub-django's base/js/error_dashboard.js.
 */
(function () {
  'use strict';

  document.querySelectorAll('[data-erd-autosubmit]').forEach(function (input) {
    input.addEventListener('change', function () {
      var form = input.form;
      if (!form) return;
      if (typeof form.requestSubmit === 'function') form.requestSubmit();
      else form.submit();
    });
  });

  document.addEventListener('click', function (e) {
    var row = e.target.closest('tr[data-erd-href]');
    if (!row || e.target.closest('a, button, form, input, summary, details')) return;
    if (window.getSelection && String(window.getSelection())) return; // selecting a message is not a click
    window.location.href = row.getAttribute('data-erd-href');
  });

  document.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-erd-copy]');
    if (!btn || !navigator.clipboard) return;
    navigator.clipboard.writeText(btn.getAttribute('data-erd-copy')).then(function () {
      var icon = btn.querySelector('i');
      if (!icon) return;
      icon.className = 'bi bi-clipboard-check';
      setTimeout(function () { icon.className = 'bi bi-clipboard'; }, 1200);
    });
  });
})();

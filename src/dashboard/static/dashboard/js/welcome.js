/**
 * The welcome page (templates/dashboard/welcome.html): what moves on it, and nothing it needs.
 *
 * - The drawn gel: the lane in focus changes every few seconds; its profile, its name and its readout follow.
 *   Pointing at a lane or clicking it puts that lane in focus and stops the round.
 * - Sections fade in as they scroll in; the tiles follow the pointer with a soft light.
 *
 * Under prefers-reduced-motion the round does not start (a lane is still picked by hand) and nothing fades in.
 * Without this script the page is complete: the template puts the mix lane in focus.
 */
(function () {
  'use strict';

  var root = document.querySelector('.wel');
  if (!root) return;
  var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ── the lane in focus ── */
  (function gel() {
    var card = root.querySelector('[data-wel-gel]');
    if (!card) return;
    var parts = card.querySelectorAll('[data-wel-lane]');
    var lanes = [];
    Array.prototype.forEach.call(card.querySelectorAll('.wel-lane:not(.wel-lane--ladder)'), function (lane) {
      lanes.push(lane.getAttribute('data-wel-lane'));
    });
    if (!lanes.length) return;

    var current = lanes[lanes.length - 1];
    function focus(number) {
      current = number;
      Array.prototype.forEach.call(parts, function (el) {
        el.classList.toggle('is-on', el.getAttribute('data-wel-lane') === number);
      });
    }

    var timer = 0;
    function stop() { if (timer) { clearInterval(timer); timer = 0; } }
    function start() {
      if (still || timer) return;
      timer = setInterval(function () {
        if (document.hidden) return;
        focus(lanes[(lanes.indexOf(current) + 1) % lanes.length]);
      }, 3200);
    }

    function pick(e) {
      var lane = e.target.closest && e.target.closest('.wel-lane:not(.wel-lane--ladder)');
      if (!lane) return;
      stop();
      focus(lane.getAttribute('data-wel-lane'));
    }
    card.addEventListener('pointerover', pick);
    card.addEventListener('click', pick);
    card.addEventListener('pointerleave', start);

    // The round starts once the bands have run (the CSS animation of .wel-band)
    setTimeout(start, 3000);
  })();

  /* ── fade in on scroll ── */
  if (!still && 'IntersectionObserver' in window) {
    var items = root.querySelectorAll('.wel-section-head, .wel-step, .wel-tile, .wel-assay, .wel-final');
    var seen = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-in');
        seen.unobserve(entry.target);
      });
    }, { rootMargin: '0px 0px -8% 0px' });
    Array.prototype.forEach.call(items, function (el) {
      var siblings = Array.prototype.filter.call(el.parentNode.children, function (c) { return c.matches('.wel-step, .wel-tile, .wel-assay'); });
      var index = siblings.indexOf(el);
      if (index > 0) el.style.setProperty('--delay', (index * 0.07).toFixed(2) + 's');
      el.classList.add('wel-reveal');
      seen.observe(el);
    });
    root.classList.add('wel-js');
  }

  /* ── the light under the pointer ── */
  root.addEventListener('pointermove', function (e) {
    var tile = e.target.closest && e.target.closest('.wel-tile');
    if (!tile) return;
    var box = tile.getBoundingClientRect();
    tile.style.setProperty('--mx', (e.clientX - box.left) + 'px');
    tile.style.setProperty('--my', (e.clientY - box.top) + 'px');
  });
})();

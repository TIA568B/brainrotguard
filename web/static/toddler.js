/* Toddler home paging: arrows, dots, swipe and arrow keys. No scroll, no loading. Without this file
   the links in the markup still work (the server renders the page asked for, with the same seed). */
(function () {
  var wrap = document.getElementById('tpages');
  if (!wrap) return;
  var pages = wrap.querySelectorAll('.tpage');
  if (pages.length < 2) return;
  var dots = document.querySelectorAll('.tdotlink');
  var prev = document.getElementById('tprev'), next = document.getElementById('tnext');
  var cur = parseInt(wrap.getAttribute('data-page'), 10) || 0;
  var last = pages.length - 1;

  function show(n) {
    n = Math.max(0, Math.min(last, n));
    cur = n;
    pages.forEach(function (p, i) { p.classList.toggle('on', i === n); });
    dots.forEach(function (d, i) {
      d.classList.toggle('on', i === n);
      if (i === n) d.setAttribute('aria-current', 'page'); else d.removeAttribute('aria-current');
    });
    prev.classList.toggle('tbtn-off', n === 0);
    next.classList.toggle('tbtn-off', n === last);
  }
  function hook(el, fn) {
    el.addEventListener('click', function (e) { e.preventDefault(); fn(); });
  }
  hook(prev, function () { show(cur - 1); });
  hook(next, function () { show(cur + 1); });
  dots.forEach(function (d, i) { hook(d, function () { show(i); }); });

  var x0 = null, y0 = null;
  wrap.addEventListener('touchstart', function (e) {
    x0 = e.touches[0].clientX; y0 = e.touches[0].clientY;
  }, { passive: true });
  wrap.addEventListener('touchend', function (e) {
    if (x0 === null) return;
    var dx = e.changedTouches[0].clientX - x0, dy = e.changedTouches[0].clientY - y0;
    x0 = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) show(cur + (dx < 0 ? 1 : -1));
  }, { passive: true });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowRight') show(cur + 1);
    else if (e.key === 'ArrowLeft') show(cur - 1);
  });
})();

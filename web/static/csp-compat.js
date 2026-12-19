/* Replaces inline style="..." and onclick="..." so the CSP needs no 'unsafe-inline'.
   Markup carries data-style="prop:value;prop:value" and data-action="name". */
(function () {
  function applyStyle(el) {
    var spec = el.getAttribute('data-style');
    if (!spec) return;
    spec.split(';').forEach(function (part) {
      var i = part.indexOf(':');
      if (i < 1) return;
      el.style.setProperty(part.slice(0, i).trim(), part.slice(i + 1).trim());
    });
    el.removeAttribute('data-style');
  }
  function scan(root) {
    if (root.nodeType !== 1) return;
    applyStyle(root);
    root.querySelectorAll('[data-style]').forEach(applyStyle);
  }
  scan(document.documentElement);
  new MutationObserver(function (muts) {
    muts.forEach(function (m) { m.addedNodes.forEach(scan); });
  }).observe(document.documentElement, { childList: true, subtree: true });

  var actions = {
    'toggle-search': function (btn) {
      var d = btn.nextElementSibling;
      d.classList.toggle('open');
      if (d.classList.contains('open')) d.querySelector('input').focus();
    },
    'toggle-avatar': function () {
      document.querySelector('.avatar-dropdown').classList.toggle('open');
    },
    'dismiss-error': function () {
      var b = document.getElementById('error-banner');
      if (b) b.remove();
    },
    'fullscreen': function () {
      if (typeof window.toggleFullscreen === 'function') window.toggleFullscreen();
    }
  };
  document.addEventListener('click', function (e) {
    var el = e.target.closest && e.target.closest('[data-action]');
    var fn = el && actions[el.getAttribute('data-action')];
    if (fn) fn(el);
  });
})();

/* Toddler view script (static file, no inline script, CSP unchanged).
   1. Home paging: arrows, dots, swipe, arrow keys. No scroll, nothing loads on demand.
   2. Player: a tile tap opens a full-screen layer that plays the video through the YouTube iframe API.
      When it ends, six other approved videos are offered. Without this file the tile links open the
      same player as a page (/toddler/play/ID) and the paging links still work. */
(function () {
  /* ---------- paging ---------- */
  var wrap = document.getElementById('tpages');
  var pages = wrap ? wrap.querySelectorAll('.tpage') : [];
  if (pages.length > 1) {
    var dots = document.querySelectorAll('.tdotlink');
    var prev = document.getElementById('tprev'), next = document.getElementById('tnext');
    var cur = parseInt(wrap.getAttribute('data-page'), 10) || 0;
    var last = pages.length - 1;
    var show = function (n) {
      n = Math.max(0, Math.min(last, n));
      cur = n;
      pages.forEach(function (p, i) { p.classList.toggle('on', i === n); });
      dots.forEach(function (d, i) {
        d.classList.toggle('on', i === n);
        if (i === n) d.setAttribute('aria-current', 'page'); else d.removeAttribute('aria-current');
      });
      prev.classList.toggle('tbtn-off', n === 0);
      next.classList.toggle('tbtn-off', n === last);
    };
    var hook = function (el, fn) {
      el.addEventListener('click', function (e) { e.preventDefault(); fn(); });
    };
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
      if (document.getElementById('tplayer') && !document.getElementById('tplayer').hidden) return;
      if (e.key === 'ArrowRight') show(cur + 1);
      else if (e.key === 'ArrowLeft') show(cur - 1);
    });
  }

  /* ---------- player ---------- */
  var layer = document.getElementById('tplayer');
  if (!layer) return;
  var stage = document.getElementById('tstage'), endBox = document.getElementById('tend');
  var endGrid = document.getElementById('tendgrid'), bigPlay = document.getElementById('tbigplay');
  var pageMode = !!layer.getAttribute('data-autoplay');
  var embed = layer.getAttribute('data-embed'), csrf = layer.getAttribute('data-csrf');
  var player = null, curId = '', playing = false, secs = 0, tick = null, beat = null, bigTimer = null;
  var apiState = 0;   // 0 not requested, 1 loading, 2 ready
  var waiting = [];

  function goHome() { window.location.href = '/toddler'; }

  function fullscreen(on) {
    try {
      var d = document;
      if (on) {
        var rq = layer.requestFullscreen || layer.webkitRequestFullscreen;
        if (rq && !(d.fullscreenElement || d.webkitFullscreenElement)) {
          var r = rq.call(layer);
          if (r && r.catch) r.catch(function () {});   // refused: the fixed full-viewport layer stays
        }
      } else {
        var ex = d.exitFullscreen || d.webkitExitFullscreen;
        if ((d.fullscreenElement || d.webkitFullscreenElement) && ex) {
          var r2 = ex.call(d);
          if (r2 && r2.catch) r2.catch(function () {});
        }
      }
    } catch (e) { /* not available on this device */ }
  }

  function loadApi(cb) {
    if (apiState === 2) { cb(); return; }
    waiting.push(cb);
    if (apiState === 1) return;
    apiState = 1;
    window.onYouTubeIframeAPIReady = function () {
      apiState = 2;
      var w = waiting; waiting = [];
      w.forEach(function (f) { f(); });
    };
    var s = document.createElement('script');
    s.src = '/api/yt-iframe-api.js';
    document.head.appendChild(s);
  }

  function stopTimers() {
    if (tick) { clearInterval(tick); tick = null; }
    if (beat) { clearInterval(beat); beat = null; }
    if (bigTimer) { clearTimeout(bigTimer); bigTimer = null; }
  }

  function heartbeat() {
    if (!curId || secs <= 0) return;
    var n = Math.min(secs, 60); secs = 0;
    var pos = 0;
    try { pos = Math.floor(player.getCurrentTime()) || 0; } catch (e) { /* player gone */ }
    fetch('/api/watch-heartbeat', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_id: curId, seconds: n, position_seconds: Math.max(pos, 0) })
    }).then(function (r) {
      if (r.status === 403) { goHome(); return null; }   // time is up or outside allowed hours: home shows the sleep icon
      return r.json();
    }).then(function (d) {
      if (d && typeof d.remaining === 'number' && d.remaining === 0) goHome();
    }).catch(function () {});
  }

  function onState(e) {
    var S = window.YT.PlayerState;
    if (e.data === S.PLAYING) {
      playing = true; bigPlay.hidden = true;
      if (!tick) tick = setInterval(function () { if (playing) secs += 1; }, 1000);
      if (!beat) beat = setInterval(heartbeat, 10000);
    } else if (e.data === S.ENDED) {
      playing = false; heartbeat(); stopTimers(); showEnd();
    } else if (e.data === S.PAUSED) {
      playing = false; heartbeat();
      if (!bigTimer) bigTimer = setTimeout(function () { bigTimer = null; if (!playing) bigPlay.hidden = false; }, 400);
    } else {
      playing = false;
    }
  }

  function mkPlayer(frame, id) {
    loadApi(function () {
      if (id !== curId) return;
      player = new window.YT.Player(frame, { events: {
        onReady: function (ev) {
          try { ev.target.playVideo(); } catch (x) { /* blocked */ }
          // Autoplay may be refused (no user gesture): after 2.5 s without playback show one giant play button.
          bigTimer = setTimeout(function () { bigTimer = null; if (!playing && id === curId) bigPlay.hidden = false; }, 2500);
        },
        onStateChange: onState,
        onError: function () { if (id === curId) { stopTimers(); showEnd(); } }
      } });
    });
  }

  function destroy() {
    stopTimers();
    playing = false; secs = 0;
    if (player && player.destroy) { try { player.destroy(); } catch (e) { /* ignore */ } }
    player = null;
    stage.textContent = '';
  }

  function play(id, registered) {
    destroy();
    curId = id;
    endBox.hidden = true; endGrid.textContent = ''; bigPlay.hidden = true;
    layer.hidden = false;
    document.body.classList.add('tplaying');
    fullscreen(true);
    var f = document.createElement('iframe');
    f.id = 'ytplayer';
    // No allow-popups / allow-top-navigation: nothing inside the player can open a link or leave this page.
    f.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation');
    f.setAttribute('allow', 'autoplay; encrypted-media');
    f.setAttribute('title', '');
    f.src = embed + '/embed/' + encodeURIComponent(id) +
      '?enablejsapi=1&autoplay=1&controls=0&disablekb=1&fs=0&rel=0&iv_load_policy=3&modestbranding=1&playsinline=1' +
      '&origin=' + encodeURIComponent(window.location.origin);
    stage.appendChild(f);     // created inside the tap handler, so the autoplay rule counts it as user-started
    mkPlayer(f, id);
    if (registered) return;   // the page request already counted this view
    fetch('/toddler/api/play/' + encodeURIComponent(id), { method: 'POST', headers: { 'X-CSRF-Token': csrf } })
      .then(function (r) { if (r.status === 403 && id === curId) goHome(); })
      .catch(function () {});
  }

  function close() {
    destroy();
    curId = '';
    fullscreen(false);
    document.body.classList.remove('tplaying');
    layer.hidden = true; endBox.hidden = true;
    if (pageMode) goHome();
  }

  function showEnd() {
    var id = curId;
    try { if (player && player.stopVideo) player.stopVideo(); } catch (e) { /* ignore */ }
    stage.textContent = '';    // removes the player so no YouTube end card can show
    bigPlay.hidden = true;
    endBox.hidden = false;
    fetch('/toddler/api/next/' + encodeURIComponent(id), { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : { videos: [] }; })
      .then(function (d) {
        if (id !== curId) return;
        endGrid.textContent = '';
        (d.videos || []).forEach(function (v, i) {
          var a = document.createElement('a');
          a.className = 'tile c' + (i % 4);
          a.href = '/toddler/play/' + encodeURIComponent(v.video_id);
          a.setAttribute('aria-label', v.title || '');
          if (v.thumbnail_url && v.thumbnail_url.indexOf('https://') === 0) {
            var im = document.createElement('img');
            im.className = 'tthumb'; im.alt = ''; im.src = v.thumbnail_url;
            a.appendChild(im);
          } else {
            var ic = document.createElement('span');
            ic.className = 'ticon'; ic.textContent = '\uD83C\uDFAC';
            a.appendChild(ic);
          }
          var pl = document.createElement('span');
          pl.className = 'tplay'; pl.setAttribute('aria-hidden', 'true'); pl.textContent = '\u25B6';
          a.appendChild(pl);
          a.addEventListener('click', function (e) { e.preventDefault(); play(v.video_id); });
          endGrid.appendChild(a);
        });
      })
      .catch(function () {});
  }

  document.getElementById('tback').addEventListener('click', close);
  document.getElementById('thome').addEventListener('click', function (e) { e.preventDefault(); close(); });
  bigPlay.addEventListener('click', function () {
    bigPlay.hidden = true;
    fullscreen(true);
    try { if (player) player.playVideo(); } catch (e) { /* ignore */ }
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !layer.hidden) close(); });
  window.addEventListener('pagehide', heartbeat);

  document.querySelectorAll('.tile[data-vid]').forEach(function (a) {
    a.addEventListener('click', function (e) { e.preventDefault(); play(a.getAttribute('data-vid')); });
  });
  if (pageMode) { play(layer.getAttribute('data-autoplay'), true); bigPlay.hidden = false; }
})();

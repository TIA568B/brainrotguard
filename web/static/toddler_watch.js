/* Toddler player (static file: the CSP allows no inline script). Reads its settings from data-* on #tplayer. */
(function () {
    var root = document.getElementById('tplayer');
    var tap = document.getElementById('tp-tap');
    var big = document.getElementById('tp-big');
    var seek = document.getElementById('tp-seek');
    var scrub = document.getElementById('tp-scrub');

    var videoId = root.getAttribute('data-video');
    var storageKey = 'brg-watch-position:' + root.getAttribute('data-profile') + ':' + videoId;
    var remainingSeconds = parseInt(root.getAttribute('data-remaining'), 10);
    if (isNaN(remainingSeconds)) remainingSeconds = -1;
    var hasTimeLimit = remainingSeconds >= 0;   // client-side estimate only: every heartbeat reply corrects it
    var speaker = document.getElementById('tp-speaker');

    var player = null;
    var started = false;      // playback has begun once, so our tap layer may take over
    var seeking = false;
    var playSeconds = 0;      // watched seconds not yet reported
    var timesUpShown = false;
    var lastFlushAt = 0;

    function setState(s) { root.setAttribute('data-state', s); }
    function state() { return root.getAttribute('data-state'); }

    function now() {
        try { var t = player.getCurrentTime(); return t > 0 ? t : 0; } catch (e) { return 0; }
    }
    function duration() {
        try { var d = player.getDuration(); return d > 0 ? d : 0; } catch (e) { return 0; }
    }

    // --- resume position (shared with the regular watch page) ---
    function savePosition() {
        var t = now();
        if (t <= 0) return;
        try { localStorage.setItem(storageKey, String(Math.floor(t))); } catch (e) {}
    }
    function clearPosition() {
        try { localStorage.removeItem(storageKey); } catch (e) {}
    }
    function restorePosition() {
        var saved = 0;
        try { saved = parseFloat(localStorage.getItem(storageKey)) || 0; } catch (e) {}
        var d = duration();
        if (saved <= 0) return;
        if (d > 0 && saved >= Math.max(5, d - 5)) { clearPosition(); return; }
        player.seekTo(saved, true);
    }

    // --- watch time reporting ---
    var lastSentAt = 0;
    function heartbeat(useBeacon) {
        if (playSeconds <= 0 && !useBeacon) return;
        // The server ignores a report that comes within 8 seconds of the previous one,
        // so hold the seconds back until the next one rather than lose them.
        if (!useBeacon && Date.now() - lastSentAt < 9000) return;
        lastSentAt = Date.now();
        var secs = Math.min(playSeconds, 60);
        playSeconds = 0;
        var body = JSON.stringify({video_id: videoId, seconds: secs, position_seconds: Math.floor(now())});
        if (useBeacon && navigator.sendBeacon) {
            try { if (navigator.sendBeacon('/api/watch-heartbeat', new Blob([body], {type: 'application/json'}))) return; } catch (e) {}
        }
        fetch('/api/watch-heartbeat', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                        body: body, keepalive: !!useBeacon})
            .then(function (r) {
                if (r.status === 403) { timesUp(); return null; }
                return r.json();
            })
            .then(function (data) {
                if (data && hasTimeLimit && typeof data.remaining === 'number' && data.remaining >= 0) {
                    remainingSeconds = data.remaining;
                    if (remainingSeconds <= 0) timesUp();
                }
            })
            .catch(function () {});
    }

    function flushOnExit() {
        var t = Date.now();
        if (t - lastFlushAt < 1000) return;
        lastFlushAt = t;
        savePosition();
        heartbeat(true);
    }

    function timesUp() {
        if (timesUpShown) return;
        timesUpShown = true;
        try { player.pauseVideo(); } catch (e) {}
        clearPosition();
        lastSentAt = 0;
        if (playSeconds > 0) heartbeat(false);
        speaker.hidden = true;
        setState('timesup');
        setTimeout(function () { window.location.href = '/toddler'; }, 4000);
    }

    // One clock for everything that happens each second of playback.
    setInterval(function () {
        if (state() !== 'playing') return;
        playSeconds++;
        if (playSeconds >= 10) heartbeat(false);
        if (hasTimeLimit) {
            remainingSeconds--;
            if (remainingSeconds <= 0) timesUp();
        }
        if (playSeconds % 5 === 0) savePosition();
    }, 1000);

    // --- scrub bar ---
    function paintScrub(fraction) {
        scrub.style.setProperty('--pct', (Math.max(0, Math.min(1, fraction)) * 100) + '%');
    }
    setInterval(function () {
        if (!player || seeking) return;
        var d = duration();
        if (d <= 0) return;
        var f = now() / d;
        seek.value = String(Math.round(f * 1000));
        paintScrub(f);
    }, 250);

    seek.addEventListener('input', function () {
        seeking = true;
        var d = duration();
        paintScrub(seek.value / 1000);
        if (d > 0 && player) player.seekTo(seek.value / 1000 * d, false);
    });
    seek.addEventListener('change', function () {
        var d = duration();
        if (d > 0 && player) player.seekTo(seek.value / 1000 * d, true);
        if (state() === 'ended') setState('paused');
        seeking = false;
    });

    // --- play / pause ---
    function play() {
        if (!player || timesUpShown) return;
        if (state() === 'ended') { clearPosition(); player.seekTo(0, true); }
        player.playVideo();
    }
    tap.addEventListener('click', function () {
        if (!player || !started) return;
        if (state() === 'playing') player.pauseVideo(); else play();
    });
    big.addEventListener('click', play);
    speaker.addEventListener('click', function () {
        speaker.hidden = true;
        try { player.unMute(); player.setVolume(100); player.playVideo(); } catch (e) {}
    });

    // --- player ---
    (function () {
        var placeholder = document.getElementById('ytplayer');
        var iframe = document.createElement('iframe');
        iframe.id = 'ytplayer';
        // No allow-popups / allow-top-navigation: nothing inside the player can leave the app.
        iframe.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation');
        iframe.setAttribute('allow', 'autoplay; encrypted-media');
        // controls=0 and disablekb=1: our own buttons replace YouTube's. playsinline=1 keeps iPad
        // from handing the video to its own fullscreen player.
        iframe.src = root.getAttribute('data-embed') + '/embed/' + encodeURIComponent(videoId)
            + '?enablejsapi=1&autoplay=1&mute=1&controls=0&disablekb=1&fs=0&rel=0&iv_load_policy=3&modestbranding=1&playsinline=1'
            + '&origin=' + encodeURIComponent(window.location.origin);
        placeholder.parentNode.replaceChild(iframe, placeholder);
        var tag = document.createElement('script');
        tag.src = '/api/yt-iframe-api.js';
        document.head.appendChild(tag);
    })();

    window.onYouTubeIframeAPIReady = function () {
        player = new YT.Player('ytplayer', {
            events: {
                onReady: function () {
                    restorePosition();
                    if (document.visibilityState === 'visible') player.playVideo();
                    // Muted autoplay is the only mode iOS always allows. One giant speaker button turns the sound on.
                    setTimeout(function () {
                        try { if (player.isMuted() && state() !== 'timesup') speaker.hidden = false; } catch (e) {}
                    }, 900);
                },
                onStateChange: function (e) {
                    if (timesUpShown) return;
                    if (e.data === YT.PlayerState.PLAYING) {
                        started = true;
                        root.classList.add('tp-started');
                        setState('playing');
                        try { if (!player.isMuted()) speaker.hidden = true; } catch (x) {}
                    } else if (e.data === YT.PlayerState.PAUSED) {
                        if (started) setState('paused');
                        savePosition();
                        heartbeat(false);
                    } else if (e.data === YT.PlayerState.ENDED) {
                        started = true;
                        root.classList.add('tp-started');
                        setState('ended');
                        clearPosition();
                        heartbeat(false);
                    }
                }
            }
        });
    };

    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState === 'hidden') {
            if (player && state() === 'playing') { try { player.pauseVideo(); } catch (e) {} }
            flushOnExit();
        }
    });
    window.addEventListener('pagehide', flushOnExit);
})();

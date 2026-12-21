/* Toddler view player: one YouTube player for the whole visit.
 *
 * Browsers only let a video start with sound during or soon after a tap, or in a player that a tap
 * has already started. Loading a new page for each video loses both, so every video here is
 * swapped into the same player on the same page instead.
 */
(function () {
    'use strict';
    var cfgEl = document.getElementById('tp-config');
    var root = document.getElementById('tplayer');
    if (!cfgEl || !root) return;
    var cfg = JSON.parse(cfgEl.textContent);

    var tap = document.getElementById('tp-tap');
    var big = document.getElementById('tp-big');
    var seek = document.getElementById('tp-seek');
    var scrub = document.getElementById('tp-scrub');
    var next = document.getElementById('tp-next');
    var sound = document.getElementById('tp-sound');
    var home = document.getElementById('tp-home');

    var player = null;        // YT.Player, once the iframe API is ready
    var ready = false;
    var pending = null;       // {vid, start}: asked for before the player was ready
    var started = false;      // a video has played in this player, so our tap layer may take over
    var current = '';         // video in the player
    var confirmed = '';       // video the server has accepted as being watched
    var countingFor = '';     // video the unreported seconds belong to
    var playSeconds = 0;
    var lastSentAt = 0;
    var remaining = -1;       // seconds left in the budget, -1 for no limit; the server corrects it
    var seeking = false;
    var timesUpShown = false;
    var openSeq = 0;

    function setState(s) { root.setAttribute('data-state', s); }
    function state() { return root.getAttribute('data-state'); }
    function now() { try { var t = player.getCurrentTime(); return t > 0 ? t : 0; } catch (e) { return 0; } }
    function duration() { try { var d = player.getDuration(); return d > 0 ? d : 0; } catch (e) { return 0; } }

    // --- resume position (same keys as the regular watch page) ---
    function posKey(vid) { return 'brg-watch-position:' + cfg.profileId + ':' + vid; }
    function savedPosition(vid) {
        try { return parseFloat(localStorage.getItem(posKey(vid))) || 0; } catch (e) { return 0; }
    }
    function savePosition() {
        var t = now();
        if (!current || t <= 0) return;
        try { localStorage.setItem(posKey(current), String(Math.floor(t))); } catch (e) {}
    }
    function clearPosition(vid) { try { localStorage.removeItem(posKey(vid)); } catch (e) {} }

    // --- watch time reporting ---
    function report(force, beacon) {
        var vid = countingFor;
        if (!vid || vid !== confirmed && !force) return null;
        if (playSeconds <= 0 && !beacon) return null;
        // The server ignores a report that comes within 8 seconds of the previous one for the
        // same video, so hold the seconds back rather than lose them.
        if (!force && !beacon && Date.now() - lastSentAt < 9000) return null;
        lastSentAt = Date.now();
        var secs = Math.min(playSeconds, 60);
        playSeconds = 0;
        var pos = vid === current ? Math.floor(now()) : 0;
        var body = JSON.stringify({video_id: vid, seconds: secs, position_seconds: pos});
        if (beacon && navigator.sendBeacon) {
            try { if (navigator.sendBeacon('/api/watch-heartbeat', new Blob([body], {type: 'application/json'}))) return null; } catch (e) {}
        }
        return fetch('/api/watch-heartbeat', {method: 'POST', headers: {'Content-Type': 'application/json'},
                                               body: body, keepalive: !!beacon})
            .then(function (r) {
                if (r.status === 403) { timesUp(); return null; }
                return r.json();
            })
            .then(function (data) {
                if (data && vid === confirmed && typeof data.remaining === 'number' && data.remaining >= 0) {
                    remaining = data.remaining;
                    if (remaining <= 0) timesUp();
                }
            })
            .catch(function () {});
    }

    function timesUp() {
        if (timesUpShown) return;
        timesUpShown = true;
        try { player.pauseVideo(); } catch (e) {}
        if (current) clearPosition(current);
        if (playSeconds > 0) report(true, false);
        setState('timesup');
        setTimeout(function () { window.location.replace('/toddler'); }, 4000);
    }

    // One clock for everything that happens each second of playback.
    setInterval(function () {
        if (state() !== 'playing') return;
        playSeconds++;
        if (playSeconds >= 10) report(false, false);
        if (remaining >= 0 && confirmed === current) {
            remaining--;
            if (remaining <= 0) timesUp();
        }
        if (playSeconds % 5 === 0) savePosition();
        updateSound();
    }, 1000);

    // --- sound: if the browser only allowed muted playback, offer one big button to turn it on ---
    function unmute() {
        try { if (player.isMuted()) player.unMute(); player.setVolume(100); } catch (e) {}
        setTimeout(updateSound, 300);
    }
    function updateSound() {
        var muted = false;
        try { muted = !!player.isMuted(); } catch (e) {}
        root.classList.toggle('tp-muted', muted);
    }
    sound.addEventListener('click', unmute);

    // --- scrub bar ---
    function paintScrub(f) { scrub.style.setProperty('--pct', (Math.max(0, Math.min(1, f)) * 100) + '%'); }
    setInterval(function () {
        if (!player || seeking || state() === 'closed') return;
        var d = duration();
        if (d <= 0) return;
        var f = now() / d;
        seek.value = String(Math.round(f * 1000));
        paintScrub(f);
    }, 250);
    seek.addEventListener('input', function () {
        seeking = true;
        paintScrub(seek.value / 1000);
        var d = duration();
        if (d > 0) player.seekTo(seek.value / 1000 * d, false);
    });
    seek.addEventListener('change', function () {
        var d = duration();
        if (d > 0) player.seekTo(seek.value / 1000 * d, true);
        if (state() === 'ended') setState('paused');
        seeking = false;
    });

    // --- suggestions shown when paused or finished ---
    function renderSuggestions(list) {
        while (next.firstChild) next.removeChild(next.firstChild);
        (list || []).forEach(function (s, i) {
            var a = document.createElement('a');
            a.className = 'tcard c' + (i % 4);
            a.href = '/watch/' + s.video_id;
            a.setAttribute('data-vid', s.video_id);
            a.setAttribute('aria-label', s.title || '');
            if (/^https:\/\//.test(s.thumbnail_url || '')) {
                var img = document.createElement('img');
                img.className = 'tthumb';
                img.alt = '';
                img.draggable = false;
                img.src = s.thumbnail_url;
                a.appendChild(img);
            }
            next.appendChild(a);
        });
    }

    // --- the player itself ---
    function createPlayer(vid, start) {
        var placeholder = document.getElementById('ytplayer');
        var iframe = document.createElement('iframe');
        iframe.id = 'ytplayer';
        // No allow-popups / allow-top-navigation: nothing inside the player can leave the app.
        iframe.setAttribute('sandbox', 'allow-scripts allow-same-origin allow-presentation');
        // allow="autoplay" passes the tap on this page through to the player.
        iframe.setAttribute('allow', 'autoplay; encrypted-media');
        // controls=0, disablekb=1: our own buttons replace YouTube's. playsinline=1 keeps iPad
        // from handing the video to its own fullscreen player. autoplay=1 starts it as part of the tap.
        iframe.src = cfg.embedHost + '/embed/' + vid
            + '?enablejsapi=1&autoplay=1&controls=0&disablekb=1&fs=0&rel=0&iv_load_policy=3&modestbranding=1&playsinline=1'
            + (start > 0 ? '&start=' + Math.floor(start) : '')
            + '&origin=' + encodeURIComponent(window.location.origin);
        placeholder.parentNode.replaceChild(iframe, placeholder);
        window.onYouTubeIframeAPIReady = function () {
            player = new YT.Player('ytplayer', {events: {onReady: onReady, onStateChange: onStateChange}});
        };
        var tag = document.createElement('script');
        tag.src = '/api/yt-iframe-api.js';
        document.head.appendChild(tag);
    }

    function onReady() {
        ready = true;
        if (pending && pending.vid !== current) pending = {vid: current, start: savedPosition(current)};
        if (pending && pending.loaded !== true) {
            // The iframe was created for this video; just make sure it is playing with sound.
            try { player.playVideo(); } catch (e) {}
        }
        pending = null;
        unmute();
    }

    function onStateChange(e) {
        if (timesUpShown || state() === 'closed') return;
        if (e.data === YT.PlayerState.PLAYING) {
            started = true;
            root.classList.add('tp-started');
            setState('playing');
            updateSound();
        } else if (e.data === YT.PlayerState.PAUSED) {
            if (started && state() !== 'loading') setState('paused');
            savePosition();
            report(false, false);
        } else if (e.data === YT.PlayerState.ENDED) {
            started = true;
            root.classList.add('tp-started');
            setState('ended');
            clearPosition(current);
            report(false, false);
        }
    }

    function load(vid) {
        var start = savedPosition(vid);
        if (player && ready) {
            player.loadVideoById({videoId: vid, startSeconds: start});
            unmute();
        } else if (!document.querySelector('iframe#ytplayer')) {
            pending = {vid: vid, start: start};
            createPlayer(vid, start);
        } else {
            pending = {vid: vid, start: start};   // onReady picks it up
        }
    }

    // --- opening and closing ---
    function open(vid, push) {
        if (timesUpShown || !vid) return;
        // Hand in the previous video's seconds before the server is told about the new one.
        var flushed = null;
        if (countingFor && playSeconds > 0) flushed = report(true, false);
        savePosition();
        countingFor = vid;
        playSeconds = 0;
        lastSentAt = 0;
        confirmed = '';
        current = vid;
        renderSuggestions([]);
        document.body.classList.add('tp-open');
        setState('loading');
        load(vid);                                  // inside the tap, so it may start with sound
        if (push) history.pushState({tp: vid}, '', '/toddler');
        else if (history.state && history.state.tp) history.replaceState({tp: vid}, '', '/toddler');

        var seq = ++openSeq;
        Promise.resolve(flushed)
            .then(function () { return fetch('/toddler/play/' + encodeURIComponent(vid), {headers: {Accept: 'application/json'}}); })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (seq !== openSeq) return;
                if (!d.ok) {
                    if (d.reason === 'sleep') timesUp(); else close();
                    return;
                }
                confirmed = vid;
                remaining = typeof d.remaining_sec === 'number' ? d.remaining_sec : -1;
                renderSuggestions(d.suggestions);
            })
            .catch(function () {});
    }

    function close() {
        if (state() === 'closed') return;
        try { player.pauseVideo(); } catch (e) {}
        savePosition();
        report(true, false);
        setState('closed');
        document.body.classList.remove('tp-open');
        current = '';
    }

    function play() {
        if (!player || timesUpShown) return;
        if (state() === 'ended') { clearPosition(current); player.seekTo(0, true); }
        player.playVideo();
        unmute();
    }

    tap.addEventListener('click', function () {
        if (!player || !started) return;
        if (state() === 'playing') player.pauseVideo(); else play();
    });
    big.addEventListener('click', play);

    // Cards on the home grid and in the suggestions row.
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a.tcard[data-vid]');
        if (!a) return;
        e.preventDefault();
        open(a.getAttribute('data-vid'), state() === 'closed');
    });

    // Home button and the tablet's back gesture both close the player.
    home.addEventListener('click', function (e) {
        e.preventDefault();
        if (history.state && history.state.tp) history.back(); else close();
    });
    window.addEventListener('popstate', function () { close(); });

    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState !== 'hidden') return;
        if (state() === 'playing') { try { player.pauseVideo(); } catch (e) {} }
        savePosition();
        report(true, true);
    });
    window.addEventListener('pagehide', function () { savePosition(); report(true, true); });

    // A /watch link lands on /toddler?v=<id>: open it. There was no tap on this page yet,
    // so the browser may start it muted or wait for a tap on the video.
    if (cfg.startVideo) {
        history.replaceState(null, '', '/toddler');
        open(cfg.startVideo, true);
    }
})();

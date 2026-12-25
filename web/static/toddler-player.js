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
    var toggle = document.getElementById('tp-toggle');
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

    function setState(s) {
        root.setAttribute('data-state', s);
        if (toggle) toggle.setAttribute('aria-label', s === 'playing' ? 'Pause' : s === 'ended' ? 'Play again' : 'Play');
        if (window.BRGSync) BRGSync.nudge();
    }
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
        var here = history.state || {view: 'home', depth: 0};
        if (push) history.pushState(Object.assign({}, here, {tp: vid, depth: (here.depth || 0) + 1}), '', '/toddler');
        else if (here.tp) history.replaceState(Object.assign({}, here, {tp: vid}), '', '/toddler');

        var seq = ++openSeq;
        Promise.resolve(flushed)
            .then(function () { return fetch('/toddler/play/' + encodeURIComponent(vid), {headers: {Accept: 'application/json'}}); })
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (seq !== openSeq) return;
                if (!d.ok) {
                    if (d.reason === 'sleep') { timesUp(); return; }
                    close();
                    refreshVideos();      // the card was out of date, so the others may be too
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

    function playPause() {
        if (!player || !started) return;
        if (state() === 'playing') player.pauseVideo(); else play();
    }

    tap.addEventListener('click', playPause);
    big.addEventListener('click', play);
    toggle.addEventListener('click', playPause);   // the small button left of the scrub bar

    // Video cards anywhere on the page: home grid, a channel, the suggestions row.
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a.tcard[data-vid]');
        if (!a) return;
        e.preventDefault();
        open(a.getAttribute('data-vid'), state() === 'closed');
    });

    // The house in the player: always the main screen, wherever the video was opened from.
    home.addEventListener('click', function (e) { e.preventDefault(); goHome(); });

    // ---- Browsing: home grid, the channel list, one channel ----
    // Drawn on this page, not loaded as new pages, so every video still plays in the one player.
    // Each screen is a history entry, so the tablet's back gesture steps back through them.
    var homeGrid = document.getElementById('thome');
    var viewGrid = document.getElementById('tview');
    var chanBtn = document.getElementById('tb-channels');
    var backBtn = document.getElementById('tb-home');
    var searchBtn = document.getElementById('tb-search');
    var viewSeq = 0;

    function card(v, i) {
        var a = document.createElement('a');
        a.className = 'tcard c' + (i % 4);
        a.href = '/watch/' + v.video_id;
        a.setAttribute('data-vid', v.video_id);
        a.setAttribute('aria-label', v.title || '');
        if (/^https:\/\//.test(v.thumbnail_url || '')) {
            var img = document.createElement('img');
            img.className = 'tthumb';
            img.alt = '';
            img.draggable = false;
            img.decoding = 'async';
            if (i >= 8) img.loading = 'lazy';
            img.src = v.thumbnail_url;
            a.appendChild(img);
        }
        if (v.progress_pct > 0) {
            var bar = document.createElement('span');
            bar.className = 'tprogress';
            var fill = document.createElement('span');
            fill.className = 'tprogress-fill';
            fill.style.width = Math.min(100, v.progress_pct) + '%';
            bar.appendChild(fill);
            a.appendChild(bar);
        }
        return a;
    }

    function channelTile(ch, i) {
        var a = document.createElement('a');
        a.className = 'tchan c' + (i % 4);
        a.href = '/toddler';
        a.setAttribute('data-channel', ch.key);
        a.setAttribute('aria-label', ch.name || '');
        var grid = document.createElement('span');
        grid.className = 'tcollage tcollage-' + Math.max(1, ch.thumbs.length);
        ch.thumbs.forEach(function (src) {
            if (!/^https:\/\//.test(src)) return;
            var img = document.createElement('img');
            img.alt = '';
            img.draggable = false;
            img.decoding = 'async';
            img.src = src;
            grid.appendChild(img);
        });
        a.appendChild(grid);
        if (/^https:\/\//.test(ch.logo || '')) {      // the channel's logo, centred over the collage
            var logo = document.createElement('img');
            logo.className = 'tchan-logo';
            logo.alt = '';
            logo.draggable = false;
            logo.decoding = 'async';
            logo.referrerPolicy = 'no-referrer';
            logo.onerror = function () { logo.remove(); };
            logo.src = ch.logo;
            a.appendChild(logo);
        }
        return a;
    }

    // One emoji tile of the search screen. Text only through textContent.
    function searchTile(term, i) {
        var a = document.createElement('a');
        a.className = 'tterm c' + (i % 4);
        a.href = '/toddler';
        a.setAttribute('data-term', term.id);
        a.setAttribute('aria-label', term.label || '');
        var emoji;
        if (term.image && /^\/static\/search\/[a-z0-9-]+\.png$/.test(term.image)) {
            emoji = document.createElement('img');
            emoji.className = 'tterm-img';
            emoji.src = term.image;
            emoji.alt = '';
            emoji.draggable = false;
        } else {
            emoji = document.createElement('span');
            emoji.className = 'tterm-emoji';
            emoji.textContent = term.emoji || '';
        }
        emoji.setAttribute('aria-hidden', 'true');
        var word = document.createElement('span');
        word.className = 'tterm-word';
        word.textContent = term.label || '';
        a.appendChild(emoji);
        a.appendChild(word);
        return a;
    }

    // A round arrow over the bottom edge of the tiles while there are more rows below.
    function markMore(box) {
        var more = document.createElement('button');
        more.type = 'button';
        more.className = 'tsearch-more';
        more.setAttribute('aria-label', '\u2193');
        more.textContent = '\u2B07\uFE0F';
        more.hidden = true;
        viewGrid.appendChild(more);
        function update() { more.hidden = box.scrollTop + box.clientHeight >= box.scrollHeight - 2; }
        more.addEventListener('click', function () {
            box.scrollBy({top: box.clientHeight, behavior: 'smooth'});
        });
        box.addEventListener('scroll', update);
        window.addEventListener('resize', update);
        update();
    }

    function fill(nodes, loading) {
        while (viewGrid.firstChild) viewGrid.removeChild(viewGrid.firstChild);
        nodes.forEach(function (n) { viewGrid.appendChild(n); });
        if (!nodes.length && !loading) {
            var empty = document.createElement('div');
            empty.className = 'tsleep';
            empty.setAttribute('role', 'img');
            empty.textContent = '\uD83D\uDCED';
            viewGrid.appendChild(empty);
        }
        window.scrollTo(0, 0);
    }

    function fetchView(url, draw) {
        var seq = ++viewSeq;
        fetch(url, {headers: {Accept: 'application/json'}})
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (seq !== viewSeq) return;
                if (d.sleep) { window.location.replace('/toddler'); return; }   // bedtime: home shows it
                draw(d);
            })
            .catch(function () {});
    }

    function showView(st) {
        var view = (st && st.view) || 'home';
        document.body.setAttribute('data-view', view);
        if (view === 'channels') {
            fill([], true);
            fetchView('/toddler/channels', function (d) { fill((d.channels || []).map(channelTile)); });
        } else if (view === 'channel') {
            fill([], true);
            fetchView('/toddler/channel?c=' + encodeURIComponent(st.channel || ''),
                      function (d) { fill((d.videos || []).map(card)); });
        } else if (view === 'search') {
            fill([], true);
            fetchView('/toddler/search', function (d) {
                var box = document.createElement('div');
                box.className = 'tsearch';
                (d.terms || []).forEach(function (t, i) { box.appendChild(searchTile(t, i)); });
                fill([box]);
                markMore(box);
            });
        } else if (view === 'term') {
            fill([], true);
            fetchView('/toddler/search/videos?term=' + encodeURIComponent(st.term || ''),
                      function (d) { fill((d.videos || []).map(card)); });
        } else {
            viewSeq++;
            window.scrollTo(0, 0);
        }
    }

    function go(view, key) {
        var here = history.state || {view: 'home', depth: 0};
        var st = {view: view, depth: (here.depth || 0) + 1};
        if (view === 'channel') st.channel = key || '';
        if (view === 'term') st.term = key || '';
        history.pushState(st, '', '/toddler');
        showView(st);
    }

    chanBtn.addEventListener('click', function (e) { e.preventDefault(); go('channels'); });
    if (searchBtn) searchBtn.addEventListener('click', function (e) { e.preventDefault(); go('search'); });

    // Fill the home grid with videos not on it yet, in a new order.
    var shuffleBtn = document.getElementById('tb-shuffle');      // not there when the grid is empty
    var shuffling = false;
    // Resolves to true once the grid is up to date.
    function newVideos(scroll) {
        if (shuffling) return Promise.resolve(false);
        shuffling = true;
        if (shuffleBtn) shuffleBtn.setAttribute('aria-busy', 'true');
        var seen = Array.prototype.map.call(homeGrid.querySelectorAll('a.tcard[data-vid]'),
                                            function (a) { return a.getAttribute('data-vid'); });
        return fetch('/toddler/shuffle?seen=' + encodeURIComponent(seen.join(',')), {credentials: 'same-origin'})
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (d.sleep) {
                    if (state() !== 'closed') return false;      // the player shows time's up itself
                    location.href = '/toddler';
                    return false;
                }
                var videos = d.videos || [];
                if (!videos.length) return !!d.videos;
                while (homeGrid.firstChild) homeGrid.removeChild(homeGrid.firstChild);
                videos.forEach(function (v, i) { homeGrid.appendChild(card(v, i)); });
                if (scroll) window.scrollTo({top: 0, behavior: 'smooth'});
                return true;
            })
            .catch(function () { return false; })
            .then(function (done) {
                shuffling = false;
                if (shuffleBtn) shuffleBtn.removeAttribute('aria-busy');
                return done;
            });
    }
    if (shuffleBtn) shuffleBtn.addEventListener('click', function () { newVideos(true); });

    // Every house button: all the way back to the home grid, with new videos on it.
    function goHome() {
        close();
        var depth = (history.state && history.state.depth) || 0;
        if (depth > 0) history.go(-depth); else showView(null);      // popstate draws the home grid
        newVideos(false);
    }
    backBtn.addEventListener('click', function (e) { e.preventDefault(); goHome(); });
    viewGrid.addEventListener('click', function (e) {
        var t = e.target.closest && e.target.closest('a.tterm[data-term]');
        if (t) {
            e.preventDefault();
            go('term', t.getAttribute('data-term'));
            return;
        }
        var a = e.target.closest && e.target.closest('a.tchan[data-channel]');
        if (!a) return;
        e.preventDefault();
        go('channel', a.getAttribute('data-channel'));
    });

    // Swap out every video on the page: the home grid, an open channel or search, the player's suggestions.
    function refreshVideos() {
        var view = (history.state && history.state.view) || 'home';
        return newVideos(view === 'home' && state() === 'closed').then(function (done) {
            if (!done) return false;
            if (state() !== 'closed') {
                renderSuggestions(Array.prototype.map.call(homeGrid.querySelectorAll('a.tcard[data-vid]'), function (a) {
                    var img = a.querySelector('img');
                    return {video_id: a.getAttribute('data-vid'), title: a.getAttribute('aria-label'),
                            thumbnail_url: img ? img.src : ''};
                }).filter(function (v) { return v.video_id !== current; }).slice(0, 4));
            } else if (view !== 'home' && view !== 'search') {
                showView(history.state);
            }
            return true;
        });
    }

    // The page can stay open all day, so ask whether bedtime mode has started or ended since the
    // videos on it were picked. If a swap fails, cfg.bedtime is left alone and the next check retries.
    var checking = false;
    function checkBedtime() {
        if (checking || timesUpShown || document.visibilityState === 'hidden') return;
        checking = true;
        fetch('/toddler/now', {headers: {Accept: 'application/json'}, cache: 'no-store'})
            .then(function (r) { return r.json(); })
            .then(function (d) {
                if (d.sleep) {
                    if (state() === 'closed') window.location.replace('/toddler');
                    return;
                }
                if (typeof d.bedtime !== 'boolean' || d.bedtime === cfg.bedtime) return;
                return refreshVideos().then(function (done) { if (done) cfg.bedtime = d.bedtime; });
            })
            .catch(function () {})
            .then(function () { checking = false; });
    }
    setInterval(checkBedtime, 20000);
    window.addEventListener('pageshow', function (e) { if (e.persisted) checkBedtime(); });

    window.addEventListener('popstate', function (e) {
        close();
        showView(e.state);
    });

    // A reload keeps the history entry: show the screen it was on, without reopening a video.
    if (!history.state) {
        history.replaceState({view: 'home', depth: 0}, '', '/toddler');
    } else if (history.state.tp) {
        var st = Object.assign({}, history.state);
        delete st.tp;
        history.replaceState(st, '', '/toddler');
    }
    showView(history.state);

    document.addEventListener('visibilitychange', function () {
        if (document.visibilityState !== 'hidden') { checkBedtime(); return; }      // the tablet was woken up
        if (state() === 'playing') { try { player.pauseVideo(); } catch (e) {} }
        savePosition();
        report(true, true);
    });
    window.addEventListener('pagehide', function () { savePosition(); report(true, true); });

    // Player link to Home Assistant: report this player's state, obey pause, play and skip.
    if (window.BRGSync) BRGSync.start({
        getState: function () {
            var s = state();
            if (!current || s === 'closed' || s === 'timesup') return {videoId: '', state: 'stopped', position: 0, duration: 0};
            return {videoId: current, state: s === 'playing' ? 'playing' : s === 'ended' ? 'ended' : 'paused',
                    position: Math.floor(now()), duration: Math.floor(duration())};
        },
        onCommand: function (c) {
            if (c.type === 'pause') { try { player.pauseVideo(); } catch (e) {} }
            else if (c.type === 'play') play();
            else if (c.type === 'skip' && /^[A-Za-z0-9_-]{11}$/.test(c.video_id || '')) open(c.video_id, state() === 'closed');
        }
    });

    // A /watch link lands on /toddler?v=<id>: open it. There was no tap on this page yet,
    // so the browser may start it muted or wait for a tap on the video.
    if (cfg.startVideo) {
        history.replaceState({view: 'home', depth: 0}, '', '/toddler');
        showView(history.state);
        open(cfg.startVideo, true);
    }
})();

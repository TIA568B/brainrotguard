/* Player link: tells the server what this player is doing and picks up play, pause and skip
 * commands sent from Home Assistant. Shared by the toddler player and the regular watch page.
 *
 *   BRGSync.start({getState: function () {return {videoId, state, position, duration};},
 *                  onCommand: function (c) {}});   // c = {id, type, video_id}
 *   BRGSync.nudge();                               // send a report now (state changed)
 *
 * It never redirects and never shows anything. On a 403 (the app is closed) or a network error
 * it waits for the next tick.
 */
(function () {
    'use strict';
    var URL = '/api/player/sync';
    var INTERVAL_MS = 3000;
    var NUDGE_MS = 300;
    var opts = null;
    var timer = null;
    var nudgeTimer = null;
    var busy = false;
    var clientId = (function () {
        var bytes = new Uint8Array(12);
        (window.crypto || window.msCrypto).getRandomValues(bytes);
        var s = '';
        for (var i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]);
        return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
    })();

    function body(state, extra) {
        var o = {client_id: clientId, video_id: '', state: state, position_seconds: 0, duration_seconds: 0};
        for (var k in extra) o[k] = extra[k];
        return JSON.stringify(o);
    }

    function post(json, keepalive) {
        return fetch(URL, {method: 'POST', headers: {'Content-Type': 'application/json'},
                           body: json, keepalive: !!keepalive, credentials: 'same-origin'});
    }

    function send() {
        if (!opts || busy) return;
        var s;
        try { s = opts.getState(); } catch (e) { return; }
        if (!s || !s.state) return;
        busy = true;
        post(body(s.state, {video_id: s.videoId || '', position_seconds: Math.max(0, s.position | 0),
                            duration_seconds: Math.max(0, s.duration | 0)}))
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (d) {
                busy = false;
                var c = d && d.command;
                if (!c || !c.id) return;
                // Acknowledge first, so a page change caused by the command cannot lose the ack.
                post(body(s.state, {video_id: s.videoId || '', position_seconds: Math.max(0, s.position | 0),
                                    duration_seconds: Math.max(0, s.duration | 0), ack: c.id}), true).catch(function () {});
                try { opts.onCommand(c); } catch (e) {}
            })
            .catch(function () { busy = false; });
    }

    window.BRGSync = {
        start: function (o) {
            opts = o;
            if (timer) clearInterval(timer);
            timer = setInterval(send, INTERVAL_MS);
            send();
        },
        nudge: function () {
            if (!opts || nudgeTimer) return;
            nudgeTimer = setTimeout(function () { nudgeTimer = null; send(); }, NUDGE_MS);
        }
    };

    window.addEventListener('pagehide', function () {
        if (!opts) return;
        var json = body('stopped', {});
        try {
            if (navigator.sendBeacon && navigator.sendBeacon(URL, new Blob([json], {type: 'application/json'}))) return;
        } catch (e) {}
        post(json, true).catch(function () {});
    });
})();

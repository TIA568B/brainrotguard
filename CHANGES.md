# Home Assistant integration (branch `feat/home-assistant`)

| Change | Where |
|---|---|
| Token-protected API: `GET /api/ha/state`, `POST /api/ha/command` (pause, play, skip_random, timer, timer_cancel, kill, kill_off, bonus_minutes). Off (404) until `BRG_HA_TOKEN_FILE` holds a token of 32+ characters. Bearer token, constant-time compare, 10 failures in 5 minutes then 429. Bypasses the PIN, the toddler lock and the `/kill` screen. | `web/ha_auth.py`, `web/routers/ha_api.py`, `web/middleware.py`, `config.py` |
| Player link: the child's player posts its state to `POST /api/player/sync` every 3 s and gets one command back. State is in memory only. | `data/player_state.py`, `web/routers/player_sync.py`, `web/static/player-sync.js`, `web/static/toddler-player.js`, `web/templates/watch.html` |
| Shared helpers: `KILL_DEFAULT_SEC` in `data/playback_stop.py`, `utils.add_bonus_minutes`, `playable_videos` and `bedtime_on` in `web/playback.py`. `skip_random` uses `playable_videos`, so bedtime mode, limits and spent categories apply. | `utils.py`, `bot/timelimits.py`, `web/playback.py` |
| HA custom integration, Lovelace card and HACS files. | `homeassistant/` |
| Prod: Docker secret `ha_token` from `prod/secrets/ha_token` (gitignored). | `prod/docker-compose.prod.yml`, `.gitignore` |

Notes:
- `player-sync.js` is never cached by the service worker, like the toddler files, and is loaded with a `?v=` hash.
- A skip from HA opens the video through the normal `/toddler/play/<id>` path, so every check is the same as a tap.
- Category budgets (learning, fun) are per-profile sensors in HA, off by default, not server sensors.
- The HA tests use Home Assistant's own `aioclient_mock`, not `aioresponses` (it does not work with current aiohttp).

# Bedtime mode (branch `feat/bedtime-mode`)

| Change | Where |
|---|---|
| `/bedtime`, `/bedtime HH:MM`, `/bedtime off` (admin only, Signal and Telegram, same handler path as `/timer`). Stored in the global `bedtime` setting; unset means 18:30. Replies show the time in London time. Listed in `/help` and `docs/bot-commands.md` (there is no `docs/telegram-commands.md`). | `bot/stops.py`, `bot/core.py`, `bot/commands.py`, `data/bedtime.py` |
| In bedtime mode every toddler list shows only approved videos whose title or description holds a bedtime word: home, shuffle, channels, channel videos, search, the play endpoint and its suggestions. It is enforced in `playable_videos()` and `_approved()`, not in JS. No match: the existing sleeping face. Search = the tile's matches AND the bedtime words. | `web/routers/toddler.py`, `web/bedtime_terms.py` |
| Tests set the default bedtime to off (autouse fixture), so they do not depend on the time of day. | `tests/conftest.py`, `tests/test_bedtime.py` |

Assumptions:
- Window: from bedtime, across midnight, to the morning start. The morning start is today's `schedule_start` (or its per-day override); with none set it is 06:00. The existing schedule is untouched: outside `schedule_start`..`schedule_end` the app still shows the sleeping face. Bedtime mode narrows what plays inside the open hours, so with `schedule_end` before bedtime it never shows.
- The catalogue stores no descriptions, so the list was chosen from titles only. The matcher also checks a `description` field when a video has one. Whole word or phrase, case-insensitive, optional s/es.
- Titles of the 152 approved videos had 4 hits: bedtime 3, bed 1, sleep 1 (one video can hold several). Dropped as false hits: night (Bonfire Night, Game Night), calm, moon, twinkle. Words with no hit today (sleepy, lullaby, goodnight, nap, vuggevise, god natt and others) stay, so new channels work.
- Not covered: a video with no sleepy word is hidden at bedtime even if it is calm. A video already open keeps playing until the player asks for the next one.

# Rebrand: KidSafe is now Watch (branch `claude/stoic-fermat-ofher5`)

| Change | Where |
|---|---|
| App name is **Watch** in every locale (the brand is not translated; Norwegian was "HjerneVakt"). Shown in the header, page titles, footer, bot messages, PWA name, iOS home-screen title, offline pages. | `i18n/locales/*.py`, `web/templates/base.html`, `web/templates/toddler_base.html`, `web/static/manifest.webmanifest`, `web/static/offline.html`, `web/static/service-worker.js` |
| New logo. Source kept at `docs/brand/watch-logo-source.webp`; `prod/make_pwa_icons.py` now builds the header logo, favicons, PWA and Apple icons from it. `brg-logo.png`, `brg-icon-512.png` and `logo.png` are removed. | `web/static/*.png`, `docs/brand/` |
| Palette from the logo: pastel mint `#9ef5bb` for the UI (buttons, cards, Educational, the time bar) and pastel lilac `#b48af2` for highlights (active and selected states, watch progress, Fun, avatar, focus rings). Warnings use pastel coral and amber. Background `#0e0d14`, the logo's own near-black. All colours are CSS variables in `:root`. | `web/static/style.css`, `web/static/toddler.css`, `web/static/offline.css`, `web/templates/watch.html`, `web/templates/index.html`, `web/templates/login.html` |
| Toddler mode uses the same mint and lilac pastels for card rings, buttons, progress and the scrubber. | `web/static/toddler.css` |
| Service worker caches renamed to `watch-static-v8` / `watch-runtime-v8`, so installed apps fetch the new icons and styles. | `web/static/service-worker.js` |
| Signal setup scripts name the device, profile and group "Watch" / "Watch approvals" for new setups. An existing group keeps its name until renamed in Signal. | `prod/signal_*.sh` |
| README rewritten for Watch: credits GHJJ123's BrainRotGuard, no donation link, no upstream image/Unraid shortcuts, new screenshots. Docs, licence (original notice kept) and runbook prose updated. | `README.md`, `docs/`, `LICENSE`, `PROD_RUNBOOK.md` |

Kept on purpose: `BRG_*` environment variables, Docker project/container/volume/network names (`brainrotguard`, `kidsafe-prod*`), branch names, the host path `/home/dc/KidSafe`, localStorage keys, and Python class names. Renaming them would break existing `.env` files, orphan the database and Signal volumes, or make every upstream merge conflict.

# Changes on branch `kidsafe-toddler` (base 65e3cc77)

## Task A: hardening (audit findings 1-5)

| # | Change | Where | Test |
|---|---|---|---|
| 1 | PINs are stored as salted scrypt hashes (stdlib, no new dependency). Old plaintext PINs are re-hashed on the first successful login. | `data/pinhash.py`, `data/video_store.py`, `web/routers/auth.py` | `tests/test_hardening.py` |
| 2 | Session cookie is `Secure`. Env `BRG_HTTPS_ONLY` (default on; `0` only for plain-HTTP tests). | `main.py`, `utils.py` | `test_env_flag`, `test_main_wires_https_only_flag` |
| 3 | Container runs as UID 999 via `USER`. `gosu` and `entrypoint.sh` removed. Compose adds `user`, `cap_drop: ALL`, `no-new-privileges`. For a bind-mounted DB dir run `chown -R 999:999 <dir>`. | `Dockerfile`, `docker-compose.yml` | `test_dockerfile_runs_non_root_without_gosu` |
| 4 | Port published as `127.0.0.1:8080:8080`. | `docker-compose.yml` | `test_compose_binds_localhost_and_non_root` |
| 5 | CSP has no `unsafe-inline`. Scripts use a per-request nonce, styles come from files. Added `frame-ancestors 'none'` and `form-action 'self'`. ko-fi.com removed from the CSP and the footer. Inline `style=` became `data-style=` and `onclick=` became `data-action=`, both applied by `static/csp-compat.js`. | `web/middleware.py`, `web/shared.py`, templates | `test_csp_*`, `test_templates_have_no_inline_handlers_styles_or_kofi` |

The Telegram message in `bot/commands.py` still carries a ko-fi link. It is text in a chat, not a page load.

### HTTPS behind `tailscale serve`
The app listens on `127.0.0.1:8080` only. Put Tailscale in front for HTTPS (not run or changed by this work):

```
tailscale serve --bg --https=443 http://127.0.0.1:8080
```

Uvicorn trusts `X-Forwarded-Proto/For` only from `BRG_FORWARDED_ALLOW_IPS` (default `127.0.0.1`). In Docker the host proxy reaches the container from the bridge gateway, so compose pins the network to `172.30.0.0/24` and sets `BRG_FORWARDED_ALLOW_IPS=172.30.0.1`. Keep `BRG_HTTPS_ONLY` on. Set `BRG_BASE_URL` to the `https://<machine>.<tailnet>.ts.net` URL.
Risk: if that subnet clashes with another Docker network, change both values together.

## Task B: toddler tablet view

- `/toddler`: big tiles with thumbnails, no titles, a play badge, 8 per page, big arrow buttons, one gear button. Black background, bright tiles, minimum 28px text. CSS grid: 4 columns in landscape, 2 in portrait. Shows a sleep icon when the daily limit is used or outside allowed hours.
- Default view: a profile with `toddler_mode = 1` is sent to `/toddler` from every page except `/toddler*`, `/watch/*` and the player's heartbeat/status/YouTube-script APIs. Search, requests, history, activity, avatar, profile switch, and `/login` are blocked until the gate is passed. The header search and avatar menu are hidden on the watch page.
- Gate (`/toddler/gate`, `web/gate.py`): step 1 maths, step 2 language. Both must be right to open settings for 10 minutes. Any mistake restarts at step 1.
  - Problems are made on the server. The answer is kept in server memory under a random single-use id (5 minute life). The cookie holds only the id and the step. The HTML never marks the right option.
  - Rate limit: 5 wrong answers per profile in 5 minutes gives a 429 with `Retry-After` for the rest of the window. A 30/minute IP limit also applies.
- `/toddler/settings` (after the gate): links to Library, Search, Requests, History, Activity, Switch profile, the current level, and a Lock button.
- Levels (per profile, `profiles.gate_level`, default 1):

| Level | Maths | Language |
|---|---|---|
| 1 | a + b, each 1-5, 4 choices | word, pick the picture (3) |
| 2 | a + b, each 1-9, 6 choices | word, pick the picture (4) |
| 3 | a - b, up to 10 | picture, pick the first letter (4) |
| 4 | a + b up to 24 | picture, pick the first letter (6) |
| 5 | small times table | picture, pick the first letter (6) |

- Admin controls (the parent's Telegram chat, or env):
  - `/child toddler <name> on|off`
  - `/child gate <name> <1-5>`
  - env `BRG_TODDLER_PROFILES=name1,name2` sets toddler mode at start
  - env `BRG_GATE_LEVEL=N` raises the minimum level for every profile
- DB: new columns `profiles.toddler_mode` and `profiles.gate_level`, added by the existing migration helper.

Limits: gate state is in process memory (one uvicorn worker; lost on restart, which only forces a new problem). Words are English. A gate pass lives in the signed cookie, so a copied cookie works until it expires (10 minutes).

## Verification
- Unit and integration tests: 360 pass (was 321), run in Docker (`python:3.11-slim`).
- Staging copy rebuilt with `security/refresh_staging.sh` (localhost port 18080, `BRG_HTTPS_ONLY=0`, toddler profile on): container runs as `appuser` (999), `/toddler` returns 200 with the new CSP.
- Not checked: a real tablet, a real browser CSP console (no violations were observed by running the pages, only by static tests), `tailscale serve` itself.
- SAST/SCA rerun: see "Fixes applied" in `SECURITY_AUDIT.md`.

# Branch `kidsafe-signal` (from kidsafe-toddler d10d14e)

Signal replaces Telegram for approvals and admin commands.

- `bot/signal_bot.py`: a Signal backend that reuses every Telegram handler unchanged. It supplies the small python-telegram-bot surface they use (`reply_text`, `send_message`, `send_photo`, callback queries, message edits) on top of signal-cli JSON-RPC (`POST /api/v1/rpc`, events by SSE `GET /api/v1/events`, resumes with `Last-Event-ID`).
  - MarkdownV2 becomes plain text. Inline buttons become single-use reply codes (`A 12`, `D 12`, `12 4`) that expire after 24 h.
  - Input is accepted only from the allow-list: Note to Self of the linked account, or direct messages from `BRG_SIGNAL_ADMIN`. Groups are ignored.
  - Replays are dropped (same timestamp, or older than 10 min), and each sender is limited to 20 messages a minute. Message text is never logged.
  - Thumbnails are not attached; the YouTube link is in the text.
- `bot/telegram_bot.py`: the command table moved to `_COMMANDS`, and the first-run setup hub moved to `_send_setup_hub_if_first_run()`. Both backends share them, and Telegram behaviour is unchanged.
- `main.py`: `BRG_NOTIFY_BACKEND=signal|telegram|none`, default `signal`. An unconfigured backend logs a warning and the app runs without chat. `config.py` checks Telegram settings only when Telegram is in use.
- `signal/Dockerfile`: signal-cli 0.14.11 native build, from the release tarball, with a pinned SHA-256 and signing-key check.
- `prod/docker-compose.prod.yml`: new `signal-cli` service and volume, plus an internal network and an egress network.
- `prod/signal_link.sh`: links signal-cli as a device and writes the QR as a PNG.
- `prod/backup.sh`: also backs up the signal-cli volume. `prod/status.sh`: shows signal-cli health and whether it is linked.
- Tests: `tests/test_signal_bot.py`, 7 tests. They cover the text conversion, config checks, allow-list and group filter, replay and rate limits, and reply codes. One end-to-end test runs against a fake signal-cli HTTP server (aiohttp): approve by code, refuse a replayed code, ignore strangers and groups, `/child toddler`, `/child gate`, `/child pin` (stored as a hash), and `/help`. A last test checks that the app starts with no backend. 367 tests pass.
- Staging-style test (throwaway project `kidsafe-signaltest`, synthetic data, then removed):
  - signal-cli was healthy as UID 1001 with a read-only root. Its port was not published, and its internal network had `internal=true`.
  - The app reached the daemon and served the web UI. `startLink` returned a `sgnl://linkdevice` URI, and qrencode made the PNG.
  - A send without a linked account failed cleanly (signal-cli error -32602).
  - The volume backup worked.
  - Two image problems were found and fixed: `/tmp` needed 256 MB and `exec`.
- Not done: linking to the real account, a real message round trip, and any change to prod.

## Signal: separate number + approvals group (it_53409768)

- Group support in `bot/signal_bot.py`, configured with `BRG_SIGNAL_GROUP_ID`.
  - Notifications go to the group.
  - A message is accepted only if its sender is in `BRG_SIGNAL_ADMIN` AND it was written in that group or as a direct message to KidSafe.
  - Every other group, and strangers inside the group, are ignored.
  - Rate limits now count per sender, so two parents do not share one limit.
  - The admin check also requires the sender to be on the allow-list.
- `prod/signal_register.sh` (`register`, `verify`, `status`) uses the daemon's JSON-RPC. The captcha and the code are read hidden from stdin and never stored.
- `prod/signal_make_group.sh` creates the group: KidSafe is the only admin, only admins can add members, and the invite link is off. The group id goes into `prod/.env`.
- `prod/rollback.sh` switches the app image (default `kidsafe-prod:rollback`) and waits for health.
- `prod/lib.sh` has new helpers: `sig_rpc`, `env_set`/`env_get`, `read_secret` and `is_e164`.
- Tests: 9 Signal tests, 369 in total, all pass. New ones:
  - group filter: allow-listed member OK, stranger in the group ignored, other group ignored;
  - group end to end with the fake daemon: the request goes to the group, a stranger and another group cannot approve, the partner approves, the code is then spent for the other parent, the other parent denies a second request, a command works in the group, and an admin DM gets its answer in the DM.
- Deploy:
  - Staging-style stack (throwaway, no account): both containers healthy with 0 restarts, toddler view 200, `listAccounts` returned `[]`.
  - Prod: backup, `update.sh` (gates 0/0), both containers healthy.
  - Smoke over the tailnet URL: toddler 200; a wrong gate answer was rejected and settings stayed locked; both right answers opened settings.
  - Rollback tested both ways.
- Not done: registration, group creation and a real message round trip. These wait for the captcha, the SMS code and the two admin numbers.

## Toddler home: six pages, random order (branch `kidsafe-signal`)

Request: "six pages of content on the main screen, think YouTube Kids, no infinite scroll, randomise the content upon each load."

Assumed reading (change it if wrong):
- `/toddler` shows the profile's approved videos as big tiles in at most 6 pages of 8 (`MAX_PAGES`, `PAGE_SIZE` in `web/routers/toddler.py`). That is 48 tiles at most.
- One page fills one tablet screen with no scrolling: 4 columns x 2 rows landscape, 2 x 4 portrait.
- The child moves with two big arrows, six big dots, a horizontal swipe, or the left/right keys. No infinite scroll, no "load more", no scroll-snap feed.
- The order is shuffled by the server on each load of `/toddler`. All 6 pages come in that one response, so they keep one order. A reload shuffles again.
- Fewer videos means fewer pages. With one page, arrows and dots are hidden. With none, the friendly empty state shows.
- Tiles keep no visible titles. The title stays as the `aria-label` for screen readers (as before).

How it works:
- `shuffled_pages(videos, seed)`: `random.Random(seed).shuffle`, cap, split. `_new_seed()` makes the seed; tests replace it.
- Without JavaScript: page 1 shows, and the arrows and dots are plain links `/toddler?page=N&seed=S`. The seed in the link keeps the same order. A bad seed or page is clamped or replaced. The seed only sets display order and gives no access.
- With JavaScript (`web/static/toddler.js`, a static file, no inline script): the arrows, dots, swipe and keys switch pages in place. The CSP is unchanged (`script-src 'self' 'nonce-...'`).
- Touch targets are at least 64px (arrows, gear, dots). Arrows and dots have `aria-label`s, the current dot has `aria-current`.
- Only `build_catalog` output is used (the profile's approved content, as before). The gate, its levels and the settings page are unchanged.
- Files: `web/routers/toddler.py`, `web/templates/toddler_home.html`, `web/static/toddler.css`, `web/static/toddler.js`, `tests/test_toddler.py`.

## Toddler player, end screen, gate on every adult route (added to the same item)

Player (`web/static/toddler.js`, `web/templates/_toddler_player.html`, `toddler_play.html`, `web/routers/toddler.py`):
- A tile tap opens a full-viewport layer inside the toddler home (not `/watch`). The iframe is created inside the tap handler, so the browser counts autoplay as user-started. The layer is `position: fixed; inset: 0`. The Fullscreen API (`requestFullscreen`, `webkit` prefix) is tried on top. If the device refuses, the fixed layer still fills the screen.
- Tile links are `/toddler/play/ID`. That route renders the same player as a page (deep link, reload, no-JS). Without JS the player cannot start, as YouTube needs script.
- The embed uses the same host as the normal watch page (`embed_host`, default youtube-nocookie) and the same iframe API proxy `/api/yt-iframe-api.js`. Parameters: `autoplay=1&controls=0&disablekb=1&fs=0&rel=0&iv_load_policy=3&modestbranding=1&playsinline=1&enablejsapi=1`. The iframe is sandboxed without `allow-popups` or `allow-top-navigation`, and a transparent shield covers it, so a tap cannot reach YouTube's title, logo or links.
- One huge Home button (top left, at least 64px). If autoplay is refused (or the video is paused), one giant play button shows. A tap on it starts the video and tries fullscreen.
- At the end the player is removed (no YouTube end card can show) and the end screen shows 6 tiles plus a Home button. Tapping a tile plays it the same way.
- `POST /toddler/api/play/ID` (CSRF header): checks that the video is in this profile's approved list, the time budget and allowed hours (same rules as `/watch`), counts the view, and sets the session "watching" id so the existing heartbeat works. The player sends the heartbeat every 10 s. A 403 or `remaining == 0` returns to the home, which then shows the sleep icon.
- `GET /toddler/api/next/ID`: up to 6 random approved videos, never `ID`, from the same approved list as the home (`_rng` is injectable for tests). Fewer than 6 others gives fewer tiles.

Gate (`web/middleware.py`, `web/helpers.py`, `web/templates/base.html`):
- For a toddler profile with the gate closed, every route outside `/toddler`, `/toddler/*`, `/static/*`, the heartbeat, the status poll and the two YouTube script proxies now redirects to `/toddler/gate` (APIs get 403). The old `/watch/` exception is gone. `/` goes to the toddler home, so the app icon does not land on the gate.
- The gate steps, levels, rate limits and server-side answers are unchanged. After the gate, adult mode lasts 10 minutes as before. In adult mode the header of every normal page shows "Back to toddler mode" (POST `/toddler/lock`, CSRF). The gear on the toddler home starts the gate.
- Non-toddler profiles are not affected.

CSP changes: none. `script-src 'self' 'nonce-...'` already covers `/static/toddler.js` and `/api/yt-iframe-api.js`; `frame-src` already lists youtube-nocookie. No inline script, `style=` or `on...=` was added (a test checks it).

Verification:
- Tests in Docker, no network: 399 pass (was 374).
- Staging copy, 60 synthetic approved + 5 pending videos: `/watch`, `/pending`, `/search`, `/history` redirect to `/toddler/gate`; `/` goes to `/toddler`; an unapproved id cannot be played; `/static/toddler.js` is served with the strict CSP. Headless Chromium driven over DevTools at 1280x800 and 800x1280 with a fake YT player object: a tile tap opens the layer, the URL stays `/toddler`, the iframe URL and sandbox are as above, the end screen shows 6 distinct tiles without the current video, Back closes the layer, nothing scrolls, no CSP violation was logged.
- NOT verified (no device, and no YouTube round trip from the test browser): real autoplay on iPad Safari and Android Chrome, real Fullscreen API behaviour, that YouTube really shows no end card or links, real thumbnails, swipe on a touch screen, the real `ENDED` event.
- Manual steps on the tablet (toddler profile):
  1. Open the toddler home and tap a tile. The video should start by itself, fill the screen, and show only a Home button.
  2. If it does not start, a big yellow play button should appear. Tap it. Check it then plays.
  3. Tap the video area and the corners. Nothing should open, and no YouTube title or logo should be tappable.
  4. Let a short video end. Six other tiles and a Home button should show, never the one just played. Tap one. Reload the home and check the order changes.
  5. Type `/watch/<an approved id>` in the address bar. You should land on the maths question.
  6. Pass the gate (maths, then word). Check the normal pages work for 10 minutes, the header shows "Back to toddler mode", and it returns to the toddler home.
  7. Rotate the tablet at each step.

Verification:
- Tests in Docker, no network: 382 pass (was 374; 8 new in `tests/test_toddler.py`: 6-page cap, 8 per page, random order per load, fixed seed, injectable seed, short content hides pages and dots, no "load more", only approved content, labels, CSP strict).
- Staging copy (`security/refresh_staging.sh`, `127.0.0.1:18080`) with 60 synthetic approved and 5 pending videos: `/toddler` gives 6 pages x 8 tiles, no pending ids, two loads give different orders, CSP header present. Screenshots with headless Chromium at 1280x800 and 800x1280: one page fills the screen, no scroll.
- Not checked: a real tablet, real thumbnails (synthetic tiles have none), swipe on a touch screen, a JS-off browser (checked by the markup only).

## Toddler player fix: full screen, autoplay, no page arrows (branch `kidsafe-signal`)

Cause of "opens at the bottom": the service worker pre-cached `/static/toddler.css` and served it stale-while-revalidate, so a tablet kept an old CSS without the `.tplayer` rules. The player layer was then a plain block after the tiles.

- Service worker (`web/static/service-worker.js`): `toddler.css` removed from the pre-cache, `toddler.css` and `toddler.js` are never served from cache, cache names bumped to `v5` (old caches are deleted on activate).
- Cache busting: `/static/toddler.css?v=HASH` and `/static/toddler.js?v=HASH` (`toddler_v` template global in `web/shared.py`, sha256 of both files).
- Layer: `position: fixed`, all four edges 0, `100vh` then `100dvh` then `100svh`, `z-index: 2147483647`, `touch-action: none`. While open, `html` and `body` get `overflow: hidden` and everything else on the page is `visibility: hidden`.
- Autoplay: the iframe is built inside the tap with `autoplay=1&mute=1&playsinline=1`. On ready: `playVideo()`, then `unMute()`. If still muted after 0.9 s, one giant speaker button shows and unmutes on tap. The YouTube API script is now fetched when `/toddler` loads. `requestFullscreen` is gone: the fixed layer is the full screen.
- Home: the back and forward arrow buttons are removed (markup, CSS, JS, tests). Swipe, arrow keys and the six dots stay. Dots are 88px tap targets. The gear is pushed right.
- CSP: no change. No inline script or style. `mute=1` is an iframe URL parameter only.
- Tests: 401 pass in Docker (`--network none`). New: no arrows, cache-busted URLs, fixed layer CSS, service worker excludes toddler files.
- Staging, headless Chromium, iPad UA, touch, 1024x768 and 768x1024, YouTube stubbed: tap a tile gives layer at (0,0) full viewport, `position: fixed`, scrollY 0, body overflow hidden, the layer is the top element at centre and all four corners, page content `visibility: hidden`, iframe `autoplay=1&mute=1&playsinline=1` with sandbox kept, 0 arrow buttons, 6 dots of 88x88, no CSP violation. Shots in `/home/dc/.kiro/crew/scratch/869091bd/shots/`.
- NOT verified (needs the real tablet): real autoplay and unmute on iPad Safari and Android Chrome, the real YouTube embed, whether the old service worker updates on the tablet (one reload is needed).

## Home-screen app: installable PWA (branch `kidsafe-signal`)

Request: KidSafe as a tablet app (iPad Safari "Add to Home Screen", Android Chrome "Install app") that opens on the toddler view.

- Manifest (`web/static/manifest.webmanifest`, served at `/manifest.webmanifest` as `application/manifest+json`, no login needed): name and short_name `KidSafe`, `start_url` `/toddler?source=pwa` (the marker tells an app launch from a browser visit), scope `/`, `display: standalone`, `display_override: [fullscreen, standalone]`, `orientation: any`, theme and background `#000000` (the toddler view), icons 192, 512 and a maskable 512. A toddler profile lands on the toddler home; any other profile is sent to `/` by the existing redirect.
- Icons: a smiling yellow face on black, drawn by `prod/make_pwa_icons.py` (Pillow, no outside assets): `icon-192.png`, `icon-512.png`, `icon-maskable-512.png` (face inside the safe zone), `apple-touch-icon.png` (180, opaque), `offline.png`.
- iOS: `toddler_base.html` and `base.html` carry `apple-mobile-web-app-capable`, status bar `black-translucent`, title `KidSafe`, `apple-touch-icon` 180 and `viewport-fit=cover`. `toddler.css` pads the body, the player's Home button and the end screen with `env(safe-area-inset-*)`.
- Service worker: same scope `/` and same rules (toddler.css/js never cached, navigations network-first, only `/static/*` and the manifest cached, no API, gate or video data). New: cache names `v6`; a failed or timed-out navigation shows `/static/offline.html` (a cloud with a cross and one big reload button, no text, no links; it reloads itself when the network returns) instead of the English text page, which stays as the last resort. The toddler pages now register the worker too (`/static/pwa.js`, a file, so no inline script); before, only the adult pages did.
- Standalone safety: no `target=_blank`, `window.open` or external link on any toddler page (a test checks this). Gate, player and settings have a Home link to `/toddler`; the settings page got a Home tile (it had only Lock). The adult gate is unchanged.
- CSP changes: none. `manifest-src 'self'` and `worker-src 'self'` were already present.
- Tests: `tests/test_pwa.py` (9), and the service worker test now expects `v6`.
- A tablet with the old worker needs one reload.

# Toddler player and home grid

- `/toddler` home: every playable video (up to 120) in one scrolling grid of 16:9 cards with rounded corners and a colored ring. The page arrows are gone. Cards show a red bar for how much has been watched. Thumbnails after the first 8 load lazily. Columns: 3 in landscape (4 at 1500px and wider), 2 in portrait, 1 on a narrow phone. The gear sits at the top right.
- Videos in a category whose daily budget is used up are left off the home grid, so a tap never lands on a time's-up page. With nothing left to play, home shows the sleep screen.
- One player for the whole visit (`web/static/toddler-player.js`). Tapping a card, or one of the suggestions, swaps the video into the same YouTube player on the same page instead of loading a new page. Browsers let a video start with sound only during or soon after a tap, or in a player a tap has already started; a new page loses both. The player is hidden, not removed, between videos.
  - The first video is created during the tap with `autoplay=1` and `allow="autoplay"`. If the browser only allows muted playback, a large speaker button appears at the top right; tapping it, or any tap on the video, turns the sound on.
  - YouTube's own controls are off (`controls=0`, `disablekb=1`, `fs=0`). A layer over the video takes taps: tap to pause, tap to play. It also stops taps reaching YouTube's links. Until a video has played once, taps go to the video itself, because iPad needs the first tap inside the player.
  - Paused or finished: a large play (or replay) button, a scrub bar with a big thumb, a home button, and 4 other videos along the bottom, two from the same channel when there are any.
  - The home button and the tablet's back gesture close the player.
  - The service worker cache is bumped (now v6) so tablets drop the old `toddler.css`, and the new script is pre-cached.
  - `GET /toddler/play/<id>` checks the video is approved (or from an allowlisted channel) and may play now, sets it as the video being watched, and returns the time left and 4 suggestions. The player starts loading during the tap and stops if the server refuses. The check shared with the regular watch page is in `web/playback.py`.
  - `/watch/<id>` for a locked toddler session redirects to `/toddler?v=<id>`, which opens the player. There was no tap on that page, so the browser may start it muted.
  - Time's up or outside hours: the sleep screen, then home (which shows bedtime). Watch time is reported every 10 seconds of play, on pause, when switching video and on leaving the page, and counts even with no limit set. Reports are held back rather than sent within 8 seconds of the previous one, which the server would ignore. The resume position is shared with the regular watch page.
- Channels: a TV button in the top bar, next to the gear, opens the child's channels (the profile's allowlisted channels). Each channel is one large tile showing up to 4 of its thumbnails, because there is no channel picture to use. Tapping a tile shows that channel's videos as cards; tapping a card plays it in the same player. These screens are drawn on the `/toddler` page, not loaded as new pages, so the one-player sound behaviour still holds.
  - `GET /toddler/channels` lists channels that have something to play now, sorted by name. `GET /toddler/channel?c=<key>` returns one channel's playable videos; a key that is not one of the profile's channels is a 404. Both answer `{"sleep": true}` at bedtime.
  - Each screen is a history entry: the back gesture steps back, the player's home button returns to the screen the video was opened from, and the house in the top bar goes back to the home grid.
- A parent who has passed the gate still gets the regular watch page.
- Tests: 14 new in `tests/test_toddler.py` (channels: the button, the list and its thumbnails, one channel's videos and unknown keys, bedtime, toddler profiles only; home cards and lazy loading, `/watch` link opens the toddler player, the play endpoint: suggestions and heartbeat, refusals, out of time, time left; parent gets the regular player, a spent category is hidden, suggestion picking).
- Checked in a desktop browser at tablet sizes, landscape and portrait, with a stand-in for the YouTube player: one player is created and reused for suggestions and later cards, tap to pause, suggestions, scrubbing, replay, the sound button when muted, home button and back gesture, heartbeats accepted for each video, `/watch` links, and time running out. Not checked: real YouTube playback, whether real browsers allow sound, or a real iPad or Android tablet.


# Merge of origin/main 4fcd7ee into `kidsafe-signal` (decisions)

The user's commit 4fcd7ee (own toddler player, card grid home) was written without our seven local commits. Rules used:
- **Theirs** for the toddler home layout and player UX: scrolling 16:9 card grid with progress bars (our six pages, random order, dots, swipe and our in-view overlay player are gone), their player with tap to pause, scrub bar, big play/replay, home button and 4 suggestions.
- **Ours** for security and platform: adult gate on every normal route for toddler profiles, strict CSP, service worker rules, PWA, safe-area, gitleaks gate, Signal, upstream sync.
- The player is served at `/toddler/play/<id>`, not `/watch/<id>`. A locked session still gets the parent gate on `/watch` (ours). Cards and suggestions link to `/toddler/play/`. The route plays only this profile's approved videos, inside hours and budgets (`_playable`), and shows no adult UI. `web/routers/watch.py` is unchanged from ours (their toddler branch there is not needed).
- Their inline `<script nonce>` moved to `web/static/toddler_watch.js` (settings via `data-*` on `#tplayer`). No inline script or style, no `unsafe-inline`. `toddler_v` hash covers it (`?v=`). The service worker never caches `toddler.css` or `toddler_watch.js`.
- Autoplay (from f9dafe3) added to their player: iframe `autoplay=1&mute=1&playsinline=1`, a big speaker button to unmute, fixed full-viewport layer (`100dvh`, top z-index), safe-area padding. Change: the player is started by page load after the tap, no longer inside the tap on an overlay.
- Removed with our design: `toddler.js`, `_toddler_player.html`, `toddler_play.html`, `/toddler/api/play`, `/toddler/api/next`. Tests dropped for these: six pages cap, seeded random order, dots, overlay register/CSRF, six-video end screen. Tests kept: gate on all routes, cache busting and fixed layer (rewritten for the new player), service worker, PWA. New: player has no adult UI, refuses unapproved ids.

# Merge of origin/main 62761ae into `kidsafe-signal` (decisions)

The user's commit 62761ae (one player for the whole visit) replaces the `/toddler/play/<id>` page player. Rules used:
- **Theirs** for the toddler UI and player: the player lives in `toddler_home.html` and `web/static/toddler-player.js`, cards open it in place, `/toddler/play/<id>` is a JSON endpoint. Dropped (replaced by theirs): our `toddler_watch.js`, `toddler_watch.html` and our unmute speaker button (their `.tp-sound` button does it), our `.tp-speaker` CSS.
- **Ours** for security and platform: adult gate on every normal route (so `/watch/<id>` for a locked toddler goes to the gate, not to their `/toddler?v=` redirect); the play endpoint plays only this profile's approved videos (`_playable`, no YouTube lookup, no auto-approve), inside hours and budgets (`time_left_for`); no inline script or style; service worker does not cache `toddler.css` or `toddler-player.js` (cache bumped to v7, their precache of both removed); `?v=` hash on `toddler-player.js`; safe-area padding, `100dvh`, focus outlines.
- Their player starts muted-or-not inside the tap, has `playsinline=1`, sandboxed iframe and a sound button when muted: no fallback from us was needed.

## `/update` from chat

- `/update` (admins only) queues `prod/update.sh` on the host and sends the result to the admin chat when it finishes: ok, stopped by the scan gate, rolled back, or failed, with the last log lines. `bot/prod_update.py`.
- The container only drops a request file in `prod/requests` (mounted at `/app/requests`, `BRG_UPDATE_DIR`). `prod/update_runner.sh`, run every minute on the host, runs the update. One at a time; logs in `prod/logs`.
- Setup: `PROD_RUNBOOK.md`, "Update from chat". Tests: `tests/test_prod_update.py`.

## Signal only, ApprovalBot, friendlier messages

- **Telegram removed.** Signal is the only chat backend (`BRG_NOTIFY_BACKEND=signal` or `none`). `python-telegram-bot` and `telegramify-markdown` are no longer dependencies. The handlers build plain `Button`/`Keyboard` objects (`bot/ui.py`); the shared code moved from `bot/telegram_bot.py` to `bot/core.py`. A `telegram:` section in `config.yaml` is ignored with a warning; `BRG_BOT_TOKEN`, `BRG_ADMIN_CHAT_ID` and `BRG_TELEGRAM_API_URL` are ignored.
- **ApprovalBot.** At startup the bot sets its Signal profile name (`BRG_SIGNAL_NAME`, default `ApprovalBot`) so chats stop showing "Unknown". It is set again only when the name changes.
- **Requests look like a card.** The video thumbnail is attached as a picture, the title is bold, channel and length share one line, and the link appears once. The heading is "Mia wants to watch" (or "New video request" with one child).
- **Text styles.** The bot's light markdown (`**bold**`, `_italic_`, `` `code` ``, links) becomes Signal bold/italic/monospace (`bot/textfmt.py`); titles with `*` or `_` come through unchanged.
- **The request is edited, not repeated.** Choosing an option edits the original message to show the outcome ("Approved as Fun") and the next choices (Revoke, Move to Educational), plus a short confirmation naming the video. Signal allows edits for 24 hours and 10 times; after that a new message is sent.
- **Reply codes** are listed as "Reply with a code:", one per line, with the code in bold.
- **Wording.** "Edu" is "Educational" everywhere, and "Entertainment" is "Fun", so each category has one name. Buttons read "Approve as Educational", "Allow the whole channel as Fun", "Block the channel". Status lines are sentence case instead of capitals ("Denied, and the channel is blocked").
- Docs: `docs/telegram-commands.md` is now `docs/bot-commands.md` (the `/help` link follows). Tests: `tests/test_signal_bot.py`, `tests/test_approval_buttons.py`, `tests/test_config.py`.

## Channel logos in the toddler channels view

- Each channel tile shows the channel's logo, round, in the centre of its thumbnail collage, ringed in the tile's colour. If a channel has no logo, or it fails to load, the tile is the collage alone, as before.
- The logo is read from the channel page yt-dlp already fetches for the channel cache (`channel_avatar()` in `youtube/extractor.py`: the "avatar_uncropped" thumbnail, else the largest square one, resized to 240 px). Only https URLs on `yt3.googleusercontent.com` / `yt3.ggpht.com` are used; both hosts were added to the CSP `img-src`.
- Channels found only through the search fallback (no channel id) have no logo.
- Tests: `test_channels_carry_the_channel_logo`, `test_channel_avatar_from_channel_page` in `tests/test_toddler.py`.

## Choices as Signal polls

- Every bot menu with 2 to 10 choices now comes as a one-answer Signal poll under the message (the approval request's poll question is the video title). Tapping an option does what the reply code did; the first vote decides, the bot closes the poll, edits the message to show the outcome and sends the next choices as a new poll.
- Only votes from `BRG_SIGNAL_ADMIN` numbers count, in the chat the poll was sent to (the group, a direct message, or the linked phone's own votes); votes on polls the bot did not create, cleared votes and votes on closed polls are ignored.
- Menus with one choice or more than 10 keep reply codes. If creating a poll fails, the codes are sent instead. `BRG_SIGNAL_POLLS=0` turns polls off.
- Code: `bot/signal_bot.py` (`extract_admin_vote`, `ReplyCodes.set_poll`/`resolve_vote`, `SignalBot.dispatch_vote`), `Keyboard.question` in `bot/ui.py`. Tests: the poll tests at the end of `tests/test_signal_bot.py`.

## No follow-up poll after a decision

- Approving from a request no longer offers a second poll (Revoke / Move). The edited request ends with the commands instead: `Revoke: /revoke_<id>` and `Move to Fun: /fun_<id>` (or `/edu_<id>`).
- New commands `/edu_<id>` and `/fun_<id>` move an approved video to that category (`_cmd_setcat` in `bot/commands.py`). `/revoke_<id>` now also refreshes the child's view straight away, and replies in plain text.
- Tests: `tests/test_approval_buttons.py`, `test_request_comes_with_a_poll_and_a_vote_decides` in `tests/test_signal_bot.py`.

## Toddler shuffle button, gate tile, README

- A big round yellow button under the toddler home grid swaps in new videos. It sends the ids on screen to `GET /toddler/shuffle?seen=...`, which returns the playable videos in random order, those not on screen first (up to 120). Bedtime answers `{"sleep": true}` and the page reloads to the sleep screen; a profile not in toddler mode gets 404. The button spins while loading, is hidden in the channels views and at bedtime, and the grid scrolls back to the top.
- `/toddler/settings`: the brain tile became a labelled, non-button "Gate difficulty" panel showing the level and the `/child gate <name> 1-5` command that changes it.
- README: new section "What Watch Adds to BrainRotGuard".
- Tests: 2 new in `tests/test_toddler.py`. Checked in a browser at tablet size: the order changes, the button hides in the channels view, the settings panel reads correctly.

## `/timer` and `/kill`

- `/timer 5m` (also `90s`, `1h`, `1h30m`, a bare number of minutes; up to 24h): videos stop for every child when it goes off and stay off until the next local midnight, so another tap doesn't start a new one. `/timer` shows it, `/timer off` cancels it or lifts the stop.
- `/kill [duration]` (default 30 min): the whole web front end closes for every child. Pages answer 503 with a sleeping face and "Videos are off. Back at HH:MM." and reload themselves; APIs and the toddler view's JSON answer 403 `sleep`, so a playing video stops at the next heartbeat (about 10 s). `/kill status`, `/kill off`. Static files, the manifest and the service worker stay reachable. The bot keeps running; the whole service is not stopped because ApprovalBot lives in the same process.
- Both are global settings (`stop_timer_at`, `stop_timer_until`, `paused_until`, epoch seconds), so they survive a restart. Logic in `data/playback_stop.py`, commands in `bot/stops.py`, the pause in `PinAuthMiddleware`.
- A running timer counts as a time budget: `/toddler/play` and the heartbeat return the smaller of the budget and the timer, so both players count down to it locally. Once it has gone off: toddler home shows bedtime, play/shuffle/channels answer sleep, `/watch` shows "Time's up for today", the heartbeat answers 403.
- Regular watch page: the play-time counter now runs with no daily limit too, so heartbeats are sent and a stop reaches the page. Side effect: watch time on that page is now recorded with no limit set (before, nothing was sent). The "Time's Up" overlay is now always on the page.
- Tests: `tests/test_playback_stop.py` (23). Checked in a browser with a stand-in YouTube player: a 12 s timer stopped the toddler video at 11 s and home showed bedtime; `/kill` stopped a playing toddler video in 7.5 s and showed the closed screen; on the regular watch page a timer set mid-video was picked up by the heartbeat and stopped it at 14.4 s of 15.

## Toddler player: play/pause button by the scrub bar

- A round white play/pause button now sits to the left of the scrub bar. It shows play when paused and replay when the video has finished, and is labelled for screen readers. Tapping the video and the big centre button work as before. Like the scrub bar, it is shown only while the video is paused or finished.
- Checked in a browser at tablet size, landscape and portrait, with a stand-in YouTube player: pause by tapping the video, play from the new button, the big button still works, and replay after the end.

## Fix: the gear skipped the parent gate after a parent visit

- After the puzzle was solved, the gate stayed open for 10 minutes unless the padlock tile was tapped. Leaving settings by the Home tile (or reopening the home-screen app) went back to the toddler grid with the gate still open, so for the rest of those 10 minutes the child's gear went straight into settings.
- Now loading the toddler home (`/toddler`) always closes the gate. The parent's own pages (library, search, watch) still keep it open for 10 minutes.
- Test: `test_going_home_locks_the_gate_again`.

## Bigger "Back to toddler mode" button

- On a toddler profile's grown-up pages (after the gate), "Back to toddler mode" is now a big floating lilac button with a house icon in the bottom-right corner (72 px tall; 64 px on phones), instead of a small button in the header. It still locks the gate and returns to the toddler grid. Pages get extra bottom padding so nothing ends up under it.
- Checked in a browser on the home and watch pages at iPad landscape, iPad portrait and phone sizes; after tapping it the gear asks for the puzzle again.

## `/top`: most watched channels and videos

- `/top` (last 7 days), `/top <N>` (up to 180 days, how long watch history is kept), `/top today`, `/top month`. Per child, with the usual child picker when there are several. Ranks by minutes watched from the watch log: total for the period, the top 10 channels (minutes, how many of their videos) and the top 10 videos (channel, minutes). Days follow the configured time zone.
- `VideoStore.get_top_watched(start_utc, end_utc, profile_id, limit)` returns (channels, videos, total minutes); channels are grouped by channel id, or by name when there is none.
- Open counts (`videos.view_count`) are lifetime totals, not per period, so they are left out.
- Tests: `tests/test_top.py` (4).

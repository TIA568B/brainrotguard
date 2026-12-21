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

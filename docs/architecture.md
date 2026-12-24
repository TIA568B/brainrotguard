# Architecture

Watch is a fork of [BrainRotGuard](https://github.com/GHJJ123/brainrotguard) by GHJJ123. The two diagrams below come from the original design. They show Telegram where Watch now uses Signal, and they do not show the toddler view, bedtime mode or Home Assistant. The text on this page is current.

<img src="architecture.png" alt="Original BrainRotGuard architecture diagram: FastAPI web routes, API endpoints, a chat bot, SQLite database, and external services. Watch uses Signal instead of Telegram." width="900">

## Request Flow

<img src="request-flow.png" alt="Original sequence diagram of the request and approval flow between kid tablet, FastAPI server, chat bot, and parent phone. In Watch the chat is Signal." width="900">

In Watch:

1. The child asks for a video. The web app looks it up with yt-dlp and stores a pending request.
2. The bot sends the parent a Signal message with the thumbnail, title, channel and length, and a poll.
3. A listed admin votes. The first vote decides. The message is edited to show the result.
4. The child's page sees the change (it polls every 3 seconds) and plays the video.

## Parts

| Part | Where | Job |
|------|-------|-----|
| Web app (FastAPI) | `web/` | Pages, PIN login, toddler view, player, PWA files, HA API. Routers are in `web/routers/`. |
| Chat bot | `bot/` | Commands and approvals. `bot/signal_bot.py` maps the bot onto signal-cli. |
| signal-cli | `signal/`, `prod/docker-compose.prod.yml` | Signal JSON-RPC daemon. Only the app can reach it (internal network, no login on its API). |
| Data | `data/` | SQLite: videos, profiles, settings (`video_store.py`, `child_store.py`). Bedtime, stop timers and player state have their own modules. |
| YouTube | `youtube/` | yt-dlp search and metadata. No API key. |
| Language | `i18n/` | English and Norwegian text. |
| Home Assistant integration | `homeassistant/` | Custom integration and card. Published to the `hawatch` repository by `homeassistant/publish.sh`. |
| Ops | `prod/`, `security/` | Update, backup, rollback and Signal scripts. Scans and upstream sync. |

The chat backend is chosen by `BRG_NOTIFY_BACKEND`: `signal` (default) or `none`.

## Toddler view

A profile in toddler mode (`/child toddler <name> on`) gets `/toddler` as its home.
- Cards come from `playable_videos()` in `web/playback.py`. It applies time limits, spent categories, the schedule, `/timer`, `/kill` and bedtime mode. The same function feeds the home grid, shuffle, channels, search and the play page, so the rules are enforced on the server, not in JavaScript.
- One player page (`web/static/toddler-player.js`) stays loaded for the visit.
- Search is a fixed set of 18 emoji tiles (`web/search_terms.py`), 12 per screen.
- The parent gate (`web/gate.py`) guards every adult page. It asks a sum, then a word or letter match, at level 1 to 5. Gate state is in memory.
- `web/static/service-worker.js` and `offline.html` give the installable app and its offline screen. The toddler files are never cached by the service worker.

## Bedtime mode

`data/bedtime.py` holds the window: from the bedtime setting (default 18:30), across midnight, to the morning start. `web/bedtime_terms.py` holds the sleepy words. In the window, `playable_videos()` keeps only videos with one of them.

## Player link (Home Assistant)

The child's player page posts its state (video, playing or paused, position) to `POST /api/player/sync` every 3 seconds and on each change (`web/static/player-sync.js`). The server keeps it in memory in `data/player_state.py`; titles and thumbnails are read from the database, never from the request. The reply can carry one command from Home Assistant (`pause`, `play`, `skip`), which the page acknowledges and obeys. Home Assistant talks to `GET /api/ha/state` and `POST /api/ha/command` with a bearer token, outside the profile session and the PIN. Watch time is still counted only by the heartbeat, so the link cannot grant time. See [home-assistant.md](home-assistant.md).

## Security

- Headers and a strict Content Security Policy come from `web/middleware.py`. PINs are salted scrypt hashes (`data/pinhash.py`).
- The container runs as a non-root user. The port listens on localhost in prod, behind `tailscale serve` or another HTTPS proxy.
- Scans and the upstream sync are in the [README](../README.md#security-tooling).

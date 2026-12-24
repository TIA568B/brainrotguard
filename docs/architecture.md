# Architecture

## System

```mermaid
flowchart LR
    Kid["Child's tablet<br/>(browser or installed app)"]
    Parent["Parent's phone<br/>(Signal)"]
    HA["Home Assistant"]
    subgraph Host["Your server"]
        Web["Watch web app<br/>(FastAPI)"]
        Bot["ApprovalBot<br/>(bot/signal_bot.py)"]
        DB[("SQLite")]
        YT["yt-dlp"]
        SC["signal-cli<br/>(JSON-RPC, internal network)"]
    end
    YouTube["YouTube"]
    SignalNet["Signal service"]

    Kid -->|"pages, search, requests"| Web
    Web --> DB
    Web --> YT
    YT -->|"search, metadata"| YouTube
    Kid -->|"embedded player"| YouTube
    Web --> Bot
    Bot --> DB
    Bot --> SC
    SC <--> SignalNet
    SignalNet <--> Parent
    HA -->|"/api/ha/ with bearer token"| Web
```

## Request flow

```mermaid
sequenceDiagram
    participant K as Child's tablet
    participant W as Watch web app
    participant B as ApprovalBot
    participant S as signal-cli
    participant P as Parent's phone

    K->>W: Search for a video
    W-->>K: Results (yt-dlp)
    K->>W: Request a video
    W->>B: New pending request
    B->>S: Message with thumbnail, title, channel, length, poll
    S->>P: Signal message and poll
    P->>S: Vote (Approve as Educational, Approve as Fun, Deny, ...)
    S->>B: Vote received
    B->>W: Store the decision
    B->>S: Edit the message to show the result
    K->>W: Poll status every 3 seconds
    W-->>K: Approved: play the video
```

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
| Ops | `prod/`, `security/` | Update, backup, rollback and Signal scripts. Security scans. |

The chat backend is chosen by `BRG_NOTIFY_BACKEND`: `signal` (default) or `none`.

## Toddler view

A profile in toddler mode (`/child toddler <name> on`) gets `/toddler` as its home.
- Cards come from `playable_videos()` in `web/playback.py`. It applies time limits, spent categories, the schedule, `/timer`, `/kill` and bedtime mode. The same function feeds the home grid, shuffle, channels, search and the play page, so the rules are enforced on the server, not in JavaScript.
- One player page (`web/static/toddler-player.js`) stays loaded for the visit. Every Home button returns to the main grid and loads a new set of videos; the tablet's back gesture steps back one screen.
- Search is a fixed set of 18 emoji tiles (`web/search_terms.py`), 12 per screen.
- The parent gate (`web/gate.py`) guards every adult page. It asks a sum, then a word or letter match, at level 1 to 5. Gate state is in memory.
- `web/static/service-worker.js` and `offline.html` give the installable app and its offline screen. The toddler files are never cached by the service worker.

## Bedtime mode

`data/bedtime.py` holds the window: from the bedtime setting (default 18:30), across midnight, to the morning start. `web/bedtime_terms.py` holds the sleepy words. In the window, `playable_videos()` keeps only videos with one of them.

## Player link (Home Assistant)

The child's player page posts its state (video, playing or paused, position) to `POST /api/player/sync` every 3 seconds and on each change (`web/static/player-sync.js`). The server keeps it in memory in `data/player_state.py`; titles and thumbnails are read from the database, never from the request. The reply can carry one command from Home Assistant (`pause`, `play`, `skip`), which the page acknowledges and obeys. Home Assistant talks to `GET /api/ha/state` and `POST /api/ha/command` with a bearer token, outside the profile session and the PIN. Watch time is counted only by the heartbeat, so the link cannot grant time. See [home-assistant.md](home-assistant.md).

## Security

- Headers and a strict Content Security Policy come from `web/middleware.py`. PINs are salted scrypt hashes (`data/pinhash.py`).
- The container runs as a non-root user. The port listens on localhost in prod, behind `tailscale serve` or another HTTPS proxy.
- The scans are in the [README](../README.md#security-tooling).

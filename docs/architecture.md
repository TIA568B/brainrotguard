# Architecture

<img src="architecture.png" alt="Watch architecture diagram showing FastAPI web routes, API endpoints, Telegram bot commands, SQLite database, and external services" width="900">

## Request Flow

<img src="request-flow.png" alt="Sequence diagram showing the video request and approval flow between kid tablet, FastAPI server, Telegram bot, and parent phone" width="900">

## Player link (Home Assistant)

The child's player page posts its state (video, playing or paused, position) to `POST /api/player/sync` every 3 seconds and on each change (`web/static/player-sync.js`). The server keeps it in memory in `data/player_state.py`; titles and thumbnails are read from the database, never from the request. The reply can carry one command from Home Assistant (`pause`, `play`, `skip`), which the page acknowledges and obeys. Home Assistant talks to `GET /api/ha/state` and `POST /api/ha/command` with a bearer token, outside the profile session and the PIN. Watch time is still counted only by the heartbeat, so the link cannot grant time. See [home-assistant.md](home-assistant.md).

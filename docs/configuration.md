# Configuration Reference

All configuration lives in two files:

**`.env`** — your secrets and server settings (never share this file):
```
BRG_PIN=1234
BRG_BASE_URL=http://192.168.1.100:8080
BRG_TIMEZONE=Europe/London
BRG_NOTIFY_BACKEND=signal
BRG_SIGNAL_ACCOUNT=<bot number, E.164>
BRG_SIGNAL_ADMIN=<admin number or Signal UUID>,<another>
```
Telegram settings (`BRG_BOT_TOKEN`, `BRG_ADMIN_CHAT_ID`, a `telegram:` section) are ignored. Signal is the only chat backend.

**`config.yaml`** — app behavior (references `.env` variables via `${VAR}` syntax):
```yaml
app:
  locale: en             # UI/bot language: en or nb
  time_format: locale    # locale default, or force 12h / 24h time display
  log_level: info        # debug, info, warning, or error

web:
  host: 0.0.0.0         # listen on all network interfaces
  port: 8080             # web UI port
  poll_interval: 3000    # how often pending page checks for updates (ms)
  pin: ${BRG_PIN}        # optional — remove this line to disable PIN
  embed_host: https://www.youtube-nocookie.com  # or https://www.youtube.com — see below

youtube:
  search_max_results: 50         # max results per search
  channel_cache_results: 200     # videos to cache per allowed channel
  channel_cache_ttl: 1800        # seconds between channel refreshes (default 30 min)
  ydl_timeout: 30                # seconds — max time for a single yt-dlp operation

database:
  path: db/videos.db

watch_limits:
  daily_limit_minutes: 120       # 0 = unlimited (global fallback when no category limits set)
  timezone: America/New_York     # your local timezone (BRG_TIMEZONE). Schedules, limits and bedtime use it
  notify_on_limit: true          # notify parent when limit is hit
```

### Language and Time Format

Language and time display are configured under the `app:` section:

- `locale` sets the language used by both the web UI and the Signal bot
- `time_format` controls how times are rendered in schedules, status messages, and other time-related labels

Supported canonical locales:

- `en` — English
- `nb` — Norwegian Bokmal

`locale` is normalized on load, so common variants such as `en-US`, `en_GB`, `nb-NO`, and `no` resolve to the supported internal locale automatically.

Supported time format values:

- `locale` — use the locale default
- `12h` — force 12-hour time
- `24h` — force 24-hour time

When `time_format` is set to `locale`, English defaults to 12-hour time and Norwegian defaults to 24-hour time.

For contributors adding another language, see the locale guide in [`i18n/locales/README.md`](../i18n/locales/README.md).

### Player Embed Origin

`web.embed_host` (env var `BRG_EMBED_HOST`) controls which origin the YouTube player iframe loads from:

- `https://www.youtube-nocookie.com` — the default. Keeps `www.youtube.com` out of the DNS allowlist entirely, so DNS-level blocking (see [setup.md](setup.md#dns-blocking-optional-second-layer)) stays effective.
- `https://www.youtube.com` — drops DNS enforcement (playback needs `www.youtube.com` whitelisted, and DNS can't tell an embedded player apart from a browser tab on that domain) but keeps the signed-in Google session, which avoids YouTube's "confirm you're not a bot" wall on embedded playback.

Any other value falls back to the nocookie default. This setting requires v1.32.0 or later — earlier images don't have the `embed_host` field and will reject it with a `TypeError` if set in `config.yaml`.

### Home Assistant API

`web.ha_token` is not a `config.yaml` key. The token comes from the file named in `BRG_HA_TOKEN_FILE` (a Docker secret, for example `/run/secrets/ha_token`), or from `BRG_HA_TOKEN` for development only. With no token, or one shorter than 32 characters, `/api/ha/` answers 404. See [home-assistant.md](home-assistant.md).

### Category Time Limits

Category limits are managed via bot commands, not config files. They're stored in the SQLite database:

- `/time edu 120` — 120 minutes/day for educational content
- `/time fun 60` — 60 minutes/day for entertainment content
- `/time edu off` — unlimited educational content
- `/time fun off` — unlimited entertainment content

When category limits are set, they replace the global `daily_limit_minutes`. When neither category limit is set, the global limit applies as a fallback.

Channels are tagged when allowlisted (`/channel allow @handle edu`) or recategorized later (`/channel cat <name> edu`). Individual videos are tagged during approval (Approve as Educational / Approve as Fun) or toggled after approval.

If you skip `config.yaml` entirely, everything falls back to environment variables:

| Variable | Description | Default |
|----------|-------------|---------|
| `BRG_NOTIFY_BACKEND` | `signal` for approvals by Signal, `none` for no chat bot | `signal` |
| `BRG_SIGNAL_URL` | signal-cli JSON-RPC daemon | `http://signal-cli:8080` |
| `BRG_SIGNAL_ACCOUNT` | The bot's Signal number (E.164) | — (no bot) |
| `BRG_SIGNAL_ADMIN` | Comma list of numbers (E.164) or Signal UUIDs (for people who hide their number) allowed to approve and run commands | the account |
| `BRG_SIGNAL_GROUP_ID` | Approvals group (base64 id) | — (direct messages) |
| `BRG_SIGNAL_NAME` | Profile name the bot shows in Signal | `ApprovalBot` |
| `BRG_SIGNAL_POLLS` | `0` to offer choices as reply codes instead of Signal polls | `1` |
| `BRG_WEB_HOST` | Web server bind address | `0.0.0.0` |
| `BRG_WEB_PORT` | Web server port | `8080` |
| `BRG_PIN` | Web UI access PIN (empty = no auth) | — |
| `BRG_POLL_INTERVAL` | Pending page poll interval (ms) | `3000` |
| `BRG_LOCALE` | UI/bot language (`en` or `nb`) | `en` |
| `BRG_TIME_FORMAT` | Time display format (`locale`, `12h`, `24h`) | `locale` |
| `BRG_YOUTUBE_MAX_RESULTS` | Max search results | `50` |
| `BRG_BASE_URL` | LAN URL for links in chat messages (e.g. `http://192.168.1.100:8080`) | — |
| `BRG_EMBED_HOST` | Player iframe origin (`https://www.youtube-nocookie.com` or `https://www.youtube.com`) — see [Player Embed Origin](#player-embed-origin) | `https://www.youtube-nocookie.com` |
| `BRG_DB_PATH` | SQLite database path | `db/videos.db` |
| `BRG_TIMEZONE` | Time zone for schedules, limits and bedtime (for example `Europe/London`) | `America/New_York` |
| `BRG_DAILY_LIMIT_MINUTES` | Global daily limit, 0 = unlimited | `0` (the example `config.yaml` sets 120) |
| `BRG_NOTIFY_ON_LIMIT` | Tell the parent when the limit is hit | `true` |
| `BRG_SHORTS_ENABLED` | Show YouTube Shorts | `false` |
| `BRG_CHANNEL_CACHE_RESULTS` | Videos cached per allowed channel | `200` |
| `BRG_CHANNEL_CACHE_TTL` | Seconds between channel refreshes | `1800` |
| `BRG_YDL_TIMEOUT` | Seconds for one yt-dlp call | `30` |
| `BRG_LOG_LEVEL` | `debug`, `info`, `warning`, `error` | `info` |
| `BRG_SESSION_SECRET` | Key for session cookies | made at start |
| `BRG_HTTPS_ONLY` | Mark cookies secure (use `0` only for plain HTTP on a LAN) | `1` |
| `BRG_FORWARDED_ALLOW_IPS` | Proxy addresses whose forwarded headers are trusted | `127.0.0.1` |
| `BRG_TODDLER_PROFILES` | Comma list of profile names set to toddler mode at start | — |
| `BRG_GATE_LEVEL` | Lowest parent-gate level (1 to 5) for every profile | — |
| `BRG_HA_TOKEN_FILE` | File holding the Home Assistant API token (a Docker secret). See [home-assistant.md](home-assistant.md) | — (API off) |
| `BRG_HA_TOKEN` | The token itself, for development only | — |
| `BRG_UPDATE_DIR` | Folder where `/update` leaves a request for the host runner | — (`/update` says "not set up") |

## Adding a search term

The toddler view's Search screen shows one emoji tile per term. To add one:

1. Add a `SearchTerm(...)` line to `SEARCH_TERMS` in `web/search_terms.py`: an id (lower case, `[a-z0-9-]+`), an emoji, a label and the matching words (English and Norwegian). A video matches when its title or channel name holds one of the words as a whole word (a trailing `s` or `es` is allowed).
2. Add the Norwegian label to `i18n/locales/nb.py`.
3. Run `pytest tests/test_toddler.py`. The tests expect the nine first-release terms in order, so add yours after them. The screen shows 12 tiles at a time and scrolls by row for more.

# Home Assistant

Watch is a fork of [BrainRotGuard](https://github.com/GHJJ123/brainrotguard) by GHJJ123. The Home Assistant link is part of Watch, not of the original.

See what a child is watching from Home Assistant (HA), and send a few commands: pause or play, a random video, a sleep timer, close the app (`/kill`).

**LAN or tailnet only.** The API is protected by a token, but it is not built for the open internet. Reach it over your home network or Tailscale. Do not publish it.

## How it works

```
 Child's browser ── POST /api/player/sync ──▶ Watch ◀── GET /api/ha/state ────── Home Assistant
 (player page)  ◀── one command in the reply ─         ◀── POST /api/ha/command ──  (integration + card)
```

- The player page reports its state to the server every 3 seconds and when it changes. The reply can carry one command: `pause`, `play` or `skip`. This is the only way to reach a YouTube player inside a child's browser.
- HA reads the state and posts commands. `timer`, `kill` and `bonus_minutes` write the same settings as the chat commands `/timer`, `/kill` and `/time add`, so a change in one shows in the other.
- Player state is held in memory. A restart of Watch makes every profile `idle` until a player reports again.
- Updates are **polled**. HA asks every 10 seconds while something plays and every 60 seconds otherwise. There is no push in this version.

## 1. Create the token

The token is a secret. It lives in a file outside git and is mounted as a Docker secret. Never put it in `config.yaml`, in `.env`, or in a chat.

```bash
mkdir -p secrets && chmod 700 secrets
python3 -c "import secrets; print(secrets.token_urlsafe(48))" > secrets/ha_token
chmod 600 secrets/ha_token
```

The container user is `999`, so it must be able to read the file. Either `setfacl -m u:999:r secrets/ha_token` and `setfacl -m u:999:x secrets`, or `sudo chown 999 secrets/ha_token`.

Then, in `docker-compose.yml`, uncomment the three `ha_token` lines (`BRG_HA_TOKEN_FILE`, `secrets: [ha_token]` and the `secrets:` block at the end) and restart:

```bash
docker compose up -d
```

`prod/docker-compose.prod.yml` already has them on, with the file at `prod/secrets/ha_token` (the folder is in `.gitignore`).

A token shorter than 32 characters is ignored with a warning, and the API stays off. For development only, `BRG_HA_TOKEN` takes the token directly. The file wins when both are set.

To rotate the token: write a new file, restart Watch, then use **Reconfigure** or the repair prompt in HA.

## 2. The API

All paths are under `/api/ha/`. Every request needs `Authorization: Bearer <token>`.

| Answer | Meaning |
|--------|---------|
| 404 | No token is set on the server: the API is off |
| 401 | Missing or wrong token (no detail is given) |
| 429 | Too many wrong tokens from this address (10 in 5 minutes) |

The API works while `/kill` is on, so HA can read the state and turn the app back on. A child's session cannot call it.

```bash
TOKEN=$(cat secrets/ha_token)          # do not paste the token into shared logs
curl -s -H "Authorization: Bearer $TOKEN" https://watch.example.ts.net/api/ha/state
```

### `GET /api/ha/state`

```json
{
  "api_version": 1, "server_time": "2026-12-23T21:10:04Z",
  "killed": false, "killed_until": null,
  "timer": "running", "timer_ends_at": "2026-12-23T21:40:00Z",
  "pending_count": 2, "bedtime_mode": false, "bedtime_time": "18:30",
  "profiles": [{
    "id": "kid", "name": "Kid", "toddler": true, "state": "playing",
    "reported_at": "2026-12-23T21:10:02Z",
    "video": {"video_id": "abc", "title": "...", "channel": "...",
              "thumbnail_url": "https://i.ytimg.com/vi/abc/hqdefault.jpg", "duration_seconds": 3600},
    "position_seconds": 1800, "session_seconds": 2100, "session_started_at": "2026-12-23T20:35:00Z",
    "today_seconds": 3900, "remaining_seconds": 1500,
    "edu_remaining_seconds": null, "fun_remaining_seconds": 1500
  }]
}
```

- `state` is `playing`, `paused`, `idle` (no player open, or no report for 30 seconds) or `closed` (`/kill` is on).
- `video` and `position_seconds` are `null` when idle or closed. Title, channel and thumbnail come from the database, never from the player. `thumbnail_url` is `null` unless it starts with `https://`.
- `session_seconds` counts played time only, not paused time. A session ends after 10 minutes without playing. Skipping to another video keeps it.
- `remaining_seconds` is the tighter of the daily budget (the video's category budget when it has one) and a running timer. `null` means no limit.
- The `timer` is **global**: it stops every profile, as `/timer` does in chat. `timer` is `none`, `running` or `done`.
- Never included: PIN, avatar, search history, approval details.

### `POST /api/ha/command`

```bash
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"command": "timer", "minutes": 30}' https://watch.example.ts.net/api/ha/command
```

| `command` | Extra fields | Does |
|-----------|--------------|------|
| `pause`, `play` | `profile` (needed when there is more than one) | Pauses or resumes the player |
| `skip_random` | `profile` | Opens a random video the child may watch now, not the current one |
| `timer` | `minutes` 1 to 1440 | Same as `/timer 30m`. Global |
| `timer_cancel` | | Same as `/timer off` |
| `kill` | `minutes` 1 to 1440 (default 30) | Same as `/kill 30m`. Global |
| `kill_off` | | Same as `/kill off` |
| `bonus_minutes` | `profile`, `minutes` 1 to 480 | Same as `/time add 15` |

Answers: `200 {"ok": true}`. `404` unknown profile. `409 {"ok": false, "reason": "idle" | "killed" | "nothing_playable"}`. `422` for a missing or out-of-range value. `504 {"ok": false, "reason": "not_delivered"}` when the player did not pick the command up within 4 seconds.

Limits are not bypassed. `play` only resumes the player: a spent daily budget, a running-out `/timer`, `/kill`, the schedule window and bedtime mode still stop it. `skip_random` uses the same rules as the toddler shuffle.

Easy next steps that are not in this version: `/bedtime` set and off, `/shorts on|off`.

## 3. The Home Assistant integration

Needs HA 2024.6 or newer.

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=TIA568B&repository=hawatch&category=integration)

[![Open your Home Assistant instance and start setting up this integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=watch)

The first button adds the repository to HACS. The second starts the setup after you downloaded it.

**With HACS** (the repository is public, release v0.2.0 or newer): HACS, three dots, **Custom repositories**, add `https://github.com/TIA568B/hawatch` as type **Integration**, download **Watch**, restart HA.

**By hand:** copy `homeassistant/custom_components/watch/` from this repository into `<HA config>/custom_components/watch/`, then restart HA.

Then **Settings, Devices & services, Add integration, Watch**, and enter:

- **Server address**, for example `https://watch.your-tailnet.ts.net` or `http://192.168.1.20:8080`
- **Token**, the contents of `secrets/ha_token`
- **Verify the TLS certificate**, on unless you use a self-signed certificate

The token is stored in HA's config entry (HA does not encrypt it). Errors: `The server refused this token`, `Cannot reach the server`, `The server answers, but its Home Assistant API is off`.

You get a device per profile (a `media_player`, sensors for session length, watched today and time left, a random-video button) and a **Watch** device (sleep timer end, requests waiting, bedtime mode, app closed, a cancel-timer button, and an **App closed** switch: on closes the app for 30 minutes, off opens it). Learning and fun time left are sensors per profile, off by default.

Services: `watch.set_timer`, `watch.kill`, `watch.cancel_timer` and `watch.add_bonus_minutes` (aimed at a profile's media player).

Removing the integration in the HA UI removes its devices and entities.

### Limits you will notice

- **Polling.** The tile can be 10 seconds behind while playing, 60 seconds otherwise. After a command HA refreshes 2 seconds later.
- **A hidden tab.** Browsers slow timers in a hidden tab, so a video playing in a background tab may show as `idle` and refuse commands. Watching in a background tab is not supported.
- **Sound.** A `play` from HA on a tablet that blocks autoplay with sound may start muted. The player shows its sound button, as it does today.
- **Sleep and Wi-Fi.** A tablet that sleeps or loses Wi-Fi turns `idle` after 30 seconds. `pause` and `play` then answer 409 `idle`.
- **Restart.** After Watch restarts, profiles are `idle` until a player reports again (3 seconds with a page open).

## 4. The card

The integration serves `watch-card.js` and loads it on every dashboard: no resource to add. Add a card:

```yaml
type: custom:watch-card
entity: media_player.kid
```

It shows the thumbnail, title, channel, a progress bar (`30:00 / 60:00`), the session length and the time left. Buttons: pause or play, random video, sleep timer (15, 30, 60 min, cancel) and close the app (asks to confirm). It calls HA services only and holds no token. When the profile is idle or the app is closed it says so and disables play, pause and random.

If the card does not appear after an update, reload the browser page (the file is loaded with a `?v=` version).

### Checklist to run by hand (there is no JavaScript test runner)

- [ ] Play a video on the tablet: title, thumbnail, channel, position and session length show
- [ ] Pause and play from the card: the tablet follows within about 3 seconds
- [ ] Random video: the tablet opens another video
- [ ] Sleep timer 15, 30, 60 and cancel
- [ ] Close the app: asks to confirm, then the card says "App closed until HH:MM". Turn it on again with the switch
- [ ] Idle (close the player): "Not playing", buttons disabled
- [ ] Light and dark theme
- [ ] Phone width (a single column under 400 px)

## Home Assistant cannot reach Watch over Tailscale

Use this when the integration says "Cannot reach the server" and the address works from another device. Home Assistant OS has its own network. The Tailscale add-on starts in user-space mode by default, so the host has no tailnet route and no tailnet DNS.

Fix, in order:

1. In the **Tailscale** add-on, open **Configuration**, set `userspace_networking: false`, and restart the add-on.
2. Point Home Assistant DNS at Tailscale's resolver. In the HA terminal:

   ```bash
   ha dns options --servers dns://100.100.100.100
   ha dns restart
   ```

3. Check the name resolves:

   ```bash
   getent hosts <machine>.<tailnet>.ts.net
   ```

4. Check the network. `--resolve` skips DNS, so this tests the path alone:

   ```bash
   curl -sk -o /dev/null -w '%{http_code}\n' --resolve <machine>.<tailnet>.ts.net:<port>:<tailscale-ip> https://<machine>.<tailnet>.ts.net:<port>/api/ha/state
   ```

   | Answer | Meaning |
   |--------|---------|
   | `401` | The network works. The server wanted a token. |
   | `404` | The network works. The server has no token set (API off). |
   | No answer | Still a network problem. Check steps 1 and 2. |

   If step 3 fails but step 4 gives `401`, DNS is the problem: repeat step 2.

**Reverse proxy in front.** If Home Assistant reaches Watch through a proxy such as Nginx Proxy Manager, and the proxy's upstream is HTTPS (for example `tailscale serve`), add this under the proxy host's **Advanced** settings. Without it the proxy sends no server name, the TLS handshake fails, and you get a 502:

```nginx
proxy_ssl_server_name on;
proxy_ssl_name <machine>.<tailnet>.ts.net;
```

Use your own names for the placeholders. Do not post them in public issues.

## What a plain YAML setup can do

REST sensors and `rest_command` work: you can read `/api/ha/state` into sensors and post commands. HA cannot build a `media_player` from YAML for a REST service, so there is no tile, no `entity_picture` and no media controls. That is why this is a custom integration.

## For developers

- The integration source is `homeassistant/custom_components/watch/`. Its tests are in `homeassistant/tests/` and need Python 3.13 or newer: `cd homeassistant && pip install -r requirements-test.txt && python -m pytest`.
- `homeassistant/publish.sh <hawatch-checkout>` copies the source into a checkout of the HACS repository. It never commits or uploads. The published copy is never edited by hand.

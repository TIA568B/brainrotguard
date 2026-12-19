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

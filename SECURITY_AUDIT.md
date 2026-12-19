# Security audit: brainrotguard (KidSafe base)

Date: 2026-12-19. Commit audited: `65e3cc77ec95c8a323b799d894398dfbb7d79467` (v1.33.0).
Source: https://github.com/TIA568B/brainrotguard, cloned to `/home/dc/KidSafe`.
The repo's code was never run on the host. It ran only inside Docker (staging copy, scanners).

## TRUST VERDICT: TRUST WITH FIXES

The code looks honest and fairly careful. I found no backdoor, no hidden code, no secret leak and no known-vulnerable dependency.
There are real gaps to fix before it guards children's data: plaintext PINs, no HTTPS-only cookies, a root-start container and a few privacy leaks by design.
Do not expose it to the internet until fixes 1 to 4 below are done.

Reasons:
1. The fork `TIA568B/brainrotguard` has the same HEAD commit as upstream `GHJJ123/brainrotguard` (checked with `git ls-remote`). No extra commits were added by the fork owner.
2. 291 commits, 7 author names. Most are the upstream owner's AI-assisted commits ("Claude Code"). No obfuscation, no `eval`/`exec`/`os.system`/`subprocess`/base64 blobs in app code.
3. gitleaks scanned all 262 reachable commits: no secrets.
4. SCA found 0 known vulnerabilities in 44 pinned Python packages (pip-audit, osv-scanner, trivy).
5. Outbound calls are few and visible (see Privacy).

## Findings

| # | Severity | Finding | Evidence | Fix |
|---|---|---|---|---|
| 1 | Medium | Profile PINs stored in plain text and compared as plain text. A leaked DB gives every PIN. | `data/video_store.py:53` (`pin TEXT`), `data/video_store.py:~300` `update_profile`, `web/routers/auth.py:105-106` | Hash with argon2 or scrypt. Compare with the hash check. |
| 2 | Medium | Session cookie has no `Secure` flag. `SessionMiddleware` is set with `same_site="strict"` only. Over plain HTTP the cookie can be sniffed. | `main.py:120` | Add `https_only=True` and put the app behind TLS. |
| 3 | Medium | Container starts as root, then drops to `appuser` with `gosu`. Trivy and semgrep flag this (3 "high"). The drop works, so real risk is low, but a bug in `entrypoint.sh` would leave root. | `Dockerfile:16-17`, `entrypoint.sh:6` | Keep as is, or set `USER` and fix volume rights in compose. |
| 4 | Medium | The port is published on all interfaces (`8080:8080`). The app is plain HTTP. | `docker-compose.yml:7-8` | Bind `127.0.0.1:8080:8080` and use a TLS proxy. |
| 5 | Medium | CSP allows `script-src 'unsafe-inline'` and `style-src 'unsafe-inline'`. This weakens XSS defence. ZAP confirms. | `web/middleware.py:28-29` | Use nonces or move scripts to files. |
| 6 | Low | PIN brute force is limited only by IP: `5/hour` on login. A PIN is short. Attackers behind many IPs are not slowed, and a child on the same LAN IP is slowed too. | `web/routers/auth.py:75` | Add a per-profile lockout. |
| 7 | Low | GitHub Actions use mutable tags (`@v4`, `@v3`, `@v5`, `@v6`). A tag can be moved by its owner. | `.github/workflows/docker-publish.yaml:20,23,28,31,39,49` | Pin each to a full commit SHA. |
| 8 | Low | `requirements.txt` has no hashes. | `requirements.txt` | Use `pip-compile --generate-hashes`. |
| 9 | Low | No `HEALTHCHECK` in the image. | `Dockerfile` | Add one. |
| 10 | Info | Semgrep "raw-html-format" at `web/app.py:55`. The text is a translated fixed string, not user input. False positive. | `web/app.py:55` | None. |
| 11 | Info | Bandit B608 "SQL injection" at `data/video_store.py:304,330,352,797,849,867,891,905`. The f-strings only join fixed column names. Values use `?` placeholders. I read lines 304 and 330: safe. False positive for those. | `data/video_store.py` | Keep column names from a fixed list. |
| 12 | Info | Bandit B104 "bind all interfaces" in config. Needed inside a container. | `config.py:57,172` | None. |

Counts (from `security/reports/summary.json`): SCA 0. SAST 3 high (all the root-user false positive), 17 medium, 18 low (semgrep, bandit, trivy config; most are false positives above). DAST: no high; medium and low are missing headers (see below).

## Manual review notes

- Auth: PIN login with CSRF token (`web/routers/auth.py`), CSRF token reset after each login, `hmac.compare_digest` used. Login limited to 5/hour per IP.
- Session: signed cookie (Starlette), 24h life, `same_site="strict"`. The signing secret comes from `BRG_SESSION_SECRET` or is random and kept in the SQLite DB (`main.py:107-113`). Lose the DB, lose sessions; leak the DB, forge sessions.
- Injection: SQL uses placeholders. Templates are Jinja. No shell calls.
- SSRF: the only server-side fetches go to fixed hosts: `www.youtube.com/iframe_api` (the extracted script URL is checked against an allow-list, `web/cache.py:23,40-45`), the Telegram API URL, and `api.github.com` (`bot/telegram_bot.py:329`). The Telegram API URL is user-set config (`BRG_TELEGRAM_API_URL`). Only the admin sets it.
- Secrets: bot token and PIN come from env vars. None found in code or history.
- Supply chain: `bot/helpers.py:12` points the update check to `GHJJ123/brainrotguard`. It only reads the version.

## Child-data privacy

- Stored locally in SQLite (`/app/db`): profile names, PINs, avatars, watch log, search log, video requests. No encryption at rest.
- Sent out:
  - Telegram (Bot API): approval requests with video titles and links, and the profile name, to the parent's chat. Telegram sees this.
  - YouTube/Google: the player is a YouTube iframe, so Google sees the child's browser and what plays. Thumbnails load from `i.ytimg.com`.
  - ko-fi.com: allowed in the image CSP (`web/middleware.py:31`). A donation image may load there and reveal the child's IP. Check the templates and remove it.
  - GitHub: version check, no child data.
- No analytics, ad or telemetry library found.

## What I ran

| Type | Tool (pinned in `security/common.sh`) | Result |
|---|---|---|
| SCA | pip-audit, osv-scanner v1.9.2, trivy fs 0.58.2 | 0 vulnerabilities in 44 packages |
| SAST | semgrep, bandit, gitleaks v8.23.2, trivy config | see table; no secrets |
| DAST baseline | OWASP ZAP 2.16.0 against staging copy | no high; 3 medium, 4 low |
| DAST full (active) | ZAP full scan on staging | see "DAST full scan" below |

DAST medium: CSP missing `frame-ancestors`/`form-action` fallback directives, CSP `script-src 'unsafe-inline'`, CSP `style-src 'unsafe-inline'`. Low: Permissions-Policy header missing, Spectre site-isolation headers missing, ZAP out of date, cookie-slack notes.

## DAST design

- Target: a staging copy only. It is the container `kidsafe-staging` on its own Docker network, published at `127.0.0.1:18080`. Data is synthetic. No real token or PIN. `security/refresh_staging.sh` rebuilds it from the repo.
- Guard rails in `security/run_dast.sh`: the target host must be in `ALLOWED_HOSTS`; any URL in `PROD_URLS` is refused.
- Config: `TARGET_URL`, `REFRESH` (1 = rebuild staging first), `ZAP_MODE` (`baseline` or `full`), `ALLOWED_HOSTS`, `PROD_URLS`.
- Schedule: kirocrew-cron job `3b6e387f` (`kidsafe-dast-daily`), strict, no jitter. A user crontab was not possible (`crontab -l` is denied for this user).

```
cron_expr: 1 0 * * *      timezone: Europe/London
command:   cd /home/dc/KidSafe/security && ZAP_MODE=baseline ./run_dast.sh
```

Equivalent crontab line if you move it to a normal crontab (set `CRON_TZ`):

```
CRON_TZ=Europe/London
1 0 * * * cd /home/dc/KidSafe/security && ZAP_MODE=baseline ./run_dast.sh >> reports/dast/cron.log 2>&1
```

Each run refreshes `security/reports/summary.json` (counts, `last_run`, `next_dast_run`; no secret values).
`trust_verdict` in that file is set by `security/summarize.py` from the file `security/verdict.txt` if present.

## What I could not check

- The real live/prod instance of the app. No live URL was given. A live copy needs a staging URL from you (add its host to `ALLOWED_HOSTS`).
- Runtime behaviour on a real phone or tablet, and the Telegram bot against the real Telegram service (no token used).
- Full Python dependency tree for transitive packages beyond the 44 resolved.
- Whether Docker Hub or GHCR images the project publishes match this source.
- Every f-string SQL line (I read 2 of 8 by hand).

## Fixes applied

Branch `kidsafe-toddler`, details in `CHANGES.md`. Rerun on 2026-12-19: SAST and SCA only. DAST was not rerun, so the DAST counts above are from before the fixes.

| # | Finding | Status |
|---|---|---|
| 1 | Plaintext PINs | Fixed. scrypt hashes; old PINs re-hashed at first login. Short PINs can still be guessed offline if the DB leaks. |
| 2 | No `Secure` cookie | Fixed. `https_only` on by default, env `BRG_HTTPS_ONLY`. Needs HTTPS in front (`tailscale serve`). |
| 3 | Root start | Fixed. `USER 999`, no `gosu`. |
| 4 | Port on all interfaces | Fixed. `127.0.0.1:8080:8080`. Proxy headers trusted only from the proxy address. |
| 5 | CSP `unsafe-inline` | Fixed. Script nonce, no inline styles, added `frame-ancestors` and `form-action`. ko-fi removed from CSP and footer. |
| 6-9 | Low findings | Not changed. |

Rerun results: SCA 0 vulnerabilities (pip-audit, osv-scanner, trivy). SAST: high 3 -> 0 (the root-user flags are gone); medium 17 and low 18 unchanged, all in the false-positive classes listed above.
New code was checked by tests, not by a fresh DAST run. Run `ZAP_MODE=baseline ./run_dast.sh` to confirm the CSP findings are gone.

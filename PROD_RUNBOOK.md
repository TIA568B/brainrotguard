# KidSafe PROD runbook

## Where it is

| What | Value |
|---|---|
| URL (tailnet only) | https://omen.tailc7afcd.ts.net:10000 |
| Host | `omen` (this machine) |
| Compose project | `kidsafe-prod`, file `prod/docker-compose.prod.yml` |
| Container / image | `kidsafe-prod` / `kidsafe-prod:local` (built from branch `kidsafe-toddler`) |
| Bind | `127.0.0.1:8080` only. No LAN or public port. |
| Volume | `kidsafe-prod-db` (SQLite at `/app/db/videos.db`) |
| Network | `kidsafe-prod-net`, 172.31.40.0/24. The app trusts `X-Forwarded-*` only from 172.31.40.1. |
| User | UID 999, all capabilities dropped, `no-new-privileges` |
| Restart | `restart: unless-stopped`, plus a Docker `HEALTHCHECK` every 30 s |
| Staging (separate) | `kidsafe-staging`, port 18080, volume `kidsafe-staging-db`. Shares nothing with prod. |

HTTPS comes from `tailscale serve` on this host:

```
tailscale serve --bg --https=10000 http://127.0.0.1:8080
```

Undo: `tailscale serve --https=10000 off`. The existing serve entries on `:443` (-> 5476) and `:8443` (-> 8081) were left untouched. Funnel is NOT used, so the app is not on the public internet.

## Secrets

- File: `/home/dc/KidSafe/prod/.env`, mode 600, gitignored. Template: `prod/.env.example`.
- `BRG_SESSION_SECRET` was generated at install (`secrets.token_hex(32)`). Changing it logs everyone out.
- **Telegram (not set yet):** put the bot token in `BRG_BOT_TOKEN=` and your chat id in `BRG_ADMIN_CHAT_ID=` in `prod/.env`, then recreate the container:

  ```
  cd /home/dc/KidSafe && bash -c 'source prod/lib.sh; DC up -d'
  ```

  Without them the web app and toddler view work, but there are no approvals, PIN commands or alerts in Telegram.
- `BRG_BASE_URL` is already the tailnet URL above, so Telegram links will open it.

## Profiles, PIN and the toddler view

- First start created one profile, `default`, with no PIN, in toddler mode (`BRG_TODDLER_PROFILES=default`), gate level 1. No child data was entered.
- **Parent PIN:** not set yet. The app's normal way to set it is Telegram: `/child pin Default 1234` (stored as a scrypt hash). It needs the bot token first. `BRG_PIN` in `.env` only applies when the DB is empty on first start, so it does nothing now.
- Toddler controls (Telegram): `/child toddler <name> on|off`, `/child gate <name> <1-5>`. Env `BRG_GATE_LEVEL=N` raises the minimum level for every profile.
- Add a child: `/child add <name> [pin]`, then `/child toddler <name> on`.

## Daily use

| Task | Command (from `/home/dc/KidSafe`) |
|---|---|
| Status | `prod/status.sh` (exit 1 when unhealthy) |
| Start | `bash -c 'source prod/lib.sh; DC up -d'` |
| Stop | `bash -c 'source prod/lib.sh; DC stop'` |
| Logs | `docker logs --tail 100 kidsafe-prod` |
| Backup now | `prod/backup.sh` |
| Restore | `prod/restore.sh prod/backups/videos-<stamp>.db` |
| Update | `prod/update.sh` (a few minutes; run it with `nohup ... &` if your shell has a time limit) |

### Backups
- `prod/backup.sh` runs the SQLite backup API inside the container (consistent while running), checks `integrity_check`, copies the result to `prod/backups/videos-<stamp>.db` (mode 600, folder 700, gitignored), and keeps the newest 14.
- Backups sit on the same disk as the volume. Copy them off this machine if a disk loss matters to you.

### Restore
`prod/restore.sh <file>`:
1. Checks the file is a healthy SQLite DB with a `profiles` table.
2. Saves the current DB as `pre-restore-<stamp>.db` (these are not pruned; delete them by hand).
3. Stops the app, replaces the DB in the volume, starts it, and waits for healthy.

Tested on 2026-12-19: a restore from a stopped container and a restore from a running one both ended healthy with the profile intact.

### Update
`prod/update.sh`:
1. Backs up.
2. Tags the running image as `kidsafe-prod:rollback`.
3. Runs `git pull --ff-only` (skipped when the branch has no upstream, as now).
4. Runs `security/run_sca.sh` and `security/run_sast.sh`. It stops if `security/reports/summary.json` shows any critical or high finding.
5. Rebuilds and redeploys.
6. Waits up to 90 s for healthy. If the app is not healthy, it re-tags the rollback image and starts it again.

Tested once on 2026-12-19: gates passed (SCA 0, SAST 0 critical/high), rebuilt and redeployed healthy. The rollback branch has not been triggered yet.

A DB schema change is not rolled back by step 6: restore the step-1 backup with `prod/restore.sh` if needed.

## Scheduled jobs (kirocrew-cron, no LLM)

| Id | Name | When | Command |
|---|---|---|---|
| `5a176dae` | kidsafe-prod-backup-daily | 02:30 Europe/London, daily | `/home/dc/KidSafe/prod/backup.sh` |
| `22ff9d34` | kidsafe-prod-health | every 15 min | `prod/status.sh`; prints an alert and fails when unhealthy (alert after 2 failures in a row) |
| `3b6e387f` | kidsafe-dast-daily | 00:01 daily | staging DAST only (from the audit) |

These jobs are owned by Riker's main thread. Manage them there or with `kirocrew cron list`.

## Smoke test done (2026-12-19, over the HTTPS URL from this host)

- `/` -> 303 to `/toddler`, 200, big tile view. The session cookie has `secure; httponly; samesite=strict`.
- `/history` while locked -> 303 to `/toddler`. `/toddler/settings` while locked -> 303 to `/toddler/gate`.
- A wrong gate answer -> the wrong-answer page, and settings stayed locked.
- The right maths answer then the right word-picture answer -> `/toddler/settings` 200, and `/history` 200.

## Not done

- Telegram token, chat id and parent PIN: waiting for you (see Secrets).
- Not tried on the real tablet. Open the URL on the tablet with Tailscale signed in, then "Add to Home screen".
- No off-machine backup copy.
- No alert channel other than the dashboard bell (Telegram is not set up yet).
- The DAST cron still scans staging only. Prod was never scanned actively, on purpose.
- Gate state is in memory: a container restart only makes the child see a new problem.

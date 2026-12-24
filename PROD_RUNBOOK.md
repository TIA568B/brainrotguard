# Watch PROD runbook

> Watch was called KidSafe while it was a work in progress. The Docker project, container, image, volume and network names, the branch names and the host checkout `/home/dc/KidSafe` still use `kidsafe`: renaming them would orphan the database and Signal volumes and break the cron jobs, so they stay as they are.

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
- **Signal:** the bot's account, admin numbers and group are in `prod/.env`; see the Signal section below. Without them the web app and toddler view work, but there are no approvals, PIN commands or alerts.
- `BRG_BASE_URL` is already the tailnet URL above, so links in the bot's messages open it.

## Profiles, PIN and the toddler view

- First start created one profile, `default`, with no PIN, in toddler mode (`BRG_TODDLER_PROFILES=default`), gate level 1. No child data was entered.
- **Parent PIN:** not set yet. The app's normal way to set it is the bot: `/child pin Default 1234` (stored as a scrypt hash). `BRG_PIN` in `.env` only applies when the DB is empty on first start, so it does nothing now.
- Toddler controls (bot commands): `/child toddler <name> on|off`, `/child gate <name> <1-5>`. Env `BRG_GATE_LEVEL=N` raises the minimum level for every profile.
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
- `backup.sh` stops signal-cli for a few seconds and restarts it from an exit trap, even if the copy fails. `prod/status.sh` exits non-zero (the health cron alerts) when signal-cli is not running and healthy.
- Backups sit on the same disk as the volume. Copy them off this machine if a disk loss matters to you.

### Image contents and scan gate
- `.dockerignore` keeps all of `prod/` (env, secrets, backups, requests, logs), `security/reports/`, `security/state/`, `*.db`, `*.tgz`, `.kiro/` and `graphify-out/` out of the image. Check: `docker run --rm --entrypoint sh kidsafe-prod:local -c 'ls -la /app/prod'`.
- `prod/update.sh` deletes the old `summary.json`, runs both scanners, and stops with `GATE FAILED` if a scanner exits non-zero, the report is missing, older than the run or lacks counts, or any critical/high finding exists. The log shows the report's `updated_at`.
- Rate limits (PIN login, HA token failures) key on the peer address after uvicorn's proxy handling (`BRG_FORWARDED_ALLOW_IPS`). The app never reads `X-Forwarded-For` itself.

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

### Update from chat (`/update`)
The bot runs inside `kidsafe-prod`, which has no Docker and is itself replaced by the update, so it does not run `update.sh` itself:

1. `/update` (admins only) writes `prod/requests/update.request`. The folder is mounted in the container at `/app/requests` (`BRG_UPDATE_DIR`).
2. `prod/update_runner.sh` on the host, run every minute, finds the request and runs `prod/update.sh`. The log goes to `prod/logs/update-<stamp>.log`; the newest 20 are kept.
3. The runner writes `prod/requests/update.result`: ok, gate (scans found critical or high findings), rolled_back, or failed, plus the last 15 log lines.
4. The bot sends that to the admin chat within 20 s, including after the restart, then deletes it.

Only one update runs at a time (`flock`); a second `/update` while one is queued or running gets "already queued/running". The container gains no new powers: it can only drop the request file. Anyone who controls the app could therefore start an update, which only runs the gated `update.sh` on what is in git.

One-time setup on the host (as `dc`, from `/home/dc/KidSafe`):

```bash
sudo install -d -m 2770 -o dc -g 999 prod/requests
```

```bash
prod/update.sh
```

```bash
(crontab -l 2>/dev/null; echo '* * * * * /home/dc/KidSafe/prod/update_runner.sh') | crontab -
```

The first command makes a folder both `dc` and the container user (999) can write. The second deploys once by hand, so the container gets the mount and `BRG_UPDATE_DIR`. The third runs the runner every minute; a kirocrew-cron job or a systemd timer works too, as long as it runs as a user with Docker access. Without the folder, `/update` answers "not set up". If Docker created the folder first (owned by root), remove it and run the first command again.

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

- Parent PIN: waiting for you (see Profiles).
- Not tried on the real tablet. Open the URL on the tablet with Tailscale signed in, then "Add to Home screen".
- No off-machine backup copy.
- The DAST cron still scans staging only. Prod was never scanned actively, on purpose.
- Gate state is in memory: a container restart only makes the child see a new problem.

## Daily upstream sync (`security/upstream_sync.sh`)

Keeps `kidsafe-toddler` up to date with `upstream` (GHJJ123/brainrotguard) behind scan gates. It never pushes, never rewrites history and never redeploys prod: you decide when to run `prod/update.sh`.

1. `git fetch upstream`. If `upstream/main` is already in `kidsafe-toddler`, or equals `security/state/upstream_last.txt`, it records `up_to_date` and exits quietly. A head that was already judged `needs_review` (`security/state/upstream_checked.txt`) is not re-run.
2. It creates a temporary git worktree under `$KIROCREW_SCRATCH` (or `~/.cache/kidsafe-upstream-sync` under cron), then a local branch `upstream-sync/<date>` = `kidsafe-toddler` + a merge of `upstream/main`. The prod checkout is not touched.
3. Gates (all must pass):
   - the merge has no conflicts;
   - tests pass in Docker (`--network none`, 1 GB memory, image built from the merged `requirements.txt` only);
   - `run_sca.sh` and `run_sast.sh` on the merged tree show 0 critical/high, and no more than the baseline in `reports/summary.json`;
   - gitleaks finds no secrets, both in the incoming patches and in the merged tree.
4. Red flags, on the incoming upstream diff only:
   - new network hosts;
   - dependency changes;
   - `eval`/`exec`/`subprocess`/`base64`/`pickle`;
   - auth/PIN/session/CSP files or lines;
   - workflow files;
   - Dockerfile/entrypoint/compose changes.
5. Every gate green and no red flag: `kidsafe-toddler` is fast-forwarded to the sync branch, a ZAP baseline runs on staging, and the summary is refreshed. Otherwise the sync branch is left unmerged for you.
6. The outcome is written to `security/reports/summary.json` under `upstream_sync`: `checked_at`, `upstream_head`, `status` (`up_to_date`, `merged`, `needs_review` or `failed`) and `notes`.
7. The full report is in `security/reports/upstream/<date>.md`. It has the gates, red flags, incoming commits and diffstat.

A lock file (`security/state/upstream_sync.lock`) stops two runs at once. The script prints one line (dashboard bell) only when something happened. It is silent when up to date.

Cron: job `bc3d7abe`, `kidsafe-upstream-sync-daily`, 03:30 Europe/London, no LLM, 1 hour timeout. It runs after the 00:01 staging DAST.

Review a `needs_review` sync:

```
cd /home/dc/KidSafe
cat security/reports/upstream/<date>.md
git log --oneline kidsafe-toddler..upstream-sync/<date>
git diff kidsafe-toddler upstream-sync/<date>
# accept:  git merge --ff-only upstream-sync/<date>      reject: git branch -D upstream-sync/<date>
# to re-run the check for the same upstream head: rm security/state/upstream_checked.txt
```

The gate behaviour was tested on a scratch clone with fake upstream commits. A risky commit (adds `subprocess`, a new host and a new dependency) gave `needs_review` with 4 red flags, and its tests failed in the no-network container. A harmless commit gave `merged`.

## Signal (approvals and admin), branch `kidsafe-signal`

Signal is the only chat backend (`BRG_NOTIFY_BACKEND=signal`, or `none` for no bot). Telegram support was removed on 2026-12-21; `BRG_BOT_TOKEN` and `BRG_ADMIN_CHAT_ID` in `prod/.env` are now ignored and can be deleted. With no Signal account configured, the app runs normally and simply sends no approvals.

| Part | Value |
|---|---|
| Service | `signal-cli` in project `kidsafe-prod`, container `kidsafe-signal`, image `kidsafe-signal:0.14.11` (built from `signal/Dockerfile`) |
| Source | official release tarball `signal-cli-0.14.11-Linux-native.tar.gz`. The SHA-256 and the AsamK signing key (`FA10 826A 7490 7F9E C6BB B7FC 2BA2 CD21 B5B0 9570`) are checked during the build. |
| Runs as | UID 1001, read-only root, all capabilities dropped, `no-new-privileges`, 512 MB memory limit. `/tmp` is a 256 MB exec tmpfs, because libsignal unpacks its native library there. |
| API | JSON-RPC over HTTP `http://signal-cli:8080`. It has NO authentication, so it is only on network `kidsafe-prod-signal-int` (internal, no internet) together with the app. There is no published port. signal-cli reaches Signal through `kidsafe-prod-signal-egress`. |
| Data | volume `kidsafe-prod-signal` (Signal account keys, folder mode 700). Never print it, copy it or commit it. |
| Backup | `prod/backup.sh` stops signal-cli for a few seconds and writes `prod/backups/signal-<stamp>.tgz` (mode 600, newest 14 kept). Encrypt any copy that leaves this machine. |
| Env (`prod/.env`) | `BRG_SIGNAL_ACCOUNT` = linked account number (E.164). `BRG_SIGNAL_ADMIN` = comma list of numbers or Signal UUIDs (for people who hide their number) allowed to approve and run commands (default: the account). `BRG_SIGNAL_NAME` = the profile name chats show (default `ApprovalBot`; set once at startup, and again only when it changes). `BRG_SIGNAL_POLLS=0` = offer choices as typed reply codes instead of polls (an older Signal app may not show polls). |

### Setup with a separate Watch number (chosen): register, then make the approvals group
Watch has its own number, `+44WATCH_NUMBER`. It must be able to receive an SMS or a voice call. Registration runs through the running daemon's JSON-RPC (`register` and `verify` in multi-account mode). This is the safe way: the daemon is the only process that uses its data folder, and the new account is picked up without a restart. The captcha link and the SMS code are secrets: the scripts read them hidden from stdin, and they are never in argv, env, files, logs or shell history.

1. **Captcha** (you, in a browser): open [signalcaptchas.org](https://signalcaptchas.org/registration/generate.html) and solve it. Right-click "Open Signal" and copy the link. It starts with `signalcaptcha://` and expires after a few minutes.
2. **Register:**

   ```
   prod/signal_register.sh register +44WATCH_NUMBER
   ```

   Paste the link when asked (it is not shown). Signal then texts a 6-digit code to the Watch SIM. If no SMS arrives, wait 60 s and run it again with `--voice` (this needs a fresh captcha).
3. **Verify**, with the admin numbers (you and your partner, in E.164):

   ```
   prod/signal_register.sh verify +44WATCH_NUMBER +44YOU,+44PARTNER
   ```

   Type the code when asked. The script then:
   - saves `BRG_SIGNAL_ACCOUNT` and `BRG_SIGNAL_ADMIN` in `prod/.env`;
   - names the profile "Watch";
   - restarts signal-cli and the app;
   - prints the status.

   Add `--pin` at the end if the number once had a Signal registration lock.
4. **Group:**

   ```
   prod/signal_make_group.sh +44YOU +44PARTNER
   ```

   This creates "Watch approvals", saves `BRG_SIGNAL_GROUP_ID`, restarts the app and posts a welcome message. In the group, Watch is the only admin, only admins can add members, and the invite link is off.
5. **On both phones:** accept the message request / group invite from Watch, then send `/help` in the group.

`prod/signal_register.sh status` lists the accounts signal-cli knows and shows the prod status.

### Using it
- Approval requests go to the group, with reply codes:
  - `A 12` approves (Fun), `E 12` approves (Edu), `D 12` denies, `B 12` blocks the channel;
  - `12 4` picks option 4 of message #12.
  - Either parent can answer. A code works once (the other parent gets "used/expired"), and it expires after 24 h.
- All bot commands work in the group, for example `/pending`, `/child toddler Kid on`, `/child gate Kid 2`, `/child pin Kid 1234` and `/time`.
- Accepted only when BOTH are true: the message is in the approvals group (or is a direct message to Watch), AND the sender is in `BRG_SIGNAL_ADMIN`. A stranger added to the group, every other group, and all other senders are ignored and never logged.
- Direct messages from an allow-listed admin also work, and answers go back to that DM. This is a fallback if the group breaks.
- Duplicate or old (over 10 min) messages are dropped, and each sender is limited to 20 messages a minute.
- A `/child pin` sent in the group is visible to both parents in the chat history.

### Alternative: link to your own account (`prod/signal_link.sh`, not used)
`prod/signal_link.sh` links signal-cli as a secondary device of an existing account (QR scan within about 60 s). Then approvals arrive in Note to Self. Privacy cost: a linked device receives everything that account receives, and signal-cli keeps the last 1000 events in memory. This is why a separate number was chosen.

### Deploy state
- `kidsafe-signal` was deployed to prod on 2026-12-19: `prod/backup.sh`, then `prod/update.sh` from a checkout of `kidsafe-signal`. Gates: SCA 0, SAST 0 critical/high. Both containers are healthy with 0 restarts.
- signal-cli runs with no account until registration. The app logs "Signal not configured" and works exactly as before.
- The checkout `/home/dc/KidSafe` is on branch `kidsafe-signal`, and prod builds from it. The nightly upstream sync now follows the checkout branch (override: `BRANCH=...`). See `prod/UPDATE_2026-12-21.md`.
- **Rollback:**
  - `prod/rollback.sh` switches the app to `kidsafe-prod:rollback`, the image from before the last `update.sh`.
  - `prod/rollback.sh kidsafe-prod:before-rollback` undoes it.
  - Tested on 2026-12-19: switching to the pre-Signal image and back left the app healthy both times.

## Home Assistant token
- The API is on in prod. The token is the file `prod/secrets/ha_token` (folder mode 700, file mode 640 with group 999 so the container user can read it; gitignored). Compose mounts it as the secret `ha_token` at `/run/secrets/ha_token`, and `BRG_HA_TOKEN_FILE` points there.
- `prod/update.sh` needs the file to exist (compose refuses to start without it).
- Check: `/api/ha/state` gives 401 without the token and 200 with it. Never print the token.
- Rotate: write a new file, `docker compose ... up -d`, then enter the new token in the HA integration (reauth). Turn it off: remove the `BRG_HA_TOKEN_FILE` line and the `secrets` entries, then redeploy. The API then answers 404.
- Setup in HA and the limits: `docs/home-assistant.md`.


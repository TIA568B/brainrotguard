# Update 2026-12-21: merge of origin/main 4fcd7ee into kidsafe-signal

## What was merged
`git merge origin/main` on `kidsafe-signal` (bdefedd + 4fcd7ee -> merge commit e16f0ad). No rebase, no force push.
4fcd7ee is the user's commit: own toddler player (tap to pause, scrub bar, 4 suggestions) and a card grid home.
Rules (full text in `CHANGES.md`): theirs for toddler home layout and player UX; ours for security and platform.

## Conflicts and how each was resolved
| File | Resolution |
|---|---|
| `web/routers/toddler.py` | Their `playable_videos`, `pick_suggestions`, grid home. Ours kept: gate routes, `_playable`/`_may_play_now` checks. New route `/toddler/play/<id>` renders their player. Removed: six-page shuffle, `/toddler/api/play`, `/toddler/api/next`. |
| `web/templates/toddler_home.html` | Theirs (card grid). Cards link to `/toddler/play/<id>`, not `/watch/`. |
| `web/static/toddler.css` | Theirs (grid, player). Added back from ours: `100dvh`, fixed top-layer player, safe-area padding, unmute speaker button, focus outlines. Our paging and overlay CSS dropped. |
| `tests/test_toddler.py` | Both sets. Dropped (their design replaces ours): six-page cap, seeded order, dots, overlay register + CSRF, six-video end screen. Kept: gate on every route, cache busting and fixed layer (rewritten), service worker. Added: player shows no adult UI, refuses unapproved ids. |
| `CHANGES.md` | Both sections kept, merge decisions added. |
| `web/routers/watch.py` (no text conflict) | Kept ours. Their toddler branch is not used: a locked toddler session on `/watch/*` still goes to the parent gate. |

Other decisions:
- Their inline `<script nonce>` moved to `web/static/toddler_watch.js` (settings in `data-*`). No inline script or style, CSP unchanged. `?v=` hash covers it; service worker never caches `toddler.css` or `toddler_watch.js`.
- Autoplay from f9dafe3 added to their player: iframe `autoplay=1&mute=1&playsinline=1`, giant speaker button to unmute, fixed full-viewport layer. Change from before: the player starts on the page load after the tap, not inside the tap on an in-page overlay. Not tried on the real tablet.
- Removed files: `web/static/toddler.js`, `web/templates/_toddler_player.html`, `web/templates/toddler_play.html`.
- Kept untouched: PWA manifest, icons, offline page, iOS tags, gitleaks gate, Signal, upstream sync.

## Results
| Check | Result |
|---|---|
| Tests in Docker (`kidsafe-test`) | 405 passed |
| SCA | 0 critical, 0 high |
| SAST (semgrep, bandit) | 0 critical, 0 high (18 medium, 18 low, as before) |
| gitleaks gate | 0 critical/high (part of SAST run) |
| Staging, headless Chromium, iPad viewport 1180x820 | tap tile -> `/toddler/play/<id>`; player rect = viewport (0,0,1180,820); iframe `autoplay=1&mute=1&playsinline=1`, `allow="autoplay; encrypted-media"`, sandbox without popups; speaker button present; 4 suggestions shown when paused/ended; `/watch`, `/history`, `/search`, `/requests`, `/activity`, `/switch-profile`, `/pending` -> 303 `/toddler/gate`; unknown id -> `/toddler`; manifest 200; 0 CSP violations. Real YouTube playback not checked (staging has no real videos). |
| `prod/backup.sh` + `prod/update.sh` | gates `{'sca': 0, 'sast': 0}`, "update ok", healthy, 0 restarts |
| Prod smoke (tailnet URL) | `/toddler` 200, `/manifest.webmanifest` 200, `/static/toddler_watch.js` 200, `/history` and `/watch/abc` -> 303 `/toddler/gate`, CSP has nonce and no `unsafe-inline` |
| Signal | status only: `signal-cli` healthy, account linked |

Staging containers were removed after the check (`down -v`).

## History rewrite before push
The nine local commits (never pushed) held the KidSafe Signal account number in `prod/UPDATE_2026-12-21.md`. They were rewritten with `git filter-branch --tree-filter` over `origin/main..kidsafe-signal` (merge kept as a merge); the number became `+44KIDSAFE_NUMBER`. The other two numbers had no hits. Rescan of every commit message and every blob in the range: 0 hits. The tree differs from the deployed one only in that line. Prod runs the same code, so no redeploy.
- Merge commit is now 4e8d035 (was e16f0ad); head before this note: 93db7f4 (was d738001).
- Backup tag of the pre-rewrite head: `backup/pre-redact-e16f0ad` (local only, never push it: it still holds the number; delete it once you are happy).
- Pushed with fast-forward only, no force.

## Rollback
`prod/rollback.sh` (image `kidsafe-prod:rollback` is the pre-merge build). Not needed. Data: the update changed no DB schema; backups in `prod/backups/` (`videos-20261221-164721-*.db`, restore with `prod/restore.sh`).
Code: `git revert -m 1 4e8d035` (do not reset or force push).

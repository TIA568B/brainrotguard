# Update 2026-12-21: merge of origin/main 62761ae into kidsafe-signal

## What was merged
`git merge origin/main` on `kidsafe-signal` (b220f7a + 62761ae -> merge commit 4f3bc1c). No rebase, no force push.
62761ae is the user's commit: one player for the whole visit. Cards open the player in place on `/toddler`; later videos start with sound.
Rules: theirs for toddler UI and player; ours for security and platform.

## Conflicts and how each was resolved
| File | Resolution |
|---|---|
| `web/templates/toddler_home.html` | Theirs (player inside the page, `data-vid` cards, `tp-config` JSON block). Added: `?v={{ toddler_v }}` on the `toddler-player.js` script. No inline script or style (the JSON block is data, nonce kept). |
| `web/routers/toddler.py` | Theirs: `time_left_for`, `?v=` start, JSON `/toddler/play/<id>`. Ours kept: `_playable` check. The endpoint plays only this profile's approved videos (catalog), inside hours and budgets, with no YouTube lookup and no auto-approve. Their `ensure_approved_video` call is not used here. Unknown, unapproved or bad id -> 404 JSON. Bedtime -> 403 `sleep`. Removed: our page player route, `_may_play_now`. |
| `web/routers/watch.py` | Theirs (`web/playback.py` helper, `/toddler?v=` redirect). A locked toddler session never gets there: our gate answers first and sends `/watch/*` to `/toddler/gate`. |
| `web/static/service-worker.js` | Ours: `toddler.css` and `toddler-player.js` are NOT precached and are never served from cache (`toddler-player.js` replaces `toddler_watch.js` in the no-cache rule). Their precache lines dropped. Cache bumped v6 -> v7. |
| `web/static/toddler.css` | Theirs (closed state, `tp-sound` button). Added from ours: `100dvh`, `touch-action: none`, safe-area offsets for home, sound and bottom bar, focus outlines. Dropped: our `.tp-speaker`, `body.toddler-watch`. |
| `web/shared.py` | `toddler_v` hash now covers `toddler.css` and `toddler-player.js`. |
| `tests/test_toddler.py`, `tests/test_pwa.py` | Theirs, plus ours rewritten for the new files (cache busting, no inline script, no unsafe-inline, fixed layer, gate on every route, refuse unapproved ids, service worker). |
| `CHANGES.md` | Both sections kept, merge decisions added. |

Dropped, replaced by their design: `web/static/toddler_watch.js` (our player script), `web/templates/toddler_watch.html` (our page player), our unmute speaker button (their `tp-sound` button does the same; their iframe has `autoplay=1`, `playsinline=1`, `allow="autoplay; encrypted-media"`, sandbox without popups).

Kept untouched: PWA manifest, icons, offline page, iOS tags, gitleaks gate, Signal, upstream sync.

Known limit (their design): the player starts loading in the tap, before the server answers. If the server refuses, it stops. Only ids the server rendered as cards or suggestions are tapped, and the heartbeat counts only a confirmed video.

## Results
| Check | Result |
|---|---|
| Tests in Docker (`kidsafe-test`) | 408 passed |
| SCA | 0 critical, 0 high |
| SAST (semgrep, bandit) | 0 critical, 0 high (17 medium, 18 low) |
| gitleaks gate (tree + history) | 0 critical/high |
| Phone number scan of `origin/main..kidsafe-signal` (three numbers, all forms, messages and diffs) | 0 hits |
| Staging, headless Chromium, iPad viewport 1180x820, stub YouTube API | tap tile -> player rect (0,0,1180,820), state playing, iframe `autoplay=1&playsinline=1`, 4 suggestions; home closes it; second tap in the same visit plays through the same single iframe (`loadVideoById`); `/toddler/play` 200 for both; `/watch/<id>`, `/history`, `/search`, `/requests`, `/activity`, `/switch-profile`, `/pending` -> 303 `/toddler/gate`; unknown and bad ids -> 404; 0 CSP violations. Real YouTube playback and real sound not checked (no real videos, stub API). |
| `prod/backup.sh` + `prod/update.sh` | gates `{'sca': 0, 'sast': 0}`, "update ok", healthy, 0 restarts |
| Prod smoke (tailnet URL) | `/toddler` 200, `/manifest.webmanifest` 200, `/static/toddler-player.js` 200, `/toddler` has `toddler-player.js?v=572d56b877`, `/history` and `/watch/abc` -> 303 `/toddler/gate`, `/toddler/play/abc` 404, CSP has nonce and no `unsafe-inline` |
| Signal | status only: `kidsafe-signal` healthy |

Staging containers and volume removed after the check.

## Rollback
`prod/rollback.sh` (image `kidsafe-prod:rollback` is the pre-merge build). Not needed. No DB schema change; backups in `prod/backups/`, restore with `prod/restore.sh`.
Code: `git revert -m 1 4f3bc1c` (no reset, no force push).

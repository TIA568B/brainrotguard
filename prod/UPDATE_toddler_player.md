# Prod update: toddler six-page home, in-view player, adult gate

Prod now runs head `82ac1c0` on branch `kidsafe-signal`. Nothing was pushed.

## Commits deployed

| Commit | What |
|---|---|
| `57bffd7` | Toddler home: up to 6 pages of 8 big tiles, random order on each load, no infinite scroll |
| `82ac1c0` | Toddler player inside the toddler view, end screen with 6 other videos, parent gate on every normal route |

Details and assumptions are in `CHANGES.md`. The CSP is unchanged.

## Results

| Step | Result |
|---|---|
| Checkout | clean, on `kidsafe-signal`, `82ac1c0` |
| Backup (`prod/backup.sh`) | `videos-20261221-161042-834660542.db` and `signal-20261221-161042-834660542.tgz` |
| Gates (`prod/update.sh`) | `{'sca': 0, 'sast': 0}`, then "update ok" |
| `kidsafe-prod` | healthy, 0 restarts, image `b2b742a156e6` |
| `kidsafe-signal` | healthy, account linked |
| Signal group | "Home Alerts" found, 3 members. No message was sent. |
| Log | "Notify backend: Signal", "Signal bot started (2 admin number(s))" |
| Tailnet URL | HTTP 200 |

Smoke test on `https://omen.tailc7afcd.ts.net:10000`, toddler profile, gate closed:
- `/toddler`: 200, 6 pages, 48 tiles, 6 dots. All 48 tile links go to `/toddler/play/...`, none to `/watch/`.
- `/watch/<id>`, `/search`, `/history` typed by hand: 303 to `/toddler/gate`. `/` goes to `/toddler`.
- A wrong gate answer was rejected (wrong-answer screen shown). `/toddler/settings` stayed 303 to the gate.
- `/static/toddler.js`: 200.

## Rollback

- Rollback image: `kidsafe-prod:rollback` = `fd77cac453bf` (prod before this update, `35feaa7`).
- Command: `prod/rollback.sh`. To undo a rollback: `prod/rollback.sh kidsafe-prod:before-rollback`.
- The DB schema did not change, so no restore is needed. The pre-update backup is in `prod/backups/`.
- Rollback was not needed and not run.

## Not verified (needs the real tablet)

Real autoplay and fullscreen on iPad Safari and Android Chrome, a real YouTube embed (no end card, no tappable links), real thumbnails, touch swipe, and the real end-of-video event. The browser tests used a fake player object.

## Manual tablet steps (toddler profile)

1. Open the toddler home and tap a tile. The video should start by itself, fill the screen, and show only a Home button.
2. If it does not start, a big yellow play button should appear. Tap it. The video should then play.
3. Tap the video area and the corners. Nothing should open, and no YouTube title or logo should be tappable.
4. Let a short video end. Six other tiles and a Home button should show, never the one just played. Tap one and check it plays. Go Home, reload, and check the order changed.
5. Type `/watch/<an approved id>` in the address bar. You should land on the maths question.
6. Pass the gate (maths, then word). Check the normal pages work for 10 minutes, the header shows "Back to toddler mode", and that button returns to the toddler home.
7. Rotate the tablet at each step. Nothing should scroll on the home pages.

If a step fails, run `prod/rollback.sh` and tell me which step and which device.

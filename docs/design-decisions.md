# Design Decisions

| Decision | Why |
|----------|-----|
| **yt-dlp for YouTube data** | No API key signup, no quotas, no billing. yt-dlp is a well-maintained open source tool that extracts video info directly. |
| **Signal for approvals** | You already have Signal on your phone. A poll under each request makes approve or deny a one-tap action, and messages are end-to-end encrypted. The bot runs on your own server through signal-cli, so there is no separate parent app to install. |
| **SQLite for storage** | Zero setup. The entire database is one file. No Postgres, no Redis, nothing else to install or maintain. |
| **`youtube-nocookie.com` embeds** | The default player origin keeps `www.youtube.com` out of the DNS allowlist, so DNS blocking stays effective. `BRG_EMBED_HOST` switches to `www.youtube.com` when YouTube shows a bot-check wall on anonymous embeds. See [Player Embed Origin](configuration.md#player-embed-origin). |
| **Server-side rendering** | Simpler to run, simpler to debug. Works on any browser, including older tablets. No JavaScript framework to maintain. |
| **Rules enforced on the server** | Time limits, schedules, `/timer`, `/kill` and bedtime mode are checked in Python (`playable_videos()`), so a child cannot bypass them by editing a page. |
| **DNS blocking as a second layer** | The app itself cannot stop a child from opening youtube.com directly. Blocking YouTube at the DNS level (your router or DNS server) closes that gap, next to the device controls in the [setup guide](setup.md#step-5-lock-down-the-kids-device). |

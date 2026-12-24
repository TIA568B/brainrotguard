<p align="center">
  <img src="docs/brand/watch-logo.png" alt="Watch" width="220">
</p>

<p align="center">
  <strong>YouTube approval system for kids.</strong><br>
  Your child searches for videos on a tablet. You approve or deny from your phone via Signal.
</p>

<p align="center">
  <sub>Watch is a fork of <a href="https://github.com/GHJJ123/brainrotguard">BrainRotGuard</a> by <a href="https://github.com/GHJJ123">GHJJ123</a>. See <a href="#credits">Credits</a>.</sub>
</p>

---

## Contents
- [What Is This?](#what-is-this)
- [Features](#features)
- [What Watch Adds to BrainRotGuard](#what-watch-adds-to-brainrotguard)
- [Home Assistant](#home-assistant)
- [Security tooling](#security-tooling)
- [Quick Start](#quick-start)
- [What You'll Need](#what-youll-need)
- [Documentation](#documentation)
- [Credits](#credits)
- [License](#license)

## What Is This?

Watch puts you in control of what your kids watch on YouTube — without standing over their shoulder.

Your child gets a simple web page on their tablet where they can search YouTube and request videos. Every request sends you a Signal message from ApprovalBot with the video thumbnail, title, channel, and length. You tap an option in the poll under it to approve or deny it. If approved, the video starts playing on their tablet automatically.

No YouTube account needed. No ads. No algorithmic rabbit holes. No "up next" autoplay.

### How It Works

```
Kid's Tablet ----> Watch Server ----> Router ----> Signal ----> Parent's Phone
                        |
                  Tablet lockdown (Family Link / Screen Time)
                  only the Watch PWA allowed
```

1. Kid opens Watch on their tablet and searches for a video
2. They tap **Request** on the one they want to watch
3. You get a Signal message with all the details
4. You tap **Approve** or **Deny**
5. Their screen updates automatically — approved videos play right away

### Screenshots

Works on any screen size — desktop, tablet, and phone:

<img src="docs/screenshots/screenshots-combined.png" alt="Watch on desktop, tablet, and phone — homepage, watch, and activity views" width="900">

The toddler view on a tablet:

<img src="docs/screenshots/tablet-toddler.png" alt="Watch toddler view on a tablet: a grid of picture cards" width="600">

### Why BrainRotGuard Was Built

Watch builds on BrainRotGuard, and the reason it exists is the original author's. In GHJJ123's words:

<details>
<summary>The short version: YouTube's algorithm was winning, and every parental control was either too strict or too loose.</summary>

I'm a father of a preteen son. I didn't want to block YouTube completely — YouTube is genuinely how I learn things myself, and I wanted my son to have that same ability to research topics, explore educational content, and develop the problem-solving habit of "let me figure this out." That's a skill I want him to have.

The problem was his feed. It was overrun with gamers screaming into microphones and brainrot content. I'd tell him to change the channel every time I walked by and heard one of those obnoxious gaming videos. He'd switch, but YouTube's algorithm would pull him right back within minutes. The algorithm is designed to keep kids glued — and it's very good at its job.

Every parental control I tried was either too restrictive (block YouTube entirely) or too permissive (YouTube Kids still recommends garbage). I needed the middle ground: let him explore and search freely, but give me the final say on what actually plays.

I'm not a developer — just a dad who wanted to protect his kid from YouTube's brainrot algorithms. I am a homelab enthusiast though, so I'm comfortable tinkering with self-hosted tools. I built this entirely with Claude (Anthropic's AI) — I described what I wanted, Claude wrote the code. Every release went through security reviews and code reviews via Claude before I pushed it.

BrainRotGuard removes the algorithm entirely. There's no autoplay, no "up next" sidebar, no recommendation engine pulling him deeper. He searches for what he wants, I approve or deny, and the video plays and stops. Done. No rabbit holes.

Don't want them watching gaming content? Block those channels. Tired of a specific creator? One tap. You can allow the channels you trust (educational, science, building, nature) and block the ones you don't — and it sticks. He picks what to ask for, I have the final say.

Now I curate his content and I can see the difference. He's not parroting gamer lingo back at me anymore. The stuff he watches is actually interesting — things he's curious about, things he's learning from. I pair this with Google Family Link on his device for general screen time, but BrainRotGuard is what controls YouTube specifically: daily time limits, scheduled access windows, and per-channel approval. Family Link says "the tablet turns off at 8pm." BrainRotGuard says "you can watch 2 hours of entertainment YouTube today, but educational content is unlimited — and only from channels I've approved."
</details>

## Features

### For Kids
- **Works on any device** — it's just a web page. Android tablet, iPad, laptop, phone, Kindle Fire — if it has a browser, it works
- **Simple search** — type what you want, see results, tap Request
- **Instant playback** — approved videos play immediately, no waiting
- **Video library** — browse everything that's been approved before
- **Category browsing** — filter by educational or entertainment content with one tap
- **Channel browsing** — see latest videos from pre-approved channels without needing to request each one
- **YouTube Shorts** — dedicated Shorts row with portrait thumbnails and a 9:16 player
- **Thumbnail previews** — hover or scroll to cycle through multiple thumbnails before requesting
- **Dark theme** — easy on the eyes, designed for tablets, in soft mint and lilac

### For Parents
- **Signal approval** — approve/deny from anywhere with one tap on a Signal poll
- **Channel allow/block lists** — trust a channel once, and new videos from it are auto-approved
- **Multi-child profiles** — separate PINs, watch history, and time budgets per child
- **Educational/Fun categories** — label channels and videos as Educational or Fun, each with its own daily time limit
- **Daily screen time limits** — set separate limits for educational and entertainment content, or a single global limit
- **Scheduled hours** — define when watching is allowed (e.g., 8am–7pm, not during school)
- **Per-day schedules** — different time windows and limits for each day of the week (e.g., relaxed weekends, tighter school days)
- **Guided setup wizard** — `/time setup` walks through limit mode and schedule configuration with inline buttons
- **Bonus time** — grant extra minutes for today only (`/time add 30`)
- **Shorts control** — toggle YouTube Shorts visibility across the entire app
- **Search-off mode** — for younger kids, `/searchmode off` hides the search bar for a profile so they only see allowlisted channels and videos you've already approved
- **Watch activity log** — see what was watched, for how long, grouped by category
- **Localized UI and bot** — English and Norwegian support, with locale-aware or forced 12h/24h time display
- **Word filters** — block videos whose titles contain specific words
- **Search history** — see everything your child has searched for
- **Starter channels** — curated list of kid-friendly channels (edu + fun) to import on first boot
- **Update notifications** — a Signal message when a new version is available on GitHub, and `/update` to deploy it
- **PIN lock** — optional PIN gate so only your kid can access the web UI on the right device

### Privacy & Security
- **100% self-hosted** — runs entirely on your own hardware inside your home network. No cloud service, no third-party accounts, no subscriptions
- **No API key needed** — uses [yt-dlp](https://github.com/yt-dlp/yt-dlp) for search and metadata
- **YouTube embeds** — videos play via `youtube-nocookie.com` by default, which keeps `www.youtube.com` out of your DNS allowlist. If YouTube shows a "confirm you're not a bot" wall, set `BRG_EMBED_HOST=https://www.youtube.com` (see [Configuration](docs/configuration.md#player-embed-origin))
- **Single-file database** — all data is one SQLite file on your machine. Nothing phones home.
- **Container runs as non-root** — Docker security best practice

## What Watch Adds to BrainRotGuard

Everything above comes from BrainRotGuard unless it says otherwise. This is what Watch changes or adds.

### Toddler mode
A view for children too young to read, turned on per profile with `/child toddler <name> on`.
- **Home grid**: big 16:9 picture cards with no titles, a coloured ring and a bar showing how much has been watched. The cards come in a new random order on every visit. A big round button at the bottom swaps in videos that weren't on screen yet, also in a new order.
- **One player for the whole visit**, in the style of YouTube Kids: tap the video to pause, tap again to play. When paused there's a big play button, a scrub bar with a large handle, a home button and 4 other videos to pick from, two from the same channel when there are any. YouTube's own controls, links and "up next" are hidden. Because the player is never reloaded, sound keeps working after the first tap. If a browser still starts the video muted, a big speaker button turns the sound on.
- **Channels button** (a TV icon) in the top bar: one big tile per allowed channel, with the channel's logo in the middle. Tap a tile to see that channel's videos.
- **Search button** (a magnifying glass) in the top bar: eighteen big emoji tiles, twelve per screen (dog, baby, cat, bus, car, nature, nursery, school, park, pig, bed, doctor, monkey, dentist, potty, swimming, splash, vegan). Tap one to see the approved videos whose title or channel name has that word. No typing, and it never requests or looks up anything new.
- **Bedtime**: a sleep screen when the daily time is used up or it's outside allowed hours. Videos whose category is out of time today are left off the grid, so a tap never lands on a "time's up" page.
- **Parent gate**: settings, search, requests, history and every adult page sit behind a two-step puzzle: a sum, then a word or letter match. A wrong answer starts the puzzle again, and too many wrong answers lock the gate for a few minutes. There are 5 difficulty levels per profile, set with `/child gate <name> <1-5>` and shown on the settings page.
- **Installable app**: add it to the home screen on iPad or Android and it opens full screen on the toddler view, with an offline screen that has no text.

### Bedtime mode
- `/bedtime` shows it. `/bedtime 18:30` sets the start (18:30 is the default). `/bedtime off` turns it off. Only admins can use it.
- From bedtime until the morning, the toddler view shows only approved videos with a sleepy word in the title, such as bed, bedtime, sleep, lullaby or goodnight (English and Norwegian). No match shows the sleeping face.
- The morning start is the day's schedule start (`/time start`), or 06:00 if none is set. The clock uses `BRG_TIMEZONE`.
- It works on the home grid, shuffle, channels, search and the play page, and is checked on the server.

### Signal instead of Telegram
- Telegram support is removed. Approvals and every admin command go through Signal, using a signal-cli daemon that runs next to the app.
- Messages come from **ApprovalBot**. Each request is a card with the video thumbnail, a bold title, the channel and length, and a Signal poll: Approve as Educational, Approve as Fun, Deny, allow or block the whole channel. If a poll can't be sent, or polls are turned off with `BRG_SIGNAL_POLLS=0`, you get short reply codes to type instead.
- After you choose, the same message is edited to show the result, so the chat doesn't fill up with follow-ups. An approved video lists commands to undo or change it later: `/revoke_<id>`, `/edu_<id>`, `/fun_<id>`.
- `/timer 5m` stops videos in 5 minutes and keeps them off for the rest of the day. `/kill` closes the app for 30 minutes (or `/kill 10m`): every page shows a sleeping face and anything playing stops within seconds. `/timer off` and `/kill off` undo them.
- `/top` lists the most watched channels and videos for a child over the last 7 days, or `/top 30` and so on.
- `/update` pulls and deploys the latest version from the chat. A small script on the host runs the update and sends the result back to the chat. See [PROD_RUNBOOK.md](PROD_RUNBOOK.md).
- Use a separate number for the bot. Scripts in `prod/` register it, check the SMS code and make the approvals group (`signal_register.sh`, `signal_make_group.sh`). Linking your own account is possible with `signal_link.sh`, but a separate number keeps your account out of it.
- Admins are listed in `BRG_SIGNAL_ADMIN`, as phone numbers or as Signal UUIDs for people who hide their number. Messages from anyone else, and from other groups, are ignored. Replayed messages are dropped and each sender is rate-limited.
- Set `BRG_NOTIFY_BACKEND=none` to run with no chat bot.

### Schedules and time limits
- `/time` shows today's status. `/time edu 120`, `/time fun 60` and `/time 90` set daily limits. `/time start 8am` and `/time stop 7pm` set the hours. `/time add 30` adds bonus minutes for today. `/time <day> ...` sets a different day.
- `/timer` and `/kill` stop videos now (see above). The time zone for all of this is `BRG_TIMEZONE`.

### Hardening
- PINs are stored as salted scrypt hashes instead of plain text.
- A strict Content Security Policy with no inline scripts or styles, and secure session cookies.
- The container runs as a non-root user with all capabilities dropped, and the port listens on localhost only, ready for `tailscale serve` or another HTTPS proxy.

### Home Assistant
Watch has a token-protected API and a custom integration for Home Assistant: a media player per child, sensors, a sleep timer, a close-the-app switch and a card. Setup and limits are in [docs/home-assistant.md](docs/home-assistant.md).
- Integration repository: [TIA568B/hawatch](https://github.com/TIA568B/hawatch), installed through HACS. The domain is `watch` and the card is `custom:watch-card`.
- The token is a Docker secret, named by `BRG_HA_TOKEN_FILE`. With no token the API answers 404.

### Security tooling
The `security/` folder holds the scans. Each writes reports to `security/reports/`.

| Script | What it does |
|--------|-------------|
| `security/run_sca.sh` | Dependency scan (pip-audit, osv-scanner, trivy) |
| `security/run_sast.sh` | Code scan (semgrep, bandit) and secret scan (gitleaks) on the files and the git history |
| `security/run_dast.sh` | OWASP ZAP scan of a staging copy. It refuses any other target. A daily job runs it. |
| `security/upstream_sync.sh` | Merges new BrainRotGuard commits in a temporary branch. Tests and the scans must pass. It never pushes and never deploys. |

`prod/update.sh` runs the SCA and SAST scans first and stops on any critical or high finding. To report a vulnerability, see [SECURITY.md](SECURITY.md).

### Look
- The Watch name, logo and a soft mint and lilac palette. Plain wording in the bot and web UI, without emoji on buttons.

The full list, with file names and tests, is in [CHANGES.md](CHANGES.md).

## Quick Start

> **Prerequisites:** [Docker](https://docs.docker.com/get-docker/) and a phone number for the bot's Signal account. Signal setup (signal-cli, linking, the approvals group) is in [PROD_RUNBOOK.md](PROD_RUNBOOK.md#signal-approvals-and-admin-branch-kidsafe-signal). New to this? The **[full setup guide](docs/setup.md)** walks through everything step by step.

```bash
git clone https://github.com/TIA568B/brainrotguard.git watch
cd watch
cp .env.example .env
cp config.example.yaml config.yaml
# Edit .env: PIN, BRG_TIMEZONE, Signal settings (see docs/setup.md)
docker compose up -d
```

Open `http://<your-server-ip>:8080` on the kid's tablet.

**Important:** You'll also want to [lock down the kid's device](docs/setup.md#step-5-lock-down-the-kids-device) so they can't bypass Watch by opening YouTube directly.

## What You'll Need

| Requirement | What It Is |
|-------------|-----------|
| **A computer that stays on** | Raspberry Pi, old laptop, or home server — anything running Docker |
| **Docker** | [Install Docker](https://docs.docker.com/get-docker/) |
| **Signal** | The messaging app where you'll receive approval requests |
| **A number for the bot** | A spare SIM or number for the ApprovalBot Signal account |
| **Device lockdown** | [Family Link](https://families.google.com/familylink/) (Android) or [Screen Time](https://support.apple.com/en-us/HT208982) (iOS) to restrict browser access |

> **Why Signal?** End-to-end encrypted, already on your phone, and the bot runs on your own server through signal-cli. Telegram support was removed in this fork.

> **Network note:** Watch runs on your home network. Your child's device needs to be on the same network to access the web UI. You can approve/deny from anywhere via Signal — you don't need to be home for that part.

## Documentation

- **[Setup Guide](docs/setup.md)** — device lockdown and Docker setup (install, Signal approvals, device lockdown)
- [Home Assistant](docs/home-assistant.md) — token, API, HACS integration, card, Tailscale problems
- [Running in production](PROD_RUNBOOK.md) — Signal setup, updates, backups, rollback, scheduled jobs
- [What was built](CHANGES.md) and [Changelog](CHANGELOG.md)
- [Configuration Reference](docs/configuration.md) — config.yaml options, environment variables, defaults
- [Locale Guide](i18n/locales/README.md) — how translations work and how to add a new language
- [Bot Commands](docs/bot-commands.md) — full command list for ApprovalBot
- [Troubleshooting](docs/troubleshooting.md) — common issues and fixes
- [Architecture](docs/architecture.md) — system diagrams and request flow
- [Design Decisions](docs/design-decisions.md) — why yt-dlp, SQLite, etc.
- [Running Without Docker](docs/running-without-docker.md) — plain Python setup (no containers)

## Credits

Watch started as a fork of **[BrainRotGuard](https://github.com/GHJJ123/brainrotguard)** by **[GHJJ123](https://github.com/GHJJ123)**, who designed and built the original approval flow, channel lists, time limits, profiles and web UI. Watch adds Signal approvals (ApprovalBot), toddler mode, the installable app and its own look, and keeps merging upstream changes.

If you like the idea, please go and star the [original project](https://github.com/GHJJ123/brainrotguard).

## License

[MIT](LICENSE), as the original. The original copyright notice is kept in the licence file.

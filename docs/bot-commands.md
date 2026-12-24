# ApprovalBot Commands

ApprovalBot is the Signal account that sends you video requests. Send these commands in the approvals group, or in a direct message to ApprovalBot, from a number listed in `BRG_SIGNAL_ADMIN`.

Signal has no buttons, so choices come as a **poll** under the message: tap an option to pick it. The first vote decides, the poll then closes, and the message is edited to show what happened. Menus with one choice, or more than 10, use short reply codes instead: reply with the code, for example `R 12`. Codes work once and expire after a day. If polls cannot be sent (or `BRG_SIGNAL_POLLS=0`), every menu uses codes.

## Getting Started

The bot talks only to listed admins. Telegram is not supported in Watch.

**New to Watch? Start here.** Send `/setup` and the bot walks you through everything — adding children, setting time limits, importing channels, and configuring Shorts. No need to memorize commands; each step offers reply codes.

| Command | What It Does |
|---------|-------------|
| `/setup` | **Recommended** — interactive setup wizard (children, time limits, channels, shorts) |
| `/start` | Same as `/setup` |
| `/time setup` | Focused wizard for schedule and time limit configuration only |

Most of the commands below are for quick manual adjustments after initial setup. Everything they do can also be done through `/setup` or `/time setup`.

---

## Approvals

When a child requests a video from a non-allowlisted channel, you get a Signal message with the thumbnail, title, channel and length, and reply codes to approve or deny it. These commands let you review the queue.

| Command | What It Does |
|---------|-------------|
| `/pending` | List videos waiting for your approval |
| `/approved` | List all approved videos with view counts |
| `/approved <search>` | Search approved videos by title |
| `/stats` | Summary: total approved, denied, pending, and views |

### Approval choices

Each request comes with a poll of these choices (the codes in brackets are used only when polls are off):

- **Approve as Educational** (`E 12`) / **Approve as Fun** (`A 12`): approve the video and tag it
- **Deny** (`D 12`): reject the video
- **Allow the whole channel as Educational / Fun**: allowlist the channel with that category and approve the video
- **Block the channel** (`B 12`): blocklist the channel and deny the video

After you choose, the poll closes and the request message is edited to show the outcome. An approved video's message ends with two commands, ready to send:
- `/revoke_<id>`: revoke approval (the video becomes denied)
- `/edu_<id>` or `/fun_<id>`: move the video to the other category without revoking

The `<id>` is the video's YouTube id, with any `-` written as `_`. `/approved` lists the `/revoke_` command of every approved video.

## Channel Management

Allowed channels auto-approve all future videos from that channel. Blocked channels auto-deny. Each allowed channel has a category (edu or fun) that determines which time budget it counts against.

| Command | What It Does |
|---------|-------------|
| `/channel` | Browse allowlisted channels, with reply codes to manage each |
| `/channel starter` | Browse and import kid-friendly starter channels |
| `/channel allow @handle [edu\|fun]` | Auto-approve all videos from a channel, optionally tagged as edu or fun |
| `/channel cat <name> edu\|fun` | Change an existing channel's category |
| `/channel unallow <name>` | Remove a channel from the allowlist |
| `/channel block @handle` | Auto-deny all videos from a channel |
| `/channel unblock <name>` | Remove a channel from the blocklist |

## Filters & Search

| Command | What It Does |
|---------|-------------|
| `/filter` | List active word filters |
| `/filter add <word>` | Hide videos with this word in the title (everywhere: catalog, Shorts, requests, search) |
| `/filter remove <word>` | Remove a word filter |
| `/search` | Search history (last 7 days) |
| `/search [days\|today\|all]` | See everything your child has searched for |

## Schedule

Playback is blocked outside the start/stop window. The child can still browse and search, just not watch.

| Command | What It Does |
|---------|-------------|
| `/time start <time>` | Set when watching is allowed to begin (e.g. `8am`, `9:30am`) |
| `/time stop <time>` | Set when watching must stop (e.g. `7pm`, `8:30pm`) |

## Time Limits

You can either set separate limits per category (edu vs fun) or a single combined limit — not both. Setting a category limit auto-clears the global limit, and vice versa.

| Command | What It Does |
|---------|-------------|
| `/time <min\|off>` | Set a simple daily limit (shared pool for all videos) |
| `/time edu <min\|off>` | Set daily limit for educational content (0 or off = unlimited) |
| `/time fun <min\|off>` | Set daily limit for entertainment content (0 or off = unlimited) |

## Bonus & Activity

| Command | What It Does |
|---------|-------------|
| `/time add <min>` | Grant bonus minutes for today (applies to both categories, stacks, resets tomorrow) |
| `/time` | Show today's status + weekly schedule overview |
| `/watch` | Today's watch activity grouped by edu/fun with per-category progress bars |
| `/watch yesterday` | Yesterday's watch activity |
| `/watch <N>` | Watch activity for N days ago |
| `/top` | Most watched channels and videos in the last 7 days, by minutes watched: the top 10 channels (with how many of their videos were watched) and the top 10 videos |
| `/top <N>` | The same for the last N days (up to 180, how long watch history is kept). Also `/top today` and `/top month` (30 days) |
| `/logs [days\|today]` | Activity report for a given period |

## Stop Now

These apply to every child at once.

| Command | What It Does |
|---------|-------------|
| `/timer 5m` | Stop videos in 5 minutes. Also `90s`, `1h`, `1h30m` or a plain number of minutes, up to 24h. When it goes off, whatever is playing stops and videos stay off for the rest of the day, so the child can't just start another one. |
| `/timer` | Show when the timer goes off |
| `/timer off` | Cancel the timer, or turn videos back on after it went off |
| `/kill` | Close the app for 30 minutes. Every page shows a sleeping face and the time it opens again, and anything playing stops within about 10 seconds. |
| `/kill 10m` | Close it for another length of time (up to 24h) |
| `/kill status` | Show whether the app is closed and until when |
| `/kill off` | Open it again now |

Home Assistant can do the same from a dashboard: its timer, close-the-app and bonus-minutes controls write the same settings as `/timer`, `/kill` and `/time add`. See [home-assistant.md](home-assistant.md).

## Bedtime mode

Admins only. From bedtime until the morning, the toddler view shows only approved videos with a sleepy word in the title (bed, bedtime, sleep, lullaby, goodnight, vuggevise, god natt and so on). Morning start is the day's `/time start`, or 06:00. The search page shows the chosen tile's videos that also have one of those words. If no video fits, the sleeping face shows.

| Command | What It Does |
|---------|-------------|
| `/bedtime` | Show the time now (in `BRG_TIMEZONE`), the bedtime, and whether bedtime mode is on now |
| `/bedtime 18:30` | Set bedtime (24-hour clock). 18:30 is the default |
| `/bedtime off` | Turn bedtime mode off |

## Day Overrides

Override schedule or limits for specific days of the week (e.g. longer screen time on weekends). You can also set these up through `/time setup`.

| Command | What It Does |
|---------|-------------|
| `/time <day> start\|stop <time>` | Set schedule for a specific day (e.g. `/time mon start 8am`) |
| `/time <day> edu\|fun <min\|off>` | Set category limit for a specific day |
| `/time <day> limit <min\|off>` | Set simple limit for a specific day |
| `/time <day>` | Show effective settings for a specific day |
| `/time <day> off` | Clear all overrides for a day (falls back to defaults) |
| `/time <day> copy <targets>` | Copy day overrides to other days (e.g. `weekdays`, `weekend`, `all`) |

Day names: mon, tue, wed, thu, fri, sat, sun. Copy targets: day names, weekdays, weekend, all.

## Shorts

YouTube Shorts are short vertical videos (under 60s). When enabled, they appear in a dedicated row on the homepage. When disabled, they're hidden from the catalog, search results, and channel filters. Shorts count toward edu/fun time budgets like regular videos.

| Command | What It Does |
|---------|-------------|
| `/shorts` | Show current Shorts status (enabled or disabled) |
| `/shorts on` | Enable Shorts — shows dedicated row on homepage, fetches from allowlisted channels |
| `/shorts off` | Disable Shorts — hides from homepage, catalog, and search results |

Shorts are disabled by default. Approved Shorts stay in the database when disabled — nothing is deleted.

## Homepage Display

Choose how the homepage loads videos: either a "Show More" button for batch loading, or infinite scroll that auto-fetches as you scroll.

| Command | What It Does |
|---------|-------------|
| `/autoload` | Show current homepage display mode |
| `/autoload on` | Enable infinite scroll — auto-fetch videos as you scroll down |
| `/autoload off` | Disable infinite scroll — use "Show More" button instead (default) |

Infinite scroll is disabled by default. Switching modes doesn't affect already-approved videos — it only changes how they're displayed.

## Search Mode

Turn off search for a profile so the child can only browse allowlisted channels and videos you've already approved. Useful for younger kids who aren't ready to search on their own. Applies per profile — use `/child` to pick the profile first.

| Command | What It Does |
|---------|-------------|
| `/searchmode` | Show whether search is on or off for the profile |
| `/searchmode off` | Hide the search bar and block new video requests |
| `/searchmode on` | Restore search and requests (default) |

With search off, the child's search bar disappears and `/search` and new requests are rejected on the server, so it can't be bypassed by typing a URL. Videos from allowlisted channels and already-approved videos keep working.

## Profiles

Manage child profiles. Each profile has its own PIN, watch history, and time budgets.

| Command | What It Does |
|---------|-------------|
| `/child` | List child profiles |
| `/child add <name> [pin]` | Add a new child profile with optional PIN |
| `/child remove <name>` | Remove a child profile |
| `/child rename <name> <new>` | Rename a child profile |
| `/child pin <name> [pin]` | Set or clear a child profile's PIN |
| `/child toddler <name> on\|off` | Turn the toddler view on or off for the profile |
| `/child gate <name> <1-5>` | Parent-gate puzzle level for the profile (1 easiest) |

## Other

| Command | What It Does |
|---------|-------------|
| `/help` | Show all available commands |
| `/changelog` | Show what's new in the latest version |
| `/update` | Ask the server to run `prod/update.sh` (backup, pull, scans, rebuild, redeploy). The result is sent to the chat when it finishes. Needs the host runner; see `PROD_RUNBOOK.md`. |

# Setup Guide

Full walkthrough for getting Watch running. If you know Docker already, the [Quick Start in the README](../README.md#quick-start) may be all you need.

Watch is a fork of [BrainRotGuard](https://github.com/GHJJ123/brainrotguard) by GHJJ123.

## Contents
- [Step 1: Install Watch](#step-1-install-watch)
- [Step 2: Set up approvals](#step-2-set-up-approvals)
- [Step 3: Start it up](#step-3-start-it-up)
- [Step 4: Make the child profile](#step-4-make-the-child-profile)
- [Step 5: Lock Down the Kid's Device](#step-5-lock-down-the-kids-device)
- [Using the Pre-Built Docker Image](#using-the-pre-built-docker-image)
- [Installing on Unraid](#installing-on-unraid)
- [Running Without Docker](#running-without-docker)
- [Optional extras](#optional-extras)

## Step 1: Install Watch

```bash
git clone https://github.com/TIA568B/brainrotguard.git watch
cd watch
cp .env.example .env
cp config.example.yaml config.yaml
```

Edit `.env`:

| Setting | What to put | Required? |
|---------|------------|-----------|
| `BRG_PIN` | A PIN the child enters to use the web UI. Leave empty to skip. | No |
| `BRG_BASE_URL` | Your server's LAN address, for example `http://192.168.1.100:8080`. Used for links in chat messages. | No |
| `BRG_TIMEZONE` | Your time zone, for example `Europe/London`. Default `America/New_York`. Schedules, limits and bedtime use it. | Yes, in practice |
| `BRG_SIGNAL_*`, `BRG_NOTIFY_BACKEND` | Approvals. See Step 2. | For approvals |

All settings are in the [Configuration Reference](configuration.md).

## Step 2: Set up approvals

Approvals come from **ApprovalBot** on Signal. Telegram support was removed from this fork. If you set `BRG_NOTIFY_BACKEND=none`, or no Signal account, Watch runs but sends no requests.

What you need:
- A phone number that can get an SMS or a call, for the bot's own Signal account. A separate number keeps your own account out of it.
- The signal-cli service. It is in `prod/docker-compose.prod.yml`, next to the app, on a private network.

The steps, in order:

1. Run `prod/signal_register.sh register <bot-number>`. Solve the captcha when asked.
2. Run `prod/signal_register.sh verify <bot-number> <admin1>,<admin2>`. Type the SMS code. This saves `BRG_SIGNAL_ACCOUNT` and `BRG_SIGNAL_ADMIN` in `prod/.env`.
3. Run `prod/signal_make_group.sh <admin1> <admin2>`. This makes the approvals group and saves `BRG_SIGNAL_GROUP_ID`.
4. On each phone, accept the group invite and send `/help`.

Admins can be phone numbers (E.164, such as `+44...`) or Signal UUIDs, for people who hide their number. Only listed admins can approve or run commands. Full detail, including linking your own account instead: the Signal section of [PROD_RUNBOOK.md](../PROD_RUNBOOK.md#signal-approvals-and-admin-branch-kidsafe-signal).

## Step 3: Start it up

For a plain install:

```bash
docker compose up -d
```

For the full stack with signal-cli, use the prod files (`prod/update.sh` builds, scans and starts them). See [PROD_RUNBOOK.md](../PROD_RUNBOOK.md).

Open `http://<your-server-ip>:8080` on the kid's tablet.

```bash
docker compose logs -f      # watch the log
docker compose down         # stop
git pull && docker compose up -d --build   # update by hand
```

You can also send `/update` in the approvals group. See [PROD_RUNBOOK.md](../PROD_RUNBOOK.md#update-from-chat-update).

## Step 4: Make the child profile

In the approvals group, send `/setup`. It walks you through profiles, time limits, channels and Shorts.

For a child who cannot read yet:

| Command | What it does |
|---------|-------------|
| `/child add <name>` | Make the profile |
| `/child toddler <name> on` | Turn on the toddler view: picture cards, one player, no typing |
| `/child gate <name> <1-5>` | Set how hard the parent-gate puzzle is |
| `/bedtime 18:30` | Bedtime mode starts at this time (the default is 18:30) |

On the tablet, open the web address, then **Add to Home Screen**. Watch opens full screen, and shows a picture-only screen when offline.

## Step 5: Lock Down the Kid's Device

Without this step, your kid can just open youtube.com in a browser or use the YouTube app and bypass Watch entirely. The recommended approach is to install Watch as a PWA and restrict browser access on the device.

### Android (Google Family Link)

1. **Install Watch as a PWA**: Open Chrome on the kid's tablet, go to `http://<your-server-ip>:8080`, tap the menu (three dots) > **Add to Home screen**. This creates a standalone app.
2. **Set up Family Link**: Install [Google Family Link](https://families.google.com/familylink/) on your phone and the kid's tablet.
3. **Block browser apps**: In Family Link, go to **Controls** > **App limits** and block Chrome, Samsung Internet, and any other browser apps. The Watch PWA will continue to work — it runs in its own app container.
4. **Block the YouTube app**: Also block the YouTube and YouTube Kids apps if installed.

### iOS / iPad (Screen Time)

1. **Install Watch as a PWA**: Open Safari, go to `http://<your-server-ip>:8080`, tap **Share** > **Add to Home Screen**.
2. **Enable Screen Time**: Go to **Settings** > **Screen Time** > **Content & Privacy Restrictions** > **Content Restrictions** > **Web Content**.
3. **Limit websites**: Choose **Allowed Websites Only** and add your Watch URL (for example `http://192.168.1.100:8080`). This blocks all other web browsing while keeping the PWA functional.

### DNS blocking (optional second layer)

DNS blocking closes a gap the app itself cannot: a second device, or a browser tab that simply goes to youtube.com directly. Whether it works depends on which embed origin Watch is using.

**With the default `youtube-nocookie.com` embeds** (v1.32.0+), it works. Block `www.youtube.com` and allow only what the embedded player needs:

```
@@||youtube-nocookie.com^
@@||googlevideo.com^
@@||ytimg.com^
```

The player loads from `youtube-nocookie.com`, and YouTube's own site does not serve pages on that domain — so blocking `www.youtube.com` stops direct browsing without stopping playback.

**With `BRG_EMBED_HOST=https://www.youtube.com`**, it cannot work. Playback requires allowing `www.youtube.com`, and DNS cannot tell an embedded player apart from a browser tab — same domain, same query. On that setting, use the device-level controls above instead.

**The tradeoff.** Nocookie embeds drop the signed-in Google session, so YouTube's bot detection may show "Sign in to confirm you're not a bot" on anonymous embedded playback. If that appears, set `BRG_EMBED_HOST=https://www.youtube.com` and restart — at the cost of the DNS enforcement described above. See upstream issues [GHJJ123/brainrotguard#36](https://github.com/GHJJ123/brainrotguard/issues/36) and [GHJJ123/brainrotguard#38](https://github.com/GHJJ123/brainrotguard/issues/38).

DNS blocking is bypassed by encrypted DNS (DoH), which most browsers enable without admin rights, and by a phone hotspot or VPN. Treat it as a layer, not a wall — the device-level controls above are what actually hold.

## Using the Pre-Built Docker Image

If you don't want to build from source, you can pull the pre-built image from GitHub Container Registry. It is published by the Docker Publish workflow when a release is made on this repository, so it exists only once there is a release. It supports both `amd64` and `arm64` (Raspberry Pi, Unraid, etc.).

```bash
docker pull ghcr.io/tia568b/brainrotguard:latest
```

Then use the example compose file instead of building locally:

```bash
# Download config and env templates
curl -O https://raw.githubusercontent.com/TIA568B/brainrotguard/main/config.example.yaml
curl -O https://raw.githubusercontent.com/TIA568B/brainrotguard/main/.env.example
curl -O https://raw.githubusercontent.com/TIA568B/brainrotguard/main/docker-compose.example.yml

# Set up your config
cp config.example.yaml config.yaml
cp .env.example .env
# Edit .env: PIN, base URL, time zone, Signal settings

# Start it
docker compose -f docker-compose.example.yml up -d
```

To update to a new version:
```bash
docker compose -f docker-compose.example.yml pull
docker compose -f docker-compose.example.yml up -d
```

## Installing on Unraid

> The template file still lists two Telegram fields. They are ignored: leave them empty and add the Signal variables as a normal Variable.

### Option A: Template File

Download the template XML to your Unraid flash drive, then use it from the Add Container dropdown:

1. Open an Unraid terminal (or SSH in) and run:
   ```bash
   wget -O /boot/config/plugins/dockerMan/templates-user/my-brainrotguard.xml \
     https://raw.githubusercontent.com/TIA568B/brainrotguard/main/unraid-template.xml
   ```
2. Go to **Docker** > **Add Container**
3. In the **Template** dropdown, select **Watch**
4. Fill in the Signal variables from [Step 2](#step-2-set-up-approvals) and your time zone
5. Click **Apply**

### Option B: Manual Install

If you prefer to set up each field yourself:

1. Go to **Docker** > **Add Container**
2. Fill in the top-level fields:

   | Field | Value |
   |-------|-------|
   | **Name** | `Watch` |
   | **Repository** | `ghcr.io/tia568b/brainrotguard:latest` |
   | **Icon URL** | `https://raw.githubusercontent.com/TIA568B/brainrotguard/main/web/static/watch-logo.png` |
   | **WebUI** | `http://[IP]:[PORT:8080]` |
   | **Network Type** | Bridge |

3. Click **Add another Path, Port, Variable, Label or Device** to add each of the following:

   **Port:**

   | Field | Value |
   |-------|-------|
   | Config Type | Port |
   | Name | `Web UI Port` |
   | Container Port | `8080` |
   | Host Port | `8080` |

   **Path (database volume):**

   | Field | Value |
   |-------|-------|
   | Config Type | Path |
   | Name | `Database` |
   | Container Path | `/app/db` |
   | Host Path | `/mnt/user/appdata/watch/db` |
   | Access Mode | Read/Write |

   **Variables (add each one separately):**

   | Name | Key | Value | Required |
   |------|-----|-------|----------|
   | Signal account | `BRG_SIGNAL_ACCOUNT` | The bot's number. Needs a signal-cli service next to the container. | For approvals |
   | Signal admins | `BRG_SIGNAL_ADMIN` | Numbers or Signal UUIDs, comma separated | For approvals |
   | PIN Code | `BRG_PIN` | PIN to protect the web UI (leave empty to skip) | No |
   | Base URL | `BRG_BASE_URL` | LAN address for links in chat messages (e.g. `http://192.168.1.50:8080`) | No |
   | Daily Watch Limit | `BRG_DAILY_LIMIT_MINUTES` | Minutes per day, 0 = unlimited (default: 120) | No |
   | Timezone | `BRG_TIMEZONE` | e.g. `America/New_York`, `Europe/London` | No |

4. Click **Apply**

The container will pull the image and start. Open `http://<your-unraid-ip>:8080` on the kid's tablet.

### Updating

When a new image is pushed, Unraid shows an update notification in the Docker tab. Click the container icon and select **Update** to pull the latest version.

## Running Without Docker

See [Running Without Docker](running-without-docker.md) for a plain Python setup.

## Optional extras

| Extra | Where |
|-------|-------|
| Home Assistant card and sensors | [home-assistant.md](home-assistant.md) |
| Backups, rollback, `/update`, scheduled jobs | [PROD_RUNBOOK.md](../PROD_RUNBOOK.md) |
| Security scans (SCA, SAST, DAST) and upstream sync | [Security tooling in the README](../README.md#security-tooling) |
| Problems | [troubleshooting.md](troubleshooting.md) |

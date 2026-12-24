# Troubleshooting

## The bot doesn't respond to commands

- Watch uses Signal. Telegram settings (`BRG_BOT_TOKEN`, `BRG_ADMIN_CHAT_ID`) are ignored.
- Check the log for "Signal bot started". "Signal not configured" means `BRG_SIGNAL_ACCOUNT` is empty.
- Check `BRG_NOTIFY_BACKEND` is `signal` (or unset), not `none`.
- Check the sender is in `BRG_SIGNAL_ADMIN`. A person who hides their number needs their Signal UUID there. Anyone else, and any other group, is ignored without a reply.
- Send the command in the approvals group or in a direct message to the bot. Messages older than 10 minutes are dropped, and each sender is limited to 20 a minute.
- Check signal-cli is healthy: `docker ps` shows the signal container as `healthy`. `prod/signal_register.sh status` lists its accounts.
- No polls shown? An older Signal app may not show them. Set `BRG_SIGNAL_POLLS=0` and reply with codes such as `A 12`.

## Videos won't play on the tablet

- If you set up DNS blocking, allow `youtube-nocookie.com`, `*.googlevideo.com` and `ytimg.com`. With `BRG_EMBED_HOST=https://www.youtube.com`, `www.youtube.com` must also be allowed.
- If you see "Sign in to confirm you're not a bot", set `BRG_EMBED_HOST=https://www.youtube.com` and restart. See [Player Embed Origin](configuration.md#player-embed-origin).
- Check the browser console for errors. Some ad blockers stop embedded video.
- A toddler video that starts muted: tap the big speaker button.

## The tablet shows a sleeping face

Any of these closes the app:
- `/kill` is on. `/kill status` shows until when. `/kill off` opens it.
- It is outside the hours from `/time start` and `/time stop`.
- A `/timer` has gone off. `/timer off` clears it.
- The daily limit is used up. `/time add 30` gives bonus minutes.

In the toddler view at bedtime, only sleepy videos play. If none match, you see the sleeping face. `/bedtime` shows the bedtime and whether it is on now. `/bedtime off` turns it off. Check `BRG_TIMEZONE`: a wrong zone shifts every time.

## The toddler view shows too few videos

Videos from a category whose time is spent are left off. Videos are also left off when bedtime mode is on and the title has no sleepy word.

## The parent gate keeps starting over

A wrong answer starts a new puzzle. After 5 wrong answers in 5 minutes the gate locks for a short while. Wait, then try again. A right answer opens it for 10 minutes. Set the level with `/child gate <name> <1-5>`. The gate state is in memory, so a restart gives a new puzzle.

## "Connection refused" when opening the web UI

- Confirm the container is running: `docker compose ps`
- Check logs: `docker compose logs`
- Make sure port 8080 isn't blocked by a firewall on the host.
- Behind HTTPS, check `BRG_HTTPS_ONLY`. With plain HTTP on a LAN and `BRG_HTTPS_ONLY=1`, the login cookie is not kept. Use HTTPS, or set `BRG_HTTPS_ONLY=0` on a trusted LAN only.

## Search returns no results

- yt-dlp may need updating. Rebuild the container: `docker compose up -d --build`
- YouTube sometimes changes its site, which breaks yt-dlp until a new release.

## The kid's tablet can still reach youtube.com

- DNS changes can take a few minutes. Clear the tablet's DNS cache or restart its Wi-Fi.
- Make sure the DNS blocker is applied to the right device and network.
- DNS blocking is a second layer. Use Family Link or Screen Time on the device. See [setup.md](setup.md#step-5-lock-down-the-kids-device).

## `/update` says "not set up" or nothing happens

The host needs the `prod/requests` folder and a runner that runs `prod/update_runner.sh` every minute. See [PROD_RUNBOOK.md](../PROD_RUNBOOK.md#update-from-chat-update). The result comes back to the chat. A result of `gate` means a scan found a critical or high problem.

## Home Assistant

### The integration says "The server answers, but its Home Assistant API is off"

No token is set on the server. Set `BRG_HA_TOKEN_FILE` to a file with a token of 32 or more characters and restart. See [home-assistant.md](home-assistant.md#1-create-the-token).

### Home Assistant cannot reach Watch over Tailscale

Symptom: the integration says "Cannot reach the server", but the address works from your laptop.

Cause: Home Assistant OS runs in its own network. The Tailscale add-on starts in user-space mode, so the host has no tailnet route and no tailnet DNS.

Fix, in order:

1. In the Home Assistant **Tailscale** add-on, open **Configuration** and set `userspace_networking: false`. Restart the add-on.
2. Point Home Assistant DNS at Tailscale's resolver, in the HA terminal:

   ```bash
   ha dns options --servers dns://100.100.100.100
   ha dns restart
   ```

3. Check the name resolves:

   ```bash
   getent hosts <machine>.<tailnet>.ts.net
   ```

4. Check the network, with the real name and port. `--resolve` skips DNS, so it shows whether the path works:

   ```bash
   curl -sk -o /dev/null -w '%{http_code}\n' --resolve <machine>.<tailnet>.ts.net:<port>:<tailscale-ip> https://<machine>.<tailnet>.ts.net:<port>/api/ha/state
   ```

   `401` is good: the server answered and wanted a token. No answer means the network is still broken. `404` means the API has no token on the server.

If step 3 fails but step 4 gives `401`, the problem is DNS: repeat step 2.

Behind a reverse proxy such as Nginx Proxy Manager with an HTTPS upstream on `tailscale serve`, add this to the proxy host's advanced settings. Without it, the proxy sends no server name and the TLS handshake fails (usually a 502):

```nginx
proxy_ssl_server_name on;
proxy_ssl_name <machine>.<tailnet>.ts.net;
```

More in [home-assistant.md](home-assistant.md#home-assistant-cannot-reach-watch-over-tailscale).

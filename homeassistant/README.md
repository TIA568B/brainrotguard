# KidSafe Watch for Home Assistant

See what a child is watching in [KidSafe Watch](https://github.com/TIA568B/brainrotguard) from Home Assistant, and control it: pause or play, a random video, a sleep timer, close the app. You get a media player tile per child, sensors, buttons, services and a Lovelace card.

This is a **local polling** integration. It talks to your own KidSafe server over your home network or Tailscale. Do not expose that API to the internet.

## Install with HACS

1. In HA open **HACS**, then the three dots, then **Custom repositories**.
2. Add `https://github.com/TIA568B/hawatch` and pick the type **Integration**.
3. Search for **KidSafe Watch** and **Download** it.
4. Restart Home Assistant.
5. **Settings, Devices & services, Add integration, KidSafe Watch.**

To install by hand, copy `custom_components/kidsafe/` into `<HA config>/custom_components/` and restart.

Needs Home Assistant 2024.6 or newer.

## Set up the token on the KidSafe server

The token is a secret file, mounted as a Docker secret. Do not put it in `config.yaml`, `.env` or git.

```bash
mkdir -p secrets && chmod 700 secrets
python3 -c "import secrets; print(secrets.token_urlsafe(48))" > secrets/ha_token
chmod 600 secrets/ha_token
```

In the KidSafe `docker-compose.yml`, enable the `ha_token` secret and `BRG_HA_TOKEN_FILE=/run/secrets/ha_token`, make the file readable by the container user, and restart. Without a token the API answers 404. The details are in the [KidSafe guide](https://github.com/TIA568B/brainrotguard/blob/main/docs/home-assistant.md).

## Add the integration

Enter the **server address** (for example `https://kidsafe.your-tailnet.ts.net`), the **token**, and whether to verify the TLS certificate. A wrong token, an unreachable server and a server with the API off each show their own message.

Per child you get a media player (title, channel, thumbnail, position, pause, play, next = random video), sensors for session length, watched today and time left, and a random-video button. On the server device: sleep timer end, requests waiting, bedtime mode, app closed, a cancel-timer button and an **App closed** switch.

Services: `kidsafe.set_timer`, `kidsafe.kill`, `kidsafe.cancel_timer`, `kidsafe.add_bonus_minutes`.

## The card

The integration loads the card on every dashboard. Add it:

```yaml
type: custom:kidsafe-card
entity: media_player.kid
```

It holds no token: it only calls HA services.

## Limits

HA polls every 10 seconds while something plays and every 60 seconds otherwise. A video in a hidden browser tab may show as idle. A `play` from HA may start muted on a tablet that blocks autoplay with sound. HA cannot push a child past a limit: `play` is still refused by the time limits, `/kill` and bedtime mode.

## Licence

MIT, as KidSafe.

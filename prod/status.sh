#!/usr/bin/env bash
# One-screen status. Exit 1 if the app or signal-cli is not running and healthy (used by the cron health check).
source "$(dirname "$0")/lib.sh"
H="$(health)"; echo "container : $H  ($(docker inspect -f '{{.State.Status}}, restarts={{.RestartCount}}, up since {{.State.StartedAt}}' kidsafe-prod 2>/dev/null))"
SIG="$(docker inspect -f '{{.State.Status}} {{.State.Health.Status}}' kidsafe-signal 2>/dev/null || echo missing)"
echo "signal-cli: $SIG  account: $(grep -q '^BRG_SIGNAL_ACCOUNT=+' "$PROD_DIR/.env" 2>/dev/null && echo linked || echo 'not linked')"
echo "image     : $(docker inspect -f '{{.Image}}' kidsafe-prod 2>/dev/null | cut -c1-19)"
echo "bind      : $(docker port kidsafe-prod 2>/dev/null | tr '\n' ' ')"
CODE="$(curl -s -o /dev/null -m 8 -w '%{http_code}' "$URL/static/favicon-32.png" 2>/dev/null)"; echo "https url : $URL -> HTTP $CODE"
echo "serve     : $(tailscale serve status 2>/dev/null | grep -A1 ':10000' | tr '\n' ' ')"
L="$(ls -1t "$BACKUPS"/videos-*.db 2>/dev/null | head -1)"
if [ -n "$L" ]; then echo "backup    : $(basename "$L") ($(( ($(date +%s) - $(stat -c %Y "$L")) / 3600 ))h old, $(ls "$BACKUPS"/videos-*.db | wc -l) kept)"; else echo "backup    : none"; fi
echo "disk      : $(df -h / | awk 'NR==2{print $4" free"}')"
[ "$SIG" != "running healthy" ] && echo "ALERT    : signal-cli is not running and healthy"
[ "$H" = healthy ] && [ "$CODE" = 200 ] && [ "$SIG" = "running healthy" ]

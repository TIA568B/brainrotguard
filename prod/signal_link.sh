#!/usr/bin/env bash
# Link signal-cli to YOUR Signal account as a secondary device named "KidSafe".
# The QR is valid for about 60 seconds: have Signal open at Settings > Linked devices > "+" before you run this.
#
#   prod/signal_link.sh            -> writes prod/signal-link.png, prints its path, waits for the scan,
#                                     then stores the account number in prod/.env and restarts the app.
#
# How: the running daemon's JSON-RPC startLink/finishLink (same as `signal-cli link -n KidSafe`, but it
# works while the daemon runs). Only the app container is on the daemon's network, so the calls go
# through it. The link URI is passed on stdin, never printed or logged; the PNG is deleted after the scan.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
PNG="$PROD_DIR/signal-link.png"
NAME="${SIGNAL_DEVICE_NAME:-KidSafe}"
for c in kidsafe-signal kidsafe-prod; do
  [ "$(docker inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || { echo "$c is not running"; exit 1; }
done
RPC='import json,sys,httpx
m=sys.argv[1]; p=json.loads(sys.stdin.read() or "{}")
r=httpx.post("http://signal-cli:8080/api/v1/rpc",json={"jsonrpc":"2.0","id":1,"method":m,"params":p},timeout=float(sys.argv[2]))
d=r.json()
if d.get("error"): sys.exit("signal-cli error %s" % d["error"].get("code"))
print(json.dumps(d.get("result") or {}))'
URI="$(echo '{}' | docker exec -i kidsafe-prod python -c "$RPC" startLink 30 \
       | python3 -c 'import json,sys; print(json.load(sys.stdin)["deviceLinkUri"])')"
( umask 077; printf '%s' "$URI" | docker exec -i kidsafe-signal qrencode -t PNG -s 10 -m 2 -o - > "$PNG" )
echo "$PNG"
echo "Scan it now in Signal > Settings > Linked devices (waiting up to 120 s)..."
RES="$(python3 -c 'import json,sys; print(json.dumps({"deviceLinkUri":sys.argv[1],"deviceName":sys.argv[2]}))' "$URI" "$NAME" \
       | docker exec -i kidsafe-prod python -c "$RPC" finishLink 130)" || { rm -f "$PNG"; echo "link not finished (QR expired or not scanned): run again"; exit 1; }
rm -f "$PNG"; unset URI
NUM="$(printf '%s' "$RES" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("number") or "")')"
[ -n "$NUM" ] || { echo "linked, but signal-cli returned no phone number: set BRG_SIGNAL_ACCOUNT in prod/.env by hand"; exit 1; }
python3 - "$PROD_DIR/.env" "$NUM" <<'PY'
import re, sys
p, num = sys.argv[1], sys.argv[2]
s = open(p).read()
def put(s, k, v, only_if_empty=False):
    m = re.search(rf"^{k}=(.*)$", s, re.M)
    if m and only_if_empty and m.group(1).strip():
        return s
    return re.sub(rf"^{k}=.*$", f"{k}={v}", s, flags=re.M) if m else s.rstrip("\n") + f"\n{k}={v}\n"
s = put(s, "BRG_SIGNAL_ACCOUNT", num)
s = put(s, "BRG_SIGNAL_ADMIN", num, only_if_empty=True)
open(p, "w").write(s)
PY
chmod 600 "$PROD_DIR/.env"
DC restart signal-cli >/dev/null
DC up -d app >/dev/null
echo "linked as device '$NAME'. Account and admin saved in prod/.env. Send /help to yourself (Note to Self) in Signal."

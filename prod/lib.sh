# shellcheck shell=bash
PROD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export REPO_DIR="$(dirname "$PROD_DIR")"
URL="${PROD_URL:-https://omen.tailc7afcd.ts.net:10000}"
BACKUPS="$PROD_DIR/backups"
DC() { docker compose -p kidsafe-prod -f "$PROD_DIR/docker-compose.prod.yml" --env-file "$PROD_DIR/.env" "$@"; }
health() { docker inspect -f '{{.State.Health.Status}}' "${1:-kidsafe-prod}" 2>/dev/null || echo missing; }
wait_healthy() { for _ in $(seq 1 "${1:-30}"); do [ "$(health "${2:-kidsafe-prod}")" = healthy ] && return 0; sleep 3; done; return 1; }

# signal-cli JSON-RPC: params JSON on stdin, result JSON on stdout. The daemon's API is only on the
# internal network, so calls go through the app container. Params (which may hold a captcha token or
# a code) travel on stdin only: never in argv, env, files or logs. Errors print code + short message.
_SIG_RPC='import json,sys,httpx
m,t=sys.argv[1],float(sys.argv[2]); p=json.loads(sys.stdin.read() or "{}")
try:
    r=httpx.post("http://signal-cli:8080/api/v1/rpc",json={"jsonrpc":"2.0","id":1,"method":m,"params":p},timeout=t)
    d=r.json()
except Exception as e:
    sys.exit("signal-cli %s: %s" % (m, type(e).__name__))
if d.get("error"):
    sys.exit("signal-cli %s error %s: %s" % (m, d["error"].get("code"), str(d["error"].get("message"))[:160]))
print(json.dumps(d.get("result")))'
sig_rpc() { docker exec -i kidsafe-prod python -c "$_SIG_RPC" "$1" "${2:-30}"; }

E164_RE='^\+[1-9][0-9]{6,14}$'
is_e164() { [[ "$1" =~ $E164_RE ]]; }

# env_set KEY VALUE: set one non-secret line in prod/.env (kept chmod 600)
env_set() {
  python3 - "$PROD_DIR/.env" "$1" "$2" <<'PY'
import re, sys
p, k, v = sys.argv[1:4]
s = open(p).read()
line = f"{k}={v}"
s = re.sub(rf"^{re.escape(k)}=.*$", lambda _m: line, s, flags=re.M) if re.search(rf"^{re.escape(k)}=", s, re.M) \
    else s.rstrip("\n") + "\n" + line + "\n"
open(p, "w").write(s)
PY
  chmod 600 "$PROD_DIR/.env"
}
env_get() { sed -n "s/^$1=//p" "$PROD_DIR/.env" | tail -1; }

# read_secret PROMPT -> $SECRET. Hidden when typed; also accepts a pipe. Never echoed or saved.
read_secret() {
  SECRET=""
  if [ -t 0 ]; then IFS= read -rs -p "$1: " SECRET; echo >&2; else IFS= read -r SECRET; fi
  SECRET="${SECRET//[[:space:]]/}"
}

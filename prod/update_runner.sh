#!/usr/bin/env bash
# Runs prod/update.sh when the bot's /update command has queued a request. Run it every minute
# on the host, as the user that runs update.sh by hand (cron or a systemd timer; see PROD_RUNBOOK.md).
# Does nothing when there is no request. One update at a time (flock). The request file's content
# is never read: it only means "run update.sh". The result goes to requests/update.result, which
# the bot sends to the admin chat and then deletes.
#
# The whole body is one function, read before it runs: update.sh does a git pull, which may
# change this file while it is running.
set -uo pipefail

main() {
  source "$(dirname "$0")/lib.sh"
  local req_dir="$PROD_DIR/requests" log_dir="$PROD_DIR/logs"
  exec 9>"$PROD_DIR/.update.lock"
  flock -n 9 || return 0                       # an update is already running
  # A "running" marker with the lock free was left by a run that never finished (e.g. a reboot).
  rm -f "$req_dir/update.running"
  [ -f "$req_dir/update.request" ] || return 0
  mv -f "$req_dir/update.request" "$req_dir/update.running" || return 1
  mkdir -p "$log_dir" && chmod 700 "$log_dir"
  local started log rc status
  started="$(date '+%Y-%m-%d %H:%M:%S %Z')"
  log="$log_dir/update-$(date +%Y%m%d-%H%M%S).log"
  "$PROD_DIR/update.sh" >"$log" 2>&1
  rc=$?
  if [ "$rc" -eq 0 ]; then status=ok
  elif grep -q "GATE FAILED" "$log"; then status=gate
  elif grep -q "rolled back, healthy" "$log"; then status=rolled_back
  else status=failed
  fi
  python3 - "$req_dir" "$status" "$rc" "$started" "$(date '+%Y-%m-%d %H:%M:%S %Z')" "$log" <<'PY'
import json, os, sys
d, status, rc, started, finished, log = sys.argv[1:7]
lines = [l.rstrip() for l in open(log, errors="replace") if l.strip()]
data = {"status": status, "exit_code": int(rc), "started": started, "finished": finished,
        "log_tail": "\n".join(lines[-15:]), "log_file": log}
tmp = os.path.join(d, ".update.result.tmp")
with open(tmp, "w") as f:
    json.dump(data, f)
os.chmod(tmp, 0o664)
os.replace(tmp, os.path.join(d, "update.result"))
PY
  rm -f "$req_dir/update.running"
  # Keep the newest 20 logs.
  ls -1t "$log_dir"/update-*.log 2>/dev/null | tail -n +21 | xargs -r rm -f
}

main "$@"
exit $?

#!/usr/bin/env bash
# Update prod: backup, pull, SCA+SAST gates, rebuild, redeploy, roll back if not healthy.
# Gates fail on any critical/high finding. Run from anywhere. Takes a few minutes: run detached if needed.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
cd "$REPO_DIR"
"$PROD_DIR/backup.sh"
OLD_IMG="$(docker inspect -f '{{.Image}}' kidsafe-prod 2>/dev/null || true)"
[ -n "$OLD_IMG" ] && docker tag "$OLD_IMG" kidsafe-prod:rollback
if git rev-parse --abbrev-ref @{u} >/dev/null 2>&1; then git pull --ff-only; else echo "no upstream for this branch: skipping git pull"; fi
# Gate fails closed: a scanner that exits non-zero, or a summary that is missing, older than this
# scan run, or lacks counts, stops the deploy. The old summary is removed so it can never be reused.
SUMMARY="$REPO_DIR/security/reports/summary.json"
SCAN_START="$(date +%s)"
rm -f "$SUMMARY"
for S in run_sca.sh run_sast.sh; do
  "$REPO_DIR/security/$S" >/dev/null 2>&1 || { echo "GATE FAILED: scanner $S failed. Not deploying."; exit 1; }
done
python3 - "$SUMMARY" "$SCAN_START" <<'PY' || { echo "GATE FAILED: critical/high findings, or no fresh complete report. Not deploying."; exit 1; }
import json, os, sys
path, start = sys.argv[1], int(sys.argv[2])
try:
    r = json.load(open(path))
    c = r["counts"]
    bad = {k: int(c[k]["critical"]) + int(c[k]["high"]) for k in ("sca", "sast")}
    stamps = [r["updated_at"], r["last_run"]["sca"], r["last_run"]["sast"]]
except Exception as e:
    print("GATE FAILED: report missing or incomplete (%s)" % type(e).__name__); sys.exit(1)
print("report updated_at:", r["updated_at"])
if os.path.getmtime(path) < start:
    print("GATE FAILED: report is older than this scan run"); sys.exit(1)
from datetime import datetime
try:
    if any(datetime.fromisoformat(t).timestamp() < start - 1 for t in stamps):
        print("GATE FAILED: report timestamps are older than this scan run"); sys.exit(1)
except Exception:
    print("GATE FAILED: report timestamps unreadable"); sys.exit(1)
print("gate counts (critical+high):", bad); sys.exit(1 if any(bad.values()) else 0)
PY
DC build
DC up -d
if wait_healthy 30; then echo "update ok"; exit 0; fi
echo "NOT healthy: rolling back"
if docker image inspect kidsafe-prod:rollback >/dev/null 2>&1; then
  docker tag kidsafe-prod:rollback kidsafe-prod:local
  DC up -d --no-build
  wait_healthy 30 && echo "rolled back, healthy" || echo "rollback ALSO unhealthy: see docker logs kidsafe-prod"
fi
exit 1

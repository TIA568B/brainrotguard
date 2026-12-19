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
"$REPO_DIR/security/run_sca.sh" >/dev/null 2>&1 || true
"$REPO_DIR/security/run_sast.sh" >/dev/null 2>&1 || true
python3 - "$REPO_DIR/security/reports/summary.json" <<'PY' || { echo "GATE FAILED: critical/high findings. Not deploying."; exit 1; }
import json,sys
c=json.load(open(sys.argv[1]))["counts"]
bad={k:c[k]["critical"]+c[k]["high"] for k in ("sca","sast")}
print("gate counts (critical+high):",bad); sys.exit(1 if any(bad.values()) else 0)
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

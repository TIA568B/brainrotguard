#!/usr/bin/env bash
# Switch the prod app to another image without rebuilding, then wait for health.
#   prod/rollback.sh                         -> run kidsafe-prod:rollback (tagged by update.sh before each update)
#   prod/rollback.sh kidsafe-prod:before-rollback   -> undo the last rollback
# The image that was running is kept as kidsafe-prod:before-rollback. The DB is not touched; if an update
# changed the schema, restore the backup taken by update.sh with prod/restore.sh.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
TARGET="${1:-kidsafe-prod:rollback}"
docker image inspect "$TARGET" >/dev/null 2>&1 || { echo "no image $TARGET"; exit 1; }
CUR="$(docker inspect -f '{{.Image}}' kidsafe-prod 2>/dev/null || true)"
NEW="$(docker image inspect -f '{{.Id}}' "$TARGET")"
[ -n "$CUR" ] && docker tag "$CUR" kidsafe-prod:before-rollback
docker tag "$NEW" kidsafe-prod:local
DC up -d --no-build app >/dev/null
if wait_healthy 30; then echo "app now runs $TARGET ($(echo "$NEW" | cut -c8-19)), healthy"; else echo "app NOT healthy on $TARGET"; exit 1; fi

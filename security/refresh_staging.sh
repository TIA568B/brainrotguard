#!/usr/bin/env bash
# Rebuild the staging copy from the repo and reseed its data. Idempotent. Run before every DAST.
#   STAGING_SOURCE_DB=/path/to/copy-of-live.db  -> seed from a COPY of live data, scrubbed
#                                                  (PINs, session secret, search history, titles of requests kept as-is).
#   (unset)                                     -> synthetic seed (one child profile, no PIN, sample rows).
# NEVER point STAGING_SOURCE_DB at the live file itself: copy it first (sqlite3 .backup).
set -euo pipefail
source "$(dirname "$0")/common.sh"
export REPO_DIR STAGING_PORT="${STAGING_PORT:-18080}"
C="docker compose -p kidsafe-staging -f $SEC_DIR/staging/docker-compose.staging.yml"
$C down -v >/dev/null 2>&1 || true
$C build -q
SEED="$(mktemp -d)"; trap 'rm -rf "$SEED"' EXIT
if [ -n "${STAGING_SOURCE_DB:-}" ]; then
  [ -f "$STAGING_SOURCE_DB" ] || { echo "STAGING_SOURCE_DB not found"; exit 1; }
  python3 - "$STAGING_SOURCE_DB" "$SEED/videos.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True); dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.execute("DELETE FROM settings WHERE key IN ('session_secret','last_notified_version')")
dst.execute("UPDATE profiles SET pin=''")      # PINs removed: ZAP gets auto-login coverage
dst.execute("DELETE FROM search_log")          # children's search history never leaves live
dst.commit(); dst.execute("VACUUM"); dst.close()
PY
fi
# create volume content, then start. Synthetic mode: the app bootstraps a default profile itself.
$C up --no-start >/dev/null
if [ -f "$SEED/videos.db" ]; then
  docker cp "$SEED/videos.db" kidsafe-staging:/app/db/videos.db
fi
$C up -d >/dev/null
for i in $(seq 1 40); do
  curl -fsS -o /dev/null "http://127.0.0.1:$STAGING_PORT/login" && { echo "staging up on 127.0.0.1:$STAGING_PORT"; exit 0; }
  sleep 2
done
echo "staging failed to start"; $C logs --tail 30; exit 1

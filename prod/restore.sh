#!/usr/bin/env bash
# Usage: prod/restore.sh <backup.db>   Stops the app, saves the current DB as a pre-restore backup, restores, starts, checks health.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
SRC="${1:?usage: restore.sh <backup.db>}"; [ -f "$SRC" ] || { echo "no such file"; exit 1; }
python3 -c "
import sqlite3,sys
c=sqlite3.connect('file:'+sys.argv[1]+'?mode=ro&immutable=1',uri=True)
assert c.execute('pragma integrity_check').fetchone()[0]=='ok'; c.execute('select count(*) from profiles')" "$SRC"
SRC="$(readlink -f "$SRC")"   # resolve first: backup.sh below must not change which file we restore
if [ "$(docker inspect -f "{{.State.Running}}" kidsafe-prod 2>/dev/null)" = true ]; then
  PRE="$("$PROD_DIR/backup.sh" | sed -n 's/^backup ok: //p')"
  mv "$PRE" "$BACKUPS/pre-restore-$(date +%Y%m%d-%H%M%S-%N).db"; echo "current DB saved as pre-restore-*.db in $BACKUPS"
fi
DC stop app
[ -f "$SRC" ] || { echo "backup file vanished: $SRC"; DC up -d; exit 1; }
docker run --rm -v kidsafe-prod-db:/db -v "$SRC":/in/b.db:ro alpine \
  sh -c 'rm -f /db/videos.db /db/videos.db-wal /db/videos.db-shm && cp /in/b.db /db/videos.db && chown 999:999 /db/videos.db && chmod 600 /db/videos.db'
DC up -d
wait_healthy 30 && echo "restore ok, app healthy" || { echo "app NOT healthy after restore"; exit 1; }

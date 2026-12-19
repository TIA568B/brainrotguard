#!/usr/bin/env bash
# Consistent SQLite backup (sqlite3 backup API inside the container), keep the newest 14.
set -euo pipefail
source "$(dirname "$0")/lib.sh"
mkdir -p "$BACKUPS"; chmod 700 "$BACKUPS"
TS="$(date +%Y%m%d-%H%M%S-%N)"; OUT="$BACKUPS/videos-$TS.db"
docker exec kidsafe-prod python -c "
import sqlite3
s=sqlite3.connect('file:/app/db/videos.db?mode=ro',uri=True); d=sqlite3.connect('/tmp/backup.db')
s.backup(d); d.close(); s.close()
c=sqlite3.connect('/tmp/backup.db'); assert c.execute('pragma integrity_check').fetchone()[0]=='ok'"
docker cp kidsafe-prod:/tmp/backup.db "$OUT"
docker exec kidsafe-prod rm -f /tmp/backup.db
chmod 600 "$OUT"
ls -1t "$BACKUPS"/videos-*.db 2>/dev/null | tail -n +15 | xargs -r rm -f
echo "backup ok: $OUT"

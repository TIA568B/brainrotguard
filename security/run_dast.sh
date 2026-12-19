#!/usr/bin/env bash
# DAST: OWASP ZAP (baseline by default, full active scan with ZAP_MODE=full) against the STAGING COPY.
# Config (env):
#   TARGET_URL      default http://kidsafe-staging:8080 (staging container, reached over its own docker network)
#   REFRESH         1 (default) = rebuild/reseed staging first (refresh_staging.sh); 0 = reuse running copy
#   ZAP_MODE        baseline (default, passive) | full (active attack; staging only)
#   PROD_URLS       space-separated URLs that must never be scanned (extra deny-list)
#   ALLOWED_HOSTS   hosts DAST may hit (default: kidsafe-staging, loopback). A staging copy of live
#                   on another host must be added here explicitly.
set -uo pipefail
source "$(dirname "$0")/common.sh"
TARGET_URL="${TARGET_URL:-http://kidsafe-staging:8080}"
ALLOWED_HOSTS="${ALLOWED_HOSTS:-kidsafe-staging localhost 127.0.0.1}"
host="$(python3 -c 'import sys,urllib.parse as u;print(u.urlparse(sys.argv[1]).hostname or "")' "$TARGET_URL")"
case " $ALLOWED_HOSTS " in *" $host "*) ;; *) echo "REFUSED: '$host' not in ALLOWED_HOSTS ($ALLOWED_HOSTS)"; exit 2;; esac
for p in ${PROD_URLS:-}; do
  [ "${TARGET_URL%/}" = "${p%/}" ] && { echo "REFUSED: target is listed in PROD_URLS"; exit 2; }
done
if [ "${REFRESH:-1}" = 1 ]; then "$SEC_DIR/refresh_staging.sh" || exit 1; fi
OUT="$REPORTS/dast"; mkdir -p "$OUT"; chmod 777 "$OUT"   # ZAP runs as uid 1000 in the container
NET=""; [ "$host" = kidsafe-staging ] && NET="--network kidsafe-staging-net"
case "${ZAP_MODE:-baseline}" in full) Z=zap-full-scan.py;; *) Z=zap-baseline.py;; esac
# shellcheck disable=SC2086
docker run --rm $NET -v "$OUT:/zap/wrk:rw" "$ZAP_IMG" $Z -t "$TARGET_URL" -J zap-report.json \
  -r zap-report.html -m 5 -I > "$OUT/zap.log" 2>&1
echo "zap exit $?"
python3 "$SEC_DIR/summarize.py" dast >/dev/null
echo "DAST reports in $OUT"

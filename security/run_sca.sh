#!/usr/bin/env bash
# SCA: resolve requirements.txt to exact versions inside a throwaway container
# (repo code is NOT executed; only PyPI packages are installed), then scan with
# pip-audit, osv-scanner and trivy (fs + Dockerfile config). Exit 0 always; read reports.
set -uo pipefail
source "$(dirname "$0")/common.sh"
OUT="$REPORTS/sca"; mkdir -p "$OUT"
# 1. resolve (read-only mount of requirements.txt, no repo code)
docker run --rm -v "$REPO_DIR/requirements.txt:/r.txt:ro" "$PY_IMG" \
  sh -c 'pip install -q --no-cache-dir -r /r.txt >/dev/null 2>&1; pip freeze' \
  | grep -v '^\s*$' > "$OUT/resolved-requirements.txt"
echo "resolved $(wc -l < "$OUT/resolved-requirements.txt") packages"
# 2. pip-audit on exact versions
"$VENV/bin/pip-audit" --no-deps --disable-pip -r "$OUT/resolved-requirements.txt" \
  -f json -o "$OUT/pip-audit.json" ; "$VENV/bin/pip-audit" --no-deps --disable-pip \
  -r "$OUT/resolved-requirements.txt" > "$OUT/pip-audit.txt" 2>&1
# 3. osv-scanner on resolved list
docker run --rm -v "$OUT:/in:ro" "$OSV_IMG" --lockfile=requirements.txt:/in/resolved-requirements.txt \
  --format json > "$OUT/osv.json" 2> "$OUT/osv.err"
docker run --rm -v "$OUT:/in:ro" "$OSV_IMG" --lockfile=requirements.txt:/in/resolved-requirements.txt \
  > "$OUT/osv.txt" 2>&1
# 4. trivy: vulns + secrets + misconfig (Dockerfile/compose) on repo, cache kept in a volume
docker run --rm -v trivy-cache:/root/.cache -v "$REPO_DIR:/src:ro" "$TRIVY_IMG" fs \
  --scanners vuln,misconfig,license --skip-dirs /src/.git,/src/graphify-out,/src/security \
  --format json -o /dev/stdout /src > "$OUT/trivy-fs.json" 2> "$OUT/trivy.err"
docker run --rm -v trivy-cache:/root/.cache -v "$REPO_DIR:/src:ro" "$TRIVY_IMG" fs \
  --scanners vuln,misconfig --skip-dirs /src/.git,/src/graphify-out,/src/security /src > "$OUT/trivy-fs.txt" 2>&1
python3 "$SEC_DIR/summarize.py" sca >/dev/null
echo "SCA reports in $OUT"

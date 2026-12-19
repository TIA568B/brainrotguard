#!/usr/bin/env bash
# SAST: semgrep (auto + python + docker rulesets), bandit, gitleaks (working tree + full git history).
set -uo pipefail
source "$(dirname "$0")/common.sh"
OUT="$REPORTS/sast"; mkdir -p "$OUT"; cd "$REPO_DIR"
EXCL=(--exclude security --exclude graphify-out --exclude .git)
"$VENV/bin/semgrep" scan --metrics=off --config p/python --config p/dockerfile --config p/secrets \
  --config p/owasp-top-ten --json -o "$OUT/semgrep.json" "${EXCL[@]}" . > "$OUT/semgrep.err" 2>&1
"$VENV/bin/semgrep" scan --metrics=off --config p/python --config p/dockerfile --config p/secrets \
  --config p/owasp-top-ten -o "$OUT/semgrep.txt" "${EXCL[@]}" . >/dev/null 2>&1
"$VENV/bin/bandit" -r . -x ./tests,./security,./graphify-out,./.git -f json -o "$OUT/bandit.json" -q 2>"$OUT/bandit.err"
"$VENV/bin/bandit" -r . -x ./tests,./security,./graphify-out,./.git -f txt -o "$OUT/bandit.txt" -q 2>/dev/null
# gitleaks: scans full git history (redacted output)
docker run --rm -v "$REPO_DIR:/src:ro" "$GITLEAKS_IMG" detect --source /src --redact \
  --report-format json --report-path /dev/stdout --exit-code 0 > "$OUT/gitleaks.json" 2> "$OUT/gitleaks.err"
python3 "$SEC_DIR/summarize.py" sast >/dev/null
echo "SAST reports in $OUT"

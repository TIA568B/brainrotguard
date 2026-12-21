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
# gitleaks: (1) full git history, (2) the tracked working tree (uncommitted edits included, ignored files such
# as prod/.env excluded). Containers run as our own uid and write JSON into $OUT, which we own. gitleaks exits 0
# with findings (--exit-code 0): findings are counted from the report, never hidden. A scan that fails to write
# a valid report is counted as one high finding ("scan did not run"), so a broken scan cannot read as clean.
# Known false positives live in .gitleaksignore (fingerprint = commit:file:rule:line); values are never printed.
GL=(docker run --rm --network none --user "$(id -u):$(id -g)" -v "$OUT:/out"
    -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*')
rm -f "$OUT"/gitleaks-history.json "$OUT"/gitleaks-tree.json "$OUT"/gitleaks.json
"${GL[@]}" -v "$REPO_DIR:/src:ro" "$GITLEAKS_IMG" detect --source /src --redact \
  --report-format json --report-path /out/gitleaks-history.json --exit-code 0 > /dev/null 2> "$OUT/gitleaks.err"
TREE="$(mktemp -d)"; trap 'rm -rf -- "$TREE"' EXIT
git -C "$REPO_DIR" ls-files -z --cached --exclude-standard | (cd "$REPO_DIR" && tar --null -T - -cf - 2>/dev/null) | tar -xf - -C "$TREE"
"${GL[@]}" -v "$TREE:/src:ro" "$GITLEAKS_IMG" detect --no-git --source /src --redact \
  --report-format json --report-path /out/gitleaks-tree.json --exit-code 0 > /dev/null 2>> "$OUT/gitleaks.err"
python3 - "$OUT" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1]); merged = []
for name in ("history", "tree"):
    try:
        data = json.loads((out / f"gitleaks-{name}.json").read_text())
        assert isinstance(data, list)
        # keep location and rule only: never the (redacted) match text
        merged += [{"scan": name, "RuleID": f.get("RuleID"), "File": f.get("File"), "StartLine": f.get("StartLine"),
                    "Commit": (f.get("Commit") or "")[:12]} for f in data]
    except Exception:
        merged.append({"scan": name, "RuleID": "scan-did-not-run"})
(out / "gitleaks.json").write_text(json.dumps(merged, indent=1))
PY
python3 "$SEC_DIR/summarize.py" sast >/dev/null
echo "SAST reports in $OUT"

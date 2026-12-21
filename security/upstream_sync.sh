#!/usr/bin/env bash
# Daily upstream sync with scan gates. Upstream content is untrusted DATA: it is never run on the host.
# Tests run in Docker with no network; scans are our own scripts (this folder), pointed at a temp worktree.
#
# Flow: fetch upstream -> nothing new? exit quietly -> temp worktree, branch upstream-sync/<date> =
# kidsafe-toddler + merge upstream/main -> gates (conflicts, tests, SCA, SAST, gitleaks, red flags) ->
# all green and no red flag: fast-forward kidsafe-toddler, DAST baseline on staging. Never redeploys prod,
# never pushes, never rewrites history. Outcome -> reports/summary.json "upstream_sync" and
# reports/upstream/<date>.md. Prints one line only when there is something to read (cron bell).
#
# Env (defaults in brackets): REPO [/home/dc/KidSafe]  BRANCH [kidsafe-toddler]  REMOTE [upstream]
#   UPSTREAM_REF [$REMOTE/main]  SKIP_FETCH [0]  SKIP_DAST [0]  STATE_DIR [security/state]
#   REPORTS [security/reports]  WORK_ROOT [$KIROCREW_SCRATCH or ~/.cache/kidsafe-upstream-sync]
set -uo pipefail
SEC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${REPO:-$(dirname "$SEC_DIR")}"
# Branch of record = the branch the prod checkout is on (kidsafe-signal now); override with BRANCH=
BRANCH="${BRANCH:-$(git -C "$REPO" symbolic-ref --short -q HEAD || echo kidsafe-signal)}"
REMOTE="${REMOTE:-upstream}"
UPSTREAM_REF="${UPSTREAM_REF:-$REMOTE/main}"
STATE_DIR="${STATE_DIR:-$SEC_DIR/state}"
export REPORTS="${REPORTS:-$SEC_DIR/reports}"
WORK_ROOT="${WORK_ROOT:-${KIROCREW_SCRATCH:-$HOME/.cache/kidsafe-upstream-sync}}"
TEST_BASE_IMG="python:3.11-slim"
G() { git -C "$REPO" "$@"; }
T() { timeout "$1" "${@:2}"; }      # every external step is time-boxed

mkdir -p "$STATE_DIR" "$REPORTS/upstream" "$WORK_ROOT"
exec 9>"$STATE_DIR/upstream_sync.lock"
flock -n 9 || exit 0                  # another run is active

NOW="$(date -Iseconds)"; DAY="$(date +%Y-%m-%d)"
NOTES=()
record() {  # record <status> <upstream_head>; merges one key into summary.json, keeps everything else
  python3 - "$REPORTS/summary.json" "$1" "$2" "$NOW" "$(printf '%s\n' "${NOTES[@]:-}")" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
try: d = json.loads(p.read_text())
except Exception: d = {}
d["upstream_sync"] = {"checked_at": sys.argv[4], "upstream_head": sys.argv[3], "status": sys.argv[2],
                      "notes": [n for n in sys.argv[5].splitlines() if n.strip()][:20]}
p.write_text(json.dumps(d, indent=2))
PY
}

# 1. fetch and compare with the last synced / last checked upstream commit
if [ "${SKIP_FETCH:-0}" != 1 ]; then
  T 110 git -C "$REPO" fetch --quiet --no-tags "$REMOTE" || { NOTES+=("git fetch $REMOTE failed"); record failed ""; echo "upstream-sync: FAILED (fetch)"; exit 1; }
fi
UP="$(G rev-parse --verify -q "$UPSTREAM_REF^{commit}")" || { NOTES+=("no ref $UPSTREAM_REF"); record failed ""; echo "upstream-sync: FAILED (no $UPSTREAM_REF)"; exit 1; }
LAST_FILE="$STATE_DIR/upstream_last.txt"; CHECKED_FILE="$STATE_DIR/upstream_checked.txt"
[ -s "$LAST_FILE" ] || G merge-base "$BRANCH" "$UP" > "$LAST_FILE"
LAST="$(cat "$LAST_FILE")"
if [ "$UP" = "$LAST" ] || G merge-base --is-ancestor "$UP" "$BRANCH"; then
  echo "$UP" > "$LAST_FILE"; NOTES+=("nothing new on $UPSTREAM_REF"); record up_to_date "$UP"; exit 0
fi
if [ "$(cut -d' ' -f1 "$CHECKED_FILE" 2>/dev/null)" = "$UP" ]; then
  exit 0                              # this upstream head was already judged (needs_review/failed): stay quiet
fi

# 2. temp worktree with the merge
SYNC="upstream-sync/$DAY"; G rev-parse -q --verify "refs/heads/$SYNC" >/dev/null && SYNC="$SYNC-$(date +%H%M%S)"
WT="$WORK_ROOT/upstream-sync-$$"
SCAN_REPORTS="$WORK_ROOT/upstream-sync-reports-$$"
cleanup() { G worktree remove --force "$WT" >/dev/null 2>&1; rm -rf -- "$SCAN_REPORTS"; }
trap cleanup EXIT
BASE="$(G merge-base "$BRANCH" "$UP")"
BRANCH_HEAD="$(G rev-parse "$BRANCH")"
G worktree add -q -b "$SYNC" "$WT" "$BRANCH" || { NOTES+=("worktree add failed"); record failed "$UP"; echo "upstream-sync: FAILED (worktree)"; exit 1; }
declare -A GATE
if git -C "$WT" -c user.name=upstream-sync -c user.email=upstream-sync@localhost \
     merge --no-ff --no-edit -q -m "Merge $UPSTREAM_REF ($(G rev-parse --short "$UP")) into $BRANCH" "$UP" >/dev/null 2>&1; then
  GATE[merge]=pass
else
  GATE[merge]=fail; NOTES+=("merge conflict: $(git -C "$WT" diff --name-only --diff-filter=U | tr '\n' ' ')")
  git -C "$WT" merge --abort >/dev/null 2>&1
fi

# 3a. red flags on the incoming upstream diff only (BASE..UP). Parsed as text on the host, never run.
REPORT="$REPORTS/upstream/$DAY.md"
FLAGS="$(G diff --no-color --unified=0 "$BASE" "$UP" | python3 -c '
import re, subprocess, sys
repo, base = sys.argv[1], sys.argv[2]
flags, f = [], None
SENS_FILE = re.compile(r"(^|/)(auth|middleware|pinhash|gate|helpers|shared|main|config)\.py$|routers/(auth|toddler)\.py$")
SENS_LINE = re.compile(r"\b(pin|session|csrf|csp|Content-Security-Policy|SessionMiddleware|https_only|password|secret|token|compare_digest)\b", re.I)
DANGER = re.compile(r"\b(eval|exec|subprocess|os\.system|os\.popen|pickle\.loads?|marshal|__import__|base64|b64decode|compile)\s*[\(\.]")
URL = re.compile(r"https?://([A-Za-z0-9.-]+)")
def known(host):
    return subprocess.run(["git","-C",repo,"grep","-q","-F",host,base,"--"],capture_output=True).returncode == 0
seen = set()
def add(msg):
    if msg not in seen: seen.add(msg); flags.append(msg)
for line in sys.stdin:
    if line.startswith("diff --git"):
        f = line.split(" b/",1)[1].strip()
        if f.startswith(".github/workflows/"): add(f"workflow file changed: {f}")
        if re.search(r"(^|/)(Dockerfile|entrypoint\.sh|docker-compose[^/]*\.ya?ml)$", f): add(f"container build/run file changed: {f}")
        if re.search(r"(^|/)(requirements[^/]*\.txt|setup\.py|pyproject\.toml|package(-lock)?\.json)$", f): add(f"dependency file changed: {f}")
        if SENS_FILE.search(f): add(f"auth/session/CSP-area file changed: {f}")
        continue
    if line.startswith("new file mode") and f and f.startswith(".github/"): add(f"new CI file: {f}")
    if not line[:1] in "+-" or line.startswith(("+++","---")): continue
    body = line[1:]
    if line[0] == "+":
        if f and re.search(r"requirements[^/]*\.txt$", f) and body.strip() and not body.startswith("#"):
            add(f"new/changed dependency: {body.strip()[:80]}")
        if f and f.endswith((".py",".js",".sh",".html")) and DANGER.search(body):
            add(f"dangerous call added in {f}: {DANGER.search(body).group(1)}")
        for h in URL.findall(body):
            if not known(h): add(f"new network host in {f}: {h}")
    if f and f.endswith((".py",".html",".js")) and SENS_LINE.search(body):
        add(f"auth/pin/session/CSP line changed in {f}")
print("\n".join(flags))
' "$REPO" "$BASE")"

# 3b. tests in Docker: image built from the merged requirements only (no repo code in the build context)
if [ "${GATE[merge]}" = pass ]; then
  RH="$(sha256sum "$WT/requirements.txt" | cut -c1-12)"; TEST_IMG="kidsafe-test:req-$RH"
  if ! docker image inspect "$TEST_IMG" >/dev/null 2>&1; then
    CTX="$(mktemp -d)"; cp "$WT/requirements.txt" "$CTX/"
    printf 'FROM %s\nCOPY requirements.txt /r.txt\nRUN pip install --no-cache-dir -r /r.txt pytest pytest-asyncio\nWORKDIR /app\n' "$TEST_BASE_IMG" > "$CTX/Dockerfile"
    T 900 docker build -q -t "$TEST_IMG" "$CTX" >/dev/null 2>&1; rm -rf -- "$CTX"
  fi
  if T 900 docker run --rm --network none --memory 1g --cpus 2 -v "$WT:/app:ro" -w /app \
       -e PYTHONDONTWRITEBYTECODE=1 "$TEST_IMG" \
       pytest -q -p no:cacheprovider --basetemp=/tmp/pt > "$WORK_ROOT/upstream-sync-tests.log" 2>&1; then
    GATE[tests]=pass
  else
    GATE[tests]=fail; NOTES+=("tests: $(tail -1 "$WORK_ROOT/upstream-sync-tests.log" | cut -c1-120)")
  fi
  TESTS_LINE="$(tail -1 "$WORK_ROOT/upstream-sync-tests.log" | cut -c1-120)"

  # 3c. SCA + SAST: our scripts, merged tree, separate report folder; compare with the baseline summary
  mkdir -p "$SCAN_REPORTS"
  REPO_DIR="$WT" REPORTS="$SCAN_REPORTS" T 1200 "$SEC_DIR/run_sca.sh" >/dev/null 2>&1
  REPO_DIR="$WT" REPORTS="$SCAN_REPORTS" T 1200 "$SEC_DIR/run_sast.sh" >/dev/null 2>&1
  SCAN="$(python3 - "$REPORTS/summary.json" "$SCAN_REPORTS/summary.json" <<'PY'
import json, sys
def ch(p, k):
    try: c = json.load(open(p))["counts"][k]; return c["critical"] + c["high"]
    except Exception: return None
for k in ("sca", "sast"):
    b, n = ch(sys.argv[1], k), ch(sys.argv[2], k)
    ok = n is not None and n == 0 and (b is None or n <= b)
    print(f"{k} {'pass' if ok else 'fail'} baseline={b} new={n}")
PY
)"
  while read -r k res rest; do GATE[$k]=$res; [ "$res" = pass ] || NOTES+=("$k critical/high: $rest"); done <<< "$SCAN"

  # 3d. gitleaks: incoming commits (every patch in BASE..UP, exported as a text file) + merged tree (files)
  GL_IMG="$(sed -n 's/^GITLEAKS_IMG="\(.*\)"/\1/p' "$SEC_DIR/common.sh")"
  mkdir -p "$SCAN_REPORTS/incoming"; G log -p --no-color --format='commit %H' "$BASE..$UP" > "$SCAN_REPORTS/incoming/incoming.patch"
  GLO="$SCAN_REPORTS/gitleaks"; mkdir -p "$GLO"; rm -f -- "$GLO"/*.json
  T 300 docker run --rm --network none --user "$(id -u):$(id -g)" -v "$SCAN_REPORTS/incoming:/src:ro" -v "$GLO:/out" "$GL_IMG" \
        detect --no-git --source /src --redact --report-format json --report-path /out/incoming.json --exit-code 0 >/dev/null 2>&1
  T 300 docker run --rm --network none --user "$(id -u):$(id -g)" -v "$WT:/src:ro" -v "$GLO:/out" "$GL_IMG" \
        detect --no-git --source /src --redact --report-format json --report-path /out/tree.json --exit-code 0 >/dev/null 2>&1
  GLN="$(python3 -c 'import json,sys
n=0
for p in sys.argv[1:]:
    try: n+=len(json.load(open(p)))
    except Exception: print("err"); sys.exit()   # a missing report = the scan did not run
print(n)' "$GLO/incoming.json" "$GLO/tree.json")"
  if [ "$GLN" = 0 ]; then GATE[gitleaks]=pass; else GATE[gitleaks]=fail; NOTES+=("gitleaks: ${GLN} finding(s) or scan error"); fi
fi

# 4. decide
ALL_PASS=1; for g in merge tests sca sast gitleaks; do [ "${GATE[$g]:-skip}" = pass ] || ALL_PASS=0; done
[ -n "$FLAGS" ] && NOTES+=("red flags: $(echo "$FLAGS" | wc -l) (see reports/upstream/$DAY.md)")
# A failed gate or any red flag needs a person; only tool errors above count as "failed".
if [ "$ALL_PASS" = 1 ] && [ -z "$FLAGS" ]; then STATUS=merged; else STATUS=needs_review; fi
if [ "$STATUS" = merged ]; then
  if [ "$(G rev-parse "$BRANCH")" != "$BRANCH_HEAD" ]; then
    STATUS=needs_review; NOTES+=("$BRANCH moved during the run; not fast-forwarded")
  elif [ "$(G rev-parse --abbrev-ref HEAD)" = "$BRANCH" ]; then
    if [ -n "$(G status --porcelain --untracked-files=no)" ]; then
      STATUS=needs_review; NOTES+=("$BRANCH checkout at $REPO has uncommitted changes; not fast-forwarded")
    else
      G merge --ff-only -q "$SYNC" || { STATUS=needs_review; NOTES+=("fast-forward failed"); }
    fi
  else
    G update-ref "refs/heads/$BRANCH" "$(G rev-parse "$SYNC")" "$BRANCH_HEAD"
  fi
fi
if [ "$STATUS" = merged ]; then
  echo "$UP" > "$LAST_FILE"
  cp -r "$SCAN_REPORTS/sca" "$SCAN_REPORTS/sast" "$REPORTS/" 2>/dev/null
  if [ "${SKIP_DAST:-0}" != 1 ]; then
    (cd "$SEC_DIR" && REPO_DIR="$REPO" ZAP_MODE=baseline T 1500 ./run_dast.sh >/dev/null 2>&1) || NOTES+=("DAST baseline did not finish")
  fi
  REPO_DIR="$REPO" python3 "$SEC_DIR/summarize.py" >/dev/null
  NOTES+=("fast-forwarded $BRANCH to $SYNC; prod NOT redeployed")
else
  NOTES+=("left $SYNC unmerged")
fi
echo "$UP $STATUS" > "$CHECKED_FILE"

# 5. report
{
  echo "# Upstream sync $DAY"
  echo
  echo "- Upstream: \`$UPSTREAM_REF\` at \`$(G rev-parse --short "$UP")\`, incoming range \`$(G rev-parse --short "$BASE")..$(G rev-parse --short "$UP")\`"
  echo "- Sync branch: \`$SYNC\` (local only, not pushed)"
  echo "- **Status: $STATUS**"
  echo
  echo "## Gates"
  echo
  echo "| Gate | Result |"; echo "|---|---|"
  for g in merge tests sca sast gitleaks; do echo "| $g | ${GATE[$g]:-skipped} |"; done
  echo "| red flags | $( [ -n "$FLAGS" ] && echo "$(echo "$FLAGS" | wc -l) found" || echo none ) |"
  [ -n "${TESTS_LINE:-}" ] && echo && echo "Tests: \`$TESTS_LINE\`"
  [ -n "${SCAN:-}" ] && echo && echo '```' && echo "$SCAN" && echo '```'
  echo
  echo "## Red flags"
  echo
  if [ -n "$FLAGS" ]; then echo "$FLAGS" | sed 's/^/- /'; else echo "None."; fi
  echo
  echo "## Incoming commits"
  echo
  echo '```'; G log --no-merges --format='%h %an %s' "$BASE..$UP" | head -100; echo '```'
  echo
  echo "## Incoming diffstat"
  echo
  echo '```'; G diff --stat=100 "$BASE" "$UP" | tail -60; echo '```'
  echo
  echo "## Notes"
  echo
  printf -- '- %s\n' "${NOTES[@]}"
} > "$REPORT"
record "$STATUS" "$UP"
echo "upstream-sync: $STATUS ($(G rev-parse --short "$UP")); report: $REPORT"
[ "$STATUS" = failed ] && exit 1 || exit 0

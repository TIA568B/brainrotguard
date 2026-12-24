#!/usr/bin/env python3
"""Rebuild reports/summary.json from scan outputs. Usage: summarize.py [sca|sast|dast]
(the named scan gets last_run=now). Counts only: no finding text, no secret values."""
import json, os, sys, datetime as dt
from pathlib import Path

SEC = Path(__file__).resolve().parent
R = Path(os.environ.get("REPORTS") or SEC / "reports")
R.mkdir(exist_ok=True)
zero = lambda: {"critical": 0, "high": 0, "medium": 0, "low": 0}
NORM = {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium", "MODERATE": "medium",
        "LOW": "low", "ERROR": "high", "WARNING": "medium", "INFO": "low"}

def load(p):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return None

def bump(c, sev, n=1):
    k = NORM.get(str(sev).upper())
    if k:
        c[k] += n

def sca():
    c = zero()
    pa = load(R / "sca/pip-audit.json")
    if pa is None or load(R / "sca/trivy-fs.json") is None:   # a missing report = the scan did not run: never "clean"
        bump(c, "HIGH")
    for d in (pa or {}).get("dependencies", []):
        for v in d.get("vulns", []):
            bump(c, "HIGH")  # pip-audit has no severity; count as high (conservative)
    t = load(R / "sca/trivy-fs.json")
    for r in (t or {}).get("Results", []):
        for v in r.get("Vulnerabilities") or []:
            bump(c, v.get("Severity"))
    return c

def sast():
    c = zero()
    s = load(R / "sast/semgrep.json")
    for r in (s or {}).get("results", []):
        bump(c, r["extra"]["severity"])
    b = load(R / "sast/bandit.json")
    for r in (b or {}).get("results", []):
        bump(c, r["issue_severity"])
    g = load(R / "sast/gitleaks.json")
    if g is None:                      # missing or unreadable report = the scan did not run: never "clean"
        bump(c, "HIGH")
    for _ in g or []:
        bump(c, "HIGH")
    t = load(R / "sca/trivy-fs.json")
    for r in (t or {}).get("Results", []):
        for m in r.get("Misconfigurations") or []:
            bump(c, m.get("Severity"))
    return c

def dast():
    c = zero()
    z = load(R / "dast/zap-report.json")
    for site in (z or {}).get("site", []):
        for a in site.get("alerts", []):
            bump(c, {"3": "HIGH", "2": "MEDIUM", "1": "LOW"}.get(str(a.get("riskcode")), ""))
    return c

def next_dast():
    now = dt.datetime.now().astimezone()
    n = now.replace(hour=0, minute=1, second=0, microsecond=0)
    if n <= now:
        n += dt.timedelta(days=1)
    return n.isoformat()

lr_file = R / ".last_run.json"
last = load(lr_file) or {"sca": None, "sast": None, "dast": None}
now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
if len(sys.argv) > 1 and sys.argv[1] in last:
    last[sys.argv[1]] = now
lr_file.write_text(json.dumps(last))
vf = SEC / "verdict.txt"
summary = {
    "updated_at": now,
    "trust_verdict": vf.read_text().strip() if vf.exists() else "unassessed",
    "counts": {"sca": sca(), "sast": sast(), "dast": dast()},
    "last_run": last,
    "next_dast_run": next_dast(),
}
prev = load(R / "summary.json") or {}
if "upstream_sync" in prev:          # owned by upstream_sync.sh; keep it across rescans
    summary["upstream_sync"] = prev["upstream_sync"]
(R / "summary.json").write_text(json.dumps(summary, indent=2))
print(json.dumps(summary))

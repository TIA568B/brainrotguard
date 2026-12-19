#!/usr/bin/env bash
# One-time setup: python venv (pinned) + docker image pulls. No sudo.
set -euo pipefail
source "$(dirname "$0")/common.sh"
[ -d "$VENV" ] || uv venv --python 3.12 "$VENV"
uv pip install -q --python "$VENV/bin/python" 'semgrep==1.97.0' 'bandit==1.8.3' 'pip-audit==2.9.0' 'setuptools<81'
for i in "$TRIVY_IMG" "$GITLEAKS_IMG" "$OSV_IMG" "$ZAP_IMG" "$PY_IMG"; do docker pull -q "$i"; done

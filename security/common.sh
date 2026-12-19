# shellcheck shell=bash
# Shared settings. Pinned tool versions: change here only.
SEC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="${REPO_DIR:-$(dirname "$SEC_DIR")}"
REPORTS="${REPORTS:-$SEC_DIR/reports}"
VENV="$SEC_DIR/.venv"
TRIVY_IMG="aquasec/trivy:0.58.2"
GITLEAKS_IMG="zricethezav/gitleaks:v8.23.2"
OSV_IMG="ghcr.io/google/osv-scanner:v1.9.2"
ZAP_IMG="ghcr.io/zaproxy/zaproxy:2.16.0"
PY_IMG="python:3.11-slim"
STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$REPORTS"

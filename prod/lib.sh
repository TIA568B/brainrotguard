# shellcheck shell=bash
PROD_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export REPO_DIR="$(dirname "$PROD_DIR")"
URL="${PROD_URL:-https://omen.tailc7afcd.ts.net:10000}"
BACKUPS="$PROD_DIR/backups"
DC() { docker compose -p kidsafe-prod -f "$PROD_DIR/docker-compose.prod.yml" --env-file "$PROD_DIR/.env" "$@"; }
health() { docker inspect -f '{{.State.Health.Status}}' kidsafe-prod 2>/dev/null || echo missing; }
wait_healthy() { for _ in $(seq 1 "${1:-30}"); do [ "$(health)" = healthy ] && return 0; sleep 3; done; return 1; }

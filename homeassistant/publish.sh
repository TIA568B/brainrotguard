#!/usr/bin/env bash
# Build the HACS layout of the KidSafe Watch integration inside a checkout of the hawatch repository.
#
#   homeassistant/publish.sh <path-to-hawatch-checkout>
#
# It copies the files, removes stale files under custom_components/kidsafe/ only, checks the layout
# and shows the target's status. It never commits and never sends anything to GitHub.
set -euo pipefail

src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "$#" -eq 1 ] || { echo "usage: $0 <path-to-hawatch-checkout>" >&2; exit 2; }
[ -d "$1" ] || { echo "not a directory: $1" >&2; exit 2; }
dst="$(cd "$1" && pwd)"
case "$dst/" in "$src/"*) echo "the target must not be inside $src" >&2; exit 2 ;; esac
[ "$dst" != "$src" ] || { echo "the target must not be the source" >&2; exit 2; }

# Stale files go, but only inside custom_components/kidsafe/.
rm -rf "$dst/custom_components/kidsafe"
mkdir -p "$dst/custom_components" "$dst/.github/workflows"
cp -R "$src/custom_components/kidsafe" "$dst/custom_components/kidsafe"
find "$dst/custom_components/kidsafe" -name '__pycache__' -type d -prune -exec rm -rf {} +
cp "$src/hacs.json" "$src/README.md" "$src/LICENSE" "$dst/"
cp "$src/.github/workflows/validate.yaml" "$dst/.github/workflows/validate.yaml"

# Layout check: HACS needs these at exactly this depth.
for f in custom_components/kidsafe/manifest.json hacs.json custom_components/kidsafe/frontend/kidsafe-card.js; do
  [ -f "$dst/$f" ] || { echo "missing in the output: $f" >&2; exit 1; }
done
version="$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$dst/custom_components/kidsafe/manifest.json")"
echo "copied KidSafe Watch $version into $dst (nothing committed, nothing uploaded)"

if command -v git >/dev/null 2>&1 && [ -e "$dst/.git" ]; then
  git -C "$dst" status --short
fi

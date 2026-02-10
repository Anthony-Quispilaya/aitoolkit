#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

RESEARCH_BIN="$REPO_ROOT/.venv/bin/research"

if [[ ! -x "$RESEARCH_BIN" ]]; then
  echo "research CLI not found at $RESEARCH_BIN" >&2
  echo "Run: scripts/setup_ubuntu.sh" >&2
  exit 2
fi

WORKSPACE="smoke"
URL="https://example.com"

# Ensure deterministic-ish output location by using a unique workspace name.
STAMP="$(date +%Y%m%d_%H%M%S)"
WORKSPACE="${WORKSPACE}_${STAMP}"

echo "[1/4] research doctor…"
"$RESEARCH_BIN" --workspace "$WORKSPACE" doctor

echo "[2/4] desktop snapshot…"
"$RESEARCH_BIN" --workspace "$WORKSPACE" site snap "$URL" --device desktop --full-page --above-fold --sections-auto >/dev/null

echo "[3/4] mobile snapshot…"
"$RESEARCH_BIN" --workspace "$WORKSPACE" site snap "$URL" --device mobile --full-page --above-fold --sections-auto >/dev/null

echo "[4/4] verifying artifacts…"

SITE_ROOT="$REPO_ROOT/research_library/sites/workspaces/$WORKSPACE"
if [[ ! -d "$SITE_ROOT" ]]; then
  echo "Expected site output directory missing: $SITE_ROOT" >&2
  exit 1
fi

# Find the most recent session directory.
# Layout: research_library/sites/workspaces/<workspace>/<domain>/<timestamp>_<id>/...
SESSION_DIR="$(find "$SITE_ROOT" -maxdepth 2 -mindepth 2 -type d -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)"
if [[ -z "${SESSION_DIR:-}" || ! -d "$SESSION_DIR" ]]; then
  echo "Could not locate a snapshot session directory under: $SITE_ROOT" >&2
  exit 1
fi

required_files=(
  "$SESSION_DIR/metadata.json"
)

for f in "${required_files[@]}"; do
  if [[ ! -f "$f" ]]; then
    echo "Missing required file: $f" >&2
    exit 1
  fi
done

# At least one screenshot should exist.
if ! find "$SESSION_DIR" -type f \( -iname '*.png' -o -iname '*.webp' -o -iname '*.jpg' -o -iname '*.jpeg' \) | head -n 1 | grep -q .; then
  echo "No screenshots found under: $SESSION_DIR" >&2
  exit 1
fi

echo "OK: smoke test passed. Output: $SESSION_DIR"

#!/usr/bin/env bash
set -euo pipefail

# Snapshot Website Tool bootstrap (Ubuntu)
# - Ensures base toolkit is installed (.venv, deps)
# - Installs Playwright Chromium + required OS libraries
# - Runs snapshot smoke test

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ "${EUID}" -eq 0 ]]; then
  echo "Do not run as root. Re-run without sudo; the script will sudo only for apt." >&2
  exit 2
fi

if ! command -v sudo >/dev/null 2>&1; then
  echo "sudo is required (install it or run as a user with admin privileges)." >&2
  exit 2
fi

echo "[1/5] Running base bootstrap (Python/venv/deps)…"
"$REPO_ROOT/scripts/bootstrap.sh"

echo "[2/5] Installing Playwright Chromium + OS deps (apt)…"
./.venv/bin/python -m playwright install --with-deps chromium

echo "[3/5] Installing optional snapshot Python deps (Pillow, PyYAML)…"
./.venv/bin/python -m pip install --upgrade pillow pyyaml >/dev/null

echo "[4/5] Installing common fonts for consistent rendering…"
sudo apt-get update -y >/dev/null
sudo apt-get install -y --no-install-recommends \
  fonts-liberation \
  fonts-noto \
  fonts-noto-color-emoji \
  >/dev/null

echo "[5/5] Running snapshot smoke test…"
"$REPO_ROOT/scripts/smoke_test_snapshot.sh"

echo
echo "Snapshot bootstrap complete. Try:"
echo "  ./.venv/bin/research site snap https://example.com --device desktop --full-page --above-fold --sections-auto"

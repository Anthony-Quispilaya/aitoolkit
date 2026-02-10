#!/usr/bin/env bash
set -euo pipefail

# Agentic Research CLI Toolkit - Ubuntu bootstrap
# - Installs Python 3 + build tooling
# - Creates a local venv in .venv
# - Installs this project (and dev deps)
# - Verifies the CLI works (doctor + minimal offline commands)

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ "${EUID}" -eq 0 ]]; then
  echo "Do not run as root. Re-run without sudo; the script will sudo only for apt."
  exit 2
fi

if ! command -v sudo >/dev/null 2>&1; then
  echo "sudo is required (install it or run as a user with admin privileges)."
  exit 2
fi

echo "[1/5] Installing system dependencies (Python, venv, pip, build tools)…"
sudo apt-get update -y
sudo apt-get install -y --no-install-recommends \
  ca-certificates \
  curl \
  git \
  python3 \
  python3-venv \
  python3-pip \
  build-essential \
  xdg-utils

echo "[2/5] Creating virtualenv (.venv)…"
python3 -m venv .venv

echo "[3/5] Upgrading pip tooling…"
.venv/bin/python -m pip install --upgrade pip setuptools wheel

echo "[4/5] Installing toolkit (editable + dev deps)…"
.venv/bin/python -m pip install -e ".[dev]"

# Optional: install Playwright browser for `research review-url --screenshot`
if [[ "${INSTALL_PLAYWRIGHT:-0}" == "1" ]]; then
  echo "[4.5/5] Installing Playwright Chromium (for screenshots)…"
  .venv/bin/python -m playwright install chromium >/dev/null
fi

echo "[5/5] Verifying CLI…"
.venv/bin/research doctor

# Smoke test: basic search/list/show in JSON mode
echo "Running smoke test (search -> list)..."
ENTRY_JSON="$(.venv/bin/research search 'test query' --max-sources 3 --depth 1 --recency-days 0 --json)"
ENTRY_ID="$(echo "$ENTRY_JSON" | .venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["id"])')"
.venv/bin/research list --json >/dev/null
.venv/bin/research show "$ENTRY_ID" --json >/dev/null

echo
echo "Setup complete. Activate venv with: source .venv/bin/activate"
echo "Then try: research search \"test query\""


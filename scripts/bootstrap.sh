#!/usr/bin/env bash
set -euo pipefail

# Canonical bootstrap entrypoint for clean Ubuntu machines.
# Keeps backward-compatible `setup_ubuntu.sh` as the implementation.

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${HERE}/setup_ubuntu.sh"

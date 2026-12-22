#!/usr/bin/env bash
set -euo pipefail

# SwipeDeck home-machine installer (macOS / Linux)
WORKDIR="${1:-$HOME/swipedeck}"
PYTHON_BIN="${PYTHON_BIN:-python3}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Error: Python 3.10+ is required." >&2
  exit 1
fi

mkdir -p "$WORKDIR"
"$PYTHON_BIN" -m pip install --upgrade pip >/dev/null 2>&1 || true
"$PYTHON_BIN" -m pip install -e .
swipe-deck init --dir "$WORKDIR"

echo ""
echo "SwipeDeck initialized in: $WORKDIR"
echo "Next steps:"
echo "  1. Edit $WORKDIR/.env and set SWIPE_BASE_URL to your private network overlay HTTPS address."
echo "  2. Run: cd $WORKDIR && swipe-deck serve"
echo "  3. Verify setup: cd $WORKDIR && swipe-deck doctor"

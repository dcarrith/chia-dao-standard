#!/usr/bin/env bash
# ==============================================================================
# Syncs CHIP-dcarrith-chia-dao-standard into a local clone of Chia-Network/chips
# so a CHIP-0001 compliant Pull Request can be opened directly upstream.
#
# Usage:
#   ./scripts/export_to_chips_fork.sh /path/to/chips-fork
# ==============================================================================
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 /path/to/Chia-Network-chips-fork" >&2
  exit 1
fi

TARGET_CHIPS_DIR="$(cd "$1" && pwd)"
SRC_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SLUG="chip-dcarrith-chia-dao-standard"

if [ ! -d "$TARGET_CHIPS_DIR/CHIPs" ] || [ ! -d "$TARGET_CHIPS_DIR/assets" ]; then
  echo "Error: $TARGET_CHIPS_DIR does not look like a Chia-Network/chips clone (missing CHIPs/ or assets/)." >&2
  exit 1
fi

echo ">>> Copying CHIP specification -> $TARGET_CHIPS_DIR/CHIPs/$SLUG.md"
cp "$SRC_ROOT/CHIPs/$SLUG.md" "$TARGET_CHIPS_DIR/CHIPs/$SLUG.md"

echo ">>> Syncing reference implementation & test suite -> $TARGET_CHIPS_DIR/assets/$SLUG/"
mkdir -p "$TARGET_CHIPS_DIR/assets/$SLUG"
rsync -a --delete \
  --exclude='.venv' \
  --exclude='__pycache__' \
  --exclude='.pytest_cache' \
  --exclude='.DS_Store' \
  "$SRC_ROOT/assets/$SLUG/" "$TARGET_CHIPS_DIR/assets/$SLUG/"

echo "✓ Export complete! Next steps in $TARGET_CHIPS_DIR:"
echo "  git checkout -b $SLUG"
echo "  git add CHIPs/$SLUG.md assets/$SLUG"
echo "  git commit -m 'Add CHIP: Chia DAO Standard (chia-dao-v1)'"

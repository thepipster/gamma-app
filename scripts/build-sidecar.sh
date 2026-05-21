#!/usr/bin/env bash
# Build the Python backend as a PyInstaller binary and place it in
# src-tauri/binaries/ with the correct Tauri target-triple suffix.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BACKEND_DIR="$PROJECT_ROOT/backend"
BINARIES_DIR="$PROJECT_ROOT/src-tauri/binaries"

echo "==> Detecting Rust target triple..."
TARGET=$(rustc -vV | grep '^host:' | awk '{print $2}')
echo "    Target: $TARGET"

# Activate conda env (required for SoapySDR Python bindings)
if command -v conda &>/dev/null; then
  eval "$(conda shell.bash hook)"
  conda activate gamma-backend
  echo "==> Activated conda env: gamma-backend"
fi

echo "==> Building PyInstaller binary..."
cd "$BACKEND_DIR"
pyinstaller gamma-backend.spec --clean --distpath dist

SRC="$BACKEND_DIR/dist/gamma-backend"
DEST="$BINARIES_DIR/gamma-backend-${TARGET}"

if [[ "$TARGET" == *"windows"* ]]; then
  SRC="${SRC}.exe"
  DEST="${DEST}.exe"
fi

echo "==> Copying binary to $DEST"
mkdir -p "$BINARIES_DIR"
cp "$SRC" "$DEST"
chmod +x "$DEST"

echo "==> Done. Run: npm run tauri:build"

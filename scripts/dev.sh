#!/usr/bin/env bash
# Run the Python backend in dev mode (without Tauri).
# Usage:
#   ./scripts/dev.sh           # real hardware
#   ./scripts/dev.sh --mock    # mock data (no hardware required)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/../backend"
VENV="$BACKEND_DIR/.venv"
CONDA_ENV="gamma-backend"

# --- Find conda without requiring 'conda init' to have been run ---------------
find_conda_bin() {
    # Check PATH first (works after 'conda init')
    if command -v conda &>/dev/null; then
        command -v conda
        return 0
    fi
    # Fall back to common install locations
    for candidate in \
        "$HOME/miniforge3/bin/conda" \
        "$HOME/mambaforge/bin/conda" \
        "$HOME/miniconda3/bin/conda" \
        "$HOME/anaconda3/bin/conda" \
        "/opt/homebrew/Caskroom/miniforge/base/bin/conda" \
        "/opt/miniforge3/bin/conda"
    do
        [ -x "$candidate" ] && echo "$candidate" && return 0
    done
    return 1
}

# --- Python resolution (priority order) --------------------------------------
# 1. gamma-backend conda env (has SoapySDR — needed for real HackRF)
# 2. Local .venv (auto-created, no SoapySDR — mock + Radiacode only)

CONDA_BIN="$(find_conda_bin 2>/dev/null || true)"

if [ -n "$CONDA_BIN" ]; then
    # Use 'conda info --base' to find the real base dir (handles symlinked binaries,
    # e.g. Homebrew's /opt/homebrew/bin/conda → .../Caskroom/miniforge/base)
    CONDA_BASE="$("$CONDA_BIN" info --base 2>/dev/null)"
    # shellcheck source=/dev/null
    source "$CONDA_BASE/etc/profile.d/conda.sh"

    if conda env list 2>/dev/null | grep -q "^${CONDA_ENV}[[:space:]]"; then
        conda activate "$CONDA_ENV"
        PYTHON=python
        echo "==> Using conda env: $CONDA_ENV"
    fi
fi

if [ -z "${PYTHON:-}" ]; then
    # Bootstrap a venv on first run (no conda / no gamma-backend env)
    if [ ! -d "$VENV" ]; then
        echo "==> Creating Python venv at backend/.venv ..."
        python3 -m venv "$VENV"
        echo "==> Installing Python dependencies ..."
        "$VENV/bin/pip" install --quiet --upgrade pip
        "$VENV/bin/pip" install --quiet websockets numpy scipy radiacode msgpack
        echo "==> Done. SoapySDR (real HackRF) requires conda — see README."
    fi
    PYTHON="$VENV/bin/python"
    echo "==> Using venv: $VENV"
fi

cd "$BACKEND_DIR"
exec "$PYTHON" main.py "$@"

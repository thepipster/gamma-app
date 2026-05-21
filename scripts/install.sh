#!/usr/bin/env bash
# =============================================================================
# install.sh — Full hardware setup for UAP Gamma Detector
#
# Installs and configures everything needed to run with real hardware:
#   - Homebrew (macOS package manager)
#   - Rust (for Tauri)
#   - Node.js via nvm (for the frontend)
#   - Miniforge (conda, required for SoapySDR Python bindings)
#   - conda env "gamma-backend" with SoapySDR + SoapyHackRF
#   - Python packages: radiacode, websockets, numpy, scipy, msgpack
#   - HackRF system tools (hackrf_info, hackrf_transfer)
#   - npm frontend dependencies
#
# Idempotent: safe to re-run at any time.
# Platform:   macOS (Apple Silicon or Intel)
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
CONDA_ENV="gamma-backend"
PYTHON_VERSION="3.11"

# ── Colours ──────────────────────────────────────────────────────────────────
BOLD="\033[1m"
GREEN="\033[0;32m"
YELLOW="\033[0;33m"
RED="\033[0;31m"
CYAN="\033[0;36m"
RESET="\033[0m"

step()  { echo -e "\n${BOLD}${CYAN}▶ $*${RESET}"; }
ok()    { echo -e "  ${GREEN}✓${RESET} $*"; }
skip()  { echo -e "  ${YELLOW}–${RESET} $* (already done)"; }
warn()  { echo -e "  ${YELLOW}⚠${RESET}  $*"; }
die()   { echo -e "\n${RED}✗ ERROR: $*${RESET}\n"; exit 1; }

# ── Helper: find conda regardless of shell init ──────────────────────────────
find_conda() {
    # Try common install locations if conda isn't in PATH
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
    command -v conda 2>/dev/null && echo "$(command -v conda)" && return 0
    return 1
}

activate_conda() {
    local conda_bin="$1"
    local conda_base
    # Use 'conda info --base' to find the real base dir (handles symlinked binaries,
    # e.g. Homebrew's /opt/homebrew/bin/conda → .../Caskroom/miniforge/base)
    conda_base="$("$conda_bin" info --base 2>/dev/null)"
    # shellcheck source=/dev/null
    source "$conda_base/etc/profile.d/conda.sh"
}

# =============================================================================
echo ""
echo -e "${BOLD}UAP Gamma Detector — Hardware Setup${RESET}"
echo -e "Root: ${ROOT_DIR}"
echo ""

# ── 1. Homebrew ──────────────────────────────────────────────────────────────
step "Homebrew"
if command -v brew &>/dev/null; then
    skip "Homebrew $(brew --version | head -1)"
else
    echo "  Installing Homebrew..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    # Add brew to PATH for Apple Silicon
    if [ -f /opt/homebrew/bin/brew ]; then
        eval "$(/opt/homebrew/bin/brew shellenv)"
    fi
    ok "Homebrew installed"
fi

# ── 2. Rust ──────────────────────────────────────────────────────────────────
step "Rust (required by Tauri)"
if command -v rustc &>/dev/null; then
    RUST_VER="$(rustc --version)"
    skip "$RUST_VER"
    # Tauri requires Rust ≥ 1.88 — update if needed
    # Extract minor version: "rustc 1.95.0 ..." → "95"
    RUST_MINOR="$(echo "$RUST_VER" | grep -oE '1\.[0-9]+' | head -1 | cut -d. -f2)"
    if [ -n "$RUST_MINOR" ] && [ "$RUST_MINOR" -lt 88 ]; then
        echo "  Rust $RUST_MINOR < 88 — updating to latest stable..."
        rustup update stable
        ok "Rust updated: $(rustc --version)"
    else
        ok "Version is sufficient for Tauri"
    fi
else
    echo "  Installing Rust via rustup..."
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y --no-modify-path
    # shellcheck source=/dev/null
    source "$HOME/.cargo/env"
    ok "Rust installed: $(rustc --version)"
fi

# ── 3. Node.js ───────────────────────────────────────────────────────────────
step "Node.js"
if command -v node &>/dev/null; then
    NODE_VER="$(node --version)"
    skip "Node $NODE_VER"
else
    # Install via nvm if available, otherwise homebrew
    if [ -s "$HOME/.nvm/nvm.sh" ]; then
        # shellcheck source=/dev/null
        source "$HOME/.nvm/nvm.sh"
        nvm install --lts
        ok "Node installed via nvm: $(node --version)"
    else
        brew install node@22
        brew link node@22 --force --overwrite 2>/dev/null || true
        ok "Node installed via Homebrew: $(node --version)"
    fi
fi

# ── 4. HackRF system tools ───────────────────────────────────────────────────
step "HackRF system tools (hackrf_info, hackrf_transfer)"
if command -v hackrf_info &>/dev/null; then
    skip "hackrf tools already installed ($(hackrf_info --version 2>&1 | head -1))"
else
    brew install hackrf
    ok "HackRF tools installed"
fi

# ── 5. Miniforge (conda) ─────────────────────────────────────────────────────
step "Miniforge / conda"
CONDA_BIN="$(find_conda 2>/dev/null || true)"
if [ -n "$CONDA_BIN" ]; then
    skip "conda found at $CONDA_BIN"
else
    echo "  Installing Miniforge..."
    ARCH="$(uname -m)"
    if [ "$ARCH" = "arm64" ]; then
        MINIFORGE_URL="https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-MacOSX-arm64.sh"
    else
        MINIFORGE_URL="https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-MacOSX-x86_64.sh"
    fi
    INSTALLER="/tmp/Miniforge3-installer.sh"
    curl -fsSL "$MINIFORGE_URL" -o "$INSTALLER"
    bash "$INSTALLER" -b -p "$HOME/miniforge3"
    rm -f "$INSTALLER"
    CONDA_BIN="$HOME/miniforge3/bin/conda"
    ok "Miniforge installed at $HOME/miniforge3"
fi

activate_conda "$CONDA_BIN"

# ── 6. conda env: gamma-backend ─────────────────────────────────────────────
step "conda environment: $CONDA_ENV (Python $PYTHON_VERSION)"
if conda env list 2>/dev/null | grep -q "^${CONDA_ENV}\s"; then
    skip "Environment '$CONDA_ENV' already exists"
    conda activate "$CONDA_ENV"
else
    echo "  Creating environment '$CONDA_ENV'..."
    conda create -y -n "$CONDA_ENV" python="$PYTHON_VERSION"
    conda activate "$CONDA_ENV"
    ok "Environment created"
fi

# ── 7. SoapySDR + HackRF + RTL-SDR modules ──────────────────────────────────
step "SoapySDR + HackRF + RTL-SDR modules (via conda-forge)"
if python -c "import SoapySDR" &>/dev/null 2>&1; then
    SOAPY_VER="$(python -c "import SoapySDR; print(SoapySDR.getAPIVersion())" 2>/dev/null)"
    skip "SoapySDR $SOAPY_VER already installed"
else
    echo "  Installing SoapySDR + HackRF + RTL-SDR modules (this may take a minute)..."
    conda install -y -c conda-forge soapysdr soapysdr-module-hackrf soapysdr-module-rtlsdr
    ok "SoapySDR installed"
fi

# Ensure both modules are present (may need separate install if soapysdr was pre-existing)
MISSING_MODS=()
PLUGIN_PATH="$(python -c "import os,sys; print(os.path.join(sys.prefix,'lib','SoapySDR','modules0.8'))" 2>/dev/null)"
[ ! -f "$PLUGIN_PATH/libHackRFSupport.so" ] && MISSING_MODS+=("soapysdr-module-hackrf")
[ ! -f "$PLUGIN_PATH/librtlsdrSupport.so" ] && MISSING_MODS+=("soapysdr-module-rtlsdr")
if [ ${#MISSING_MODS[@]} -gt 0 ]; then
    echo "  Installing missing modules: ${MISSING_MODS[*]}"
    conda install -y -c conda-forge "${MISSING_MODS[@]}"
    ok "Missing SoapySDR modules installed"
else
    ok "SoapySDR modules present: libHackRFSupport.so, librtlsdrSupport.so"
fi

# ── 8. Python packages ───────────────────────────────────────────────────────
step "Python packages (radiacode, websockets, numpy, scipy, msgpack)"
pip install --quiet --upgrade pip
pip install --quiet \
    "websockets>=16.0" \
    "numpy>=2.0" \
    "scipy>=1.13" \
    "msgpack>=1.1" \
    "radiacode>=0.3.5"
ok "Python packages installed"

# Verify Radiacode library
if python -c "from radiacode import RadiaCode; print('radiacode OK')" &>/dev/null 2>&1; then
    ok "radiacode library importable"
else
    warn "radiacode library could not be imported — check pip install output above"
fi

# ── 9. PyInstaller (for distribution builds) ─────────────────────────────────
step "PyInstaller (for building the distributable sidecar binary)"
if python -m pyinstaller --version &>/dev/null 2>&1; then
    skip "PyInstaller $(python -m pyinstaller --version)"
else
    pip install --quiet "pyinstaller>=6.0"
    ok "PyInstaller installed"
fi

# ── 10. npm frontend dependencies ────────────────────────────────────────────
step "npm frontend dependencies"
cd "$ROOT_DIR"
if [ -d node_modules ] && [ -f node_modules/.package-lock.json ]; then
    skip "node_modules already present"
else
    npm install --silent
    ok "npm packages installed"
fi

# ── 11. Hardware connectivity check ─────────────────────────────────────────
step "Hardware connectivity check"

echo "  Checking for HackRF..."
if command -v hackrf_info &>/dev/null; then
    HACKRF_OUTPUT="$(hackrf_info 2>&1 || true)"
    if echo "$HACKRF_OUTPUT" | grep -q "Found HackRF"; then
        ok "HackRF detected: $(echo "$HACKRF_OUTPUT" | grep 'Serial number' | head -1 | xargs)"
    else
        warn "HackRF not detected (is it plugged in?)"
        echo "        Run 'hackrf_info' after connecting the device to verify."
    fi
else
    warn "hackrf_info not found — brew install hackrf may have failed"
fi

echo ""
echo "  Checking for Radiacode 110..."
RADIACODE_CHECK="$(python -c "
from radiacode import RadiaCode
try:
    d = RadiaCode()
    print('FOUND')
except Exception as e:
    print(f'NOT_FOUND: {e}')
" 2>/dev/null || echo "NOT_FOUND: import error")"

if echo "$RADIACODE_CHECK" | grep -q "^FOUND"; then
    ok "Radiacode 110 detected and connected"
else
    REASON="$(echo "$RADIACODE_CHECK" | sed 's/NOT_FOUND: //')"
    warn "Radiacode not detected: $REASON"
    echo "        Connect the Radiacode 110 via USB-C and re-run this check:"
    echo "        python -c \"from radiacode import RadiaCode; d = RadiaCode(); print(d.dose_rate())\""
fi

# ── 12. Wire conda into the user's shell ─────────────────────────────────────
# This makes 'conda activate' work in new terminals without sourcing anything.
step "Initialising conda in your shell (~/.zshrc)"
DETECTED_SHELL="$(basename "${SHELL:-zsh}")"
if "$CONDA_BIN" init "$DETECTED_SHELL" 2>&1 | grep -q "no action taken"; then
    skip "conda already initialised for $DETECTED_SHELL"
else
    ok "conda initialised for $DETECTED_SHELL"
    NEED_RESTART=1
fi

# ── 13. Summary ──────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}${GREEN}════════════════════════════════════════════════════════${RESET}"
echo -e "${BOLD}${GREEN}  Setup complete!${RESET}"
echo -e "${BOLD}${GREEN}════════════════════════════════════════════════════════${RESET}"
echo ""

if [ "${NEED_RESTART:-0}" = "1" ]; then
    echo -e "  ${YELLOW}⚠  Open a new terminal tab${RESET} so conda activates correctly,"
    echo -e "  then run:"
    echo ""
else
    echo -e "  Run:"
    echo ""
fi

echo -e "    ${CYAN}# Terminal 1 — Python backend (real hardware)${RESET}"
echo -e "    conda activate $CONDA_ENV"
echo -e "    npm run backend:dev"
echo ""
echo -e "    ${CYAN}# Terminal 2 — Tauri dev window${RESET}"
echo -e "    npm run tauri:dev"
echo ""
echo -e "  Or run with ${BOLD}simulated data${RESET} (no hardware needed):"
echo ""
echo -e "    npm run backend:dev -- --mock  # Terminal 1"
echo -e "    npm run tauri:dev              # Terminal 2"
echo ""
echo -e "  Note: 'npm run backend:dev' auto-finds conda without needing"
echo -e "  'conda activate' — the manual activate is only if you want"
echo -e "  to use Python directly in the terminal."
echo ""

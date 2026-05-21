# UAP Gamma Detector

A desktop application for real-time RF and gamma radiation monitoring to help identify and record anomalies associated with UAP (Unidentified Aerial Phenomena). Interfaces with a **HackRF One** SDR and a **Radiacode 110** gamma sensor, displaying a live RF waterfall and gamma dose/spectrum panel.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│  Tauri (Rust shell)                                         │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐  │
│  │  WebView — Vue 3 + TypeScript (Vite)                 │  │
│  │                                                       │  │
│  │  App.vue                                             │  │
│  │   ├─ RFWaterfall.vue  ◄── useHackRF.ts              │  │
│  │   ├─ GammaPanel.vue   ◄── useRadiacode.ts           │  │
│  │   ├─ ControlPanel.vue ──► send() via WebSocket      │  │
│  │   └─ StatusBar.vue                                  │  │
│  │                                                       │  │
│  │  useWebSocket.ts ◄────────── ws://localhost:8765     │  │
│  └──────────────────────────────────────────────────────┘  │
│                  ▲ WebSocket (JSON)                         │
│                  │ spawn / kill on open / close             │
└──────────────────┼──────────────────────────────────────────┘
                   │ ws://localhost:8765
┌──────────────────▼──────────────────────────────────────────┐
│  Python sidecar  (gamma-backend)                            │
│                                                             │
│  main.py — asyncio.TaskGroup                               │
│   ├─ ws_server.py       pub/sub WebSocket fan-out          │
│   ├─ hackrf_stream.py   SoapySDR → FFT → rf_fft frames    │
│   │   └─ mock/mock_hackrf.py      (fallback)              │
│   └─ radiacode_stream.py  Radiacode 110 USB poller        │
│       └─ mock/mock_radiacode.py   (fallback)              │
└─────────────────────────────────────────────────────────────┘
         │                          │
   HackRF One (USB)        Radiacode 110 (USB)
   SoapySDR driver         radiacode pip library
```

### Key design decisions

| Concern | Choice | Why |
|---|---|---|
| Desktop shell | Tauri 2 | 10–20 MB binary vs Electron's 100+ MB; native macOS code signing |
| UI framework | Vue 3 + TypeScript | Reactive composables map cleanly to streaming data |
| Visualization | Canvas2D | Sufficient for 20 fps waterfall without WebGL complexity |
| SDR driver | SoapySDR + SoapyHackRF | Hardware-agnostic; swap in RTL-SDR/Airspy/USRP without code changes |
| Gamma driver | `radiacode` (PyPI) | First-class USB library for Radiacode 110; dose rate + spectrum API |
| Transport | WebSocket JSON | Simple, works with browser DevTools, reconnects automatically |
| Sidecar packaging | PyInstaller | Single binary bundled alongside Tauri; no Python install on end-user machine |

### WebSocket protocol (port 8765)

**Server → Client**
```jsonc
{"type":"rf_fft",        "ts":1234567890.1, "center_freq_hz":915000000, "sample_rate_hz":8000000, "bins":[...1024 dBFS values...], "len":1024}
{"type":"gamma_dose",    "ts":..., "dose_rate_usvh":0.123, "dose_total_usvh":5.0}
{"type":"gamma_spectrum","ts":..., "channels":1024, "counts":[...]}
```

**Client → Server**
```jsonc
{"type":"set_frequency",  "freq_hz":915000000}
{"type":"set_sample_rate","rate_hz":8000000}
{"type":"subscribe",      "streams":["rf_fft","gamma_dose","gamma_spectrum"]}
```

### Graceful degradation

Both hardware streams detect missing devices at startup and silently fall back to synthetic mock data. The `StatusBar` reflects which streams are live. Pass `--mock` to the backend to force mock mode regardless of what is plugged in.

---

## Prerequisites

### System requirements

- **macOS** (Apple Silicon or Intel) — primary target; Linux x86_64 also works
- **Node.js 22** (use `nvm use` or `nvm install 22`)
- **Rust** (stable, ≥ 1.88) — install via [rustup](https://rustup.rs)
- **conda** (Miniforge / Mambaforge recommended) — required for SoapySDR Python bindings; pip alone is not sufficient

### Hardware (optional for development)

- **HackRF One** — connected via USB. No additional drivers needed on macOS.
- **Radiacode 110** — connected via USB-C. No additional drivers needed on macOS.

Both devices are optional — the app runs fully on mock data without any hardware attached.

---

## Installation

### Quickstart — run the install script

The fastest path for a hardware-ready setup is the included install script. It handles everything in order and is safe to re-run:

```bash
git clone <repo-url>
cd gamma-app
bash scripts/install.sh
```

The script installs and configures:

| Step | What | Notes |
|------|------|-------|
| 1 | Homebrew | Skipped if already present |
| 2 | Rust (via rustup) | Required by Tauri; updates if < 1.88 |
| 3 | Node.js | Via nvm if available, otherwise Homebrew |
| 4 | HackRF system tools | `hackrf_info`, `hackrf_transfer` via Homebrew |
| 5 | Miniforge (conda) | Downloaded from conda-forge if not found |
| 6 | conda env `gamma-backend` | Python 3.11 |
| 7 | SoapySDR + SoapyHackRF | Via conda-forge (not pip-installable) |
| 8 | Python packages | `radiacode`, `websockets`, `numpy`, `scipy`, `msgpack` |
| 9 | PyInstaller | For building the distributable sidecar binary |
| 10 | npm dependencies | `npm install` |
| 11 | Hardware check | Detects HackRF and Radiacode 110 if plugged in |

At the end it prints exact commands to start both terminals.

---

### Manual setup (alternative)

If you prefer to install dependencies yourself:

**1. System tools**

```bash
brew install hackrf    # HackRF utilities
```

**2. Rust** (if not already installed)

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
rustup update stable
```

**3. Python environment — mock / Radiacode-only (no conda required)**

The dev script auto-creates a venv on first run:

```bash
npm run backend:dev -- --mock
# Creates backend/.venv and installs: websockets numpy scipy radiacode
```

**4. Python environment — full HackRF hardware support**

SoapySDR's Python bindings are not on PyPI and require conda-forge:

```bash
# Install Miniforge if you don't have conda:
curl -fsSL https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-MacOSX-arm64.sh | bash

conda create -n gamma-backend python=3.11
conda activate gamma-backend
conda install -c conda-forge soapysdr soapysdr-module-hackrf
pip install -r backend/requirements.txt
```

The dev script detects the `gamma-backend` conda env automatically.

**5. npm dependencies**

```bash
npm install
```

---

## Development

Run the Python backend and the Tauri dev server in separate terminals. The app detects a running backend and skips spawning a second one, so this workflow has full hot-module replacement on the frontend while the backend stays persistent.

**Terminal 1 — Python backend**

```bash
# With real hardware (auto-detects both devices, falls back to mock if absent):
npm run backend:dev

# Force mock mode (no hardware required):
npm run backend:dev -- --mock
```

You can verify the backend is running:
```bash
# Should print a stream of JSON frames
websocat ws://localhost:8765
```

**Terminal 2 — Tauri dev server**

```bash
npm run tauri:dev
```

A native window opens at 1400×900 with full HMR. The frontend connects to `ws://localhost:8765` and starts rendering data immediately.

### Environment variables

Create `.env.development.local` to override defaults:

```bash
# Tell the sidecar to use mock data when Tauri spawns it automatically
VITE_MOCK_BACKEND=true
```

---

## Building for distribution

### 1. Build the Python sidecar binary

```bash
conda activate gamma-backend
pip install pyinstaller
npm run backend:build
```

This runs `scripts/build-sidecar.sh`, which:
1. Detects the host Rust target triple (`rustc -vV`)
2. Runs PyInstaller on `backend/gamma-backend.spec`
3. Copies the output to `src-tauri/binaries/gamma-backend-<target-triple>`

### 2. Build the Tauri application

```bash
npm run tauri:build
```

Output is in `src-tauri/target/release/bundle/`:
- **macOS**: `macos/gamma-app.app` + `dmg/gamma-app_0.1.0_aarch64.dmg`

> **macOS code signing:** Set `APPLE_CERTIFICATE`, `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, and `APPLE_ID`/`APPLE_PASSWORD` environment variables before `tauri:build` for a signed + notarized build. See the [Tauri signing docs](https://tauri.app/distribute/sign/macos/).

---

## Project structure

```
gamma-app/
├── backend/                    Python sidecar source
│   ├── main.py                 Entry point (asyncio, --mock / --port flags)
│   ├── ws_server.py            WebSocket pub/sub server
│   ├── hackrf_stream.py        HackRF One → SoapySDR → FFT → rf_fft frames
│   ├── radiacode_stream.py     Radiacode 110 USB poller
│   ├── mock/
│   │   ├── mock_hackrf.py      Synthetic FFT frames (noise + drifting carriers)
│   │   └── mock_radiacode.py   Synthetic dose/spectrum (Cs-137 background)
│   ├── requirements.txt
│   ├── requirements-dev.txt    + pyinstaller
│   └── gamma-backend.spec      PyInstaller build spec
│
├── src/                        Vue 3 frontend
│   ├── App.vue                 Root layout, sidecar lifecycle
│   ├── components/
│   │   ├── RFWaterfall.vue     Canvas2D scrolling waterfall, blue→red colormap
│   │   ├── GammaPanel.vue      Dose rate + energy spectrum bar chart
│   │   ├── StatusBar.vue       Live device connection status
│   │   └── ControlPanel.vue    Frequency and sample rate controls
│   ├── composables/
│   │   ├── useWebSocket.ts     Auto-reconnecting WebSocket base
│   │   ├── useHackRF.ts        RF stream consumer + setFrequency/setSampleRate
│   │   └── useRadiacode.ts     Gamma stream consumer
│   └── types/protocol.ts       TypeScript types for all WebSocket messages
│
├── src-tauri/
│   ├── src/lib.rs              start_backend / stop_backend Tauri commands
│   ├── tauri.conf.json         Window config, externalBin sidecar registration
│   ├── capabilities/
│   │   └── default.json        Shell sidecar execute permission
│   └── binaries/               PyInstaller output placed here (not committed)
│
├── scripts/
│   ├── install.sh              One-command full hardware setup (run this first)
│   ├── dev.sh                  Run Python backend standalone
│   └── build-sidecar.sh        PyInstaller → src-tauri/binaries/<triple>
│
├── vite.config.ts
└── package.json
```

---

## Troubleshooting

**HackRF not detected**
```bash
# Check the device is visible
python -c "import SoapySDR; print(SoapySDR.Device.enumerate())"
# Should show: [{'driver': 'hackrf', ...}]
```

**Radiacode not detected**
```bash
python -c "from radiacode import RadiaCode; d = RadiaCode(); print(d.dose_rate())"
```

**Backend port already in use**
```bash
# Use a custom port
npm run backend:dev -- --port 8766
# Then update WS_URL in src/composables/useHackRF.ts and useRadiacode.ts
```

**SoapySDR import fails in Python**
SoapySDR must be installed via conda-forge (not pip). Ensure you are inside the `gamma-backend` conda env:
```bash
conda activate gamma-backend
python -c "import SoapySDR; print('OK')"
```
If you only need mock mode or the Radiacode sensor, SoapySDR is not required — use `--mock`.

**PyInstaller build fails on SoapySDR plugin**
SoapySDR loads device plugins (`.so` files) from a runtime directory. If the bundled binary can't find the HackRF plugin, set:
```bash
export SOAPY_SDR_PLUGIN_PATH="$(conda info --base)/envs/gamma-backend/lib/SoapySDR/modules0.8"
```
and add this path to the `datas` list in `backend/gamma-backend.spec`.

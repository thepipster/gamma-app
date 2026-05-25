# UAP Gamma Detector

A desktop application for real-time RF and gamma radiation monitoring to help identify and record anomalies associated with UAP (Unidentified Aerial Phenomena). Interfaces with a **HackRF One** SDR and a **Radiacode 110** gamma sensor, displaying a live RF waterfall, gamma dose/spectrum panel, and an E-field band-energy chart.

## Documentation

| Document | Contents |
|---|---|
| [docs/methodology.md](docs/methodology.md) | Detection hypothesis, anomaly detection algorithms, capture format |
| [docs/signal-processing.md](docs/signal-processing.md) | SDR pipeline, FFT, EMA, waterfall rendering, performance |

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
│   ├─ radiacode_stream.py  Radiacode 110 USB poller        │
│   └─ pi_receiver.py     Remote Pi sensor ingest           │
└─────────────────────────────────────────────────────────────┘
         │                          │
   HackRF / RTL-SDR (USB)  3-4 remote Raspberry Pi nodes
   SoapySDR driver         Radiacode + optional SDR sensors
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
{"type":"rf_fft",        "ts":1234567890.1, "center_freq_hz":915000000, "sample_rate_hz":8000000,
 "bins":[...1024 dBFS values...], "len":1024, "sweep_mode":false}
{"type":"gamma_dose",    "ts":..., "dose_rate_usvh":0.123, "count_rate":7.2, "dose_total_usvh":5.0}
{"type":"gamma_spectrum","ts":..., "channels":1024, "counts":[...], "a0":0,"a1":3.0,"a2":0.001, "duration_s":1.0}
{"type":"device_status", "device":"hackrf"|"radiacode", "mode":"hardware"|"unavailable"}
{"type":"samples_saved", "filename":"anomaly_915000kHz_...", "n_frames":1200, "duration_s":60.0}
{"type":"captures_list", "captures":[{"filename":"...","freq_hz":915000000,"unix_ts":...,"size_bytes":...}]}
```

**Client → Server**
```jsonc
{"type":"set_frequency",  "freq_hz":915000000}
{"type":"set_sample_rate","rate_hz":8000000}
{"type":"set_sweep",      "enabled":true, "start_hz":400000000, "stop_hz":1200000000}
{"type":"set_sweep",      "enabled":false}
{"type":"save_samples",   "anomaly_freq_hz":915000000, "label":"optional"}
{"type":"list_captures"}
{"type":"delete_capture", "filename":"anomaly_915000kHz_1718000000.npz"}
{"type":"scan_hardware"}
{"type":"subscribe",      "streams":["rf_fft","gamma_dose","gamma_spectrum","device_status"]}
```

### Graceful degradation

Hardware streams report `unavailable` when a local device is absent and continue rescanning. Remote Pi nodes reconnect automatically, replay stored samples after intermittent network drops, and remain visible in the UI so a temporary Wi-Fi loss does not erase context.

---

## Prerequisites

### System requirements

- **macOS** (Apple Silicon or Intel) — primary target; Linux x86_64 also works
- **Node.js 22** (use `nvm use` or `nvm install 22`)
- **Rust** (stable, ≥ 1.88) — install via [rustup](https://rustup.rs)
- **conda** (Miniforge / Mambaforge recommended) — required for SoapySDR Python bindings; pip alone is not sufficient

### Hardware

- **HackRF One** or compatible RTL-SDR — connected locally over USB or attached to a remote Pi.
- **Radiacode 110** — attached to remote Raspberry Pi nodes for gamma monitoring.
- **3-4 Raspberry Pi nodes** — deployed as remote sensor agents for distributed gamma/RF collection.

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

**3. Python environment — Radiacode / remote Pi only (no conda required)**

The dev script auto-creates a venv on first run. Local SDR support still needs the conda environment below because SoapySDR is not pip-installable.

```bash
npm run backend:dev
# Creates backend/.venv and installs: websockets numpy scipy radiacode msgpack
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
npm run backend:dev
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
├── docs/
│   ├── methodology.md          Detection hypothesis, algorithms, capture format
│   └── signal-processing.md   SDR pipeline, FFT, EMA, rendering, performance
│
├── backend/                    Python sidecar source
│   ├── main.py                 Entry point (asyncio, --port flag)
│   ├── ws_server.py            WebSocket pub/sub server
│   ├── hackrf_stream.py        HackRF One → SoapySDR → FFT → rf_fft frames
│   ├── radiacode_stream.py     Radiacode 110 USB poller
│   ├── pi_receiver.py          Remote Pi WebSocket receiver + replay status
│   ├── pi_config.py            Remote Pi configuration store
│   ├── pi_deployer.py          Pi agent deployment and connection tests
│   ├── captures/               RF anomaly .npz files (auto-created)
│   ├── gamma_captures/         Gamma anomaly .npz files (auto-created)
│   ├── requirements.txt
│   ├── requirements-dev.txt    + pyinstaller
│   └── gamma-backend.spec      PyInstaller build spec
│
├── src/                        Vue 3 frontend
│   ├── App.vue                 Root layout, sidecar lifecycle
│   ├── components/
│   │   ├── RFWaterfall.vue     Waterfall (2D/3D), spectrum, energy, E-field charts
│   │   │                         • Scrolling waterfall with 5 colour palettes
│   │   │                         • Per-bin EMA anomaly detection
│   │   │                         • Band-energy (E-field) ΔdB chart
│   │   │                         • Drag-to-zoom + hardware sweep sync
│   │   │                         • Click marker, anomaly list, capture save
│   │   ├── GammaPanel.vue      Dose rate gauge + energy spectrum bar chart
│   │   ├── StatusBar.vue       Live device connection status
│   │   └── ControlPanel.vue    Frequency, sample rate, sweep controls
│   ├── composables/
│   │   ├── useWebSocket.ts     Auto-reconnecting WebSocket base
│   │   ├── useHackRF.ts        RF stream consumer + command senders
│   │   ├── useRadiacode.ts     Gamma stream consumer
│   │   ├── usePiSensors.ts     Remote Pi gamma/RF stream tracking
│   │   └── useDeviceStatus.ts  Device mode tracking (hardware/unavailable)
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
Local SDR support requires SoapySDR from conda-forge. Ensure you are inside the `gamma-backend` conda env:
```bash
conda activate gamma-backend
python -c "import SoapySDR; print('OK')"
```
Remote Pi gamma monitoring and Radiacode-only workflows can run from the local venv without SoapySDR.

**PyInstaller build fails on SoapySDR plugin**
SoapySDR loads device plugins (`.so` files) from a runtime directory. If the bundled binary can't find the HackRF plugin, set:
```bash
export SOAPY_SDR_PLUGIN_PATH="$(conda info --base)/envs/gamma-backend/lib/SoapySDR/modules0.8"
```
and add this path to the `datas` list in `backend/gamma-backend.spec`.

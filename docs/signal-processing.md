# Signal Processing Pipeline

Technical reference for the DSP and rendering pipeline. Read [methodology.md](methodology.md) for the detection rationale.

---

## Backend: SDR → FFT Frames

### IQ acquisition

```
SoapySDR (CF32 stream)
  └─ readStream() → complex64 array, 131 072 samples per chunk (~16 ms at 8 MHz)
```

Each sample is a complex number `I + jQ` representing the in-phase and quadrature components of the received signal. The HackRF delivers 8-bit I and 8-bit Q, promoted to float32 by SoapySDR.

### DC removal

```python
samples = samples - samples.mean()
```

Direct-conversion receivers (used in the HackRF and most RTL-SDR dongles) produce a large spike at 0 Hz (center frequency) from LO leakage into the receive path. Subtracting the complex mean of the block cancels this before the FFT, preventing it from masking real signals near center.

### Decimation

The 131 072-sample chunk is decimated to FFT\_SIZE (1024) samples by taking every `dec`-th sample:

```python
dec = len(samples) // FFT_SIZE   # = 128 at 8 MHz
samples = samples[::dec][:FFT_SIZE]
```

This reduces the FFT to only the number of frequency bins needed for display. No anti-aliasing filter is applied before decimation — the intent is display-rate visualization, not precision measurement.

### Windowed FFT

```python
window  = np.blackman(FFT_SIZE)
fft_out = np.fft.fftshift(np.fft.fft(samples * window))
power   = np.abs(fft_out) ** 2
db      = 10 * log10(power)
db     -= db.max()          # normalize: peak → 0 dBFS
```

- **Blackman window**: side-lobe suppression ~−60 dB at the cost of a slightly wider main lobe (compared to Hann). Good choice for a display whose primary goal is identifying whether a signal is present, not measuring its exact bandwidth.
- **fftshift**: reorders the FFT output so the DC bin is in the center, matching the natural left=low/right=high frequency orientation.
- **Normalization to 0 dBFS**: the absolute power depends on gain settings and the USB transfer pipeline. Normalizing to the frame's peak makes cross-frame comparisons meaningful for anomaly detection. The Y axis is therefore relative dBFS, not an absolute power level.

### Frame structure (WebSocket)

```jsonc
{
  "type": "rf_fft",
  "ts": 1718000000.123,         // Unix timestamp, float
  "center_freq_hz": 915000000,  // center of the captured band
  "sample_rate_hz": 8000000,    // = instantaneous bandwidth
  "bins": [-23.1, -45.2, ...],  // 1024 dBFS values, DC-centered
  "len": 1024,
  "sweep_mode": false           // true when stitched from multiple hops
}
```

---

## Sweep Mode Pipeline

When the sweep range spans more than one sample-rate-wide slice, the backend performs multiple frequency hops and stitches the results:

```
for each hop center:
    setFrequency(center)
    discard one chunk    ← settling time; the AGC and PLL need ~16 ms to lock
    capture one chunk
    FFT (non-normalized)
    append bins to composite[]

composite -= composite.max()   ← global normalization across all hops

if len(composite) > 2048:
    downsample to 2048 via integer index mapping
```

The settling-frame discard is critical: without it, the first chunk after a retune captures the transition transient rather than the new frequency, producing a garbage bin.

The downsampled composite is reported with `center_freq_hz = (start + stop) / 2` and `sample_rate_hz = stop − start`, so the frontend's existing `startHz = center − sampleRate/2` formula gives the correct frequency axis regardless of how many hops were taken.

---

## Frontend: Rendering Pipeline

### Canvas layout

All canvases are drawn at logical pixels `W × H` (W = 1024) but allocated at `W × DPR` physical pixels for HiDPI displays. `ctx.setTransform(DPR, 0, 0, DPR, 0, 0)` is applied once per draw call so all coordinates are written in logical pixels.

| Canvas | Logical size | Content |
|---|---|---|
| `freqAxisRef` | 1024 × 28 | Frequency tick marks and labels |
| `waterfallRef` | 1024 × 400 | Scrolling time–frequency heat map |
| `chartRef` | 1024 × 210 | Spectrum / energy / time series chart |
| `bandRef` | 1024 × 100 | Band-energy ΔdB time series |

### Waterfall rendering

The waterfall is a full-canvas `ImageData` object (1024 × 400 × 4 bytes = 1.6 MB) kept in memory. On each new frame:

```
data.copyWithin(W × 4, 0, W × (H−1) × 4)   ← shift all rows down by one
paint new row at offset 0                     ← newest frame at the top
ctx.putImageData(imageData, 0, 0)
```

`copyWithin` is a native typed-array operation that moves 1.63 MB with a single call. This is the bottleneck-free path; JavaScript `for` loops over individual pixels would be ~10× slower.

### Color LUT

Each palette is pre-computed as a 256-entry RGB lookup table:

```typescript
lut[i * 3]     = R   // for intensity i ∈ [0, 255]
lut[i * 3 + 1] = G
lut[i * 3 + 2] = B
```

`dbToRgb(db)` converts a dBFS value to an index `i = round((db − DB_MIN) / (DB_MAX − DB_MIN) × 255)` and reads three bytes. O(1) per pixel regardless of palette complexity.

Available palettes:

| Key | Range | Optimized for |
|---|---|---|
| Blue | black → dark blue → bright blue → cyan → white | General use; intuitive cold=weak/hot=strong |
| Inferno | black → purple → red → orange → yellow | Perceptually uniform; good for printing |
| Viridis | purple → blue → teal → green → yellow | Perceptually uniform; colorblind-friendly |
| Turbo | purple → blue → cyan → green → yellow → red | Maximum contrast across the full range |
| Gray | black → white | Simple; best for seeing fine texture |

### Zoom rendering

`zoomStart` and `zoomEnd` are normalized fractions [0, 1] of the full bin array. The waterfall reads only the `[zoomStart × N, zoomEnd × N]` slice. When zoom changes, the entire waterfall is re-rendered from the history ring buffer:

```typescript
for row in [0, WF_H):
    bins = getHistoryRow(row)     ← ring buffer lookup
    paintWaterfallRow(rowOffset, bins, zoomStart, zoomEnd, data)
```

### 3D waterfall (Three.js)

A `PlaneGeometry(2, 2, MESH_X−1, MESH_Z−1)` (256 × 200 vertices) is rotated −π/2 to lie flat in the XZ plane. Each vertex's Y coordinate is set to `(db − DB_MIN) / (DB_MAX − DB_MIN) × 0.55`, raising it proportional to power. Vertex colors are assigned from the active LUT.

Both `position` and `color` `BufferAttribute`s are marked `DynamicDrawUsage` so the GPU driver keeps them in managed memory suitable for frequent updates.

---

## Frontend: Anomaly Detection

### Per-bin EMA baseline

```typescript
avgBins[i] = α × bins[i] + (1 − α) × avgBins[i]    // α = 0.05
```

The baseline array is the same length as the bins array. If the center frequency, sample rate, or bin count changes, the array is reset and detection pauses until `MIN_AVG_FRAMES` (40) new frames accumulate.

Baseline persistence (localStorage): the baseline is serialized as a base64-encoded raw `Float32Array` buffer, keyed by `rf_baseline_v1_<centerHz>_<sampleRateHz>_<binCount>`. It is saved every 100 frames and on component unmount.

### Blob detection

```
i = 0
while i < len:
    if bins[i] − avgBins[i] > threshold:
        j = i
        peakIdx = i
        while j < len and excess(j) > threshold/2:
            track peak
            j++
        emit anomaly at peak
        i = j + mergeGap    ← skip forward to avoid duplicate blobs
    else:
        i++
```

`mergeGap = max(1, floor(len × 0.005))` — 5 bins in a 1024-bin frame (≈ 40 kHz at 8 MHz span).

### Anomaly merging across frames

Each new candidate is checked against existing anomalies within `ANOMALY_MERGE_FRAC × 3` = 1.5% of bandwidth. If a match is found, `lastSeen` is updated and `excessDb` is smoothed with `0.8 × prev + 0.2 × new` (floor: never decrease below the current detection). Anomalies not seen for 15 seconds are pruned.

---

## Frontend: Band Energy Detection

### Mean linear power

```typescript
let sum = 0
for (const bin of bins) sum += Math.pow(10, bin / 10)
const bandDb = 10 * Math.log10(sum / bins.length)
```

This computes the **power-mean** in dB. The conversion chain is:

```
dBFS → linear power → mean → dB
```

A simple arithmetic mean of dBFS values would be incorrect: it is equivalent to a geometric mean of linear power and underweights the dominant bins.

### EMA baseline

```typescript
baseline = BAND_AVG_ALPHA × bandDb + (1 − BAND_AVG_ALPHA) × baseline
// BAND_AVG_ALPHA = 0.015
delta = bandDb − baseline
```

At α = 0.015 and ~20 fps, the EMA time constant (frame count to reach 1/e decay) is `1/α = 67 frames ≈ 3.3 seconds`. A genuine sustained elevation (e.g., a nearby transmitter turning on) will eventually be absorbed into the baseline; a brief burst will not.

### Ring buffer

600 samples of delta values are stored in a circular buffer (`bandBuffer`, `bandBufHead`). At 20 fps this is ~30 seconds of history. The plot is drawn by reading from `bandBufHead` (oldest) to `bandBufHead − 1` (newest) modulo 600.

---

## Gamma Processing

### Dose rate derivation

The device firmware computes calibrated µSv/h from the detected count rate using its internal efficiency model (`DoseRateDB` record, written ~every 60 s). Between `DoseRateDB` records, dose rate is estimated from count rate using the CsI(Tl) sensitivity:

```python
dose_rate_usvh ≈ count_rate_cps / 35.0
```

35 cps per µSv/h is a standard approximation for 3×3 inch NaI(Tl) and similar scintillators. The Radiacode 110 uses a smaller CsI(Tl) crystal; the firmware calibration is more accurate when available.

### Spectrum accumulation

Between polls the device accumulates counts into its 1024-channel histogram. `spectrum_reset()` is called immediately after reading to start a clean 1-second window. The energy calibration `a0, a1, a2` from the device is passed through to the frontend unchanged.

### Energy display (GammaPanel.vue)

The spectrum bar chart maps channel index → energy in keV using the quadratic calibration. Bar height is proportional to `log(counts + 1)` to keep low-count high-energy bins visible alongside the dominant low-energy background.

---

## Performance Budget

At 20 fps with a 1024-bin frame on Apple Silicon (M-series):

| Operation | Cost (approx) |
|---|---|
| `copyWithin` (waterfall scroll) | < 0.5 ms |
| `paintWaterfallRow` (LUT, 1024 px) | < 0.5 ms |
| `putImageData` | < 1 ms |
| Per-bin EMA update (1024 bins) | < 0.1 ms |
| Blob detection pass | < 0.1 ms |
| `drawSpectrumChart` / `drawEnergyChart` | < 1 ms |
| `drawBandEnergyChart` | < 0.5 ms |
| `update3DMesh` (256 × 200 verts, when active) | ~3–5 ms |

Total per-frame work is comfortably under 16 ms (60 fps budget) in 2D mode. 3D mode is GPU-bound by the WebGL render, not the mesh update.

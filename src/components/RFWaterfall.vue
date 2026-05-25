<template>
  <div class="rf-panel">
    <!-- Frequency axis bar -->
    <canvas ref="freqAxisRef" class="freq-axis" />

    <!-- Waterfall: 2D canvas always rendered; 3D overlay sits on top when active -->
    <div class="waterfall-wrap">
      <canvas ref="waterfallRef" class="waterfall" :width="W" :height="WF_H" />
      <div class="wf-overlay" :class="{ hidden: view3d }">
        <span>{{ centerFreqMHz }} MHz</span>
        <span v-if="isZoomed" class="zoom-badge">{{ zoomLabel }}</span>
        <span v-if="anomalies.length" class="alert-badge">⚡ {{ anomalies.length }}</span>
        <span>{{ fps }} fps</span>
      </div>
      <div v-show="view3d" ref="wf3dRef" class="wf-3d-container" />
    </div>

    <!-- Chart toolbar -->
    <div class="chart-bar">
      <span class="chart-label">Plot:</span>
      <button :class="{ active: mode === 'freq' }" @click="mode = 'freq'">Spectrum</button>
      <button :class="{ active: mode === 'energy' }" @click="mode = 'energy'">Energy</button>
      <button :class="{ active: mode === 'time' }" @click="mode = 'time'">Time</button>

      <span class="chart-label" style="margin-left:10px">Palette:</span>
      <button
        v-for="key in PALETTE_KEYS"
        :key="key"
        class="palette-swatch"
        :class="{ active: palette === key }"
        :style="{ background: PALETTES[key].gradient }"
        :title="PALETTES[key].label"
        @click="palette = key"
      />

      <template v-if="mode === 'energy'">
        <span class="chart-label" style="margin-left:10px">Alert:</span>
        <input
          v-model.number="anomalyThresholdDb"
          type="number" min="3" max="50" step="1"
          class="threshold-input"
          title="dB above average to flag as anomaly"
        />
        <span class="chart-label">dB</span>
        <button class="tool-btn" @click="recalibrate" title="Reset accumulated baseline">Recalibrate</button>
      </template>

      <button class="tool-btn view3d-btn" :class="{ active: view3d }" @click="toggle3D" title="Toggle 3D waterfall">{{ view3d ? '2D' : '3D' }}</button>
      <button class="reset-zoom-btn" :disabled="!isZoomed" @click="resetZoom">Reset Zoom</button>
    </div>

    <!-- Spectrum / energy / time chart -->
    <canvas ref="chartRef" class="chart" />

    <!-- Band energy / E-field chart -->
    <div class="band-bar">
      <span class="chart-label">E-FIELD Δ</span>
      <span class="chart-label" style="margin-left:8px">Alert:</span>
      <input
        v-model.number="bandThresholdDb"
        type="number" min="0.5" max="20" step="0.5"
        class="threshold-input"
        title="ΔdB above baseline to flag E-field spike"
      />
      <span class="chart-label">dB</span>
      <button class="tool-btn" @click="recalibrateBand" title="Reset E-field baseline">Recalibrate</button>
      <span v-if="bandSpiking" class="alert-badge" style="margin-left:6px">⚡ E-SPIKE</span>
    </div>
    <canvas ref="bandRef" class="band-chart" />

    <!-- Bottom tabbed panel -->
    <div class="bottom-panel">
      <div class="panel-tabs">
        <button :class="{ active: bottomTab === 'signals' }" @click="bottomTab = 'signals'">
          SIGNALS
          <span v-if="anomalies.length" class="tab-count">{{ anomalies.length }}</span>
        </button>
        <button :class="{ active: bottomTab === 'history' }" @click="switchToHistory">
          HISTORY
        </button>
        <span class="tab-spacer" />
        <span v-if="bottomTab === 'signals' && avgFrameCount < MIN_AVG_FRAMES && avgFrameCount > 0" class="calibrating-label">
          calibrating… {{ avgFrameCount }}/{{ MIN_AVG_FRAMES }}
        </span>
        <span v-else-if="bottomTab === 'signals' && baselineSavedAt" class="baseline-age-label">
          baseline {{ baselineAgeLabel }}
        </span>
        <button
          v-if="bottomTab === 'signals' && anomalies.length"
          class="tool-btn small-btn"
          @click="anomalies = []"
        >Clear</button>
        <button
          v-if="bottomTab === 'history'"
          class="tool-btn small-btn"
          @click="listCaptures()"
          title="Refresh list"
        >↺ Refresh</button>
      </div>

      <!-- Signals tab -->
      <div v-if="bottomTab === 'signals'" class="panel-content">
        <div v-if="!anomalies.length" class="empty-state">
          <span v-if="avgFrameCount < MIN_AVG_FRAMES">No signals yet — sweep running, building baseline…</span>
          <span v-else>No anomalies detected above {{ anomalyThresholdDb }} dB threshold</span>
        </div>
        <div v-else class="anomaly-list">
          <div
            v-for="a in anomaliesSorted"
            :key="a.id"
            class="anomaly-row"
            :class="{ selected: a.id === selectedId }"
            @click="focusAnomaly(a)"
          >
            <span class="a-freq">{{ fmtFreq(a.freqHz) }}</span>
            <span class="a-excess">+{{ a.excessDb.toFixed(1) }} dB</span>
            <span class="a-age">{{ ageLabel(a) }}</span>
            <button
              class="save-btn"
              :class="{ saving: a.saveStatus === 'saving', saved: a.saveStatus === 'saved' }"
              :disabled="a.saveStatus === 'saving'"
              @click.stop="saveAnomaly(a)"
              title="Save capture buffer to disk"
            >{{ a.saveStatus === 'saving' ? 'Saving…' : a.saveStatus === 'saved' ? 'Saved ✓' : 'Save' }}</button>
            <button
              v-if="a.id === selectedId"
              class="tune-btn"
              @click.stop="tuneToAnomaly(a)"
              title="Stop sweep and lock SDR to this frequency"
            >Tune ⚡</button>
          </div>
        </div>
        <div v-if="lastSaveMsg" class="save-result" :class="{ error: lastSaveMsg.startsWith('Error') }">
          {{ lastSaveMsg }}
        </div>
        <div v-if="selectedId !== null" class="detail-hint">
          ↑ Time chart tracking selected signal — sweep continues uninterrupted
        </div>
      </div>

      <!-- History tab -->
      <div v-if="bottomTab === 'history'" class="panel-content">
        <div v-if="!captures.length" class="empty-state">
          No captures saved yet — click Save on a detected signal to record it to disk
        </div>
        <div v-else class="capture-list">
          <div v-for="c in captures" :key="c.filename" class="capture-row">
            <span class="c-freq">{{ fmtFreq(c.freq_hz) }}</span>
            <span class="c-time">{{ fmtUnixTs(c.unix_ts) }}</span>
            <span class="c-size">{{ fmtSize(c.size_bytes) }}</span>
            <button class="del-btn" @click="deleteCapture(c.filename)" title="Delete capture">×</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onUnmounted, watch } from "vue";
import { useHackRF } from "../composables/useHackRF";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

const W = 1024;
const AXIS_H = 28;
const WF_H = 400;
const CHART_H = 210;
const DB_MIN = -100;
const DB_MAX = 0;
const MAX_HISTORY = WF_H;
const AVG_ALPHA = 0.05;
const ANOMALY_MERGE_FRAC = 0.005;
const ANOMALY_DECAY_MS = 15_000;
const MIN_AVG_FRAMES = 40;
const BASELINE_SAVE_INTERVAL = 100;
const BAND_H = 100;
const BAND_BUFFER_SIZE = 600;
const BAND_AVG_ALPHA = 0.015;

const DPR = typeof window !== "undefined" ? (window.devicePixelRatio || 1) : 1;

const freqAxisRef = ref<HTMLCanvasElement | null>(null);
const waterfallRef = ref<HTMLCanvasElement | null>(null);
const chartRef = ref<HTMLCanvasElement | null>(null);
const view3d = ref(false);
const wf3dRef = ref<HTMLDivElement | null>(null);
const mode = ref<"freq" | "energy" | "time">("energy");
const bottomTab = ref<"signals" | "history">("signals");

const zoomStart = ref(0);
const zoomEnd = ref(1);
const isZoomed = computed(() => zoomStart.value > 0.001 || zoomEnd.value < 0.999);
const zoomLabel = computed(() => `${Math.round(1 / (zoomEnd.value - zoomStart.value))}x zoom`);

const anomalyThresholdDb = ref(15);

// ── Anomaly state ──────────────────────────────────────────────────────────────

interface Anomaly {
  id: number;
  binFrac: number;
  freqHz: number;
  excessDb: number;
  firstSeen: number;
  lastSeen: number;
  saveStatus: "idle" | "saving" | "saved" | "error";
}

let anomalyIdCounter = 0;
const anomalies = ref<Anomaly[]>([]);
const selectedId = ref<number | null>(null);
const anomaliesSorted = computed(() =>
  [...anomalies.value].sort((a, b) => b.excessDb - a.excessDb)
);

const lastSaveMsg = ref("");
let lastSaveMsgTimer: ReturnType<typeof setTimeout> | null = null;

const wfClickInfo = ref<{ freqHz: number; db: number; fracX: number } | null>(null);

const bandRef = ref<HTMLCanvasElement | null>(null);
const bandThresholdDb = ref(3);
const bandSpiking = ref(false);
let bandBuffer = new Float32Array(BAND_BUFFER_SIZE);
let bandBufHead = 0;
let bandBaseline: number | null = null;
let bandBaselineFrames = 0;

const {
  latestFrame, lastSave, captures,
  setFrequency, enableSweep, disableSweep, saveSamples, listCaptures, deleteCapture,
} = useHackRF();

// ── Root sweep range (restored on zoom reset) ─────────────────────────────────

let rootSweepHz: { start: number; stop: number } | null = null;
let sweepDebounceTimer: ReturnType<typeof setTimeout> | null = null;

function scheduleSweepUpdate() {
  if (sweepDebounceTimer) clearTimeout(sweepDebounceTimer);
  sweepDebounceTimer = setTimeout(() => {
    sweepDebounceTimer = null;
    const frame = latestFrame.value;
    if (!frame || !isZoomed.value || frame.sweep_mode === false) return;
    const halfHz = frame.sample_rate_hz / 2;
    const fullStart = frame.center_freq_hz - halfHz;
    const spanHz = frame.sample_rate_hz;
    if (!rootSweepHz) rootSweepHz = { start: fullStart, stop: fullStart + spanHz };
    enableSweep(
      Math.round(fullStart + zoomStart.value * spanHz),
      Math.round(fullStart + zoomEnd.value * spanHz),
    );
    // Reset display zoom — hardware now sweeps this range at full width
    zoomStart.value = 0;
    zoomEnd.value = 1;
  }, 300);
}

// ── 3D waterfall state ─────────────────────────────────────────────────────────

const MESH_X = 256; // freq columns in 3D mesh
const MESH_Z = 200; // time rows in 3D mesh
let renderer3d: THREE.WebGLRenderer | null = null;
let camera3d: THREE.PerspectiveCamera | null = null;
let controls3d: OrbitControls | null = null;
let scene3d: THREE.Scene | null = null;
let mesh3d: THREE.Mesh | null = null;
let animFrameId3d: number | null = null;
let ro3d: ResizeObserver | null = null;

// ── Running average (EMA) + baseline persistence ───────────────────────────────

let avgBins: Float32Array | null = null;
let avgFrameCount = 0;
let baselineSavedAt = 0;
let lastBaselineCenterHz = 0;
let lastBaselineSampleRateHz = 0;

const baselineAgeLabel = computed(() => {
  if (!baselineSavedAt) return "";
  const secs = Math.floor((Date.now() - baselineSavedAt) / 1000);
  if (secs < 60) return `${secs}s old`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m old`;
  return `${Math.floor(secs / 3600)}h old`;
});

function saveBaseline(centerHz: number, sampleRateHz: number) {
  if (!avgBins || avgBins.length === 0) return;
  const key = `rf_baseline_v1_${centerHz}_${sampleRateHz}_${avgBins.length}`;
  const bytes = new Uint8Array(avgBins.buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
  try {
    localStorage.setItem(key, JSON.stringify({
      b64: btoa(binary),
      frameCount: avgFrameCount,
      savedAt: Date.now(),
    }));
  } catch { /* storage full */ }
}

function loadBaseline(centerHz: number, sampleRateHz: number, binCount: number): boolean {
  const key = `rf_baseline_v1_${centerHz}_${sampleRateHz}_${binCount}`;
  const raw = localStorage.getItem(key);
  if (!raw) return false;
  try {
    const { b64, frameCount, savedAt } = JSON.parse(raw);
    const binary = atob(b64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    avgBins = new Float32Array(bytes.buffer);
    avgFrameCount = frameCount;
    baselineSavedAt = savedAt;
    return true;
  } catch {
    return false;
  }
}

function updateAverage(bins: readonly number[], centerHz: number, sampleRateHz: number) {
  if (!avgBins || avgBins.length !== bins.length) {
    anomalies.value = [];
    if (loadBaseline(centerHz, sampleRateHz, bins.length)) {
      lastBaselineCenterHz = centerHz;
      lastBaselineSampleRateHz = sampleRateHz;
      return;
    }
    avgBins = new Float32Array(bins as number[]);
    avgFrameCount = 1;
    lastBaselineCenterHz = centerHz;
    lastBaselineSampleRateHz = sampleRateHz;
    return;
  }
  const a = AVG_ALPHA;
  for (let i = 0; i < bins.length; i++) {
    avgBins[i] = a * bins[i] + (1 - a) * avgBins[i];
  }
  avgFrameCount++;
  if (avgFrameCount % BASELINE_SAVE_INTERVAL === 0) {
    saveBaseline(centerHz, sampleRateHz);
    baselineSavedAt = Date.now();
  }
}

function recalibrate() {
  if (lastBaselineCenterHz) {
    const key = `rf_baseline_v1_${lastBaselineCenterHz}_${lastBaselineSampleRateHz}_${avgBins?.length ?? 0}`;
    localStorage.removeItem(key);
  }
  avgBins = null;
  avgFrameCount = 0;
  baselineSavedAt = 0;
  anomalies.value = [];
}

// ── Anomaly detection ──────────────────────────────────────────────────────────

function detectAnomalies(bins: readonly number[], centerHz: number, sampleRateHz: number) {
  if (!avgBins || avgFrameCount < MIN_AVG_FRAMES) return;
  const len = bins.length;
  const startHz = centerHz - sampleRateHz / 2;
  const threshold = anomalyThresholdDb.value;
  const now = Date.now();

  const newDetections: Array<{ binFrac: number; freqHz: number; excessDb: number }> = [];
  let i = 0;
  while (i < len) {
    const excess = bins[i] - avgBins[i];
    if (excess > threshold) {
      let j = i;
      let peakIdx = i;
      while (j < len && bins[j] - avgBins[j] > threshold / 2) {
        if (bins[j] - avgBins[j] > bins[peakIdx] - avgBins[peakIdx]) peakIdx = j;
        j++;
      }
      const frac = peakIdx / len;
      newDetections.push({
        binFrac: frac,
        freqHz: startHz + frac * sampleRateHz,
        excessDb: bins[peakIdx] - avgBins[peakIdx],
      });
      i = j + Math.max(1, Math.floor(len * ANOMALY_MERGE_FRAC));
    } else {
      i++;
    }
  }

  const existing = anomalies.value.slice();
  for (const det of newDetections) {
    let matched = false;
    for (const ex of existing) {
      if (Math.abs(det.binFrac - ex.binFrac) < ANOMALY_MERGE_FRAC * 3) {
        ex.lastSeen = now;
        ex.excessDb = Math.max(ex.excessDb * 0.8 + det.excessDb * 0.2, det.excessDb);
        ex.freqHz = det.freqHz;
        matched = true;
        break;
      }
    }
    if (!matched) {
      existing.push({
        id: ++anomalyIdCounter,
        binFrac: det.binFrac,
        freqHz: det.freqHz,
        excessDb: det.excessDb,
        firstSeen: now,
        lastSeen: now,
        saveStatus: "idle",
      });
    }
  }
  anomalies.value = existing.filter(a => now - a.lastSeen < ANOMALY_DECAY_MS);
}

// ── Anomaly actions ────────────────────────────────────────────────────────────

function focusAnomaly(a: Anomaly) {
  selectedId.value = a.id === selectedId.value ? null : a.id;
  if (selectedId.value === null) return;
  // Zoom into the anomaly region in the waterfall/chart without touching hardware
  const viewSpan = Math.min(0.2, (zoomEnd.value - zoomStart.value));
  const newStart = Math.max(0, a.binFrac - viewSpan / 2);
  const newEnd = Math.min(1, newStart + viewSpan);
  zoomStart.value = Math.max(0, newEnd - viewSpan);
  zoomEnd.value = newEnd;
  // Switch to time chart to show signal power over time
  mode.value = "time";
}

function tuneToAnomaly(a: Anomaly) {
  disableSweep();
  setFrequency(Math.round(a.freqHz));
}

function saveAnomaly(a: Anomaly) {
  if (a.saveStatus !== "idle") return;
  a.saveStatus = "saving";
  saveSamples(Math.round(a.freqHz), fmtFreq(a.freqHz));
}

function switchToHistory() {
  bottomTab.value = "history";
  listCaptures();
}

watch(lastSave, (result) => {
  if (!result) return;
  if (lastSaveMsgTimer) clearTimeout(lastSaveMsgTimer);
  if (result.error) {
    lastSaveMsg.value = `Error: ${result.error}`;
  } else {
    lastSaveMsg.value = `Saved ${result.nFrames} frames (${result.durationS.toFixed(1)}s) → ${result.filename}`;
    const a = anomalies.value.find(x => Math.abs(x.freqHz - result.freqHz) < 100_000);
    if (a) a.saveStatus = "saved";
  }
  lastSaveMsgTimer = setTimeout(() => { lastSaveMsg.value = ""; }, 8000);
});

// ── Helpers ────────────────────────────────────────────────────────────────────

function fmtFreq(hz: number): string {
  if (hz >= 1e9) return `${(hz / 1e9).toFixed(4)} GHz`;
  return `${(hz / 1e6).toFixed(3)} MHz`;
}

function ageLabel(a: Anomaly): string {
  const sec = (Date.now() - a.lastSeen) / 1000;
  if (sec < 2) return "now";
  if (sec < 60) return `${sec.toFixed(0)}s`;
  return `${(sec / 60).toFixed(0)}m`;
}

function fmtUnixTs(ts: number): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, {
    month: "short", day: "numeric",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// ── FPS ────────────────────────────────────────────────────────────────────────

let fpsCounter = 0;
let lastFpsTime = performance.now();
const fps = ref(0);

// ── Canvas state ───────────────────────────────────────────────────────────────

let wfCtx: CanvasRenderingContext2D | null = null;
let wfImageData: ImageData | null = null;

const MAX_HISTORY_ENTRIES = MAX_HISTORY;
const rawHistory: (Float32Array | null)[] = new Array(MAX_HISTORY_ENTRIES).fill(null);
let histHead = 0;
let histCount = 0;

function pushHistory(bins: readonly number[]) {
  let buf = rawHistory[histHead];
  if (!buf || buf.length !== bins.length) buf = new Float32Array(bins.length);
  for (let i = 0; i < bins.length; i++) buf[i] = bins[i];
  rawHistory[histHead] = buf;
  histHead = (histHead + 1) % MAX_HISTORY_ENTRIES;
  if (histCount < MAX_HISTORY_ENTRIES) histCount++;
}

function getHistoryRow(rowFromTop: number): Float32Array | null {
  if (rowFromTop >= histCount) return null;
  return rawHistory[(histHead - 1 - rowFromTop + MAX_HISTORY_ENTRIES * 2) % MAX_HISTORY_ENTRIES];
}

const TIME_BUFFER = W;
const timeBuffer: number[] = new Array(TIME_BUFFER).fill(DB_MIN);

// ── Colour palettes ────────────────────────────────────────────────────────────

function buildLut(stops: Array<[number, number, number, number]>): Uint8ClampedArray {
  const lut = new Uint8ClampedArray(256 * 3);
  for (let i = 0; i < 256; i++) {
    const t = i / 255;
    let lo = stops[0], hi = stops[stops.length - 1];
    for (let j = 0; j < stops.length - 1; j++) {
      if (t >= stops[j][0] && t <= stops[j + 1][0]) { lo = stops[j]; hi = stops[j + 1]; break; }
    }
    const span = hi[0] - lo[0];
    const s = span > 0 ? (t - lo[0]) / span : 0;
    lut[i * 3]     = Math.round(lo[1] + s * (hi[1] - lo[1]));
    lut[i * 3 + 1] = Math.round(lo[2] + s * (hi[2] - lo[2]));
    lut[i * 3 + 2] = Math.round(lo[3] + s * (hi[3] - lo[3]));
  }
  return lut;
}

const PALETTES = {
  blue:    { label: 'Blue',    gradient: 'linear-gradient(to right,#000,#00008b,#003cff,#00ffff,#fff)',                                             lut: buildLut([[0,0,0,0],[0.25,0,0,130],[0.5,0,60,255],[0.75,40,255,255],[1,255,255,255]]) },
  inferno: { label: 'Inferno', gradient: 'linear-gradient(to right,#000004,#280b54,#65156e,#9f2a63,#d44842,#f57d15,#fcbb2c,#fcffa4)',               lut: buildLut([[0,0,0,4],[0.13,40,11,84],[0.25,101,21,110],[0.38,159,42,99],[0.5,212,72,66],[0.63,245,125,21],[0.75,252,187,44],[0.88,248,237,134],[1,252,255,164]]) },
  viridis: { label: 'Viridis', gradient: 'linear-gradient(to right,#440154,#482878,#3e5189,#31688e,#35b779,#5ec962,#a6da32,#fde725)',               lut: buildLut([[0,68,1,84],[0.13,72,40,120],[0.25,62,83,160],[0.38,49,104,142],[0.5,53,183,121],[0.63,94,201,98],[0.75,166,218,50],[0.88,220,237,32],[1,253,231,37]]) },
  turbo:   { label: 'Turbo',   gradient: 'linear-gradient(to right,#30123b,#3259de,#12c8de,#0fdc64,#bed919,#ffa500,#eb3223,#7a0403)',               lut: buildLut([[0,48,18,59],[0.1,50,92,222],[0.25,18,200,222],[0.4,15,220,100],[0.55,190,220,25],[0.7,255,165,0],[0.85,235,50,35],[1,122,4,3]]) },
  gray:    { label: 'Gray',    gradient: 'linear-gradient(to right,#000,#fff)',                                                                     lut: buildLut([[0,0,0,0],[1,255,255,255]]) },
} as const;

type PaletteKey = keyof typeof PALETTES;
const PALETTE_KEYS = Object.keys(PALETTES) as PaletteKey[];
const palette = ref<PaletteKey>('blue');
let activeLut: Uint8ClampedArray = PALETTES.blue.lut;

function dbToRgb(db: number): [number, number, number] {
  const i = Math.min(255, Math.max(0, Math.round((db - DB_MIN) / (DB_MAX - DB_MIN) * 255)));
  return [activeLut[i * 3], activeLut[i * 3 + 1], activeLut[i * 3 + 2]];
}

function niceStep(range: number, maxTicks = 8): number {
  const raw = range / maxTicks;
  if (raw <= 0) return 1;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  return (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
}

function dbToY(db: number, h: number): number {
  const t = Math.max(0, Math.min(1, (db - DB_MIN) / (DB_MAX - DB_MIN)));
  return h - t * h;
}

function getZoomedBins(bins: Float32Array | readonly number[]): readonly number[] {
  const len = bins.length;
  const s = Math.floor(zoomStart.value * len);
  const e = Math.ceil(zoomEnd.value * len);
  return (bins as number[]).slice(s, e);
}

// ── HiDPI-aware 2D context ─────────────────────────────────────────────────────

function getHiDpiCtx(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  return ctx;
}

// ── Frequency axis ─────────────────────────────────────────────────────────────

function drawFreqAxis(startHz: number, endHz: number) {
  const canvas = freqAxisRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  ctx.fillStyle = "#111";
  ctx.fillRect(0, 0, W, AXIS_H);
  const spanHz = endHz - startHz;
  const stepHz = niceStep(spanHz);
  const firstHz = Math.ceil(startHz / stepHz) * stepHz;
  const stepMHz = stepHz / 1e6;
  const decimals = stepMHz < 0.1 ? 3 : stepMHz < 1 ? 1 : 0;
  ctx.font = "10px monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  ctx.strokeStyle = "#8a8a8a";
  ctx.lineWidth = 1;
  for (let hz = firstHz; hz <= endHz; hz += stepHz) {
    const x = ((hz - startHz) / spanHz) * W;
    if (x < 2 || x > W - 2) continue;
    ctx.beginPath();
    ctx.moveTo(Math.round(x) + 0.5, AXIS_H - 6);
    ctx.lineTo(Math.round(x) + 0.5, AXIS_H - 1);
    ctx.stroke();
    ctx.fillStyle = "#d0d0d0";
    ctx.fillText(`${(hz / 1e6).toFixed(decimals)}`, x, 3);
  }
  ctx.strokeStyle = "#444";
  ctx.beginPath();
  ctx.moveTo(0, AXIS_H - 0.5); ctx.lineTo(W, AXIS_H - 0.5);
  ctx.stroke();
}

// ── Waterfall ──────────────────────────────────────────────────────────────────

function drawWaterfallTimeAxis() {
  if (!wfCtx) return;
  const curFps = fps.value > 0 ? fps.value : 30;
  const totalSecs = WF_H / curFps;
  const step = niceStep(totalSecs, 4);
  wfCtx.save();
  wfCtx.font = "10px monospace";
  wfCtx.textBaseline = "top";
  wfCtx.textAlign = "left";
  wfCtx.setLineDash([3, 6]);
  wfCtx.lineWidth = 1;
  for (let t = step; t < totalSecs; t += step) {
    const row = Math.round(t * curFps);
    if (row >= WF_H) break;
    wfCtx.strokeStyle = "rgba(255,255,255,0.12)";
    wfCtx.beginPath();
    wfCtx.moveTo(0, row + 0.5); wfCtx.lineTo(W, row + 0.5);
    wfCtx.stroke();
    const label = t < 60 ? `${Math.round(t)}s` : `${Math.round(t / 60)}m`;
    wfCtx.fillStyle = "rgba(255,255,255,0.4)";
    wfCtx.fillText(label, 4, row + 2);
  }
  wfCtx.restore();
}

function drawAnomalyOverlaysOnWaterfall() {
  if (!wfCtx || !anomalies.value.length) return;
  const zs = zoomStart.value;
  const ze = zoomEnd.value;
  const viewSpan = ze - zs;
  wfCtx.save();
  wfCtx.font = "9px monospace";
  wfCtx.textAlign = "center";
  wfCtx.lineWidth = 1;
  for (const a of anomalies.value) {
    if (a.binFrac < zs || a.binFrac > ze) continue;
    const x = Math.round(((a.binFrac - zs) / viewSpan) * W) + 0.5;
    const isSelected = a.id === selectedId.value;
    wfCtx.strokeStyle = isSelected ? "rgba(255,60,0,0.9)" : "rgba(0,200,255,0.7)";
    wfCtx.setLineDash(isSelected ? [] : [4, 4]);
    wfCtx.lineWidth = isSelected ? 2 : 1;
    wfCtx.beginPath();
    wfCtx.moveTo(x, 0); wfCtx.lineTo(x, WF_H);
    wfCtx.stroke();
    wfCtx.fillStyle = isSelected ? "#ff3c00" : "#00c8ff";
    wfCtx.fillText(`${(a.freqHz / 1e6).toFixed(2)}`, x, 12);
  }
  wfCtx.restore();
}

function drawClickMarkerOnWaterfall() {
  if (!wfCtx || !wfClickInfo.value) return;
  const { fracX, freqHz, db } = wfClickInfo.value;
  const zs = zoomStart.value;
  const ze = zoomEnd.value;
  if (fracX < zs || fracX > ze) return;
  const x = Math.round(((fracX - zs) / (ze - zs)) * W) + 0.5;

  wfCtx.save();
  wfCtx.strokeStyle = "rgba(255,200,0,0.9)";
  wfCtx.lineWidth = 1;
  wfCtx.setLineDash([4, 3]);
  wfCtx.beginPath();
  wfCtx.moveTo(x, 0); wfCtx.lineTo(x, WF_H);
  wfCtx.stroke();
  wfCtx.setLineDash([]);

  const freqStr = freqHz >= 1e9 ? `${(freqHz / 1e9).toFixed(4)} GHz` : `${(freqHz / 1e6).toFixed(3)} MHz`;
  const label = `${freqStr}  ${db.toFixed(1)} dB`;
  wfCtx.font = "11px monospace";
  const tw = wfCtx.measureText(label).width;
  const lx = x > W / 2 ? x - 10 - tw : x + 10;
  const ly = 32;
  wfCtx.fillStyle = "rgba(0,0,0,0.65)";
  wfCtx.fillRect(lx - 3, ly - 2, tw + 6, 15);
  wfCtx.fillStyle = "#ffc800";
  wfCtx.textAlign = "left";
  wfCtx.textBaseline = "top";
  wfCtx.fillText(label, lx, ly);
  wfCtx.restore();
}

function onWaterfallClick(e: MouseEvent) {
  const canvas = waterfallRef.value;
  if (!canvas || !latestFrame.value) return;
  const frame = latestFrame.value;
  const rect = canvas.getBoundingClientRect();
  const fracInView = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  const viewSpan = zoomEnd.value - zoomStart.value;
  const specFrac = zoomStart.value + fracInView * viewSpan;
  const startHz = frame.center_freq_hz - frame.sample_rate_hz / 2;
  const freqHz = startHz + specFrac * frame.sample_rate_hz;
  const binIdx = Math.max(0, Math.min(frame.bins.length - 1, Math.floor(specFrac * frame.bins.length)));
  const db = frame.bins[binIdx] as number;

  if (wfClickInfo.value && Math.abs(wfClickInfo.value.fracX - specFrac) < 0.005) {
    wfClickInfo.value = null;
  } else {
    wfClickInfo.value = { freqHz, db, fracX: specFrac };
  }
}

function paintWaterfallRow(
  rowOffset: number,
  bins: Float32Array | readonly number[],
  zs: number,
  ze: number,
  data: Uint8ClampedArray,
) {
  const len = bins.length;
  const startBin = Math.floor(zs * len);
  const zoomedLen = Math.max(1, Math.ceil(ze * len) - startBin);
  for (let x = 0; x < W; x++) {
    const binIdx = Math.min(startBin + Math.floor((x / W) * zoomedLen), len - 1);
    const [r, g, b] = dbToRgb(bins[binIdx] as number);
    const idx = rowOffset + x * 4;
    data[idx] = r; data[idx + 1] = g; data[idx + 2] = b; data[idx + 3] = 255;
  }
}

function incrementalWaterfallUpdate(bins: readonly number[]) {
  if (!wfCtx || !wfImageData) return;
  const data = wfImageData.data;
  data.copyWithin(W * 4, 0, W * (WF_H - 1) * 4);
  paintWaterfallRow(0, bins, zoomStart.value, zoomEnd.value, data);
  wfCtx.putImageData(wfImageData, 0, 0);
  drawWaterfallTimeAxis();
  drawAnomalyOverlaysOnWaterfall();
  drawClickMarkerOnWaterfall();
}

function reRenderWaterfallFromHistory() {
  if (!wfCtx || !wfImageData) return;
  const data = wfImageData.data;
  const zs = zoomStart.value;
  const ze = zoomEnd.value;
  for (let row = 0; row < WF_H; row++) {
    const bins = getHistoryRow(row);
    const rowOffset = row * W * 4;
    if (!bins) {
      for (let x = 0; x < W; x++) {
        const idx = rowOffset + x * 4;
        data[idx] = 0; data[idx + 1] = 0; data[idx + 2] = 0; data[idx + 3] = 255;
      }
    } else {
      paintWaterfallRow(rowOffset, bins, zs, ze, data);
    }
  }
  wfCtx.putImageData(wfImageData, 0, 0);
  drawWaterfallTimeAxis();
  drawAnomalyOverlaysOnWaterfall();
  drawClickMarkerOnWaterfall();
}

// ── Chart drawing ──────────────────────────────────────────────────────────────

const DB_GRID = [-80, -60, -40, -20];

function drawChartBackground(ctx: CanvasRenderingContext2D) {
  ctx.fillStyle = "#0a0a0a";
  ctx.fillRect(0, 0, W, CHART_H);
  ctx.font = "10px monospace";
  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  for (const db of DB_GRID) {
    const y = dbToY(db, CHART_H);
    ctx.strokeStyle = "#1e1e1e";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, Math.round(y) + 0.5); ctx.lineTo(W, Math.round(y) + 0.5);
    ctx.stroke();
  ctx.fillStyle = "#8a8a8a";
    ctx.fillText(`${db}`, 4, y);
  }
  ctx.strokeStyle = "#333";
  ctx.beginPath();
  ctx.moveTo(0, 0.5); ctx.lineTo(W, 0.5);
  ctx.moveTo(0, CHART_H - 0.5); ctx.lineTo(W, CHART_H - 0.5);
  ctx.stroke();
}

function drawAnomalyMarkersOnChart(ctx: CanvasRenderingContext2D, viewStartFrac: number, viewEndFrac: number) {
  if (!anomalies.value.length) return;
  const viewSpan = viewEndFrac - viewStartFrac;
  ctx.save();
  ctx.font = "9px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "center";
  ctx.lineWidth = 1;
  for (const a of anomalies.value) {
    if (a.binFrac < viewStartFrac || a.binFrac > viewEndFrac) continue;
    const x = Math.round(((a.binFrac - viewStartFrac) / viewSpan) * W) + 0.5;
    const isSelected = a.id === selectedId.value;
    ctx.strokeStyle = isSelected ? "rgba(255,60,0,0.9)" : "rgba(0,200,255,0.55)";
    ctx.setLineDash(isSelected ? [] : [3, 5]);
    ctx.beginPath();
    ctx.moveTo(x, 0); ctx.lineTo(x, CHART_H);
    ctx.stroke();
    ctx.fillStyle = isSelected ? "#ff3c00" : "#00c8ff";
    ctx.fillText(`${(a.freqHz / 1e6).toFixed(2)}`, x, 2);
  }
  ctx.restore();
}

function drawSpectrumChart(bins: readonly number[]) {
  const canvas = chartRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  drawChartBackground(ctx);

  ctx.beginPath();
  ctx.moveTo(0, CHART_H);
  for (let x = 0; x < W; x++) {
    const idx = Math.floor((x / W) * bins.length);
    ctx.lineTo(x, dbToY(Math.max(DB_MIN, Math.min(DB_MAX, bins[idx])), CHART_H));
  }
  ctx.lineTo(W - 1, CHART_H);
  ctx.closePath();
  ctx.fillStyle = "rgba(0,160,255,0.12)";
  ctx.fill();

  ctx.beginPath();
  for (let x = 0; x < W; x++) {
    const idx = Math.floor((x / W) * bins.length);
    const y = dbToY(Math.max(DB_MIN, Math.min(DB_MAX, bins[idx])), CHART_H);
    if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.strokeStyle = "#00aaff";
  ctx.lineWidth = 1;
  ctx.stroke();

  drawAnomalyMarkersOnChart(ctx, zoomStart.value, zoomEnd.value);
  drawDragRect(ctx);

  ctx.fillStyle = "#9a9a9a";
  ctx.font = "10px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "right";
  ctx.fillText("dB", W - 4, 3);
}

function drawEnergyChart(bins: readonly number[]) {
  const canvas = chartRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  drawChartBackground(ctx);

  if (avgBins) {
    ctx.beginPath();
    for (let x = 0; x < W; x++) {
      const idx = Math.floor((x / W) * bins.length);
      const y = dbToY(Math.max(DB_MIN, Math.min(DB_MAX, bins[idx])), CHART_H);
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "rgba(0,160,255,0.55)";
    ctx.lineWidth = 1;
    ctx.stroke();

    const zs = zoomStart.value;
    const ze = zoomEnd.value;
    const len = avgBins.length;
    const startBin = Math.floor(zs * len);
    const endBin = Math.ceil(ze * len);
    const zoomedLen = Math.max(1, endBin - startBin);

    ctx.beginPath();
    for (let x = 0; x < W; x++) {
      const binIdx = Math.min(startBin + Math.floor((x / W) * zoomedLen), len - 1);
      const y = dbToY(Math.max(DB_MIN, Math.min(DB_MAX, avgBins[binIdx])), CHART_H);
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#ffaa00";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    const thresh = anomalyThresholdDb.value;
    ctx.beginPath();
    for (let x = 0; x < W; x++) {
      const binIdx = Math.min(startBin + Math.floor((x / W) * zoomedLen), len - 1);
      const y = dbToY(
        Math.max(DB_MIN, Math.min(DB_MAX, avgBins[binIdx] + thresh)),
        CHART_H,
      );
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "rgba(255,60,0,0.75)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  drawAnomalyMarkersOnChart(ctx, zoomStart.value, zoomEnd.value);
  drawDragRect(ctx);

  ctx.fillStyle = "#a8a8a8";
  ctx.font = "10px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "right";
  ctx.fillText("avg", W - 4, 3);
  if (avgFrameCount < MIN_AVG_FRAMES && avgFrameCount > 0) {
    ctx.fillStyle = "#9a9a9a";
    ctx.textAlign = "left";
    ctx.fillText(`calibrating… ${avgFrameCount}/${MIN_AVG_FRAMES}`, 36, 3);
  }
}

function drawTimeChart() {
  const canvas = chartRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  drawChartBackground(ctx);

  const selAnomaly = selectedId.value !== null
    ? anomalies.value.find(a => a.id === selectedId.value)
    : null;

  ctx.beginPath();
  for (let i = 0; i < TIME_BUFFER; i++) {
    const x = (i / (TIME_BUFFER - 1)) * (W - 1);
    const y = dbToY(Math.max(DB_MIN, Math.min(DB_MAX, timeBuffer[i])), CHART_H);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.strokeStyle = selAnomaly ? "#ff6600" : "#00aaff";
  ctx.lineWidth = 1;
  ctx.stroke();

  ctx.fillStyle = "#9a9a9a";
  ctx.font = "10px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  ctx.fillText("older ←", 36, 3);
  ctx.textAlign = "right";
  ctx.fillText("→ newer", W - 4, 3);
  if (selAnomaly) {
    ctx.textAlign = "left";
    ctx.fillStyle = "#ff6600";
    ctx.fillText(`@ ${fmtFreq(selAnomaly.freqHz)}`, 4, 3);
  } else {
    ctx.textAlign = "left";
    ctx.fillStyle = "#9a9a9a";
    ctx.fillText("peak", 4, 3);
  }
}

// ── Zoom ───────────────────────────────────────────────────────────────────────

function resetZoom() {
  if (sweepDebounceTimer) { clearTimeout(sweepDebounceTimer); sweepDebounceTimer = null; }
  if (rootSweepHz) {
    enableSweep(Math.round(rootSweepHz.start), Math.round(rootSweepHz.stop));
  }
  zoomStart.value = 0;
  zoomEnd.value = 1;
}

function onWheelZoom(e: WheelEvent) {
  e.preventDefault();
  const canvas = e.currentTarget as HTMLCanvasElement;
  const rect = canvas.getBoundingClientRect();
  const fracInView = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  const curSpan = zoomEnd.value - zoomStart.value;
  const specFrac = zoomStart.value + fracInView * curSpan;
  const factor = e.deltaY > 0 ? 1.5 : 1 / 1.5;
  let newSpan = Math.max(0.005, Math.min(1, curSpan * factor));
  let newStart = specFrac - fracInView * newSpan;
  let newEnd = newStart + newSpan;
  if (newStart < 0) { newEnd -= newStart; newStart = 0; }
  if (newEnd > 1) { newStart -= (newEnd - 1); newEnd = 1; }
  zoomStart.value = Math.max(0, newStart);
  zoomEnd.value = Math.min(1, newEnd);
}

// ── Drag-to-rectangle zoom ─────────────────────────────────────────────────────

const isDragging = ref(false);
const dragAnchor = ref(0);
const dragCurrent = ref(0);

function drawDragRect(ctx: CanvasRenderingContext2D) {
  if (!isDragging.value) return;
  const span = Math.abs(dragCurrent.value - dragAnchor.value);
  if (span < 0.005) return;
  const left = Math.min(dragAnchor.value, dragCurrent.value) * W;
  const width = span * W;
  ctx.save();
  ctx.fillStyle = "rgba(0,170,255,0.08)";
  ctx.fillRect(left, 0, width, CHART_H);
  ctx.strokeStyle = "rgba(0,170,255,0.7)";
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 3]);
  ctx.strokeRect(left + 0.5, 0.5, width - 1, CHART_H - 1);
  ctx.restore();
}

function redrawChart() {
  const frame = latestFrame.value;
  if (!frame) return;
  const zoomedBins = getZoomedBins(frame.bins);
  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else if (mode.value === "energy") drawEnergyChart(zoomedBins);
}

function onChartMouseDown(e: MouseEvent) {
  if (mode.value === "time") return;
  const canvas = chartRef.value!;
  const rect = canvas.getBoundingClientRect();
  dragAnchor.value = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  dragCurrent.value = dragAnchor.value;
  isDragging.value = true;
  window.addEventListener("mousemove", onWindowMouseMove);
  window.addEventListener("mouseup", onWindowMouseUp);
}

function onWindowMouseMove(e: MouseEvent) {
  const canvas = chartRef.value;
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  dragCurrent.value = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
  redrawChart();
}

function onWindowMouseUp() {
  window.removeEventListener("mousemove", onWindowMouseMove);
  window.removeEventListener("mouseup", onWindowMouseUp);
  isDragging.value = false;
  const minFrac = Math.min(dragAnchor.value, dragCurrent.value);
  const maxFrac = Math.max(dragAnchor.value, dragCurrent.value);
  if (maxFrac - minFrac < 0.01) {
    redrawChart();
    return;
  }
  const curSpan = zoomEnd.value - zoomStart.value;
  const newStart = zoomStart.value + minFrac * curSpan;
  const newEnd = zoomStart.value + maxFrac * curSpan;
  zoomStart.value = newStart;
  zoomEnd.value = newEnd;
}

// ── 3D waterfall ──────────────────────────────────────────────────────────────

function update3DMesh() {
  if (!mesh3d) return;
  const geo = mesh3d.geometry;
  const pos = geo.attributes.position as THREE.BufferAttribute;
  const col = geo.attributes.color as THREE.BufferAttribute;
  const posArr = pos.array as Float32Array;
  const colArr = col.array as Float32Array;

  for (let row = 0; row < MESH_Z; row++) {
    // row 0 = oldest (far), row MESH_Z-1 = newest (near camera)
    const histRow = getHistoryRow(MESH_Z - 1 - row);
    for (let c = 0; c < MESH_X; c++) {
      const vi = row * MESH_X + c;
      const db = histRow
        ? (histRow[Math.floor((c / MESH_X) * histRow.length)] ?? DB_MIN)
        : DB_MIN;
      posArr[vi * 3 + 1] = Math.max(0, (db - DB_MIN) / (DB_MAX - DB_MIN)) * 0.55;
      const [r, g, b] = dbToRgb(db);
      colArr[vi * 3] = r / 255;
      colArr[vi * 3 + 1] = g / 255;
      colArr[vi * 3 + 2] = b / 255;
    }
  }
  pos.needsUpdate = true;
  col.needsUpdate = true;
}

function init3D() {
  const container = wf3dRef.value;
  if (!container) return;

  const cw = container.clientWidth || W;
  const ch = container.clientHeight || WF_H;

  scene3d = new THREE.Scene();
  scene3d.background = new THREE.Color(0x000000);
  scene3d.fog = new THREE.FogExp2(0x000000, 0.4);

  camera3d = new THREE.PerspectiveCamera(45, cw / ch, 0.01, 20);
  camera3d.position.set(0, 1.1, 2.0);

  renderer3d = new THREE.WebGLRenderer({ antialias: true });
  renderer3d.setSize(cw, ch);
  renderer3d.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  container.appendChild(renderer3d.domElement);

  controls3d = new OrbitControls(camera3d, renderer3d.domElement);
  controls3d.enableDamping = true;
  controls3d.dampingFactor = 0.07;
  controls3d.target.set(0, 0.1, 0);
  controls3d.maxPolarAngle = Math.PI * 0.85;
  controls3d.update();

  // Surface geometry: MESH_X columns (freq) × MESH_Z rows (time)
  const geo = new THREE.PlaneGeometry(2, 2, MESH_X - 1, MESH_Z - 1);
  geo.rotateX(-Math.PI / 2); // lay flat in XZ plane

  const vertCount = MESH_X * MESH_Z;
  const colors = new Float32Array(vertCount * 3);
  geo.setAttribute("color", new THREE.BufferAttribute(colors, 3).setUsage(THREE.DynamicDrawUsage));
  (geo.attributes.position as THREE.BufferAttribute).setUsage(THREE.DynamicDrawUsage);

  const mat = new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide });
  mesh3d = new THREE.Mesh(geo, mat);
  scene3d.add(mesh3d);

  // Subtle grid on the floor
  const grid = new THREE.GridHelper(2, 16, 0x111111, 0x111111);
  grid.position.y = -0.002;
  scene3d.add(grid);

  update3DMesh();

  function animate3d() {
    animFrameId3d = requestAnimationFrame(animate3d);
    controls3d!.update();
    renderer3d!.render(scene3d!, camera3d!);
  }
  animate3d();

  ro3d = new ResizeObserver(() => {
    if (!renderer3d || !camera3d || !container) return;
    const w = container.clientWidth;
    const h = container.clientHeight;
    if (w && h) {
      renderer3d.setSize(w, h);
      camera3d.aspect = w / h;
      camera3d.updateProjectionMatrix();
    }
  });
  ro3d.observe(container);
}

function dispose3D() {
  ro3d?.disconnect();
  ro3d = null;
  if (animFrameId3d !== null) { cancelAnimationFrame(animFrameId3d); animFrameId3d = null; }
  controls3d?.dispose();
  controls3d = null;
  if (renderer3d) {
    renderer3d.domElement.parentNode?.removeChild(renderer3d.domElement);
    renderer3d.dispose();
    renderer3d = null;
  }
  if (mesh3d) {
    mesh3d.geometry.dispose();
    (mesh3d.material as THREE.Material).dispose();
    mesh3d = null;
  }
  scene3d = null;
  camera3d = null;
}

function toggle3D() {
  view3d.value = !view3d.value;
}

watch(view3d, (is3d) => {
  if (is3d) {
    nextTick(() => init3D());
  } else {
    dispose3D();
  }
});

// ── Band energy / E-field ──────────────────────────────────────────────────────

function updateBandEnergy(bins: readonly number[]) {
  let sum = 0;
  for (let i = 0; i < bins.length; i++) sum += Math.pow(10, (bins[i] as number) / 10);
  const bandDb = 10 * Math.log10(Math.max(1e-30, sum / bins.length));

  if (bandBaseline === null) {
    bandBaseline = bandDb;
    bandBaselineFrames = 1;
  } else {
    bandBaseline = BAND_AVG_ALPHA * bandDb + (1 - BAND_AVG_ALPHA) * bandBaseline;
    bandBaselineFrames++;
  }

  const delta = bandBaselineFrames < MIN_AVG_FRAMES ? 0 : bandDb - bandBaseline;
  bandBuffer[bandBufHead] = delta;
  bandBufHead = (bandBufHead + 1) % BAND_BUFFER_SIZE;
  bandSpiking.value = delta > bandThresholdDb.value;
}

function drawBandEnergyChart() {
  const canvas = bandRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  const w = W;
  const h = BAND_H;

  ctx.fillStyle = "#060606";
  ctx.fillRect(0, 0, w, h);

  const thresh = bandThresholdDb.value;
  let maxAbs = thresh * 2;
  for (let i = 0; i < BAND_BUFFER_SIZE; i++) {
    const v = Math.abs(bandBuffer[i]);
    if (v > maxAbs) maxAbs = v;
  }
  const yScale = maxAbs > 0 ? (h / 2 - 6) / maxAbs : 1;
  const midY = h / 2;
  const threshY = midY - thresh * yScale;

  // Baseline zero line
  ctx.strokeStyle = "#2a2a1a";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(0, midY + 0.5); ctx.lineTo(w, midY + 0.5);
  ctx.stroke();

  // Threshold line
  ctx.strokeStyle = "rgba(255,60,0,0.45)";
  ctx.lineWidth = 1;
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(0, threshY + 0.5); ctx.lineTo(w, threshY + 0.5);
  ctx.stroke();
  ctx.setLineDash([]);

  if (bandBaselineFrames < MIN_AVG_FRAMES) {
    ctx.fillStyle = "#8a8a8a";
    ctx.font = "10px monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(`calibrating… ${bandBaselineFrames}/${MIN_AVG_FRAMES}`, 8, midY);
    return;
  }

  // Spike fill: clip to region above threshold, fill data polygon down to bottom
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, w, threshY);
  ctx.clip();
  ctx.beginPath();
  for (let i = 0; i < BAND_BUFFER_SIZE; i++) {
    const x = (i / (BAND_BUFFER_SIZE - 1)) * w;
    const idx = (bandBufHead + i) % BAND_BUFFER_SIZE;
    const y = midY - bandBuffer[idx] * yScale;
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.lineTo(w, h);
  ctx.lineTo(0, h);
  ctx.closePath();
  ctx.fillStyle = "rgba(255,40,0,0.18)";
  ctx.fill();
  ctx.restore();

  // Signal line — colour shifts red when spiking
  const latestIdx = (bandBufHead - 1 + BAND_BUFFER_SIZE) % BAND_BUFFER_SIZE;
  const latestDelta = bandBuffer[latestIdx];
  ctx.beginPath();
  for (let i = 0; i < BAND_BUFFER_SIZE; i++) {
    const x = (i / (BAND_BUFFER_SIZE - 1)) * w;
    const idx = (bandBufHead + i) % BAND_BUFFER_SIZE;
    const y = Math.max(2, Math.min(h - 2, midY - bandBuffer[idx] * yScale));
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.strokeStyle = latestDelta > thresh ? "rgba(255,80,0,0.9)" : "rgba(0,200,80,0.7)";
  ctx.lineWidth = 1;
  ctx.stroke();

  // Labels
  ctx.font = "9px monospace";
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  ctx.fillStyle = "rgba(255,60,0,0.5)";
  ctx.fillText(`+${thresh.toFixed(1)} dB`, 4, threshY - 11);
  ctx.textAlign = "right";
  ctx.fillStyle = latestDelta > thresh ? "#ff5533" : "#336633";
  ctx.fillText(`Δ${latestDelta >= 0 ? "+" : ""}${latestDelta.toFixed(2)} dB`, w - 4, 2);
}

function recalibrateBand() {
  bandBaseline = null;
  bandBaselineFrames = 0;
  bandBuffer.fill(0);
  bandBufHead = 0;
  bandSpiking.value = false;
}

// ── Lifecycle ──────────────────────────────────────────────────────────────────

onMounted(() => {
  const wf = waterfallRef.value;
  if (wf) {
    wfCtx = wf.getContext("2d");
    wfImageData = wfCtx!.createImageData(W, WF_H);
    for (let i = 3; i < wfImageData.data.length; i += 4) wfImageData.data[i] = 255;
    wf.addEventListener("wheel", onWheelZoom, { passive: false });
    wf.addEventListener("click", onWaterfallClick);
  }

  // HiDPI setup for text-heavy canvases
  const fa = freqAxisRef.value;
  if (fa) {
    fa.width = W * DPR;
    fa.height = AXIS_H * DPR;
  }
  const ch = chartRef.value;
  if (ch) {
    ch.width = W * DPR;
    ch.height = CHART_H * DPR;
    ch.addEventListener("wheel", onWheelZoom, { passive: false });
    ch.addEventListener("mousedown", onChartMouseDown);
  }

  const bd = bandRef.value;
  if (bd) {
    bd.width = W * DPR;
    bd.height = BAND_H * DPR;
    drawBandEnergyChart();
  }
});

onUnmounted(() => {
  waterfallRef.value?.removeEventListener("wheel", onWheelZoom);
  waterfallRef.value?.removeEventListener("click", onWaterfallClick);
  chartRef.value?.removeEventListener("wheel", onWheelZoom);
  chartRef.value?.removeEventListener("mousedown", onChartMouseDown);
  window.removeEventListener("mousemove", onWindowMouseMove);
  window.removeEventListener("mouseup", onWindowMouseUp);
  rootSweepHz = null;
  if (sweepDebounceTimer) clearTimeout(sweepDebounceTimer);
  dispose3D();
  if (lastSaveMsgTimer) clearTimeout(lastSaveMsgTimer);
  // Persist baseline on unload
  if (avgBins && lastBaselineCenterHz) {
    saveBaseline(lastBaselineCenterHz, lastBaselineSampleRateHz);
  }
});

// ── Frame handler ──────────────────────────────────────────────────────────────

watch(latestFrame, (frame) => {
  if (!frame || !wfCtx || !wfImageData) return;

  updateAverage(frame.bins, frame.center_freq_hz, frame.sample_rate_hz);
  detectAnomalies(frame.bins, frame.center_freq_hz, frame.sample_rate_hz);
  pushHistory(frame.bins);
  incrementalWaterfallUpdate(frame.bins);

  const halfHz = frame.sample_rate_hz / 2;
  const fullStartHz = frame.center_freq_hz - halfHz;
  drawFreqAxis(
    fullStartHz + zoomStart.value * frame.sample_rate_hz,
    fullStartHz + zoomEnd.value * frame.sample_rate_hz,
  );

  const zoomedBins = getZoomedBins(frame.bins);

  const selAnomaly = selectedId.value !== null
    ? anomalies.value.find(a => a.id === selectedId.value)
    : null;
  let trackDb: number;
  if (selAnomaly) {
    const binIdx = Math.floor(selAnomaly.binFrac * frame.bins.length);
    trackDb = frame.bins[Math.max(0, Math.min(frame.bins.length - 1, binIdx))];
  } else {
    trackDb = zoomedBins.reduce((m, v) => (v > m ? v : m), DB_MIN);
  }
  timeBuffer.shift();
  timeBuffer.push(trackDb);

  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else if (mode.value === "energy") drawEnergyChart(zoomedBins);
  else drawTimeChart();

  if (wfClickInfo.value) {
    const binIdx = Math.max(0, Math.min(frame.bins.length - 1, Math.floor(wfClickInfo.value.fracX * frame.bins.length)));
    wfClickInfo.value = { ...wfClickInfo.value, db: frame.bins[binIdx] as number };
  }

  if (view3d.value) update3DMesh();

  updateBandEnergy(frame.bins);
  drawBandEnergyChart();

  fpsCounter++;
  const now = performance.now();
  if (now - lastFpsTime >= 1000) {
    fps.value = fpsCounter;
    fpsCounter = 0;
    lastFpsTime = now;
  }
});

watch([zoomStart, zoomEnd], () => {
  // Schedule hardware sweep update 300ms after zoom settles
  if (isZoomed.value) scheduleSweepUpdate();

  reRenderWaterfallFromHistory();
  timeBuffer.fill(DB_MIN);
  const frame = latestFrame.value;
  if (!frame) return;
  const halfHz = frame.sample_rate_hz / 2;
  const fullStartHz = frame.center_freq_hz - halfHz;
  drawFreqAxis(
    fullStartHz + zoomStart.value * frame.sample_rate_hz,
    fullStartHz + zoomEnd.value * frame.sample_rate_hz,
  );
  const zoomedBins = getZoomedBins(frame.bins);
  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else if (mode.value === "energy") drawEnergyChart(zoomedBins);
  else drawTimeChart();
});

watch(mode, () => {
  const frame = latestFrame.value;
  if (!frame) return;
  const zoomedBins = getZoomedBins(frame.bins);
  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else if (mode.value === "energy") drawEnergyChart(zoomedBins);
  else drawTimeChart();
});

watch(wfClickInfo, () => {
  if (!wfCtx || !wfImageData) return;
  wfCtx.putImageData(wfImageData, 0, 0);
  drawWaterfallTimeAxis();
  drawAnomalyOverlaysOnWaterfall();
  drawClickMarkerOnWaterfall();
});

watch([anomalies, selectedId], () => {
  if (!wfCtx || !wfImageData) return;
  wfCtx.putImageData(wfImageData, 0, 0);
  drawWaterfallTimeAxis();
  drawAnomalyOverlaysOnWaterfall();
  drawClickMarkerOnWaterfall();
  const frame = latestFrame.value;
  if (!frame) return;
  const zoomedBins = getZoomedBins(frame.bins);
  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else if (mode.value === "energy") drawEnergyChart(zoomedBins);
  else drawTimeChart();
}, { deep: true });

const centerFreqMHz = computed(() =>
  latestFrame.value ? (latestFrame.value.center_freq_hz / 1e6).toFixed(3) : "---"
);

watch(palette, (p) => {
  activeLut = PALETTES[p].lut;
  reRenderWaterfallFromHistory();
  if (view3d.value) update3DMesh();
  const frame = latestFrame.value;
  if (!frame) return;
  const zoomedBins = getZoomedBins(frame.bins);
  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else if (mode.value === "energy") drawEnergyChart(zoomedBins);
});
</script>

<style scoped>
.rf-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  background: #000;
  border: 1px solid var(--border-default);
  box-shadow: var(--shadow-panel);
  min-height: 0;
  overflow: hidden;
}

.freq-axis {
  display: block;
  width: 100%;
  height: 28px;
  flex-shrink: 0;
}

.waterfall-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.waterfall {
  display: block;
  width: 100%;
  height: 100%;
  cursor: crosshair;
}

.wf-3d-container {
  position: absolute;
  inset: 0;
  z-index: 1;
}
.wf-3d-container canvas {
  display: block;
  width: 100% !important;
  height: 100% !important;
}
.wf-overlay.hidden {
  display: none;
}

.wf-overlay {
  position: absolute;
  top: 6px;
  right: 10px;
  display: flex;
  gap: 14px;
  color: var(--overlay-text);
  font-size: var(--font-size-sm);
  font-family: var(--font-mono);
  pointer-events: none;
}

.zoom-badge  { color: #ffcc00; font-weight: bold; }
.alert-badge { color: #00c8ff; font-weight: bold; }

.chart-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 8px;
  background: var(--surface-0);
  border-top: 1px solid var(--border-default);
  border-bottom: 1px solid var(--border-default);
  flex-shrink: 0;
}

.chart-label {
  font-size: var(--font-size-sm);
  font-family: var(--font-mono);
  color: var(--text-secondary);
}

.chart-bar button,
.band-bar button {
  padding: 2px 10px;
  font-size: var(--font-size-sm);
  font-family: var(--font-mono);
  background: var(--surface-1);
  color: var(--text-secondary);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: background 0.1s, color 0.1s;
}

.chart-bar button:hover:not(.active):not(.reset-zoom-btn):not(.tool-btn),
.band-bar button:hover:not(.tool-btn) {
  background: var(--surface-2);
  color: var(--text-heading);
}

.chart-bar button.active {
  background: var(--accent-blue-soft);
  color: var(--accent-blue);
  border-color: rgba(0,170,255,0.5);
}

.tool-btn {
  color: var(--text-default) !important;
  border-color: var(--border-default) !important;
}
.tool-btn:hover {
  color: var(--text-strong) !important;
  background: var(--surface-2) !important;
}
.view3d-btn.active {
  color: #00cc88 !important;
  border-color: #00cc88 !important;
  background: #001a10 !important;
}

.palette-swatch {
  width: 38px;
  height: 14px;
  padding: 0;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: border-color 0.12s, transform 0.12s;
  flex-shrink: 0;
}
.palette-swatch:hover { border-color: #666; transform: scaleY(1.25); }
.palette-swatch.active { border: 2px solid #00aaff; }

.reset-zoom-btn {
  color: #ffcc00 !important;
  border-color: #554400 !important;
}
.reset-zoom-btn:hover:not(:disabled) {
  background: #221a00 !important;
  border-color: #ffcc00 !important;
}
.reset-zoom-btn:disabled {
  color: var(--text-muted) !important;
  border-color: #2a2a2a !important;
  cursor: default;
}

.threshold-input {
  width: 44px;
  background: #050808;
  border: 1px solid var(--border-default);
  color: var(--text-strong);
  padding: 2px 4px;
  font-family: var(--font-mono);
  font-size: var(--font-size-md);
  border-radius: var(--radius-sm);
  -moz-appearance: textfield;
  text-align: center;
}
.threshold-input::-webkit-inner-spin-button,
.threshold-input::-webkit-outer-spin-button { opacity: 0.4; }
.threshold-input:focus { outline: none; border-color: var(--border-strong); }

.chart {
  display: block;
  width: 100%;
  height: 210px;
  flex-shrink: 0;
  cursor: crosshair;
}

.band-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  background: var(--surface-0);
  border-top: 1px solid var(--border-default);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}

.band-chart {
  display: block;
  width: 100%;
  height: 100px;
  flex-shrink: 0;
}

/* ── Bottom panel ──────────────────────────────────────────────────────────── */

.bottom-panel {
  flex-shrink: 0;
  background: #080808;
  border-top: 1px solid #1a1a1a;
  display: flex;
  flex-direction: column;
  max-height: 160px;
}

.panel-tabs {
  display: flex;
  align-items: center;
  gap: 0;
  border-bottom: 1px solid #1a1a1a;
  background: #0d0d0d;
  flex-shrink: 0;
}

.panel-tabs button {
  padding: 3px 12px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  font-weight: bold;
  letter-spacing: var(--letter-spaced-lg);
  background: transparent;
  color: var(--text-dim);
  border: none;
  border-right: 1px solid #1a1a1a;
  cursor: pointer;
  transition: color 0.1s;
}

.panel-tabs button:hover { color: var(--text-secondary); }
.panel-tabs button.active { color: #00aaff; border-bottom: 2px solid #00aaff; }

.tab-count {
  display: inline-block;
  background: #00aaff;
  color: #000;
  border-radius: 8px;
  padding: 0 5px;
  font-size: var(--font-size-xxs);
  margin-left: 4px;
  font-weight: bold;
}

.tab-spacer { flex: 1; }

.calibrating-label {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: var(--text-dim);
  padding: 0 8px;
}

.baseline-age-label {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: #68a068;
  padding: 0 8px;
}

.small-btn {
  font-size: var(--font-size-xs) !important;
  padding: 2px 8px !important;
  border: 1px solid #222 !important;
  border-radius: 2px;
  margin-right: 4px;
}

.panel-content {
  overflow-y: auto;
  flex: 1;
  min-height: 0;
}

.empty-state {
  padding: 10px 12px;
  font-size: var(--font-size-sm);
  font-family: var(--font-mono);
  color: var(--text-dim);
}

/* ── Signals tab ───────────────────────────────────────────────────────────── */

.anomaly-list { padding: 2px 0; }

.anomaly-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 3px 10px;
  cursor: pointer;
  border-bottom: 1px solid #111;
  transition: background 0.1s;
}
.anomaly-row:hover { background: #0f0f0f; }
.anomaly-row.selected { background: #001220; border-left: 2px solid #00aaff; }

.a-freq   { font-size: var(--font-size-md); font-family: var(--font-mono); color: #ccc; min-width: 110px; }
.a-excess { font-size: var(--font-size-sm); font-family: var(--font-mono); color: #ffaa00; min-width: 60px; }
.a-age    { font-size: var(--font-size-xs); font-family: var(--font-mono); color: var(--text-dim); flex: 1; }

.save-btn, .tune-btn {
  padding: 1px 8px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  border-radius: 2px;
  cursor: pointer;
  transition: background 0.1s, color 0.1s;
  border: 1px solid;
}

.save-btn {
  background: #001220;
  color: #00aaff;
  border-color: #004466;
}
.save-btn:hover:not(:disabled) { background: #00192e; border-color: #00aaff; }
.save-btn.saving { color: var(--text-muted); border-color: #333; cursor: default; }
.save-btn.saved  { color: #00cc66; border-color: #006633; cursor: default; }

.tune-btn {
  background: #1a0a00;
  color: #ff8800;
  border-color: #553300;
}
.tune-btn:hover { background: #2a1000; border-color: #ff8800; }

.detail-hint {
  padding: 3px 10px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: #68a068;
  border-top: 1px solid #111;
}

.save-result {
  padding: 3px 10px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: #00aaff;
  background: #00080e;
  border-top: 1px solid #1a1a1a;
}
.save-result.error { color: #cc4444; background: #0a0202; }

/* ── History tab ───────────────────────────────────────────────────────────── */

.capture-list { padding: 2px 0; }

.capture-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 3px 10px;
  border-bottom: 1px solid #111;
  font-family: var(--font-mono);
}
.capture-row:hover { background: #0f0f0f; }

.c-freq { font-size: var(--font-size-md); color: var(--text-strong); min-width: 110px; }
.c-time { font-size: var(--font-size-xs); color: var(--text-muted); flex: 1; }
.c-size { font-size: var(--font-size-xs); color: var(--text-dim); min-width: 50px; text-align: right; }

.del-btn {
  padding: 1px 7px;
  font-size: var(--font-size-sm);
  font-family: var(--font-mono);
  background: transparent;
  color: #442222;
  border: 1px solid #331111;
  border-radius: 2px;
  cursor: pointer;
  transition: color 0.1s, border-color 0.1s;
}
.del-btn:hover { color: #cc4444; border-color: #cc4444; }
</style>

<template>
  <div class="rf-panel">
    <!-- Frequency axis bar -->
    <canvas ref="freqAxisRef" class="freq-axis" />

    <!-- Waterfall (scroll wheel to zoom) -->
    <div class="waterfall-wrap">
      <canvas ref="waterfallRef" class="waterfall" :width="W" :height="WF_H" />
      <div class="wf-overlay">
        <span>{{ centerFreqMHz }} MHz</span>
        <span v-if="isZoomed" class="zoom-badge">{{ zoomLabel }}</span>
        <span v-if="anomalies.length" class="alert-badge">⚡ {{ anomalies.length }}</span>
        <span>{{ fps }} fps</span>
      </div>
    </div>

    <!-- Chart toolbar -->
    <div class="chart-bar">
      <span class="chart-label">Plot:</span>
      <button :class="{ active: mode === 'freq' }" @click="mode = 'freq'">Spectrum</button>
      <button :class="{ active: mode === 'energy' }" @click="mode = 'energy'">Energy</button>
      <button :class="{ active: mode === 'time' }" @click="mode = 'time'">Time</button>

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

      <button v-if="isZoomed" class="reset-zoom-btn" @click="resetZoom">Reset Zoom</button>
    </div>

    <!-- Spectrum / energy / time chart -->
    <canvas ref="chartRef" class="chart" />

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
import { ref, computed, onMounted, onUnmounted, watch } from "vue";
import { useHackRF } from "../composables/useHackRF";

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

const DPR = typeof window !== "undefined" ? (window.devicePixelRatio || 1) : 1;

const freqAxisRef = ref<HTMLCanvasElement | null>(null);
const waterfallRef = ref<HTMLCanvasElement | null>(null);
const chartRef = ref<HTMLCanvasElement | null>(null);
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

const {
  latestFrame, lastSave, captures,
  setFrequency, disableSweep, saveSamples, listCaptures, deleteCapture,
} = useHackRF();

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

// ── Colour mapping: blue palette ───────────────────────────────────────────────

function dbToRgb(db: number): [number, number, number] {
  const t = Math.max(0, Math.min(1, (db + 100) / 100));
  // Black → dark blue → blue → cyan → white
  if (t < 0.25) {
    const s = t / 0.25;
    return [0, 0, Math.round(s * 130)];
  } else if (t < 0.5) {
    const s = (t - 0.25) / 0.25;
    return [0, Math.round(s * 60), Math.round(130 + s * 125)];
  } else if (t < 0.75) {
    const s = (t - 0.5) / 0.25;
    return [Math.round(s * 40), Math.round(60 + s * 195), 255];
  } else {
    const s = (t - 0.75) / 0.25;
    return [Math.round(40 + s * 215), 255, 255];
  }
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
  ctx.strokeStyle = "#555";
  ctx.lineWidth = 1;
  for (let hz = firstHz; hz <= endHz; hz += stepHz) {
    const x = ((hz - startHz) / spanHz) * W;
    if (x < 2 || x > W - 2) continue;
    ctx.beginPath();
    ctx.moveTo(Math.round(x) + 0.5, AXIS_H - 6);
    ctx.lineTo(Math.round(x) + 0.5, AXIS_H - 1);
    ctx.stroke();
    ctx.fillStyle = "#aaa";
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
    ctx.fillStyle = "#444";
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

  ctx.fillStyle = "#555";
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
    ctx.strokeStyle = "rgba(0,160,255,0.18)";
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
    ctx.strokeStyle = "rgba(255,60,0,0.35)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  drawAnomalyMarkersOnChart(ctx, zoomStart.value, zoomEnd.value);

  ctx.fillStyle = "#777";
  ctx.font = "10px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "right";
  ctx.fillText("avg", W - 4, 3);
  if (avgFrameCount < MIN_AVG_FRAMES && avgFrameCount > 0) {
    ctx.fillStyle = "#555";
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

  ctx.fillStyle = "#555";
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
    ctx.fillStyle = "#555";
    ctx.fillText("peak", 4, 3);
  }
}

// ── Zoom ───────────────────────────────────────────────────────────────────────

function resetZoom() {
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

// ── Lifecycle ──────────────────────────────────────────────────────────────────

onMounted(() => {
  const wf = waterfallRef.value;
  if (wf) {
    wfCtx = wf.getContext("2d");
    wfImageData = wfCtx!.createImageData(W, WF_H);
    for (let i = 3; i < wfImageData.data.length; i += 4) wfImageData.data[i] = 255;
    wf.addEventListener("wheel", onWheelZoom, { passive: false });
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
  }
});

onUnmounted(() => {
  waterfallRef.value?.removeEventListener("wheel", onWheelZoom);
  chartRef.value?.removeEventListener("wheel", onWheelZoom);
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

  fpsCounter++;
  const now = performance.now();
  if (now - lastFpsTime >= 1000) {
    fps.value = fpsCounter;
    fpsCounter = 0;
    lastFpsTime = now;
  }
});

watch([zoomStart, zoomEnd], () => {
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

watch([anomalies, selectedId], () => {
  if (!wfCtx || !wfImageData) return;
  wfCtx.putImageData(wfImageData, 0, 0);
  drawWaterfallTimeAxis();
  drawAnomalyOverlaysOnWaterfall();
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
</script>

<style scoped>
.rf-panel {
  display: flex;
  flex-direction: column;
  flex: 1;
  background: #000;
  border: 1px solid #333;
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

.wf-overlay {
  position: absolute;
  top: 6px;
  right: 10px;
  display: flex;
  gap: 14px;
  color: rgba(255,255,255,0.55);
  font-size: 11px;
  font-family: monospace;
  pointer-events: none;
}

.zoom-badge  { color: #ffcc00; font-weight: bold; }
.alert-badge { color: #00c8ff; font-weight: bold; }

.chart-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  background: #0a0a0a;
  border-top: 1px solid #1e1e1e;
  border-bottom: 1px solid #1e1e1e;
  flex-shrink: 0;
}

.chart-label {
  font-size: 11px;
  font-family: monospace;
  color: #444;
}

.chart-bar button {
  padding: 2px 10px;
  font-size: 11px;
  font-family: monospace;
  background: #1a1a1a;
  color: #555;
  border: 1px solid #2a2a2a;
  border-radius: 2px;
  cursor: pointer;
  transition: background 0.1s, color 0.1s;
}

.chart-bar button:hover:not(.active):not(.reset-zoom-btn):not(.tool-btn) {
  background: #222;
  color: #888;
}

.chart-bar button.active {
  background: #001a2a;
  color: #00aaff;
  border-color: #00aaff;
}

.tool-btn {
  color: #666 !important;
  border-color: #2a2a2a !important;
}
.tool-btn:hover {
  color: #aaa !important;
  background: #1e1e1e !important;
}

.reset-zoom-btn {
  margin-left: auto;
  color: #ffcc00 !important;
  border-color: #554400 !important;
}
.reset-zoom-btn:hover {
  background: #221a00 !important;
  border-color: #ffcc00 !important;
}

.threshold-input {
  width: 44px;
  background: #1a1a1a;
  border: 1px solid #333;
  color: #ccc;
  padding: 2px 4px;
  font-family: monospace;
  font-size: 12px;
  border-radius: 2px;
  -moz-appearance: textfield;
  text-align: center;
}
.threshold-input::-webkit-inner-spin-button,
.threshold-input::-webkit-outer-spin-button { opacity: 0.4; }
.threshold-input:focus { outline: none; border-color: #555; }

.chart {
  display: block;
  width: 100%;
  height: 210px;
  flex-shrink: 0;
  cursor: crosshair;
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
  font-size: 10px;
  font-family: monospace;
  font-weight: bold;
  letter-spacing: 0.08em;
  background: transparent;
  color: #444;
  border: none;
  border-right: 1px solid #1a1a1a;
  cursor: pointer;
  transition: color 0.1s;
}

.panel-tabs button:hover { color: #666; }
.panel-tabs button.active { color: #00aaff; border-bottom: 2px solid #00aaff; }

.tab-count {
  display: inline-block;
  background: #00aaff;
  color: #000;
  border-radius: 8px;
  padding: 0 5px;
  font-size: 9px;
  margin-left: 4px;
  font-weight: bold;
}

.tab-spacer { flex: 1; }

.calibrating-label {
  font-size: 10px;
  font-family: monospace;
  color: #444;
  padding: 0 8px;
}

.baseline-age-label {
  font-size: 10px;
  font-family: monospace;
  color: #2a4a2a;
  padding: 0 8px;
}

.small-btn {
  font-size: 10px !important;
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
  font-size: 11px;
  font-family: monospace;
  color: #333;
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

.a-freq   { font-size: 12px; font-family: monospace; color: #ccc; min-width: 110px; }
.a-excess { font-size: 11px; font-family: monospace; color: #ffaa00; min-width: 60px; }
.a-age    { font-size: 10px; font-family: monospace; color: #444; flex: 1; }

.save-btn, .tune-btn {
  padding: 1px 8px;
  font-size: 10px;
  font-family: monospace;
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
.save-btn.saving { color: #555; border-color: #333; cursor: default; }
.save-btn.saved  { color: #00cc66; border-color: #006633; cursor: default; }

.tune-btn {
  background: #1a0a00;
  color: #ff8800;
  border-color: #553300;
}
.tune-btn:hover { background: #2a1000; border-color: #ff8800; }

.detail-hint {
  padding: 3px 10px;
  font-size: 10px;
  font-family: monospace;
  color: #2a4a2a;
  border-top: 1px solid #111;
}

.save-result {
  padding: 3px 10px;
  font-size: 10px;
  font-family: monospace;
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
  font-family: monospace;
}
.capture-row:hover { background: #0f0f0f; }

.c-freq { font-size: 12px; color: #aaa; min-width: 110px; }
.c-time { font-size: 10px; color: #555; flex: 1; }
.c-size { font-size: 10px; color: #3a3a3a; min-width: 50px; text-align: right; }

.del-btn {
  padding: 1px 7px;
  font-size: 11px;
  font-family: monospace;
  background: transparent;
  color: #442222;
  border: 1px solid #331111;
  border-radius: 2px;
  cursor: pointer;
  transition: color 0.1s, border-color 0.1s;
}
.del-btn:hover { color: #cc4444; border-color: #cc4444; }
</style>

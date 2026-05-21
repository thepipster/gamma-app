<template>
  <div class="rf-panel">
    <!-- Frequency axis bar -->
    <canvas ref="freqAxisRef" class="freq-axis" :width="W" :height="AXIS_H" />

    <!-- Waterfall (scroll wheel to zoom) -->
    <div class="waterfall-wrap">
      <canvas ref="waterfallRef" class="waterfall" :width="W" :height="WF_H" />
      <div class="wf-overlay">
        <span>{{ centerFreqMHz }} MHz</span>
        <span v-if="isZoomed" class="zoom-badge">{{ zoomLabel }}</span>
        <span>{{ fps }} fps</span>
      </div>
    </div>

    <!-- Chart toolbar -->
    <div class="chart-bar">
      <span class="chart-label">Plot:</span>
      <button :class="{ active: mode === 'freq' }" @click="mode = 'freq'">Frequency Domain</button>
      <button :class="{ active: mode === 'time' }" @click="mode = 'time'">Time Domain</button>
      <button v-if="isZoomed" class="reset-zoom-btn" @click="resetZoom">Reset Zoom</button>
    </div>

    <!-- Spectrum / time chart (scroll wheel to zoom) -->
    <canvas ref="chartRef" class="chart" :width="W" :height="CHART_H" />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onUnmounted, watch, computed } from "vue";
import { useHackRF } from "../composables/useHackRF";

const W = 1024;
const AXIS_H = 28;
const WF_H = 400;
const CHART_H = 140;
const DB_MIN = -100;
const DB_MAX = 0;

// Raw history ring buffer — needed to re-render the waterfall at any zoom level.
const MAX_HISTORY = WF_H;

const freqAxisRef = ref<HTMLCanvasElement | null>(null);
const waterfallRef = ref<HTMLCanvasElement | null>(null);
const chartRef = ref<HTMLCanvasElement | null>(null);
const mode = ref<"freq" | "time">("freq");

// Zoom state: fractions [0, 1] of the full captured spectrum.
const zoomStart = ref(0);
const zoomEnd = ref(1);

const isZoomed = computed(() => zoomStart.value > 0.001 || zoomEnd.value < 0.999);
const zoomLabel = computed(() => {
  const span = zoomEnd.value - zoomStart.value;
  return `${Math.round(1 / span)}x zoom`;
});

const { latestFrame } = useHackRF();

let fpsCounter = 0;
let lastFpsTime = performance.now();
const fps = ref(0);

let wfCtx: CanvasRenderingContext2D | null = null;
let wfImageData: ImageData | null = null;

// Ring buffer of raw FFT bins for re-rendering when zoom changes.
const rawHistory: (Float32Array | null)[] = new Array(MAX_HISTORY).fill(null);
let histHead = 0;
let histCount = 0;

function pushHistory(bins: readonly number[]) {
  let buf = rawHistory[histHead];
  if (!buf || buf.length !== bins.length) {
    buf = new Float32Array(bins.length);
    rawHistory[histHead] = buf;
  }
  for (let i = 0; i < bins.length; i++) buf[i] = bins[i];
  histHead = (histHead + 1) % MAX_HISTORY;
  if (histCount < MAX_HISTORY) histCount++;
}

function getHistoryRow(rowFromTop: number): Float32Array | null {
  if (rowFromTop >= histCount) return null;
  return rawHistory[(histHead - 1 - rowFromTop + MAX_HISTORY * 2) % MAX_HISTORY];
}

// Rolling buffer for time-domain chart peak power (within zoomed range).
const TIME_BUFFER = W;
const timeBuffer: number[] = new Array(TIME_BUFFER).fill(DB_MIN);

// ─── colour mapping ──────────────────────────────────────────────────────────

function dbToRgb(db: number): [number, number, number] {
  const t = Math.max(0, Math.min(1, (db + 100) / 100));
  const hue = 240 - t * 240;
  const h = hue / 60;
  const c = 1.0;
  const x = 1 - Math.abs((h % 2) - 1);
  let r = 0, g = 0, b = 0;
  if (h < 1) { r = c; g = x; }
  else if (h < 2) { r = x; g = c; }
  else if (h < 3) { g = c; b = x; }
  else if (h < 4) { g = x; b = c; }
  else if (h < 5) { r = x; b = c; }
  else { r = c; b = x; }
  const m = 0.5 - c / 2;
  return [Math.round((r + m) * 255), Math.round((g + m) * 255), Math.round((b + m) * 255)];
}

// ─── helpers ─────────────────────────────────────────────────────────────────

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
  const startBin = Math.floor(zoomStart.value * len);
  const endBin = Math.ceil(zoomEnd.value * len);
  return (bins as number[]).slice(startBin, endBin);
}

// ─── frequency axis ───────────────────────────────────────────────────────────

function drawFreqAxis(startHz: number, endHz: number) {
  const canvas = freqAxisRef.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d")!;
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
  ctx.moveTo(0, AXIS_H - 0.5);
  ctx.lineTo(W, AXIS_H - 0.5);
  ctx.stroke();
}

// ─── waterfall time-axis overlay ──────────────────────────────────────────────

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
    wfCtx.strokeStyle = "rgba(255,255,255,0.15)";
    wfCtx.beginPath();
    wfCtx.moveTo(0, row + 0.5);
    wfCtx.lineTo(W, row + 0.5);
    wfCtx.stroke();
    const label = t < 60 ? `${Math.round(t)}s` : `${Math.round(t / 60)}m`;
    wfCtx.fillStyle = "rgba(255,255,255,0.45)";
    wfCtx.fillText(label, 4, row + 2);
  }

  wfCtx.restore();
}

// ─── waterfall rendering ─────────────────────────────────────────────────────

function paintWaterfallRow(
  rowOffset: number,
  bins: Float32Array | readonly number[],
  zs: number,
  ze: number,
  data: Uint8ClampedArray,
) {
  const len = bins.length;
  const startBin = Math.floor(zs * len);
  const endBin = Math.ceil(ze * len);
  const zoomedLen = Math.max(1, endBin - startBin);
  for (let x = 0; x < W; x++) {
    const binIdx = Math.min(startBin + Math.floor((x / W) * zoomedLen), len - 1);
    const db = bins[binIdx] as number;
    const [r, g, b] = dbToRgb(db);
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
}

// ─── chart ────────────────────────────────────────────────────────────────────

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
    ctx.moveTo(0, Math.round(y) + 0.5);
    ctx.lineTo(W, Math.round(y) + 0.5);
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

function drawSpectrumChart(bins: readonly number[]) {
  const canvas = chartRef.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d")!;
  drawChartBackground(ctx);

  ctx.beginPath();
  ctx.moveTo(0, CHART_H);
  for (let x = 0; x < W; x++) {
    const binIdx = Math.floor((x / W) * bins.length);
    ctx.lineTo(x, dbToY(Math.max(DB_MIN, Math.min(DB_MAX, bins[binIdx])), CHART_H));
  }
  ctx.lineTo(W - 1, CHART_H);
  ctx.closePath();
  ctx.fillStyle = "rgba(0,200,100,0.12)";
  ctx.fill();

  ctx.beginPath();
  for (let x = 0; x < W; x++) {
    const binIdx = Math.floor((x / W) * bins.length);
    const y = dbToY(Math.max(DB_MIN, Math.min(DB_MAX, bins[binIdx])), CHART_H);
    if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.strokeStyle = "#00c864";
  ctx.lineWidth = 1;
  ctx.stroke();

  ctx.fillStyle = "#555";
  ctx.font = "10px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "right";
  ctx.fillText("dB", W - 4, 3);
}

function drawTimeChart() {
  const canvas = chartRef.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d")!;
  drawChartBackground(ctx);

  ctx.beginPath();
  for (let i = 0; i < TIME_BUFFER; i++) {
    const x = (i / (TIME_BUFFER - 1)) * (W - 1);
    const y = dbToY(Math.max(DB_MIN, Math.min(DB_MAX, timeBuffer[i])), CHART_H);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.strokeStyle = "#00aaff";
  ctx.lineWidth = 1;
  ctx.stroke();

  ctx.fillStyle = "#555";
  ctx.font = "10px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  ctx.fillText("older ←", 36, 3);
  ctx.textAlign = "right";
  ctx.fillText("→ newer", W - 4, 3);
  ctx.textAlign = "left";
  ctx.fillText("dB", 4, 3);
}

// ─── zoom ─────────────────────────────────────────────────────────────────────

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
  let newSpan = Math.max(0.01, Math.min(1, curSpan * factor));

  let newStart = specFrac - fracInView * newSpan;
  let newEnd = newStart + newSpan;

  if (newStart < 0) { newEnd -= newStart; newStart = 0; }
  if (newEnd > 1) { newStart -= (newEnd - 1); newEnd = 1; }

  zoomStart.value = Math.max(0, newStart);
  zoomEnd.value = Math.min(1, newEnd);
}

// ─── lifecycle ────────────────────────────────────────────────────────────────

onMounted(() => {
  const wf = waterfallRef.value;
  if (wf) {
    wfCtx = wf.getContext("2d");
    wfImageData = wfCtx!.createImageData(W, WF_H);
    for (let i = 3; i < wfImageData.data.length; i += 4) wfImageData.data[i] = 255;
    wf.addEventListener("wheel", onWheelZoom, { passive: false });
  }
  chartRef.value?.addEventListener("wheel", onWheelZoom, { passive: false });
});

onUnmounted(() => {
  waterfallRef.value?.removeEventListener("wheel", onWheelZoom);
  chartRef.value?.removeEventListener("wheel", onWheelZoom);
});

// ─── frame handler ────────────────────────────────────────────────────────────

watch(latestFrame, (frame) => {
  if (!frame || !wfCtx || !wfImageData) return;

  pushHistory(frame.bins);
  incrementalWaterfallUpdate(frame.bins);

  const halfHz = frame.sample_rate_hz / 2;
  const fullStartHz = frame.center_freq_hz - halfHz;
  drawFreqAxis(
    fullStartHz + zoomStart.value * frame.sample_rate_hz,
    fullStartHz + zoomEnd.value * frame.sample_rate_hz,
  );

  const zoomedBins = getZoomedBins(frame.bins);
  let maxDb = zoomedBins[0] ?? DB_MIN;
  for (let i = 1; i < zoomedBins.length; i++) if (zoomedBins[i] > maxDb) maxDb = zoomedBins[i];
  timeBuffer.shift();
  timeBuffer.push(maxDb);

  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else drawTimeChart();

  fpsCounter++;
  const now = performance.now();
  if (now - lastFpsTime >= 1000) {
    fps.value = fpsCounter;
    fpsCounter = 0;
    lastFpsTime = now;
  }
});

// Re-render everything from history when zoom changes.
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
  else drawTimeChart();
});

watch(mode, () => {
  const frame = latestFrame.value;
  if (!frame) return;
  const zoomedBins = getZoomedBins(frame.bins);
  if (mode.value === "freq") drawSpectrumChart(zoomedBins);
  else drawTimeChart();
});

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
  color: rgba(255, 255, 255, 0.65);
  font-size: 11px;
  font-family: monospace;
  pointer-events: none;
}

.zoom-badge {
  color: #ffcc00;
  font-weight: bold;
}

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
  margin-right: 2px;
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

.chart-bar button:hover:not(.active):not(.reset-zoom-btn) {
  background: #222;
  color: #888;
}

.chart-bar button.active {
  background: #002a1a;
  color: #00c864;
  border-color: #00c864;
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

.chart {
  display: block;
  width: 100%;
  height: 140px;
  flex-shrink: 0;
  cursor: crosshair;
}
</style>

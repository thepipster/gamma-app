<template>
  <div class="gamma-card">
    <!-- Header row -->
    <div class="gc-header">
      <span class="dot" :class="{ live: sensor.connected }" />
      <span class="name">{{ name }}</span>
      <span class="hw-badge" :class="sensor.connected ? 'active' : 'dim'">RC</span>
      <span class="ts">{{ lastTs }}</span>
    </div>

    <!-- Dose / count rate display -->
    <div class="rate-row">
      <span class="rate-label">{{ hasDose ? 'Dose Rate' : 'Count Rate' }}</span>
      <span class="rate-value" :class="rateClass">{{ rateDisplay }}</span>
      <span class="rate-unit">{{ hasDose ? 'μSv/h' : 'cps' }}</span>
      <span class="rate-total">{{ binCount }} bins · peak {{ peak }}</span>
    </div>

    <!-- Spectrum chart: current (faint) + EMA baseline (amber) -->
    <canvas ref="specRef" class="spec-canvas" />

    <!-- Energy axis (only when calibration available) -->
    <canvas v-if="hasCalibration" ref="axisRef" class="axis-canvas" />

    <!-- Waterfall — newest row scrolls in at top -->
    <div class="wf-wrap" ref="wfWrapRef">
      <canvas ref="wfRef" class="wf-canvas" />
      <div class="wf-overlay">
        <span>γ waterfall · {{ name }}</span>
        <span>{{ historyDisplay }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from "vue";
import type { PiSensor } from "../composables/usePiSensors";
import type { GammaBin } from "../types/protocol";

const props = defineProps<{ sensor: PiSensor; name: string }>();

const W      = 512;
const SPEC_H = 100;
const AXIS_H = 18;
const WF_H   = 300;

const SPEC_ALPHA = 0.05;

const specRef = ref<HTMLCanvasElement | null>(null);
const axisRef = ref<HTMLCanvasElement | null>(null);
const wfRef   = ref<HTMLCanvasElement | null>(null);

let wfCtx: CanvasRenderingContext2D | null = null;
let wfImageData: ImageData | null = null;
let avgCounts: Float32Array | null = null;
let rowCount = 0;

// ── Derived data ──────────────────────────────────────────────────────────────

const frame = computed(() => props.sensor.latest);
const gamma = computed((): GammaBin[] => frame.value?.gamma ?? []);

const hasDose = computed(() =>
  (frame.value?.dose_rate_usvh ?? 0) > 0
);
const hasCalibration = computed(() =>
  (frame.value?.a1 ?? 0) > 0
);

const doseRate = computed(() => frame.value?.dose_rate_usvh ?? 0);
const countRate = computed(() => {
  if (frame.value?.count_rate_cps !== undefined) return frame.value.count_rate_cps;
  const total = gamma.value.reduce((s, [, c]) => s + c, 0);
  const durationS = frame.value?.duration_s ?? 1;
  return total / Math.max(durationS, 0.001);
});

const rateDisplay = computed(() =>
  hasDose.value ? doseRate.value.toFixed(3) : countRate.value.toFixed(1)
);
const rateClass = computed(() =>
  props.sensor.connected ? "normal" : "inactive"
);

const binCount = computed(() => gamma.value.length);
const peak = computed(() =>
  gamma.value.length ? Math.max(...gamma.value.map(([, c]) => c)) : 0
);
const lastTs = computed(() => {
  const ts = frame.value?.timestamp;
  return ts ? new Date(ts).toLocaleTimeString() : "—";
});
const historyDisplay = computed(() => {
  if (rowCount < 60) return `${rowCount}s`;
  return `${Math.floor(rowCount / 60)}m ${rowCount % 60}s`;
});

// ── Helpers ───────────────────────────────────────────────────────────────────

function expandBins(bins: GammaBin[]): Float32Array {
  const nCh = frame.value?.n_channels ?? 1024;
  const dense = new Float32Array(nCh);
  for (const [bin, count] of bins) {
    if (bin >= 0 && bin < nCh) dense[bin] = count;
  }
  return dense;
}

function countToRgb(t: number): [number, number, number] {
  if (t <= 0) return [0, 0, 0];
  const c = Math.min(1, t);
  const hue = 260 - c * 200;
  const h = hue / 60;
  const x = c * (1 - Math.abs((h % 2) - 1));
  let r = 0, g = 0, b = 0;
  if      (h < 1) { r = c; g = x; }
  else if (h < 2) { r = x; g = c; }
  else if (h < 3) { g = c; b = x; }
  else if (h < 4) { g = x; b = c; }
  else if (h < 5) { r = x; b = c; }
  else            { r = c; b = x; }
  return [Math.round(r * 255), Math.round(g * 255), Math.round(b * 255)];
}

// ── EMA baseline ──────────────────────────────────────────────────────────────

function updateEma(dense: Float32Array) {
  if (!avgCounts || avgCounts.length !== dense.length) {
    avgCounts = dense.slice();
    return;
  }
  for (let i = 0; i < dense.length; i++) {
    avgCounts[i] = SPEC_ALPHA * dense[i] + (1 - SPEC_ALPHA) * avgCounts[i];
  }
}

// ── Spectrum chart ─────────────────────────────────────────────────────────────

function drawSpectrum(dense: Float32Array) {
  const el = specRef.value;
  if (!el) return;
  const ctx = el.getContext("2d");
  if (!ctx) return;
  const { width, height } = el;
  const nCh = dense.length;

  ctx.fillStyle = "#080808";
  ctx.fillRect(0, 0, width, height);

  const refMax = avgCounts
    ? Math.max(...avgCounts) * 6
    : Math.max(...dense) * 1.5;
  const logRef = Math.log1p(Math.max(refMax, 1));

  // Current bins — faint green bars
  const bw = width / nCh;
  for (let i = 0; i < nCh; i++) {
    if (!dense[i]) continue;
    const t = Math.min(1, Math.log1p(dense[i]) / logRef);
    const barH = Math.max(1, t * height);
    ctx.fillStyle = `rgba(0,200,100,${0.25 + t * 0.15})`;
    ctx.fillRect(i * bw, height - barH, Math.max(bw, 1), barH);
  }

  // EMA baseline — amber line
  if (avgCounts && avgCounts.length === nCh) {
    ctx.beginPath();
    for (let x = 0; x < width; x++) {
      const ch = Math.min(nCh - 1, Math.floor((x / width) * nCh));
      const y = height - Math.min(1, Math.log1p(avgCounts[ch]) / logRef) * height;
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#ffaa00";
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  ctx.fillStyle = "#8a8a8a";
  ctx.font = "9px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "right";
  ctx.fillText("cts (log)", width - 3, 3);
}

// ── Energy axis ───────────────────────────────────────────────────────────────

function drawAxis() {
  const el = axisRef.value;
  if (!el || !frame.value) return;
  const { a0 = 0, a1 = 1, a2 = 0, n_channels = 1024 } = frame.value;
  const ctx = el.getContext("2d");
  if (!ctx) return;
  const { width } = el;
  ctx.fillStyle = "#0d0d0d";
  ctx.fillRect(0, 0, width, AXIS_H);
  if (!a1) return;

  const maxKeV = a0 + a1 * (n_channels - 1) + a2 * (n_channels - 1) ** 2;
  const raw = maxKeV / 6;
  const mag = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
  const norm = raw / mag;
  const stepKeV = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;

  ctx.font = "9px monospace";
  ctx.textBaseline = "top";
  ctx.strokeStyle = "#2a2a2a";
  ctx.lineWidth = 1;

  for (let kev = stepKeV; kev < maxKeV; kev += stepKeV) {
    const frac = (kev - a0) / (a1 * (n_channels - 1));
    if (frac < 0.02 || frac > 0.98) continue;
    const x = frac * width;
    ctx.beginPath();
    ctx.moveTo(Math.round(x) + 0.5, 0);
    ctx.lineTo(Math.round(x) + 0.5, 5);
    ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillStyle = "#9a9a9a";
    ctx.fillText(`${Math.round(kev)}`, x, 6);
  }
  ctx.textAlign = "right";
  ctx.fillStyle = "#8a8a8a";
  ctx.fillText("keV", width - 2, 6);
}

// ── Waterfall ─────────────────────────────────────────────────────────────────

function pushWaterfallRow(dense: Float32Array) {
  if (!wfCtx || !wfImageData) return;
  const data = wfImageData.data;
  const nCh = dense.length;

  let rowMax = 0;
  for (let i = 0; i < nCh; i++) if (dense[i] > rowMax) rowMax = dense[i];
  const logMax = rowMax > 0 ? Math.log1p(rowMax) : 1;

  data.copyWithin(W * 4, 0, W * (WF_H - 1) * 4);
  for (let x = 0; x < W; x++) {
    const ch = Math.min(nCh - 1, Math.floor((x / W) * nCh));
    const t = rowMax > 0 ? Math.log1p(dense[ch]) / logMax : 0;
    const [r, g, b] = countToRgb(t);
    const idx = x * 4;
    data[idx] = r; data[idx + 1] = g; data[idx + 2] = b;
  }
  wfCtx.putImageData(wfImageData, 0, 0);
  rowCount++;
}

// ── Lifecycle ─────────────────────────────────────────────────────────────────

onMounted(() => {
  const wf = wfRef.value;
  if (!wf) return;
  wfCtx = wf.getContext("2d");
  wfImageData = wfCtx!.createImageData(W, WF_H);
  for (let i = 3; i < wfImageData.data.length; i += 4) wfImageData.data[i] = 255;

  const sp = specRef.value;
  if (sp) { sp.width = W; sp.height = SPEC_H; }

  const ax = axisRef.value;
  if (ax) { ax.width = W; ax.height = AXIS_H; }
});

watch(gamma, (bins) => {
  if (!bins.length) return;
  const dense = expandBins(bins);
  updateEma(dense);
  drawSpectrum(dense);
  drawAxis();
  pushWaterfallRow(dense);
}, { deep: true });
</script>

<style scoped>
.gamma-card {
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  box-shadow: var(--shadow-panel);
}

/* ── Header ──────────────────────────────────────────────────────────────── */

.gc-header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px 4px;
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  flex-shrink: 0;
}

.dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  background: #333;
  flex-shrink: 0;
}
.dot.live { background: var(--accent-green); box-shadow: 0 0 6px var(--accent-green); }

.name { color: var(--text-heading); font-weight: 600; flex: 1; }

.hw-badge {
  font-size: var(--font-size-xxs); font-weight: 700;
  padding: 1px 4px; border-radius: 2px; border: 1px solid;
}
.hw-badge.active { color: var(--accent-green); background: var(--accent-green-soft); border-color: rgba(0,255,136,0.3); }
.hw-badge.dim    { color: var(--text-dim); border-color: #222; }

.ts { color: var(--text-dim); font-size: var(--font-size-xs); }

/* ── Rate row ────────────────────────────────────────────────────────────── */

.rate-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding: 3px 10px 7px;
  font-family: var(--font-mono);
  flex-shrink: 0;
  border-bottom: 1px solid var(--border-subtle);
}

.rate-label { color: var(--text-muted); font-size: var(--font-size-sm); text-transform: uppercase; letter-spacing: var(--letter-spaced-sm); }
.rate-value { font-size: var(--font-size-readout-md); font-weight: bold; line-height: 1; }
.rate-value.normal   { color: var(--accent-green); }
.rate-value.inactive { color: var(--text-dim); }
.rate-unit  { color: var(--text-secondary); font-size: var(--font-size-md); }
.rate-total { color: var(--text-faint); font-size: var(--font-size-xs); margin-left: auto; }

/* ── Canvases ─────────────────────────────────────────────────────────────── */

.spec-canvas {
  display: block;
  width: 100%;
  flex-shrink: 0;
  border-bottom: 1px solid var(--border-subtle);
}

.axis-canvas {
  display: block;
  width: 100%;
  flex-shrink: 0;
}

/* ── Waterfall ────────────────────────────────────────────────────────────── */

.wf-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border-top: 1px solid var(--border-subtle);
}

.wf-canvas {
  position: absolute;
  top: 0; left: 0;
  width: 100%;
  height: 100%;
  display: block;
  image-rendering: pixelated;
}

.wf-overlay {
  position: absolute;
  top: 4px; right: 6px;
  display: flex;
  gap: 10px;
  color: var(--overlay-text-faint);
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  pointer-events: none;
}
</style>

<template>
  <div class="gamma-card">
    <div class="gc-header">
      <span class="dot" :class="{ live: sensor.connected }" />
      <span class="name">{{ name }}</span>
      <span class="hw-badge" :class="sensor.connected ? 'active' : 'dim'">RC</span>
      <span class="ts">{{ lastTs }}</span>
    </div>

    <div class="rate-row">
      <span class="rate-label">{{ hasDose ? 'Dose Rate' : 'Count Rate' }}</span>
      <span class="rate-value" :class="rateClass">{{ rateDisplay }}</span>
      <span class="rate-unit">{{ hasDose ? 'μSv/h' : 'cps' }}</span>
      <span class="rate-total">{{ binCount }} bins · peak {{ peak }}</span>
    </div>

    <!-- Spectrum chart (Chart.js) -->
    <div class="spec-header">
      <span class="spec-label">Spectrum {{ hasCalib ? '(keV)' : '(channel)' }}</span>
      <div class="scale-btns">
        <button class="scale-btn" :class="{ active: logScale }" @click="logScale = true">Log</button>
        <button class="scale-btn" :class="{ active: !logScale }" @click="logScale = false">Lin</button>
      </div>
    </div>
    <div class="spec-wrap">
      <canvas ref="specRef" />
    </div>

    <!-- Waterfall — newest row at top -->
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
import { ref, computed, watch, onMounted, onUnmounted, shallowRef } from "vue";
import { Chart, registerables } from "chart.js";
import type { PiSensor } from "../composables/usePiSensors";
import type { GammaBin } from "../types/protocol";

Chart.register(...registerables);

const props = defineProps<{ sensor: PiSensor; name: string }>();

const SPEC_ALPHA = 0.05;

const specRef    = ref<HTMLCanvasElement | null>(null);
const wfRef      = ref<HTMLCanvasElement | null>(null);
const wfWrapRef  = ref<HTMLElement | null>(null);
const logScale   = ref(true);

let specChart: Chart | null = null;
const lastDense  = shallowRef<Float32Array | null>(null);
let wfCtx: CanvasRenderingContext2D | null = null;
let wfImageData: ImageData | null = null;
let avgCounts: Float32Array | null = null;
let wfBufW = 0;
let wfBufH = 0;
let rowCount = 0;
let wfRo: ResizeObserver | null = null;

// ── Derived data ──────────────────────────────────────────────────────────────

const frame     = computed(() => props.sensor.latest);
const gamma     = computed((): GammaBin[] => frame.value?.gamma ?? []);
const hasDose   = computed(() => (frame.value?.dose_rate_usvh ?? 0) > 0);
const hasCalib  = computed(() => (frame.value?.a1 ?? 0) > 0);

const doseRate  = computed(() => frame.value?.dose_rate_usvh ?? 0);
const countRate = computed(() => {
  if (frame.value?.count_rate_cps !== undefined) return frame.value.count_rate_cps;
  const total = gamma.value.reduce((s, [, c]) => s + c, 0);
  return total / Math.max(frame.value?.duration_s ?? 1, 0.001);
});

const rateDisplay = computed(() =>
  hasDose.value ? doseRate.value.toFixed(3) : countRate.value.toFixed(1)
);
const rateClass   = computed(() => props.sensor.connected ? "normal" : "inactive");
const binCount    = computed(() => gamma.value.length);
const peak        = computed(() =>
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

// ── Chart.js spectrum ─────────────────────────────────────────────────────────

function buildXLabels(n: number): string[] {
  if (!hasCalib.value || !frame.value) return Array.from({ length: n }, (_, i) => String(i));
  const { a0 = 0, a1 = 1, a2 = 0 } = frame.value;
  return Array.from({ length: n }, (_, i) => {
    const keV = a0 + a1 * i + a2 * i * i;
    return keV >= 0 ? String(Math.round(keV)) : "";
  });
}

function initChart(el: HTMLCanvasElement) {
  specChart = new Chart(el, {
    data: {
      labels: [],
      datasets: [
        {
          type: "bar" as const,
          label: "Spectrum",
          data: [],
          backgroundColor: "rgba(0,180,80,0.3)",
          borderColor: "transparent",
          borderWidth: 0,
          barPercentage: 1.0,
          categoryPercentage: 1.0,
          order: 2,
        },
        {
          type: "line" as const,
          label: "Baseline",
          data: [],
          borderColor: "#ffaa00",
          borderWidth: 1.5,
          pointRadius: 0,
          tension: 0,
          fill: false,
          order: 1,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: {
        legend: { display: false },
        tooltip: { enabled: false },
      },
      scales: {
        x: {
          grid: { color: "#1a1a1a" },
          border: { color: "#2a2a2a" },
          ticks: {
            color: "#888",
            font: { size: 10, family: "monospace" },
            maxRotation: 0,
            autoSkip: true,
            maxTicksLimit: 8,
          },
        },
        y: {
          grid: { color: "#1a1a1a" },
          border: { color: "#2a2a2a" },
          ticks: {
            color: "#888",
            font: { size: 10, family: "monospace" },
            maxTicksLimit: 4,
            callback: (v) => Number(v).toFixed(1),
          },
          min: 0,
          title: {
            display: true,
            text: "log(cts+1)",
            color: "#555",
            font: { size: 9, family: "monospace" },
          },
        },
      },
    },
  });
}

function scaleVal(v: number): number {
  return logScale.value ? Math.log1p(v) : v;
}

function updateChart(dense: Float32Array) {
  if (!specChart) return;
  lastDense.value = dense;
  const n = dense.length;

  const specData = Array.from({ length: n }, (_, i) => scaleVal(dense[i]));
  const baseData = avgCounts
    ? Array.from({ length: n }, (_, i) => scaleVal(avgCounts![i]))
    : null;

  if ((specChart.data.labels as string[]).length !== n) {
    specChart.data.labels = buildXLabels(n);
  }

  specChart.data.datasets[0].data = specData;
  if (baseData) specChart.data.datasets[1].data = baseData;

  const yAxis = specChart.options.scales?.["y"] as any;
  if (yAxis?.title) yAxis.title.text = logScale.value ? "log(cts+1)" : "counts";

  specChart.update("none");
}

// ── Waterfall (DPR-aware canvas) ──────────────────────────────────────────────

function resizeWaterfall() {
  const el = wfRef.value;
  if (!el) return;
  const dpr  = window.devicePixelRatio || 1;
  const rect = el.getBoundingClientRect();
  const w    = Math.round(rect.width  * dpr);
  const h    = Math.round(rect.height * dpr);
  if (w < 4 || h < 4) return;   // hidden (display:none) — preserve buffer
  if (w === wfBufW && h === wfBufH) return;
  wfBufW = w; wfBufH = h;
  el.width  = w;
  el.height = h;
  wfCtx      = el.getContext("2d");
  wfImageData = wfCtx!.createImageData(w, h);
  for (let i = 3; i < wfImageData.data.length; i += 4) wfImageData.data[i] = 255;
}

function pushWaterfallRow(dense: Float32Array) {
  if (!wfCtx || !wfImageData || wfBufW === 0 || wfBufH === 0) return;
  const data = wfImageData.data;
  const nCh  = dense.length;

  let rowMax = 0;
  for (let i = 0; i < nCh; i++) if (dense[i] > rowMax) rowMax = dense[i];
  const logMax = rowMax > 0 ? Math.log1p(rowMax) : 1;

  data.copyWithin(wfBufW * 4, 0, wfBufW * (wfBufH - 1) * 4);
  for (let x = 0; x < wfBufW; x++) {
    const ch = Math.min(nCh - 1, Math.floor((x / wfBufW) * nCh));
    const t  = rowMax > 0 ? Math.log1p(dense[ch]) / logMax : 0;
    const [r, g, b] = countToRgb(t);
    const idx = x * 4;
    data[idx] = r; data[idx + 1] = g; data[idx + 2] = b;
  }
  wfCtx.putImageData(wfImageData, 0, 0);
  rowCount++;
}

// ── Lifecycle ─────────────────────────────────────────────────────────────────

onMounted(() => {
  if (specRef.value) initChart(specRef.value);

  resizeWaterfall();
  wfRo = new ResizeObserver(resizeWaterfall);
  if (wfRef.value) wfRo.observe(wfRef.value);
});

onUnmounted(() => {
  wfRo?.disconnect();
  specChart?.destroy();
  specChart = null;
});

watch(gamma, (bins) => {
  if (!bins.length) return;
  const dense = expandBins(bins);
  updateEma(dense);
  updateChart(dense);
  pushWaterfallRow(dense);
}, { deep: true });

watch(logScale, () => {
  if (lastDense.value) updateChart(lastDense.value);
});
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

/* ── Rate row ─────────────────────────────────────────────────────────────── */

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

/* ── Spectrum chart ───────────────────────────────────────────────────────── */

.spec-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 3px 10px 2px;
  flex-shrink: 0;
}

.spec-label {
  color: var(--text-dim);
  font-family: var(--font-mono);
  font-size: var(--font-size-xxs);
  text-transform: uppercase;
  letter-spacing: var(--letter-spaced-md);
}

.scale-btns {
  display: flex;
  gap: 1px;
}

.scale-btn {
  padding: 1px 7px;
  background: transparent;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  color: var(--text-dim);
  font-family: var(--font-mono);
  font-size: var(--font-size-xxs);
  cursor: pointer;
}
.scale-btn.active {
  background: var(--accent-green);
  color: #001a0a;
  border-color: var(--accent-green);
  font-weight: 700;
}

.spec-wrap {
  height: 110px;
  flex-shrink: 0;
  background: #060606;
  border-bottom: 1px solid var(--border-subtle);
  padding: 2px 0;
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

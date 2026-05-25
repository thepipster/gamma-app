<template>
  <div class="gamma-panel">
    <!-- Dose readout -->
    <div class="dose-display">
      <span class="label">Dose Rate</span>
      <span class="value" :class="doseClass">{{ doseRateDisplay }}</span>
      <span class="unit">μSv/h</span>
      <span class="total">{{ cpsDisplay }} cps · {{ totalDisplay }} cts</span>
    </div>

    <!-- Dose-rate anomaly / baseline bar -->
    <div
      v-if="gammaFrameCount >= MIN_GAMMA_FRAMES"
      class="gamma-status-bar"
      :class="{ anomaly: gammaAnomalyActive }"
    >
      <template v-if="gammaAnomalyActive">
        <span class="anomaly-flash">⚡ DOSE BURST</span>
        <span class="anomaly-excess">+{{ gammaExcess.toFixed(3) }} μSv/h above baseline</span>
        <button class="save-gamma-btn" @click="saveGamma()" :disabled="gammaSaving || gammaSaved">
          {{ gammaSaving ? 'Saving…' : gammaSaved ? 'Saved ✓' : 'Save' }}
        </button>
      </template>
      <template v-else>
        <span class="baseline-info">dose baseline {{ avgDoseRateDisplay }} μSv/h</span>
        <span class="threshold-sep">·</span>
        <span class="threshold-info">alert ±</span>
        <input
          v-model.number="doseThreshold"
          type="number" step="0.05" min="0.05" max="10"
          class="gamma-threshold-input"
          title="μSv/h above dose baseline to trigger alert"
        />
        <span class="threshold-info">μSv/h</span>
        <span class="baseline-age" v-if="gammaSavedAt">· {{ gammaBaselineAgeLabel }}</span>
        <button class="recalibrate-btn" @click="recalibrateGamma()">Recalibrate</button>
      </template>
    </div>
    <div v-else-if="gammaFrameCount > 0" class="gamma-calibrating">
      Calibrating dose baseline… {{ gammaFrameCount }}/{{ MIN_GAMMA_FRAMES }}
    </div>

    <!-- Spectrum baseline chart: current (faint) + EMA (amber) + threshold (dashed red) -->
    <canvas ref="spectrumRef" class="spectrum-chart" />

    <!-- Chart toolbar: sigma threshold + recalibrate -->
    <div class="chart-bar">
      <span class="chart-label">Spectrum alert:</span>
      <input
        v-model.number="specSigmaThreshold"
        type="number" min="2" max="20" step="0.5"
        class="gamma-threshold-input"
        title="Sigma above Poisson baseline to flag spectral peak"
      />
      <span class="chart-label">σ</span>
      <span
        v-if="specFrameCount < MIN_SPEC_FRAMES && specFrameCount > 0"
        class="calibrating-label"
      >calibrating… {{ specFrameCount }}/{{ MIN_SPEC_FRAMES }}</span>
      <span v-else-if="specSavedAt" class="baseline-age-label">· spec baseline {{ specBaselineAgeLabel }}</span>
      <button class="recalibrate-btn chart-recal" @click="recalibrateSpectrum()">Recalibrate</button>
    </div>

    <!-- Energy axis (keV labels) -->
    <canvas ref="axisRef" class="energy-axis" />

    <!-- Spectral anomaly panel -->
    <div v-if="specAnomalies.length" class="spec-anomaly-panel">
      <div class="spec-anomaly-header">
        <span class="spec-anomaly-title">SPECTRAL PEAKS</span>
        <span class="spec-anomaly-count">{{ specAnomalies.length }} detected</span>
        <button class="tool-btn" @click="specAnomalies = []">Clear</button>
      </div>
      <div class="spec-anomaly-list">
        <div v-for="a in specAnomaliesSorted" :key="a.id" class="spec-anomaly-row">
          <span class="sa-energy">{{ a.energyKeV.toFixed(1) }} keV</span>
          <span class="sa-sigma">{{ a.excessSigma.toFixed(1) }}σ</span>
          <span class="sa-age">{{ specAgeLabel(a) }}</span>
          <button
            class="save-gamma-btn small"
            @click="saveGamma(a.energyKeV)"
            :disabled="gammaSaving || gammaSaved"
          >{{ gammaSaved ? 'Saved ✓' : 'Save' }}</button>
        </div>
      </div>
      <div v-if="gammaSaveMsg" class="save-result" :class="{ error: gammaSaveMsgIsError }">
        {{ gammaSaveMsg }}
      </div>
    </div>

    <!-- Waterfall — newest row scrolls in at top -->
    <div class="waterfall-wrap">
      <canvas ref="waterfallRef" class="waterfall" />
      <div class="wf-overlay">
        <span>γ waterfall</span>
        <span v-if="specAnomalies.length" class="alert-badge">⚡ {{ specAnomalies.length }}</span>
        <span>{{ historyDisplay }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from "vue";
import { useRadiacode } from "../composables/useRadiacode";
import { useWebSocket } from "../composables/useWebSocket";
import type { SaveGammaCommand } from "../types/protocol";

const W      = 512;
const SPEC_H = 120;
const AXIS_H = 20;

const DPR = typeof window !== "undefined" ? (window.devicePixelRatio || 1) : 1;

const spectrumRef  = ref<HTMLCanvasElement | null>(null);
const axisRef      = ref<HTMLCanvasElement | null>(null);
const waterfallRef = ref<HTMLCanvasElement | null>(null);

const { dose, spectrum } = useRadiacode();
const ws = useWebSocket("ws://localhost:8765");

// ── Constants ──────────────────────────────────────────────────────────────────

const MIN_GAMMA_FRAMES = 30;
const MIN_SPEC_FRAMES  = 40;
const GAMMA_ALPHA      = 0.05;
const SPEC_ALPHA       = 0.03;   // slower decay — spectrum changes less rapidly
const GAMMA_SAVE_INTERVAL = 60;
const SPEC_SAVE_INTERVAL  = 60;
const SPEC_ANOMALY_DECAY_MS   = 60_000;
const SPEC_ANOMALY_MERGE_FRAC = 0.005;

// ── Dose-rate EMA ─────────────────────────────────────────────────────────────

let avgDoseRate   = 0;
let avgCountRate  = 0;
let gammaFrameCount = 0;
let gammaSavedAt  = 0;

const doseThreshold    = ref(0.5);
const gammaAnomalyActive = ref(false);
const gammaExcess      = ref(0);
const gammaSaving      = ref(false);
const gammaSaved       = ref(false);
const gammaSaveMsg     = ref("");
const gammaSaveMsgIsError = ref(false);
let   gammaSaveMsgTimer: ReturnType<typeof setTimeout> | null = null;

// ── Spectrum EMA ──────────────────────────────────────────────────────────────

let avgCounts: Float32Array | null = null;
let specFrameCount = 0;
let specSavedAt    = 0;
// Calibration coefficients from last spectrum frame
let calA0 = 0, calA1 = 1, calA2 = 0;

const specSigmaThreshold = ref(5);

// ── Spectral anomalies ─────────────────────────────────────────────────────────

interface SpecAnomaly {
  id: number;
  channelFrac: number;
  energyKeV: number;
  excessSigma: number;
  firstSeen: number;
  lastSeen: number;
}

let specAnomalyIdCounter = 0;
const specAnomalies = ref<SpecAnomaly[]>([]);
const specAnomaliesSorted = computed(() =>
  [...specAnomalies.value].sort((a, b) => b.excessSigma - a.excessSigma)
);

// Waterfall row counter for history label
let rowCount = 0;

// ── Computed labels ────────────────────────────────────────────────────────────

const doseRateDisplay = computed(() =>
  dose.value ? dose.value.dose_rate_usvh.toFixed(3) : "---"
);
const avgDoseRateDisplay = computed(() =>
  gammaFrameCount >= MIN_GAMMA_FRAMES ? avgDoseRate.toFixed(3) : "---"
);
const doseClass = computed(() => {
  if (!dose.value) return "inactive";
  if (gammaAnomalyActive.value) return "alert";
  return "normal";
});
const cpsDisplay = computed(() =>
  dose.value ? dose.value.count_rate.toFixed(1) : "---"
);
const totalDisplay = computed(() => {
  if (!spectrum.value?.counts.length) return "---";
  return spectrum.value.counts.reduce((s, c) => s + c, 0).toString();
});
const historyDisplay = computed(() => {
  const secs = rowCount;
  if (secs < 60) return `${secs}s`;
  return `${Math.floor(secs / 60)}m ${secs % 60}s`;
});
const gammaBaselineAgeLabel = computed(() => {
  if (!gammaSavedAt) return "";
  const secs = Math.floor((Date.now() - gammaSavedAt) / 1000);
  if (secs < 60) return `${secs}s old`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m old`;
  return `${Math.floor(secs / 3600)}h old`;
});
const specBaselineAgeLabel = computed(() => {
  if (!specSavedAt) return "";
  const secs = Math.floor((Date.now() - specSavedAt) / 1000);
  if (secs < 60) return `${secs}s old`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m old`;
  return `${Math.floor(secs / 3600)}h old`;
});

function specAgeLabel(a: SpecAnomaly): string {
  const sec = (Date.now() - a.lastSeen) / 1000;
  if (sec < 2) return "now";
  if (sec < 60) return `${sec.toFixed(0)}s`;
  return `${(sec / 60).toFixed(0)}m`;
}

// ── Dose baseline persistence ─────────────────────────────────────────────────

const DOSE_BASELINE_KEY = "gamma_dose_baseline_v1";

function saveDoseBaseline() {
  try {
    localStorage.setItem(DOSE_BASELINE_KEY, JSON.stringify({
      avgDoseRate, avgCountRate, frameCount: gammaFrameCount, savedAt: Date.now(),
    }));
    gammaSavedAt = Date.now();
  } catch { /* full */ }
}

function loadDoseBaseline(): boolean {
  const raw = localStorage.getItem(DOSE_BASELINE_KEY);
  if (!raw) return false;
  try {
    const d = JSON.parse(raw);
    avgDoseRate = d.avgDoseRate;
    avgCountRate = d.avgCountRate;
    gammaFrameCount = d.frameCount;
    gammaSavedAt = d.savedAt;
    return true;
  } catch { return false; }
}

function recalibrateGamma() {
  localStorage.removeItem(DOSE_BASELINE_KEY);
  avgDoseRate = 0; avgCountRate = 0; gammaFrameCount = 0; gammaSavedAt = 0;
  gammaAnomalyActive.value = false;
}

// ── Spectrum baseline persistence ─────────────────────────────────────────────

function specBaselineKey(channels: number) {
  return `gamma_spec_baseline_v1_${channels}`;
}

function saveSpecBaseline(channels: number) {
  if (!avgCounts) return;
  const bytes = new Uint8Array(avgCounts.buffer);
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  try {
    localStorage.setItem(specBaselineKey(channels), JSON.stringify({
      b64: btoa(bin), frameCount: specFrameCount, savedAt: Date.now(),
    }));
    specSavedAt = Date.now();
  } catch { /* full */ }
}

function loadSpecBaseline(channels: number): boolean {
  const raw = localStorage.getItem(specBaselineKey(channels));
  if (!raw) return false;
  try {
    const { b64, frameCount, savedAt } = JSON.parse(raw);
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    avgCounts = new Float32Array(bytes.buffer);
    specFrameCount = frameCount;
    specSavedAt = savedAt;
    return true;
  } catch { return false; }
}

function recalibrateSpectrum() {
  if (avgCounts) localStorage.removeItem(specBaselineKey(avgCounts.length));
  avgCounts = null; specFrameCount = 0; specSavedAt = 0;
  specAnomalies.value = [];
}

// ── Dose EMA + anomaly detection ──────────────────────────────────────────────

function updateDoseBaseline(doseRate: number, countRate: number) {
  if (gammaFrameCount === 0) {
    if (!loadDoseBaseline()) {
      avgDoseRate = doseRate; avgCountRate = countRate; gammaFrameCount = 1;
    }
    return;
  }
  avgDoseRate  = GAMMA_ALPHA * doseRate  + (1 - GAMMA_ALPHA) * avgDoseRate;
  avgCountRate = GAMMA_ALPHA * countRate + (1 - GAMMA_ALPHA) * avgCountRate;
  gammaFrameCount++;
  if (gammaFrameCount % GAMMA_SAVE_INTERVAL === 0) saveDoseBaseline();

  if (gammaFrameCount >= MIN_GAMMA_FRAMES) {
    const excess = doseRate - avgDoseRate;
    if (excess > doseThreshold.value) {
      gammaAnomalyActive.value = true;
      gammaExcess.value = excess;
      gammaSaved.value = false;
    } else {
      gammaAnomalyActive.value = false;
    }
  }
}

// ── Spectrum EMA + Poisson anomaly detection ──────────────────────────────────

function updateSpecBaseline(counts: readonly number[]) {
  if (!avgCounts || avgCounts.length !== counts.length) {
    if (loadSpecBaseline(counts.length)) return;
    avgCounts = new Float32Array(counts as number[]);
    specFrameCount = 1;
    specAnomalies.value = [];
    return;
  }
  const a = SPEC_ALPHA;
  for (let i = 0; i < counts.length; i++) {
    avgCounts[i] = a * counts[i] + (1 - a) * avgCounts[i];
  }
  specFrameCount++;
  if (specFrameCount % SPEC_SAVE_INTERVAL === 0) saveSpecBaseline(counts.length);
}

function detectSpecAnomalies(counts: readonly number[]) {
  if (!avgCounts || specFrameCount < MIN_SPEC_FRAMES) return;
  const len = counts.length;
  const sigmaThresh = specSigmaThreshold.value;
  const now = Date.now();
  const mergeFrac = SPEC_ANOMALY_MERGE_FRAC;

  const newDets: Array<{ channelFrac: number; energyKeV: number; excessSigma: number }> = [];
  let i = 0;
  while (i < len) {
    const avg = avgCounts[i];
    const sigma = Math.sqrt(Math.max(1, avg));
    if (counts[i] - avg > sigmaThresh * sigma) {
      let j = i, peakIdx = i;
      while (j < len) {
        const s = Math.sqrt(Math.max(1, avgCounts[j]));
        if (counts[j] - avgCounts[j] < (sigmaThresh / 2) * s) break;
        if (counts[j] - avgCounts[j] > counts[peakIdx] - avgCounts[peakIdx]) peakIdx = j;
        j++;
      }
      const frac = peakIdx / len;
      const keV = calA0 + calA1 * peakIdx + calA2 * peakIdx * peakIdx;
      const pSigma = (counts[peakIdx] - avgCounts[peakIdx]) /
        Math.sqrt(Math.max(1, avgCounts[peakIdx]));
      newDets.push({ channelFrac: frac, energyKeV: keV, excessSigma: pSigma });
      i = j + Math.max(1, Math.floor(len * mergeFrac));
    } else {
      i++;
    }
  }

  const existing = specAnomalies.value.slice();
  for (const det of newDets) {
    let matched = false;
    for (const ex of existing) {
      if (Math.abs(det.channelFrac - ex.channelFrac) < mergeFrac * 4) {
        ex.lastSeen = now;
        ex.excessSigma = Math.max(ex.excessSigma * 0.8 + det.excessSigma * 0.2, det.excessSigma);
        ex.energyKeV = det.energyKeV;
        matched = true;
        break;
      }
    }
    if (!matched) {
      existing.push({
        id: ++specAnomalyIdCounter,
        channelFrac: det.channelFrac,
        energyKeV: det.energyKeV,
        excessSigma: det.excessSigma,
        firstSeen: now,
        lastSeen: now,
      });
    }
  }
  specAnomalies.value = existing.filter(a => now - a.lastSeen < SPEC_ANOMALY_DECAY_MS);
}

// ── Save gamma buffer ─────────────────────────────────────────────────────────

function saveGamma(energyKeV?: number) {
  if (gammaSaving.value) return;
  gammaSaving.value = true;
  const label = energyKeV ? `${energyKeV.toFixed(0)}keV` : "gamma_anomaly";
  const cmd: SaveGammaCommand = { type: "save_gamma", label };
  ws.send(cmd);
}

ws.onMessage((raw) => {
  const msg = raw as { type: string };
  if (msg.type !== "gamma_saved") return;
  gammaSaving.value = false;
  const m = msg as { filename?: string; n_frames?: number; duration_s?: number; error?: string };
  if (gammaSaveMsgTimer) clearTimeout(gammaSaveMsgTimer);
  if (m.error) {
    gammaSaveMsg.value = `Error: ${m.error}`;
    gammaSaveMsgIsError.value = true;
  } else {
    gammaSaved.value = true;
    gammaSaveMsg.value = `Saved ${m.n_frames ?? 0} frames (${(m.duration_s ?? 0).toFixed(0)}s) → ${m.filename ?? ""}`;
    gammaSaveMsgIsError.value = false;
  }
  gammaSaveMsgTimer = setTimeout(() => { gammaSaveMsg.value = ""; }, 8000);
});

// ── Helpers ───────────────────────────────────────────────────────────────────

function niceStep(range: number, maxTicks = 6): number {
  const raw = range / maxTicks;
  if (raw <= 0) return 100;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  return (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
}

function getHiDpiCtx(canvas: HTMLCanvasElement): CanvasRenderingContext2D {
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  return ctx;
}

// count → row-normalised color (for waterfall heatmap)
function countToRgb(t: number): [number, number, number] {
  if (t <= 0) return [0, 0, 0];
  const clamped = Math.min(1, t);
  const hue = 260 - clamped * 200;
  const h = hue / 60;
  const c = clamped;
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

// log-normalised count → Y position in chart of height h
function countToY(count: number, logRefMax: number, h: number): number {
  if (count <= 0 || logRefMax <= 0) return h;
  return h - Math.min(1, Math.log1p(count) / logRefMax) * h;
}

// ── Spectrum baseline chart ───────────────────────────────────────────────────

function drawSpectrumChart(counts: readonly number[]) {
  const canvas = spectrumRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  ctx.fillStyle = "#080808";
  ctx.fillRect(0, 0, W, SPEC_H);
  if (!counts.length) return;

  const nCh = counts.length;

  // Y scale: use EMA max with 3× headroom if available; otherwise raw max.
  const ref = avgCounts
    ? Math.max(...avgCounts) * 6
    : Math.max(...counts) * 1.5;
  const logRef = Math.log1p(Math.max(ref, 1));

  // Faint current spectrum as filled bars
  const bw = W / nCh;
  for (let i = 0; i < nCh; i++) {
    if (counts[i] === 0) continue;
    const t = Math.min(1, Math.log1p(counts[i]) / logRef);
    const barH = Math.max(1, t * SPEC_H);
    // Colour by t using the heatmap palette (same as waterfall)
    const [r, g, b] = countToRgb(t * 0.6); // faint version
    ctx.fillStyle = `rgba(${r},${g},${b},0.35)`;
    ctx.fillRect(i * bw, SPEC_H - barH, Math.max(bw, 1), barH);
  }

  if (avgCounts && avgCounts.length === nCh) {
    // Amber EMA baseline line
    ctx.beginPath();
    for (let x = 0; x < W; x++) {
      const ch = Math.min(nCh - 1, Math.floor((x / W) * nCh));
      const y = countToY(avgCounts[ch], logRef, SPEC_H);
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#ffaa00";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Dashed red threshold line: avg + N * sqrt(avg) per channel
    const sigma = specSigmaThreshold.value;
    ctx.beginPath();
    for (let x = 0; x < W; x++) {
      const ch = Math.min(nCh - 1, Math.floor((x / W) * nCh));
      const thresh = avgCounts[ch] + sigma * Math.sqrt(Math.max(1, avgCounts[ch]));
      const y = countToY(thresh, logRef, SPEC_H);
      if (x === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "rgba(255,60,0,0.45)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.stroke();
    ctx.setLineDash([]);

    // Anomaly markers: vertical cyan lines at detected peaks
    for (const a of specAnomalies.value) {
      const x = Math.round(a.channelFrac * W) + 0.5;
      ctx.strokeStyle = "rgba(0,220,180,0.8)";
      ctx.lineWidth = 1.5;
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(x, 0); ctx.lineTo(x, SPEC_H);
      ctx.stroke();
      // keV label
      ctx.fillStyle = "#00dcb4";
      ctx.font = "9px monospace";
      ctx.textAlign = x > W * 0.8 ? "right" : "left";
      ctx.textBaseline = "top";
      ctx.fillText(`${a.energyKeV.toFixed(0)}`, x + (x > W * 0.8 ? -3 : 3), 3);
    }
  }

  // Labels
  ctx.fillStyle = "#8a8a8a";
  ctx.font = "9px monospace";
  ctx.textBaseline = "top";
  ctx.textAlign = "right";
  ctx.fillText("cts (log)", W - 3, 3);
  if (specFrameCount < MIN_SPEC_FRAMES && specFrameCount > 0) {
    ctx.textAlign = "left";
    ctx.fillText(`calibrating… ${specFrameCount}/${MIN_SPEC_FRAMES}`, 3, 3);
  }
}

// ── Energy axis ───────────────────────────────────────────────────────────────

function drawAxis(channels: number, a0: number, a1: number, a2: number) {
  const canvas = axisRef.value;
  if (!canvas) return;
  const ctx = getHiDpiCtx(canvas);
  ctx.fillStyle = "#0d0d0d";
  ctx.fillRect(0, 0, W, AXIS_H);
  if (!channels || !a1) return;

  const maxKeV = a0 + a1 * (channels - 1) + a2 * (channels - 1) ** 2;
  const stepKeV = niceStep(maxKeV);
  ctx.font = "9px monospace";
  ctx.textBaseline = "top";
  ctx.strokeStyle = "#2a2a2a";
  ctx.lineWidth = 1;

  for (let kev = stepKeV; kev < maxKeV; kev += stepKeV) {
    const frac = (kev - a0) / (a1 * (channels - 1));
    if (frac < 0.02 || frac > 0.98) continue;
    const x = frac * W;
    ctx.beginPath();
    ctx.moveTo(Math.round(x) + 0.5, 0);
    ctx.lineTo(Math.round(x) + 0.5, 5);
    ctx.stroke();
    ctx.textAlign = "center";
    ctx.fillStyle = "#9a9a9a";
    ctx.fillText(`${Math.round(kev)}`, x, 7);
  }
  ctx.textAlign = "right";
  ctx.fillStyle = "#8a8a8a";
  ctx.fillText("keV", W - 2, 7);
}

// ── Waterfall ─────────────────────────────────────────────────────────────────

let wfCtx: CanvasRenderingContext2D | null = null;
let wfImageData: ImageData | null = null;
let wfBufW = 0;
let wfBufH = 0;
let wfRo: ResizeObserver | null = null;

function resizeWaterfall() {
  const el = waterfallRef.value;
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

onMounted(() => {
  const sp = spectrumRef.value;
  if (sp) {
    sp.width = W * DPR; sp.height = SPEC_H * DPR;
    sp.style.height = SPEC_H + "px";
  }
  const ax = axisRef.value;
  if (ax) {
    ax.width = W * DPR; ax.height = AXIS_H * DPR;
    ax.style.height = AXIS_H + "px";
  }

  resizeWaterfall();
  wfRo = new ResizeObserver(resizeWaterfall);
  if (waterfallRef.value) wfRo.observe(waterfallRef.value);
});

onUnmounted(() => {
  wfRo?.disconnect();
});

function pushWaterfallRow(counts: readonly number[]) {
  if (!wfCtx || !wfImageData || wfBufW === 0 || wfBufH === 0) return;
  const data = wfImageData.data;
  const nCh  = counts.length;

  let rowMax = 0;
  for (let i = 0; i < nCh; i++) if (counts[i] > rowMax) rowMax = counts[i];
  const logMax = rowMax > 0 ? Math.log1p(rowMax) : 1;

  data.copyWithin(wfBufW * 4, 0, wfBufW * (wfBufH - 1) * 4);
  for (let x = 0; x < wfBufW; x++) {
    const ch = Math.min(nCh - 1, Math.floor((x / wfBufW) * nCh));
    const t  = rowMax > 0 ? Math.log1p(counts[ch]) / logMax : 0;
    const [r, g, b] = countToRgb(t);
    const idx = x * 4;
    data[idx] = r; data[idx + 1] = g; data[idx + 2] = b;
  }
  wfCtx.putImageData(wfImageData, 0, 0);

  if (specAnomalies.value.length) {
    wfCtx.save();
    for (const a of specAnomalies.value) {
      const x = Math.round(a.channelFrac * wfBufW) + 0.5;
      wfCtx.strokeStyle = "rgba(0,220,180,0.5)";
      wfCtx.lineWidth = 1;
      wfCtx.setLineDash([3, 4]);
      wfCtx.beginPath();
      wfCtx.moveTo(x, 0); wfCtx.lineTo(x, wfBufH);
      wfCtx.stroke();
    }
    wfCtx.restore();
  }

  rowCount++;
}

// ── React to incoming data ─────────────────────────────────────────────────────

watch(dose, (d) => {
  if (!d) return;
  updateDoseBaseline(d.dose_rate_usvh, d.count_rate);
});

watch(spectrum, (s) => {
  if (!s || !s.counts.length) return;
  calA0 = s.a0 ?? 0;
  calA1 = s.a1 ?? 1;
  calA2 = s.a2 ?? 0;
  updateSpecBaseline(s.counts);
  detectSpecAnomalies(s.counts);
  drawSpectrumChart(s.counts);
  drawAxis(s.channels, calA0, calA1, calA2);
  pushWaterfallRow(s.counts);
});

// Redraw spectrum chart when anomalies change (to update markers)
watch(specAnomalies, () => {
  const s = spectrum.value;
  if (s?.counts.length) drawSpectrumChart(s.counts);
}, { deep: true });
</script>

<style scoped>
.gamma-panel {
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  box-shadow: var(--shadow-panel);
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.dose-display {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 10px 12px 6px;
  font-family: var(--font-mono);
  flex-shrink: 0;
}
.label { color: var(--text-muted); font-size: var(--font-size-sm); text-transform: uppercase; letter-spacing: var(--letter-spaced-md); }
.value { font-size: var(--font-size-readout-lg); font-weight: bold; line-height: 1; }
.value.inactive { color: var(--text-dim); }
.value.normal   { color: var(--accent-green); }
.value.alert    { color: var(--accent-red); animation: pulse 0.6s infinite alternate; }
.unit  { color: var(--text-secondary); font-size: var(--font-size-md); }
.total { color: var(--text-dim); font-size: var(--font-size-sm); margin-left: auto; }

/* ── Dose status bar ──────────────────────────────────────────────────────── */

.gamma-status-bar {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 12px;
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  background: var(--surface-0);
  border-top: 1px solid var(--border-subtle);
  flex-shrink: 0;
}
.gamma-status-bar.anomaly {
  background: #1a0000;
  border-top-color: #ff4444;
  animation: pulse-border 0.8s infinite alternate;
}
.anomaly-flash  { color: #ff4444; font-weight: bold; letter-spacing: var(--letter-spaced-lg); }
.anomaly-excess { color: #ff8888; flex: 1; }
.baseline-info  { color: var(--text-dim); }
.threshold-sep  { color: var(--text-faint); }
.threshold-info { color: #68a068; }
.baseline-age   { color: var(--text-faint); }

.gamma-calibrating {
  padding: 3px 10px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: var(--text-dim);
  background: #0a0a0a;
  border-top: 1px solid #1a1a1a;
  flex-shrink: 0;
}

/* ── Chart toolbar ────────────────────────────────────────────────────────── */

.chart-bar {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  background: var(--surface-0);
  border-top: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  flex-shrink: 0;
}
.chart-label {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: var(--text-dim);
}
.calibrating-label {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: var(--text-dim);
}
.baseline-age-label {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: #68a068;
}

/* ── Shared inputs / buttons ──────────────────────────────────────────────── */

.gamma-threshold-input {
  width: 48px;
  background: #050808;
  border: 1px solid var(--border-default);
  color: var(--text-default);
  padding: 1px 4px;
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  border-radius: var(--radius-sm);
  -moz-appearance: textfield;
  text-align: center;
}
.gamma-threshold-input::-webkit-inner-spin-button,
.gamma-threshold-input::-webkit-outer-spin-button { opacity: 0.4; }
.gamma-threshold-input:focus { outline: none; border-color: var(--border-strong); }

.recalibrate-btn {
  padding: 3px 8px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  background: transparent;
  color: var(--text-dim);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  cursor: pointer;
}
.recalibrate-btn:hover { color: var(--text-secondary); border-color: var(--border-strong); }
.chart-recal { margin-left: auto; }

.save-gamma-btn {
  padding: 1px 10px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  background: #1a0000;
  color: #ff6666;
  border: 1px solid #662222;
  border-radius: 2px;
  cursor: pointer;
}
.save-gamma-btn:hover:not(:disabled) { border-color: #ff6666; }
.save-gamma-btn:disabled { color: var(--text-muted); border-color: #333; cursor: default; }
.save-gamma-btn.small { padding: 0 7px; font-size: var(--font-size-xxs); }

.tool-btn {
  padding: 3px 8px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  background: var(--surface-1);
  color: var(--text-muted);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-sm);
  cursor: pointer;
}
.tool-btn:hover { color: var(--text-default); background: var(--surface-2); }

/* ── Spectrum chart canvas ────────────────────────────────────────────────── */

.spectrum-chart {
  display: block;
  width: 100%;
  height: 120px;
  flex-shrink: 0;
  border-top: 1px solid #1a1a1a;
}

.energy-axis {
  display: block;
  width: 100%;
  height: 20px;
  flex-shrink: 0;
}

/* ── Spectral anomaly panel ───────────────────────────────────────────────── */

.spec-anomaly-panel {
  flex-shrink: 0;
  background: #060e0c;
  border-top: 1px solid #00dcb4;
  max-height: 120px;
  overflow-y: auto;
}

.spec-anomaly-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 3px 10px;
  border-bottom: 1px solid #0d1f1a;
  position: sticky;
  top: 0;
  background: #060e0c;
}

.spec-anomaly-title {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  font-weight: bold;
  color: #00dcb4;
  letter-spacing: var(--letter-spaced-lg);
  flex: 1;
}

.spec-anomaly-count {
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: #2a5a4a;
}

.spec-anomaly-list { padding: 1px 0; }

.spec-anomaly-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 2px 10px;
  border-bottom: 1px solid #0d1212;
  font-family: var(--font-mono);
}
.spec-anomaly-row:hover { background: #0a1510; }

.sa-energy { font-size: var(--font-size-md); color: #00dcb4; min-width: 80px; }
.sa-sigma  { font-size: var(--font-size-sm); color: #ffaa00; min-width: 55px; }
.sa-age    { font-size: var(--font-size-xs); color: var(--text-dim); flex: 1; }

.save-result {
  padding: 2px 10px;
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  color: #00dcb4;
  border-top: 1px solid #0d1a1a;
}
.save-result.error { color: #cc4444; }

/* ── Waterfall ────────────────────────────────────────────────────────────── */

.waterfall-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border-top: 1px solid #1a1a1a;
}
.waterfall {
  position: absolute;
  top: 0; left: 0;
  width: 100%;
  height: 100%;
  display: block;
  image-rendering: pixelated;
  image-rendering: crisp-edges;
}
.wf-overlay {
  position: absolute;
  top: 4px;
  right: 6px;
  display: flex;
  gap: 10px;
  color: var(--overlay-text-muted);
  font-size: var(--font-size-xs);
  font-family: var(--font-mono);
  pointer-events: none;
}
.alert-badge { color: #00dcb4; font-weight: bold; }

@keyframes pulse {
  from { opacity: 1; }
  to   { opacity: 0.4; }
}
@keyframes pulse-border {
  from { border-top-color: #ff4444; }
  to   { border-top-color: #661111; }
}
</style>

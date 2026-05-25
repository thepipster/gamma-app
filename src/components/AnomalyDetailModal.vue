<template>
  <div class="modal-overlay" @click.self="$emit('close')">
    <div class="modal">
      <!-- Header -->
      <div class="modal-header">
        <div class="header-left">
          <span class="alert-icon">▲</span>
          <span class="event-type">{{ fmtType(event.trigger_type) }}</span>
          <span class="event-time">{{ fmtDate(event.ts) }}</span>
        </div>
        <button class="close-btn" @click="$emit('close')">✕</button>
      </div>

      <!-- Summary row -->
      <div class="summary-row">
        <div class="summary-stat">
          <span class="stat-label">Source</span>
          <span class="stat-val">{{ event.trigger_source }}</span>
        </div>
        <div class="summary-stat">
          <span class="stat-label">Peak</span>
          <span class="stat-val highlight">{{ fmtValue(event.trigger_type, event.trigger_value) }}</span>
        </div>
        <div class="summary-stat">
          <span class="stat-label">Baseline</span>
          <span class="stat-val">{{ fmtValue(event.trigger_type, event.trigger_baseline) }}</span>
        </div>
        <div class="summary-stat">
          <span class="stat-label">Sigma</span>
          <span class="stat-val highlight">{{ event.trigger_sigma.toFixed(1) }}σ</span>
        </div>
      </div>

      <!-- Modalities badges -->
      <div class="modalities-row">
        <span class="modalities-label">Active anomalies:</span>
        <span
          v-for="m in event.triggered_modalities"
          :key="m"
          class="modality-badge"
          :class="modalityClass(m)"
        >{{ fmtModality(m) }}</span>
        <span v-if="!event.triggered_modalities.length" class="modality-single">
          single sensor
        </span>
      </div>

      <!-- Sensor charts -->
      <div class="charts-scroll">

        <!-- Local Gamma -->
        <template v-if="event.sensors['gamma_local']?.length">
          <div class="chart-section">
            <div class="chart-title">Local Gamma · dose rate</div>
            <canvas ref="canvasGamma" class="sensor-canvas" />
          </div>
        </template>

        <!-- Local RF -->
        <template v-if="event.sensors['rf_local']?.length">
          <div class="chart-section">
            <div class="chart-title">Local RF · peak power</div>
            <canvas ref="canvasRf" class="sensor-canvas" />
          </div>
        </template>

        <!-- Pi sensors -->
        <template v-for="(_, key) in piSensors" :key="key">
          <div class="chart-section pi-section">
            <div class="chart-title">{{ fmtPiKey(key) }}</div>
            <div class="pi-charts">
              <div v-if="hasPiGamma(key)" class="pi-chart-wrap">
                <div class="pi-chart-label">Gamma (cps)</div>
                <canvas :ref="(el) => setPiCanvas(key, 'gamma', el)" class="sensor-canvas-sm" />
              </div>
              <div v-if="hasPiPressure(key)" class="pi-chart-wrap">
                <div class="pi-chart-label">Pressure (kPa)</div>
                <canvas :ref="(el) => setPiCanvas(key, 'pressure', el)" class="sensor-canvas-sm" />
              </div>
              <div v-if="hasPiMagnetic(key)" class="pi-chart-wrap">
                <div class="pi-chart-label">Magnetic (µT)</div>
                <canvas :ref="(el) => setPiCanvas(key, 'magnetic', el)" class="sensor-canvas-sm" />
              </div>
            </div>
          </div>
        </template>

      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, nextTick } from "vue";
import type { AnomalyDetailMessage, AnomalyDetailSensorEntry } from "../types/protocol";

const props = defineProps<{ event: AnomalyDetailMessage }>();
defineEmits<{ close: [] }>();

// Canvas refs
const canvasGamma = ref<HTMLCanvasElement | null>(null);
const canvasRf    = ref<HTMLCanvasElement | null>(null);
const piCanvases  = ref<Map<string, HTMLCanvasElement>>(new Map());

function setPiCanvas(key: string, sub: string, el: unknown) {
  if (el instanceof HTMLCanvasElement) {
    piCanvases.value.set(`${key}:${sub}`, el);
  }
}

const piSensors = computed(() => {
  const out: Record<string, true> = {};
  for (const k of Object.keys(props.event.sensors)) {
    if (k.startsWith("pi_")) out[k] = true;
  }
  return out;
});

function piData(key: string): AnomalyDetailSensorEntry[] {
  return props.event.sensors[key] ?? [];
}

function hasPiGamma(key: string)    { return piData(key).some(r => r.count_rate_cps != null && r.count_rate_cps! > 0); }
function hasPiPressure(key: string) { return piData(key).some(r => r.pressure != null); }
function hasPiMagnetic(key: string) { return piData(key).some(r => r.mag_x != null); }

// ── Chart drawing ─────────────────────────────────────────────────────────────

interface ChartPoint { ts: number; value: number }

function drawChart(
  canvas: HTMLCanvasElement,
  points: ChartPoint[],
  color: string,
  baseline?: number,
) {
  if (!points.length) return;
  const W = canvas.width  = canvas.offsetWidth;
  const H = canvas.height = canvas.offsetHeight || 80;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  ctx.clearRect(0, 0, W, H);

  const PAD = { top: 8, right: 8, bottom: 18, left: 48 };
  const pw = W - PAD.left - PAD.right;
  const ph = H - PAD.top - PAD.bottom;

  const minTs = points[0].ts;
  const maxTs = points[points.length - 1].ts;
  const tsRange = maxTs - minTs || 1;

  const vals = points.map(p => p.value);
  let minV = Math.min(...vals);
  let maxV = Math.max(...vals);
  if (baseline !== undefined) {
    minV = Math.min(minV, baseline);
    maxV = Math.max(maxV, baseline);
  }
  const pad = (maxV - minV) * 0.12 || 1;
  minV -= pad; maxV += pad;
  const vRange = maxV - minV;

  function tx(t: number) { return PAD.left + ((t - minTs) / tsRange) * pw; }
  function ty(v: number) { return PAD.top + (1 - (v - minV) / vRange) * ph; }

  // Background
  ctx.fillStyle = "#0a0f0a";
  ctx.fillRect(0, 0, W, H);

  // Grid lines
  ctx.strokeStyle = "rgba(255,255,255,0.06)";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = PAD.top + (ph / 4) * i;
    ctx.beginPath(); ctx.moveTo(PAD.left, y); ctx.lineTo(PAD.left + pw, y); ctx.stroke();
  }

  // Baseline
  if (baseline !== undefined) {
    const by = ty(baseline);
    ctx.strokeStyle = "rgba(255,200,50,0.5)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.moveTo(PAD.left, by); ctx.lineTo(PAD.left + pw, by); ctx.stroke();
    ctx.setLineDash([]);
  }

  // Data line
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  points.forEach((p, i) => {
    const x = tx(p.ts), y = ty(p.value);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();

  // Fill under line
  ctx.fillStyle = color.replace(")", ", 0.15)").replace("rgb(", "rgba(").replace("#", "").replace(/^([0-9a-f]{6})$/i, "rgba(0,200,100,0.15)");
  ctx.globalAlpha = 0.15;
  ctx.beginPath();
  points.forEach((p, i) => {
    const x = tx(p.ts), y = ty(p.value);
    if (i === 0) { ctx.moveTo(x, PAD.top + ph); ctx.lineTo(x, y); }
    else ctx.lineTo(x, y);
  });
  ctx.lineTo(tx(points[points.length - 1].ts), PAD.top + ph);
  ctx.closePath();
  ctx.fill();
  ctx.globalAlpha = 1.0;

  // Y-axis labels
  ctx.fillStyle = "rgba(180,200,180,0.6)";
  ctx.font = "9px monospace";
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i++) {
    const v = minV + (vRange / 4) * (4 - i);
    const y = PAD.top + (ph / 4) * i;
    ctx.fillText(v.toFixed(1), PAD.left - 4, y + 3);
  }

  // X-axis labels
  ctx.textAlign = "center";
  const durS = tsRange;
  for (let i = 0; i <= 4; i++) {
    const t = minTs + (tsRange / 4) * i;
    const x = tx(t);
    const label = `-${(durS - (durS / 4) * i).toFixed(0)}s`;
    ctx.fillText(label, x, H - 4);
  }
}

function renderAllCharts() {
  const sensors = props.event.sensors;

  // Gamma
  if (canvasGamma.value && sensors["gamma_local"]?.length) {
    const pts = sensors["gamma_local"].map(r => ({
      ts: r.ts,
      value: r.dose_rate_usvh ?? 0,
    }));
    drawChart(canvasGamma.value, pts, "#00ff88", props.event.trigger_type === "gamma_local" ? props.event.trigger_baseline : undefined);
  }

  // RF
  if (canvasRf.value && sensors["rf_local"]?.length) {
    const pts = sensors["rf_local"].map(r => ({
      ts: r.ts,
      value: r.peak_db ?? 0,
    }));
    drawChart(canvasRf.value, pts, "#4af", props.event.trigger_type === "rf_local" ? props.event.trigger_baseline : undefined);
  }

  // Pi sensors
  for (const key of Object.keys(sensors)) {
    if (!key.startsWith("pi_")) continue;
    const rows = sensors[key];

    const gammaCanvas = piCanvases.value.get(`${key}:gamma`);
    if (gammaCanvas && hasPiGamma(key)) {
      const pts = rows.filter(r => r.count_rate_cps != null).map(r => ({
        ts: r.ts, value: r.count_rate_cps!,
      }));
      const bl = props.event.trigger_type === "gamma_pi" ? props.event.trigger_baseline : undefined;
      drawChart(gammaCanvas, pts, "#00ff88", bl);
    }

    const pressureCanvas = piCanvases.value.get(`${key}:pressure`);
    if (pressureCanvas && hasPiPressure(key)) {
      const pts = rows.filter(r => r.pressure != null).map(r => ({
        ts: r.ts, value: r.pressure!,
      }));
      const bl = props.event.trigger_type === "pressure_pi" ? props.event.trigger_baseline : undefined;
      drawChart(pressureCanvas, pts, "#f0a040", bl);
    }

    const magCanvas = piCanvases.value.get(`${key}:magnetic`);
    if (magCanvas && hasPiMagnetic(key)) {
      const pts = rows.filter(r => r.mag_x != null).map(r => ({
        ts: r.ts,
        value: Math.hypot(r.mag_x ?? 0, r.mag_y ?? 0, r.mag_z ?? 0),
      }));
      const bl = props.event.trigger_type === "magnetic_pi" ? props.event.trigger_baseline : undefined;
      drawChart(magCanvas, pts, "#c080ff", bl);
    }
  }
}

onMounted(async () => {
  await nextTick();
  renderAllCharts();
});

// ── Formatters ────────────────────────────────────────────────────────────────

function fmtType(t: string): string {
  const map: Record<string, string> = {
    gamma_local:  "GAMMA LOCAL",
    rf_local:     "RF LOCAL",
    gamma_pi:     "GAMMA PI",
    pressure_pi:  "PRESSURE PI",
    magnetic_pi:  "MAGNETIC PI",
  };
  return map[t] ?? t.toUpperCase();
}

function fmtDate(ts: number): string {
  return new Date(ts * 1000).toLocaleString();
}

function fmtValue(type: string, v: number): string {
  if (type.startsWith("gamma"))   return `${v.toFixed(1)} cps`;
  if (type === "rf_local")        return `${v.toFixed(1)} dB`;
  if (type.startsWith("pressure")) return `${v.toFixed(3)} kPa`;
  if (type.startsWith("magnetic")) return `${v.toFixed(1)} µT`;
  return v.toFixed(2);
}

function fmtModality(m: string): string {
  return m.replace(/_/g, " ");
}

function fmtPiKey(key: string): string {
  const num = key.replace("pi_", "");
  return `Pi Sensor ${num}`;
}

function modalityClass(m: string): string {
  if (m.startsWith("gamma"))   return "badge-gamma";
  if (m.startsWith("rf"))      return "badge-rf";
  if (m.startsWith("pressure")) return "badge-pressure";
  if (m.startsWith("magnetic")) return "badge-magnetic";
  return "";
}
</script>

<style scoped>
.modal-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.75);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 200;
}

.modal {
  background: var(--surface-0, #0d1410);
  border: 1px solid var(--border-default, #2a3a2a);
  border-radius: 10px;
  width: min(900px, 96vw);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  font-family: var(--font-mono, monospace);
}

.modal-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px 10px;
  border-bottom: 1px solid var(--border-subtle, #1a2a1a);
  flex-shrink: 0;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
}

.alert-icon {
  color: #ff9900;
  font-size: 14px;
}

.event-type {
  color: #ff9900;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.1em;
}

.event-time {
  color: var(--text-secondary, #7a9a7a);
  font-size: 11px;
}

.close-btn {
  background: none;
  border: 1px solid var(--border-default, #2a3a2a);
  color: var(--text-secondary, #7a9a7a);
  padding: 4px 10px;
  border-radius: 4px;
  cursor: pointer;
  font-size: 12px;
}
.close-btn:hover { background: rgba(255,100,100,0.1); color: #ff6060; border-color: #ff6060; }

.summary-row {
  display: flex;
  gap: 24px;
  padding: 10px 18px;
  border-bottom: 1px solid var(--border-subtle, #1a2a1a);
  flex-shrink: 0;
}

.summary-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.stat-label {
  font-size: 9px;
  color: var(--text-dim, #556655);
  text-transform: uppercase;
  letter-spacing: 0.1em;
}

.stat-val {
  font-size: 13px;
  color: var(--text-default, #c0d8c0);
}
.stat-val.highlight { color: #ff9900; font-weight: 700; }

.modalities-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 18px;
  border-bottom: 1px solid var(--border-subtle, #1a2a1a);
  flex-shrink: 0;
  flex-wrap: wrap;
}

.modalities-label {
  font-size: 10px;
  color: var(--text-dim, #556655);
  text-transform: uppercase;
  letter-spacing: 0.08em;
  margin-right: 4px;
}

.modality-badge {
  font-size: 10px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 3px;
  border: 1px solid;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}

.badge-gamma   { color: #00ff88; background: rgba(0,255,136,0.1); border-color: rgba(0,255,136,0.3); }
.badge-rf      { color: #44aaff; background: rgba(68,170,255,0.1); border-color: rgba(68,170,255,0.3); }
.badge-pressure { color: #f0a040; background: rgba(240,160,64,0.1); border-color: rgba(240,160,64,0.3); }
.badge-magnetic { color: #c080ff; background: rgba(192,128,255,0.1); border-color: rgba(192,128,255,0.3); }

.modality-single {
  font-size: 10px;
  color: var(--text-dim, #556655);
  font-style: italic;
}

.charts-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 14px 18px 18px;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.chart-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chart-title {
  font-size: 10px;
  color: var(--text-secondary, #7a9a7a);
  text-transform: uppercase;
  letter-spacing: 0.1em;
}

.sensor-canvas {
  width: 100%;
  height: 90px;
  border-radius: 4px;
  display: block;
}

.pi-section {}

.pi-charts {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}

.pi-chart-wrap {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.pi-chart-label {
  font-size: 9px;
  color: var(--text-dim, #556655);
  text-transform: uppercase;
  letter-spacing: 0.08em;
}

.sensor-canvas-sm {
  width: 100%;
  height: 72px;
  border-radius: 4px;
  display: block;
}
</style>

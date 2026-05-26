<template>
  <div class="sensor-page">
    <section class="page-panel">
      <div class="page-header">
        <div>
          <h2>Environment</h2>
          <span>BME680 · temperature · humidity · pressure · VOC gas</span>
        </div>
        <span>{{ onlineCount }}/{{ bme680Sensors.length || 0 }} online</span>
      </div>

      <div v-if="bme680Sensors.length" class="sensor-grid">
        <article
          v-for="pi in bme680Sensors"
          :key="pi.sensor_id"
          class="sensor-card"
          :class="cardClass(pi.sensor_id)"
        >
          <div class="card-header">
            <span class="dot" :class="{ live: pi.connected }" />
            <span class="name">{{ piName(pi) }}</span>
            <span
              class="badge"
              :class="badgeClass(pi.sensor_id)"
            >
              {{ badgeLabel(pi.sensor_id) }}
            </span>
          </div>

          <!-- Live readouts row -->
          <div class="readout-row">
            <div class="readout-block">
              <span class="readout-label">Temp</span>
              <span class="readout-value temp">
                {{ fmtTemp(envState(pi.sensor_id).latestTemp) }}
              </span>
              <span class="readout-unit">°C</span>
            </div>
            <div class="readout-block">
              <span class="readout-label">Humidity</span>
              <span class="readout-value hum">
                {{ fmtHum(envState(pi.sensor_id).latestHum) }}
              </span>
              <span class="readout-unit">%</span>
            </div>
            <div class="readout-block">
              <span class="readout-label">Pressure</span>
              <span class="readout-value pres">
                {{ fmtKpa(envState(pi.sensor_id).latestKpa) }}
              </span>
              <span class="readout-unit">kPa</span>
            </div>
            <div class="readout-block">
              <span class="readout-label">Gas / VOC</span>
              <span
                class="readout-value gas"
                :class="{ 'anomaly-val': envState(pi.sensor_id).gasAnomaly }"
              >
                {{ fmtGas(envState(pi.sensor_id).latestGas) }}
              </span>
              <span class="readout-unit">kΩ</span>
            </div>
          </div>

          <!-- Charts -->
          <div class="charts-grid">
            <div class="chart-wrap">
              <div class="chart-label">Temperature (°C)</div>
              <svg
                class="chart"
                viewBox="0 0 520 90"
                preserveAspectRatio="none"
              >
                <polyline
                  class="trace temp-trace"
                  :points="envState(pi.sensor_id).tempPoints"
                />
              </svg>
            </div>
            <div class="chart-wrap">
              <div class="chart-label">Humidity (%)</div>
              <svg
                class="chart"
                viewBox="0 0 520 90"
                preserveAspectRatio="none"
              >
                <polyline
                  class="trace hum-trace"
                  :points="envState(pi.sensor_id).humPoints"
                />
              </svg>
            </div>
            <div class="chart-wrap">
              <div class="chart-label">Pressure (kPa)</div>
              <svg
                class="chart"
                viewBox="0 0 520 90"
                preserveAspectRatio="none"
              >
                <line
                  class="zero-line"
                  x1="0"
                  :y1="envState(pi.sensor_id).pressBaselineY"
                  x2="520"
                  :y2="envState(pi.sensor_id).pressBaselineY"
                />
                <polyline
                  class="trace pres-trace"
                  :points="envState(pi.sensor_id).pressPoints"
                />
              </svg>
            </div>
            <div class="chart-wrap">
              <div class="chart-label">Gas resistance (kΩ) — VOC indicator</div>
              <svg
                class="chart"
                viewBox="0 0 520 90"
                preserveAspectRatio="none"
              >
                <polyline
                  class="trace gas-trace"
                  :class="{ 'anomaly-trace': envState(pi.sensor_id).gasAnomaly }"
                  :points="envState(pi.sensor_id).gasPoints"
                />
                <circle
                  v-for="a in envState(pi.sensor_id).gasAnomalyPoints"
                  :key="a.key"
                  class="event"
                  :cx="a.x"
                  :cy="a.y"
                  r="4"
                />
              </svg>
            </div>
          </div>

          <div class="meta-row">
            <span>baseline {{ fmtGas(envState(pi.sensor_id).gasBaseline) }} kΩ</span>
            <span>{{ envState(pi.sensor_id).sampleCount }} samples</span>
            <span>{{ lastSeen(pi.latest?.timestamp) }}</span>
          </div>
        </article>
      </div>

      <div v-else class="empty-state">
        No Pi sensors with BME680 data yet
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";

const MAX_HISTORY = 240;
const CHART_W = 520;
const CHART_H = 90;
const PAD = 8;
const GAS_ANOMALY_RATIO = 0.30;

interface EnvSample {
  ts: number;
  temp: number;
  humidity: number;
  pressure: number;
  gas: number | null;
  pressBaseline: number;
  gasBaseline: number | null;
  gasAnomaly: boolean;
}

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();
const history = reactive(new Map<number, EnvSample[]>());
const lastTs = reactive(new Map<number, number>());

const bme680Sensors = computed(() =>
  sensorList.value.filter(
    (s) => s.sensors.bme680 || history.has(s.sensor_id)
  )
);

const onlineCount = computed(() =>
  bme680Sensors.value.filter((s) => s.connected).length
);

watch(
  sensorList,
  (list) => {
    for (const sensor of list) {
      const frame = sensor.latest;
      if (!frame) continue;
      const ts = frame.timestamp;
      if (!ts || lastTs.get(sensor.sensor_id) === ts) continue;
      // Only record if we have at least temp or humidity (BME680 data)
      if (frame.temp == null && frame.humidity == null) continue;
      lastTs.set(sensor.sensor_id, ts);

      const samples = history.get(sensor.sensor_id) ?? [];
      const temp = Number(frame.temp ?? 0);
      const humidity = Number(frame.humidity ?? 0);
      const pressure = Number(frame.pressure ?? 0);
      const gas =
        frame.gas_resistance != null ? frame.gas_resistance / 1000 : null; // Ω → kΩ

      const prev = samples.length ? samples[samples.length - 1] : undefined;
      const pressBaseline = prev
        ? prev.pressBaseline * 0.97 + pressure * 0.03
        : pressure;
      const gasBaseline =
        gas != null
          ? prev?.gasBaseline != null
            ? prev.gasBaseline * 0.995 + gas * 0.005
            : gas
          : prev?.gasBaseline ?? null;

      const gasAnomaly =
        gas != null &&
        gasBaseline != null &&
        samples.length > 10 &&
        gas < gasBaseline * GAS_ANOMALY_RATIO;

      samples.push({
        ts,
        temp,
        humidity,
        pressure,
        gas,
        pressBaseline,
        gasBaseline,
        gasAnomaly,
      });
      if (samples.length > MAX_HISTORY) samples.shift();
      history.set(sensor.sensor_id, samples);
    }
  },
  { deep: true, immediate: true }
);

function envState(sensorId: number) {
  const samples = history.get(sensorId) ?? [];
  const latest = samples.length ? samples[samples.length - 1] : undefined;

  function polyline(
    getter: (s: EnvSample) => number | null,
    fallback = 0
  ): string {
    if (!samples.length) return "";
    const vals = samples.map((s) => getter(s) ?? fallback);
    const min = Math.min(...vals);
    const max = Math.max(...vals);
    const span = Math.max(0.001, max - min);
    const x = (i: number) =>
      samples.length <= 1
        ? PAD
        : PAD + (i / (samples.length - 1)) * (CHART_W - PAD * 2);
    const y = (v: number) =>
      CHART_H - PAD - ((v - min) / span) * (CHART_H - PAD * 2);
    return samples
      .map((s, i) => `${x(i).toFixed(1)},${y(getter(s) ?? fallback).toFixed(1)}`)
      .join(" ");
  }

  const pressVals = samples.map((s) => s.pressure);
  const pressMin = pressVals.length ? Math.min(...pressVals) : 0;
  const pressMax = pressVals.length ? Math.max(...pressVals) : 1;
  const pressSpan = Math.max(0.001, pressMax - pressMin);
  const pressY = (v: number) =>
    CHART_H - PAD - ((v - pressMin) / pressSpan) * (CHART_H - PAD * 2);
  const pressBaselineY = latest ? pressY(latest.pressBaseline) : CHART_H / 2;

  const gasAnomalyPoints = samples
    .map((s, i) => ({ s, i }))
    .filter(({ s }) => s.gasAnomaly && s.gas != null)
    .map(({ s, i }) => {
      const vals = samples.map((ss) => ss.gas ?? 0);
      const min = Math.min(...vals);
      const max = Math.max(...vals);
      const span = Math.max(0.001, max - min);
      const x =
        samples.length <= 1
          ? PAD
          : PAD + (i / (samples.length - 1)) * (CHART_W - PAD * 2);
      const y = CHART_H - PAD - (((s.gas ?? 0) - min) / span) * (CHART_H - PAD * 2);
      return { key: `${s.ts}`, x, y };
    });

  return {
    sampleCount: samples.length,
    latestTemp: latest?.temp ?? null,
    latestHum: latest?.humidity ?? null,
    latestKpa: latest?.pressure ?? null,
    latestGas: latest?.gas ?? null,
    gasBaseline: latest?.gasBaseline ?? null,
    gasAnomaly: latest?.gasAnomaly ?? false,
    tempPoints: polyline((s) => s.temp),
    humPoints: polyline((s) => s.humidity),
    pressPoints: polyline((s) => s.pressure),
    gasPoints: polyline((s) => s.gas),
    pressBaselineY,
    gasAnomalyPoints,
  };
}

// Number of sensors currently in individual gas-anomaly state.
// Corroboration (≥2) is required before the backend fires an event.
const gasAnomalyCount = computed(() => {
  let n = 0;
  for (const pi of bme680Sensors.value) {
    const samples = history.get(pi.sensor_id) ?? [];
    const latest = samples.length ? samples[samples.length - 1] : undefined;
    if (latest?.gasAnomaly) n++;
  }
  return n;
});

function cardClass(sensorId: number): Record<string, boolean> {
  const { gasAnomaly } = envState(sensorId);
  if (!gasAnomaly) return {};
  return gasAnomalyCount.value >= 2 ? { anomaly: true } : { "anomaly-unconfirmed": true };
}

function badgeClass(sensorId: number): string {
  const { gasAnomaly } = envState(sensorId);
  if (!gasAnomaly) return "ok";
  return gasAnomalyCount.value >= 2 ? "alert" : "warn";
}

function badgeLabel(sensorId: number): string {
  const { gasAnomaly } = envState(sensorId);
  if (!gasAnomaly) return "NOMINAL";
  return gasAnomalyCount.value >= 2 ? "VOC SPIKE" : "VOC ↑";
}

function piName(sensor: { hostname: string }): string {
  return nameForPi(sensor);
}

function fmtTemp(v: number | null): string {
  return v == null ? "---" : v.toFixed(1);
}
function fmtHum(v: number | null): string {
  return v == null ? "---" : v.toFixed(1);
}
function fmtKpa(v: number | null): string {
  return v == null ? "---" : v.toFixed(3);
}
function fmtGas(v: number | null): string {
  return v == null ? "---" : v.toFixed(1);
}
function lastSeen(ts?: number): string {
  return ts ? new Date(ts).toLocaleTimeString() : "waiting";
}
</script>

<style scoped>
.sensor-page {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}

.page-panel {
  height: 100%;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.page-header,
.card-header,
.meta-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-family: var(--font-mono);
}

.page-header {
  color: var(--text-dim);
  font-size: var(--font-size-xs);
}

.page-header h2 {
  color: var(--text-secondary);
  font-size: var(--font-size-xs);
  letter-spacing: var(--letter-spaced-lg);
  text-transform: uppercase;
}

.page-header span {
  display: block;
  margin-top: 2px;
}

.sensor-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  grid-auto-rows: minmax(0, 1fr);
  gap: 10px;
  overflow-y: auto;
}

.sensor-card {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px;
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-panel);
}

.sensor-card.anomaly {
  border-color: rgba(255, 160, 30, 0.6);
}

.card-header {
  flex-shrink: 0;
  font-size: var(--font-size-sm);
}

.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #333;
  flex-shrink: 0;
}

.dot.live {
  background: var(--accent-green);
  box-shadow: 0 0 6px var(--accent-green);
}

.name {
  flex: 1;
  min-width: 0;
  color: var(--text-heading);
  font-weight: 700;
}

.badge {
  padding: 2px 6px;
  border-radius: var(--radius-sm);
  border: 1px solid;
  font-size: var(--font-size-xxs);
  font-weight: 700;
}

.badge.ok {
  color: var(--accent-green);
  border-color: rgba(0, 255, 136, 0.35);
  background: var(--accent-green-soft);
}

/* Single sensor spiking — not yet corroborated */
.badge.warn {
  color: #c8a030;
  border-color: rgba(200, 160, 48, 0.4);
  background: rgba(200, 160, 48, 0.08);
}

/* Corroborated across ≥2 sensors */
.badge.alert {
  color: #ffa020;
  border-color: rgba(255, 160, 30, 0.5);
  background: rgba(255, 160, 30, 0.1);
}

.sensor-card.anomaly-unconfirmed {
  border-color: rgba(200, 160, 48, 0.35);
}

/* Readout row */
.readout-row {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
  flex-shrink: 0;
}

.readout-block {
  display: flex;
  flex-direction: column;
  gap: 1px;
  font-family: var(--font-mono);
}

.readout-label {
  font-size: 8px;
  color: var(--text-dim);
  text-transform: uppercase;
  letter-spacing: 0.08em;
}

.readout-value {
  font-size: var(--font-size-readout-sm, 16px);
  font-weight: 800;
  line-height: 1;
}

.readout-value.temp   { color: #ff8844; }
.readout-value.hum    { color: #44aaff; }
.readout-value.pres   { color: var(--accent-green); }
.readout-value.gas    { color: #cc88ff; }
.readout-value.anomaly-val { color: #ffa020; }

.readout-unit {
  font-size: 9px;
  color: var(--text-secondary);
}

/* Charts */
.charts-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  grid-template-rows: repeat(2, 1fr);
  gap: 6px;
}

.chart-wrap {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-height: 0;
}

.chart-label {
  font-size: 8px;
  color: var(--text-dim);
  text-transform: uppercase;
  letter-spacing: 0.07em;
  font-family: var(--font-mono);
}

.chart {
  flex: 1;
  min-height: 0;
  width: 100%;
  background: #050807;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
}

.trace,
.zero-line {
  fill: none;
  vector-effect: non-scaling-stroke;
}

.temp-trace { stroke: #ff8844; stroke-width: 1.5; }
.hum-trace  { stroke: #44aaff; stroke-width: 1.5; }
.pres-trace { stroke: var(--accent-green); stroke-width: 1.5; }
.gas-trace  { stroke: #cc88ff; stroke-width: 1.5; }
.anomaly-trace { stroke: #ffa020; }

.zero-line {
  stroke: rgba(255, 255, 255, 0.12);
  stroke-width: 1;
  stroke-dasharray: 4 4;
}

.event {
  fill: #ffa020;
  stroke: #ffe0a0;
  stroke-width: 1;
}

.meta-row {
  flex-shrink: 0;
  color: var(--text-dim);
  font-size: var(--font-size-xs);
}

.empty-state {
  flex: 1;
  display: grid;
  place-items: center;
  color: var(--text-faint);
  background: var(--surface-0);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  font-family: var(--font-mono);
}

@media (max-width: 900px) {
  .sensor-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .charts-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>

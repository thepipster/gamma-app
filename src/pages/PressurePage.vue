<template>
  <div class="sensor-page">
    <section class="page-panel">
      <div class="page-header">
        <div>
          <h2>Pressure Sensors</h2>
          <span>barometric trend and deviation monitor</span>
        </div>
        <span>{{ onlinePressureCount }}/{{ pressureSensors.length || 4 }} online</span>
      </div>

      <div v-if="pressureSensors.length" class="sensor-grid">
        <article
          v-for="pi in pressureSensors"
          :key="pi.sensor_id"
          class="sensor-card"
          :class="{ anomaly: pressureState(pi.sensor_id).anomaly }"
        >
          <div class="card-header">
            <span class="dot" :class="{ live: pi.connected }" />
            <span class="name">{{ piName(pi) }}</span>
            <span class="badge" :class="pressureState(pi.sensor_id).anomaly ? 'alert' : 'ok'">
              {{ pressureState(pi.sensor_id).anomaly ? "ANOMALY" : "NOMINAL" }}
            </span>
          </div>

          <div class="readout">
            <span class="value">{{ formatKpa(pi.latest?.pressure) }}</span>
            <span class="unit">kPa</span>
            <span class="delta" :class="{ hot: Math.abs(pressureState(pi.sensor_id).delta) >= PRESSURE_THRESHOLD_KPA }">
              Δ {{ pressureState(pi.sensor_id).delta.toFixed(3) }} kPa
            </span>
          </div>

          <svg class="chart" viewBox="0 0 520 210" preserveAspectRatio="none">
            <line class="zero-line" x1="0" :y1="pressureState(pi.sensor_id).baselineY" x2="520" :y2="pressureState(pi.sensor_id).baselineY" />
            <polyline class="band upper" :points="pressureState(pi.sensor_id).upperBand" />
            <polyline class="band lower" :points="pressureState(pi.sensor_id).lowerBand" />
            <polyline class="trace" :points="pressureState(pi.sensor_id).points" />
            <circle
              v-for="a in pressureState(pi.sensor_id).anomalyPoints"
              :key="a.key"
              class="event"
              :cx="a.x"
              :cy="a.y"
              r="4"
            />
          </svg>

          <div class="meta-row">
            <span>baseline {{ pressureState(pi.sensor_id).baseline.toFixed(3) }} kPa</span>
            <span>{{ pressureState(pi.sensor_id).sampleCount }} samples</span>
            <span>{{ lastSeen(pi.latest?.timestamp) }}</span>
          </div>
        </article>
      </div>

      <div v-else class="empty-state">No Pi pressure data yet</div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";

const MAX_HISTORY = 240;
const PRESSURE_THRESHOLD_KPA = 0.5;
const CHART_W = 520;
const CHART_H = 210;
const PAD = 14;

interface PressureSample {
  ts: number;
  pressure: number;
  baseline: number;
  delta: number;
  anomaly: boolean;
}

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();
const history = reactive(new Map<number, PressureSample[]>());
const lastTs = reactive(new Map<number, number>());

const pressureSensors = computed(() =>
  sensorList.value
    .filter((s) => s.sensors.pressure || history.has(s.sensor_id))
    .slice(0, 4)
);

const onlinePressureCount = computed(() =>
  pressureSensors.value.filter((s) => s.connected).length
);

watch(sensorList, (list) => {
  for (const sensor of list) {
    const frame = sensor.latest;
    if (!frame || !sensor.sensors.pressure) continue;
    const ts = frame.timestamp;
    if (!ts || lastTs.get(sensor.sensor_id) === ts) continue;
    lastTs.set(sensor.sensor_id, ts);

    const samples = history.get(sensor.sensor_id) ?? [];
    const pressure = Number(frame.pressure ?? 0);
    const prev = samples.length ? samples[samples.length - 1] : undefined;
    const baseline = prev
      ? prev.baseline * 0.96 + pressure * 0.04
      : pressure;
    const delta = pressure - baseline;
    const anomaly = samples.length > 8 && Math.abs(delta) >= PRESSURE_THRESHOLD_KPA;
    samples.push({ ts, pressure, baseline, delta, anomaly });
    if (samples.length > MAX_HISTORY) samples.shift();
    history.set(sensor.sensor_id, samples);
  }
}, { deep: true, immediate: true });

function pressureState(sensorId: number) {
  const samples = history.get(sensorId) ?? [];
  const latest = samples.length ? samples[samples.length - 1] : undefined;
  const values = samples.flatMap((s) => [s.pressure, s.baseline + PRESSURE_THRESHOLD_KPA, s.baseline - PRESSURE_THRESHOLD_KPA]);
  const min = values.length ? Math.min(...values) : 0;
  const max = values.length ? Math.max(...values) : 1;
  const span = Math.max(0.001, max - min);
  const x = (idx: number) => samples.length <= 1 ? PAD : PAD + (idx / (samples.length - 1)) * (CHART_W - PAD * 2);
  const y = (v: number) => CHART_H - PAD - ((v - min) / span) * (CHART_H - PAD * 2);
  const line = (getter: (s: PressureSample) => number) =>
    samples.map((s, i) => `${x(i).toFixed(1)},${y(getter(s)).toFixed(1)}`).join(" ");
  const anomalyPoints = samples
    .map((s, i) => ({ s, i }))
    .filter(({ s }) => s.anomaly)
    .map(({ s, i }) => ({ key: `${s.ts}`, x: x(i), y: y(s.pressure) }));

  return {
    sampleCount: samples.length,
    baseline: latest?.baseline ?? 0,
    delta: latest?.delta ?? 0,
    anomaly: latest?.anomaly ?? false,
    baselineY: y(latest?.baseline ?? 0),
    points: line((s) => s.pressure),
    upperBand: line((s) => s.baseline + PRESSURE_THRESHOLD_KPA),
    lowerBand: line((s) => s.baseline - PRESSURE_THRESHOLD_KPA),
    anomalyPoints,
  };
}

function piName(sensor: { hostname: string }): string {
  return nameForPi(sensor);
}

function formatKpa(v: number | undefined): string {
  return v === undefined ? "---" : v.toFixed(3);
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
  border-color: rgba(255, 68, 68, 0.55);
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

.badge.alert {
  color: #ff5555;
  border-color: rgba(255, 68, 68, 0.45);
  background: rgba(255, 68, 68, 0.1);
}

.readout {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-family: var(--font-mono);
}

.value {
  color: var(--accent-green);
  font-size: var(--font-size-readout-md);
  font-weight: 800;
  line-height: 1;
}

.unit {
  color: var(--text-secondary);
}

.delta {
  margin-left: auto;
  color: var(--text-muted);
  font-size: var(--font-size-sm);
}

.delta.hot {
  color: #ff6666;
}

.chart {
  flex: 1;
  min-height: 0;
  width: 100%;
  background: #050807;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.trace,
.band,
.zero-line {
  fill: none;
  vector-effect: non-scaling-stroke;
}

.trace {
  stroke: var(--accent-green);
  stroke-width: 2;
}

.band {
  stroke: rgba(255, 170, 0, 0.45);
  stroke-width: 1;
  stroke-dasharray: 5 5;
}

.zero-line {
  stroke: rgba(255, 255, 255, 0.12);
  stroke-width: 1;
}

.event {
  fill: #ff4444;
  stroke: #ffd0d0;
  stroke-width: 1;
}

.meta-row {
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
}
</style>

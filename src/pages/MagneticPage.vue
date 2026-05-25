<template>
  <div class="sensor-page">
    <section class="page-panel">
      <div class="page-header">
        <div>
          <h2>Magnetic Sensors</h2>
          <span>axis traces, vector magnitude, and field-change candidates</span>
        </div>
        <span>{{ onlineMagneticCount }}/{{ magneticSensors.length || 4 }} online</span>
      </div>

      <div v-if="magneticSensors.length" class="sensor-grid">
        <article
          v-for="pi in magneticSensors"
          :key="pi.sensor_id"
          class="sensor-card"
          :class="{ anomaly: magState(pi.sensor_id).anomaly }"
        >
          <div class="card-header">
            <span class="dot" :class="{ live: pi.connected }" />
            <span class="name">{{ piName(pi) }}</span>
            <span class="badge" :class="magState(pi.sensor_id).anomaly ? 'alert' : hasMag(pi) ? 'ok' : 'idle'">
              {{ magState(pi.sensor_id).anomaly ? "ANOMALY" : hasMag(pi) ? "NOMINAL" : "NO DATA" }}
            </span>
          </div>

          <div class="readout">
            <div>
              <span class="label">Magnitude</span>
              <span class="value">{{ magState(pi.sensor_id).magnitude.toFixed(2) }}</span>
            </div>
            <div class="axis-values">
              <span class="x">X {{ magValue(pi.latest?.mag_x) }}</span>
              <span class="y">Y {{ magValue(pi.latest?.mag_y) }}</span>
              <span class="z">Z {{ magValue(pi.latest?.mag_z) }}</span>
            </div>
          </div>

          <svg class="chart" viewBox="0 0 520 220" preserveAspectRatio="none">
            <line class="zero-line" x1="0" :y1="magState(pi.sensor_id).midY" x2="520" :y2="magState(pi.sensor_id).midY" />
            <polyline class="trace x" :points="magState(pi.sensor_id).xPoints" />
            <polyline class="trace y" :points="magState(pi.sensor_id).yPoints" />
            <polyline class="trace z" :points="magState(pi.sensor_id).zPoints" />
            <polyline class="trace magnitude" :points="magState(pi.sensor_id).magPoints" />
            <circle
              v-for="a in magState(pi.sensor_id).anomalyPoints"
              :key="a.key"
              class="event"
              :cx="a.x"
              :cy="a.y"
              r="4"
            />
          </svg>

          <div class="meta-row">
            <span>baseline |B| {{ magState(pi.sensor_id).baseline.toFixed(2) }}</span>
            <span>Δ {{ magState(pi.sensor_id).delta.toFixed(2) }}</span>
            <span>{{ lastSeen(pi.latest?.timestamp) }}</span>
          </div>
        </article>
      </div>

      <div v-else class="empty-state">No Pi magnetic data yet</div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, watch } from "vue";
import { usePiSensors, type PiSensor } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";

const MAX_HISTORY = 240;
const MAG_DELTA_THRESHOLD = 10;
const CHART_W = 520;
const CHART_H = 220;
const PAD = 14;

interface MagSample {
  ts: number;
  x: number;
  y: number;
  z: number;
  magnitude: number;
  baseline: number;
  delta: number;
  anomaly: boolean;
}

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();
const history = reactive(new Map<number, MagSample[]>());
const lastTs = reactive(new Map<number, number>());

const magneticSensors = computed(() =>
  sensorList.value
    .filter((s) => s.sensors.magnetic || hasMag(s) || history.has(s.sensor_id))
    .slice(0, 4)
);

const onlineMagneticCount = computed(() =>
  magneticSensors.value.filter((s) => s.connected).length
);

watch(sensorList, (list) => {
  for (const sensor of list) {
    const frame = sensor.latest;
    if (!frame || !hasMag(sensor)) continue;
    const ts = frame.timestamp;
    if (!ts || lastTs.get(sensor.sensor_id) === ts) continue;
    lastTs.set(sensor.sensor_id, ts);

    const x = Number(frame.mag_x ?? 0);
    const y = Number(frame.mag_y ?? 0);
    const z = Number(frame.mag_z ?? 0);
    const magnitude = Math.hypot(x, y, z);
    const samples = history.get(sensor.sensor_id) ?? [];
    const prev = samples.length ? samples[samples.length - 1] : undefined;
    const baseline = prev
      ? prev.baseline * 0.97 + magnitude * 0.03
      : magnitude;
    const delta = magnitude - baseline;
    const anomaly = samples.length > 8 && Math.abs(delta) >= MAG_DELTA_THRESHOLD;
    samples.push({ ts, x, y, z, magnitude, baseline, delta, anomaly });
    if (samples.length > MAX_HISTORY) samples.shift();
    history.set(sensor.sensor_id, samples);
  }
}, { deep: true, immediate: true });

function hasMag(sensor: PiSensor): boolean {
  const f = sensor.latest;
  if (!f) return false;
  return [f.mag_x, f.mag_y, f.mag_z].some((v) => typeof v === "number" && Number.isFinite(v) && v !== 0);
}

function magState(sensorId: number) {
  const samples = history.get(sensorId) ?? [];
  const latest = samples.length ? samples[samples.length - 1] : undefined;
  const values = samples.flatMap((s) => [s.x, s.y, s.z, s.magnitude]);
  const min = values.length ? Math.min(...values) : -1;
  const max = values.length ? Math.max(...values) : 1;
  const span = Math.max(0.001, max - min);
  const x = (idx: number) => samples.length <= 1 ? PAD : PAD + (idx / (samples.length - 1)) * (CHART_W - PAD * 2);
  const y = (v: number) => CHART_H - PAD - ((v - min) / span) * (CHART_H - PAD * 2);
  const line = (getter: (s: MagSample) => number) =>
    samples.map((s, i) => `${x(i).toFixed(1)},${y(getter(s)).toFixed(1)}`).join(" ");
  const anomalyPoints = samples
    .map((s, i) => ({ s, i }))
    .filter(({ s }) => s.anomaly)
    .map(({ s, i }) => ({ key: `${s.ts}`, x: x(i), y: y(s.magnitude) }));

  return {
    magnitude: latest?.magnitude ?? 0,
    baseline: latest?.baseline ?? 0,
    delta: latest?.delta ?? 0,
    anomaly: latest?.anomaly ?? false,
    midY: y(0),
    xPoints: line((s) => s.x),
    yPoints: line((s) => s.y),
    zPoints: line((s) => s.z),
    magPoints: line((s) => s.magnitude),
    anomalyPoints,
  };
}

function piName(sensor: { hostname: string }): string {
  return nameForPi(sensor);
}

function magValue(v: number | undefined): string {
  return v === undefined ? "---" : v.toFixed(1);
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

.badge.idle {
  color: var(--text-muted);
  border-color: var(--border-default);
  background: var(--surface-0);
}

.readout {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  font-family: var(--font-mono);
}

.label {
  display: block;
  color: var(--text-muted);
  font-size: var(--font-size-xs);
  text-transform: uppercase;
  letter-spacing: var(--letter-spaced-sm);
}

.value {
  display: block;
  color: var(--accent-green);
  font-size: var(--font-size-readout-md);
  font-weight: 800;
  line-height: 1;
}

.axis-values {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
  color: var(--text-secondary);
  font-size: var(--font-size-xs);
}

.axis-values .x { color: #5fb3ff; }
.axis-values .y { color: var(--accent-green); }
.axis-values .z { color: #ffbd4a; }

.chart {
  flex: 1;
  min-height: 0;
  width: 100%;
  background: #050807;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
}

.trace,
.zero-line {
  fill: none;
  vector-effect: non-scaling-stroke;
}

.trace {
  stroke-width: 1.6;
}

.trace.x { stroke: #5fb3ff; }
.trace.y { stroke: var(--accent-green); }
.trace.z { stroke: #ffbd4a; }
.trace.magnitude {
  stroke: #f1f5f9;
  stroke-width: 2.2;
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

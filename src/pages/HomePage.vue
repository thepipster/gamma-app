<template>
  <div class="home-page">

    <!-- ── Top sensor row ──────────────────────────────────────────────── -->
    <section class="sensors-row">

      <!-- Pi sensor column -->
      <div class="home-col pi-col">
        <div class="col-header">
          <h2>Pi Sensors</h2>
          <button class="manage-btn" @click="managerOpen = true">Manage</button>
        </div>
        <PiSensorPanel />
      </div>

      <!-- Local sensors column -->
      <div class="home-col local-col">
        <h2>Local Sensors</h2>

        <div class="sensor-card" :class="{ active: gammaOk }">
          <div class="sensor-title">
            <span class="hw-dot" :class="gammaMode" />
            <span>Radiacode 110</span>
            <span class="hw-mode">{{ gammaModeLabel }}</span>
          </div>
          <div v-if="dose" class="sensor-reading">
            <span class="big-val" :class="doseClass">{{ doseDisplay }}</span>
            <span class="big-unit">μSv/h</span>
            <span class="sub-val">{{ dose.count_rate.toFixed(1) }} cps</span>
          </div>
          <div v-else class="sensor-idle">no data</div>
        </div>

        <div class="sensor-card" :class="{ active: rfOk }">
          <div class="sensor-title">
            <span class="hw-dot" :class="rfMode" />
            <span>HackRF One</span>
            <span class="hw-mode">{{ rfModeLabel }}</span>
          </div>
          <div class="sensor-idle">{{ rfOk ? 'streaming' : 'no device' }}</div>
        </div>
      </div>

      <!-- Connected Pi summary column -->
      <div class="home-col summary-col">
        <h2>Connected Pi Summary</h2>
        <div v-if="!connectedList.length" class="sensor-idle muted">
          No Pi sensors online
        </div>
        <div v-else class="pi-summary-grid">
          <div
            v-for="pi in connectedList"
            :key="pi.sensor_id"
            class="pi-summary-card"
          >
            <div class="pi-sum-header">
              <span class="dot live" />
              <span class="pi-name">{{ piName(pi) }}</span>
              <span v-if="pi.sensors.radiacode" class="hw-badge active">RC</span>
              <span v-if="pi.sensors.pressure"  class="hw-badge active">P</span>
              <span v-if="pi.sensors.hackrf"    class="hw-badge active">HRF</span>
              <span v-if="pi.sensors.magnetic"  class="hw-badge active">MAG</span>
            </div>
            <div v-if="pi.latest" class="pi-sum-readings">
              <div v-if="pi.sensors.radiacode && pi.latest.dose_rate_usvh !== undefined" class="pi-sum-row">
                <span class="pi-sum-label">Dose</span>
                <span class="pi-sum-val">{{ pi.latest.dose_rate_usvh!.toFixed(3) }} μSv/h</span>
              </div>
              <div v-if="pi.sensors.radiacode" class="pi-sum-row">
                <span class="pi-sum-label">Count rate</span>
                <span class="pi-sum-val">
                  {{ pi.latest.count_rate_cps !== undefined
                      ? pi.latest.count_rate_cps.toFixed(1)
                      : pi.latest.gamma.reduce((s, [, c]) => s + c, 0).toFixed(0) }} cps
                </span>
              </div>
              <div v-if="pi.sensors.pressure" class="pi-sum-row">
                <span class="pi-sum-label">Pressure</span>
                <span class="pi-sum-val">{{ pi.latest.pressure.toFixed(2) }} kPa</span>
              </div>
              <div v-if="pi.sensors.magnetic" class="pi-sum-row">
                <span class="pi-sum-label">Magnetic</span>
                <span class="pi-sum-val">{{ magneticMagnitude(pi.latest).toFixed(1) }} μT</span>
              </div>
              <div class="pi-sum-row">
                <span class="pi-sum-label">Updated</span>
                <span class="pi-sum-val ts">{{ fmtTs(pi.latest.timestamp) }}</span>
              </div>
            </div>
            <div v-else class="sensor-idle">Waiting for data…</div>
          </div>
        </div>
      </div>

    </section>

    <!-- ── Anomaly events ──────────────────────────────────────────────── -->
    <section class="anomaly-section">
      <div class="anomaly-header">
        <h2>Anomaly Events</h2>
        <span v-if="anomalyEvents.length" class="event-count">
          {{ anomalyEvents.length }} recorded
        </span>
      </div>

      <div v-if="!anomalyEvents.length" class="sensor-idle muted anomaly-empty">
        No anomalies recorded — monitoring all sensors
      </div>

      <div v-else class="anomaly-table-wrap">
        <table class="anomaly-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Type</th>
              <th>Source</th>
              <th>Peak</th>
              <th>Sigma</th>
              <th class="col-modalities">Active Modalities</th>
              <th class="col-action"></th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="ev in anomalyEvents"
              :key="ev.id"
              class="anomaly-row"
              @click="openDetail(ev.id)"
            >
              <td class="col-time">{{ fmtTs(ev.ts * 1000) }}</td>
              <td class="col-type">
                <span class="type-badge" :class="typeClass(ev.trigger_type)">
                  {{ fmtType(ev.trigger_type) }}
                </span>
              </td>
              <td class="col-source">{{ ev.trigger_source }}</td>
              <td class="col-peak">{{ fmtValue(ev.trigger_type, ev.trigger_value) }}</td>
              <td class="col-sigma">
                <span class="sigma-val" :class="sigmaClass(ev.trigger_sigma)">
                  {{ ev.trigger_sigma.toFixed(1) }}σ
                </span>
              </td>
              <td class="col-modalities">
                <span
                  v-for="m in ev.triggered_modalities"
                  :key="m"
                  class="mod-pill"
                  :class="pillClass(m)"
                >{{ fmtModality(m) }}</span>
                <span v-if="!ev.triggered_modalities.length" class="mod-single">—</span>
              </td>
              <td class="col-action" @click.stop>
                <button
                  class="del-btn"
                  @click="deleteAnomaly(ev.id)"
                  title="Delete"
                >✕</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- Modals -->
    <PiManagerModal v-if="managerOpen" @close="managerOpen = false" />
    <AnomalyDetailModal
      v-if="detailEvent"
      :event="detailEvent"
      @close="clearDetail()"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from "vue";
import PiSensorPanel from "../components/PiSensorPanel.vue";
import PiManagerModal from "../components/PiManagerModal.vue";
import AnomalyDetailModal from "../components/AnomalyDetailModal.vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";
import { useRadiacode } from "../composables/useRadiacode";
import { useDeviceStatus } from "../composables/useDeviceStatus";
import { useAnomalies } from "../composables/useAnomalies";

const managerOpen = ref(false);

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();
const { dose } = useRadiacode();
const { hackrfMode, radiacodeMode } = useDeviceStatus();
const { events: anomalyEvents, detail: anomalyDetail, requestDetail, deleteEvent, clearDetail } = useAnomalies();

const connectedList = computed(() =>
  sensorList.value.filter((s) => s.connected)
);

const gammaMode      = computed(() => radiacodeMode.value);
const gammaOk        = computed(() => gammaMode.value !== "unavailable" && gammaMode.value !== "unknown");
const gammaModeLabel = computed(() => gammaMode.value === "unknown" ? "unavailable" : gammaMode.value);

const doseDisplay = computed(() => dose.value?.dose_rate_usvh.toFixed(3) ?? "---");
const doseClass   = computed(() => dose.value ? "normal" : "inactive");

const rfMode      = computed(() => hackrfMode.value);
const rfOk        = computed(() => rfMode.value !== "unavailable" && rfMode.value !== "unknown");
const rfModeLabel = computed(() => rfMode.value === "unknown" ? "unavailable" : rfMode.value);

const piName = nameForPi;

// Detail modal — show when detail is loaded
const detailEvent = computed(() => anomalyDetail.value);

function openDetail(id: string) {
  requestDetail(id);
}

function deleteAnomaly(id: string) {
  deleteEvent(id);
}

function fmtTs(ms: number): string {
  return new Date(ms).toLocaleTimeString();
}

function magneticMagnitude(frame: { mag_x?: number; mag_y?: number; mag_z?: number }): number {
  return Math.hypot(frame.mag_x ?? 0, frame.mag_y ?? 0, frame.mag_z ?? 0);
}

function fmtType(t: string): string {
  const map: Record<string, string> = {
    gamma_local: "γ LOCAL",
    rf_local:    "RF LOCAL",
    gamma_pi:    "γ PI",
    pressure_pi: "PRES PI",
    magnetic_pi: "MAG PI",
  };
  return map[t] ?? t;
}

function fmtValue(type: string, v: number): string {
  if (type.startsWith("gamma"))    return `${v.toFixed(1)} cps`;
  if (type === "rf_local")         return `${v.toFixed(1)} dB`;
  if (type.startsWith("pressure")) return `${v.toFixed(3)} kPa`;
  if (type.startsWith("magnetic")) return `${v.toFixed(1)} µT`;
  return v.toFixed(2);
}

function fmtModality(m: string): string {
  return m.replace("_local", "").replace("_pi_", " Pi").replace(/_/g, " ");
}

function typeClass(t: string): string {
  if (t.startsWith("gamma"))    return "badge-gamma";
  if (t.startsWith("rf"))       return "badge-rf";
  if (t.startsWith("pressure")) return "badge-pressure";
  if (t.startsWith("magnetic")) return "badge-magnetic";
  return "";
}

function sigmaClass(s: number): string {
  if (s >= 10) return "sigma-extreme";
  if (s >= 6)  return "sigma-high";
  return "sigma-normal";
}

function pillClass(m: string): string {
  if (m.startsWith("gamma"))    return "pill-gamma";
  if (m.startsWith("rf"))       return "pill-rf";
  if (m.startsWith("pressure")) return "pill-pressure";
  if (m.startsWith("magnetic")) return "pill-magnetic";
  return "";
}
</script>

<style scoped>
.home-page {
  flex: 1;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 0;
  min-height: 0;
  overflow: hidden;
}

/* ── Sensor row ───────────────────────────────────────────────────────────── */

.sensors-row {
  display: grid;
  grid-template-columns: minmax(260px, 0.95fr) minmax(260px, 0.85fr) minmax(360px, 1.4fr);
  gap: 14px;
  flex-shrink: 0;
  max-height: 300px;
  overflow: hidden;
}

.home-col {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
  overflow-y: auto;
  padding: 2px;
}

.col-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
}
.col-header h2 { margin-bottom: 0; }

h2 {
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: var(--letter-spaced-lg);
  padding: 0 2px 4px;
  border-bottom: 1px solid var(--border-subtle);
  margin-bottom: 2px;
  flex-shrink: 0;
}

.manage-btn {
  padding: 5px 10px;
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--text-default);
  font-family: var(--font-mono);
  font-size: var(--font-size-xs);
  cursor: pointer;
  letter-spacing: var(--letter-spaced-sm);
  text-transform: uppercase;
  transition: background 0.12s, border-color 0.12s, color 0.12s;
}
.manage-btn:hover { background: var(--accent-green-soft); border-color: rgba(0,255,136,0.4); color: var(--accent-green); }

/* ── Local sensor cards ────────────────────────────────────────────────────── */

.sensor-card {
  background: linear-gradient(180deg, var(--surface-1), var(--surface-0));
  border: 1px solid var(--border-default);
  border-left: 3px solid var(--border-strong);
  border-radius: var(--radius-lg);
  padding: 12px;
  font-family: var(--font-mono);
}
.sensor-card.active { border-left-color: var(--accent-green); }

.sensor-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: var(--font-size-sm);
  color: var(--text-default);
  margin-bottom: 10px;
}

.hw-dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.hw-dot.hardware { background: var(--accent-green); box-shadow: 0 0 7px var(--accent-green); }
.hw-dot.unavailable { background: #333; }

.hw-mode {
  margin-left: auto;
  font-size: var(--font-size-xxs);
  color: var(--text-dim);
  text-transform: uppercase;
  letter-spacing: var(--letter-spaced-sm);
}

.sensor-reading {
  display: flex;
  align-items: baseline;
  gap: 5px;
}
.big-val { font-size: 28px; font-weight: 700; line-height: 1; }
.big-val.normal   { color: var(--accent-green); }
.big-val.inactive { color: var(--text-dim); }
.big-unit { color: var(--text-secondary); font-size: var(--font-size-md); }
.sub-val  { color: var(--text-dim); font-size: var(--font-size-sm); margin-left: auto; }

.sensor-idle {
  font-size: var(--font-size-sm);
  color: var(--text-faint);
  font-family: var(--font-mono);
}
.sensor-idle.muted {
  display: grid;
  place-items: center;
  min-height: 60px;
  padding: 12px;
  background: var(--surface-0);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  text-align: center;
}

/* ── Pi summary cards ──────────────────────────────────────────────────────── */

.pi-summary-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.pi-summary-card {
  background: linear-gradient(180deg, var(--surface-1), var(--surface-0));
  border: 1px solid var(--border-default);
  border-left: 3px solid var(--accent-green);
  border-radius: var(--radius-lg);
  padding: 10px 12px;
  font-family: var(--font-mono);
}

.pi-sum-header {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
  font-size: var(--font-size-sm);
}

.dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }
.dot.live { background: var(--accent-green); box-shadow: 0 0 6px var(--accent-green); }

.pi-name { color: var(--text-heading); font-weight: 600; flex: 1; }

.hw-badge {
  font-size: var(--font-size-xxs); font-weight: 700;
  padding: 1px 4px; border-radius: 2px; border: 1px solid;
}
.hw-badge.active {
  color: var(--accent-green);
  background: var(--accent-green-soft);
  border-color: rgba(0,255,136,0.3);
}

.pi-sum-readings { display: flex; flex-direction: column; gap: 2px; }

.pi-sum-row {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  font-size: var(--font-size-sm);
}
.pi-sum-label { color: var(--text-dim); }
.pi-sum-val   { color: var(--text-default); }
.ts { color: var(--text-dim); font-size: var(--font-size-xs); }

/* ── Anomaly section ──────────────────────────────────────────────────────── */

.anomaly-section {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow: hidden;
}

.anomaly-header {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}
.anomaly-header h2 { margin-bottom: 0; border-bottom: 1px solid var(--border-subtle); flex: 1; }

.event-count {
  font-family: var(--font-mono);
  font-size: var(--font-size-xs);
  color: #ff9900;
  flex-shrink: 0;
  padding-bottom: 4px;
}

.anomaly-empty {
  flex: 1;
  min-height: 80px;
}

.anomaly-table-wrap {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  background: var(--surface-0);
}

.anomaly-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
}

.anomaly-table thead th {
  position: sticky;
  top: 0;
  background: var(--surface-1);
  color: var(--text-secondary);
  font-size: var(--font-size-xxs);
  text-transform: uppercase;
  letter-spacing: 0.08em;
  padding: 7px 10px;
  text-align: left;
  border-bottom: 1px solid var(--border-default);
  white-space: nowrap;
}

.anomaly-row {
  cursor: pointer;
  transition: background 0.1s;
  border-bottom: 1px solid var(--border-subtle);
}
.anomaly-row:hover { background: rgba(0,255,136,0.04); }
.anomaly-row:last-child { border-bottom: none; }

.anomaly-table td {
  padding: 7px 10px;
  vertical-align: middle;
  white-space: nowrap;
}

.col-time   { color: var(--text-dim); font-size: var(--font-size-xs); }
.col-source { color: var(--text-secondary); }
.col-peak   { color: var(--text-default); font-weight: 600; }
.col-modalities { white-space: normal; }

.type-badge {
  display: inline-block;
  font-size: var(--font-size-xxs);
  font-weight: 700;
  padding: 2px 6px;
  border-radius: 3px;
  border: 1px solid;
  letter-spacing: 0.06em;
}
.badge-gamma    { color: #00ff88; background: rgba(0,255,136,0.08); border-color: rgba(0,255,136,0.25); }
.badge-rf       { color: #44aaff; background: rgba(68,170,255,0.08); border-color: rgba(68,170,255,0.25); }
.badge-pressure { color: #f0a040; background: rgba(240,160,64,0.08); border-color: rgba(240,160,64,0.25); }
.badge-magnetic { color: #c080ff; background: rgba(192,128,255,0.08); border-color: rgba(192,128,255,0.25); }

.sigma-val { font-weight: 700; }
.sigma-normal  { color: var(--text-default); }
.sigma-high    { color: #ff9900; }
.sigma-extreme { color: #ff4444; }

.mod-pill {
  display: inline-block;
  font-size: 9px;
  font-weight: 700;
  padding: 1px 5px;
  border-radius: 2px;
  border: 1px solid;
  margin: 1px 2px 1px 0;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.pill-gamma    { color: #00cc77; background: rgba(0,204,119,0.08); border-color: rgba(0,204,119,0.2); }
.pill-rf       { color: #3399ee; background: rgba(51,153,238,0.08); border-color: rgba(51,153,238,0.2); }
.pill-pressure { color: #cc8833; background: rgba(204,136,51,0.08); border-color: rgba(204,136,51,0.2); }
.pill-magnetic { color: #9966cc; background: rgba(153,102,204,0.08); border-color: rgba(153,102,204,0.2); }

.mod-single { color: var(--text-faint); font-size: var(--font-size-xs); }

.del-btn {
  background: none;
  border: 1px solid var(--border-default);
  color: var(--text-dim);
  padding: 3px 7px;
  border-radius: 3px;
  cursor: pointer;
  font-size: 10px;
  transition: all 0.1s;
}
.del-btn:hover { background: rgba(255,80,80,0.12); color: #ff5050; border-color: rgba(255,80,80,0.4); }
</style>

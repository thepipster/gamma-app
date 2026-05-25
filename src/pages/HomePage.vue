<template>
  <div class="home-page">

    <!-- Pi sensor column -->
    <section class="home-col pi-col">
      <div class="col-header">
        <h2>Pi Sensors</h2>
        <button class="manage-btn" @click="managerOpen = true">Manage</button>
      </div>
      <PiSensorPanel />
    </section>

    <!-- Local sensors column -->
    <section class="home-col local-col">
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
    </section>

    <!-- Connected Pi summary column -->
    <section class="home-col summary-col">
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
    </section>

    <PiManagerModal v-if="managerOpen" @close="managerOpen = false" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from "vue";
import PiSensorPanel from "../components/PiSensorPanel.vue";
import PiManagerModal from "../components/PiManagerModal.vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";
import { useRadiacode } from "../composables/useRadiacode";
import { useDeviceStatus } from "../composables/useDeviceStatus";

const managerOpen = ref(false);

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();
const { dose } = useRadiacode();
const { hackrfMode, radiacodeMode } = useDeviceStatus();

const connectedList = computed(() =>
  sensorList.value.filter((s) => s.connected)
);

// Local Radiacode status
const gammaMode      = computed(() => radiacodeMode.value);
const gammaOk        = computed(() => gammaMode.value !== "unavailable" && gammaMode.value !== "unknown");
const gammaModeLabel = computed(() => gammaMode.value === "unknown" ? "unavailable" : gammaMode.value);

const doseDisplay = computed(() => dose.value?.dose_rate_usvh.toFixed(3) ?? "---");
const doseClass   = computed(() => dose.value ? "normal" : "inactive");

// Local HackRF status
const rfMode      = computed(() => hackrfMode.value);
const rfOk        = computed(() => rfMode.value !== "unavailable" && rfMode.value !== "unknown");
const rfModeLabel = computed(() => rfMode.value === "unknown" ? "unavailable" : rfMode.value);

const piName = nameForPi;

function fmtTs(ms: number): string {
  return new Date(ms).toLocaleTimeString();
}

function magneticMagnitude(frame: { mag_x?: number; mag_y?: number; mag_z?: number }): number {
  return Math.hypot(frame.mag_x ?? 0, frame.mag_y ?? 0, frame.mag_z ?? 0);
}
</script>

<style scoped>
.home-page {
  flex: 1;
  display: grid;
  grid-template-columns: minmax(260px, 0.95fr) minmax(260px, 0.85fr) minmax(360px, 1.4fr);
  gap: 14px;
  padding: 0;
  min-height: 0;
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

.pi-col {
  min-width: 0;
}

.local-col {
  min-width: 0;
}

.summary-col {
  min-width: 0;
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

/* ── Local sensor cards ───────────────────────────────────────────────────── */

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
  min-height: 88px;
  padding: 20px;
  background: var(--surface-0);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  text-align: center;
}

/* ── Pi summary cards ─────────────────────────────────────────────────────── */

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

.dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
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
</style>

<template>
  <div class="pi-panel">
    <div v-if="mergedList.length === 0" class="empty">No Pi nodes configured</div>

    <div
      v-for="item in mergedList"
      :key="item.key"
      class="pi-row"
      :class="{ connected: item.connected }"
    >
      <span class="dot" />
      <span class="hostname">{{ item.name }}</span>
      <div class="badges">
        <span
          class="hw-badge"
          :class="item.sensors.radiacode ? 'active' : 'inactive'"
          title="RadiaCode 110 gamma sensor"
        >RC</span>
        <span
          class="hw-badge"
          :class="item.sensors.pressure ? 'active' : 'inactive'"
          title="Pressure sensor"
        >P</span>
        <span
          class="hw-badge"
          :class="item.sensors.hackrf ? 'active' : 'inactive'"
          title="HackRF SDR"
        >HRF</span>
        <span
          class="hw-badge"
          :class="item.sensors.magnetic ? 'active' : 'inactive'"
          title="MLX90393 magnetic sensor"
        >MAG</span>
      </div>
      <span class="badge" :class="item.connected ? (item.replaying ? 'replaying' : 'live') : 'offline'">
        {{ item.connected ? (item.replaying ? "REPLAY" : "LIVE") : "OFFLINE" }}
      </span>

      <div v-if="item.replaying && item.replay_count > 0" class="replay-bar">
        <div class="replay-track">
          <div class="replay-fill" :style="{ width: replayPct(item) + '%' }" />
        </div>
        <span class="replay-label">{{ item.replay_received }}/{{ item.replay_count }}</span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";
import type { PiSensors } from "../types/protocol";

const NO_SENSORS: PiSensors = { radiacode: false, pressure: false, hackrf: false, magnetic: false };

interface MergedPi {
  key: string;
  name: string;
  sensor_id: number | null;
  connected: boolean;
  replaying: boolean;
  replay_count: number;
  replay_received: number;
  sensors: PiSensors;
}

const { sensorList } = usePiSensors();
const { piConfigs } = usePiNames();

const mergedList = computed((): MergedPi[] => {
  const matched = new Set<number>();

  const result: MergedPi[] = piConfigs.value.map((cfg) => {
    const cfgHostname = cfg.host.replace(/\.local$/i, "").toLowerCase();
    const sensor = sensorList.value.find(
      (s) =>
        s.hostname.toLowerCase() === cfgHostname ||
        s.hostname.toLowerCase() === cfg.host.toLowerCase()
    );
    if (sensor) matched.add(sensor.sensor_id);

    return {
      key: cfg.id ?? cfg.host,
      name: cfg.name,
      sensor_id: sensor?.sensor_id ?? null,
      connected: sensor?.connected ?? false,
      replaying: sensor?.replaying ?? false,
      replay_count: sensor?.replay_count ?? 0,
      replay_received: sensor?.replay_received ?? 0,
      sensors: sensor?.sensors ?? NO_SENSORS,
    };
  });

  for (const sensor of sensorList.value) {
    if (!matched.has(sensor.sensor_id)) {
      result.push({
        key: String(sensor.sensor_id),
        name: sensor.hostname,
        sensor_id: sensor.sensor_id,
        connected: sensor.connected,
        replaying: sensor.replaying,
        replay_count: sensor.replay_count,
        replay_received: sensor.replay_received,
        sensors: sensor.sensors,
      });
    }
  }

  return result;
});

function replayPct(item: MergedPi): number {
  if (!item.replay_count) return 0;
  return Math.min(100, (item.replay_received / item.replay_count) * 100);
}
</script>

<style scoped>
.pi-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 2px 0;
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
}

.empty {
  color: var(--text-dim);
  text-align: center;
  padding: 18px 12px;
  background: var(--surface-0);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  font-size: var(--font-size-sm);
}

.pi-row {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 8px;
  border: 1px solid var(--border-default);
  border-left: 3px solid var(--border-strong);
  border-radius: var(--radius-lg);
  background: linear-gradient(180deg, var(--surface-1), var(--surface-0));
  flex-wrap: wrap;
}
.pi-row.connected { border-left-color: var(--accent-green); }
.pi-row:not(.connected) { opacity: 0.6; }

.dot {
  width: 7px; height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.connected .dot { background: var(--accent-green); box-shadow: 0 0 6px var(--accent-green); }
.pi-row:not(.connected) .dot { background: #333; }

.hostname { color: var(--text-strong); font-weight: 600; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.badges { display: flex; gap: 3px; }

.hw-badge {
  padding: 1px 4px;
  border-radius: 2px;
  font-size: var(--font-size-xxs);
  font-weight: 700;
  letter-spacing: var(--letter-spaced-xs);
  border: 1px solid;
}
.hw-badge.active   { color: var(--accent-green); border-color: rgba(0,255,136,0.3); background: var(--accent-green-soft); }
.hw-badge.inactive { color: var(--text-dim); border-color: #222; background: transparent; }

.badge {
  padding: 1px 5px;
  border-radius: 3px;
  font-size: var(--font-size-xxs);
  font-weight: 700;
  letter-spacing: var(--letter-spaced-md);
}
.badge.live      { background: var(--accent-green-soft); color: var(--accent-green); border: 1px solid rgba(0,255,136,0.3); }
.badge.replaying { background: rgba(255,160,0,0.12); color: var(--accent-amber); border: 1px solid rgba(255,160,0,0.3); }
.badge.offline   { background: rgba(80,80,80,0.1); color: var(--text-dim); border: 1px solid #222; }

.replay-bar {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 6px;
  margin-top: 3px;
}
.replay-track { flex: 1; height: 3px; background: #1a1a1a; border-radius: 2px; overflow: hidden; }
.replay-fill  { height: 100%; background: var(--accent-amber); transition: width 0.3s ease; }
.replay-label { color: var(--accent-amber); font-size: var(--font-size-xxs); white-space: nowrap; }
</style>

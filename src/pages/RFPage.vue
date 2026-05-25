<template>
  <div class="rf-page">
    <div class="rf-layout">
      <RFWaterfall class="panel local-panel" />

      <section class="remote-panel">
        <div class="remote-header">
          <h2>Remote Pi RF</h2>
          <span>{{ onlineRFCount }}/{{ piRFList.length || 4 }} online</span>
        </div>

        <div v-if="piRFList.length" class="remote-grid">
      <PiRFWaterfall
        v-for="pi in piRFList"
        :key="pi.sensor_id"
        :sensor="pi"
        :name="piName(pi)"
            class="remote-card"
      />
        </div>

      <div v-if="piRFList.length === 0" class="no-pi">
        <span>No Pi RF data yet</span>
      </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import RFWaterfall from "../components/RFWaterfall.vue";
import PiRFWaterfall from "../components/PiRFWaterfall.vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();

const piRFList = computed(() =>
  sensorList.value.filter((s) => s.sensors.hackrf || s.latestRF).slice(0, 4)
);

const onlineRFCount = computed(() =>
  piRFList.value.filter((s) => s.connected).length
);

const piName = nameForPi;
</script>

<style scoped>
.rf-page {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}

.rf-layout {
  flex: 1;
  display: grid;
  grid-template-columns: minmax(560px, 1fr) minmax(360px, 0.72fr);
  gap: 12px;
  min-height: 0;
  overflow: hidden;
}

.panel {
  min-height: 0;
  border-radius: var(--radius-lg);
  overflow: hidden;
}

.local-panel {
  min-width: 0;
}

.remote-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  min-height: 0;
}

.remote-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: var(--text-dim);
  font-family: var(--font-mono);
  font-size: var(--font-size-xs);
}

.remote-header h2 {
  color: var(--text-secondary);
  font-size: var(--font-size-xs);
  letter-spacing: var(--letter-spaced-lg);
  text-transform: uppercase;
}

.remote-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  grid-auto-rows: minmax(0, 1fr);
  gap: 10px;
}

.remote-card {
  min-width: 0;
  min-height: 0;
}

.no-pi {
  display: grid;
  align-items: center;
  justify-content: center;
  flex: 1;
  min-height: 0;
  background: var(--surface-0);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  color: var(--text-faint);
  font-family: var(--font-mono);
  font-size: var(--font-size-md);
}

@media (max-width: 1100px) {
  .rf-layout {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(420px, 1.35fr) minmax(220px, 0.65fr);
  }
}
</style>

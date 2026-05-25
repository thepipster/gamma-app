<template>
  <div class="gamma-page">
    <div class="gamma-layout">
      <section class="remote-panel">
        <div class="remote-header">
          <h2>Pi Gamma Sensors</h2>
          <span>{{ onlineGammaCount }}/{{ piGammaList.length || 4 }} online</span>
        </div>

        <div v-if="piGammaList.length" class="remote-grid">
          <GammaCard
            v-for="pi in piGammaList"
            :key="pi.sensor_id"
            :sensor="pi"
            :name="piName(pi)"
            class="panel remote-card"
          />
        </div>

        <div v-if="piGammaList.length === 0" class="no-pi">
          <span>No Pi gamma data yet</span>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import GammaCard from "../components/GammaCard.vue";
import { usePiSensors } from "../composables/usePiSensors";
import { usePiNames } from "../composables/usePiNames";

const { sensorList } = usePiSensors();
const { nameForPi } = usePiNames();

const piGammaList = computed(() =>
  sensorList.value.filter((s) => s.sensors.radiacode || s.latest?.gamma?.length).slice(0, 4)
);

const onlineGammaCount = computed(() =>
  piGammaList.value.filter((s) => s.connected).length
);

const piName = nameForPi;
</script>

<style scoped>
.gamma-page {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}

.gamma-layout {
  flex: 1;
  display: flex;
  min-height: 0;
  overflow: hidden;
  width: 100%;
}

.panel {
  min-height: 0;
  border-radius: var(--radius-lg);
  overflow: hidden;
}

.remote-panel {
  flex: 1;
  width: 100%;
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
  background: var(--surface-0);
  border: 1px dashed var(--border-default);
  border-radius: var(--radius-lg);
  color: var(--text-faint);
  font-family: var(--font-mono);
  font-size: var(--font-size-md);
}

@media (max-width: 900px) {
  .remote-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

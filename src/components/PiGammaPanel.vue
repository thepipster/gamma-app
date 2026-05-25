<template>
  <div class="pi-gamma">
    <div class="pi-gamma-header">
      <span class="dot" :class="{ live: sensor.connected }" />
      <span class="name">{{ name }}</span>
      <span class="hw-badge" :class="sensor.connected ? 'active' : 'dim'">RC</span>
      <span class="ts">{{ lastTs }}</span>
    </div>

    <div class="spec-wrap">
      <canvas ref="canvas" />
    </div>

    <div class="stats">
      <span>{{ binCount }} bins</span>
      <span class="sep">·</span>
      <span>peak {{ peak }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from "vue";
import { Chart, registerables } from "chart.js";
import type { PiSensor } from "../composables/usePiSensors";
import type { GammaBin } from "../types/protocol";

Chart.register(...registerables);

const props = defineProps<{ sensor: PiSensor; name: string }>();

const canvas = ref<HTMLCanvasElement | null>(null);
let specChart: Chart | null = null;

const gamma = computed(() => props.sensor.latest?.gamma ?? []);
const binCount = computed(() => gamma.value.length);
const peak = computed(() =>
  gamma.value.length ? Math.max(...gamma.value.map(([, c]: GammaBin) => c)) : 0
);
const lastTs = computed(() => {
  const ts = props.sensor.latest?.timestamp;
  return ts ? new Date(ts).toLocaleTimeString() : "—";
});

const N_CHANNELS = 1024;

function expandBins(bins: GammaBin[]): number[] {
  const dense = new Array(N_CHANNELS).fill(0);
  for (const [bin, count] of bins) {
    if (bin >= 0 && bin < N_CHANNELS) dense[bin] = Math.log1p(count);
  }
  return dense;
}

function initChart(el: HTMLCanvasElement) {
  specChart = new Chart(el, {
    type: "bar",
    data: {
      labels: Array.from({ length: N_CHANNELS }, (_, i) => i),
      datasets: [{
        data: new Array(N_CHANNELS).fill(0),
        backgroundColor: "rgba(0,255,136,0.5)",
        borderColor: "transparent",
        borderWidth: 0,
        barPercentage: 1.0,
        categoryPercentage: 1.0,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: { display: false },
        y: { display: false, min: 0 },
      },
    },
  });
}

function updateChart() {
  if (!specChart) return;
  specChart.data.datasets[0].data = expandBins(gamma.value as GammaBin[]);
  specChart.update("none");
}

watch(gamma, updateChart, { deep: true });

onMounted(() => {
  if (canvas.value) initChart(canvas.value);
});

onUnmounted(() => {
  specChart?.destroy();
  specChart = null;
});
</script>

<style scoped>
.pi-gamma {
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  padding: 8px;
}

.pi-gamma-header {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 5px;
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
}

.dot {
  width: 6px; height: 6px;
  border-radius: 50%;
  background: #333;
  flex-shrink: 0;
}
.dot.live { background: var(--accent-green); box-shadow: 0 0 6px var(--accent-green); }

.name { color: var(--text-default); font-weight: 600; flex: 1; }

.hw-badge {
  font-size: var(--font-size-xxs); font-weight: 700;
  padding: 1px 4px; border-radius: 2px;
  border: 1px solid;
}
.hw-badge.active  { color: var(--accent-green); background: var(--accent-green-soft); border-color: rgba(0,255,136,0.3); }
.hw-badge.dim     { color: var(--text-dim); border-color: #222; }

.ts { color: var(--text-dim); font-size: var(--font-size-xs); }

.spec-wrap {
  height: 50px;
  background: #030303;
  border-radius: var(--radius-sm);
}

.stats {
  display: flex;
  gap: 4px;
  font-family: var(--font-mono);
  font-size: var(--font-size-xs);
  color: var(--text-dim);
  margin-top: 4px;
}
.sep { color: #222; }
</style>

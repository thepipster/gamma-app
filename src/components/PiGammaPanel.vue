<template>
  <div class="pi-gamma">
    <div class="pi-gamma-header">
      <span class="dot" :class="{ live: sensor.connected }" />
      <span class="name">{{ name }}</span>
      <span class="hw-badge" :class="sensor.connected ? 'active' : 'dim'">RC</span>
      <span class="ts">{{ lastTs }}</span>
    </div>

    <canvas ref="canvas" class="spectrum-canvas" />

    <div class="stats">
      <span>{{ binCount }} bins</span>
      <span class="sep">·</span>
      <span>peak {{ peak }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted } from "vue";
import type { PiSensor } from "../composables/usePiSensors";
import type { GammaBin } from "../types/protocol";

const props = defineProps<{ sensor: PiSensor; name: string }>();

const canvas = ref<HTMLCanvasElement | null>(null);

const gamma = computed(() => props.sensor.latest?.gamma ?? []);
const binCount = computed(() => gamma.value.length);
const peak = computed(() =>
  gamma.value.length ? Math.max(...gamma.value.map(([, c]: GammaBin) => c)) : 0
);
const lastTs = computed(() => {
  const ts = props.sensor.latest?.timestamp;
  return ts ? new Date(ts).toLocaleTimeString() : "—";
});

function draw() {
  const el = canvas.value;
  if (!el) return;
  const ctx = el.getContext("2d");
  if (!ctx) return;
  const { width, height } = el;
  ctx.clearRect(0, 0, width, height);
  const bins = gamma.value;
  if (!bins.length) return;
  const maxCount = Math.max(...bins.map(([, c]) => c));
  if (!maxCount) return;
  ctx.fillStyle = "#00ff88";
  for (const [bin, count] of bins) {
    const x = Math.floor((bin / 1024) * width);
    const h = Math.ceil((count / maxCount) * height);
    ctx.fillRect(x, height - h, Math.max(1, Math.ceil(width / 512)), h);
  }
}

watch(gamma, draw, { deep: true });
onMounted(draw);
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

.spectrum-canvas {
  display: block;
  width: 100%;
  height: 50px;
  background: #030303;
  border-radius: var(--radius-sm);
  image-rendering: pixelated;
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

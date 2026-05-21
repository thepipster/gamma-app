<template>
  <div class="gamma-panel">
    <div class="dose-display">
      <span class="label">Dose Rate</span>
      <span class="value" :class="doseClass">{{ doseRateDisplay }}</span>
      <span class="unit">μSv/h</span>
      <span class="total">Total: {{ doseTotalDisplay }} μSv</span>
    </div>
    <div class="spectrum-chart">
      <canvas ref="spectrumCanvas" :width="chartWidth" :height="chartHeight" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, watch, computed } from "vue";
import { useRadiacode } from "../composables/useRadiacode";

const { dose, spectrum } = useRadiacode();
const spectrumCanvas = ref<HTMLCanvasElement | null>(null);
const chartWidth = 512;
const chartHeight = 180;

const ALERT_THRESHOLD_USVH = 1.0;

const doseRateDisplay = computed(() =>
  dose.value ? dose.value.dose_rate_usvh.toFixed(3) : "---"
);
const doseTotalDisplay = computed(() =>
  dose.value ? dose.value.dose_total_usvh.toFixed(4) : "---"
);
const doseClass = computed(() => {
  if (!dose.value) return "inactive";
  return dose.value.dose_rate_usvh >= ALERT_THRESHOLD_USVH ? "alert" : "normal";
});

function drawSpectrum(counts: number[]) {
  const canvas = spectrumCanvas.value;
  if (!canvas) return;
  const ctx = canvas.getContext("2d")!;
  ctx.clearRect(0, 0, chartWidth, chartHeight);
  if (!counts.length) return;

  const maxCount = Math.max(...counts, 1);
  const barWidth = chartWidth / counts.length;

  for (let i = 0; i < counts.length; i++) {
    const h = (counts[i] / maxCount) * chartHeight;
    // Gradient: low energy = green, high energy = yellow → red
    const t = i / counts.length;
    const hue = 120 - t * 120;
    ctx.fillStyle = `hsl(${hue}, 100%, 50%)`;
    ctx.fillRect(i * barWidth, chartHeight - h, Math.max(barWidth, 1), h);
  }
}

watch(spectrum, (s) => {
  if (s) drawSpectrum([...s.counts]);
});
</script>

<style scoped>
.gamma-panel {
  background: #0d0d0d;
  border: 1px solid #333;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.dose-display {
  display: flex;
  align-items: baseline;
  gap: 10px;
  font-family: monospace;
}
.label {
  color: #666;
  font-size: 12px;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}
.value {
  font-size: 32px;
  font-weight: bold;
  line-height: 1;
}
.value.inactive { color: #444; }
.value.normal { color: #00ff88; }
.value.alert {
  color: #ff4444;
  animation: pulse 0.6s infinite alternate;
}
.unit { color: #888; font-size: 14px; }
.total { color: #555; font-size: 12px; margin-left: auto; }
.spectrum-chart canvas {
  display: block;
  width: 100%;
  border-top: 1px solid #222;
  padding-top: 8px;
}
@keyframes pulse {
  from { opacity: 1; }
  to { opacity: 0.4; }
}
</style>

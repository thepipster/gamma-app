<template>
  <div class="pi-rf">
    <div class="pi-rf-header">
      <span class="dot live" />
      <span class="name">{{ name }} RF</span>
      <span class="freq-range">{{ freqRange }}</span>
      <span class="ts">{{ lastTs }}</span>
    </div>
    <canvas ref="canvas" class="waterfall-canvas" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from "vue";
import type { PiSensor } from "../composables/usePiSensors";

const props = defineProps<{ sensor: PiSensor; name: string }>();

const canvas = ref<HTMLCanvasElement | null>(null);

// Ring buffer of rows — each row is one sweep frame's bins (dB values)
const HISTORY = 80;
const rows: Float32Array[] = [];

let ro: ResizeObserver | null = null;
let wBuf = 0;
let hBuf = 0;

function resizeCanvas() {
  const el = canvas.value;
  if (!el) return;
  const dpr = window.devicePixelRatio || 1;
  const rect = el.getBoundingClientRect();
  const w = Math.round(rect.width * dpr);
  const h = Math.round(rect.height * dpr);
  if (w < 4 || h < 4) return;
  if (w === wBuf && h === hBuf) return;
  wBuf = w;
  hBuf = h;
  el.width = w;
  el.height = h;
}

const rf = computed(() => props.sensor.latestRF);

const freqRange = computed(() => {
  const r = rf.value;
  if (!r) return "";
  const lo = (r.start_hz / 1e6).toFixed(0);
  const hi = (r.stop_hz / 1e6).toFixed(0);
  return `${lo}–${hi} MHz`;
});

const lastTs = computed(() => {
  const ts = rf.value?.ts;
  return ts ? new Date(ts).toLocaleTimeString() : "—";
});

// dB range for color mapping
const DB_MIN = -80;
const DB_MAX = -20;

function dbToColor(db: number): [number, number, number] {
  const t = Math.max(0, Math.min(1, (db - DB_MIN) / (DB_MAX - DB_MIN)));
  // blue → cyan → green → yellow → red
  if (t < 0.25) {
    const s = t / 0.25;
    return [0, Math.round(s * 180), Math.round(255 - s * 55)];
  } else if (t < 0.5) {
    const s = (t - 0.25) / 0.25;
    return [0, Math.round(180 + s * 75), Math.round(200 - s * 200)];
  } else if (t < 0.75) {
    const s = (t - 0.5) / 0.25;
    return [Math.round(s * 255), 255, 0];
  } else {
    const s = (t - 0.75) / 0.25;
    return [255, Math.round(255 - s * 255), 0];
  }
}

function draw() {
  const el = canvas.value;
  if (!el || !rows.length) return;
  const ctx = el.getContext("2d");
  if (!ctx) return;

  const W = el.width;
  const H = el.height;
  const rowH = Math.max(1, Math.floor(H / HISTORY));
  const numRows = Math.min(rows.length, HISTORY);

  ctx.clearRect(0, 0, W, H);

  const imgData = ctx.createImageData(W, H);
  const data = imgData.data;

  for (let ri = 0; ri < numRows; ri++) {
    const row = rows[rows.length - numRows + ri];
    const y = ri * rowH;
    for (let x = 0; x < W; x++) {
      const binIdx = Math.floor((x / W) * row.length);
      const db = row[binIdx] ?? DB_MIN;
      const [r, g, b] = dbToColor(db);
      for (let dy = 0; dy < rowH && y + dy < H; dy++) {
        const idx = ((y + dy) * W + x) * 4;
        data[idx] = r; data[idx + 1] = g; data[idx + 2] = b; data[idx + 3] = 255;
      }
    }
  }

  ctx.putImageData(imgData, 0, 0);
}

watch(rf, (frame) => {
  if (!frame?.bins?.length) return;
  rows.push(new Float32Array(frame.bins));
  if (rows.length > HISTORY * 2) rows.splice(0, rows.length - HISTORY);
  draw();
});

onMounted(() => {
  resizeCanvas();
  ro = new ResizeObserver(resizeCanvas);
  if (canvas.value) ro.observe(canvas.value);
  draw();
});

onUnmounted(() => {
  ro?.disconnect();
});
</script>

<style scoped>
.pi-rf {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-lg);
  padding: 8px;
}

.pi-rf-header {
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
.dot.live { background: var(--accent-amber); box-shadow: 0 0 6px var(--accent-amber); }

.name { color: var(--text-default); font-weight: 600; flex: 1; }
.freq-range { color: var(--text-dim); font-size: var(--font-size-xs); }
.ts { color: var(--text-dim); font-size: var(--font-size-xs); }

.waterfall-canvas {
  display: block;
  width: 100%;
  min-height: 80px;
  flex: 1;
  background: #000;
  border-radius: var(--radius-sm);
  image-rendering: pixelated;
}
</style>

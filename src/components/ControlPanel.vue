<template>
  <div class="control-panel">
    <!-- Mode toggle -->
    <div class="mode-toggle">
      <button :class="{ active: !sweeping }" @click="goFixed">Fixed</button>
      <button :class="{ active: sweeping }" @click="goSweep">Sweep</button>
    </div>

    <!-- Fixed mode -->
    <template v-if="!sweeping">
      <label class="control-group">
        <span class="control-label">Center</span>
        <input
          v-model.number="centerMHz"
          type="number" step="0.1" min="1" max="6000"
          class="freq-input"
          @change="applyCenter"
          @keydown.enter.prevent="applyCenter"
        />
        <span class="control-unit">MHz</span>
      </label>
      <label class="control-group">
        <span class="control-label">Span</span>
        <input
          v-model.number="spanMHz"
          type="number" step="0.1" min="0.1" max="6000"
          class="freq-input"
          :class="{ invalid: spanMHz <= 0 }"
          @change="applySpan"
          @keydown.enter.prevent="applySpan"
        />
        <span class="control-unit">MHz</span>
      </label>
      <button class="action-btn" @click="maxSpan" title="Set maximum span for connected device">Max</button>
      <span class="info-label">{{ fixedRangeLabel }}</span>
    </template>

    <!-- Sweep mode -->
    <template v-else>
      <label class="control-group">
        <span class="control-label">Start</span>
        <input
          v-model.number="sweepStartMHz"
          type="number" step="1" min="1" max="5999"
          class="freq-input"
          :class="{ invalid: !sweepValid }"
          @change="applySweep"
          @keydown.enter.prevent="applySweep"
        />
        <span class="control-unit">MHz</span>
      </label>
      <label class="control-group">
        <span class="control-label">Stop</span>
        <input
          v-model.number="sweepStopMHz"
          type="number" step="1" min="2" max="6000"
          class="freq-input"
          :class="{ invalid: !sweepValid }"
          @change="applySweep"
          @keydown.enter.prevent="applySweep"
        />
        <span class="control-unit">MHz</span>
      </label>
      <span v-if="sweepValid" class="info-label">{{ sweepInfoLabel }}</span>
      <span v-else class="error-label">stop must be &gt; start</span>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch } from "vue";
import { useHackRF } from "../composables/useHackRF";
import { useDeviceStatus } from "../composables/useDeviceStatus";

const { setFrequency, setSampleRate, enableSweep, disableSweep, latestFrame, wsStatus } = useHackRF();
const { hackrfMaxRate } = useDeviceStatus();

const sweeping = ref(true);   // start in sweep mode

// Fixed mode state
const centerMHz = ref(1500);
const spanMHz = ref(8);

// Sweep mode state — default 1–2 GHz
const sweepStartMHz = ref(1000);
const sweepStopMHz = ref(2000);

// ── Fixed mode ────────────────────────────────────────────────────────────────

const fixedRangeLabel = computed(() => {
  const start = centerMHz.value - spanMHz.value / 2;
  const stop = centerMHz.value + spanMHz.value / 2;
  return `${start.toFixed(3)} – ${stop.toFixed(3)} MHz`;
});

function applyCenter() {
  setFrequency(Math.round(centerMHz.value * 1e6));
}

function applySpan() {
  if (spanMHz.value > 0) setSampleRate(Math.round(spanMHz.value * 1e6));
}

function maxSpan() {
  spanMHz.value = parseFloat((hackrfMaxRate.value / 1e6).toFixed(3));
  setSampleRate(hackrfMaxRate.value);
}

// ── Sweep mode ────────────────────────────────────────────────────────────────

const sweepValid = computed(() => sweepStopMHz.value > sweepStartMHz.value);

const sweepInfoLabel = computed(() => {
  const spanMHzVal = sweepStopMHz.value - sweepStartMHz.value;
  const spanHz = spanMHzVal * 1e6;
  const nHops = Math.ceil(spanHz / hackrfMaxRate.value);
  return `${spanMHzVal.toFixed(1)} MHz · ${nHops} hop${nHops === 1 ? "" : "s"}`;
});

function applySweep() {
  if (!sweepValid.value) return;
  enableSweep(
    Math.round(sweepStartMHz.value * 1e6),
    Math.round(sweepStopMHz.value * 1e6),
  );
}

// ── Mode switching ────────────────────────────────────────────────────────────

function goFixed() {
  if (!sweeping.value) return;
  sweeping.value = false;
  disableSweep();
  setFrequency(Math.round(centerMHz.value * 1e6));
  setSampleRate(Math.round(spanMHz.value * 1e6));
}

function goSweep() {
  if (sweeping.value) return;
  // Pre-fill sweep range from current fixed view if not yet set by user.
  const frame = latestFrame.value;
  if (frame && sweepStartMHz.value === sweepStopMHz.value) {
    const halfMHz = frame.sample_rate_hz / 2e6;
    const cMHz = frame.center_freq_hz / 1e6;
    sweepStartMHz.value = Math.round(cMHz - halfMHz);
    sweepStopMHz.value = Math.round(cMHz + halfMHz);
  }
  sweeping.value = true;
  applySweep();
}

// ── Boot / sync ───────────────────────────────────────────────────────────────

// Send sweep or fixed defaults as soon as the WebSocket connects.
const stopConnectWatch = watch(wsStatus, (status) => {
  if (status !== "connected") return;
  stopConnectWatch();
  if (sweeping.value) {
    applySweep();
  } else {
    setFrequency(Math.round(centerMHz.value * 1e6));
    setSampleRate(Math.round(spanMHz.value * 1e6));
  }
});

// Sync fixed controls from the first received frame (reflects hardware clamping).
const stopFrameWatch = watch(latestFrame, (frame) => {
  if (!frame || frame.sweep_mode) return;
  centerMHz.value = parseFloat((frame.center_freq_hz / 1e6).toFixed(3));
  spanMHz.value = parseFloat((frame.sample_rate_hz / 1e6).toFixed(3));
  stopFrameWatch();
});
</script>

<style scoped>
.control-panel {
  display: flex;
  align-items: center;
  gap: 8px;
}

.mode-toggle {
  display: flex;
  border: 1px solid #2a2a2a;
  border-radius: 3px;
  overflow: hidden;
  flex-shrink: 0;
}

.mode-toggle button {
  padding: 3px 10px;
  font-size: 11px;
  font-family: monospace;
  background: #111;
  color: #555;
  border: none;
  cursor: pointer;
  transition: background 0.1s, color 0.1s;
}

.mode-toggle button + button {
  border-left: 1px solid #2a2a2a;
}

.mode-toggle button.active {
  background: #002a1a;
  color: #00c864;
}

.mode-toggle button:hover:not(.active) {
  background: #1a1a1a;
  color: #888;
}

.control-group {
  display: flex;
  align-items: center;
  gap: 5px;
  font-family: monospace;
}

.control-label {
  color: #555;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  white-space: nowrap;
  font-size: 10px;
}

.freq-input {
  width: 80px;
  background: #1a1a1a;
  border: 1px solid #333;
  color: #ccc;
  padding: 3px 6px;
  font-family: monospace;
  font-size: 13px;
  border-radius: 2px;
  -moz-appearance: textfield;
  transition: border-color 0.1s;
}

.freq-input::-webkit-inner-spin-button,
.freq-input::-webkit-outer-spin-button {
  opacity: 0.4;
}

.freq-input:focus {
  outline: none;
  border-color: #555;
}

.freq-input.invalid {
  border-color: #662222;
  color: #cc4444;
}

.control-unit {
  color: #444;
  font-size: 11px;
}

.action-btn {
  padding: 3px 10px;
  font-size: 11px;
  font-family: monospace;
  background: #1a1a1a;
  color: #888;
  border: 1px solid #333;
  border-radius: 2px;
  cursor: pointer;
  transition: background 0.1s, color 0.1s;
}

.action-btn:hover {
  background: #222;
  color: #00c864;
  border-color: #00c864;
}

.info-label {
  color: #3a3a3a;
  font-size: 11px;
  font-family: monospace;
  white-space: nowrap;
}

.error-label {
  color: #773333;
  font-size: 11px;
  font-family: monospace;
  white-space: nowrap;
}
</style>

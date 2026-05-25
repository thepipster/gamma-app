<template>
  <div class="status-bar">

    <!-- SDR (HackRF / RTL-SDR / etc.) -->
    <div class="status-item" :class="rfClass">
      <span class="dot" />
      <span class="device-name">{{ hackrfName }}</span>
      <span class="mode-badge" :class="hackrfMode">{{ modeBadgeText(hackrfMode) }}</span>
      <span v-if="rfActive" class="detail">{{ frameCount }} fps</span>
    </div>

    <!-- Radiacode -->
    <div class="status-item" :class="gammaClass">
      <span class="dot" />
      <span class="device-name">Radiacode</span>
      <span class="mode-badge" :class="radiacodeMode">{{ modeBadgeText(radiacodeMode) }}</span>
      <span v-if="gammaActive" class="detail">{{ dose!.dose_rate_usvh.toFixed(3) }} μSv/h</span>
    </div>

    <!-- Pi sensors -->
    <div class="status-item" :class="piClass">
      <span class="dot" />
      <span>Pi: {{ piStatusText }}</span>
    </div>

    <!-- Backend -->
    <div class="status-item" :class="backendClass">
      <span class="dot" />
      <span>Backend: {{ backendStatusText }}</span>
    </div>

    <!-- Find Hardware button -->
    <button
      class="scan-btn"
      :class="{ scanning }"
      :disabled="scanning || wsOffline"
      @click="scanHardware"
      title="Attempt to detect plugged-in hardware"
    >
      <span class="scan-icon">{{ scanning ? "⟳" : "⊕" }}</span>
      {{ scanning ? "Scanning…" : "Find Hardware" }}
    </button>

    <span class="version">v{{ appVersion }}</span>
  </div>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { useHackRF } from "../composables/useHackRF";
import { useRadiacode } from "../composables/useRadiacode";
import { useDeviceStatus, type HardwareMode } from "../composables/useDeviceStatus";
import { usePiSensors } from "../composables/usePiSensors";

const { wsStatus: rfWsStatus, latestFrame, frameCount } = useHackRF();
const { dose } = useRadiacode();
const { hackrfMode, hackrfName, radiacodeMode, scanning, scanHardware } = useDeviceStatus();
const { connectedCount: piCount, sensorList: piSensors } = usePiSensors();

const appVersion = __APP_VERSION__;

const rfActive = computed(() => latestFrame.value !== null);
const gammaActive = computed(() => dose.value !== null);
const wsOffline = computed(() => rfWsStatus.value !== "connected");

function modeBadgeText(mode: HardwareMode): string {
  if (mode === "hardware") return "LIVE";
  if (mode === "unavailable") return "NONE";
  return "···";
}

const piClass = computed(() => (piCount.value > 0 ? "active" : "inactive"));
const piStatusText = computed(() => {
  if (piCount.value === 0) {
    return piSensors.value.length > 0 ? "offline" : "none";
  }
  const replaying = piSensors.value.some((s) => s.replaying);
  return `${piCount.value} online${replaying ? " · replaying" : ""}`;
});

const rfClass = computed(() => (rfActive.value ? "active" : "inactive"));
const gammaClass = computed(() => (gammaActive.value ? "active" : "inactive"));
const backendClass = computed(() =>
  rfWsStatus.value === "connected" ? "active" : "inactive"
);

const backendStatusText = computed(() =>
  rfWsStatus.value === "connected" ? "running" : rfWsStatus.value
);
</script>

<style scoped>
.status-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 14px;
  background: color-mix(in srgb, var(--bg-shell), #000 12%);
  border-top: 1px solid var(--border-default);
  font-size: var(--font-size-sm);
  font-family: var(--font-mono);
  min-width: 0;
}
.status-item {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 24px;
  padding: 3px 8px;
  background: var(--surface-0);
  border: 1px solid var(--border-subtle);
  border-radius: 999px;
  white-space: nowrap;
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.active .dot {
  background: #00ff88;
  box-shadow: 0 0 5px #00ff88;
}
.inactive .dot { background: #687176; }
.active { color: var(--text-strong); }
.inactive { color: var(--text-dim); }

.device-name { color: var(--text-default); }

.mode-badge {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: var(--font-size-xs);
  font-weight: 700;
  letter-spacing: var(--letter-spaced-md);
}
.mode-badge.hardware {
  background: var(--accent-green-soft);
  color: var(--accent-green);
  border: 1px solid rgba(0, 255, 136, 0.35);
}
.mode-badge.unavailable {
  background: rgba(255, 60, 60, 0.08);
  color: #ff4444;
  border: 1px solid rgba(255, 60, 60, 0.25);
}
.mode-badge.unknown {
  background: transparent;
  color: var(--text-dim);
  border: 1px solid #333;
}

.detail { color: var(--text-muted); }

.scan-btn {
  display: flex;
  align-items: center;
  gap: 5px;
  min-height: 30px;
  padding: 4px 11px;
  background: var(--surface-1);
  border: 1px solid var(--border-default);
  border-radius: var(--radius-md);
  color: var(--text-default);
  font-family: var(--font-mono);
  font-size: var(--font-size-sm);
  cursor: pointer;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}

.scan-btn:hover:not(:disabled) {
  background: var(--accent-green-soft);
  border-color: var(--accent-green);
  color: var(--accent-green);
}
.scan-btn.scanning {
  border-color: #ffa000;
  color: #ffa000;
}

.scan-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.scan-icon {
  font-size: var(--font-size-lg);
  line-height: 1;
}
.scan-btn.scanning .scan-icon {
  display: inline-block;
  animation: spin 1s linear infinite;
}

.sim-icon {
  font-size: var(--font-size-md);
  line-height: 1;
}

.version { margin-left: auto; color: var(--text-faint); }

@keyframes spin {
  to { transform: rotate(360deg); }
}
</style>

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

    <!-- Backend -->
    <div class="status-item" :class="backendClass">
      <span class="dot" />
      <span>Backend: {{ backendStatusText }}</span>
    </div>

    <!-- Simulate button -->
    <button
      class="sim-btn"
      :class="{ active: anyMock, unavailable: anyUnavailable }"
      :disabled="wsOffline || allHardware"
      @click="enableMock"
      title="Stream simulated data (no hardware required)"
    >
      <span class="sim-icon">⚗</span>
      {{ anyMock ? "Simulating" : "Simulate" }}
    </button>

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

const { wsStatus: rfWsStatus, latestFrame, frameCount } = useHackRF();
const { dose } = useRadiacode();
const { hackrfMode, hackrfName, radiacodeMode, scanning, scanHardware, enableMock } = useDeviceStatus();

const appVersion = __APP_VERSION__;

const rfActive = computed(() => latestFrame.value !== null);
const gammaActive = computed(() => dose.value !== null);
const wsOffline = computed(() => rfWsStatus.value !== "connected");

const anyMock = computed(
  () => hackrfMode.value === "mock" || radiacodeMode.value === "mock"
);
const anyUnavailable = computed(
  () => hackrfMode.value === "unavailable" || radiacodeMode.value === "unavailable"
);
const allHardware = computed(
  () => hackrfMode.value === "hardware" && radiacodeMode.value === "hardware"
);

function modeBadgeText(mode: HardwareMode): string {
  if (mode === "hardware") return "LIVE";
  if (mode === "mock") return "SIM";
  if (mode === "unavailable") return "NONE";
  return "···";
}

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
  gap: 20px;
  padding: 5px 14px;
  background: #080808;
  border-top: 1px solid #1e1e1e;
  font-size: 11px;
  font-family: monospace;
}
.status-item {
  display: flex;
  align-items: center;
  gap: 6px;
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
.inactive .dot { background: #555; }
.active { color: #aaa; }
.inactive { color: #444; }

.device-name { color: #888; }

.mode-badge {
  padding: 1px 5px;
  border-radius: 3px;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.06em;
}
.mode-badge.hardware {
  background: rgba(0, 255, 136, 0.15);
  color: #00ff88;
  border: 1px solid rgba(0, 255, 136, 0.35);
}
.mode-badge.mock {
  background: rgba(255, 160, 0, 0.12);
  color: #ffa000;
  border: 1px solid rgba(255, 160, 0, 0.3);
}
.mode-badge.unavailable {
  background: rgba(255, 60, 60, 0.08);
  color: #ff4444;
  border: 1px solid rgba(255, 60, 60, 0.25);
}
.mode-badge.unknown {
  background: transparent;
  color: #444;
  border: 1px solid #333;
}

.detail { color: #555; }

/* Shared button base */
.sim-btn,
.scan-btn {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  background: #141414;
  border: 1px solid #333;
  border-radius: 3px;
  color: #888;
  font-family: monospace;
  font-size: 11px;
  cursor: pointer;
  transition: border-color 0.15s, color 0.15s;
}
.scan-btn { margin-left: 0; }

.sim-btn:hover:not(:disabled) {
  border-color: #ffa000;
  color: #ffa000;
}
.sim-btn.unavailable:not(:disabled) {
  border-color: rgba(255, 160, 0, 0.4);
  color: #cc8800;
}
.sim-btn.active {
  border-color: rgba(255, 160, 0, 0.5);
  color: #ffa000;
  background: rgba(255, 160, 0, 0.06);
}

.scan-btn:hover:not(:disabled) {
  border-color: #00ff88;
  color: #00ff88;
}
.scan-btn.scanning {
  border-color: #ffa000;
  color: #ffa000;
}

.sim-btn:disabled,
.scan-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.scan-icon {
  font-size: 13px;
  line-height: 1;
}
.scan-btn.scanning .scan-icon {
  display: inline-block;
  animation: spin 1s linear infinite;
}

.sim-icon {
  font-size: 12px;
  line-height: 1;
}

.version { margin-left: auto; color: #2a2a2a; }

@keyframes spin {
  to { transform: rotate(360deg); }
}
</style>

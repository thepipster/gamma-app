import { ref, computed, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type {
  PiSensorDataMessage,
  PiStatusMessage,
  PiRfDataMessage,
  PiSensorFrame,
  PiRfFrame,
  PiSensors,
} from "../types/protocol";

const WS_URL = "ws://localhost:8765";

function normalizeSensors(sensors?: Partial<PiSensors> | null): PiSensors {
  return {
    radiacode: Boolean(sensors?.radiacode),
    pressure: Boolean(sensors?.pressure),
    hackrf: Boolean(sensors?.hackrf),
    magnetic: Boolean(sensors?.magnetic),
    bme680: Boolean(sensors?.bme680),
  };
}

export interface PiSensor {
  sensor_id: number;
  hostname: string;
  connected: boolean;
  replaying: boolean;
  replay_count: number;
  replay_received: number;
  last_seen_ms: number | null;
  sensors: PiSensors;
  latest: PiSensorFrame | null;
  latestRF: PiRfFrame | null;
}

function hasGammaSignal(frame: PiSensorFrame | null | undefined): boolean {
  if (!frame) return false;
  if ((frame.dose_rate_usvh ?? 0) > 0) return true;
  if ((frame.count_rate_cps ?? 0) > 0) return true;
  return frame.gamma.some(([, count]) => count > 0);
}

function hasPressureSignal(frame: PiSensorFrame | null | undefined): boolean {
  return typeof frame?.pressure === "number" && Number.isFinite(frame.pressure) && frame.pressure > 0;
}

function hasMagneticSignal(frame: PiSensorFrame | null | undefined): boolean {
  if (!frame) return false;
  return [frame.mag_x, frame.mag_y, frame.mag_z]
    .some((v) => typeof v === "number" && Number.isFinite(v) && v !== 0);
}

function hasBme680Signal(frame: PiSensorFrame | null | undefined): boolean {
  if (!frame) return false;
  return (
    (typeof frame.temp === "number" && Number.isFinite(frame.temp)) ||
    (typeof frame.humidity === "number" && Number.isFinite(frame.humidity)) ||
    (typeof frame.gas_resistance === "number" &&
      Number.isFinite(frame.gas_resistance))
  );
}

function mergeDisplayGamma(
  incoming: PiSensorFrame,
  previous: PiSensorFrame | null,
): PiSensorFrame {
  if (hasGammaSignal(incoming) || !hasGammaSignal(previous)) {
    return incoming;
  }

  return {
    ...incoming,
    gamma: previous?.gamma ?? incoming.gamma,
    dose_rate_usvh: previous?.dose_rate_usvh,
    count_rate_cps: previous?.count_rate_cps,
    a0: previous?.a0,
    a1: previous?.a1,
    a2: previous?.a2,
    n_channels: previous?.n_channels,
  };
}

export function usePiSensors() {
  const sensors = ref<Map<number, PiSensor>>(new Map());
  const { onMessage } = useWebSocket(WS_URL);

  onMessage((raw) => {
    const msg = raw as { type: string };

    if (msg.type === "pi_status") {
      const m = msg as unknown as PiStatusMessage;
      const existing = sensors.value.get(m.sensor_id);
      const updated: PiSensor = {
        sensor_id: m.sensor_id,
        hostname: m.hostname,
        connected: m.connected,
        replaying: m.replaying,
        replay_count: m.replay_count ?? existing?.replay_count ?? 0,
        replay_received: m.replaying ? (existing?.replay_received ?? 0) : 0,
        last_seen_ms: m.last_seen_ms ?? existing?.last_seen_ms ?? null,
        sensors: normalizeSensors(m.sensors ?? existing?.sensors),
        latest: existing?.latest ?? null,
        latestRF: existing?.latestRF ?? null,
      };
      sensors.value = new Map(sensors.value).set(m.sensor_id, updated);
    }

    if (msg.type === "pi_sensor_data") {
      const m = msg as unknown as PiSensorDataMessage;
      const existing = sensors.value.get(m.sensor_id);
      const base = existing ?? {
        sensor_id: m.sensor_id,
        hostname: m.hostname,
        connected: true,
        replaying: false,
        replay_count: 0,
        replay_received: 0,
        last_seen_ms: null,
        sensors: normalizeSensors(),
        latest: null,
        latestRF: null,
      };
      const latest = mergeDisplayGamma(m.data, base.latest);
      sensors.value = new Map(sensors.value).set(m.sensor_id, {
        ...base,
        hostname: m.hostname || base.hostname,
        connected: true,
        sensors: {
          ...normalizeSensors(base.sensors),
          radiacode: base.sensors.radiacode ||
            hasGammaSignal(m.data) || m.data.gamma.length > 0,
          pressure: base.sensors.pressure || hasPressureSignal(m.data),
          magnetic: Boolean(base.sensors.magnetic) ||
            hasMagneticSignal(m.data),
          bme680: Boolean(base.sensors.bme680) || hasBme680Signal(m.data),
        },
        latest,
        last_seen_ms: m.last_seen_ms ?? m.data.timestamp ?? Date.now(),
        replay_received: m.is_replay
          ? base.replay_received + 1
          : base.replay_received,
      });
    }

    if (msg.type === "pi_rf_data") {
      const m = msg as unknown as PiRfDataMessage;
      const existing = sensors.value.get(m.sensor_id);
      const base = existing ?? {
        sensor_id: m.sensor_id,
        hostname: m.hostname,
        connected: true,
        replaying: false,
        replay_count: 0,
        replay_received: 0,
        last_seen_ms: null,
        sensors: { ...normalizeSensors(), hackrf: true },
        latest: null,
        latestRF: null,
      };
      sensors.value = new Map(sensors.value).set(m.sensor_id, {
        ...base,
        hostname: m.hostname || base.hostname,
        connected: true,
        sensors: { ...normalizeSensors(base.sensors), hackrf: true },
        latestRF: m.data,
        last_seen_ms: m.last_seen_ms ?? m.data.ts ?? Date.now(),
      });
    }
  });

  const connectedCount = computed(() => {
    let n = 0;
    for (const s of sensors.value.values()) if (s.connected) n++;
    return n;
  });

  const sensorList = computed(() =>
    Array.from(sensors.value.values()).sort((a, b) => a.sensor_id - b.sensor_id)
  );

  return { sensors: readonly(sensors), sensorList, connectedCount };
}

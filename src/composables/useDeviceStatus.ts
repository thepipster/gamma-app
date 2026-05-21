import { ref, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type { DeviceStatusMessage } from "../types/protocol";

export type HardwareMode = "mock" | "hardware" | "unavailable" | "unknown";

const WS_URL = "ws://localhost:8765";

export function useDeviceStatus() {
  const ws = useWebSocket(WS_URL);
  const hackrfMode = ref<HardwareMode>("unknown");
  const hackrfName = ref<string>("SDR");
  const hackrfMaxRate = ref<number>(20_000_000);
  const radiacodeMode = ref<HardwareMode>("unknown");
  const scanning = ref(false);
  let scanTimeout: ReturnType<typeof setTimeout> | null = null;

  ws.onMessage((raw) => {
    const msg = raw as { type: string };
    if (msg.type === "device_status") {
      const s = msg as DeviceStatusMessage;
      if (s.device === "hackrf") {
        hackrfMode.value = s.mode;
        if (s.name) hackrfName.value = s.name;
        if (s.max_sample_rate_hz) hackrfMaxRate.value = s.max_sample_rate_hz;
      } else if (s.device === "radiacode") {
        radiacodeMode.value = s.mode;
      }
      if (scanning.value) {
        scanning.value = false;
        if (scanTimeout) { clearTimeout(scanTimeout); scanTimeout = null; }
      }
    }
  });

  function scanHardware() {
    scanning.value = true;
    ws.send({ type: "scan_hardware" });
    scanTimeout = setTimeout(() => { scanning.value = false; }, 8000);
  }

  function enableMock() {
    ws.send({ type: "enable_mock" });
  }

  return {
    hackrfMode: readonly(hackrfMode),
    hackrfName: readonly(hackrfName),
    hackrfMaxRate: readonly(hackrfMaxRate),
    radiacodeMode: readonly(radiacodeMode),
    scanning: readonly(scanning),
    scanHardware,
    enableMock,
  };
}

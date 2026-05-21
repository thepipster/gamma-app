import { ref, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type { GammaDoseMessage, GammaSpectrumMessage } from "../types/protocol";

const WS_URL = "ws://localhost:8765";

export function useRadiacode() {
  const ws = useWebSocket(WS_URL);
  const dose = ref<GammaDoseMessage | null>(null);
  const spectrum = ref<GammaSpectrumMessage | null>(null);

  ws.onMessage((raw) => {
    const msg = raw as { type: string };
    if (msg.type === "gamma_dose") {
      dose.value = msg as GammaDoseMessage;
    } else if (msg.type === "gamma_spectrum") {
      spectrum.value = msg as GammaSpectrumMessage;
    }
  });

  return {
    wsStatus: ws.status,
    dose: readonly(dose),
    spectrum: readonly(spectrum),
  };
}

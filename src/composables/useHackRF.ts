import { ref, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type {
  RfFftFrame,
  SetFrequencyCommand,
  SetSampleRateCommand,
  SetSweepCommand,
} from "../types/protocol";

const WS_URL = "ws://localhost:8765";

export function useHackRF() {
  const ws = useWebSocket(WS_URL);
  const latestFrame = ref<RfFftFrame | null>(null);
  const frameCount = ref(0);

  ws.onMessage((raw) => {
    const msg = raw as { type: string };
    if (msg.type === "rf_fft") {
      latestFrame.value = msg as RfFftFrame;
      frameCount.value++;
    }
  });

  function setFrequency(freq_hz: number) {
    const cmd: SetFrequencyCommand = { type: "set_frequency", freq_hz };
    ws.send(cmd);
  }

  function setSampleRate(rate_hz: number) {
    const cmd: SetSampleRateCommand = { type: "set_sample_rate", rate_hz };
    ws.send(cmd);
  }

  function enableSweep(start_hz: number, stop_hz: number) {
    const cmd: SetSweepCommand = { type: "set_sweep", enabled: true, start_hz, stop_hz };
    ws.send(cmd);
  }

  function disableSweep() {
    const cmd: SetSweepCommand = { type: "set_sweep", enabled: false };
    ws.send(cmd);
  }

  return {
    wsStatus: ws.status,
    latestFrame: readonly(latestFrame),
    frameCount: readonly(frameCount),
    setFrequency,
    setSampleRate,
    enableSweep,
    disableSweep,
  };
}

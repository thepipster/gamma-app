import { ref, readonly } from "vue";
import { useWebSocket } from "./useWebSocket";
import type {
  RfFftFrame,
  SamplesSavedMessage,
  CapturesListMessage,
  CaptureInfo,
  SetFrequencyCommand,
  SetSampleRateCommand,
  SetSweepCommand,
  SaveSamplesCommand,
  ListCapturesCommand,
  DeleteCaptureCommand,
} from "../types/protocol";

const WS_URL = "ws://localhost:8765";

export interface SaveResult {
  freqHz: number;
  filename: string;
  nFrames: number;
  durationS: number;
  error?: string;
}

export function useHackRF() {
  const ws = useWebSocket(WS_URL);
  const latestFrame = ref<RfFftFrame | null>(null);
  const frameCount = ref(0);
  const lastSave = ref<SaveResult | null>(null);
  const captures = ref<CaptureInfo[]>([]);

  ws.onMessage((raw) => {
    const msg = raw as { type: string };
    if (msg.type === "rf_fft") {
      latestFrame.value = msg as RfFftFrame;
      frameCount.value++;
    } else if (msg.type === "samples_saved") {
      const s = msg as SamplesSavedMessage;
      lastSave.value = {
        freqHz: s.anomaly_freq_hz,
        filename: s.filename ?? "",
        nFrames: s.n_frames ?? 0,
        durationS: s.duration_s ?? 0,
        error: s.error,
      };
    } else if (msg.type === "captures_list") {
      captures.value = (msg as CapturesListMessage).captures;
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

  function saveSamples(anomaly_freq_hz: number, label?: string) {
    const cmd: SaveSamplesCommand = { type: "save_samples", anomaly_freq_hz, label };
    ws.send(cmd);
  }

  function listCaptures() {
    const cmd: ListCapturesCommand = { type: "list_captures" };
    ws.send(cmd);
  }

  function deleteCapture(filename: string) {
    const cmd: DeleteCaptureCommand = { type: "delete_capture", filename };
    ws.send(cmd);
  }

  return {
    wsStatus: ws.status,
    latestFrame: readonly(latestFrame),
    frameCount: readonly(frameCount),
    lastSave: readonly(lastSave),
    captures: readonly(captures),
    setFrequency,
    setSampleRate,
    enableSweep,
    disableSweep,
    saveSamples,
    listCaptures,
    deleteCapture,
  };
}

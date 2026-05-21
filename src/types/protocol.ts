// WebSocket message shapes exchanged with the Python backend

// === Server → Client ===

export interface RfFftFrame {
  type: "rf_fft";
  ts: number;
  center_freq_hz: number;
  sample_rate_hz: number;
  bins: number[];
  len: number;
  sweep_mode?: boolean;
  n_hops?: number;
}

export interface GammaDoseMessage {
  type: "gamma_dose";
  ts: number;
  dose_rate_usvh: number;
  count_rate: number;        // counts per second
  dose_total_usvh: number;
}

export interface GammaSpectrumMessage {
  type: "gamma_spectrum";
  ts: number;
  channels: number;
  counts: number[];
  // Quadratic energy calibration: keV = a0 + a1*channel + a2*channel²
  a0: number;
  a1: number;
  a2: number;
  duration_s: number;        // accumulation time for this spectrum
}

export interface DeviceStatusMessage {
  type: "device_status";
  device: "hackrf" | "radiacode";
  mode: "mock" | "hardware" | "unavailable";
  name?: string;
  max_sample_rate_hz?: number;
}

export type ServerMessage = RfFftFrame | GammaDoseMessage | GammaSpectrumMessage | DeviceStatusMessage;

// === Client → Server ===

export interface SetFrequencyCommand {
  type: "set_frequency";
  freq_hz: number;
}

export interface SetSampleRateCommand {
  type: "set_sample_rate";
  rate_hz: number;
}

export interface SubscribeCommand {
  type: "subscribe";
  streams: Array<"rf_fft" | "gamma_dose" | "gamma_spectrum" | "device_status">;
}

export interface ScanHardwareCommand {
  type: "scan_hardware";
}

export interface EnableMockCommand {
  type: "enable_mock";
}

export interface SetSweepCommand {
  type: "set_sweep";
  enabled: boolean;
  start_hz?: number;
  stop_hz?: number;
}

export type ClientCommand =
  | SetFrequencyCommand
  | SetSampleRateCommand
  | SetSweepCommand
  | SubscribeCommand
  | ScanHardwareCommand
  | EnableMockCommand;

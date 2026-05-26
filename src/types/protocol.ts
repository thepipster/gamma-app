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
  mode: "hardware" | "unavailable";
  name?: string;
  max_sample_rate_hz?: number;
}

export interface SamplesSavedMessage {
  type: "samples_saved";
  filename?: string;
  filepath?: string;
  anomaly_freq_hz: number;
  center_freq_hz?: number;
  sample_rate_hz?: number;
  n_frames?: number;
  duration_s?: number;
  error?: string;
}

export interface CaptureInfo {
  filename: string;
  freq_hz: number;
  unix_ts: number;
  size_bytes: number;
}

export interface CapturesListMessage {
  type: "captures_list";
  captures: CaptureInfo[];
}

export interface GammaSavedMessage {
  type: "gamma_saved";
  filename?: string;
  n_frames?: number;
  duration_s?: number;
  error?: string;
}

// Pi sensor frame: [channel_index, count] pairs (sparse)
export type GammaBin = [number, number];

export interface PiSensorFrame {
  srcId: number;
  timestamp: number;         // Unix ms
  pressure: number;          // kPa
  humidity?: number;         // % RH (BME680)
  temp?: number;             // °C (BME680)
  gas_resistance?: number;   // Ω (BME680 VOC indicator)
  mag_x?: number;
  mag_y?: number;
  mag_z?: number;
  gamma: GammaBin[];
  // Radiacode live fields (present when hardware is connected)
  dose_rate_usvh?: number;
  count_rate_cps?: number;
  duration_s?: number;
  a0?: number;               // energy calibration: keV = a0 + a1*ch + a2*ch²
  a1?: number;
  a2?: number;
  n_channels?: number;
}

export interface PiSensorDataMessage {
  type: "pi_sensor_data";
  sensor_id: number;
  hostname: string;
  is_replay: boolean;
  last_seen_ms?: number;
  data: PiSensorFrame;
}

export interface PiSensors {
  radiacode: boolean;
  pressure: boolean;
  hackrf: boolean;
  magnetic?: boolean;
  bme680?: boolean;
}

export interface PiRfFrame {
  ts: number;
  start_hz: number;
  stop_hz: number;
  bins: number[];
  len: number;
}

export interface PiRfDataMessage {
  type: "pi_rf_data";
  sensor_id: number;
  hostname: string;
  last_seen_ms?: number;
  data: PiRfFrame;
}

export interface PiStatusMessage {
  type: "pi_status";
  sensor_id: number;
  hostname: string;
  connected: boolean;
  replaying: boolean;
  replay_count?: number;
  last_seen_ms?: number;
  sensors: PiSensors;
}

// ── Gamma spectrum sub-object (shared by local gamma and Pi frames) ───────────

export interface GammaSpectrum {
  counts: number[];
  n_channels: number;
  a0: number;
  a1: number;
  a2: number;
  duration_s: number;
}

/** Standalone spectrum snapshot stored in gamma_local_spectrum sensor key. */
export interface GammaSpectrumSnapshot extends GammaSpectrum {
  ts: number;
}

// ── Anomaly events ────────────────────────────────────────────────────────────

export interface AnomalyEventSummary {
  id: string;
  ts: number;                       // Unix seconds
  trigger_type: string;             // e.g. "gamma_local", "rf_local", "pressure_pi"
  trigger_source: string;           // "local" or Pi hostname
  trigger_value: number;
  trigger_baseline: number;
  trigger_sigma: number;
  triggered_modalities: string[];   // all sensors anomalous at the same moment
  sensor_count: number;             // how many sensor buffers have data
}

export interface AnomalyEventMessage extends AnomalyEventSummary {
  type: "anomaly_event";
}

export interface AnomalyListMessage {
  type: "anomaly_list";
  events: AnomalyEventSummary[];
}

export interface AnomalyDetailSensorEntry {
  ts: number;
  // gamma_local / pi gamma
  dose_rate_usvh?: number;
  count_rate_cps?: number;
  spectrum?: GammaSpectrum;
  // rf_local / rf_local_bins
  peak_db?: number;
  mean_db?: number;
  center_freq_hz?: number;
  sample_rate_hz?: number;
  bins?: number[];
  // pi-specific
  pressure?: number;
  humidity?: number;
  temp?: number;
  gas_resistance?: number;
  mag_x?: number;
  mag_y?: number;
  mag_z?: number;
}

export interface AnomalyDetailMessage {
  type: "anomaly_detail";
  id: string;
  ts: number;
  trigger_type: string;
  trigger_source: string;
  trigger_value: number;
  trigger_baseline: number;
  trigger_sigma: number;
  triggered_modalities: string[];
  pi_sensor_id?: number | null;
  sensors: {
    gamma_local?: AnomalyDetailSensorEntry[];
    gamma_local_spectrum?: GammaSpectrumSnapshot[];
    rf_local?: AnomalyDetailSensorEntry[];
    rf_local_bins?: AnomalyDetailSensorEntry[];
    [key: string]: AnomalyDetailSensorEntry[] | GammaSpectrumSnapshot[] | undefined;
  };
}

export type ServerMessage =
  | RfFftFrame
  | GammaDoseMessage
  | GammaSpectrumMessage
  | DeviceStatusMessage
  | SamplesSavedMessage
  | CapturesListMessage
  | GammaSavedMessage
  | PiSensorDataMessage
  | PiRfDataMessage
  | PiStatusMessage
  | AnomalyEventMessage
  | AnomalyListMessage
  | AnomalyDetailMessage;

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

export interface SetSweepCommand {
  type: "set_sweep";
  enabled: boolean;
  start_hz?: number;
  stop_hz?: number;
}

export interface SaveSamplesCommand {
  type: "save_samples";
  anomaly_freq_hz: number;
  label?: string;
}

export interface ListCapturesCommand {
  type: "list_captures";
}

export interface DeleteCaptureCommand {
  type: "delete_capture";
  filename: string;
}

export interface SaveGammaCommand {
  type: "save_gamma";
  label?: string;
}

// Pi management commands
export interface GetPiConfigsCommand { type: "get_pi_configs" }
export interface SavePiConfigCommand  { type: "save_pi_config";  config: PiConfig }
export interface DeletePiConfigCommand { type: "delete_pi_config"; id: string }
export interface DeployPiCommand      { type: "deploy_pi";      id: string }
export interface TestPiConnectionCommand { type: "test_pi_connection"; id: string }

export interface ListAnomalyEventsCommand  { type: "list_anomaly_events" }
export interface DeleteAnomalyEventCommand { type: "delete_anomaly_event"; id: string }
export interface GetAnomalyDetailCommand   { type: "get_anomaly_detail";   id: string }

export type ClientCommand =
  | SetFrequencyCommand
  | SetSampleRateCommand
  | SetSweepCommand
  | SaveSamplesCommand
  | ListCapturesCommand
  | DeleteCaptureCommand
  | SaveGammaCommand
  | SubscribeCommand
  | ScanHardwareCommand
  | GetPiConfigsCommand
  | SavePiConfigCommand
  | DeletePiConfigCommand
  | DeployPiCommand
  | TestPiConnectionCommand
  | ListAnomalyEventsCommand
  | DeleteAnomalyEventCommand
  | GetAnomalyDetailCommand;

// Pi config shape (mirrors pi_config.py)
export interface PiConfig {
  id?: string;
  name: string;
  host: string;
  user: string;
  auth: "key" | "password";
  key_path: string;
  password: string;
  app_host: string;
  app_port: number;
}

export interface PiConfigsMessage {
  type: "pi_configs";
  configs: PiConfig[];
}

export type DeployLogLevel = "info" | "warn" | "error" | "done" | "failed";

export interface DeployLogMessage {
  type: "deploy_log";
  pi_id: string;
  line: string;
  level: DeployLogLevel;
}

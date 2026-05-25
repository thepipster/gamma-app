"""
Anomaly detection coordinator.

Monitors data from all sensors (local HackRF, local Radiacode, Pi nodes),
detects anomalous events, and saves multi-sensor snapshots to disk.

Detection thresholds:
  - RF: peak power > EMA_baseline + RF_ANOMALY_DB
  - Gamma local: count_rate > baseline + GAMMA_SIGMA * sqrt(baseline)
                 AND delta > GAMMA_MIN_DELTA_CPS
  - Gamma Pi: same as local gamma rules
  - Pressure: |kPa - baseline| > PRESSURE_ANOMALY_KPA
  - Magnetic: magnitude change > MAGNETIC_ANOMALY_UT

Each source has a COOLDOWN_S cooldown after triggering.
When an event fires, all currently-anomalous sensor modalities are recorded
so multi-sensor coincidences are captured.
"""
import json
import logging
import math
import os
import time
import uuid
from collections import deque
from typing import Optional

logger = logging.getLogger("anomaly_detector")

# ── Detection thresholds ─────────────────────────────────────────────────────
RF_ANOMALY_DB        = 15.0   # dB above EMA baseline
GAMMA_ANOMALY_SIGMA  = 6.0    # sigma above EMA baseline
GAMMA_MIN_DELTA_CPS  = 20.0   # minimum absolute count-rate delta
PRESSURE_ANOMALY_KPA = 0.5    # kPa deviation from baseline
MAGNETIC_ANOMALY_UT  = 10.0   # µT magnitude change from baseline

# ── Rolling buffer sizes ──────────────────────────────────────────────────────
RF_BUFFER_MAX    = 600   # ~30 s at 20 fps
GAMMA_BUFFER_MAX = 120   # 120 s at 1 Hz
PI_BUFFER_MAX    = 120   # 120 s at 1 Hz per Pi

COOLDOWN_S = 30.0        # minimum seconds between events per source

EVENTS_DIR = os.path.join(os.path.dirname(__file__), "anomaly_events")
os.makedirs(EVENTS_DIR, exist_ok=True)


class AnomalyDetector:
    def __init__(self, server) -> None:
        self.server = server

        # Rolling data buffers
        self._rf_buffer:    deque[dict] = deque(maxlen=RF_BUFFER_MAX)
        self._gamma_buffer: deque[dict] = deque(maxlen=GAMMA_BUFFER_MAX)
        self._pi_buffers:   dict[int, deque[dict]] = {}

        # EMA baselines
        self._rf_baseline_db:       Optional[float] = None
        self._gamma_baseline_cps:   Optional[float] = None
        self._pi_gamma_baselines:   dict[int, float] = {}
        self._pi_pressure_baselines: dict[int, float] = {}
        self._pi_mag_baselines:     dict[int, float] = {}

        # Tracks which source IDs are currently above their anomaly threshold.
        # When an event fires, all members of this set are recorded as
        # co-triggered modalities (the multi-sensor coincidence indicator).
        self._anomalous_sources: set[str] = set()

        # Per-source cooldown: source_id → Unix timestamp of last event
        self._cooldowns: dict[str, float] = {}

        reg = server.register_control_handler
        reg("list_anomaly_events",  self._handle_list)
        reg("delete_anomaly_event", self._handle_delete)
        reg("get_anomaly_detail",   self._handle_detail)

    # ── Inbound data hooks ────────────────────────────────────────────────────

    async def on_rf_frame(self, frame: dict) -> None:
        bins = frame.get("bins", [])
        if not bins:
            return
        peak_db = float(max(bins))
        entry = {
            "ts":             frame["ts"],
            "peak_db":        peak_db,
            "mean_db":        float(sum(bins) / len(bins)),
            "center_freq_hz": frame.get("center_freq_hz", 0),
            "sample_rate_hz": frame.get("sample_rate_hz", 0),
        }
        self._rf_buffer.append(entry)

        if self._rf_baseline_db is None:
            self._rf_baseline_db = peak_db
            return

        delta = peak_db - self._rf_baseline_db
        if delta > RF_ANOMALY_DB:
            self._anomalous_sources.add("rf_local")
            await self._maybe_trigger(
                source_id="rf_local",
                trigger_type="rf_local",
                trigger_value=peak_db,
                baseline=self._rf_baseline_db,
                sigma=delta / max(abs(self._rf_baseline_db), 1.0),
            )
        else:
            self._anomalous_sources.discard("rf_local")
            self._rf_baseline_db = self._rf_baseline_db * 0.95 + peak_db * 0.05

    async def on_gamma_dose(self, msg: dict) -> None:
        cps = float(msg.get("count_rate", 0.0))
        self._gamma_buffer.append({
            "ts":             msg.get("ts", time.time()),
            "dose_rate_usvh": float(msg.get("dose_rate_usvh", 0.0)),
            "count_rate":     cps,
        })

        if self._gamma_baseline_cps is None:
            self._gamma_baseline_cps = cps
            return

        delta = cps - self._gamma_baseline_cps
        threshold = max(
            GAMMA_MIN_DELTA_CPS,
            GAMMA_ANOMALY_SIGMA * max(self._gamma_baseline_cps, 1.0) ** 0.5,
        )
        if delta > threshold:
            sigma = delta / max(self._gamma_baseline_cps ** 0.5, 1.0)
            self._anomalous_sources.add("gamma_local")
            await self._maybe_trigger(
                source_id="gamma_local",
                trigger_type="gamma_local",
                trigger_value=cps,
                baseline=self._gamma_baseline_cps,
                sigma=sigma,
            )
        else:
            self._anomalous_sources.discard("gamma_local")
            self._gamma_baseline_cps = self._gamma_baseline_cps * 0.98 + cps * 0.02

    async def on_pi_data(self, msg: dict) -> None:
        sensor_id: int = msg["sensor_id"]
        hostname:  str = msg.get("hostname", f"pi_{sensor_id}")
        data:      dict = msg.get("data", {})

        if sensor_id not in self._pi_buffers:
            self._pi_buffers[sensor_id] = deque(maxlen=PI_BUFFER_MAX)

        gamma_total = float(sum(c for _, c in data.get("gamma", [])))
        cps = float(data.get("count_rate_cps") or gamma_total)
        mag_x = data.get("mag_x")
        mag_y = data.get("mag_y")
        mag_z = data.get("mag_z")

        self._pi_buffers[sensor_id].append({
            "ts":             data.get("timestamp", self._now_ms()) / 1000.0,
            "dose_rate_usvh": data.get("dose_rate_usvh"),
            "count_rate_cps": cps,
            "pressure":       data.get("pressure"),
            "mag_x":          mag_x,
            "mag_y":          mag_y,
            "mag_z":          mag_z,
        })

        # ── Gamma ──────────────────────────────────────────────────────────
        gamma_bl = self._pi_gamma_baselines.get(sensor_id)
        src_gamma = f"gamma_pi_{sensor_id}"
        if gamma_bl is None:
            if cps > 0:
                self._pi_gamma_baselines[sensor_id] = cps
        elif cps > 0:
            delta = cps - gamma_bl
            threshold = max(
                GAMMA_MIN_DELTA_CPS,
                GAMMA_ANOMALY_SIGMA * max(gamma_bl, 1.0) ** 0.5,
            )
            if delta > threshold:
                self._anomalous_sources.add(src_gamma)
                await self._maybe_trigger(
                    source_id=src_gamma,
                    trigger_type="gamma_pi",
                    trigger_value=cps,
                    baseline=gamma_bl,
                    sigma=delta / max(gamma_bl ** 0.5, 1.0),
                    hostname=hostname,
                    sensor_id=sensor_id,
                )
            else:
                self._anomalous_sources.discard(src_gamma)
                self._pi_gamma_baselines[sensor_id] = gamma_bl * 0.98 + cps * 0.02

        # ── Pressure ───────────────────────────────────────────────────────
        pressure = data.get("pressure")
        if pressure is not None:
            pressure = float(pressure)
            pbl = self._pi_pressure_baselines.get(sensor_id)
            src_p = f"pressure_pi_{sensor_id}"
            if pbl is None:
                self._pi_pressure_baselines[sensor_id] = pressure
            elif abs(pressure - pbl) > PRESSURE_ANOMALY_KPA:
                self._anomalous_sources.add(src_p)
                await self._maybe_trigger(
                    source_id=src_p,
                    trigger_type="pressure_pi",
                    trigger_value=pressure,
                    baseline=pbl,
                    sigma=abs(pressure - pbl) / PRESSURE_ANOMALY_KPA,
                    hostname=hostname,
                    sensor_id=sensor_id,
                )
            else:
                self._anomalous_sources.discard(src_p)
                self._pi_pressure_baselines[sensor_id] = pbl * 0.99 + pressure * 0.01

        # ── Magnetic ───────────────────────────────────────────────────────
        if mag_x is not None:
            mag = math.sqrt(
                float(mag_x) ** 2 +
                float(mag_y or 0) ** 2 +
                float(mag_z or 0) ** 2
            )
            mbl = self._pi_mag_baselines.get(sensor_id)
            src_m = f"magnetic_pi_{sensor_id}"
            if mbl is None:
                self._pi_mag_baselines[sensor_id] = mag
            elif abs(mag - mbl) > MAGNETIC_ANOMALY_UT:
                self._anomalous_sources.add(src_m)
                await self._maybe_trigger(
                    source_id=src_m,
                    trigger_type="magnetic_pi",
                    trigger_value=mag,
                    baseline=mbl,
                    sigma=abs(mag - mbl) / MAGNETIC_ANOMALY_UT,
                    hostname=hostname,
                    sensor_id=sensor_id,
                )
            else:
                self._anomalous_sources.discard(src_m)
                self._pi_mag_baselines[sensor_id] = mbl * 0.99 + mag * 0.01

    # ── Event creation ────────────────────────────────────────────────────────

    async def _maybe_trigger(
        self,
        source_id: str,
        trigger_type: str,
        trigger_value: float,
        baseline: float,
        sigma: float,
        hostname: str = "local",
        sensor_id: Optional[int] = None,
    ) -> None:
        now = time.time()
        if now - self._cooldowns.get(source_id, 0.0) < COOLDOWN_S:
            return
        self._cooldowns[source_id] = now

        event = self._build_event(
            trigger_type=trigger_type,
            trigger_value=trigger_value,
            baseline=baseline,
            sigma=sigma,
            hostname=hostname,
            pi_sensor_id=sensor_id,
        )
        self._save_event(event)
        logger.info(
            "Anomaly: type=%s source=%s value=%.2f baseline=%.2f "
            "sigma=%.1f modalities=%s",
            trigger_type, source_id, trigger_value, baseline, sigma,
            event["triggered_modalities"],
        )
        await self.server.publish("anomaly_event", {
            "type": "anomaly_event",
            **self._event_summary(event),
        })

    def _build_event(
        self,
        trigger_type: str,
        trigger_value: float,
        baseline: float,
        sigma: float,
        hostname: str,
        pi_sensor_id: Optional[int],
    ) -> dict:
        sensors: dict = {}
        if self._gamma_buffer:
            sensors["gamma_local"] = list(self._gamma_buffer)
        if self._rf_buffer:
            sensors["rf_local"] = list(self._rf_buffer)
        for sid, buf in self._pi_buffers.items():
            if buf:
                sensors[f"pi_{sid}"] = list(buf)

        return {
            "id":                  str(uuid.uuid4())[:12],
            "ts":                  time.time(),
            "trigger_type":        trigger_type,
            "trigger_source":      hostname,
            "trigger_value":       trigger_value,
            "trigger_baseline":    baseline,
            "trigger_sigma":       round(sigma, 2),
            "pi_sensor_id":        pi_sensor_id,
            "triggered_modalities": sorted(self._anomalous_sources),
            "sensors":             sensors,
        }

    def _save_event(self, event: dict) -> None:
        fname = f"event_{int(event['ts'])}_{event['id']}.json"
        try:
            with open(os.path.join(EVENTS_DIR, fname), "w") as fh:
                json.dump(event, fh, separators=(",", ":"))
        except Exception as e:
            logger.error("Failed to save anomaly event: %s", e)

    @staticmethod
    def _event_summary(event: dict) -> dict:
        sensor_count = sum(1 for v in event["sensors"].values() if v)
        return {
            "id":                   event["id"],
            "ts":                   event["ts"],
            "trigger_type":         event["trigger_type"],
            "trigger_source":       event["trigger_source"],
            "trigger_value":        event["trigger_value"],
            "trigger_baseline":     event["trigger_baseline"],
            "trigger_sigma":        event["trigger_sigma"],
            "triggered_modalities": event.get("triggered_modalities", []),
            "sensor_count":         sensor_count,
        }

    # ── Command handlers ──────────────────────────────────────────────────────

    async def _handle_list(self, _msg: dict) -> None:
        await self.server.publish("anomaly_list", {
            "type":   "anomaly_list",
            "events": self._load_event_list(),
        })

    async def _handle_delete(self, msg: dict) -> None:
        event_id = msg.get("id", "")
        if event_id and "/" not in event_id and "\\" not in event_id:
            for fname in os.listdir(EVENTS_DIR):
                if fname.endswith(".json") and event_id in fname:
                    try:
                        os.remove(os.path.join(EVENTS_DIR, fname))
                        logger.info("Deleted anomaly event: %s", fname)
                    except FileNotFoundError:
                        pass
                    break
        await self._handle_list({})

    async def _handle_detail(self, msg: dict) -> None:
        event_id = msg.get("id", "")
        if not event_id or "/" in event_id or "\\" in event_id:
            return
        for fname in os.listdir(EVENTS_DIR):
            if fname.endswith(".json") and event_id in fname:
                fpath = os.path.join(EVENTS_DIR, fname)
                try:
                    with open(fpath) as fh:
                        event = json.load(fh)
                    await self.server.publish("anomaly_detail", {
                        "type": "anomaly_detail",
                        **event,
                    })
                except Exception as e:
                    logger.error("Failed to read anomaly event %s: %s", fname, e)
                return

    def _load_event_list(self) -> list[dict]:
        events = []
        try:
            for fname in sorted(
                (f for f in os.listdir(EVENTS_DIR) if f.endswith(".json")),
                reverse=True,
            ):
                try:
                    with open(os.path.join(EVENTS_DIR, fname)) as fh:
                        events.append(self._event_summary(json.load(fh)))
                except Exception:
                    pass
        except FileNotFoundError:
            pass
        return events

    async def send_initial_list(self) -> None:
        await self.server.publish("anomaly_list", {
            "type":   "anomaly_list",
            "events": self._load_event_list(),
        })

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

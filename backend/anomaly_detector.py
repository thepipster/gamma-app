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
  - Gas/VOC: resistance drops to <30 % of EMA baseline on ≥2 Pi sensors
             simultaneously (single-sensor gas spikes are treated as noise)

Each source has a COOLDOWN_S cooldown after triggering.
When an event fires, all currently-anomalous sensor modalities are recorded
so multi-sensor coincidences are captured.
"""
import asyncio
import json
import logging
import math
import os
import time
import uuid
from collections import deque
from typing import Optional

import sensor_frame as sf

logger = logging.getLogger("anomaly_detector")

# ── Detection thresholds ─────────────────────────────────────────────────────
RF_ANOMALY_DB = 15.0         # dB above EMA baseline
GAMMA_ANOMALY_SIGMA = 6.0    # sigma above EMA baseline
GAMMA_MIN_DELTA_CPS = 20.0   # minimum absolute count-rate delta
PRESSURE_ANOMALY_KPA = 0.5   # kPa deviation from baseline
MAGNETIC_ANOMALY_UT = 10.0   # µT magnitude change from baseline
GAS_ANOMALY_RATIO = 0.30     # drop to <30 % of EMA → VOC spike

# ── Rolling buffer sizes ─────────────────────────────────────────────────────
RF_BUFFER_MAX = 600              # ~30 s at 20 fps (summary frames)
RF_BINS_BUFFER_MAX = 60          # ~3 s of full FFT frames at 20 fps
GAMMA_BUFFER_MAX = 120           # 120 s at 1 Hz (dose/cps time series)
GAMMA_SPECTRUM_BUFFER_MAX = 30   # 30 full-spectrum accumulation windows
PI_BUFFER_MAX = 120              # 120 s at 1 Hz per Pi

COOLDOWN_S = 30.0            # minimum seconds between events per source
ANOMALY_POST_WINDOW_S = 15.0 # seconds after trigger to keep collecting data

EVENTS_DIR = os.path.join(os.path.dirname(__file__), "anomaly_events")
os.makedirs(EVENTS_DIR, exist_ok=True)


class AnomalyDetector:
    def __init__(self, server) -> None:
        self.server = server

        # Rolling data buffers (time-series summary frames)
        self._rf_buffer: deque[dict] = deque(maxlen=RF_BUFFER_MAX)
        self._rf_bins_buffer: deque[dict] = deque(
            maxlen=RF_BINS_BUFFER_MAX
        )
        self._gamma_buffer: deque[dict] = deque(maxlen=GAMMA_BUFFER_MAX)
        self._gamma_spectra: deque[dict] = deque(
            maxlen=GAMMA_SPECTRUM_BUFFER_MAX
        )
        self._pi_buffers: dict[int, deque[dict]] = {}

        # EMA baselines
        self._rf_baseline_db: Optional[float] = None
        self._gamma_baseline_cps: Optional[float] = None
        self._pi_gamma_baselines: dict[int, float] = {}
        self._pi_pressure_baselines: dict[int, float] = {}
        self._pi_mag_baselines: dict[int, float] = {}
        self._pi_gas_baselines: dict[int, float] = {}
        # Set of Pi sensor IDs currently in gas-anomaly state.
        # Event fires only when ≥2 sensors are simultaneously anomalous.
        self._pi_gas_anomalous: set[int] = set()

        # Tracks which source IDs are currently above their anomaly threshold.
        # When an event fires, all members of this set are recorded as
        # co-triggered modalities (the multi-sensor coincidence indicator).
        self._anomalous_sources: set[str] = set()

        # Per-source cooldown: source_id → Unix timestamp of last event
        self._cooldowns: dict[str, float] = {}

        reg = server.register_control_handler
        reg("list_anomaly_events", self._handle_list)
        reg("delete_anomaly_event", self._handle_delete)
        reg("get_anomaly_detail", self._handle_detail)

    # ── Inbound data hooks ───────────────────────────────────────────────────

    async def on_gamma_spectrum(self, msg: dict) -> None:
        snap = sf.gamma_spectrum_snapshot(msg)
        if snap:
            self._gamma_spectra.append(snap)

    async def on_rf_frame(self, frame: dict) -> None:
        bins = frame.get("bins", [])
        if not bins:
            return
        peak_db = float(max(bins))
        entry = sf.rf_frame(
            ts=frame["ts"],
            peak_db=peak_db,
            mean_db=float(sum(bins) / len(bins)),
            center_freq_hz=frame.get("center_freq_hz", 0),
            sample_rate_hz=frame.get("sample_rate_hz", 0),
        )
        self._rf_buffer.append(entry)
        self._rf_bins_buffer.append(sf.rf_frame(
            ts=frame["ts"],
            peak_db=peak_db,
            mean_db=entry["mean_db"],
            center_freq_hz=entry["center_freq_hz"],
            sample_rate_hz=entry["sample_rate_hz"],
            bins=bins,
        ))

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
        self._gamma_buffer.append(sf.gamma_frame(
            ts=msg.get("ts", time.time()),
            dose_rate_usvh=float(msg.get("dose_rate_usvh", 0.0)),
            count_rate_cps=cps,
        ))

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
            self._gamma_baseline_cps = (
                self._gamma_baseline_cps * 0.98 + cps * 0.02
            )

    async def on_pi_data(self, msg: dict) -> None:
        sensor_id: int = msg["sensor_id"]
        hostname: str = msg.get("hostname", f"pi_{sensor_id}")
        data: dict = msg.get("data", {})

        if sensor_id not in self._pi_buffers:
            self._pi_buffers[sensor_id] = deque(maxlen=PI_BUFFER_MAX)

        gamma_total = float(sum(c for _, c in data.get("gamma", [])))
        cps = float(data.get("count_rate_cps") or gamma_total)
        mag_x = data.get("mag_x")
        mag_y = data.get("mag_y")
        mag_z = data.get("mag_z")

        self._pi_buffers[sensor_id].append(sf.pi_frame(
            ts=data.get("timestamp", self._now_ms()) / 1000.0,
            dose_rate_usvh=data.get("dose_rate_usvh"),
            count_rate_cps=cps,
            pressure=data.get("pressure"),
            mag_x=mag_x,
            mag_y=mag_y,
            mag_z=mag_z,
            gamma_sparse=data.get("gamma"),
            n_channels=data.get("n_channels"),
            a0=data.get("a0"),
            a1=data.get("a1"),
            a2=data.get("a2"),
            duration_s=data.get("duration_s"),
            humidity=data.get("humidity"),
            temp=data.get("temp"),
            gas_resistance=data.get("gas_resistance"),
        ))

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
                self._pi_gamma_baselines[sensor_id] = (
                    gamma_bl * 0.98 + cps * 0.02
                )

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
                self._pi_pressure_baselines[sensor_id] = (
                    pbl * 0.99 + pressure * 0.01
                )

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
                self._pi_mag_baselines[sensor_id] = (
                    mbl * 0.99 + mag * 0.01
                )

        # ── Gas resistance (BME680 VOC) ────────────────────────────────────
        # Requires corroboration: only fire when ≥2 Pi sensors are
        # simultaneously in anomaly state (single-sensor drops are noise).
        gas = data.get("gas_resistance")
        if gas is not None and gas > 0:
            gas = float(gas)
            gbl = self._pi_gas_baselines.get(sensor_id)
            src_g = f"gas_pi_{sensor_id}"
            if gbl is None:
                self._pi_gas_baselines[sensor_id] = gas
            elif gas < gbl * GAS_ANOMALY_RATIO:
                self._pi_gas_anomalous.add(sensor_id)
                self._anomalous_sources.add(src_g)
                if len(self._pi_gas_anomalous) >= 2:
                    await self._maybe_trigger(
                        source_id=src_g,
                        trigger_type="gas_pi",
                        trigger_value=gas,
                        baseline=gbl,
                        sigma=(gbl - gas) / max(gbl * GAS_ANOMALY_RATIO, 1.0),
                        hostname=hostname,
                        sensor_id=sensor_id,
                    )
            else:
                self._pi_gas_anomalous.discard(sensor_id)
                self._anomalous_sources.discard(src_g)
                self._pi_gas_baselines[sensor_id] = (
                    gbl * 0.995 + gas * 0.005
                )

    # ── Event creation ───────────────────────────────────────────────────────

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
        # Extend the saved event with post-anomaly frames after the window.
        asyncio.create_task(self._extend_event_post_window(event))

    async def _extend_event_post_window(self, original_event: dict) -> None:
        """After ANOMALY_POST_WINDOW_S, append post-trigger frames to the
        saved event file so the detail view shows both sides of the event."""
        await asyncio.sleep(ANOMALY_POST_WINDOW_S)
        event_ts = original_event["ts"]
        sensors = {k: list(v) for k, v in original_event["sensors"].items()}

        def _append_new(key: str, buf: deque) -> None:
            existing_ts = {f.get("ts", 0) for f in sensors.get(key, [])}
            new_frames = [
                f for f in buf
                if f.get("ts", 0) > event_ts
                and f.get("ts", 0) not in existing_ts
            ]
            if new_frames:
                sensors.setdefault(key, [])
                sensors[key] = sensors[key] + new_frames

        _append_new("gamma_local", self._gamma_buffer)
        _append_new("rf_local", self._rf_buffer)
        # Skip rf_local_bins — 3 s window already overwritten at this point
        for sid, buf in self._pi_buffers.items():
            _append_new(f"pi_{sid}", buf)

        updated = {**original_event, "sensors": sensors}
        self._save_event(updated)
        logger.debug("Post-window extended event %s", original_event["id"])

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
        if self._gamma_spectra:
            sensors["gamma_local_spectrum"] = list(self._gamma_spectra)
        if self._rf_buffer:
            sensors["rf_local"] = list(self._rf_buffer)
        if self._rf_bins_buffer:
            sensors["rf_local_bins"] = list(self._rf_bins_buffer)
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

    async def record_pi_replay_anomaly(self, pi_msg: dict) -> None:
        """Save an anomaly event for a Pi replay row flagged is_anomaly."""
        sensor_id: int = pi_msg["sensor_id"]
        hostname: str = pi_msg.get("hostname", f"pi_{sensor_id}")
        data: dict = pi_msg.get("data", {})

        gamma_sparse = data.get("gamma")
        cps = float(data.get("count_rate_cps") or
                    sum(c for _, c in (gamma_sparse or [])))
        ts = (data.get("timestamp") or self._now_ms() * 1000) / 1000.0

        frame = sf.pi_frame(
            ts=ts,
            dose_rate_usvh=data.get("dose_rate_usvh"),
            count_rate_cps=cps,
            pressure=data.get("pressure"),
            mag_x=data.get("mag_x"),
            mag_y=data.get("mag_y"),
            mag_z=data.get("mag_z"),
            gamma_sparse=gamma_sparse,
            n_channels=data.get("n_channels"),
            a0=data.get("a0"),
            a1=data.get("a1"),
            a2=data.get("a2"),
            duration_s=data.get("duration_s"),
            humidity=data.get("humidity"),
            temp=data.get("temp"),
            gas_resistance=data.get("gas_resistance"),
        )
        src_id = data.get("srcId") or 0
        event_id = f"{sensor_id}r{src_id}"  # stable id prevents duplicates
        event = {
            "id":                   event_id,
            "ts":                   ts,
            "trigger_type":         "gamma_pi",
            "trigger_source":       hostname,
            "trigger_value":        cps,
            "trigger_baseline":     0.0,
            "trigger_sigma":        0.0,
            "pi_sensor_id":         sensor_id,
            "triggered_modalities": [f"gamma_pi_{sensor_id}"],
            "sensors":              {f"pi_{sensor_id}": [frame]},
        }
        fname = f"event_{int(ts)}_{event_id}.json"
        path = os.path.join(EVENTS_DIR, fname)
        if os.path.exists(path):
            return  # already saved from a previous replay of this row
        self._save_event(event)
        await self.server.publish("anomaly_event", {
            "type": "anomaly_event",
            **self._event_summary(event),
        })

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

    # ── Command handlers ─────────────────────────────────────────────────────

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
                    logger.error(
                        "Failed to read anomaly event %s: %s", fname, e
                    )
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

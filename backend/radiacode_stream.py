"""
Radiacode 110 gamma sensor poller.

Reads dose rate and energy spectrum via the local `radiacode` library (USB).

API notes (radiacode >= 0.3):
  - device.data_buf() returns DoseRateDB | RareData | RealTimeData
    | RawData | Event
  - DoseRateDB:    dose_rate (µSv/h), count_rate, count, dt  — ~1 Hz DB records
  - RealTimeData:  dose_rate (int), count_rate — more frequent live updates
  - RareData:      dose (µSv cumulative), temperature, charge_level  — ~30 s
  - device.spectrum() → Spectrum with .counts, .a0/.a1/.a2 calibration coeffs
    energy_keV = a0 + a1*channel + a2*channel²

If the device is absent the stream enters an idle/unavailable state and waits
for a 'scan_hardware' message or the next automatic rescan.
"""
import asyncio
import logging
import os
import time
from collections import deque

import numpy as np

logger = logging.getLogger("radiacode_stream")

POLL_INTERVAL_S = 1.0
RESCAN_INTERVAL_S = 5.0    # auto-scan for newly plugged hardware every N s
MAX_CONSECUTIVE_ERRORS = 3
GAMMA_BUFFER_SECS = 120

GAMMA_CAPTURES_DIR = os.path.join(
    os.path.dirname(__file__), "gamma_captures"
)
os.makedirs(GAMMA_CAPTURES_DIR, exist_ok=True)


class RadiacodeStream:
    def __init__(self, server, anomaly_detector=None) -> None:
        self.server = server
        self._anomaly_detector = anomaly_detector
        self._device = None
        self._mode: str = "unknown"
        self._serial: str = ""
        self._dose_total_usvh: float = 0.0
        self._last_dose_rate_usvh: float = 0.0   # updated by DoseRateDB only
        self._rescan_event = asyncio.Event()

        self._gamma_buffer: deque[dict] = deque(
            maxlen=GAMMA_BUFFER_SECS
        )

        reg = server.register_control_handler
        reg("scan_hardware", self._handle_scan_hardware)
        reg("save_gamma", self._handle_save_gamma)

    async def _publish_status(self) -> None:
        msg: dict = {
            "type": "device_status",
            "device": "radiacode",
            "mode": self._mode,
        }
        if self._serial:
            msg["name"] = self._serial
        await self.server.publish("device_status", msg)

    async def _handle_scan_hardware(self, _msg: dict) -> None:
        logger.info("Radiacode: hardware scan requested")
        self._rescan_event.set()

    async def _handle_save_gamma(self, msg: dict) -> None:
        frames = list(self._gamma_buffer)
        if not frames:
            await self.server.publish("gamma_saved", {
                "type": "gamma_saved",
                "error": "Buffer empty — no gamma frames yet",
            })
            return
        ts_int = int(time.time())
        filename = f"gamma_anomaly_{ts_int}.npz"
        filepath = os.path.join(GAMMA_CAPTURES_DIR, filename)
        try:
            dose_frames = [
                f for f in frames if f.get("dose_msg")
            ]
            np.savez_compressed(
                filepath,
                timestamps=np.array(
                    [f["ts"] for f in frames], dtype=np.float64
                ),
                dose_rate=np.array(
                    [
                        f["dose_msg"]["dose_rate_usvh"]
                        for f in dose_frames
                    ],
                    dtype=np.float32,
                ) if dose_frames else np.array([], dtype=np.float32),
                count_rate=np.array(
                    [
                        f["dose_msg"]["count_rate"]
                        for f in dose_frames
                    ],
                    dtype=np.float32,
                ) if dose_frames else np.array([], dtype=np.float32),
                label=msg.get("label", ""),
            )
            logger.info(
                "Saved %d gamma frames → %s", len(frames), filename
            )
            await self.server.publish("gamma_saved", {
                "type": "gamma_saved",
                "filename": filename,
                "n_frames": len(frames),
                "duration_s": (
                    frames[-1]["ts"] - frames[0]["ts"]
                    if len(frames) > 1 else 0
                ),
            })
        except Exception as e:
            logger.error("Failed to save gamma: %s", e)
            await self.server.publish("gamma_saved", {
                "type": "gamma_saved",
                "error": str(e),
            })

    def _init_hardware(self) -> bool:
        try:
            from radiacode import RadiaCode  # type: ignore
            from radiacode.transports.usb import (  # type: ignore
                DeviceNotFound,
            )
        except ImportError as e:
            logger.warning("Radiacode library not available (%s)", e)
            return False

        try:
            self._device = RadiaCode()
            self._dose_total_usvh = 0.0
            self._serial = self._device.serial_number()
            _, (fw_maj, fw_min, _) = self._device.fw_version()
            logger.info(
                "Radiacode %s connected via USB (firmware %d.%d)",
                self._serial,
                fw_maj,
                fw_min,
            )
            return True
        except DeviceNotFound:
            return False
        except Exception as e:
            logger.warning("Radiacode init failed (%s)", e)
            return False

    def _read_device(self) -> tuple[dict | None, dict]:
        """Read dose + spectrum accumulated since the last spectrum_reset().

        Caller must have called spectrum_reset() before the sleep window so
        that spectrum() here reflects only counts from that interval.
        After reading, resets the spectrum to start the next clean window.
        """
        from radiacode import (  # type: ignore
            DoseRateDB, RareData, RawData, RealTimeData,
        )

        # Drain records buffered during the sleep window.
        # DoseRateDB (gid=2) carries the device-calibrated dose rate in
        # µSv/h and is written ~every 60 s.  RealTimeData (gid=0) carries a
        # raw float that is NOT in µSv/h — we derive dose from count_rate
        # instead using the CsI(Tl) sensitivity (~35 cps per µSv/h).
        # RareData carries cumulative dose, updated every ~30 s.
        _CPS_PER_USVH = 35.0
        latest_count_rate: float | None = None
        buf = self._device.data_buf()
        if buf:
            logger.debug(
                "data_buf: %s", [type(x).__name__ for x in buf]
            )
        for item in buf:
            if isinstance(item, DoseRateDB):
                # Calibrated µSv/h from the device — use directly.
                self._last_dose_rate_usvh = float(item.dose_rate)
                latest_count_rate = float(item.count_rate)
            elif isinstance(item, (RealTimeData, RawData)):
                latest_count_rate = float(item.count_rate)
            elif isinstance(item, RareData):
                self._dose_total_usvh = float(item.dose)

        # Build the dose message from whatever we received this window.
        latest_dose_msg: dict | None = None
        if latest_count_rate is not None:
            # Estimate dose rate from cps when no DoseRateDB this cycle.
            if latest_count_rate > 0:
                self._last_dose_rate_usvh = (
                    latest_count_rate / _CPS_PER_USVH
                )
            latest_dose_msg = {
                "type": "gamma_dose",
                "ts": time.time(),
                "dose_rate_usvh": self._last_dose_rate_usvh,
                "count_rate": latest_count_rate,
                "dose_total_usvh": self._dose_total_usvh,
            }

        # Read spectrum accumulated during the window.
        try:
            spectrum = self._device.spectrum()
            counts = list(spectrum.counts) if spectrum.counts else []
            spectrum_msg = {
                "type": "gamma_spectrum",
                "ts": time.time(),
                "channels": len(counts),
                "counts": counts,
                # Quadratic energy calibration: keV = a0 + a1*ch + a2*ch²
                "a0": float(spectrum.a0),
                "a1": float(spectrum.a1),
                "a2": float(spectrum.a2),
                "duration_s": spectrum.duration.total_seconds(),
            }
        except Exception as e:
            logger.warning("spectrum() failed: %s", e)
            spectrum_msg = {
                "type": "gamma_spectrum",
                "ts": time.time(),
                "channels": 0,
                "counts": [],
                "a0": 0.0, "a1": 0.0, "a2": 0.0, "duration_s": 0.0,
            }

        # Reset now so the next POLL_INTERVAL_S window starts clean.
        try:
            self._device.spectrum_reset()
        except Exception as e:
            logger.warning("spectrum_reset() failed: %s", e)

        return latest_dose_msg, spectrum_msg

    async def run(self) -> None:
        if self._init_hardware():
            self._mode = "hardware"
            await self._publish_status()
            await self._run_hardware()
        else:
            await self._run_idle()

    async def _run_idle(self) -> None:
        self._mode = "unavailable"
        self._serial = ""
        await self._publish_status()
        logger.info("Radiacode not found — waiting for hardware")
        self._rescan_event.clear()
        last_scan = time.monotonic()

        while True:
            try:
                await asyncio.sleep(0.25)

                now = time.monotonic()
                explicit = self._rescan_event.is_set()
                if explicit or now - last_scan >= RESCAN_INTERVAL_S:
                    self._rescan_event.clear()
                    last_scan = now
                    if explicit:
                        logger.info("Radiacode: hardware scan requested")
                    if self._init_hardware():
                        self._mode = "hardware"
                        await self._publish_status()
                        await self._run_hardware()
                        return

            except asyncio.CancelledError:
                logger.info("Radiacode idle state stopped")
                return

    async def _run_hardware(self) -> None:
        logger.info("Radiacode stream running (hardware)")
        # Reset spectrum to start the first clean accumulation window.
        await asyncio.to_thread(self._device.spectrum_reset)
        consecutive_errors = 0
        while True:
            try:
                # Sleep is the accumulation window; _read_device then reads
                # what arrived during it and resets for the next window.
                await asyncio.sleep(POLL_INTERVAL_S)
                dose_msg, spectrum_msg = await asyncio.to_thread(
                    self._read_device
                )
                consecutive_errors = 0
                ts_now = time.time()
                self._gamma_buffer.append({
                    "ts": ts_now,
                    "dose_msg": dose_msg,
                    "spectrum_msg": spectrum_msg,
                })
                if dose_msg is not None:
                    await self.server.publish("gamma_dose", dose_msg)
                    if self._anomaly_detector is not None:
                        await self._anomaly_detector.on_gamma_dose(
                            dose_msg
                        )
                await self.server.publish(
                    "gamma_spectrum", spectrum_msg
                )
                if self._anomaly_detector is not None:
                    await self._anomaly_detector.on_gamma_spectrum(
                        spectrum_msg
                    )
            except asyncio.CancelledError:
                logger.info("Radiacode hardware stream stopped")
                raise
            except Exception as e:
                consecutive_errors += 1
                logger.error(
                    "Radiacode read error (#%d): %s", consecutive_errors, e
                )
                if consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                    logger.warning(
                        "Radiacode: device likely disconnected, "
                        "returning to idle"
                    )
                    self._device = None
                    await self._run_idle()
                    return
                await asyncio.sleep(2.0)

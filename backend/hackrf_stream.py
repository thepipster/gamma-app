"""
SDR stream via SoapySDR — supports HackRF One and RTL-SDR (R820T/R860).

Reads IQ chunks, applies DC removal, windowed FFT, and publishes display-ready
dB arrays to the WebSocket server as rf_fft frames.

A rolling buffer of the last BUFFER_SECS seconds of FFT frames is kept in
memory at all times so that when an anomaly is saved the context window
(before + at detection) is always available.

SoapySDR modules must be installed via conda-forge:
    conda install -c conda-forge soapysdr \
        soapysdr-module-hackrf soapysdr-module-rtlsdr
"""
import asyncio
import logging
import math
import os
import time
from collections import deque
from typing import Optional

import numpy as np

logger = logging.getLogger("hackrf_stream")

CENTER_FREQ_HZ = 915_000_000
BUFFER_SIZE = 131_072
FFT_SIZE = 1024
POLL_INTERVAL = 0.05       # 50ms → ~20 fps
RESCAN_INTERVAL_S = 5.0    # auto-scan for newly plugged hardware every N s
BUFFER_SECS = 60           # seconds of FFT frames kept for anomaly save context

CAPTURES_DIR = os.path.join(os.path.dirname(__file__), "captures")
os.makedirs(CAPTURES_DIR, exist_ok=True)

# Maximum bins sent per sweep frame over the WebSocket.
# Keeps JSON payloads small (~16 KB) regardless of how many hops the sweep
# requires.  The frontend display is 1024 px wide, so 2048 gives 2× resolution.
MAX_DISPLAY_BINS = 2048

# Drivers tried in priority order; first found wins.
SDR_DRIVERS = [
    {
        "driver": "hackrf",
        "name": "HackRF One",
        "sample_rate": 8_000_000,
        "min_rate": 1_000_000,
        "max_rate": 20_000_000,
    },
    {
        "driver": "rtlsdr",
        "name": "RTL-SDR (R860)",
        "sample_rate": 2_048_000,
        "min_rate": 250_000,
        "max_rate": 2_560_000,
    },
]


class HackRFStream:
    def __init__(self, server, mock: bool = False) -> None:
        self.server = server
        self.mock = mock
        self._center_freq_hz: int = CENTER_FREQ_HZ
        self._sample_rate_hz: int = SDR_DRIVERS[0]["sample_rate"]
        self._device_name: str = ""
        self._sdr = None
        self._rx_stream = None
        self._soapy_rx: int = 1  # SoapySDR.SOAPY_SDR_RX; overwritten in _init_hardware
        self._mode: str = "unknown"
        self._rescan_event = asyncio.Event()
        self._mock_event = asyncio.Event()

        # Sweep state
        self._sweep_active: bool = False
        self._sweep_start_hz: int = 0
        self._sweep_stop_hz: int = 0

        # Rolling FFT frame buffer — always on, provides pre-detection context.
        # Each entry: {"ts": float, "center_freq_hz": int, "sample_rate_hz": int,
        #              "bins": np.ndarray(float32), "sweep_mode": bool}
        self._fft_buffer: deque[dict] = deque(maxlen=int(BUFFER_SECS * (1 / POLL_INTERVAL)))

        reg = server.register_control_handler
        reg("set_frequency", self._handle_set_frequency)
        reg("set_sample_rate", self._handle_set_sample_rate)
        reg("set_sweep", self._handle_set_sweep)
        reg("save_samples", self._handle_save_samples)
        reg("list_captures", self._handle_list_captures)
        reg("delete_capture", self._handle_delete_capture)
        reg("scan_hardware", self._handle_scan_hardware)
        reg("enable_mock", self._handle_enable_mock)

    # ── status ────────────────────────────────────────────────────────────────

    async def _publish_status(self) -> None:
        msg: dict = {
            "type": "device_status",
            "device": "hackrf",
            "mode": self._mode,
        }
        if self._device_name:
            msg["name"] = self._device_name
            for d in SDR_DRIVERS:
                if d["name"] == self._device_name:
                    msg["max_sample_rate_hz"] = d["max_rate"]
                    break
        await self.server.publish("device_status", msg)

    # ── control handlers ──────────────────────────────────────────────────────

    def _clamp_sample_rate(self, rate_hz: int) -> int:
        for d in SDR_DRIVERS:
            if d["name"] == self._device_name:
                clamped = max(d["min_rate"], min(d["max_rate"], rate_hz))
                if clamped != rate_hz:
                    logger.warning(
                        "Requested span %.3f MHz clamped to %.3f MHz "
                        "(device limit: %.3f – %.3f MHz)",
                        rate_hz / 1e6, clamped / 1e6,
                        d["min_rate"] / 1e6, d["max_rate"] / 1e6,
                    )
                return clamped
        return rate_hz

    async def _handle_set_frequency(self, msg: dict) -> None:
        self._center_freq_hz = int(msg["freq_hz"])
        if self._sdr is not None:
            try:
                await asyncio.to_thread(
                    self._sdr.setFrequency,
                    self._soapy_rx, 0, float(self._center_freq_hz),
                )
            except Exception as e:
                logger.warning("Frequency change failed: %s", e)
                return
        logger.info("Center frequency → %.3f MHz", self._center_freq_hz / 1e6)

    async def _handle_set_sample_rate(self, msg: dict) -> None:
        rate_hz = self._clamp_sample_rate(int(msg["rate_hz"]))
        self._sample_rate_hz = rate_hz
        if self._sdr is not None:
            try:
                await asyncio.to_thread(
                    self._sdr.setSampleRate,
                    self._soapy_rx, 0, float(rate_hz),
                )
            except Exception as e:
                logger.warning("Sample rate change failed: %s", e)
                return
        logger.info("Span → %.3f MHz (sample rate %d Hz)", rate_hz / 1e6, rate_hz)

    async def _handle_set_sweep(self, msg: dict) -> None:
        if not msg.get("enabled", True):
            self._sweep_active = False
            if self._sdr is not None:
                try:
                    await asyncio.to_thread(
                        self._sdr.setFrequency,
                        self._soapy_rx, 0, float(self._center_freq_hz),
                    )
                except Exception as e:
                    logger.warning("Retune after sweep disable: %s", e)
            logger.info(
                "Sweep disabled — resuming fixed at %.3f MHz",
                self._center_freq_hz / 1e6,
            )
            return

        start_hz = int(msg["start_hz"])
        stop_hz = int(msg["stop_hz"])
        if stop_hz <= start_hz:
            logger.warning("set_sweep: stop_hz must be > start_hz, ignored")
            return

        self._sweep_start_hz = start_hz
        self._sweep_stop_hz = stop_hz
        self._sweep_active = True
        n_hops = max(1, math.ceil((stop_hz - start_hz) / self._sample_rate_hz))
        logger.info(
            "Sweep enabled: %.3f – %.3f MHz (%d hop%s × %.3f MHz each)",
            start_hz / 1e6, stop_hz / 1e6,
            n_hops, "" if n_hops == 1 else "s",
            self._sample_rate_hz / 1e6,
        )

    async def _handle_save_samples(self, msg: dict) -> None:
        anomaly_hz = int(msg.get("anomaly_freq_hz", self._center_freq_hz))
        label = msg.get("label", "")

        frames = list(self._fft_buffer)
        if not frames:
            logger.warning("save_samples: buffer is empty, nothing to save")
            await self.server.publish("samples_saved", {
                "type": "samples_saved",
                "error": "Buffer empty — no frames captured yet",
                "anomaly_freq_hz": anomaly_hz,
            })
            return

        # Only save frames that share the same spectral geometry as the most
        # recent frame (sweep changes can produce differently-sized bin arrays).
        ref = frames[-1]
        consistent = [
            f for f in frames
            if f["center_freq_hz"] == ref["center_freq_hz"]
            and f["sample_rate_hz"] == ref["sample_rate_hz"]
            and len(f["bins"]) == len(ref["bins"])
        ]

        ts_int = int(time.time())
        safe_label = label.replace(" ", "_")[:32]
        name_parts = [f"anomaly_{anomaly_hz // 1000}kHz_{ts_int}"]
        if safe_label:
            name_parts.append(safe_label)
        filename = "_".join(name_parts) + ".npz"
        filepath = os.path.join(CAPTURES_DIR, filename)

        try:
            np.savez_compressed(
                filepath,
                timestamps=np.array([f["ts"] for f in consistent], dtype=np.float64),
                bins=np.stack([f["bins"] for f in consistent]),
                center_freq_hz=np.int64(ref["center_freq_hz"]),
                sample_rate_hz=np.int64(ref["sample_rate_hz"]),
                anomaly_freq_hz=np.int64(anomaly_hz),
                sweep_mode=np.bool_(ref.get("sweep_mode", False)),
            )
            logger.info(
                "Saved %d frames (%.1fs) → %s",
                len(consistent),
                consistent[-1]["ts"] - consistent[0]["ts"] if len(consistent) > 1 else 0,
                filename,
            )
            await self.server.publish("samples_saved", {
                "type": "samples_saved",
                "filename": filename,
                "filepath": filepath,
                "anomaly_freq_hz": anomaly_hz,
                "center_freq_hz": ref["center_freq_hz"],
                "sample_rate_hz": ref["sample_rate_hz"],
                "n_frames": len(consistent),
                "duration_s": (
                    consistent[-1]["ts"] - consistent[0]["ts"]
                    if len(consistent) > 1 else 0
                ),
            })
        except Exception as e:
            logger.error("Failed to save samples: %s", e)
            await self.server.publish("samples_saved", {
                "type": "samples_saved",
                "error": str(e),
                "anomaly_freq_hz": anomaly_hz,
            })

    async def _handle_list_captures(self, _msg: dict) -> None:
        import re
        captures = []
        try:
            for fname in sorted(os.listdir(CAPTURES_DIR), reverse=True):
                if not fname.endswith(".npz"):
                    continue
                fpath = os.path.join(CAPTURES_DIR, fname)
                stat = os.stat(fpath)
                m = re.match(
                    r"anomaly_(\d+)kHz_(\d+)", fname
                )
                captures.append({
                    "filename": fname,
                    "freq_hz": int(m.group(1)) * 1000 if m else 0,
                    "unix_ts": int(m.group(2)) if m else 0,
                    "size_bytes": stat.st_size,
                })
        except FileNotFoundError:
            pass
        await self.server.publish("captures_list", {
            "type": "captures_list",
            "captures": captures,
        })

    async def _handle_delete_capture(self, msg: dict) -> None:
        fname = msg.get("filename", "")
        # Basic path-traversal guard
        if (
            fname
            and fname.endswith(".npz")
            and "/" not in fname
            and "\\" not in fname
        ):
            fpath = os.path.join(CAPTURES_DIR, fname)
            try:
                os.remove(fpath)
                logger.info("Deleted capture %s", fname)
            except FileNotFoundError:
                pass
        await self._handle_list_captures({})

    async def _handle_scan_hardware(self, _msg: dict) -> None:
        logger.info("HackRF: hardware scan requested")
        self._rescan_event.set()

    async def _handle_enable_mock(self, _msg: dict) -> None:
        logger.info("HackRF: simulation requested")
        self._mock_event.set()

    # ── hardware init / teardown ──────────────────────────────────────────────

    def _teardown_device(self) -> None:
        if self._sdr is not None and self._rx_stream is not None:
            try:
                self._sdr.deactivateStream(self._rx_stream)
                self._sdr.closeStream(self._rx_stream)
            except Exception:
                pass
        self._sdr = None
        self._rx_stream = None

    def _init_hardware(self) -> bool:
        try:
            import SoapySDR  # type: ignore

            RX = SoapySDR.SOAPY_SDR_RX
            self._soapy_rx = RX

            for driver_cfg in SDR_DRIVERS:
                devices = SoapySDR.Device.enumerate(f"driver={driver_cfg['driver']}")
                if not devices:
                    continue
                self._device_name = driver_cfg["name"]
                self._sample_rate_hz = driver_cfg["sample_rate"]
                self._sdr = SoapySDR.Device(devices[0])
                self._sdr.setSampleRate(RX, 0, float(self._sample_rate_hz))
                self._sdr.setFrequency(RX, 0, float(self._center_freq_hz))
                self._sdr.setGainMode(RX, 0, True)
                self._rx_stream = self._sdr.setupStream(RX, SoapySDR.SOAPY_SDR_CF32)
                self._sdr.activateStream(self._rx_stream)
                logger.info(
                    "%s initialized at %.3f MHz (%.3f MHz span)",
                    self._device_name,
                    self._center_freq_hz / 1e6,
                    self._sample_rate_hz / 1e6,
                )
                return True

            logger.warning(
                "No SDR device found (tried: %s)",
                ", ".join(d["driver"] for d in SDR_DRIVERS),
            )
            return False
        except Exception as e:
            logger.warning("SDR init failed (%s)", e)
            return False

    def _read_iq_chunk(self) -> Optional[np.ndarray]:
        buf = np.zeros(BUFFER_SIZE, dtype=np.complex64)
        sr = self._sdr.readStream(
            self._rx_stream, [buf], BUFFER_SIZE, timeoutUs=1_000_000
        )
        if sr.ret < 0:
            return None
        return buf[: sr.ret]

    def _iq_to_fft_db(self, samples: np.ndarray, normalize: bool = True) -> np.ndarray:
        # Remove DC bias — direct-conversion receivers produce a large spike at
        # 0 Hz (center frequency) due to LO leakage.  Subtracting the mean of
        # the complex samples cancels that DC component before the FFT.
        samples = samples - samples.mean()

        dec = len(samples) // FFT_SIZE
        if dec > 1:
            samples = samples[::dec][:FFT_SIZE]
        else:
            samples = samples[:FFT_SIZE]

        window = np.blackman(len(samples))
        fft_out = np.fft.fftshift(np.fft.fft(samples * window))
        power = np.maximum(np.abs(fft_out) ** 2, 1e-20)
        db = 10.0 * np.log10(power).astype(np.float32)
        if normalize:
            db -= db.max()
        return db

    # ── frame buffer ──────────────────────────────────────────────────────────

    async def _buffer_and_publish(self, frame: dict) -> None:
        """Store frame in the rolling buffer then broadcast to subscribers."""
        self._fft_buffer.append({
            "ts": frame["ts"],
            "center_freq_hz": frame["center_freq_hz"],
            "sample_rate_hz": frame["sample_rate_hz"],
            "bins": np.array(frame["bins"], dtype=np.float32),
            "sweep_mode": frame.get("sweep_mode", False),
        })
        await self.server.publish("rf_fft", frame)

    # ── run modes ─────────────────────────────────────────────────────────────

    async def run(self) -> None:
        if self.mock:
            await self._run_mock()
        elif self._init_hardware():
            self._mode = "hardware"
            await self._publish_status()
            await self._run_hardware()
        else:
            await self._run_idle()

    async def _run_idle(self) -> None:
        self._mode = "unavailable"
        await self._publish_status()
        logger.info("HackRF not found — waiting for hardware or Simulate button")
        self._rescan_event.clear()
        self._mock_event.clear()
        last_scan = time.monotonic()

        while True:
            try:
                await asyncio.sleep(0.25)
                if self._mock_event.is_set():
                    self._mock_event.clear()
                    await self._run_mock()
                    return
                now = time.monotonic()
                explicit = self._rescan_event.is_set()
                if explicit or now - last_scan >= RESCAN_INTERVAL_S:
                    self._rescan_event.clear()
                    last_scan = now
                    if explicit:
                        logger.info("HackRF: hardware scan requested")
                    if self._init_hardware():
                        self._mode = "hardware"
                        await self._publish_status()
                        await self._run_hardware()
                        return
            except asyncio.CancelledError:
                logger.info("HackRF idle state stopped")
                return

    async def _run_hardware(self) -> None:
        logger.info("HackRF stream running (hardware)")
        try:
            while True:
                if self._sweep_active:
                    await self._do_sweep_cycle()
                else:
                    samples = await asyncio.to_thread(self._read_iq_chunk)
                    if samples is not None and len(samples) > 0:
                        bins = self._iq_to_fft_db(samples)
                        await self._buffer_and_publish({
                            "type": "rf_fft",
                            "ts": time.time(),
                            "center_freq_hz": self._center_freq_hz,
                            "sample_rate_hz": self._sample_rate_hz,
                            "bins": bins.tolist(),
                            "len": len(bins),
                        })
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            self._teardown_device()
            logger.info("HackRF hardware stream stopped")
            raise
        except Exception as e:
            logger.error("HackRF hardware error: %s — device likely disconnected", e)
            self._teardown_device()
            await self._run_idle()

    async def _do_sweep_cycle(self) -> None:
        """Hop through the sweep range, stitch FFT bins, publish one composite frame."""
        start_hz = self._sweep_start_hz
        stop_hz = self._sweep_stop_hz
        sr = self._sample_rate_hz

        span_hz = stop_hz - start_hz
        n_hops = max(1, math.ceil(span_hz / sr))
        step_hz = span_hz / n_hops
        centers = [int(start_hz + step_hz * (i + 0.5)) for i in range(n_hops)]

        composite: list[float] = []

        for center_hz in centers:
            await asyncio.to_thread(
                self._sdr.setFrequency, self._soapy_rx, 0, float(center_hz)
            )
            await asyncio.to_thread(self._read_iq_chunk)  # discard: frequency settling
            samples = await asyncio.to_thread(self._read_iq_chunk)
            if samples is None or len(samples) == 0:
                composite.extend([-100.0] * FFT_SIZE)
                continue
            composite.extend(self._iq_to_fft_db(samples, normalize=False).tolist())

        if not composite:
            return

        arr = np.array(composite, dtype=np.float32)
        arr -= arr.max()

        # Downsample so the JSON payload stays ≤ ~16 KB regardless of hop count.
        if len(arr) > MAX_DISPLAY_BINS:
            idx = np.round(
                np.linspace(0, len(arr) - 1, MAX_DISPLAY_BINS)
            ).astype(int)
            arr = arr[idx]

        await self._buffer_and_publish({
            "type": "rf_fft",
            "ts": time.time(),
            "center_freq_hz": (start_hz + stop_hz) // 2,
            "sample_rate_hz": span_hz,
            "bins": arr.tolist(),
            "len": len(arr),
            "sweep_mode": True,
            "n_hops": n_hops,
        })

    async def _run_mock(self) -> None:
        from mock.mock_hackrf import generate_mock_fft_frame, generate_mock_sweep_frame

        self._mode = "mock"
        await self._publish_status()
        logger.info("HackRF stream running (MOCK)")

        while True:
            try:
                if self._sweep_active:
                    frame = generate_mock_sweep_frame(
                        self._sweep_start_hz,
                        self._sweep_stop_hz,
                        self._sample_rate_hz,
                        FFT_SIZE,
                    )
                else:
                    frame = generate_mock_fft_frame(
                        self._center_freq_hz, self._sample_rate_hz, FFT_SIZE
                    )
                await self._buffer_and_publish(frame)

                try:
                    await asyncio.wait_for(
                        self._rescan_event.wait(), timeout=POLL_INTERVAL
                    )
                    self._rescan_event.clear()
                    logger.info("HackRF: attempting hardware re-detect...")
                    if self._init_hardware():
                        self._mode = "hardware"
                        await self._publish_status()
                        await self._run_hardware()
                        return
                    else:
                        logger.info("HackRF: still no hardware found, staying mock")
                        await self._publish_status()
                except asyncio.TimeoutError:
                    pass

            except asyncio.CancelledError:
                logger.info("Mock HackRF stream stopped")
                return

"""
SDR stream via SoapySDR — supports HackRF One and RTL-SDR (R820T/R860).

Reads IQ chunks, applies windowed FFT, and publishes display-ready
dB arrays to the WebSocket server as rf_fft frames.

Does NOT auto-fall-back to mock data. If no device is found, the stream
enters an idle/unavailable state and waits for an 'enable_mock' message
(Simulate button) or a 'scan_hardware' message.

SoapySDR modules must be installed via conda-forge:
    conda install -c conda-forge soapysdr \
        soapysdr-module-hackrf soapysdr-module-rtlsdr
"""
import asyncio
import logging
import math
import time
from typing import Optional

import numpy as np

logger = logging.getLogger("hackrf_stream")

CENTER_FREQ_HZ = 915_000_000
BUFFER_SIZE = 131_072
FFT_SIZE = 1024
POLL_INTERVAL = 0.05       # 50ms → ~20 fps
RESCAN_INTERVAL_S = 5.0    # auto-scan for newly plugged hardware every N s

# Drivers tried in priority order; first found wins.
# min_rate/max_rate are enforced when the user changes the sample rate.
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
        # SoapySDR.SOAPY_SDR_RX; set to the real constant in _init_hardware
        self._soapy_rx: int = 1
        self._mode: str = "unknown"
        self._rescan_event = asyncio.Event()
        self._mock_event = asyncio.Event()

        # Sweep state
        self._sweep_active: bool = False
        self._sweep_start_hz: int = 0
        self._sweep_stop_hz: int = 0

        reg = server.register_control_handler
        reg("set_frequency", self._handle_set_frequency)
        reg("set_sample_rate", self._handle_set_sample_rate)
        reg("set_sweep", self._handle_set_sweep)
        reg("scan_hardware", self._handle_scan_hardware)
        reg("enable_mock", self._handle_enable_mock)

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
        logger.info(
            "Center frequency → %.3f MHz", self._center_freq_hz / 1e6
        )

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
        logger.info(
            "Span → %.3f MHz (sample rate %d Hz)",
            rate_hz / 1e6, rate_hz,
        )

    async def _handle_set_sweep(self, msg: dict) -> None:
        if not msg.get("enabled", True):
            self._sweep_active = False
            # Retune to fixed center so the next fixed-mode read is correct.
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

    async def _handle_scan_hardware(self, _msg: dict) -> None:
        logger.info("HackRF: hardware scan requested")
        self._rescan_event.set()

    async def _handle_enable_mock(self, _msg: dict) -> None:
        logger.info("HackRF: simulation requested")
        self._mock_event.set()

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
                devices = SoapySDR.Device.enumerate(
                    f"driver={driver_cfg['driver']}"
                )
                if not devices:
                    continue
                # Found a supported device — use its default sample rate
                self._device_name = driver_cfg["name"]
                self._sample_rate_hz = driver_cfg["sample_rate"]
                self._sdr = SoapySDR.Device(devices[0])
                self._sdr.setSampleRate(
                    RX, 0, float(self._sample_rate_hz)
                )
                self._sdr.setFrequency(
                    RX, 0, float(self._center_freq_hz)
                )
                self._sdr.setGainMode(RX, 0, True)
                self._rx_stream = self._sdr.setupStream(
                    RX, SoapySDR.SOAPY_SDR_CF32
                )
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

    def _iq_to_fft_db(self, samples: np.ndarray, normalize: bool = True) -> list[float]:
        dec = len(samples) // FFT_SIZE
        if dec > 1:
            samples = samples[::dec][:FFT_SIZE]
        else:
            samples = samples[:FFT_SIZE]

        window = np.blackman(len(samples))
        fft_out = np.fft.fftshift(np.fft.fft(samples * window))
        power = np.maximum(np.abs(fft_out) ** 2, 1e-20)
        db = 10.0 * np.log10(power)
        if normalize:
            db -= db.max()
        return db.tolist()

    async def _do_sweep_cycle(self) -> None:
        """Hop through the sweep range, stitch FFT bins, publish one composite frame."""
        start_hz = self._sweep_start_hz
        stop_hz = self._sweep_stop_hz
        sr = self._sample_rate_hz

        span_hz = stop_hz - start_hz
        n_hops = max(1, math.ceil(span_hz / sr))
        # Distribute hop centers evenly so they tile the requested span exactly.
        step_hz = span_hz / n_hops
        centers = [int(start_hz + step_hz * (i + 0.5)) for i in range(n_hops)]

        composite: list[float] = []

        for center_hz in centers:
            # Tune the hardware to this hop center.
            await asyncio.to_thread(
                self._sdr.setFrequency,
                self._soapy_rx, 0, float(center_hz),
            )
            # Discard one buffer read for frequency settling.
            await asyncio.to_thread(self._read_iq_chunk)
            # Capture one buffer and FFT it without per-hop normalization.
            samples = await asyncio.to_thread(self._read_iq_chunk)
            if samples is None or len(samples) == 0:
                composite.extend([-100.0] * FFT_SIZE)
                continue
            composite.extend(self._iq_to_fft_db(samples, normalize=False))

        if not composite:
            return

        arr = np.array(composite, dtype=np.float32)
        arr -= arr.max()  # normalize the full stitched sweep

        await self.server.publish("rf_fft", {
            "type": "rf_fft",
            "ts": time.time(),
            "center_freq_hz": (start_hz + stop_hz) // 2,
            "sample_rate_hz": span_hz,
            "bins": arr.tolist(),
            "len": len(arr),
            "sweep_mode": True,
            "n_hops": n_hops,
        })

    async def run(self) -> None:
        if self.mock:
            # --mock flag forces simulation immediately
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
        logger.info(
            "HackRF not found — waiting for hardware or Simulate button"
        )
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
                        await self.server.publish("rf_fft", {
                            "type": "rf_fft",
                            "ts": time.time(),
                            "center_freq_hz": self._center_freq_hz,
                            "sample_rate_hz": self._sample_rate_hz,
                            "bins": bins,
                            "len": len(bins),
                        })
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            self._teardown_device()
            logger.info("HackRF hardware stream stopped")
            raise
        except Exception as e:
            logger.error(
                "HackRF hardware error: %s — device likely disconnected", e
            )
            self._teardown_device()
            await self._run_idle()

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
                await self.server.publish("rf_fft", frame)

                # Wait for poll interval; wake early if rescan was requested.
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
                        logger.info(
                            "HackRF: still no hardware found, staying mock"
                        )
                        await self._publish_status()
                except asyncio.TimeoutError:
                    pass

            except asyncio.CancelledError:
                logger.info("Mock HackRF stream stopped")
                return

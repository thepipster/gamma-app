"""
PiHackRF — Runs hackrf_sweep as a subprocess and emits FFT frames
via a callback. Streams a broad spectrum sweep continuously.
"""
import shutil
import subprocess
import threading
import time
import logging
from typing import Callable

logger = logging.getLogger("hackrf_pi")

DEFAULT_START_MHZ = 1
DEFAULT_STOP_MHZ = 1750
DEFAULT_BIN_WIDTH_HZ = 1_000_000  # 1 MHz bins → ~1750 bins per sweep
LNA_GAIN = 40
VGA_GAIN = 20
SWEEP_THROTTLE_S = 0.5  # minimum seconds between emitted frames


class PiHackRF:
    def __init__(
        self,
        on_frame: Callable[[dict], None],
        on_status: Callable[[bool], None] | None = None,
        start_mhz: int = DEFAULT_START_MHZ,
        stop_mhz: int = DEFAULT_STOP_MHZ,
        bin_width_hz: int = DEFAULT_BIN_WIDTH_HZ,
    ) -> None:
        self._on_frame = on_frame
        self._on_status = on_status
        self._start_mhz = start_mhz
        self._stop_mhz = stop_mhz
        self._bin_width_hz = bin_width_hz
        self._running = False
        self._active = False
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None

    @classmethod
    def is_available(cls) -> bool:
        if shutil.which("hackrf_sweep") is None:
            return False

        hackrf_info = shutil.which("hackrf_info")
        if hackrf_info is None:
            logger.warning("hackrf_info not found; cannot verify attached HackRF")
            return False

        try:
            result = subprocess.run(
                [hackrf_info],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("HackRF probe failed: %s", exc)
            return False

        output = f"{result.stdout}\n{result.stderr}".lower()
        if result.returncode != 0 or "no hackrf" in output:
            logger.info("No attached HackRF detected")
            return False

        return "hackrf" in output

    def start(self) -> bool:
        if not self.is_available():
            logger.warning(
                "No attached HackRF detected — RF streaming disabled"
            )
            return False
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        logger.info(
            "PiHackRF started (%d–%d MHz, %d Hz bins)",
            self._start_mhz, self._stop_mhz, self._bin_width_hz,
        )
        return True

    def stop(self) -> None:
        self._running = False
        if self._proc:
            self._proc.terminate()
        self._set_active(False)

    @property
    def active(self) -> bool:
        return self._active

    def _set_active(self, active: bool) -> None:
        if self._active == active:
            return
        self._active = active
        if self._on_status:
            self._on_status(active)

    # ── internal ──────────────────────────────────────────────────────────────

    def _loop(self) -> None:
        while self._running:
            try:
                self._stream()
            except Exception as exc:
                logger.error("HackRF error: %s — retry in 5s", exc)
                time.sleep(5)

    def _stream(self) -> None:
        cmd = [
            "hackrf_sweep",
            "-f", f"{self._start_mhz}:{self._stop_mhz}",
            "-l", str(LNA_GAIN),
            "-g", str(VGA_GAIN),
            "-w", str(self._bin_width_hz),
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        segments: dict[int, tuple[int, list[float]]] = {}
        last_emit = 0.0
        emitted = False

        for line in self._proc.stdout:  # type: ignore[union-attr]
            if not self._running:
                break
            line = line.strip()
            if not line:
                continue

            try:
                parts = line.split(", ")
                if len(parts) < 7:
                    continue
                hz_low = int(float(parts[2]))
                hz_high = int(float(parts[3]))
                bins = [float(v) for v in parts[6:] if v.strip()]
                segments[hz_low] = (hz_high, bins)

                # Emit when a full sweep is assembled
                total_hz = (self._stop_mhz - self._start_mhz) * 1_000_000
                covered_hz = sum(h - l for l, (h, _) in segments.items())
                if covered_hz < total_hz * 0.90:
                    continue

                now = time.time()
                if now - last_emit < SWEEP_THROTTLE_S:
                    segments = {}
                    continue

                last_emit = now
                all_bins: list[float] = []
                for start in sorted(segments):
                    _, b = segments[start]
                    all_bins.extend(b)

                start_hz = min(segments)
                stop_hz = max(h for _, (h, _) in segments.items())

                emitted = True
                self._set_active(True)
                self._on_frame({
                    "ts": int(now * 1000),
                    "start_hz": start_hz,
                    "stop_hz": stop_hz,
                    "bins": all_bins,
                    "len": len(all_bins),
                })
                segments = {}

            except (ValueError, IndexError):
                continue

        if self._proc:
            self._proc.wait()
            if not emitted:
                stderr = self._proc.stderr.read() if self._proc.stderr else ""
                if stderr.strip():
                    logger.warning("hackrf_sweep exited without frames: %s", stderr.strip())
        self._set_active(False)

"""
sensor_frame.py — Canonical schema and builder functions for sensor data.

All rolling buffers in AnomalyDetector, all event JSON files, and the
matching TypeScript interface in protocol.ts share this exact field set.
Using builders guarantees consistent keys whether data originates from
a local Radiacode, a local HackRF, or a Pi replay packet.

Schema summary
--------------
Every frame has:
  ts              float   Unix seconds

Gamma frames add:
  dose_rate_usvh  float | null
  count_rate_cps  float
  spectrum        GammaSpectrum | null   (see below)

RF frames add:
  peak_db         float
  mean_db         float
  center_freq_hz  int
  sample_rate_hz  int
  bins            float[] | null         (full FFT, 60-frame rolling window)

Pi frames add everything in Gamma frames, plus:
  pressure        float | null
  mag_x           float | null
  mag_y           float | null
  mag_z           float | null

GammaSpectrum:
  counts          int[]    full channel array
  n_channels      int
  a0 / a1 / a2   float    quadratic keV calibration: keV = a0 + a1*ch + a2*ch²
  duration_s      float    accumulation window
"""
from __future__ import annotations

from typing import Optional


# ── Internal helpers ─────────────────────────────────────────────────────────

def _spectrum(
    counts: list,
    n_channels: int,
    a0: float,
    a1: float,
    a2: float,
    duration_s: float,
) -> dict:
    return {
        "counts":     [int(c) for c in counts],
        "n_channels": int(n_channels),
        "a0":         float(a0),
        "a1":         float(a1),
        "a2":         float(a2),
        "duration_s": float(duration_s),
    }


def sparse_to_full(sparse: list, n_channels: int) -> list:
    """Convert Pi sparse [(bin_idx, count), ...] to a full counts array."""
    counts = [0] * n_channels
    for pair in (sparse or []):
        try:
            idx, cnt = int(pair[0]), int(pair[1])
            if 0 <= idx < n_channels:
                counts[idx] = cnt
        except (IndexError, TypeError, ValueError):
            pass
    return counts


# ── Public builders ──────────────────────────────────────────────────────────

def rf_frame(
    ts: float,
    peak_db: float,
    mean_db: float,
    center_freq_hz: int,
    sample_rate_hz: int,
    bins: Optional[list] = None,
) -> dict:
    frame: dict = {
        "ts":             float(ts),
        "peak_db":        float(peak_db),
        "mean_db":        float(mean_db),
        "center_freq_hz": int(center_freq_hz),
        "sample_rate_hz": int(sample_rate_hz),
    }
    if bins is not None:
        frame["bins"] = bins
    return frame


def gamma_frame(
    ts: float,
    dose_rate_usvh: Optional[float],
    count_rate_cps: float,
    counts: Optional[list] = None,
    n_channels: Optional[int] = None,
    a0: float = 0.0,
    a1: float = 0.0,
    a2: float = 0.0,
    duration_s: float = 0.0,
) -> dict:
    frame: dict = {
        "ts":             float(ts),
        "dose_rate_usvh": (
            float(dose_rate_usvh) if dose_rate_usvh is not None else None
        ),
        "count_rate_cps": float(count_rate_cps),
        "spectrum":       None,
    }
    if counts is not None and n_channels:
        frame["spectrum"] = _spectrum(
            counts, n_channels, a0, a1, a2, duration_s
        )
    return frame


def gamma_spectrum_snapshot(msg: dict) -> Optional[dict]:
    """Build a spectrum snapshot from a gamma_spectrum WS message."""
    counts = msg.get("counts", [])
    if not counts:
        return None
    n = msg.get("channels") or len(counts)
    return {
        "ts": float(msg.get("ts", 0)),
        **_spectrum(
            counts, n,
            msg.get("a0", 0.0),
            msg.get("a1", 0.0),
            msg.get("a2", 0.0),
            msg.get("duration_s", 0.0),
        ),
    }


def pi_frame(
    ts: float,
    dose_rate_usvh: Optional[float],
    count_rate_cps: float,
    pressure: Optional[float] = None,
    mag_x: Optional[float] = None,
    mag_y: Optional[float] = None,
    mag_z: Optional[float] = None,
    gamma_sparse: Optional[list] = None,
    n_channels: Optional[int] = None,
    a0: Optional[float] = None,
    a1: Optional[float] = None,
    a2: Optional[float] = None,
    duration_s: Optional[float] = None,
    humidity: Optional[float] = None,
    temp: Optional[float] = None,
    gas_resistance: Optional[float] = None,
) -> dict:
    frame: dict = {
        "ts":             float(ts),
        "dose_rate_usvh": (
            float(dose_rate_usvh) if dose_rate_usvh is not None else None
        ),
        "count_rate_cps": float(count_rate_cps),
        "pressure": float(pressure) if pressure is not None else None,
        "humidity": float(humidity) if humidity is not None else None,
        "temp":     float(temp) if temp is not None else None,
        "gas_resistance": (
            float(gas_resistance) if gas_resistance is not None else None
        ),
        "mag_x":          float(mag_x) if mag_x is not None else None,
        "mag_y":          float(mag_y) if mag_y is not None else None,
        "mag_z":          float(mag_z) if mag_z is not None else None,
        "spectrum":       None,
    }
    if gamma_sparse is not None and n_channels:
        counts = sparse_to_full(gamma_sparse, n_channels)
        frame["spectrum"] = _spectrum(
            counts, n_channels,
            a0 or 0.0, a1 or 0.0, a2 or 0.0, duration_s or 0.0,
        )
    return frame

import math
import time
import numpy as np


def generate_mock_fft_frame(
    center_freq_hz: int, sample_rate_hz: int, fft_size: int = 1024
) -> dict:
    """Noise floor (~-80 dBFS) plus two slowly drifting synthetic carriers."""
    t = time.time()
    bins = np.random.normal(-80, 3, fft_size).astype(np.float32)

    sig1_bin = int(fft_size * 0.3 + np.sin(t * 0.1) * 20)
    sig2_bin = int(fft_size * 0.7 + np.cos(t * 0.07) * 15)
    kernel = np.array([0.2, 0.6, 1.0, 0.6, 0.2])
    for b, amp in [(sig1_bin, 30), (sig2_bin, 20)]:
        b = int(np.clip(b, 2, fft_size - 3))
        bins[b - 2:b + 3] += amp * kernel

    bins -= bins.max()

    return {
        "type": "rf_fft",
        "ts": t,
        "center_freq_hz": center_freq_hz,
        "sample_rate_hz": sample_rate_hz,
        "bins": bins.tolist(),
        "len": fft_size,
    }


def generate_mock_sweep_frame(
    start_hz: int,
    stop_hz: int,
    sample_rate_hz: int,
    fft_size: int = 1024,
    max_display_bins: int = 2048,
) -> dict:
    """
    Simulated wideband sweep frame.

    Generates a composite spectrum covering start_hz→stop_hz by stitching
    n_hops synthetic FFT blocks, each matching the device sample rate.
    Four persistent carriers are placed at fixed fractions of the sweep span
    and drift slowly over time so they're easy to spot.
    """
    t = time.time()
    span_hz = stop_hz - start_hz
    n_hops = max(1, math.ceil(span_hz / sample_rate_hz))
    total_bins = n_hops * fft_size

    # Noise floor with mild stitch seams at hop boundaries (realistic).
    bins = np.random.normal(-80, 3, total_bins).astype(np.float32)
    # Slightly elevated noise at each hop boundary to mimic filter rolloff.
    for i in range(1, n_hops):
        edge = i * fft_size
        bins[edge - 8:edge + 8] -= 4.0

    # Synthetic carriers: fixed fractional positions with slow drift.
    carriers = [
        (0.12, 35, 0.08),
        (0.35, 28, 0.05),
        (0.58, 32, 0.11),
        (0.81, 22, 0.07),
    ]
    kernel = np.array([0.1, 0.3, 0.7, 1.0, 0.7, 0.3, 0.1], dtype=np.float32)
    for frac, amp, drift_rate in carriers:
        drift = np.sin(t * drift_rate + frac * 10) * (total_bins * 0.008)
        b = int(np.clip(frac * total_bins + drift, 3, total_bins - 4))
        bins[b - 3:b + 4] += amp * kernel

    bins -= bins.max()

    # Downsample to max_display_bins so the JSON payload stays small.
    if total_bins > max_display_bins:
        idx = np.round(
            np.linspace(0, total_bins - 1, max_display_bins)
        ).astype(int)
        bins = bins[idx]

    return {
        "type": "rf_fft",
        "ts": t,
        "center_freq_hz": (start_hz + stop_hz) // 2,
        "sample_rate_hz": span_hz,
        "bins": bins.tolist(),
        "len": len(bins),
        "sweep_mode": True,
        "n_hops": n_hops,
    }

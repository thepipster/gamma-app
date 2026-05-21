import time
import numpy as np


def generate_mock_dose() -> dict:
    t = time.time()
    base = 0.12
    spike = 0.05 * max(0.0, float(np.sin(t * 0.05))) ** 8
    return {
        "type": "gamma_dose",
        "ts": t,
        "dose_rate_usvh": round(base + spike + float(np.random.normal(0, 0.005)), 4),
        "dose_total_usvh": round(t * 0.12 / 3600, 6),
    }


def generate_mock_spectrum() -> dict:
    t = time.time()
    channels = 1024
    x = np.arange(channels)
    background = 500 * np.exp(-x / 200)
    # Cs-137 photopeak at ~662 keV, mapped to ~channel 400 for demo
    cs137_peak = 800 * np.exp(-((x - 400) ** 2) / (2 * 20**2))
    counts = np.random.poisson(background + cs137_peak).tolist()
    return {
        "type": "gamma_spectrum",
        "ts": t,
        "channels": channels,
        "counts": counts,
    }

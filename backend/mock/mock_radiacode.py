import time
import numpy as np

# Approximate Radiacode 110 calibration coefficients
_A0, _A1, _A2 = 5.40, 2.38, 0.000343


def generate_mock_dose() -> dict:
    t = time.time()
    base = 0.12
    spike = 0.05 * max(0.0, float(np.sin(t * 0.05))) ** 8
    dose_rate = round(base + spike + float(np.random.normal(0, 0.005)), 4)
    count_rate = round(dose_rate * 35 + float(np.random.normal(0, 0.5)), 2)
    return {
        "type": "gamma_dose",
        "ts": t,
        "dose_rate_usvh": dose_rate,
        "count_rate": max(0.0, count_rate),
        "dose_total_usvh": round(t * 0.12 / 3600, 6),
    }


def generate_mock_spectrum() -> dict:
    t = time.time()
    channels = 1024
    x = np.arange(channels)
    background = 2 * np.exp(-x / 200)
    # Cs-137 photopeak at ~662 keV ≈ channel 274 with real calibration
    cs137_peak = 40 * np.exp(-((x - 274) ** 2) / (2 * 15**2))
    counts = np.random.poisson(background + cs137_peak).tolist()
    return {
        "type": "gamma_spectrum",
        "ts": t,
        "channels": channels,
        "counts": counts,
        "a0": _A0,
        "a1": _A1,
        "a2": _A2,
        "duration_s": 1.0,
    }

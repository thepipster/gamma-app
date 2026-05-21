"""
Standalone Radiacode 110 diagnostic script.

Run with the venv Python — make sure the main backend is NOT running first,
as it holds the USB device exclusively:

    .venv/bin/python test-radiacode.py

Press Ctrl-C to stop.
"""
import sys
import time
import numpy as np

import importlib.util
if importlib.util.find_spec("usb") is None:
    sys.exit(
        "ERROR: 'usb' (pyusb) not found.\n"
        "Run with the project venv:\n"
        "  backend/.venv/bin/python backend/test-radiacode.py"
    )

from radiacode import RadiaCode, DoseRateDB, RealTimeData, RawData

INTERVAL_S = 1.0  # accumulation window per loop iteration
BAR_MAX = 30      # max width of ASCII bar chart

print("Connecting to Radiacode via USB…")
rc = RadiaCode()

serial = rc.serial_number()
_, (fw_maj, fw_min, _) = rc.fw_version()
a0, a1, a2 = rc.energy_calib()

print(f"  Device : {serial}")
print(f"  FW     : {fw_maj}.{fw_min}")
print(f"  Calib  : keV = {a0:.4f} + {a1:.4f}·ch + {a2:.6f}·ch²")
print()


def chan_to_kev(ch: int) -> float:
    return a0 + a1 * ch + a2 * ch ** 2


def draw_bar(count: int, max_count: int) -> str:
    if max_count == 0:
        return ""
    width = int(BAR_MAX * count / max_count)
    return "█" * width


try:
    while True:
        rc.spectrum_reset()
        time.sleep(INTERVAL_S)

        # Dose / count-rate from live buffer
        dose_rate = 0.0
        count_rate = 0.0
        for item in rc.data_buf():
            if isinstance(item, (DoseRateDB, RealTimeData, RawData)):
                dose_rate = float(item.dose_rate)
                count_rate = float(item.count_rate)

        # Spectrum accumulated since reset
        spectrum = rc.spectrum()
        counts = np.asarray(spectrum.counts, dtype=np.int64)
        total = int(counts.sum())

        # Non-zero channels → (channel, keV, count)
        hits = [
            (ch, chan_to_kev(ch), int(counts[ch]))
            for ch in range(len(counts))
            if counts[ch] > 0
        ]

        ts = time.strftime("%H:%M:%S")
        print(f"\n{ts}  dose={dose_rate:.3e} µSv/h  cps={count_rate:.1f}  "
              f"total_counts={total}  active_channels={len(hits)}")

        if hits:
            max_count = max(c for _, _, c in hits)
            print(f"  {'ch':>4}  {'keV':>7}  {'n':>5}  bar")
            for ch, kev, n in hits:
                bar = draw_bar(n, max_count)
                print(f"  {ch:>4}  {kev:>7.1f}  {n:>5}  {bar}")

except KeyboardInterrupt:
    print("\nDone.")

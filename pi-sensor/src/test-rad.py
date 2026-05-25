from radiacode import RadiaCode, RealTimeData
import numpy as np
import time

# some constants
rho_CsJ = 4.51  # density of CsJ in g/cm^3
m_sensor = rho_CsJ * 1e-3  # Volume is 1 cm^3, mass in kg
keV2J = 1.602e-16  # conversion factor keV to Joule
depositedE2doserate = keV2J * 3600 * 1e6 / m_sensor  # dose rate in µGy/h
depositedE2dose = keV2J * 1e6 / m_sensor  # dose rate in µGy/h

global a0, a1, a2  # calibration constants
# approx. calibration, overwritten by first retrieved spectrum
a0 = 0.17
a1 = 2.42
a2 = 0.0004

def Chan2En(C):
    # convert Channel number to Energy
    #  E = a0 + a1*C + a2 C^2
    return a0 + a1 * C + a2 * C**2

def En2Chan(E):
    # convert Energies to Channel Numbers
    # inverse E = a0 + a1*C + a2 C^2
    c = a0 - E
    return (np.sqrt(a1**2 - 4 * a2 * c) - a1) / (2 * a2)

# Connect to rc (USB by default)
rc = RadiaCode()

# Bluetooth connection (Linux only)
# rc = RadiaCode(bluetooth_mac="52:43:01:02:03:04")

# Connect to specific USB rc
# rc = RadiaCode(serial_number="YOUR_SERIAL_NUMBER")

serial = rc.serial_number()
fw_version = rc.fw_version()
status_flags = eval(rc.status().split(':')[1])[0]
a0, a1, a2 = rc.energy_calib()

MICROSECOND = 0.0001
MILLISECOND = 0.001

# Get current radiation measurements
data = rc.data_buf()
for record in data:
    if isinstance(record, RealTimeData):
        print(f"Dose rate: {record.dose_rate}")
        print(f"Counts: {record.count_rate}")
        # print(f"Temperature: {record.temperature}°C")
        # print(f"Charge level: {record.charge_level}%")

# Get spectrum data
spectrum = rc.spectrum()
print(f"Live time: {spectrum.duration}s")
print(f"Total counts: {sum(spectrum.counts)}")

# Configure rc
rc.set_display_brightness(0)  # 0-9 brightness level
rc.set_language('en')        # 'en' or 'ru'

# print(f"Calibration coefficients: {coefficients}")

# Reset accumulated data
# rc.dose_reset()
# rc.spectrum_reset()

# Configure rc behavior
rc.set_sound_on(False)
rc.set_vibro_on(False)
# rc.set_display_off_time(30)  # Auto-off after 30 seconds

time.sleep(2)
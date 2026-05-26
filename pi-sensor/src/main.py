import math
import os
import sys
import numpy as np
import time
from collections import deque
from typing import Any
from models.SensorData import SensorData
from models.Config import Config
from utils.Database import Database
from utils.ServerClient import ServerClient
from utils.SystemInfo import os_info, get_hex_mac_address
from utils.pi_agent import PiStreamAgent
from utils.hackrf_pi import PiHackRF

TS = 1.0
SYNC_BATCH = 50
SYNC_RETRY = 30
HARDWARE_RETRY_S = 10
CPS_PER_USVH = 35.0

GAMMA_ANOMALY_MIN_DELTA = 20.0
GAMMA_ANOMALY_SIGMA = 6.0
PRESSURE_ANOMALY_DELTA = 0.5
MAGNETIC_ANOMALY_UT = 10.0     # µT magnitude change to flag

ANOMALY_PRE_WINDOW  = 30       # readings before the trigger to persist
ANOMALY_POST_WINDOW = 15       # readings after the trigger to persist
GAS_ANOMALY_RATIO   = 0.3      # drop to <30% of baseline is anomalous

Database.connect()
Config()
SensorData()

rc = None
microPressure = None
magnetometer = None
bme680_sensor = None
last_rc_attempt = 0.0
last_pressure_attempt = 0.0
last_magnetometer_attempt = 0.0
last_bme680_attempt = 0.0
pressure_baseline: float | None = None
gamma_baseline: float | None = None
magnetic_baseline: float | None = None
gas_baseline: float | None = None

# Rolling buffer of recent sample dicts kept in memory.
# Flushed to SQLite when an anomaly is detected so the backend
# can see what was happening in the seconds before the event.
pre_buffer: deque = deque(maxlen=ANOMALY_PRE_WINDOW + 1)
post_anomaly_countdown: int = 0


def try_connect_radiacode():
    global rc, last_rc_attempt
    now = time.time()
    if now - last_rc_attempt < HARDWARE_RETRY_S:
        return
    last_rc_attempt = now
    try:
        from radiacode import RadiaCode

        rc = RadiaCode()
        print("RadiaCode connected", flush=True)
    except Exception as e:
        print(f"RadiaCode init error: {e}", file=sys.stderr, flush=True)


def try_connect_pressure():
    global microPressure, last_pressure_attempt
    now = time.time()
    if now - last_pressure_attempt < HARDWARE_RETRY_S:
        return
    last_pressure_attempt = now
    try:
        import qwiic_micropressure

        sensor = qwiic_micropressure.QwiicMicroPressure()
        if sensor.is_connected():
            microPressure = sensor
            print("Pressure sensor connected", flush=True)
        else:
            print(
                f"Pressure sensor not on I2C — retrying in {HARDWARE_RETRY_S}s",
                file=sys.stderr, flush=True,
            )
    except Exception as e:
        print(f"Pressure sensor init error: {e}", file=sys.stderr, flush=True)


def try_connect_bme680():
    global bme680_sensor, last_bme680_attempt
    now = time.time()
    if now - last_bme680_attempt < HARDWARE_RETRY_S:
        return
    last_bme680_attempt = now
    try:
        import threading
        import board  # type: ignore
        import bme680  # type: ignore

        BME680_ADDRS = [bme680.I2C_ADDR_PRIMARY, bme680.I2C_ADDR_SECONDARY]

        found_addr: list = [None]
        error: list = [None]

        def _scan():
            try:
                i2c = board.I2C()
                while not i2c.try_lock():
                    pass
                addrs = i2c.scan()
                i2c.unlock()
                print(
                    f"I2C scan (BME680): {[hex(a) for a in addrs]}",
                    flush=True,
                )
                candidates = [a for a in BME680_ADDRS if a in addrs]
                if not candidates:
                    error[0] = Exception(
                        f"BME680 not found on I2C bus "
                        f"(scanned: {[hex(a) for a in addrs]})"
                    )
                    return
                found_addr[0] = candidates[0]
            except Exception as e:
                error[0] = e

        t = threading.Thread(target=_scan, daemon=True)
        t.start()
        t.join(timeout=5.0)
        if t.is_alive():
            print(
                "BME680 I2C scan timed out (bus hung?) — skipping",
                file=sys.stderr, flush=True,
            )
            return
        if error[0]:
            raise error[0]
        if found_addr[0] is None:
            return

        sensor = bme680.BME680(found_addr[0])
        sensor.set_humidity_oversample(bme680.OS_2X)
        sensor.set_pressure_oversample(bme680.OS_4X)
        sensor.set_temperature_oversample(bme680.OS_8X)
        sensor.set_filter(bme680.FILTER_SIZE_3)
        sensor.set_gas_status(bme680.ENABLE_GAS_MEAS)
        sensor.set_gas_heater_temperature(320)
        sensor.set_gas_heater_duration(150)
        sensor.select_gas_heater_profile(0)
        bme680_sensor = sensor
        print(
            f"BME680 connected at I2C 0x{found_addr[0]:02x}", flush=True
        )
    except ImportError as e:
        print(f"bme680 library not available ({e})", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"BME680 init error: {e}", file=sys.stderr, flush=True)


def try_connect_magnetometer():
    global magnetometer, last_magnetometer_attempt
    now = time.time()
    print(f"Trying magnetometer connection...", flush=True)
    if now - last_magnetometer_attempt < HARDWARE_RETRY_S:
        return
    last_magnetometer_attempt = now
    try:
        import threading
        import board  # type: ignore
        import adafruit_mlx90393  # type: ignore

        result: list = [None]
        error: list = [None]

        MLX90393_ADDRS = [0x0C, 0x18, 0x19, 0x1A]

        def _init():
            try:
                i2c = board.I2C()
                while not i2c.try_lock():
                    pass
                addrs = i2c.scan()
                i2c.unlock()
                print(f"I2C devices found: {[hex(a) for a in addrs]}", flush=True)
                candidates = [a for a in MLX90393_ADDRS if a in addrs]
                if not candidates:
                    error[0] = Exception(
                        f"MLX90393 not found (scanned: {[hex(a) for a in addrs]})"
                    )
                    return
                result[0] = adafruit_mlx90393.MLX90393(i2c, address=candidates[0])
            except Exception as e:
                error[0] = e

        t = threading.Thread(target=_init, daemon=True)
        t.start()
        t.join(timeout=5.0)
        if t.is_alive():
            print(
                "MLX90393 init timed out (I2C bus hung?) — skipping",
                file=sys.stderr, flush=True,
            )
            return
        if error[0]:
            raise error[0]
        magnetometer = result[0]
        print("MLX90393 magnetometer connected", flush=True)
    except ImportError as e:
        print(
            (
                f"MLX90393 library not available ({e}) — retrying in "
                f"{HARDWARE_RETRY_S}s"
            ),
            file=sys.stderr,
            flush=True,
        )
    except Exception as e:
        print(f"MLX90393 init error: {e}", file=sys.stderr, flush=True)


def is_anomaly(
    gammas: list,
    kPa: float,
    has_pressure: bool,
    mag_x: float = 0.0,
    mag_y: float = 0.0,
    mag_z: float = 0.0,
    has_magnetic: bool = False,
    gas_ohms: float | None = None,
) -> bool:
    global gamma_baseline, pressure_baseline, magnetic_baseline, gas_baseline
    gamma_total = float(sum(count for _, count in gammas))
    mag_magnitude = (
        math.sqrt(mag_x ** 2 + mag_y ** 2 + mag_z ** 2)
        if has_magnetic else 0.0
    )
    anomaly = False

    if gamma_total > 0:
        if gamma_baseline is None:
            gamma_baseline = gamma_total
        else:
            gamma_delta = gamma_total - gamma_baseline
            threshold = max(
                GAMMA_ANOMALY_MIN_DELTA,
                GAMMA_ANOMALY_SIGMA * max(gamma_baseline, 1.0) ** 0.5,
            )
            anomaly = gamma_delta > threshold

    if has_pressure:
        if pressure_baseline is None:
            pressure_baseline = kPa
        elif abs(kPa - pressure_baseline) > PRESSURE_ANOMALY_DELTA:
            anomaly = True

    if has_magnetic:
        if magnetic_baseline is None:
            magnetic_baseline = mag_magnitude
        elif abs(mag_magnitude - magnetic_baseline) > MAGNETIC_ANOMALY_UT:
            anomaly = True

    if gas_ohms is not None and gas_ohms > 0:
        if gas_baseline is None:
            gas_baseline = gas_ohms
        elif gas_ohms < gas_baseline * GAS_ANOMALY_RATIO:
            # Sharp VOC spike causes resistance to drop significantly
            anomaly = True

    if not anomaly:
        if gamma_total > 0 and gamma_baseline is not None:
            gamma_baseline = gamma_baseline * 0.98 + gamma_total * 0.02
        if has_pressure and pressure_baseline is not None:
            pressure_baseline = pressure_baseline * 0.99 + kPa * 0.01
        if has_magnetic and magnetic_baseline is not None:
            magnetic_baseline = magnetic_baseline * 0.99 + mag_magnitude * 0.01
        if gas_ohms is not None and gas_ohms > 0 and gas_baseline is not None:
            gas_baseline = gas_baseline * 0.995 + gas_ohms * 0.005

    return anomaly


def read_radiacode_rates(device: Any) -> tuple[float, float]:
    """Return (dose_rate_usvh, count_rate_cps) from the device buffer.

    DoseRateDB records carry the calibrated device dose rate. RealTimeData and
    RawData update more frequently, so use their count rate and derive dose
    from cps instead of relying on the raw dose field units.
    """
    dose_rate_usvh = 0.0
    count_rate_cps = 0.0

    for item in device.data_buf() or []:
        item_type = item.__class__.__name__
        if hasattr(item, "count_rate"):
            count_rate_cps = float(item.count_rate)
        if item_type == "DoseRateDB" and hasattr(item, "dose_rate"):
            dose_rate_usvh = float(item.dose_rate)

    if dose_rate_usvh == 0.0 and count_rate_cps > 0.0:
        dose_rate_usvh = count_rate_cps / CPS_PER_USVH

    return dose_rate_usvh, count_rate_cps


# ── Pi stream agent ───────────────────────────────────────────────────────────
_app_host = os.environ.get("GAMMA_APP_HOST", "")
_app_port = int(os.environ.get("GAMMA_APP_PORT", "8766"))
_db_path = Database.conn.execute("PRAGMA database_list").fetchone()[2]
pi_agent: PiStreamAgent | None = None

if _app_host:
    pi_agent = PiStreamAgent(app_host=_app_host, app_port=_app_port, db_path=_db_path)
    print(f"Pi agent connecting to gamma-app at {_app_host}:{_app_port}")
else:
    print("GAMMA_APP_HOST not set — Pi streaming disabled; HTTP sync only")

# ── HackRF sweep (if available) ───────────────────────────────────────────────
_hackrf: PiHackRF | None = None
_hackrf_active = False

if pi_agent and PiHackRF.is_available():
    def _publish_sensor_status() -> None:
        if pi_agent:
            pi_agent.update_sensors(
                radiacode=rc is not None,
                pressure=microPressure is not None,
                hackrf=_hackrf_active,
                magnetic=magnetometer is not None,
                bme680=bme680_sensor is not None,
            )

    def _on_hackrf_status(active: bool) -> None:
        global _hackrf_active
        _hackrf_active = active
        _publish_sensor_status()

    def _on_rf_frame(frame: dict) -> None:
        if pi_agent:
            pi_agent.enqueue_rf(frame)

    _hackrf = PiHackRF(on_frame=_on_rf_frame, on_status=_on_hackrf_status)
    if _hackrf.start():
        print("HackRF sweep monitor started")
    else:
        _hackrf = None

# ── HTTP server registration ──────────────────────────────────────────────────
info = os_info()
server = ServerClient(hostname=info['hostname'], mac=get_hex_mac_address())

sensor_id: int | None = None
online: bool = False
last_sync_attempt: float = 0


def try_http_sync():
    global sensor_id, online, last_sync_attempt
    now = time.time()
    if not online and (now - last_sync_attempt) < SYNC_RETRY:
        return
    last_sync_attempt = now
    if not sensor_id:
        registered = server.register()
        if not registered:
            online = False
            return
        Config.set('sensor_id', registered)
        sensor_id = registered
    unsynced = SensorData.find_all(
        synced=False,
        limit=SYNC_BATCH,
        anomaly_only=True,
    )
    if not unsynced:
        online = True
        return
    payload = [s.to_dict() for s in unsynced]
    if server.post_samples(sensor_id, payload):
        online = True
        SensorData.mark_synced([s.id for s in unsynced])
        print(f"HTTP synced {len(unsynced)} samples")
    else:
        online = False


raw = Config.get('sensor_id')
if raw:
    sensor_id = int(raw)
    print(f"Loaded sensor_id={sensor_id} from config")
else:
    registered = server.register()
    if registered:
        Config.set('sensor_id', registered)
        sensor_id = registered
        online = True
        print(f"Registered with HTTP server, sensor_id={sensor_id}")
    else:
        print("HTTP server unreachable at startup — will retry")

# ── Collection loop ───────────────────────────────────────────────────────────
print("Starting collection loop. Press Ctrl+C to stop.")

try:
    while True:
        rc_was = rc is not None
        pressure_was = microPressure is not None
        magnetometer_was = magnetometer is not None
        bme680_was = bme680_sensor is not None

        if rc is None:
            try_connect_radiacode()
        if microPressure is None:
            try_connect_pressure()
        if magnetometer is None:
            try_connect_magnetometer()
        if bme680_sensor is None:
            try_connect_bme680()

        if pi_agent and (
            rc_was != (rc is not None) or
            pressure_was != (microPressure is not None) or
            magnetometer_was != (magnetometer is not None) or
            bme680_was != (bme680_sensor is not None)
        ):
            pi_agent.update_sensors(
                radiacode=rc is not None,
                pressure=microPressure is not None,
                hackrf=_hackrf_active,
                magnetic=magnetometer is not None,
                bme680=bme680_sensor is not None,
            )

        # Read gamma + dose
        gammas = []
        dose_rate_usvh = 0.0
        count_rate_cps = 0.0
        gamma_a0 = 0.0
        gamma_a1 = 1.0
        gamma_a2 = 0.0
        gamma_channels = 1024

        if rc is not None:
            try:
                # Dose rate from device buffer (before resetting spectrum)
                try:
                    dose_rate_usvh, count_rate_cps = read_radiacode_rates(rc)
                except Exception as de:
                    print(f"Dose read: {de}", file=sys.stderr, flush=True)

                # Spectrum accumulation
                rc.spectrum_reset()
                time.sleep(TS)
                spectrum = rc.spectrum()
                counts = np.asarray(spectrum.counts)
                gammas = [
                    (int(i), int(counts[i]))
                    for i in range(len(counts)) if counts[i] > 0
                ]
                gamma_a0 = float(getattr(spectrum, 'a0', 0.0))
                gamma_a1 = float(getattr(spectrum, 'a1', 1.0))
                gamma_a2 = float(getattr(spectrum, 'a2', 0.0))
                gamma_channels = int(
                    getattr(spectrum, 'channels', len(counts))
                )
                # Fallback count rate from spectrum if data_buf was empty
                if count_rate_cps == 0.0 and gammas:
                    count_rate_cps = (
                        sum(c for _, c in gammas) / TS
                    )
            except Exception as e:
                print(
                    f"RadiaCode read error: {e} — will retry",
                    file=sys.stderr, flush=True,
                )
                rc = None
                time.sleep(TS)
        else:
            time.sleep(TS)

        # Read pressure
        kPa = 0.0
        if microPressure is not None:
            try:
                kPa = microPressure.read_pressure(
                    microPressure.kPressureKpa
                )
            except Exception as e:
                print(
                    f"Pressure read error: {e} — will retry",
                    file=sys.stderr, flush=True,
                )
                microPressure = None

        # Read BME680 (temp, humidity, pressure, gas resistance)
        bme_temp = 0.0
        bme_humidity = 0.0
        bme_pressure_kpa = 0.0
        bme_gas_ohms: float | None = None
        if bme680_sensor is not None:
            try:
                if bme680_sensor.get_sensor_data():
                    bme_temp = bme680_sensor.data.temperature
                    bme_humidity = bme680_sensor.data.humidity
                    bme_pressure_kpa = bme680_sensor.data.pressure / 10.0  # hPa → kPa
                    if bme680_sensor.data.heat_stable:
                        bme_gas_ohms = float(bme680_sensor.data.gas_resistance)
            except Exception as e:
                print(f"BME680 read error: {e} — will retry", file=sys.stderr, flush=True)
                bme680_sensor = None

        # Read magnetic field (MLX90393 reports microteslas)
        mag_x = 0.0
        mag_y = 0.0
        mag_z = 0.0
        if magnetometer is not None:
            try:
                mx, my, mz = magnetometer.magnetic
                mag_x = float(mx)
                mag_y = float(my)
                mag_z = float(mz)
            except Exception as e:
                print(
                    f"MLX90393 read error: {e} — will retry",
                    file=sys.stderr,
                    flush=True,
                )
                magnetometer = None

        # BME680 overrides the discrete pressure sensor if both are present
        effective_kpa = bme_pressure_kpa if bme680_sensor is not None else kPa

        sample = SensorData()
        sample.timestamp = int(time.time() * 1000)
        sample.pressure = effective_kpa
        sample.humidity = bme_humidity
        sample.temp = bme_temp
        sample.mag_x = mag_x
        sample.mag_y = mag_y
        sample.mag_z = mag_z
        sample.gamma = gammas
        sample.dose_rate_usvh = dose_rate_usvh
        sample.count_rate_cps = count_rate_cps
        sample.duration_s = TS
        sample.a0 = gamma_a0
        sample.a1 = gamma_a1
        sample.a2 = gamma_a2
        sample.n_channels = gamma_channels
        sample.gas_resistance = bme_gas_ohms

        # Keep the last ANOMALY_PRE_WINDOW readings in memory so we can
        # persist them when an anomaly fires (giving the backend context
        # about what was happening before the event).
        pre_buffer.append(sample.to_dict())

        anomaly = is_anomaly(
            gammas, effective_kpa,
            microPressure is not None or bme680_sensor is not None,
            mag_x, mag_y, mag_z, magnetometer is not None,
            gas_ohms=bme_gas_ohms,
        )
        sample.is_anomaly = anomaly

        gas_str = f"  gas={bme_gas_ohms:.0f}Ω" if bme_gas_ohms is not None else ""
        bme_str = f"  T={bme_temp:.1f}°C  H={bme_humidity:.1f}%" if bme680_sensor is not None else ""
        print(
            f"ts={sample.timestamp} "
            f"pressure={effective_kpa:.2f} kPa"
            f"{bme_str}{gas_str}  "
            f"gamma_bins={len(gammas)}  "
            f"dose={dose_rate_usvh:.4f} μSv/h  "
            f"cps={count_rate_cps:.1f}  "
            f"mag=({mag_x:.1f},{mag_y:.1f},{mag_z:.1f}) μT"
            + ("  [ANOMALY]" if anomaly else ""),
            flush=True,
        )

        if anomaly:
            # Flush the entire pre-buffer (including the triggering reading)
            # to SQLite so these survive a disconnect and replay on reconnect.
            saved = 0
            for buffered in list(pre_buffer):
                ctx = SensorData()
                ctx.timestamp      = buffered.get("timestamp", sample.timestamp)
                ctx.pressure       = buffered.get("pressure", 0.0)
                ctx.humidity       = buffered.get("humidity", 0.0)
                ctx.temp           = buffered.get("temp", 0.0)
                ctx.mag_x          = buffered.get("mag_x", 0.0)
                ctx.mag_y          = buffered.get("mag_y", 0.0)
                ctx.mag_z          = buffered.get("mag_z", 0.0)
                ctx.gamma          = buffered.get("gamma", [])
                ctx.dose_rate_usvh = buffered.get("dose_rate_usvh")
                ctx.count_rate_cps = buffered.get("count_rate_cps")
                ctx.duration_s     = buffered.get("duration_s")
                ctx.a0             = buffered.get("a0")
                ctx.a1             = buffered.get("a1")
                ctx.a2             = buffered.get("a2")
                ctx.n_channels     = buffered.get("n_channels")
                ctx.gas_resistance = buffered.get("gas_resistance")
                ctx.is_anomaly     = True
                try:
                    ctx.save()
                    saved += 1
                except Exception as e:
                    print(f"Context save error: {e}", file=sys.stderr, flush=True)
            pre_buffer.clear()
            post_anomaly_countdown = ANOMALY_POST_WINDOW
            print(
                f"Anomaly: persisted {saved} context readings "
                f"(pre-window + trigger, bins={len(gammas)}, kPa={kPa:.2f})",
                flush=True,
            )
        elif post_anomaly_countdown > 0:
            # Post-event window: keep saving so the backend sees the decay.
            post_anomaly_countdown -= 1
            sample.is_anomaly = True
            try:
                sample.save()
            except Exception as e:
                print(f"Post-window save error: {e}", file=sys.stderr, flush=True)

        if pi_agent:
            if pi_agent.connected:
                pi_agent.enqueue(sample.to_dict())
        else:
            try_http_sync()

except KeyboardInterrupt:
    print("\nStopped.")
except Exception as e:
    print(f"Unexpected error: {e}", file=sys.stderr)
finally:
    if _hackrf:
        _hackrf.stop()
    Database.close()

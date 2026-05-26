"""
PiStreamAgent — WebSocket client that streams sensor data to the gamma-app.
"""
import asyncio
import json
import logging
import random
import socket
import sqlite3
import threading
import uuid
from queue import Empty, Queue

import websockets

logger = logging.getLogger("pi_agent")

RECONNECT_DELAY_MIN_S = 1
RECONNECT_DELAY_MAX_S = 20
ACK_TIMEOUT_S = 20
HEARTBEAT_INTERVAL_S = 5
REPLAY_BATCH = 200
REPLAY_ACK_TIMEOUT_S = 5

SENSOR_DATA_COLUMNS = {
    "pressure": "REAL DEFAULT 0",
    "humidity": "REAL DEFAULT 0",
    "temp": "REAL DEFAULT 0",
    "mag_x": "REAL DEFAULT 0",
    "mag_y": "REAL DEFAULT 0",
    "mag_z": "REAL DEFAULT 0",
    "gamma": "TEXT DEFAULT ''",
    "dose_rate_usvh": "REAL DEFAULT NULL",
    "count_rate_cps": "REAL DEFAULT NULL",
    "duration_s": "REAL DEFAULT NULL",
    "a0": "REAL DEFAULT NULL",
    "a1": "REAL DEFAULT NULL",
    "a2": "REAL DEFAULT NULL",
    "n_channels": "INTEGER DEFAULT NULL",
    "gas_resistance": "REAL DEFAULT NULL",
    "is_anomaly": "INTEGER DEFAULT 0",
    "synced": "INTEGER DEFAULT 0",
}


def _mac_address() -> str:
    mac = uuid.getnode()
    return ":".join(f"{(mac >> (8 * i)) & 0xff:02x}" for i in reversed(range(6)))


class PiStreamAgent:
    def __init__(self, app_host: str, db_path: str, app_port: int = 8766) -> None:
        self.url = f"ws://{app_host}:{app_port}"
        self._db_path = db_path
        self._queue: Queue = Queue(maxsize=500)
        self._rf_queue: Queue = Queue(maxsize=10)
        self._sensors: dict = {
            "radiacode": False,
            "pressure": False,
            "hackrf": False,
            "magnetic": False,
            "bme680": False,
        }
        self._sensors_lock = threading.Lock()
        self._ws = None
        self._send_lock = None
        self._pending_acks: dict[int, asyncio.Future] = {}
        self._loop = None
        self._connected = False
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()
        logger.info("PiStreamAgent started, targeting %s", self.url)

    @property
    def connected(self) -> bool:
        return self._connected

    def enqueue(self, sample: dict) -> None:
        try:
            self._queue.put_nowait(sample)
        except Exception:
            pass

    def enqueue_rf(self, frame: dict) -> None:
        if self._rf_queue.full():
            try:
                self._rf_queue.get_nowait()
            except Empty:
                pass
        try:
            self._rf_queue.put_nowait(frame)
        except Exception:
            pass

    def update_sensors(
        self,
        *,
        radiacode: bool,
        pressure: bool,
        hackrf: bool = False,
        magnetic: bool = False,
        bme680: bool = False,
    ) -> None:
        with self._sensors_lock:
            changed = (
                self._sensors.get("radiacode") != radiacode
                or self._sensors.get("pressure") != pressure
                or self._sensors.get("hackrf") != hackrf
                or self._sensors.get("magnetic") != magnetic
                or self._sensors.get("bme680") != bme680
            )
            self._sensors = {
                "radiacode": radiacode,
                "pressure": pressure,
                "hackrf": hackrf,
                "magnetic": magnetic,
                "bme680": bme680,
            }
        if changed and self._loop and self._ws:
            asyncio.run_coroutine_threadsafe(
                self._send_sensors(self._ws), self._loop
            )

    async def _send_sensors(self, ws) -> None:
        try:
            with self._sensors_lock:
                sensors = dict(self._sensors)
            await self._send_json(ws, {"type": "pi_sensors", **sensors})
        except Exception:
            pass

    # ── background thread ──────────────────────────────────────────────────────

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._main())

    async def _main(self) -> None:
        retry_delay = RECONNECT_DELAY_MIN_S
        while True:
            sleep_delay = retry_delay
            try:
                await self._connect_and_stream()
                retry_delay = RECONNECT_DELAY_MIN_S
                sleep_delay = retry_delay
            except Exception as exc:
                jitter = random.uniform(0, 0.5 * retry_delay)
                sleep_delay = retry_delay + jitter
                logger.warning(
                    "Disconnected (%s) — retry in %.1fs", exc, sleep_delay
                )
            self._connected = False
            self._ws = None
            self._send_lock = None
            self._pending_acks.clear()
            self._drop_queued_samples()
            await asyncio.sleep(sleep_delay)
            retry_delay = min(RECONNECT_DELAY_MAX_S, retry_delay * 1.6)

    async def _connect_and_stream(self) -> None:
        async with websockets.connect(
            self.url,
            ping_interval=20,
            ping_timeout=60,
            open_timeout=15,
            close_timeout=5,
        ) as ws:
            self._ws = ws
            self._send_lock = asyncio.Lock()
            with self._sensors_lock:
                sensors = dict(self._sensors)
            await self._send_json(ws, {
                "type": "pi_hello",
                "hostname": socket.gethostname(),
                "mac": _mac_address(),
                **sensors,
            })

            raw = await asyncio.wait_for(ws.recv(), timeout=ACK_TIMEOUT_S)
            msg = json.loads(raw)
            if msg.get("type") != "hello_ack":
                raise RuntimeError(f"Unexpected handshake: {msg}")

            self._connected = True
            logger.info("Connected to gamma-app at %s", self.url)

            await self._stream_live(ws)

    async def _send_json(self, ws, payload: dict) -> None:
        if self._send_lock is None:
            await ws.send(json.dumps(payload))
            return
        async with self._send_lock:
            await ws.send(json.dumps(payload))

    # ── replay ────────────────────────────────────────────────────────────────

    async def _replay_unsynced(self, ws) -> None:
        loop = asyncio.get_running_loop()
        rows = await loop.run_in_executor(None, self._fetch_unsynced)
        if not rows:
            return

        logger.info("Replaying %d unsynced anomaly rows", len(rows))
        await self._send_json(ws, {"type": "pi_replay_start", "count": len(rows)})

        for (
            row_id, ts, pressure, humidity, temp, mag_x, mag_y, mag_z,
            gamma_json, dose_rate_usvh, count_rate_cps, duration_s, a0, a1,
            a2, n_channels, gas_resistance,
        ) in rows:
            try:
                gamma = json.loads(gamma_json) if gamma_json else []
            except (json.JSONDecodeError, TypeError):
                gamma = []

            data = {
                "srcId": row_id,
                "timestamp": ts,
                "pressure": pressure,
                "humidity": humidity,
                "temp": temp,
                "mag_x": mag_x,
                "mag_y": mag_y,
                "mag_z": mag_z,
                "gamma": gamma,
            }
            optional = {
                "dose_rate_usvh": dose_rate_usvh,
                "count_rate_cps": count_rate_cps,
                "duration_s": duration_s,
                "a0": a0,
                "a1": a1,
                "a2": a2,
                "n_channels": n_channels,
                "gas_resistance": gas_resistance,
            }
            data.update({k: v for k, v in optional.items() if v is not None})

            ack_future = asyncio.get_running_loop().create_future()
            self._pending_acks[row_id] = ack_future
            await self._send_json(ws, {
                "type": "pi_data",
                "is_replay": True,
                "row_id": row_id,
                "data": data,
            })

            try:
                await asyncio.wait_for(ack_future, timeout=REPLAY_ACK_TIMEOUT_S)
                await loop.run_in_executor(None, self._mark_synced, row_id)
            except asyncio.TimeoutError:
                logger.warning("Replay ack timed out at row %s; leaving backlog for later", row_id)
                break
            finally:
                self._pending_acks.pop(row_id, None)
            await asyncio.sleep(0.01)

        await self._send_json(ws, {"type": "pi_replay_end"})
        logger.info("Replay complete")

    # ── live streaming (concurrent send + recv) ───────────────────────────────

    async def _stream_live(self, ws) -> None:
        """Run send and recv concurrently so WebSocket control frames are
        always handled regardless of queue state."""
        await asyncio.gather(
            self._send_loop(ws),
            self._recv_loop(ws),
            self._heartbeat_loop(ws),
            self._replay_loop(ws),
        )

    async def _replay_loop(self, ws) -> None:
        # Let live data and heartbeat establish first; replay is best-effort.
        await asyncio.sleep(2)
        while True:
            await self._replay_unsynced(ws)
            await asyncio.sleep(30)

    async def _heartbeat_loop(self, ws) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL_S)
            with self._sensors_lock:
                sensors = dict(self._sensors)
            await self._send_json(ws, {
                "type": "pi_ping",
                "hostname": socket.gethostname(),
                **sensors,
            })

    async def _send_loop(self, ws) -> None:
        while True:
            # Drain RF queue first (non-blocking)
            while True:
                try:
                    frame = self._rf_queue.get_nowait()
                    await self._send_json(ws, {
                        "type": "pi_rf_fft",
                        "data": frame,
                    })
                except Empty:
                    break

            # Send sensor data
            try:
                sample = self._queue.get_nowait()
            except Empty:
                await asyncio.sleep(0.05)
                continue

            await self._send_json(ws, {
                "type": "pi_data",
                "is_replay": False,
                "row_id": sample.get("srcId") or None,
                "data": sample,
            })

    async def _recv_loop(self, ws) -> None:
        """Receive ACKs and any server messages without blocking the send path."""
        loop = asyncio.get_running_loop()
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "ack":
                row_id = msg.get("row_id")
                if row_id is not None:
                    pending = self._pending_acks.get(row_id)
                    if pending and not pending.done():
                        pending.set_result(True)
                    # Run SQLite write off the event loop — SD card writes can be slow
                    await loop.run_in_executor(None, self._mark_synced, row_id)

    # ── SQLite helpers ────────────────────────────────────────────────────────

    def _fetch_unsynced(self) -> list:
        db = sqlite3.connect(self._db_path)
        try:
            self._ensure_replay_schema(db)
            cols = {
                row[1] for row in db.execute("PRAGMA table_info(sensor_data)")
            }
            defaults = {
                "pressure": "0",
                "humidity": "0",
                "temp": "0",
                "mag_x": "0",
                "mag_y": "0",
                "mag_z": "0",
                "gamma": "''",
                "dose_rate_usvh": "NULL",
                "count_rate_cps": "NULL",
                "duration_s": "NULL",
                "a0": "NULL",
                "a1": "NULL",
                "a2": "NULL",
                "n_channels": "NULL",
                "gas_resistance": "NULL",
            }
            fields = ["id", "timestamp", *defaults.keys()]
            select = ", ".join(
                field if field in cols else f"{defaults[field]} AS {field}"
                for field in fields
            )
            where = (
                "synced = 0 AND is_anomaly = 1"
                if {"synced", "is_anomaly"}.issubset(cols)
                else "0 = 1"
            )
            cur = db.execute(
                f"SELECT {select} FROM sensor_data "
                f"WHERE {where} ORDER BY id ASC LIMIT ?",
                (REPLAY_BATCH,),
            )
            return cur.fetchall()
        finally:
            db.close()

    def _ensure_replay_schema(self, db: sqlite3.Connection) -> None:
        db.execute("""
            CREATE TABLE IF NOT EXISTS sensor_data (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp INTEGER NOT NULL,
                pressure REAL DEFAULT 0,
                humidity REAL DEFAULT 0,
                temp REAL DEFAULT 0,
                mag_x REAL DEFAULT 0,
                mag_y REAL DEFAULT 0,
                mag_z REAL DEFAULT 0,
                gamma TEXT DEFAULT '',
                dose_rate_usvh REAL DEFAULT NULL,
                count_rate_cps REAL DEFAULT NULL,
                duration_s REAL DEFAULT NULL,
                a0 REAL DEFAULT NULL,
                a1 REAL DEFAULT NULL,
                a2 REAL DEFAULT NULL,
                n_channels INTEGER DEFAULT NULL,
                is_anomaly INTEGER DEFAULT 0,
                synced INTEGER DEFAULT 0
            )
        """)
        existing = {
            row[1] for row in db.execute("PRAGMA table_info(sensor_data)")
        }
        changed = False
        for col, sql_type in SENSOR_DATA_COLUMNS.items():
            if col not in existing:
                db.execute(
                    f"ALTER TABLE sensor_data ADD COLUMN {col} {sql_type}"
                )
                changed = True
        if changed:
            db.commit()

    def _mark_synced(self, row_id: int) -> None:
        db = sqlite3.connect(self._db_path)
        try:
            db.execute(
                "UPDATE sensor_data SET synced = 1 WHERE id = ?", (row_id,)
            )
            db.commit()
        finally:
            db.close()

    def _drop_queued_samples(self) -> None:
        """Discard live queue after a disconnect.

        Normal samples are live-only. Anomaly samples are durable in SQLite and
        replayed from there, so keeping stale in-memory frames can duplicate
        data after an intermittent Wi-Fi drop.
        """
        while True:
            try:
                self._queue.get_nowait()
            except Empty:
                break

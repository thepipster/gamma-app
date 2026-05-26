"""
PiReceiver — WebSocket server (port 8766) that accepts connections from
Raspberry Pi sensor nodes.
"""
import asyncio
import json
import logging
import time

import websockets
from websockets.asyncio.server import ServerConnection

from ws_server import WebSocketServer

logger = logging.getLogger("pi_receiver")

PI_PORT = 8766
HANDSHAKE_TIMEOUT = 10
DISCONNECT_GRACE_S = 60


class PiReceiver:
    def __init__(
        self,
        ws_server: WebSocketServer,
        port: int = PI_PORT,
        anomaly_detector=None,
    ) -> None:
        self.ws_server = ws_server
        self.port = port
        self._anomaly_detector = anomaly_detector
        self._registry: dict[str, dict] = {}  # mac -> {sensor_id, hostname}
        self._sensors: dict[int, dict] = {}  # sensor_id -> sensor flags
        self._hostnames: dict[int, str] = {}
        self._active: dict[int, int] = {}
        self._disconnect_tasks: dict[int, asyncio.Task] = {}
        self._last_seen_ms: dict[int, int] = {}
        self._next_id = 1
        self._next_conn_id = 1

    async def serve(self) -> None:
        async with websockets.serve(
            self._handle_pi,
            "0.0.0.0",
            self.port,
            ping_interval=20,
            ping_timeout=60,
            close_timeout=5,
        ):
            logger.info("Pi receiver listening on ws://0.0.0.0:%d", self.port)
            await asyncio.Future()

    async def _handle_pi(self, ws: ServerConnection) -> None:
        sensor_id: int | None = None
        hostname: str | None = None
        conn_id: int | None = None

        try:
            sensor_id, hostname, sensors = await self._handshake(ws)
            conn_id = self._next_conn_id
            self._next_conn_id += 1
            self._active[sensor_id] = conn_id
            self._hostnames[sensor_id] = hostname
            self._sensors[sensor_id] = sensors
            self._last_seen_ms[sensor_id] = self._now_ms()
            self._cancel_disconnect(sensor_id)
            await self._publish_status(
                sensor_id, hostname,
                connected=True, replaying=False, sensors=sensors,
            )

            async for raw in ws:
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    logger.warning("Malformed JSON from Pi %s", hostname)
                    continue
                self._last_seen_ms[sensor_id] = self._now_ms()
                await self._dispatch(ws, msg, sensor_id, hostname)

        except asyncio.TimeoutError:
            logger.warning("Pi handshake timed out from %s", ws.remote_address)
        except websockets.ConnectionClosed:
            pass
        except Exception as exc:
            logger.error("Pi connection error (%s): %s", hostname, exc)
        finally:
            if sensor_id is not None and conn_id is not None:
                if self._active.get(sensor_id) == conn_id:
                    self._disconnect_tasks[sensor_id] = asyncio.create_task(
                        self._mark_disconnected_after_grace(
                            sensor_id,
                            hostname or self._hostnames.get(
                                sensor_id, "unknown"
                            ),
                            conn_id,
                        )
                    )
                logger.info(
                    "Pi connection closed: %s (sensor_id=%d)",
                    hostname, sensor_id,
                )

    async def _handshake(
        self, ws: ServerConnection
    ) -> tuple[int, str, dict]:
        raw = await asyncio.wait_for(ws.recv(), timeout=HANDSHAKE_TIMEOUT)
        msg = json.loads(raw)

        if msg.get("type") != "pi_hello":
            raise RuntimeError(f"Expected pi_hello, got: {msg.get('type')}")

        hostname: str = msg.get("hostname", "unknown")
        mac: str = msg.get("mac", "")
        sensors: dict = {
            "radiacode": bool(msg.get("radiacode", False)),
            "pressure":  bool(msg.get("pressure", False)),
            "hackrf":    bool(msg.get("hackrf", False)),
            "magnetic":  bool(msg.get("magnetic", False)),
            "bme680":    bool(msg.get("bme680", False)),
        }

        if mac not in self._registry:
            entry = {"sensor_id": self._next_id, "hostname": hostname}
            self._registry[mac] = entry
            self._next_id += 1
            logger.info(
                "Registered new Pi: %s  mac=%s  id=%d",
                hostname, mac, entry["sensor_id"],
            )
        else:
            logger.info(
                "Reconnected Pi: %s  id=%d",
                hostname, self._registry[mac]["sensor_id"],
            )

        sensor_id = self._registry[mac]["sensor_id"]
        await ws.send(json.dumps({
            "type": "hello_ack", "sensor_id": sensor_id,
        }))
        return sensor_id, hostname, sensors

    async def _dispatch(
        self,
        ws: ServerConnection,
        msg: dict,
        sensor_id: int,
        hostname: str,
    ) -> None:
        msg_type = msg.get("type")

        if msg_type == "pi_sensors":
            sensors = {
                "radiacode": bool(msg.get("radiacode", False)),
                "pressure":  bool(msg.get("pressure", False)),
                "hackrf":    bool(msg.get("hackrf", False)),
                "magnetic":  bool(msg.get("magnetic", False)),
                "bme680":    bool(msg.get("bme680", False)),
            }
            self._sensors[sensor_id] = sensors
            logger.info("Pi %s updated sensors: %s", hostname, sensors)
            await self._publish_status(
                sensor_id, hostname,
                connected=True, replaying=False, sensors=sensors,
            )

        elif msg_type == "pi_replay_start":
            count = msg.get("count", 0)
            logger.info("Pi %s starting replay of %d rows", hostname, count)
            await self._publish_status(
                sensor_id, hostname,
                connected=True, replaying=True, replay_count=count,
                sensors=self._sensors.get(sensor_id, {}),
            )

        elif msg_type == "pi_replay_end":
            logger.info("Pi %s replay complete", hostname)
            await self._publish_status(
                sensor_id, hostname,
                connected=True, replaying=False,
                sensors=self._sensors.get(sensor_id, {}),
            )

        elif msg_type == "pi_rf_fft":
            data = msg.get("data", {})
            await self.ws_server.publish("pi_rf_data", {
                "type": "pi_rf_data",
                "sensor_id": sensor_id,
                "hostname": hostname,
                "last_seen_ms": self._last_seen_ms.get(
                    sensor_id, self._now_ms()
                ),
                "data": data,
            })

        elif msg_type == "pi_ping":
            sensors = {
                "radiacode": bool(msg.get("radiacode", False)),
                "pressure":  bool(msg.get("pressure", False)),
                "hackrf":    bool(msg.get("hackrf", False)),
                "magnetic":  bool(msg.get("magnetic", False)),
                "bme680":    bool(msg.get("bme680", False)),
            }
            self._sensors[sensor_id] = sensors
            await self._publish_status(
                sensor_id,
                hostname,
                connected=True,
                replaying=False,
                sensors=sensors,
            )

        elif msg_type == "pi_data":
            row_id = msg.get("row_id")
            is_replay = msg.get("is_replay", False)
            data = msg.get("data", {})

            pi_msg = {
                "type": "pi_sensor_data",
                "sensor_id": sensor_id,
                "hostname": hostname,
                "is_replay": is_replay,
                "last_seen_ms": self._last_seen_ms.get(
                    sensor_id, self._now_ms()
                ),
                "data": data,
            }
            await self.ws_server.publish("pi_sensor_data", pi_msg)
            if self._anomaly_detector is not None:
                if not is_replay:
                    await self._anomaly_detector.on_pi_data(pi_msg)
                elif data.get("is_anomaly"):
                    await self._anomaly_detector.record_pi_replay_anomaly(
                        pi_msg
                    )

            if row_id is not None:
                await ws.send(json.dumps({"type": "ack", "row_id": row_id}))

        else:
            logger.debug(
                "Unknown message type from Pi %s: %s", hostname, msg_type
            )

    async def _publish_status(
        self,
        sensor_id: int,
        hostname: str | None,
        *,
        connected: bool,
        replaying: bool,
        sensors: dict | None = None,
        replay_count: int | None = None,
    ) -> None:
        payload: dict = {
            "type": "pi_status",
            "sensor_id": sensor_id,
            "hostname": hostname or "unknown",
            "connected": connected,
            "replaying": replaying,
            "sensors": sensors or {},
            "last_seen_ms": self._last_seen_ms.get(sensor_id),
        }
        if replay_count is not None:
            payload["replay_count"] = replay_count

        await self.ws_server.publish("pi_status", payload)

    async def _mark_disconnected_after_grace(
        self,
        sensor_id: int,
        hostname: str,
        conn_id: int,
    ) -> None:
        try:
            await asyncio.sleep(DISCONNECT_GRACE_S)
            if self._active.get(sensor_id) != conn_id:
                return
            self._active.pop(sensor_id, None)
            await self._publish_status(
                sensor_id,
                hostname,
                connected=False,
                replaying=False,
                sensors=self._sensors.get(sensor_id, {}),
            )
            logger.info(
                "Pi marked offline after %ds grace: %s (sensor_id=%d)",
                DISCONNECT_GRACE_S,
                hostname,
                sensor_id,
            )
        finally:
            if self._disconnect_tasks.get(sensor_id) is asyncio.current_task():
                self._disconnect_tasks.pop(sensor_id, None)

    def _cancel_disconnect(self, sensor_id: int) -> None:
        task = self._disconnect_tasks.pop(sensor_id, None)
        if task and not task.done():
            task.cancel()

    @staticmethod
    def _now_ms() -> int:
        return int(time.time() * 1000)

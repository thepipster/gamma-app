"""
asyncio WebSocket server with publish/subscribe fan-out.
Handles control messages from frontend and routes data frames
to subscribed clients.
"""
import asyncio
import json
import logging
from typing import Callable

import websockets
from websockets.asyncio.server import ServerConnection

logger = logging.getLogger("ws_server")

DEFAULT_STREAMS = {
    "rf_fft",
    "gamma_dose",
    "gamma_spectrum",
    "device_status",
    "samples_saved",
    "captures_list",
    "gamma_saved",
    "pi_sensor_data",
    "pi_status",
    "pi_configs",
    "pi_rf_data",
    "deploy_log",
    "anomaly_event",
    "anomaly_list",
    "anomaly_detail",
}


class WebSocketServer:
    def __init__(self, port: int = 8765) -> None:
        self.port = port
        self._subscribers: dict[str, set[ServerConnection]] = {}
        self._clients: set[ServerConnection] = set()
        self._control_handlers: dict[str, Callable] = {}
        # Cache last device_status per device for replay to new clients
        self._status_cache: dict[str, dict] = {}

    def register_control_handler(
        self, msg_type: str, handler: Callable
    ) -> None:
        self._control_handlers[msg_type] = handler

    async def publish(self, stream: str, message: dict) -> None:
        if stream in ("device_status", "pi_configs", "pi_status", "anomaly_list"):
            # Cache latest value so new clients receive it on connect
            if stream in ("pi_configs", "anomaly_list"):
                cache_key = stream
            elif stream == "pi_status":
                sid = message.get("sensor_id")
                cache_key = f"pi_status_{sid}" if sid is not None else None
            else:
                cache_key = message.get("device")
            if cache_key:
                self._status_cache[cache_key] = message

        subs = self._subscribers.get(stream, set())
        if not subs:
            return
        data = json.dumps(message)
        dead: set[ServerConnection] = set()
        for ws in list(subs):
            try:
                await ws.send(data)
            except websockets.ConnectionClosed:
                dead.add(ws)
        for ws in dead:
            self._remove_client(ws)

    async def _handle_client(self, ws: ServerConnection) -> None:
        self._clients.add(ws)
        for stream in DEFAULT_STREAMS:
            self._subscribers.setdefault(stream, set()).add(ws)

        # Replay cached device status so new clients see it immediately.
        for status_msg in self._status_cache.values():
            try:
                await ws.send(json.dumps(status_msg))
            except websockets.ConnectionClosed:
                self._remove_client(ws)
                return

        logger.info("Client connected: %s", ws.remote_address)
        try:
            async for raw in ws:
                try:
                    msg = json.loads(raw)
                    await self._dispatch_control(ws, msg)
                except json.JSONDecodeError:
                    logger.warning("Invalid JSON from client")
        except websockets.ConnectionClosedOK:
            pass
        except websockets.ConnectionClosedError as e:
            logger.warning("Client disconnected with error: %s", e)
        finally:
            self._remove_client(ws)
            logger.info("Client disconnected")

    async def _dispatch_control(self, ws: ServerConnection, msg: dict) -> None:
        msg_type = msg.get("type")
        if msg_type == "subscribe":
            streams = msg.get("streams", list(DEFAULT_STREAMS))
            for stream_set in self._subscribers.values():
                stream_set.discard(ws)
            for stream in streams:
                self._subscribers.setdefault(stream, set()).add(ws)
        elif msg_type in self._control_handlers:
            await self._control_handlers[msg_type](msg)
        else:
            logger.debug("Unhandled control message type: %s", msg_type)

    def _remove_client(self, ws: ServerConnection) -> None:
        self._clients.discard(ws)
        for stream_set in self._subscribers.values():
            stream_set.discard(ws)

    async def serve(self) -> None:
        MAX_ATTEMPTS = 15  # ~15 s before giving up
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                async with websockets.serve(
                    self._handle_client, "localhost", self.port
                ):
                    logger.info(
                        "WebSocket server listening on ws://localhost:%d",
                        self.port,
                    )
                    await asyncio.Future()
                    return
            except OSError as e:
                if attempt < MAX_ATTEMPTS:
                    logger.warning(
                        "Cannot bind port %d (attempt %d/%d): %s "
                        "— another backend running? Retrying in 1 s",
                        self.port, attempt, MAX_ATTEMPTS, e,
                    )
                    await asyncio.sleep(1.0)
                else:
                    logger.error(
                        "Cannot bind port %d after %d attempts — giving up. "
                        "Kill any other backend process and restart.",
                        self.port, MAX_ATTEMPTS,
                    )
                    raise

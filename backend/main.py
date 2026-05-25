"""
gamma-backend entry point.

Usage:
    python main.py [--port PORT]

    --port   WebSocket listen port (default 8765)
"""
import argparse
import asyncio
import logging
import os
import signal
import sys

# Ensure SoapySDR can find its plugins from the active conda env.
# Must be set before SoapySDR is imported anywhere in the process.
_conda_prefix = os.environ.get("CONDA_PREFIX", "")
if _conda_prefix:
    _plugin_dir = os.path.join(_conda_prefix, "lib", "SoapySDR", "modules0.8")
    if os.path.isdir(_plugin_dir):
        existing = os.environ.get("SOAPY_SDR_PLUGIN_PATH", "")
        if _plugin_dir not in existing:
            os.environ["SOAPY_SDR_PLUGIN_PATH"] = (
                _plugin_dir + (":" + existing if existing else "")
            )

from ws_server import WebSocketServer  # noqa: E402
from hackrf_stream import HackRFStream  # noqa: E402
from radiacode_stream import RadiacodeStream  # noqa: E402
from pi_receiver import PiReceiver  # noqa: E402
from pi_config import PiConfigStore  # noqa: E402
from pi_deployer import PiDeployer  # noqa: E402
from anomaly_detector import AnomalyDetector  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="gamma-backend")
    p.add_argument("--port", type=int, default=8765)
    return p.parse_args()


async def main() -> None:
    args = parse_args()
    server = WebSocketServer(port=args.port)
    detector = AnomalyDetector(server=server)
    hackrf = HackRFStream(server=server, anomaly_detector=detector)
    radiacode = RadiacodeStream(server=server, anomaly_detector=detector)
    pi_receiver = PiReceiver(
        ws_server=server, anomaly_detector=detector
    )
    pi_store = PiConfigStore()
    deployer = PiDeployer(publish=server.publish)

    async def _publish_configs() -> None:
        await server.publish("pi_configs", {
            "type": "pi_configs",
            "configs": pi_store.all(),
        })

    async def _handle_get_pi_configs(_msg: dict) -> None:
        await _publish_configs()

    async def _handle_save_pi_config(msg: dict) -> None:
        saved = pi_store.save(msg.get("config", {}))
        logger.info("Saved Pi config: %s", saved.get("name"))
        await _publish_configs()

    async def _handle_delete_pi_config(msg: dict) -> None:
        pi_store.delete(msg.get("id", ""))
        await _publish_configs()

    async def _handle_deploy_pi(msg: dict) -> None:
        pi_id = msg.get("id", "")
        config = pi_store.get(pi_id)
        if not config:
            embedded = msg.get("config")
            if embedded:
                config = pi_store.save(embedded)
                logger.info("deploy_pi: saved embedded config for %s", pi_id)
            else:
                logger.warning("deploy_pi: unknown id %s and no embedded config", pi_id)
                await server.publish("deploy_log", {
                    "type": "deploy_log",
                    "pi_id": pi_id,
                    "line": "Error: Pi config not found. Re-open Pi Manager to re-sync.",
                    "level": "failed",
                })
                return
        asyncio.create_task(deployer.deploy(config))

    async def _handle_test_pi_connection(msg: dict) -> None:
        pi_id = msg.get("id", "")
        config = pi_store.get(pi_id)
        if not config:
            embedded = msg.get("config")
            if embedded:
                config = pi_store.save(embedded)
                logger.info("test_pi_connection: saved embedded config for %s", pi_id)
            else:
                await server.publish("deploy_log", {
                    "type": "deploy_log",
                    "pi_id": pi_id,
                    "line": "Error: Pi config not found.",
                    "level": "failed",
                })
                return
        asyncio.create_task(deployer.test_connection(config))

    server.register_control_handler("get_pi_configs", _handle_get_pi_configs)
    server.register_control_handler("save_pi_config", _handle_save_pi_config)
    server.register_control_handler("delete_pi_config", _handle_delete_pi_config)
    server.register_control_handler("deploy_pi", _handle_deploy_pi)
    server.register_control_handler("test_pi_connection", _handle_test_pi_connection)

    loop = asyncio.get_event_loop()

    def _shutdown() -> None:
        logger.info("Shutdown signal received")
        for task in asyncio.all_tasks(loop):
            task.cancel()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _shutdown)

    async with asyncio.TaskGroup() as tg:
        tg.create_task(server.serve())
        tg.create_task(hackrf.run())
        tg.create_task(radiacode.run())
        tg.create_task(pi_receiver.serve())
        tg.create_task(_publish_configs())
        tg.create_task(detector.send_initial_list())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Backend stopped by user")
    except asyncio.CancelledError:
        logger.info("Backend cancelled — exiting")
    except ExceptionGroup as eg:
        for exc in eg.exceptions:
            logger.error(
                "Unhandled task error: %s: %s", type(exc).__name__, exc
            )
        logger.error("Backend exiting due to task failure")
        sys.exit(1)
    sys.exit(0)

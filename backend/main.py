"""
gamma-backend entry point.

Usage:
    python main.py [--mock] [--port PORT]

    --mock   Run with synthetic data; no hardware required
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("main")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="gamma-backend")
    p.add_argument("--mock", action="store_true", help="Use mock hardware")
    p.add_argument("--port", type=int, default=8765)
    return p.parse_args()


async def main() -> None:
    args = parse_args()
    server = WebSocketServer(port=args.port)
    hackrf = HackRFStream(server=server, mock=args.mock)
    radiacode = RadiacodeStream(server=server, mock=args.mock)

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

import os
import requests

_host = os.environ.get("GAMMA_APP_HOST", "thor.local")
_port = int(os.environ.get("GAMMA_HTTP_PORT", "8767"))
SERVER_URL = f"http://{_host}:{_port}/api"
TIMEOUT = 5  # seconds


class ServerClient:

    def __init__(self, hostname: str, mac: str):
        self.hostname = hostname
        self.mac = mac

    def register(self) -> int | None:
        """POST /api/sensor — returns sensor id, or None if unreachable."""
        try:
            resp = requests.post(
                f"{SERVER_URL}/sensor",
                json={'hostname': self.hostname, 'mac': self.mac},
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            return resp.json()['id']
        except Exception as e:
            print(f"[ServerClient] Registration failed: {e}")
            return None

    def post_samples(self, sensor_id: int, samples: list) -> bool:
        """POST /api/sensor/:id/data — returns True on success."""
        try:
            resp = requests.post(
                f"{SERVER_URL}/sensor/{sensor_id}/data",
                json={'data': samples},
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            return True
        except Exception as e:
            print(f"[ServerClient] Post samples failed: {e}")
            return False

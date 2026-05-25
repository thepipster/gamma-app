"""
Pi sensor configuration — persistent storage in ~/.gamma-app/pi-config.json.

Each config entry:
  id        str   UUID assigned on first save
  name      str   display name
  host      str   hostname or IP (e.g. "raspberrypi.local")
  user      str   SSH username
  auth      str   "key" | "password"
  key_path  str   path to private key (when auth=="key"), default "~/.ssh/id_rsa"
  password  str   SSH password (when auth=="password"), stored in plain text
  app_host  str   hostname/IP of this Mac as seen by the Pi (e.g. "thor.local")
  app_port  int   Pi receiver port on this Mac (default 8766)
"""
import json
import logging
import uuid
from pathlib import Path

logger = logging.getLogger("pi_config")

CONFIG_PATH = Path.home() / ".gamma-app" / "pi-config.json"


class PiConfigStore:
    def __init__(self) -> None:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._configs: dict[str, dict] = {}
        self._load()

    # ── public API ─────────────────────────────────────────────────────────

    def all(self) -> list[dict]:
        return list(self._configs.values())

    def get(self, pi_id: str) -> dict | None:
        return self._configs.get(pi_id)

    def save(self, config: dict) -> dict:
        """Insert or update a config entry. Assigns an id if missing."""
        config = dict(config)
        if not config.get("id"):
            config["id"] = str(uuid.uuid4())
        # Set sensible defaults for optional fields
        config.setdefault("auth", "key")
        config.setdefault("key_path", "~/.ssh/id_rsa")
        config.setdefault("password", "")
        config.setdefault("app_port", 8766)
        self._configs[config["id"]] = config
        self._persist()
        logger.info("Saved Pi config: %s (%s)", config.get("name"), config["id"])
        return config

    def delete(self, pi_id: str) -> bool:
        if pi_id in self._configs:
            del self._configs[pi_id]
            self._persist()
            logger.info("Deleted Pi config: %s", pi_id)
            return True
        return False

    # ── private ────────────────────────────────────────────────────────────

    def _load(self) -> None:
        if not CONFIG_PATH.exists():
            return
        try:
            data = json.loads(CONFIG_PATH.read_text())
            self._configs = {c["id"]: c for c in data.get("pis", []) if "id" in c}
            logger.info("Loaded %d Pi config(s)", len(self._configs))
        except Exception as exc:
            logger.warning("Failed to load Pi configs: %s", exc)

    def _persist(self) -> None:
        try:
            CONFIG_PATH.write_text(
                json.dumps({"pis": list(self._configs.values())}, indent=2)
            )
        except Exception as exc:
            logger.error("Failed to save Pi configs: %s", exc)

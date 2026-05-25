"""
PiDeployer — SSH/SFTP deployment of Pi sensor code using paramiko.

Uploads the bundled pi-sensor source tree to the Pi, installs deps,
installs the systemd service if missing, and configures GAMMA_APP_HOST.
Every step streams log lines back via the WebSocket publish function so
the frontend can show live progress.
"""
import asyncio
import logging
import os
import stat
from pathlib import Path
from typing import Callable

logger = logging.getLogger("pi_deployer")

_BACKEND_DIR = Path(__file__).parent
_SENSOR_SRC = _BACKEND_DIR.parent / "pi-sensor"

_SKIP = {"__pycache__", ".DS_Store", "venv", "data", ".git"}
_SKIP_EXT = {".pyc"}


class PiDeployer:
    def __init__(self, publish: Callable) -> None:
        """publish is the WebSocketServer.publish coroutine."""
        self._publish = publish

    async def deploy(self, config: dict) -> None:
        pi_id = config["id"]
        loop = asyncio.get_event_loop()

        async def log(line: str, level: str = "info") -> None:
            await self._publish("deploy_log", {
                "type": "deploy_log",
                "pi_id": pi_id,
                "line": line,
                "level": level,
            })

        # Thread-safe log shim for use inside the executor thread
        def log_sync(line: str, level: str = "info") -> None:
            asyncio.run_coroutine_threadsafe(log(line, level), loop)

        await log(f"Connecting to {config['user']}@{config['host']} …")
        try:
            await loop.run_in_executor(
                None, lambda: self._run(config, log_sync)
            )
            await log("Deployment complete!", "done")
        except Exception as exc:
            logger.exception("Deployment failed for %s", config.get("name"))
            await log(f"Error: {exc}", "failed")

    async def test_connection(self, config: dict) -> None:
        pi_id = config["id"]
        loop = asyncio.get_event_loop()

        async def log(line: str, level: str = "info") -> None:
            await self._publish("deploy_log", {
                "type": "deploy_log",
                "pi_id": pi_id,
                "line": line,
                "level": level,
            })

        def log_sync(line: str, level: str = "info") -> None:
            asyncio.run_coroutine_threadsafe(log(line, level), loop)

        await log(f"Testing SSH connection to {config['user']}@{config['host']} …")
        try:
            await loop.run_in_executor(
                None, lambda: self._test_sync(config, log_sync)
            )
        except Exception as exc:
            await log(f"Connection failed: {exc}", "failed")

    # ── sync implementation (runs in thread executor) ──────────────────────

    def _connect(self, config: dict):
        import paramiko
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        kwargs: dict = {
            "hostname": config["host"],
            "username": config["user"],
            "timeout": 15,
            "banner_timeout": 30,
        }
        if config.get("auth") == "password":
            kwargs["password"] = config.get("password", "")
        else:
            key_path = os.path.expanduser(config.get("key_path") or "~/.ssh/id_rsa")
            kwargs["key_filename"] = key_path

        ssh.connect(**kwargs)
        return ssh

    def _test_sync(self, config: dict, log: Callable) -> None:
        ssh = self._connect(config)
        try:
            _, stdout, _ = ssh.exec_command("uname -a")
            info = stdout.read().decode().strip()
            log(f"Connected. {info}", "done")
        finally:
            ssh.close()

    def _run(self, config: dict, log: Callable) -> None:
        if not _SENSOR_SRC.exists():
            raise FileNotFoundError(
                f"Sensor source not found at {_SENSOR_SRC}\n"
                "Expected bundled pi-sensor directory inside gamma-app."
            )

        ssh = self._connect(config)
        log(f"SSH connected to {config['host']}")

        try:
            sftp = ssh.open_sftp()
            try:
                self._upload_files(sftp, config, log)
            finally:
                sftp.close()

            self._remote_setup(ssh, config, log)
        finally:
            ssh.close()

    # ── file upload ────────────────────────────────────────────────────────

    def _upload_files(self, sftp, config: dict, log: Callable) -> None:
        pi_user = config["user"]
        remote_base = f"/home/{pi_user}/gamma-pi-sensor"

        log("Uploading source files …")

        # Upload src/ directory recursively
        self._sftp_upload_dir(
            sftp,
            _SENSOR_SRC / "src",
            f"{remote_base}/src",
            log,
        )

        # Upload top-level support files
        for fname in ["requirements.txt", "gamma-pi-sensor.service", "start_gamma_pi_sensor.sh"]:
            local = _SENSOR_SRC / fname
            if local.exists():
                self._sftp_put(sftp, local, f"{remote_base}/{fname}")
                log(f"  ↑ {fname}")

        log("File upload complete.")

    def _sftp_upload_dir(self, sftp, local_dir: Path, remote_dir: str, log: Callable) -> None:
        self._sftp_mkdir_p(sftp, remote_dir)
        for item in sorted(local_dir.iterdir()):
            if item.name in _SKIP or item.suffix in _SKIP_EXT:
                continue
            remote_path = f"{remote_dir}/{item.name}"
            if item.is_dir():
                self._sftp_upload_dir(sftp, item, remote_path, log)
            else:
                self._sftp_put(sftp, item, remote_path)
                log(f"  ↑ {item.relative_to(_SENSOR_SRC / 'src')}")

    def _sftp_put(self, sftp, local: Path, remote: str) -> None:
        sftp.put(str(local), remote)
        # Preserve executable bit for shell scripts
        if local.suffix == ".sh" or (local.stat().st_mode & stat.S_IXUSR):
            sftp.chmod(remote, 0o755)

    def _sftp_mkdir_p(self, sftp, remote_path: str) -> None:
        parts = remote_path.lstrip("/").split("/")
        path = ""
        for part in parts:
            path = f"{path}/{part}" if path else f"/{part}"
            try:
                sftp.stat(path)
            except FileNotFoundError:
                sftp.mkdir(path)

    # ── remote commands ────────────────────────────────────────────────────

    # udev rules so USB devices are accessible without root
    _UDEV_RULES = {
        "99-radiacode.rules": (
            'SUBSYSTEM=="usb", ATTR{idVendor}=="0483", ATTR{idProduct}=="f123",'
            ' MODE="0666", GROUP="plugdev"\n'
        ),
        "99-hackrf.rules": (
            'SUBSYSTEM=="usb", ATTR{idVendor}=="1d50", ATTR{idProduct}=="6089",'
            ' MODE="0666", GROUP="plugdev"\n'
            'SUBSYSTEM=="usb", ATTR{idVendor}=="1d50", ATTR{idProduct}=="604b",'
            ' MODE="0666", GROUP="plugdev"\n'
        ),
    }

    def _remote_setup(self, ssh, config: dict, log: Callable) -> None:
        pi_user = config["user"]
        app_host = config.get("app_host", "")
        app_port = config.get("app_port", 8766)
        service_path = f"/home/{pi_user}/gamma-pi-sensor/gamma-pi-sensor.service"

        steps = [
            # System packages
            (
                "Installing system packages …",
                "sudo apt-get update -y -q"
                " && sudo apt-get install -y -q"
                " hackrf libhackrf-dev swig python3-dev liblgpio-dev"
                " 2>/dev/null || true",
            ),
            # Ensure user is in required groups
            (
                "Adding user to device groups …",
                f"sudo usermod -a -G plugdev,i2c,dialout,gpio {pi_user} 2>/dev/null || true",
            ),
            # Enable I2C
            (
                "Enabling I2C …",
                "sudo raspi-config nonint do_i2c 0 2>/dev/null || true",
            ),
            # Install udev rules
            (
                "Installing udev rules …",
                " && ".join(
                    f"printf '{content}' | sudo tee /etc/udev/rules.d/{name} > /dev/null"
                    for name, content in self._UDEV_RULES.items()
                ) + " && sudo udevadm control --reload-rules && sudo udevadm trigger",
            ),
            # Create venv if missing
            (
                "Setting up Python venv …",
                "cd ~/gamma-pi-sensor && ([ -d venv ] || python3 -m venv venv)",
            ),
            # Install deps
            (
                "Installing Python dependencies …",
                "cd ~/gamma-pi-sensor && source venv/bin/activate"
                " && pip install -q --upgrade -r requirements.txt",
            ),
            # Install systemd service
            (
                "Installing systemd service …",
                f"sudo cp {service_path} /etc/systemd/system/gamma-pi-sensor.service"
                f" && sudo systemctl enable gamma-pi-sensor.service 2>/dev/null || true",
            ),
            # Write GAMMA_APP_HOST drop-in
            (
                f"Configuring GAMMA_APP_HOST={app_host} …",
                f"sudo mkdir -p /etc/systemd/system/gamma-pi-sensor.service.d"
                f" && printf '[Service]\\nEnvironment=GAMMA_APP_HOST={app_host}\\n"
                f"Environment=GAMMA_APP_PORT={app_port}\\n'"
                f" | sudo tee /etc/systemd/system/gamma-pi-sensor.service.d/gamma-app-host.conf > /dev/null",
            ),
            # Reload + restart
            (
                "Restarting service …",
                "sudo systemctl daemon-reload && sudo systemctl restart gamma-pi-sensor.service",
            ),
            # Final status
            (
                "Checking service status …",
                "sudo systemctl status gamma-pi-sensor.service --no-pager --lines=5",
            ),
        ]

        for label, cmd in steps:
            log(label)
            _, stdout, stderr = ssh.exec_command(cmd, get_pty=False)
            exit_status = stdout.channel.recv_exit_status()
            for line in stdout:
                log(f"  {line.rstrip()}")
            err = stderr.read().decode().strip()
            if err and exit_status != 0:
                # Non-zero exit + stderr = real error
                raise RuntimeError(f"Command failed (exit {exit_status}): {err}")
            elif err:
                # Non-zero exit ignored (e.g. systemctl enable when already enabled)
                for line in err.splitlines():
                    log(f"  {line}", "warn")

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
import shlex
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
        app_host = config.get("app_host", "")
        app_port = config.get("app_port", 8766)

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

        # Write udev rules to /tmp (world-writable, no sudo); remote_setup
        # will sudo cp them into /etc/udev/rules.d/.  Avoids piping content
        # through sudo tee, which conflicts with the password-on-stdin trick.
        for fname, content in self._UDEV_RULES.items():
            with sftp.open(f"/tmp/.gapp_{fname}", "wb") as fh:
                fh.write(content.encode())
            log(f"  ↑ udev/{fname}")

        # Write the systemd env override so remote_setup can sudo cp it.
        svc_conf = (
            f"[Service]\n"
            f"Environment=GAMMA_APP_HOST={app_host}\n"
            f"Environment=GAMMA_APP_PORT={app_port}\n"
        )
        with sftp.open(f"{remote_base}/gamma-app-host.conf", "wb") as fh:
            fh.write(svc_conf.encode())
        log("  ↑ gamma-app-host.conf")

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
        service_path = (
            f"/home/{pi_user}/gamma-pi-sensor/gamma-pi-sensor.service"
        )
        conf_src = f"/home/{pi_user}/gamma-pi-sensor/gamma-app-host.conf"
        conf_dst = (
            "/etc/systemd/system/gamma-pi-sensor.service.d"
            "/gamma-app-host.conf"
        )

        # SSH auth and sudo password are independent: key-based SSH can still
        # need a password for sudo.  Use whatever password is in the config
        # for sudo regardless of the SSH auth method.  Falls back to plain
        # sudo (requires NOPASSWD in sudoers) if no password is supplied.
        password = config.get("password", "")
        log(f"Auth: {config.get('auth')!r}, sudo password: {'set' if password else 'not set'}")
        if password:
            pw_q = shlex.quote(password)
            sudo_init = (
                f"_GAPP_PW={pw_q}\n"
                "_gapp_sudo() { "
                "printf '%s\\n' \"$_GAPP_PW\" | sudo -S \"$@\" 2>/dev/null; "
                "}\n"
                "SUDO='_gapp_sudo'\n"
            )
        else:
            sudo_init = "SUDO='sudo'\n"

        # udev rules were written to /tmp/.gapp_* by _upload_files via SFTP.
        # sudo cp avoids piping content through the function (which would
        # consume stdin that sudo -S needs for the password).
        udev_lines = []
        for name in self._UDEV_RULES:
            udev_lines.append(
                f"$SUDO cp /tmp/.gapp_{name} /etc/udev/rules.d/{name}\n"
                f"$SUDO chmod 644 /etc/udev/rules.d/{name}"
            )
        udev_block = "\n".join(udev_lines)

        script = (
            "#!/bin/bash\n"
            "set -e\n\n"
            f"{sudo_init}\n"
            "echo \"sudo wrapper: $SUDO\"\n"

            "echo '::STEP::Installing system packages'\n"
            "$SUDO apt-get update -y -q >/dev/null 2>&1 || true\n"
            "$SUDO apt-get install -y -q hackrf libhackrf-dev swig"
            " python3-dev liblgpio-dev"
            " libglib2.0-dev libbluetooth-dev"
            " >/dev/null 2>&1 || true\n\n"

            "echo '::STEP::Adding user to device groups'\n"
            f"$SUDO usermod -a -G plugdev,i2c,dialout,gpio {pi_user}"
            " 2>/dev/null || true\n\n"

            "echo '::STEP::Enabling I2C'\n"
            "$SUDO raspi-config nonint do_i2c 0 2>/dev/null || true\n\n"

            "echo '::STEP::Installing udev rules'\n"
            f"{udev_block}\n"
            "$SUDO udevadm control --reload-rules 2>/dev/null || true\n"
            "$SUDO udevadm trigger 2>/dev/null || true\n\n"

            "echo '::STEP::Setting up Python venv'\n"
            "cd ~/gamma-pi-sensor\n"
            "[ -d venv ] || python3 -m venv venv\n\n"

            "echo '::STEP::Installing Python dependencies'\n"
            "source venv/bin/activate\n"
            "pip install -q --upgrade -r requirements.txt\n\n"

            "echo '::STEP::Installing systemd service'\n"
            f"$SUDO cp {service_path}"
            " /etc/systemd/system/gamma-pi-sensor.service || true\n"
            "$SUDO systemctl enable gamma-pi-sensor.service"
            " 2>/dev/null || true\n\n"

            f"echo '::STEP::Configuring GAMMA_APP_HOST={app_host}'\n"
            "$SUDO mkdir -p"
            " /etc/systemd/system/gamma-pi-sensor.service.d\n"
            f"$SUDO cp {conf_src} {conf_dst}\n\n"

            "echo '::STEP::Restarting service'\n"
            "$SUDO systemctl daemon-reload\n"
            "$SUDO systemctl restart gamma-pi-sensor.service"
            " 2>/dev/null || true\n\n"

            "echo '::STEP::Checking service status'\n"
            "$SUDO systemctl status gamma-pi-sensor.service"
            " --no-pager --lines=5 || true\n"
        )

        stdin, stdout, stderr = ssh.exec_command("bash -s", get_pty=False)
        stdin.channel.sendall(script.encode())
        stdin.channel.shutdown_write()

        for raw in stdout:
            line = raw.rstrip()
            if line.startswith("::STEP::"):
                log(line[8:])
            elif line:
                log(f"  {line}")

        exit_status = stdout.channel.recv_exit_status()
        err_text = stderr.read().decode().strip()
        if exit_status != 0 and err_text:
            raise RuntimeError(
                f"Command failed (exit {exit_status}): {err_text}"
            )
        elif err_text:
            for line in err_text.splitlines():
                log(f"  {line}", "warn")

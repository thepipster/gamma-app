#!/usr/bin/env bash
# Deploy the Pi sensor agent to a Raspberry Pi.
#
# Usage:
#   ./scripts/deploy-pi.sh [user@host] [app-host-ip]
#
# Arguments:
#   user@host     SSH target (default: mike@raspberrypi.local)
#   app-host-ip   IP/hostname of the Mac running gamma-app, visible to Pi
#                 (default: thor.local)
#
# What it does:
#   1. rsync pi-sensor/src/ to ~/gamma-pi-sensor/src/ on the Pi
#   2. rsync requirements.txt, service file, and start script
#   3. Installs/enables the systemd service if not already present
#   4. Writes GAMMA_APP_HOST into a systemd drop-in override
#   5. Reloads systemd and restarts the service

set -euo pipefail

PI="${1:-mike@raspberrypi.local}"
APP_HOST="${2:-thor.local}"
PI_USER="${PI%%@*}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SENSOR_DIR="$(realpath "$SCRIPT_DIR/../pi-sensor")"

if [[ ! -d "$SENSOR_DIR" ]]; then
  echo "ERROR: sensor directory not found at $SENSOR_DIR"
  echo "Expected pi-sensor directory inside gamma-app."
  exit 1
fi

echo "=== Deploying sensor code to $PI ==="
echo "    App host for Pi to stream to: $APP_HOST"
echo

ssh "$PI" "mkdir -p ~/gamma-pi-sensor/src"

# Sync source files (skip venv, __pycache__, data, .DS_Store)
rsync -avz --delete \
  --exclude='__pycache__' \
  --exclude='*.pyc' \
  --exclude='venv/' \
  --exclude='data/' \
  --exclude='.DS_Store' \
  --exclude='sensor_data.db' \
  "$SENSOR_DIR/src/" \
  "$PI:~/gamma-pi-sensor/src/"

rsync -avz \
  "$SENSOR_DIR/requirements.txt" \
  "$SENSOR_DIR/start_gamma_pi_sensor.sh" \
  "$SENSOR_DIR/gamma-pi-sensor.service" \
  "$PI:~/gamma-pi-sensor/"

echo
echo "=== Configuring service and GAMMA_APP_HOST=$APP_HOST on Pi ==="

ssh "$PI" bash <<REMOTE
set -e

# Create venv if it doesn't exist
sudo apt-get update -y -q
sudo apt-get install -y -q hackrf libhackrf-dev swig python3-dev liblgpio-dev 2>/dev/null || true

cd ~/gamma-pi-sensor
if [ ! -d venv ]; then
  echo "Creating Python venv..."
  python3 -m venv venv
fi
source venv/bin/activate

# Install/update Python deps
pip install -q --upgrade -r requirements.txt
pip install -q --upgrade websockets

# Install service file if not already in systemd
SERVICE_SRC="/home/${PI_USER}/gamma-pi-sensor/gamma-pi-sensor.service"
SERVICE_DEST="/etc/systemd/system/gamma-pi-sensor.service"

if ! sudo systemctl list-unit-files gamma-pi-sensor.service &>/dev/null || \
   [ "\$(sudo systemctl list-unit-files gamma-pi-sensor.service | grep -c gamma-pi-sensor)" -eq 0 ]; then
  echo "Installing systemd service..."
  sudo cp "\$SERVICE_SRC" "\$SERVICE_DEST"
  sudo systemctl enable gamma-pi-sensor.service
  echo "Service installed and enabled."
else
  # Update service file in case it changed
  sudo cp "\$SERVICE_SRC" "\$SERVICE_DEST"
fi

# Write drop-in override for GAMMA_APP_HOST
OVERRIDE_DIR="/etc/systemd/system/gamma-pi-sensor.service.d"
sudo mkdir -p "\$OVERRIDE_DIR"
cat <<UNIT | sudo tee "\$OVERRIDE_DIR/gamma-app-host.conf" > /dev/null
[Service]
Environment=GAMMA_APP_HOST=${APP_HOST}
UNIT

sudo systemctl daemon-reload
sudo systemctl restart gamma-pi-sensor.service
echo "Service restarted."
sleep 2
sudo systemctl status gamma-pi-sensor.service --no-pager || true
REMOTE

echo
echo "=== Done. Pi is streaming to ws://$APP_HOST:8766 ==="
echo "    Watch Pi logs:  ssh $PI 'journalctl -u gamma-pi-sensor -f'"

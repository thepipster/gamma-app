# 1. Install system dependencies
sudo apt update
sudo apt install libusb-1.0-0-dev libudev-dev

# 2. Navigate to project and activate venv
cd /home/mike/gamma-pi-sensor
source venv/bin/activate

# 3. Install Python dependencies
pip install -r requirements.txt

# 4. Add user to plugdev group
sudo usermod -a -G plugdev mike

# 5. Restart the service
sudo systemctl restart gamma-pi-sensor.service

# 6. Check if it's working
sudo systemctl status gamma-pi-sensor.service
sudo journalctl -u gamma-pi-sensor.service -f
# Copy the service file to your Pi and place it in the systemd directory
sudo cp /home/mike/gamma-pi-sensor/gamma-pi-sensor.service /etc/systemd/system/

# Reload systemd to recognize the new service
sudo systemctl daemon-reload

# Enable the service to start on boot
sudo systemctl enable gamma-pi-sensor.service

# Start the service immediately (optional, to test)
sudo systemctl start gamma-pi-sensor.service

# Check the service status
sudo systemctl status gamma-pi-sensor.service

# View logs
sudo journalctl -u gamma-pi-sensor.service -f
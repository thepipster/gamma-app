#!/bin/bash
# Script to start gamma-pi-sensor on boot via cron
# Save this as /home/mike/gamma-pi-sensor/start_gamma_pi_sensor.sh

# Wait a bit for system to fully boot
sleep 30

# Change to the project directory
cd /home/mike/gamma-pi-sensor/src

# Activate virtual environment if you have one
# source /home/mike/gamma-pi-sensor/venv/bin/activate

# Start the main script with proper logging
/usr/bin/python3 /home/mike/gamma-pi-sensor/src/main.py >> /home/mike/gamma-pi-sensor/logs/gamma-pi-sensor.log 2>&1
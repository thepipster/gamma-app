# Pi Setup

## Initial Setup

```bash
sudo apt-get update -y
sudo apt-get upgrade -y

sudo apt-get install build-essential -y
sudo apt-get install git -y
#sudo apt-get install nodejs  
sudo apt-get install python3 pip -y
sudo apt install libusb-1.0-0-dev libudev-dev -y

# To install bluepy on the zero
sudo apt-get install python3-pip libglib2.0-dev -y

mkdir gamma-pi-sensor
cd gamma-pi-sensor
mkdir logs
python3 -m venv venv
source venv/bin/activate

pip3 install bluepy
pip3 install --upgrade radiacode
pip3 install numpy
pip3 install pyusb
pip3 install requests
pip3 install sparkfun-qwiic-micropressure

```

## Notes

To modify settings after initial setup you can run;

```bash
sudo raspi-config
```

On Mac, use a virtual environment;

```bash
python3 -m venv venv
source venv/bin/activate

```

## Raspberry Pi Install

To resolve issues installing `bluepy` do;

```bash
pip3 install pyserial RPi.GPIO agps3
```

To resolve permission issues with USB devices and serial ports:

```bash
# Add your user to the dialout and plugdev groups
sudo usermod -a -G dialout $USER
sudo usermod -a -G plugdev $USER

# IMPORTANT: Log out and log back in for group changes to take effect
# Or run: newgrp dialout

# Find the usb info by running
lsusb


# EXample output
Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub
Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub
Bus 003 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub
Bus 003 Device 002: ID 0483:f123 STMicroelectronics RadiaCode-110
Bus 004 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub

# In this examnple, create a rule
sudo nano /etc/udev/rules.d/99-radiacode-permissions.rules

# Add this line to the file:
SUBSYSTEM=="usb", ATTR{idVendor}=="0483", ATTR{idProduct}=="f123", MODE="0666", GROUP="plugdev"

# Then reload udev rules
sudo udevadm control --reload-rules
sudo udevadm trigger

```

## Setting up QWIIC for SparkFun pressure sensor

Enable I2C by;

```bash
sudo raspi-config nonint do_i2c 0
```

## GPS

```bash
sudo apt-get install gpsd gpsd-clients python3-gps

sudo nano /etc/default/gpsd

# Change it to:

DEVICES="/dev/ttyS0"
GPSD_OPTIONS="-n"
START_DAEMON="true"

sudo systemctl enable gpsd
sudo systemctl start gpsd
sudo systemctl status gpsd

# Then restart gpsd:
sudo systemctl restart gpsd
```


To allow access to the GPS HAT USB do the following;


```bash
sudo nano /etc/udev/rules.d/99-serial.rules

# Add this line:
KERNEL=="ttyS0", GROUP="dialout", MODE="0660"

# Then reload udev rules
sudo udevadm control --reload-rules
sudo udevadm trigger


```

## To Run

```bash
source venv/bin/activate
python3 src/basic.py
```

```bash
## Run on boot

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
```
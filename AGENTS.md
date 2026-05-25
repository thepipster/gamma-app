# Gamma APP

## Overview

This is a desktop application to show live sensor data to help find and identify gamma and RF anomolies in the detection of UAP.
This application will interface with a HackRF and a Radiocode 110 gamma sensor. It displays RF and gamma spectrum and and help identify anomolies and record that data.

The entire purpose of this application is to monitor sensors, right now the SDR and the radiacode, and watch for anomolous events that could indicate a UFO - such as a gamma burst, RF burst. If detetected, we want to be able to "zoom in" on that event and make sure we record the data for future playback and further analysis

## Recommended: Tauri + Vue/TypeScript + Python sidecar

### Frontend: Tauri 2 with Vue 3 + TypeScript
Tauri gives you a Rust-based shell hosting a webview, so your Vue app gets a small binary (10–20 MB vs Electron's 100+ MB), much lower memory use, and proper macOS code signing/notarization workflows out of the box. You write almost no Rust — Tauri commands and sidecar management are well documented. For waterfall/FFT visualizations you can use WebGL via something like regl or three.js, or Canvas2D if your sample rates are modest.

### Backend: Python sidecar (spawned by Tauri)
This is where the SDR ecosystem actually lives. Use SoapySDR with the HackRF module — it abstracts the radio so you can swap in RTL-SDR, Airspy, BladeRF, USRP, etc. without rewriting code. numpy/scipy for DSP, pyfftw if you need fast FFTs, and optionally gnuradio for heavier signal chains. For other sensors, Python has mature support for serial (pyserial), USB HID, I²C-over-USB adapters, MQTT, etc. — basically anything you'd plug in.

### Frontend ↔ backend transport
Stream samples and metrics over a local WebSocket or ZeroMQ socket. JSON for control messages, raw binary or MessagePack for IQ/FFT data. Don't try to send raw IQ at full sample rate to the UI — decimate and compute FFT frames in Python, then ship the display-ready arrays.

## Sensors Supported

HackRF One
Noonec RTL-SDR (Rafael Micro R820T tuner)
Radiacode 110
# ARIA-2 — Arduino UNO Q Rover Platform

Inspired by Lunokhod. A sensor-equipped mobile robot platform built on the Arduino UNO Q.

## Hardware

- **Brain:** Arduino UNO Q (QCM2290 quad A53 + STM32U5 Cortex-M33)
- **Motor Shield:** Adafruit Motor Shield V1 (L293D + 74HC595)
- **Drive:** 4× DC motors (M1+M4 via D11/D5 PWM)
- **Sensors:** HC-SR04 ultrasonic (TRIG=A3, ECHO=A5), DHT11 temp/humidity (A0), KY-018 photoresistor (A2)
- **Camera:** ESP32-CAM (192.168.0.207, MJPEG stream)
- **Servo:** Pan servo on D10

## IP Address

- ARIA: 192.168.0.190
- ESP32-CAM: 192.168.0.207

## Tools

| File | Purpose |
|------|---------|
| `tools/aria_tools.py` | Python API for the Arduino_RouterBridge RPC |
| `tools/pilot_tools.py` | High-level rover commands: scan, patrol, snapshot, sensors, report |
| `tools/radar_chart.py` | Generate polar radar charts from ultrasonic scan data |
| `tools/grab_frame.py` | Capture frames from ESP32-CAM via HTTP MJPEG stream |
| `dashboard/dashboard.py` | Live web dashboard (port 8080) with sensor charts + camera feed |

## Dashboard

```bash
# On ARIA:
python3 dashboard.py
# Open: http://192.168.0.190:8080
```

Features: Temperature, humidity, light charts + live MJPEG camera panel. Polls sensors every hour, UI refreshes every 60 seconds. Timezone: America/Mexico_City.

## Critical Rules

1. NEVER call `pinMode(OUTPUT)` on PWM pins D5, D10, D11 after `Bridge.begin()` — locks GPIO on STM32U5
2. Bridge RPC returns MUST be float type (CLI panics on int)
3. RPC handlers MUST be async (delay() blocks the thread)
4. Motor control: PWM first for reverse, direction first for forward
5. HC-SR04 can hang on cold boot — needs warm-up cycle

# turret_voice

Putting a Seeed XIAO ESP32-S3 (Sense) on a Hack Pack robot turret, so its Arduino Nano can be
commanded over Wi-Fi with MQTT.

```
Mac / Pi (MQTT broker) <--Wi-Fi--> XIAO ESP32-S3 <--UART--> Arduino Nano
```

## Status

- [x] XIAO takes uploads (blink test)
- [x] XIAO joins Wi-Fi (the external antenna must be attached)
- [ ] MQTT broker running and command round trip tested
- [ ] Wiring to the Nano
- [ ] Nano-side sketch (not written yet; needs the robot's code and free pins)

## Contents

- [docs/wiring.md](docs/wiring.md): Grove connections and the voltage divider
- [docs/setup-mac.md](docs/setup-mac.md): Arduino IDE, MQTT broker, testing, troubleshooting
- [firmware/blink](firmware/blink/blink.ino): upload check
- [firmware/bridge](firmware/bridge/bridge.ino): Wi-Fi/MQTT to serial bridge
- [pi/lan.conf](pi/lan.conf): Mosquitto config for the Pi

## MQTT topics

| Topic | Direction |
|---|---|
| `robots/turret/cmd` | to the robot |
| `robots/turret/state` | from the robot |

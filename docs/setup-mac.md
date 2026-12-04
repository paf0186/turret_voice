# Setup and testing on macOS

## Arduino IDE 2

1. Settings (Cmd-,), Additional boards manager URLs:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. Boards Manager: install **esp32** by Espressif Systems. It is large and slow; click Install once.
3. Tools: Board `XIAO_ESP32S3`, Port `/dev/cu.usbmodem...`, USB CDC On Boot `Enabled`
   (and PSRAM `OPI PSRAM` for the camera).
4. Library Manager: install **PubSubClient** by Nick O'Leary.

If an upload fails, hold BOOT while plugging in and retry.

## Bridge sketch

Copy `firmware/bridge/secrets.example.h` to `firmware/bridge/secrets.h` and fill it in.
`secrets.h` is git-ignored. `ipconfig getifaddr en0` prints the Mac's IP.

## MQTT broker

```
brew install mosquitto
printf "listener 1883 0.0.0.0\nallow_anonymous true\n" > ~/mosquitto-test.conf
/opt/homebrew/sbin/mosquitto -c ~/mosquitto-test.conf -v
```

This allows anonymous connections from anyone on the network; use it only on a trusted one.

If the Homebrew build fails, check `xcode-select --install`, or try another broker (Docker
`eclipse-mosquitto`, or `amqtt`).

## Test

```
mosquitto_sub -h localhost -t 'robots/#' -v
mosquitto_pub -h localhost -t robots/turret/cmd -m "fire"
```

Without a Nano, jumper TX-6 to RX-7: the command should come back on `robots/turret/state`.
Remove the jumper before wiring the Nano.

## Troubleshooting

- Endless dots: check the antenna, that the network is 2.4 GHz, the credentials, and WPA3-only mode.
- `failed, state=-2`: broker not reachable (IP, broker running, macOS firewall).

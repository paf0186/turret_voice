# Wiring

Uses the Grove Base for XIAO and a Grove-to-jumper cable in the port labelled **TX-6 / RX-7**
(hardware UART).

| Port label | Wire | Connect to |
|---|---|---|
| GND | black | Nano GND |
| 3V3 | red | nothing (insulate it) |
| TX-6 | white | Nano RX pin, direct |
| RX-7 | yellow | Nano TX pin, **through the divider** |

Check the colour order against the board and Seeed's pinout. With continuity mode, the yellow
jumper end should connect to D7.

On the Nano, use SoftwareSerial on two pins the robot code does not use (not D0/D1), at 9600 baud
to match the bridge.

## Voltage divider (5 V to about 3.3 V)

```
Nano TX --[ 1k ]--+-- yellow wire -> XIAO RX (D7)
                  |
                [ 2k ]
                  |
GND --------------+-- black wire -> XIAO GND
```

2.2k also works in place of 2k (about 3.4 V). A BSS138 level shifter is the no-resistor option.

Before connecting the XIAO, power the Nano and measure junction to ground: about 3.3 V with TX idle.

## Power

- From the robot: robot 5V to the XIAO **5V** pin (never 3V3), with a few hundred uF across it.
  Disconnect the robot's 5V before plugging in USB.
- Or a 3.7 V LiPo on the Grove Base battery pads. Ground stays shared with the Nano.

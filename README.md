# Yard Lights and Alarm with PanelWorks

**Step-by-step on Instructables:** [Yard Lights That Know Dusk From a Burglar: ESP32 + PanelWorks Alarm Panel](https://www.instructables.com/Yard-Lights-That-Know-Dusk-From-a-Burglar-ESP32-Pa/) (entered in the Light up the Night contest)

Outdoor lights that know dusk from a burglar. Each ESP32 node glows softly all night, goes to
full when its PIR sees someone, and, when you've armed the alarm AWAY, flashes and raises the
alarm on a [PanelWorks](https://github.com/KK4HFJ/panelworks) panel on your PC.

![The panel during an alarm](images/panel-alarm.png)

**The lights decide for themselves.** Dusk, dawn, motion and the 3-minute hold all happen on
the ESP32, so the yard stays lit with the Wi-Fi, the broker or the PC down. The panel watches,
arms, logs, and shows **TROUBLE** when a node goes quiet.

## What's here

| Path | What it is |
|---|---|
| `firmware/yard_light/` | The ESP32 sketch. `yardlight.h` is the light logic, `sun.h` sunrise/sunset (NOAA). Edit `config.h`; copy `secrets.example.h` to `secrets.h`. |
| `YardAlarm.json`, `YardAlarm.py` | The PanelWorks panel: yard map, OFF/HOME/AWAY, per-zone frames, chart, event log. `YardAlarm-tls.json` is the same panel for a TLS broker (port 8883, CA file in `YARD_CA`). |
| `yard_sim.py` | Two pretend nodes and a night in fast-forward (dusk, a cat, a car, an intruder). |
| `test/test_yardlight.cpp` | 53 PC checks of the logic and the sun maths. |
| `test/parity_test.py` | Proves `yard_sim.py`'s Python copy of the logic matches `yardlight.h` step for step. |
| `test/panel_test.py` | 35 end-to-end checks of the panel against the simulator, through PanelWorks' MCP server. |
| `docs/` | The Instructable's text and the chart script. |

## Try it with no hardware

You need Python 3.10+ with Tkinter and an MQTT broker (Mosquitto) on this PC.

```
pip install panelworks paho-mqtt
python yard_sim.py                       # a night from 16:30, one minute per second
python -m panelworks YardAlarm.json      # in a second window
```

Arm AWAY before 01:30 (sim time), when someone walks round the house. Fake motion any time:

```
mosquitto_pub -t sim/yard/driveway/motion -m 5
mosquitto_pub -t sim/yard/backdoor/fault -m 1      # a dead light sensor (0 mends it)
```

The panel's broker: `YARD_BROKER`, `YARD_PORT`, `YARD_USER`, `YARD_PASS` (default
`localhost:1883`). Exit delay: `YARD_EXIT_DELAY` (default 30 s).

## Build a node

Any ESP32 or ESP32-S3, Arduino core 3.x. Libraries: PubSubClient, ArduinoJson 7, Adafruit NeoPixel.

| | Classic ESP32 | ESP32-S3 |
|---|---|---|
| PIR (HC-SR501 or AM312) OUT | GPIO 25 | GPIO 4 |
| LDR module AO (ADC1) | GPIO 34 | GPIO 1 |
| or BH1750 SDA / SCL | 21 / 22 | 8 / 9 |
| WS2812 pixels DIN | GPIO 26 | GPIO 48 (onboard RGB) |
| or 12 V lamp MOSFET gate | GPIO 32 | GPIO 5 |
| or the onboard LED (`LAMP_BUILTIN`, the classic default) | GPIO 2 | (S3 default: RGB on 48) |

![Wiring](images/wiring.png)

Tested on real hardware (2 Dec 2026): an Axiometa Genesis Mini (`BOARD_AXIOMETA`: CDS in P4, 5x5 matrix in P3 as the lamp) and a classic ESP32 (HC-SR501 on GPIO 25, KY-018 CDS on GPIO 34 with `LDR_INVERT`, onboard LED). **Warning: power the HC-SR501 from 5 V (VIN), never 3.3 V.** It's rated 4.5-20 V; on the bench at 3.3 V it false-triggered every 3.5 s with nobody near. Its OUT pin is 3.3 V, so it connects straight to the ESP32. Start with both its pots fully anticlockwise and keep it a little away from the ESP32's antenna.

In `config.h`: `NODE_NAME` (or build with `-DNODE_NAME=\"backdoor\"`), one of `SENSOR_LDR` / `SENSOR_BH1750`, one of `LAMP_BUILTIN` /
`LAMP_PIXELS n` / `LAMP_PWM`, `LDR_INVERT` if your LDR module reads lower in light, your latitude, longitude and time zone. Axiometa Genesis Mini: add
`#define BOARD_AXIOMETA` above the pin section, and build with
`esp32:esp32:axiometa_genesis_mini:USBMode=hwcdc,CDCOnBoot=cdc` (Hardware CDC and JTAG), so uploads reset
the board without BOOT/RESET presses.

**Safety:** mains floodlights only through a listed relay or smart-switch module, never PWM.
This is a deterrent and a notifier, not a monitored alarm system.

## MQTT topics

| Topic | Direction | Payload |
|---|---|---|
| `home/yard/<node>/status` | node → | `online` / `offline` (Last Will), retained |
| `home/yard/<node>/state` | node → | JSON: level, dark, light, unit, light_ok, src, motion, mode, alarm, manual, testing, rise, set, rssi, up, clock; retained, on change and every 30 s |
| `home/yard/<node>/event` | node → | JSON: `{"ev":"motion"|"dusk"|"dawn"|"alarm"|"sensor_fault"|"sensor_ok"|"self_light"|"manual_end", ...}` |
| `home/yard/<node>/config` | node → | JSON of the settings in use, retained |
| `home/yard/<node>/light/set` | → node | `AUTO` / `ON` / `OFF` (ON/OFF go back to AUTO after an hour) |
| `home/yard/<node>/config/set` | → node | JSON: any of glow, hold, dark_on, dark_off, flash |
| `home/alarm/mode` | panel → | `OFF` / `HOME` / `AWAY`, retained |

## Tests

```
g++ -std=c++17 -Wall -Wextra -I firmware/yard_light test/test_yardlight.cpp -o test_yardlight && ./test_yardlight
python test/parity_test.py
mosquitto -d; python yard_sim.py --script none --start 18:00 -q &
YARD_EXIT_DELAY=3 python -m panelworks YardAlarm.json --port 8765 &
python test/panel_test.py
```

MIT licence. Steve Spence, KK4HFJ.

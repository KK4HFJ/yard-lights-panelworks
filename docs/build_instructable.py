"""The Instructable's text, as HTML per step, plus the images each step gets.
python docs/build_instructable.py   (run in docs/) writes instructable.json."""
import json
import re

REPO = "https://github.com/KK4HFJ/yard-lights-panelworks"
PW = "https://github.com/KK4HFJ/panelworks"
RAW = "https://raw.githubusercontent.com/KK4HFJ/yard-lights-panelworks/main/images/"

TITLE = "Yard Lights That Know Dusk From a Burglar: ESP32 + PanelWorks Alarm Panel"

INTRO = f"""
<p>Most motion floodlights do one thing: blaze on when the cat walks past, then leave you in the dark. I wanted outdoor lights that behave like they've thought about it:</p>
<ul>
<li><b>A soft glow all night</b> (15 %), so the yard is never pitch black and never a searchlight</li>
<li><b>Full brightness on motion</b>, held for 3 minutes after the last movement, then a slow fade back</li>
<li><b>Dusk and dawn that a cloud or a car's headlights can't fool</b>, with the sun's position as a back-up if the light sensor dies</li>
<li><b>An alarm when I'm away:</b> arm it AWAY and motion at night flashes the lamps and raises the alarm on my desk</li>
</ul>
<p>Each lamp is an <b>ESP32 with a PIR and a light sensor</b>, and it makes every one of those decisions itself, so the lights keep working with the Wi-Fi, the broker or the PC down. The PC runs an alarm panel I drew in <a href="{PW}">PanelWorks</a>, my free Visual Basic-style panel builder for Python: a map of the yard with the lamps glowing at their real brightness, OFF / HOME / AWAY buttons with an exit delay, a log of every event, and <b>TROUBLE</b> when a node goes quiet.</p>
<p>I built and tested it on two real nodes on my bench in Iraq: an Axiometa ESP32-S3 kit with a 5x5 LED matrix as the "driveway", and a plain ESP32 on a breadboard with an HC-SR501 PIR and a CDS cell as the "back door". No hardware? A simulator in the project plays two lamps through a whole night in a few minutes (dusk, a cat, a car, and someone walking round the house at 1:30 am), so you can try the panel tonight. Everything is on GitHub: <a href="{REPO}">{REPO}</a></p>
"""

SUPPLIES = f"""
<ul>
<li>A Windows, macOS or Linux PC, or a Raspberry Pi 4/5 with a desktop</li>
<li>Python 3.10 or newer, with Tkinter (the python.org installer includes it)</li>
<li><a href="{PW}">PanelWorks</a>, free and MIT-licensed (pip install panelworks), and paho-mqtt</li>
<li>An MQTT broker: Mosquitto on the PC or on a Pi</li>
<li>The project files: <a href="{REPO}">{REPO}</a></li>
<li><b>For each lamp:</b>
<ul>
<li>An ESP32 dev board, classic (WROOM-32) or ESP32-S3</li>
<li>A PIR motion sensor: HC-SR501 (adjustable) or AM312 (tiny)</li>
<li>A light sensor: an LDR (photoresistor) module with an analog output, or a BH1750 lux sensor</li>
<li>A lamp: to start, the dev board's own LED (GPIO 2 on a classic ESP32, the RGB LED on an S3); then WS2812 / NeoPixel LEDs, or a 12 V LED lamp with an IRLB8721 logic-level MOSFET, a 100 ohm and a 10 k resistor</li>
<li>A 5 V supply (or a 12 V supply and a 12 V to 5 V buck converter for the 12 V lamp)</li>
<li>For outdoors: a weatherproof box and cable glands</li>
</ul></li>
<li>No hardware at all? Nothing else. The simulator stands in for the lamps.</li>
</ul>
"""

STEPS = [
    ("How It Works: Who Decides What", ["how-it-connects.png"], """
<p>The one rule I built this around: <b>the lamp decides; the panel watches.</b></p>
<p>Each ESP32 reads its PIR and its light sensor about 50 times a second and works out how bright its lamp should be. That logic lives in one header file, <b>yardlight.h</b>, with no Arduino calls in it at all, so it compiles on a PC and gets tested there (53 checks), and the simulator is a line-for-line Python copy of it (a test proves they agree, step for step, over 360,000 random steps).</p>
<p>MQTT is only for news and orders:</p>
<ul>
<li>The node publishes its <b>state</b> (retained JSON: brightness, dark or light, the sensor reading, motion, mode...) whenever something changes and every 30 seconds, and <b>events</b> (motion, dusk, dawn, alarm, sensor fault).</li>
<li>The panel publishes the alarm <b>mode</b> (OFF, HOME or AWAY) as a retained message, so a node that restarts picks it up straight away. The node also keeps it in flash, so a power cut doesn't disarm the yard.</li>
<li>Each node has an MQTT <b>Last Will</b>: if it drops off the network, the broker announces "offline" for it.</li>
</ul>
<p>Shut the panel and the lamps carry on exactly as before. The network code runs in its own FreeRTOS task, so even a slow reconnect to the broker never holds up the lights.</p>
"""),
    ("Parts and Wiring", ["wiring.png", "photo-classic-breadboard.jpg"], """
<p>Pick one light sensor and one lamp per node:</p>
<ul>
<li><b>PIR:</b> on most HC-SR501 boards the pins are GND, OUT, VCC (the labels are under the white dome: it pops off). <b>VCC to 5 V (VIN), never 3.3 V</b> (see the warning below), OUT to GPIO 25 (S3: GPIO 4). The output is 3.3 V, so it goes straight to the ESP32. Set the jumper to H (repeat trigger) and <b>both pots fully anticlockwise</b>: the sketch does the hold.</li>
<li><b>LDR module:</b> 3.3 V (not 5 V), GND, signal to GPIO 34 (S3: GPIO 1). It must be an ADC1 pin: ADC2 can't be read while Wi-Fi is on. An LDR reads 0 to 100 %, not lux. Some modules (the KY-018 type, pins S, middle, -) read lower in brighter light: cover it, and if the % goes up, set LDR_INVERT in config.h. Mine read 68-70 % in room light and only 39-43 % covered once inverted, so LDR_INVERT also moves the dark/day thresholds to 45/55 %.</li>
<li><b>or BH1750:</b> 3.3 V, GND, SDA/SCL to 21/22 (S3: 8/9). It reads real lux, and because it's on I2C the sketch knows when it stops answering.</li>
<li><b>WS2812 pixels:</b> DIN through 330 ohms to GPIO 26 (S3: GPIO 48 is the onboard RGB LED), 5 V and GND from the supply, with a 1000 uF capacitor across the strip's power.</li>
<li><b>or a 12 V LED lamp:</b> an IRLB8721 MOSFET (fully on from a 3.3 V gate): gate through 100 ohms from GPIO 32 (S3: GPIO 5) with 10 k to GND, lamp between +12 V and the drain, source to GND. GND is shared with the ESP32. A buck converter makes the ESP32's 5 V from the same 12 V, which suits a solar battery nicely.</li>
</ul>
<p><b>An Axiometa Genesis Mini kit</b> needs no wiring at all: set BOARD_AXIOMETA, put the CDS module in port 4 and the 5x5 LED matrix in port 3, and the matrix is the lamp (a PIR goes on port 2 in place of the buzzer).</p><p><b>WARNING: power the PIR from 5 V, not 3.3 V.</b> The HC-SR501 needs 4.5 to 20 V on VCC; its own regulator needs the headroom. I proved this the hard way: on the ESP32's 3.3 V pin it false-triggered every 3.5 seconds with nobody in the room, and on 5 V it doesn't. Wire VCC to the 5 V (VIN) pin. The OUT pin still only gives 3.3 V, so it connects straight to the ESP32 with no level shifter. Give it its 60 s to warm up after power-on.</p><p><b>Just testing?</b> You don't need a lamp at all: with LAMP_BUILTIN (the default on a classic ESP32) the board's own LED on GPIO 2 glows, brightens and flashes exactly as a floodlight would.</p><p><b>Mains floodlights:</b> only through a listed relay or smart-switch module, and never with PWM. You lose the dimming: ON or OFF.</p>
<p><b>Where the light sensor goes:</b> shaded, looking at the sky, never at its own lamp. Step 4 shows what happens if it can see the lamp anyway.</p>
"""),
    ("Is It Dark? Hysteresis and a Settle Timer", ["dusk-hysteresis.png"], """
<p>"Is it dark?" sounds like one comparison: light &lt; threshold. Try that at dusk and the lamp flickers on and off for ten minutes, because the reading wanders back and forth across the line. A cloud switches it on in the afternoon; a car's headlights switch it off at night.</p>
<p>Two old control-engineering tricks fix it:</p>
<ul>
<li><b>Hysteresis: two thresholds, not one.</b> It becomes dark below <b>dark_on</b> (10 lux) but only becomes day again above <b>dark_off</b> (30 lux). Between them, nothing changes. A reading wobbling around 10 can't flip the lamp back off, because "day" is three times brighter.</li>
<li><b>A settle timer.</b> The reading has to stay past the threshold for <b>2 minutes</b> before the node believes it. The timer restarts every time the reading comes back.</li>
</ul>
<p>The chart is the real logic (the simulator's copy of yardlight.h) run through a made-up dusk. The cloud at 16:50 drops the reading below 10 lux for 90 seconds: not long enough. At 16:54 it really is getting dark, and 2 minutes later the lamp goes to its 15 % glow. At 17:05 a car's headlights push the reading to 60 lux, past dark_off, but only for 30 seconds, so the lamp ignores them. At 17:15 someone walks past: full brightness, held 3 minutes after they stop moving.</p>
<pre>past = dark ? (light &gt; dark_off) : (light &lt; dark_on);
if (!past)            crossing = false;                  // came back: start again
else if (!crossing) { crossing = true; since = now; }    // just crossed: start the clock
else if (now - since &gt;= settle) ... it's dusk (or dawn)</pre>
<p>Times are millis() differences in unsigned 32-bit arithmetic, so the 49-day wrap of millis() does no harm (there's a test for that too).</p>
"""),
    ("The Lamp That Fooled Its Own Sensor", [], """
<p>Here's a trap that catches every dusk-to-dawn light with the sensor in the wrong place: the lamp comes on, the sensor sees the lamp, decides it's daytime, and switches the lamp off. Now it's dark, so the lamp comes on... and it oscillates all night.</p>
<p>The node can't tell daylight from its own lamp by the reading alone. So when the reading says "dawn" while the lamp is lit, it <b>runs a test</b>: it switches the lamp off for 5 seconds (an LDR is slow to settle) and looks again.</p>
<ul>
<li>Still bright with the lamp off: it really is morning. Lamp off, "dawn" event.</li>
<li>Dark again: it was looking at itself. Lamp back on, and a <b>self_light</b> event goes to the panel, which logs "sensor sees its own lamp: move or shade it". It won't try again for 15 minutes, so a badly placed sensor costs you one 5-second blink every quarter of an hour or so, not a strobe.</li>
</ul>
<p>This isn't theory. On the Axiometa kit the CDS module sits right beside the LED matrix, and with the matrix at full it pushed its own light reading from 69 % to 92 %: plenty to fool a plain dusk-to-dawn switch. With the dawn test, the real dawn still came through cleanly: lamp off for 5 seconds, then "dawn".</p><p>The fix is still to move the sensor, but now the system tells you so instead of flickering.</p>
"""),
    ("A Back-Up for a Dead Sensor: Working Out Sunset", [], """
<p>Sensors die. An LDR's wire breaks and reads zero; a BH1750 stops answering on I2C. If "is it dark?" depended only on the sensor, a dead one could leave the yard black all night, or lit all day.</p>
<p>So once the ESP32 has the time from NTP, it works out <b>sunrise and sunset</b> for where you are, using NOAA's solar equations. In sun.h:</p>
<ul>
<li>The <b>fractional year</b> γ, in radians, from the day of the year.</li>
<li>The <b>equation of time</b>: how far the real sun runs ahead of or behind clock noon (up to about 16 minutes), as a short Fourier series in γ.</li>
<li>The sun's <b>declination</b>: how far north or south of the equator it is today (about ±23.4°), as another short series.</li>
<li>The <b>hour angle</b> of sunrise, from cos(ha) = cos(90.833°) / (cos(lat) cos(decl)) - tan(lat) tan(decl). The 90.833° allows for the sun's radius and the atmosphere bending its light.</li>
<li>Sunrise = 720 - 4 (longitude + ha) - eqtime, and sunset = 720 - 4 (longitude - ha) - eqtime, in minutes after midnight UTC.</li>
</ul>
<p>I checked it against the astral library for my farm in Tennessee, a town in northern New York, and Balad in Iraq, where I'm working as I write this, on the shortest day, the longest day and the equinox: it agrees within 2 minutes every time, which is plenty for a porch light. It also knows when there's no sunrise at all (Svalbard in December).</p>
<p>If the sensor fails, the node raises a sensor_fault event and follows the sun until the sensor comes back. If it hasn't got the time yet (no internet), it keeps its last answer.</p>
"""),
    ("Motion, Fades, and Why 15 % Looks Brighter Than 15 %", ["photo-axiometa-matrix-close.jpg"], """
<p><b>Motion:</b> on a rising edge from the PIR the lamp goes to full, and a 3-minute hold timer restarts with every movement, so it stays on while you're unloading the car and goes back to glow 3 minutes after you stop. The PIR is ignored for its first 60 seconds after power-up, because they false-trigger while they warm up.</p>
<p><b>Fades:</b> the lamp rises to full in about 1.5 s and falls in about 4 s. A fast rise lights you up when you need it; a slow fall doesn't make you jump.</p>
<p><b>Gamma:</b> our eyes respond roughly to the logarithm of the light, not the light itself. Feed an LED 15 % power and it looks nearly half as bright as full, and the top half of a fade looks like nothing is happening. So the sketch maps "percent brightness" to "percent power" through a gamma curve:</p>
<pre>power = (brightness / 100) ^ 2.2</pre>
<p>15 % brightness becomes 1.5 % power: a real glow, not a floodlight. The 12 V lamp's PWM runs at 20 kHz (above hearing, so the lamp doesn't whine) with 10-bit resolution, which leaves enough steps at the dim end for that.</p>
<p>On my bench the hold came out at exactly 3 minutes after the last wave (08:07:51 to 08:10:51), and the fade back down is gentle enough that you notice the light going, not a snap.</p><p>You can change the glow level, the hold time, the thresholds and the alarm flash over MQTT (home/yard/&lt;node&gt;/config/set with JSON), and the node keeps them in flash.</p>
"""),
    ("Arming: OFF, HOME and AWAY", ["panel-exit-delay.png"], """
<p>The alarm has three modes, sent by the panel on <b>home/alarm/mode</b>:</p>
<ul>
<li><b>OFF:</b> motion is logged; the lights work as usual.</li>
<li><b>HOME:</b> you're inside. Motion lights up and the panel chimes, like a door chime for the yard. No alarm.</li>
<li><b>AWAY:</b> motion at night sets off the alarm on that node: the lamp flashes at 1 Hz for 30 seconds, then stays at full for 10 minutes (or until you disarm), and an "alarm" event goes to the panel. In daylight the alarm is still raised, but the lamp stays off.</li>
</ul>
<p>Pressing AWAY starts a <b>30-second exit delay</b>; the panel sends AWAY only when it runs out, and OFF cancels it. Disarming (OFF or HOME) ends the alarm on every node.</p>
<p>One lesson from the bench: the node only accepts the exact words OFF, HOME and AWAY. My first version treated anything else as OFF, and clearing the retained mode on the broker sends an empty message, which quietly disarmed the yard. Now an empty or garbled message is ignored, and the saved mode stays put.</p><p>The alarm decision is made on the node, not the panel, so with the PC off the lamps still flash at an intruder. The panel is how you hear about it.</p>
<p>And when you switch a lamp ON or OFF by hand from the panel, it goes back to AUTO by itself after an hour, so nobody leaves the porch light off for a week by accident. An alarm overrides a manual OFF.</p>
"""),
    ("Flash the ESP32", ["photo-axiometa-on-desk.jpg"], """
<p>In the Arduino IDE (ESP32 core 3.x), install three libraries from the Library Manager: <b>PubSubClient</b> (Nick O'Leary), <b>ArduinoJson</b> 7 (Benoit Blanchon) and <b>Adafruit NeoPixel</b>.</p>
<p>Open firmware/yard_light/yard_light.ino, then:</p>
<ol>
<li>Copy <b>secrets.example.h</b> to <b>secrets.h</b> and put in your Wi-Fi and broker details (and the broker's CA certificate, for TLS on port 8883).</li>
<li>In <b>config.h</b>: NODE_NAME (one name per lamp, e.g. driveway, backdoor), your light sensor (SENSOR_LDR or SENSOR_BH1750), your lamp (LAMP_BUILTIN for the board's own LED, LAMP_PIXELS with the number of LEDs, or LAMP_PWM), and your latitude, longitude and time zone.</li>
<li>Pick your board (ESP32 Dev Module or ESP32S3 Dev Module) and upload. On an S3 with native USB, set USB CDC On Boot: Enabled to see the serial monitor. On the Axiometa Genesis Mini, pick <b>USB Mode: Hardware CDC and JTAG</b> (arduino-cli: <code>esp32:esp32:axiometa_genesis_mini:USBMode=hwcdc,CDCOnBoot=cdc</code>): with the USB-OTG (TinyUSB) setting the uploader can't reset the chip, and every upload needs BOOT held, then RESET pressed afterwards. On other S3 boards the same applies: if an upload only works with BOOT held, press RESET once after it finishes.</li>
</ol>
<p>The serial monitor shows "MQTT connected" and each event as it happens. Cover the light sensor with your hand for 2 minutes and the lamp goes to its glow; wave at the PIR and it goes to full. (The PIR needs its 60 seconds first.)</p>
<p>It builds for the classic ESP32 at 77 % of the flash and the S3 at 75 %, with all six sensor and lamp combinations compiling cleanly with every warning on.</p>
"""),
    ("Run the Panel (No Hardware Needed)", ["panel-day.png", "panel-night.png"], f"""
<p>With Mosquitto running, open two terminal windows in the project folder:</p>
<pre>pip install panelworks paho-mqtt
python yard_sim.py
python -m panelworks YardAlarm.json</pre>
<p>The simulator starts at 16:30 and runs a minute a second. Watch the yard go dark: the back door's LDR reads in %, the driveway's BH1750 in lux, and each node decides dusk for itself a couple of minutes apart. At 19:30 a cat sets off the back door; at 21:00 a car pulls into the driveway. Arm AWAY before 01:30...</p>
<p>The panel finds the broker on this PC by default. For yours, set environment variables before starting it: YARD_BROKER, YARD_PORT, YARD_USER and YARD_PASS. The simulator takes --broker, --user and --password.</p>
<p>Make your own visitors any time:</p>
<pre>mosquitto_pub -t sim/yard/driveway/motion -m 5
mosquitto_pub -t sim/yard/backdoor/fault -m 1</pre>
<p>The second one kills the back door's light sensor. The panel shows "sensor fault: going by the sun", and the lamp keeps glowing because the sun has set.</p>
"""),
    ("Inside the Panel: a Yard Map, an Alarm and a Log", ["panel-alarm.png", "panel-alarm-flash.png"], """
<p>The panel is one PanelWorks form (YardAlarm.json, drawn in the designer) and about 300 lines of event procedures (YardAlarm.py). The parts worth stealing:</p>
<ul>
<li><b>The MQTT control</b> subscribes to home/yard/+/state, /event, /status and home/alarm/mode. Every message arrives in one event procedure, mqtt_MessageArrived(f, topic, payload, retained), which files it by node and redraws.</li>
<li><b>The yard map is a PictureBox</b> with Scale(0, 0, 100, 75), so I draw in yard units, not pixels. Each lamp's pool of light is four circles blended from the grass colour towards warm white by its brightness (with the same square-root eye correction), and each PIR's view is a Polygon that turns red on motion. Click a lamp to cycle it AUTO, ON, OFF.</li>
<li><b>The log is a Data control and a Grid</b> with no SQL to write: f.datLog.Log({"zone": ..., "event": ...}) adds a row to a SQLite file, and the Grid bound to it shows the newest 200.</li>
<li><b>Gauges and a Chart</b> follow each lamp's brightness.</li>
</ul>
<p>While a lamp flashes, the node sends one state message saying "flash" instead of one every half second (my first version sent 62 in 30 seconds), and the panel animates the flashing on the map and the gauge itself.</p><p>When an alarm comes in, the panel lists every zone that tripped, flashes, and beeps every second until you press OFF or HOME. It stays latched even after the node's own 10-minute alarm ends: an alarm panel shouldn't forget it went off.</p>
"""),
    ("TROUBLE: Telling All Clear From I Can't See", ["panel-trouble.png", "panel-real-nodes.png"], """
<p>The most dangerous thing an alarm panel can show is "all clear" when it actually can't see. If a node's power fails or its Wi-Fi dies, the yard goes quiet, and quiet looks exactly like safe.</p>
<p>So the panel watches its nodes two ways:</p>
<ul>
<li><b>Last Will:</b> each node registers "offline" as its Last Will when it connects. If it vanishes, the broker publishes that for it, and the panel shows TROUBLE straight away.</li>
<li><b>A heartbeat:</b> nodes publish their state at least every 30 seconds. No word for 90 seconds is TROUBLE too, which catches a node that's alive but stuck, or a broker that's lost it without noticing.</li>
</ul>
<p>Both turned out to matter. To test it, my broker's login for the lamps was switched off for 3 minutes. Mosquitto dropped both nodes, but it doesn't send a Last Will for clients it drops itself, so it was the 90-second heartbeat that put TROUBLE on the panel (the second screenshot is the real panel: TROUBLE at 02:39, back online the same minute). Meanwhile the lamps kept working on their own: three walks past the back door lit it, and the node sent those motion events, with their original times, the moment it reconnected.</p><p>One more lesson, from the node's side. Once, after I'd rewired the bench, the back-door node's MQTT side went quiet without a word: no error, no retry, while its lamp carried on working. The likely cause is a socket that died mid-write: the ESP32's network library will wait up to 30 seconds per write and 120 seconds for a TLS handshake by default. Now the node uses 5 s and 10 s limits, and the light loop keeps an eye on the network task: if it stops ticking for 90 seconds, or Wi-Fi is up but MQTT has been down for 10 minutes, the board restarts itself (the lamp is dark for about a second; the arm mode comes back from flash). Each node reports how many times that has happened, and the panel shows it, so a flaky node can't hide.</p><p>The lamp on the map turns amber, its frame says "no word from the node", and the alarm frame says which node it is. When it comes back, TROUBLE clears by itself, and both ends are in the log.</p>
<p>Real alarm panels have done this for decades with end-of-line resistors on every zone. MQTT gives us the same idea for free.</p>
"""),
    ("Testing It, and Going Further", ["photo-night-full.jpg"], f"""
<p>Everything in this project is tested before it touches a ladder:</p>
<ul>
<li><b>53 checks</b> of the logic and the sun maths on a PC (test/test_yardlight.cpp): dusk and dawn, the cloud, the self-light test, motion and hold, the alarm flash, manual override, sensor faults, the millis() wrap, and the sun for three places on three dates.</li>
<li><b>A parity test</b> proving the simulator's Python logic gives the same answers as the C++ on 60 random nights.</li>
<li><b>Nine hardware checks</b> on the two real nodes over TLS: boot, sensor readings, dusk, motion and hold, dawn, the alarm flash and arming across a reset, manual switching, the panel, and losing the broker. All passed after one fix (the empty-message disarm).</li><li><b>35 end-to-end checks</b> of the panel against the simulator, driven through PanelWorks' built-in MCP server the way a person would click it: arming, exit delay, alarm, flashing, disarm, TROUBLE, sensor fault, the log.</li>
</ul>
<p>Ideas for next:</p>
<ul>
<li><b>More zones:</b> add a node name to ZONES at the top of YardAlarm.py and give it a spot on the map.</li>
<li><b>A siren:</b> the alarm event is on MQTT, so a relay node can sound a siren on home/yard/+/event.</li>
<li><b>A broker with TLS:</b> start YardAlarm-tls.json instead, with YARD_CA pointing at your broker's CA certificate.</li><li><b>Your phone:</b> python -m panelworks YardAlarm.json --web --pin 4321 serves the panel to your phone on the home Wi-Fi.</li>
<li><b>Solar:</b> the 12 V version runs straight off a small solar battery; the glow at 1.5 % power costs almost nothing.</li>
</ul>
<p>All the code, the simulator, the tests and these screenshots are MIT-licensed on GitHub: <a href="{REPO}">{REPO}</a>. Questions and improvements are welcome in the comments.</p>
<p>73, Steve KK4HFJ</p>
"""),
]


def one_line(html):
    """Instructables turns every newline in a step body into <br>, so a newline between
    <li> tags shows as an empty bullet. Keep newlines only inside <pre>, as explicit <br>."""
    parts = re.split(r"(<pre>.*?</pre>)", html.strip(), flags=re.S)
    out = []
    for part in parts:
        if part.startswith("<pre>"):
            out.append(part.replace("\n", "<br>"))
        else:
            out.append(re.sub(r">\s+<", "><", part).replace("\n", " "))
    return "".join(out)


if __name__ == "__main__":
    data = {"title": TITLE, "intro": one_line(INTRO), "supplies": one_line(SUPPLIES),
            "steps": [{"title": t, "images": [RAW + i for i in imgs], "html": one_line(h)} for t, imgs, h in STEPS],
            "cover": RAW + "photo-night-cover.jpg",
            "intro_images": [RAW + "photo-night-cover.jpg", RAW + "panel-alarm.png"]}
    json.dump(data, open("instructable.json", "w"), indent=1)
    print(len(TITLE), "chars in title;", len(data["steps"]), "steps")

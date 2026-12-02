"""yard_sim.py - two pretend outdoor light nodes and a night in fast-forward.

It speaks exactly the MQTT topics the ESP32 sketch does, and decides the lamp level with a
line-for-line Python copy of firmware/yard_light/yardlight.h (test/parity_test.py checks
the two agree). So the PanelWorks alarm panel can't tell it from real hardware.

    python yard_sim.py                       a night from 16:30, one minute per second
    python yard_sim.py --speed 120 --start 23:00
    python yard_sim.py --broker 192.168.1.10 --user me --password secret
    python yard_sim.py --script none         no visitors: send your own motion (below)

The night's visitors (sim clock): a cat at the back door 19:30, a car in the driveway
21:00, and someone walking round the house at 01:30 (arm AWAY before then!).
Fake motion any time:   mosquitto_pub -t sim/yard/driveway/motion -m 5     (5 sim seconds)
Fail a sensor:          mosquitto_pub -t sim/yard/backdoor/fault -m 1      (0 to mend it)

Running fast, the sim stretches the alarm's flash and hold so you can see them (about 10
and 40 real seconds); everything else is the firmware's logic as it is.

Needs: pip install paho-mqtt
"""
import argparse
import json
import math
import sys
import threading
import time

import paho.mqtt.client as mqtt

U32 = 0xFFFFFFFF

# ---- the logic: a copy of yardlight.h -----------------------------------------------------
MODE_OFF, MODE_HOME, MODE_AWAY = 0, 1, 2
MAN_AUTO, MAN_ON, MAN_OFF = 0, 1, 2
EV_MOTION, EV_DUSK, EV_DAWN, EV_ALARM = 1, 2, 4, 8
EV_SENSOR_FAULT, EV_SENSOR_OK, EV_SELF_LIGHT, EV_MANUAL_END = 16, 32, 64, 128
EVENT_NAMES = [(EV_MOTION, "motion"), (EV_DUSK, "dusk"), (EV_DAWN, "dawn"), (EV_ALARM, "alarm"),
               (EV_SENSOR_FAULT, "sensor_fault"), (EV_SENSOR_OK, "sensor_ok"),
               (EV_SELF_LIGHT, "self_light"), (EV_MANUAL_END, "manual_end")]
MODE_NAMES = {MODE_OFF: "OFF", MODE_HOME: "HOME", MODE_AWAY: "AWAY"}
MANUAL_NAMES = {MAN_AUTO: "AUTO", MAN_ON: "ON", MAN_OFF: "OFF"}


class Config:
    def __init__(self):
        self.glow = 15
        self.hold_s = 180
        self.dark_on = 10.0
        self.dark_off = 30.0
        self.settle_s = 120
        self.test_s = 5
        self.retest_s = 900
        self.flash = True
        self.flash_s = 30
        self.alarm_s = 600
        self.warmup_s = 60
        self.override_s = 3600


def since(then, now):
    return (now - then) & U32


class Light:
    def __init__(self):
        self.cfg = Config()
        self.begin(0, False)

    def begin(self, now, dark_at_start):
        self.boot = now
        self.dark = bool(dark_at_start)
        self.level = 0
        self.events = 0
        self.cross_since = 0
        self.crossing = False
        self.testing = False
        self.test_at = 0
        self.fooled_at = 0
        self.no_test = False
        self.motion_prev = False
        self.last_motion = 0
        self.ever_motion = False
        self.alarm = False
        self.alarm_at = 0
        self.flashing = False
        self.manual = MAN_AUTO
        self.manual_at = 0
        self.mode = MODE_OFF
        self.sensor_ok = True

    def set_mode(self, m, now):
        if m != MODE_AWAY:
            self.alarm = False
        self.mode = m

    def set_manual(self, m, now):
        self.manual = m
        self.manual_at = now

    def update(self, now, motion, light, light_ok, sun_known, sun_down):
        c = self.cfg
        if self.manual != MAN_AUTO and since(self.manual_at, now) >= c.override_s * 1000:
            self.manual = MAN_AUTO
            self.events |= EV_MANUAL_END

        if light_ok != self.sensor_ok:
            self.sensor_ok = light_ok
            self.events |= EV_SENSOR_OK if light_ok else EV_SENSOR_FAULT
            self.crossing = False
            self.testing = False

        if not self.sensor_ok:
            if sun_known and sun_down != self.dark:
                self.dark = sun_down
                self.events |= EV_DUSK if self.dark else EV_DAWN
        elif self.testing:
            if since(self.test_at, now) >= c.test_s * 1000:
                self.testing = False
                self.crossing = False
                if light > c.dark_on:
                    self.dark = False
                    self.events |= EV_DAWN
                else:
                    self.events |= EV_SELF_LIGHT
                    self.no_test = True
                    self.fooled_at = now
        else:
            past = (light > c.dark_off) if self.dark else (light < c.dark_on)
            if not past:
                self.crossing = False
            elif not self.crossing:
                self.crossing = True
                self.cross_since = now
            elif since(self.cross_since, now) >= c.settle_s * 1000:
                self.crossing = False
                if not self.dark:
                    self.dark = True
                    self.events |= EV_DUSK
                elif self.no_test and since(self.fooled_at, now) < c.retest_s * 1000:
                    pass
                else:
                    self.no_test = False
                    if self.level == 0:
                        self.dark = False
                        self.events |= EV_DAWN
                    else:
                        self.testing = True
                        self.test_at = now

        warm = since(self.boot, now) >= c.warmup_s * 1000
        motion = warm and motion
        if motion and not self.motion_prev:
            self.events |= EV_MOTION
            if self.mode == MODE_AWAY and not self.alarm:
                self.alarm = True
                self.alarm_at = now
                self.events |= EV_ALARM
        if motion:
            self.last_motion = now
            self.ever_motion = True
        self.motion_prev = motion
        if self.alarm and since(self.alarm_at, now) >= c.alarm_s * 1000:
            self.alarm = False
        busy = motion or (self.ever_motion and since(self.last_motion, now) < c.hold_s * 1000)

        self.flashing = False
        if self.testing:
            lvl = 0
        elif self.alarm and self.dark:
            if c.flash and since(self.alarm_at, now) < c.flash_s * 1000:
                self.flashing = True
                lvl = 100 if (since(self.alarm_at, now) // 500) % 2 == 0 else 0
            else:
                lvl = 100
        elif self.manual == MAN_ON:
            lvl = 100
        elif self.manual == MAN_OFF:
            lvl = 0
        elif self.dark:
            lvl = 100 if busy else c.glow
        else:
            lvl = 0
        self.level = lvl
        return lvl

    def take_events(self):
        e, self.events = self.events, 0
        return e


# ---- the pretend world ------------------------------------------------------------------------
def daylight(minute_of_day, peak, night):
    """A smooth dusk and dawn: full daylight between 07:30 and 16:20, night 17:20-06:40."""
    def ramp(t, t0, t1):                 # 0 before t0, 1 after t1, a smooth S between
        if t <= t0:
            return 0.0
        if t >= t1:
            return 1.0
        x = (t - t0) / (t1 - t0)
        return x * x * (3 - 2 * x)
    m = minute_of_day % 1440
    up = ramp(m, 6 * 60 + 30, 7 * 60 + 30) if m < 12 * 60 else 1 - ramp(m, 16 * 60 + 20, 17 * 60 + 20)
    # light from dark to full on a log scale, the way the sky really changes
    return night * (peak / night) ** up


SCRIPT = [  # (sim clock, node, seconds of motion, what it was)
    ("19:30", "backdoor", 4, "a cat"),
    ("21:00", "driveway", 25, "a car pulling in"),
    ("21:01", "backdoor", 8, "someone walking to the door"),
    ("01:30", "backdoor", 20, "someone walking round the house"),
    ("01:31", "driveway", 15, "...and down the driveway"),
]


class SimNode:
    def __init__(self, sim, name, unit, dark_on, dark_off, peak, night):
        self.sim, self.name, self.unit = sim, name, unit
        self.root = f"home/yard/{name}"
        self.peak, self.night = peak, night
        self.logic = Light()
        self.logic.cfg.dark_on, self.logic.cfg.dark_off = dark_on, dark_off
        # At 60x a 30 s flash would be over in half a second, and the 10-minute alarm in ten
        # seconds: stretch them to ~10 and ~40 real seconds so you can watch them.
        self.logic.cfg.flash_s = max(30, int(10 * sim.speed))
        self.logic.cfg.alarm_s = max(600, int(40 * sim.speed))
        self.level = 0                        # what the lamp shows (the flash runs in real time)
        self.motion_until = -1.0              # sim seconds
        self.fault = False
        self.self_light = 0.0                 # how much of our own lamp the sensor sees
        self.light = 0.0
        self.last_key = None
        self.last_state = -1e9                # sim seconds
        self.shown = 0.0

    def start(self, sim_s):
        self.light = self.read_light(sim_s)
        self.logic.begin(self.ms(sim_s), self.light < self.logic.cfg.dark_on)
        self.logic.boot = self.ms(sim_s) - self.logic.cfg.warmup_s * 1000   # already warm

    def ms(self, sim_s):
        return int(sim_s * 1000) & U32

    def read_light(self, sim_s):
        base = daylight(sim_s / 60.0, self.peak, self.night)
        return base + self.self_light * self.logic.level

    def tick(self, sim_s):
        now = self.ms(sim_s)
        self.light = self.read_light(sim_s)
        motion = sim_s < self.motion_until
        m = (sim_s / 60.0) % 1440
        rise, sset = 6 * 60 + 50, 17 * 60 + 0
        sun_down = m < rise or m >= sset
        lvl = self.logic.update(now, motion, self.light, not self.fault, True, sun_down)
        if self.logic.flashing:
            lvl = 100                         # like the node: report "flash", the panel animates it
        self.level = lvl
        ev = self.logic.take_events()
        for bit, name in EVENT_NAMES:
            if ev & bit:
                self.sim.pub(f"{self.root}/event",
                             json.dumps({"ev": name, "light": round(self.light, 1), "level": lvl,
                                         "clock": self.sim.clock(sim_s)}))
                self.sim.say(f"{self.sim.clock(sim_s)}  {self.name}: {name}")
        self.publish_state(sim_s, motion, force=bool(ev))

    def publish_state(self, sim_s, motion, force=False):
        L = self.logic
        key = (self.level, L.flashing, L.dark, motion, L.mode, L.alarm, L.manual, L.sensor_ok, L.testing)
        if not force and key == self.last_key and sim_s - self.last_state < 30:
            return
        self.last_key, self.last_state = key, sim_s
        self.sim.pub(f"{self.root}/state", json.dumps({
            "level": self.level, "flash": L.flashing, "dark": L.dark, "light": round(self.light, 1), "unit": self.unit,
            "light_ok": L.sensor_ok, "src": "sensor" if L.sensor_ok else "sun", "motion": motion,
            "mode": MODE_NAMES[L.mode], "alarm": L.alarm, "manual": MANUAL_NAMES[L.manual],
            "testing": L.testing, "rise": "06:50", "set": "17:00", "rssi": -58,
            "up": int(sim_s - self.sim.start_s), "clock": self.sim.clock(sim_s)}), retain=True)

    def config_json(self):
        c = self.logic.cfg
        return json.dumps({"glow": c.glow, "hold": c.hold_s, "dark_on": c.dark_on, "dark_off": c.dark_off,
                           "flash": c.flash, "unit": self.unit, "lat": 36.55, "lon": -85.505})


class Sim:
    def __init__(self, a):
        self.a = a
        self.speed = a.speed
        hh, mm = (int(x) for x in a.start.split(":"))
        self.start_s = (hh * 60 + mm) * 60.0
        self.t0 = time.monotonic()
        self.lock = threading.Lock()
        self.nodes = {
            "driveway": SimNode(self, "driveway", "lx", 10, 30, peak=2000, night=0.3),    # a BH1750
            "backdoor": SimNode(self, "backdoor", "%", 15, 25, peak=75, night=4),         # an LDR
        }
        self.script = [] if a.script == "none" else list(SCRIPT)
        self.done = set()
        self.cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="yard-sim")
        if a.user:
            self.cli.username_pw_set(a.user, a.password)
        # A real node has its own Last Will. The sim is one MQTT client for both, so only the
        # driveway's "offline" is automatic if the sim is killed; a clean exit sends both.
        self.cli.will_set("home/yard/driveway/status", "offline", retain=True)
        self.cli.on_connect = self.on_connect
        self.cli.on_message = self.on_message

    def sim_now(self):
        return self.start_s + (time.monotonic() - self.t0) * self.speed

    def clock(self, sim_s):
        m = int(sim_s // 60) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"

    def say(self, text):
        if not self.a.quiet:
            print(text, flush=True)

    def pub(self, topic, payload, retain=False):
        self.cli.publish(topic, payload, retain=retain)

    def on_connect(self, cli, ud, flags, rc, props=None):
        self.say(f"connected to {self.a.broker}:{self.a.port}")
        for n in self.nodes.values():
            self.pub(f"{n.root}/status", "online", retain=True)
            self.pub(f"{n.root}/config", n.config_json(), retain=True)
            n.last_key = None
        cli.subscribe("home/alarm/mode")
        cli.subscribe("home/yard/+/light/set")
        cli.subscribe("home/yard/+/config/set")
        cli.subscribe("sim/yard/+/#")

    def on_message(self, cli, ud, msg):
        p = msg.payload.decode(errors="replace").strip()
        parts = msg.topic.split("/")
        with self.lock:
            now_s = self.sim_now()
            if msg.topic == "home/alarm/mode":
                m = {"AWAY": MODE_AWAY, "HOME": MODE_HOME, "OFF": MODE_OFF}.get(p.upper())
                if m is None:          # empty (a cleared retained mode) or garbled: ignore, like the node
                    return
                for n in self.nodes.values():
                    if m != n.logic.mode:
                        n.logic.set_mode(m, n.ms(now_s))
                self.say(f"{self.clock(now_s)}  mode {MODE_NAMES[m]}")
            elif parts[0] == "home" and parts[2] in self.nodes:
                n = self.nodes[parts[2]]
                if parts[3:] == ["light", "set"]:
                    m = {"ON": MAN_ON, "OFF": MAN_OFF, "AUTO": MAN_AUTO}.get(p.upper())
                    if m is not None:
                        n.logic.set_manual(m, n.ms(now_s))
                elif parts[3:] == ["config", "set"]:
                    try:
                        d = json.loads(p)
                    except ValueError:
                        return
                    c = n.logic.cfg
                    if isinstance(d.get("glow"), (int, float)):
                        c.glow = max(0, min(100, int(d["glow"])))
                    if isinstance(d.get("hold"), (int, float)):
                        c.hold_s = max(10, min(3600, int(d["hold"])))
                    if isinstance(d.get("dark_on"), (int, float)):
                        c.dark_on = float(d["dark_on"])
                    if isinstance(d.get("dark_off"), (int, float)):
                        c.dark_off = float(d["dark_off"])
                    if c.dark_off <= c.dark_on:
                        c.dark_off = c.dark_on * 2 + 1
                    if isinstance(d.get("flash"), bool):
                        c.flash = d["flash"]
                    self.pub(f"{n.root}/config", n.config_json(), retain=True)
            elif parts[0] == "sim" and len(parts) >= 4 and parts[2] in self.nodes:
                n = self.nodes[parts[2]]
                if parts[3] == "motion":
                    try:
                        n.motion_until = now_s + float(p or 5)
                    except ValueError:
                        pass
                elif parts[3] == "fault":
                    n.fault = p not in ("0", "", "false")
                elif parts[3] == "selflight":
                    n.self_light = float(p or 0)

    def run(self):
        self.cli.connect(self.a.broker, self.a.port, 30)
        self.cli.loop_start()
        with self.lock:
            s = self.sim_now()
            for n in self.nodes.values():
                n.start(s)
        self.say(f"night starts at {self.clock(s)}, {self.speed:g}x")
        try:
            while True:
                time.sleep(0.05)
                with self.lock:
                    s = self.sim_now()
                    for i, (hhmm, node, secs, what) in enumerate(self.script):
                        hh, mm = (int(x) for x in hhmm.split(":"))
                        at = (hh * 60 + mm) * 60.0
                        while at < self.start_s:
                            at += 86400
                        if i not in self.done and s >= at:
                            self.done.add(i)
                            self.nodes[node].motion_until = s + secs
                            self.say(f"{self.clock(s)}  {node}: {what}")
                    for n in self.nodes.values():
                        n.tick(s)
        except KeyboardInterrupt:
            pass
        finally:
            for n in self.nodes.values():
                self.pub(f"{n.root}/status", "offline", retain=True)
            time.sleep(0.2)
            self.cli.loop_stop()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--broker", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--user", default="")
    ap.add_argument("--password", default="")
    ap.add_argument("--speed", type=float, default=60, help="sim seconds per real second (default 60)")
    ap.add_argument("--start", default="16:30", help="sim clock at the start, HH:MM")
    ap.add_argument("--script", default="night", choices=["night", "none"])
    ap.add_argument("-q", "--quiet", action="store_true")
    Sim(ap.parse_args()).run()


if __name__ == "__main__":
    sys.exit(main())

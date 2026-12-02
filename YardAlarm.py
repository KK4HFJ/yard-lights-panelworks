# Event procedures for YardAlarm: an alarm panel for outdoor lights that decide for themselves.
#
# Each ESP32 node (firmware/yard_light) owns its lamp: dusk, dawn, motion and the 3-minute
# hold all happen on the node, so the lights work with this panel shut. The panel:
#   - shows the yard: which lamps are lit and how bright, where the PIRs see motion;
#   - arms and disarms: it publishes OFF / HOME / AWAY on home/alarm/mode (retained, so a
#     node that restarts picks it up again). In AWAY, a node that sees motion at night
#     flashes its lamp and reports "alarm";
#   - keeps the log (a SQLite file, through the Data control) and the brightness chart;
#   - shows TROUBLE when a node goes quiet: its Last Will says "offline", or no state for 90 s.
#     An alarm panel's job is to tell "all clear" from "I can't see".
#
# The MQTT control (mqtt, in the tray) connects to ${YARD_BROKER:-localhost}:${YARD_PORT:-1883}.
# With nothing set it finds yard_sim.py on this PC. For your own broker:
#     set YARD_BROKER=192.168.1.10        (also YARD_PORT, YARD_USER, YARD_PASS)
#
# Topics, per node (home/yard/<node>/...): state (retained JSON), event (JSON), status
# (online/offline), light/set (AUTO/ON/OFF), config/set (JSON).

import json
import math
import os
import re
import time

# The zones on the map. Add a node: give it a name here (the NODE_NAME in its config.h),
# where its lamp is (x 0-100 across, y 0-75 down) and which way its PIR looks (degrees,
# 0 = east, 90 = north/up, 270 = south/down). Frames and buttons exist for these two.
ZONES = {
    "driveway": {"name": "Driveway", "lamp": (47, 49), "look": 270},
    "backdoor": {"name": "Back door", "lamp": (50, 21), "look": 90},
}
STALE_S = 90              # no state for this long = TROUBLE
EXIT_DELAY_S = int(os.environ.get("YARD_EXIT_DELAY", "30"))   # time to get out after pressing AWAY

state = {z: {} for z in ZONES}           # the last state message from each node
online = {z: None for z in ZONES}        # True / False / None (never heard)
heard = {z: 0.0 for z in ZONES}          # time.monotonic() of the node's last message
mode = "OFF"                             # what the broker says (home/alarm/mode)
exit_until = 0.0                         # AWAY pending: when the exit delay ends
alarm_zones = []                         # zones that raised an alarm; disarming clears them
blink = False


# ---- helpers ---------------------------------------------------------------------------

def zone_of(topic):
    parts = topic.split("/")             # home / yard / <node> / ...
    return parts[2] if len(parts) >= 4 and parts[0] == "home" and parts[1] == "yard" else None


def now_clock():
    """The nodes' own clock (NTP, or the simulator's night), else this PC's."""
    clocks = [s.get("clock") for s in state.values() if s.get("clock")]
    return clocks[0] if clocks else time.strftime("%H:%M")


def log(f, zone, what, light=None, level=None, clock=None):
    f.datLog.Log({"clock": clock or now_clock(), "zone": ZONES.get(zone, {}).get("name", zone or ""),
                  "event": what, "light": "" if light is None else light, "level": "" if level is None else level})


def trouble(z):
    return online[z] is False or (online[z] is not None and time.monotonic() - heard[z] > STALE_S)


def set_mode(f, m):
    f.mqtt.Publish("home/alarm/mode", m, True)      # retained: nodes that restart get it too


def env(text):
    """'${YARD_BROKER:-localhost}' -> its value: the form file keeps the ${...} form."""
    return re.sub(r"\$\{(\w+)(?::-([^}]*))?\}", lambda m: os.environ.get(m.group(1)) or (m.group(2) or ""), str(text))


def bell(f):
    try:
        f.root.bell()
    except Exception:
        pass


# ---- start-up and the link ---------------------------------------------------------------

def Form_Load(f):
    f.picYard.Scale(0, 0, 100, 75)                   # x across, y down: 5.2 pixels a unit
    f.datLog.AddColumns("clock", "zone", "event", "light", "level")
    show(f)


def mqtt_Connected(f):
    f.shpLink.FillColor = "lime green"
    f.lblLink.Caption = f"MQTT {env(f.mqtt.Broker)}:{env(f.mqtt.Port)}"


def mqtt_Disconnected(f):
    f.shpLink.FillColor = "red"
    f.lblLink.Caption = f"Lost the broker {env(f.mqtt.Broker)}. The lights carry on by themselves."


def mqtt_Error(f, message):
    f.shpLink.FillColor = "red"
    f.lblLink.Caption = f"MQTT: {message}"


EVENT_TEXT = {
    "motion": "motion",
    "alarm": "ALARM: motion while armed",
    "dusk": "dusk: lights to glow",
    "dawn": "dawn: lights off",
    "self_light": "sensor sees its own lamp: move or shade it",
    "sensor_fault": "light sensor fault: using sunset times",
    "sensor_ok": "light sensor OK again",
    "manual_end": "manual switch ran out: back to AUTO",
}


def mqtt_MessageArrived(f, topic, payload, retained):
    global mode
    if topic == "home/alarm/mode":
        mode = payload.strip().upper() or "OFF"
        show(f)
        return
    z = zone_of(topic)
    if z not in ZONES:
        return
    kind = topic.split("/", 3)[3]
    heard[z] = time.monotonic()
    if kind == "status":
        was = online[z]
        online[z] = payload.strip() == "online"
        if was is not None and was != online[z] and not retained:
            log(f, z, "node back online" if online[z] else "node OFFLINE: TROUBLE")
    elif kind == "state":
        try:
            state[z] = json.loads(payload)
        except ValueError:
            return
        if online[z] is None:
            online[z] = True
    elif kind == "event" and not retained:
        try:
            ev = json.loads(payload)
        except ValueError:
            return
        name = ev.get("ev", "?")
        log(f, z, EVENT_TEXT.get(name, name), ev.get("light"), ev.get("level"), ev.get("clock"))
        if name == "alarm":
            if z not in alarm_zones:
                alarm_zones.append(z)
            bell(f)
        elif name == "motion" and mode == "HOME":
            bell(f)                                    # a door chime for the yard
    show(f)


# ---- arming --------------------------------------------------------------------------------

def cmdOff_Click(f):
    global exit_until
    exit_until = 0
    alarm_zones.clear()
    set_mode(f, "OFF")
    log(f, None, "disarmed")


def cmdHome_Click(f):
    global exit_until
    exit_until = 0
    alarm_zones.clear()
    set_mode(f, "HOME")
    log(f, None, "armed HOME (motion chimes)")


def cmdAway_Click(f):
    global exit_until
    if mode == "AWAY" or exit_until:
        return
    exit_until = time.monotonic() + EXIT_DELAY_S
    log(f, None, f"AWAY in {EXIT_DELAY_S} s")
    show(f)


def tmrTick_Timer(f):
    global exit_until, blink
    blink = not blink
    if exit_until and time.monotonic() >= exit_until:
        exit_until = 0
        set_mode(f, "AWAY")
        log(f, None, "armed AWAY")
    if alarm_zones and blink:
        bell(f)
    if blink:                                          # one chart point a second
        f.chtLamps.Value = state["driveway"].get("level", 0)    # a flash charts as full
        f.chtLamps.Value2 = state["backdoor"].get("level", 0)
    show(f)


# ---- switching a lamp by hand ----------------------------------------------------------------

def manual(f, z, what):
    f.mqtt.Publish(f"home/yard/{z}/light/set", what)
    log(f, z, f"switched {what} from the panel")


def cmdDrivewayAuto_Click(f): manual(f, "driveway", "AUTO")
def cmdDrivewayOn_Click(f): manual(f, "driveway", "ON")
def cmdDrivewayOff_Click(f): manual(f, "driveway", "OFF")
def cmdBackdoorAuto_Click(f): manual(f, "backdoor", "AUTO")
def cmdBackdoorOn_Click(f): manual(f, "backdoor", "ON")
def cmdBackdoorOff_Click(f): manual(f, "backdoor", "OFF")


def picYard_Click(f, x, y):
    # Click near a lamp: AUTO -> ON -> OFF -> AUTO
    for z, info in ZONES.items():
        lx, ly = info["lamp"]
        if (x - lx) ** 2 + (y - ly) ** 2 < 8 ** 2:
            now = state[z].get("manual", "AUTO")
            manual(f, z, {"AUTO": "ON", "ON": "OFF"}.get(now, "AUTO"))
            return


# ---- what the panel shows ----------------------------------------------------------------------

def level_of(s):
    """The lamp level to show. A flashing alarm is sent once as "flash": the panel animates it."""
    if s.get("flash"):
        return 100 if blink else 0
    return s.get("level", 0)


def show(f):
    # the alarm frame
    if alarm_zones:
        f.lblArm.Caption = "ALARM: " + ", ".join(ZONES[z]["name"] for z in alarm_zones)
        f.lblArm.ForeColor = "red" if blink else "dark red"
        f.shpArm.FillColor = "red" if blink else "dark red"
        f.lblArmNote.Caption = "Lamps flashing, then full. Press OFF or HOME to reset."
    elif exit_until:
        left = max(0, int(exit_until - time.monotonic() + 0.99))
        f.lblArm.Caption = f"EXIT DELAY {left} s"
        f.lblArm.ForeColor = "dark orange"
        f.shpArm.FillColor = "orange" if blink else "gray"
        f.lblArmNote.Caption = "Leave now. OFF cancels."
    elif mode == "AWAY":
        f.lblArm.Caption, f.lblArm.ForeColor, f.shpArm.FillColor = "ARMED AWAY", "red", "red"
        f.lblArmNote.Caption = "Motion at night flashes the lamps and sets off the alarm."
    elif mode == "HOME":
        f.lblArm.Caption, f.lblArm.ForeColor, f.shpArm.FillColor = "ARMED HOME", "dark orange", "orange"
        f.lblArmNote.Caption = "Motion lights up and chimes; no alarm."
    else:
        f.lblArm.Caption, f.lblArm.ForeColor, f.shpArm.FillColor = "DISARMED", "dark green", "lime green"
        f.lblArmNote.Caption = "Motion is logged. The lights still work."
    troubled = [ZONES[z]["name"] for z in ZONES if trouble(z)]
    if troubled:
        f.lblArmNote.Caption = "TROUBLE: no word from " + ", ".join(troubled)

    # one frame per zone
    for z, info in ZONES.items():
        s = state[z]
        key = info["name"].replace(" ", "")              # "Driveway", "Backdoor"
        f[f"gau{key}"].Value = level_of(s)
        if trouble(z):
            text = "TROUBLE\nno word from\nthe node"
        elif not s:
            text = "waiting..."
        else:
            text = (f"{'dark' if s.get('dark') else 'daylight'}\n"
                    f"light {s.get('light', '?')} {s.get('unit', '')}\n"
                    f"{'MOTION' if s.get('motion') else 'quiet'}\n"
                    f"switch {s.get('manual', '?')}")
            if s.get("netfix"):
                text += f"\nnet restarts {s['netfix']}"
        f[f"lbl{key}"].Caption = text
        sun = f"sun {s.get('rise', '--:--')} - {s.get('set', '--:--')}" if s else ""
        if s and not s.get("light_ok", True):
            sun += "\nsensor fault: going by the sun"
        f[f"lbl{key}Sun"].Caption = sun

    f.lblClock.Caption = now_clock()
    draw(f)


def mix(c1, c2, t):
    """Blend two #rrggbb colours: t = 0 gives c1, 1 gives c2."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def draw(f):
    p = f.picYard
    p.Cls()
    dark = any(s.get("dark") for s in state.values())
    grass = "#14261a" if dark else "#4f8a3a"
    p.BackColor = grass
    # the house, the driveway, a path to the back door
    p.Polygon([(40, 47), (55, 47), (62, 75), (33, 75)], fill="#2a2d33" if dark else "#8a8d93", color="")
    p.Line(30, 22, 70, 47, "#3b332c" if dark else "#7a6450", box=True, fill=True)
    p.Print("HOUSE", 50, 34, "#8c8070" if dark else "#f0e6d8", anchor="center")
    p.Line(47, 17, 53, 22, "#3a3a3a" if dark else "#b8a37a", box=True, fill=True)
    # each zone: the lamp's pool of light, the PIR's view
    for z, info in ZONES.items():
        s = state[z]
        x, y = info["lamp"]
        lvl = level_of(s) / 100.0
        glow = math.sqrt(lvl)                     # eyes again: 15 % power looks far brighter than 15 %
        if lvl > 0:
            for r, t in ((17, 0.30), (12, 0.50), (8, 0.75), (4.5, 1.0)):
                c = mix(grass, "#ffd27a", t * glow)
                p.Circle(x, y, r * (0.45 + 0.55 * glow), c, fill=c)
    for z, info in ZONES.items():
        s = state[z]
        x, y = info["lamp"]
        lvl = level_of(s) / 100.0
        look = info["look"]
        pts = [(x, y)] + [(x + 15 * math.cos(math.radians(a)), y - 15 * math.sin(math.radians(a)))
                          for a in range(look - 30, look + 31, 5)]
        if s.get("motion"):
            p.Polygon(pts, "#ff4040", fill="#d62728", width=2)
        else:
            p.Polygon(pts, "#556070" if dark else "#9aa4ae", width=1)
        lamp = mix("#555555", "#fff2c0", lvl) if not trouble(z) else "#d9a400"
        p.Circle(x, y, 2.2, "black", fill=lamp)
        label = info["name"]
        if trouble(z):
            label += "  TROUBLE"
        elif s:
            label += "  FLASHING" if s.get("flash") else f"  {s.get('level', 0)} %"
            if s.get("manual") not in (None, "AUTO"):
                label += f" ({s['manual']})"
        ty = y + 6 if look == 270 else y - 6
        p.Print(label, x + 13, ty, "#ffe9a8" if dark else "black", anchor="w")   # clear of the PIR cone
        if z in alarm_zones and blink:
            p.Circle(x, y, 7, "red", width=3)
    p.Print("night" if dark else "day", 3, 3, "#9fb0c8" if dark else "#20301a", anchor="nw")

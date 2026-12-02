"""End-to-end check of the alarm panel against the simulator, through PanelWorks' MCP server.

    mosquitto -d                                             (a broker on localhost:1883)
    python yard_sim.py --script none --start 18:00 -q &
    YARD_EXIT_DELAY=3 python -m panelworks YardAlarm.json --port 8765 &
    python test/panel_test.py

It presses the panel's buttons the way you would, makes the simulator see motion and lose
a sensor, and reads back what the panel and the nodes report.
"""
import asyncio
import json
import sys
import threading

import paho.mqtt.client as mqtt
from mcp import ClientSession
try:
    from mcp.client.streamable_http import streamable_http_client as client
except ImportError:                                     # older mcp
    from mcp.client.streamable_http import streamablehttp_client as client

fails = 0

# Watch the broker too, so the test can see what the nodes say, not only what the panel shows.
seen = {}
lock = threading.Lock()


def on_msg(c, u, m):
    with lock:
        seen[m.topic] = m.payload.decode()


bus = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="panel-test")
bus.on_message = on_msg
bus.connect("localhost", 1883)
bus.subscribe("home/#")
bus.loop_start()


def node(z):
    with lock:
        return json.loads(seen.get(f"home/yard/{z}/state", "{}"))


async def main():
    global fails
    async with client("http://127.0.0.1:8765/mcp") as ctx:
        async with ClientSession(ctx[0], ctx[1]) as s:
            await s.initialize()

            async def get(obj, prop):
                r = await s.call_tool("get_property", {"object": obj, "property": prop})
                t = " ".join(getattr(c, "text", "") for c in r.content)
                try:
                    return json.loads(t)
                except ValueError:
                    return t

            async def click(obj):
                await s.call_tool("fire_event", {"object": obj, "event": "Click", "args": []})

            def check(cond, msg, got=None):
                global fails
                print(("ok:   " if cond else "FAIL: ") + msg + ("" if cond else f"  (got {got!r})"))
                fails += 0 if cond else 1

            async def wait_for(fn, seconds=6.0):
                for _ in range(int(seconds / 0.2)):
                    v = await fn()
                    if v:
                        return v
                    await asyncio.sleep(0.2)
                return await fn()

            await asyncio.sleep(2)
            # start from a known place
            await click("cmdOff")
            await asyncio.sleep(1.5)

            check(await get("shpLink", "FillColor") == "lime green", "link lamp green", await get("lblLink", "Caption"))
            check("localhost:1883" in str(await get("lblLink", "Caption")), "link label shows the real broker",
                  await get("lblLink", "Caption"))
            check(await get("lblArm", "Caption") == "DISARMED", "starts disarmed", await get("lblArm", "Caption"))
            ok = await wait_for(lambda: _eq(get("gauDriveway", "Value"), 15))
            check(ok, "night: driveway glows at 15 %", await get("gauDriveway", "Value"))
            check("dark" in str(await get("lblDriveway", "Caption")), "driveway frame says dark",
                  await get("lblDriveway", "Caption"))

            # motion in the driveway
            bus.publish("sim/yard/driveway/motion", "20")
            ok = await wait_for(lambda: _eq(get("gauDriveway", "Value"), 100))
            check(ok, "motion: driveway lamp 100 %", await get("gauDriveway", "Value"))
            check("MOTION" in str(await get("lblDriveway", "Caption")), "frame shows MOTION",
                  await get("lblDriveway", "Caption"))
            rows = str(await get("grdLog", "Rows"))     # a list of rows, or its text over MCP
            check("motion" in rows and "Driveway" in rows, "log has the motion", rows[:200])
            await asyncio.sleep(5)               # 20 sim s of motion + the 3-minute hold = ~3.3 s real
            ok = await wait_for(lambda: _eq(get("gauDriveway", "Value"), 15), 8)
            check(ok, "hold over: back to glow", await get("gauDriveway", "Value"))

            # manual switching from the panel
            await click("cmdBackdoorOn")
            ok = await wait_for(lambda: _eq(get("gauBackdoor", "Value"), 100))
            check(ok and node("backdoor").get("manual") == "ON", "On button: back door full, node says ON",
                  node("backdoor"))
            await click("cmdBackdoorOff")
            ok = await wait_for(lambda: _eq(get("gauBackdoor", "Value"), 0))
            check(ok, "Off button: back door dark", await get("gauBackdoor", "Value"))
            await click("cmdBackdoorAuto")
            ok = await wait_for(lambda: _eq(get("gauBackdoor", "Value"), 15))
            check(ok and node("backdoor").get("manual") == "AUTO", "Auto button: back to glow", node("backdoor"))
            # clicking the lamp on the map cycles AUTO -> ON
            await s.call_tool("fire_event", {"object": "picYard", "event": "Click", "args": [50, 21]})
            ok = await wait_for(lambda: _eq(get("gauBackdoor", "Value"), 100))
            check(ok, "click the lamp on the map: ON", await get("gauBackdoor", "Value"))
            await click("cmdBackdoorAuto")
            await asyncio.sleep(1)

            # HOME: motion chimes, no alarm
            await click("cmdHome")
            ok = await wait_for(lambda: _contains(get("lblArm", "Caption"), "ARMED HOME"))
            check(ok, "HOME armed", await get("lblArm", "Caption"))
            with lock:
                retained_mode = seen.get("home/alarm/mode")
            check(retained_mode == "HOME", "home/alarm/mode = HOME on the broker", retained_mode)
            bus.publish("sim/yard/backdoor/motion", "5")
            await asyncio.sleep(1.5)
            check(not str(await get("lblArm", "Caption")).startswith("ALARM"), "HOME + motion: no alarm",
                  await get("lblArm", "Caption"))

            # AWAY with the exit delay (YARD_EXIT_DELAY=3 for the test)
            await click("cmdAway")
            await asyncio.sleep(0.6)
            check(str(await get("lblArm", "Caption")).startswith("EXIT DELAY"), "AWAY: exit delay first",
                  await get("lblArm", "Caption"))
            with lock:
                m = seen.get("home/alarm/mode")
            check(m == "HOME", "not armed during the exit delay", m)
            ok = await wait_for(lambda: _contains(get("lblArm", "Caption"), "ARMED AWAY"), 6)
            check(ok, "after the delay: ARMED AWAY", await get("lblArm", "Caption"))
            ok = await wait_for(lambda: _true(lambda: node("driveway").get("mode") == "AWAY"))
            check(ok, "the nodes picked up AWAY", node("driveway").get("mode"))

            # intruder
            await asyncio.sleep(3.5)             # let the back door's 3-minute hold (sim) run out
            bus.publish("sim/yard/backdoor/motion", "10")
            ok = await wait_for(lambda: _contains(get("lblArm", "Caption"), "ALARM: Back door"))
            check(ok, "AWAY + motion: ALARM on the panel", await get("lblArm", "Caption"))
            check(node("backdoor").get("alarm") is True, "the node reports alarm", node("backdoor"))
            check(node("backdoor").get("flash") is True, "the node reports flash once, not every edge",
                  node("backdoor"))
            levels = set()
            for _ in range(12):
                levels.add(await get("gauBackdoor", "Value"))
                await asyncio.sleep(0.25)
            check({0, 100} <= {int(float(v)) for v in levels}, "the panel animates the flash (0 and 100)", levels)

            # a cleared retained mode (empty payload) must not disarm the nodes
            bus.publish("home/alarm/mode", "", retain=True)
            await asyncio.sleep(1)
            check(node("backdoor").get("mode") == "AWAY", "empty mode payload: still AWAY", node("backdoor").get("mode"))
            bus.publish("home/alarm/mode", "ARMED")
            await asyncio.sleep(1)
            check(node("backdoor").get("mode") == "AWAY", "garbled mode payload: still AWAY", node("backdoor").get("mode"))
            rows = str(await get("grdLog", "Rows"))
            check("ALARM" in rows and "Back door" in rows, "log has the ALARM", rows[:200])

            # disarm
            await click("cmdOff")
            ok = await wait_for(lambda: _contains(get("lblArm", "Caption"), "DISARMED"))
            check(ok, "OFF: disarmed", await get("lblArm", "Caption"))
            ok = await wait_for(lambda: _true(lambda: node("backdoor").get("alarm") is False))
            check(ok, "the node's alarm is over", node("backdoor"))

            # trouble: a node goes offline
            bus.publish("home/yard/backdoor/status", "offline")
            ok = await wait_for(lambda: _contains(get("lblBackdoor", "Caption"), "TROUBLE"))
            check(ok, "node offline: TROUBLE in its frame", await get("lblBackdoor", "Caption"))
            check("TROUBLE" in str(await get("lblArmNote", "Caption")), "and under the alarm state",
                  await get("lblArmNote", "Caption"))
            bus.publish("home/yard/backdoor/status", "online", retain=True)
            ok = await wait_for(lambda: _not_contains(get("lblBackdoor", "Caption"), "TROUBLE"))
            check(ok, "node back: TROUBLE clears", await get("lblBackdoor", "Caption"))

            # a broken light sensor: the node falls back on sunset times
            bus.publish("sim/yard/backdoor/fault", "1")
            ok = await wait_for(lambda: _contains(get("lblBackdoorSun", "Caption"), "sensor fault"))
            check(ok, "sensor fault shown", await get("lblBackdoorSun", "Caption"))
            check(node("backdoor").get("src") == "sun" and node("backdoor").get("level") == 15,
                  "the node still glows, going by the sun", node("backdoor"))
            bus.publish("sim/yard/backdoor/fault", "0")
            await asyncio.sleep(1)

            n = await get("datLog", "RecordCount")
            check(isinstance(n, int) and n >= 8, "events are in the database", n)

            print("\nall passed" if not fails else f"\n{fails} FAILED")
            return fails


async def _eq(coro, want):
    v = await coro
    try:
        return float(v) == want
    except (TypeError, ValueError):
        return False


async def _contains(coro, text):
    return text in str(await coro)


async def _not_contains(coro, text):
    return text not in str(await coro)


async def _true(fn):
    return fn()


if __name__ == "__main__":
    r = asyncio.run(main())
    bus.loop_stop()
    sys.exit(1 if r else 0)

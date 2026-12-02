"""Check that yard_sim.py's Python copy of the logic matches yardlight.h exactly.

    python test/parity_test.py            (builds the C++ test with g++ first)

It makes random nights (motion, clouds, sensor faults, arming, manual switching, a lamp
the sensor can see) and steps the C++ logic (test_yardlight --cli) and the Python one
side by side. Every step must give the same level, events, dark, alarm and testing.
"""
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import yard_sim  # noqa: E402

EXE = os.path.join(HERE, "test_yardlight")


def build():
    subprocess.run(["g++", "-std=c++17", "-O1", "-I", os.path.join(ROOT, "firmware", "yard_light"),
                    os.path.join(HERE, "test_yardlight.cpp"), "-o", EXE], check=True)


def scenario(seed, steps=6000):
    """Yield input lines for the CLI, plus how to apply them to the Python Light."""
    rnd = random.Random(seed)
    t = rnd.choice([0, 0xFFFFFFFF - 200000])          # sometimes start near the millis() wrap
    dark0 = rnd.random() < 0.5
    yield ("begin", t, dark0)
    light = 2.0 if dark0 else 400.0
    motion_left = 0
    ok = True
    sun_known = rnd.random() < 0.7
    sun_down = dark0
    see_lamp = rnd.random() < 0.3                       # does the sensor see the lamp?
    level = 0
    for _ in range(steps):
        t = (t + rnd.choice([20, 100, 100, 250, 1000, 5000, 60000])) & 0xFFFFFFFF
        r = rnd.random()
        if r < 0.004:
            yield ("mode", rnd.choice(["OFF", "HOME", "AWAY"]), t)
        elif r < 0.006:
            yield ("manual", rnd.choice(["AUTO", "ON", "OFF"]), t)
        if rnd.random() < 0.01:
            light = rnd.choice([0.5, 2, 8, 12, 20, 28, 35, 80, 500])
        if rnd.random() < 0.003:
            ok = not ok
        if rnd.random() < 0.002:
            sun_down = not sun_down
        if motion_left <= 0 and rnd.random() < 0.01:
            motion_left = rnd.randint(1, 40)
        motion = motion_left > 0
        motion_left -= 1
        reading = light + (level * 0.4 if see_lamp else 0)
        yield ("step", t, motion, round(reading, 2), ok, sun_known, sun_down)
        level = yield_level[0]


yield_level = [0]


def run(seed):
    proc = subprocess.Popen([EXE, "--cli"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    py = yard_sim.Light()
    modes = {"OFF": yard_sim.MODE_OFF, "HOME": yard_sim.MODE_HOME, "AWAY": yard_sim.MODE_AWAY}
    mans = {"AUTO": yard_sim.MAN_AUTO, "ON": yard_sim.MAN_ON, "OFF": yard_sim.MAN_OFF}
    steps = 0
    yield_level[0] = 0
    try:
        for item in scenario(seed):
            kind = item[0]
            if kind == "begin":
                _, t, d = item
                line = f"begin {t} {int(d)}"
                py.begin(t, d)
            elif kind == "mode":
                _, m, t = item
                line = f"mode {m} {t}"
                py.set_mode(modes[m], t)
            elif kind == "manual":
                _, m, t = item
                line = f"manual {m} {t}"
                py.set_manual(mans[m], t)
            else:
                _, t, mo, li, ok, sk, sd = item
                # pass the light reading as text both sides read identically (float vs double)
                line = f"{t} {int(mo)} {li} {int(ok)} {int(sk)} {int(sd)}"
                lvl = py.update(t, mo, float(li), ok, sk, sd)
                want = f"{lvl} {py.take_events()} {int(py.dark)} {int(py.alarm)} {int(py.testing)}"
            proc.stdin.write(line + "\n")
            proc.stdin.flush()
            got = proc.stdout.readline().strip()
            if kind != "step":
                continue
            steps += 1
            yield_level[0] = lvl
            if got != want:
                print(f"seed {seed}, step {steps}: input '{line}'\n  C++    {got}\n  Python {want}")
                return False, steps
    finally:
        proc.stdin.close()
        proc.wait()
    return True, steps


def main():
    build()
    seeds = range(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
    total = 0
    for s in seeds:
        ok, n = run(s)
        total += n
        if not ok:
            print("FAILED")
            return 1
    print(f"parity ok: {len(seeds)} random nights, {total} steps, C++ and Python agree on every one")
    return 0


if __name__ == "__main__":
    sys.exit(main())

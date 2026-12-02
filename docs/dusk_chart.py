"""Draws images/dusk-hysteresis.png: a made-up dusk (with a cloud and a car's headlights) run
through yard_sim.py's copy of the firmware logic.   pip install matplotlib; python docs/dusk_chart.py"""
import sys, math
import os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import yard_sim as Y
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BLUE, ORANGE, INK, INK2, GRID = "#257de0", "#f47230", "#191919", "#666666", "#e6e6e6"
L = Y.Light(); L.begin(0, False); L.boot = -10**9 & 0xFFFFFFFF
t0 = 16*60+30                     # minutes; one sample every 5 s from 16:30 to 17:30
xs, lux, lvl = [], [], []
for i in range(0, 60*60, 5):
    m = t0 + i/60
    v = Y.daylight(m, 2000, 0.3)
    if 16*60+50 <= m < 16*60+51.5: v *= 0.12        # a heavy cloud passes
    if 17*60+5 <= m < 17*60+5.5:   v += 60          # a car's headlights sweep the sensor
    motion = 17*60+15 <= m < 17*60+16
    level = L.update(int(i*1000) & 0xFFFFFFFF, motion, v, True, False, False)
    L.take_events()
    xs.append(m); lux.append(v); lvl.append(level)

fig, (a, b) = plt.subplots(2, 1, figsize=(10, 6.2), sharex=True, gridspec_kw={"height_ratios": [3, 2], "hspace": 0.28})
for ax in (a, b):
    for s in ("top", "right"): ax.spines[s].set_visible(False)
    for s in ("left", "bottom"): ax.spines[s].set_color("#bbbbbb")
    ax.tick_params(colors=INK2, labelsize=10); ax.grid(axis="y", color=GRID, lw=0.8); ax.set_axisbelow(True)
a.plot(xs, lux, color=BLUE, lw=2, solid_capstyle="round")
a.set_yscale("log"); a.set_ylim(0.1, 4000)
a.set_title("Light sensor reading (lux, log scale)", loc="left", color=INK, fontsize=12, fontweight="bold")
for y, txt in ((30, "dark_off 30 lx: day again above this"), (10, "dark_on 10 lx: dusk below this")):
    a.axhline(y, color=INK2, lw=1.2, ls=(0, (5, 4)))
    a.text(t0+0.5, y*1.18, txt, color=INK2, fontsize=9.5)
a.annotate("a cloud: too short to count", xy=(16*60+50.7, 40), xytext=(16*60+33, 3),
           color=INK, fontsize=9.5, arrowprops=dict(arrowstyle="-", color=INK2, lw=1))
a.annotate("headlights: ignored (no 2-minute settle)", xy=(17*60+5.2, 60), xytext=(17*60+7, 600),
           color=INK, fontsize=9.5, arrowprops=dict(arrowstyle="-", color=INK2, lw=1))
dusk = next(x for x, l in zip(xs, lvl) if l > 0)
cross = next(x for x, v in zip(xs, lux) if x > 16*60+51.5 and v < 10)
a.axvspan(cross, dusk, color=BLUE, alpha=0.10, lw=0)
a.text((cross+dusk)/2, 0.15, "2-min\nsettle", ha="center", color=INK, fontsize=9)
b.step(xs, lvl, where="post", color=ORANGE, lw=2)
b.set_ylim(-5, 110); b.set_yticks([0, 15, 50, 100]); b.set_yticklabels(["0", "15 %", "50", "100 %"])
b.set_title("Lamp level (%)", loc="left", color=INK, fontsize=12, fontweight="bold")
b.text(dusk+0.6, 22, "dusk: glow 15 %", color=INK, fontsize=9.5)
b.text(17*60+19.5, 62, "motion: full, held\n3 min after it stops", color=INK, fontsize=9.5)
ticks = list(range(t0, t0+61, 10))
b.set_xticks(ticks); b.set_xticklabels([f"{t//60}:{t%60:02d}" for t in ticks]); b.set_xlim(t0, t0+60)
fig.savefig(os.path.join(os.path.dirname(HERE), "images", "dusk-hysteresis.png"), dpi=120, bbox_inches="tight", facecolor="white")
print("dusk at", f"{int(dusk)//60}:{int(dusk)%60:02d}", "crossed", f"{int(cross)//60}:{int(cross)%60:02d}")

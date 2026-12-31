"""A shiny table is found by its rim (no camera): .venv/bin/python tests/test_table_rim.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from vision import table_rim as tr

rng = np.random.default_rng(1)
BAND = (-480.0, -30.0)


def slab(x0, x1, y0, z0, z1, n=1500, curve=0.0):
    x = rng.uniform(x0, x1, n)
    y = y0 + curve * ((x - (x0 + x1) / 2) / 200) ** 2 + rng.normal(0, 3, n)
    return np.column_stack([x, y, rng.uniform(z0, z1, n)])


wall = slab(-700, 700, 1600, -600, 400, 4000)
table = slab(-340, 20, 735, -243, -212, 1500, curve=60)
got = tr.find(np.vstack([table, wall]), BAND)
assert got is not None and abs(got["table"] + 213) < 5, got
s = tr.spots(got)
mid = [y for x, y in s if abs(x + 160) < 30]
assert mid and all(805 < y < 830 for y in mid), s                      # 80 mm in from the edge (owner, 12-30)
assert tr.find(wall, BAND) is None                                     # the wall alone is no table
assert tr.find(np.vstack([wall, slab(-300, 0, 800, -600, 300, 3000)]), BAND) is None     # nor is a person or a cupboard
assert tr.find(np.vstack([wall, slab(-60, 20, 700, -240, -212)]), BAND) is None          # nor a narrow thing
cup = slab(-190, -130, 880, -205, -100, 300)                           # something stands on it: beside it, never into it
s = tr.spots(tr.find(np.vstack([table, wall, cup]), BAND))
assert all(abs(x + 160) >= 93 for x, _ in s), s
assert tr.spots(tr.find(np.vstack([table, wall, slab(-330, 10, 880, -205, -100, 900)]), BAND)) == []
laptop = np.vstack([slab(-200, 40, y, -214, -208, 200) for y in range(810, 1000, 20)] + [slab(-200, 40, 1030, -205, -40, 1500)])
s = tr.spots(tr.find(np.vstack([table, wall, laptop]), BAND))          # a laptop: never onto its keyboard (12-29)
assert all(x < -290 for x, _ in s), s
glare = slab(-270, -200, 740, -212, -186, 300)                         # the bare edge reads 27 mm high at one place (12-29)
assert len(tr.spots(tr.find(np.vstack([table, wall, glare]), BAND))) >= 5
s = tr.spots(tr.find(np.vstack([table, wall, slab(-190, -130, 750, -212, -100, 300)]), BAND))   # a cup at the edge counts
assert all(abs(x + 160) >= 93 for x, _ in s), s
tray = np.vstack([slab(-210, -110, y, -214, -185, 200) for y in range(980, 1080, 20)])         # sweets on a small tray (12-30)
s = tr.spots(tr.find(np.vstack([table, wall, tray]), BAND))
assert any(abs(x + 160) < 60 for x, _ in s), s                         # room enough before it
near = np.vstack([slab(-210, -110, y, -214, -185, 200) for y in range(880, 980, 20)])
s = tr.spots(tr.find(np.vstack([table, wall, near]), BAND))
assert all(abs(x + 160) >= 93 for x, _ in s), s                       # but not right before the hand
# the soymilk put down before stands there (12-30): room for the can at its right, though the shiny rim has a gap there
rim = {"table": -225.0, "front": [(x, 750.0) for x in range(-370, -100, 20)] + [(-30.0, 803.0), (-10.0, 820.0)],
       "things": np.column_stack([rng.uniform(-270, -165, 900), rng.uniform(840, 885, 900)])}
s = tr.spots(rim)
assert s and s[0][0] > -90 and all(x + 165 >= tr.FREE_SIDE_MM - 3 or x + 270 <= 3 - tr.FREE_SIDE_MM for x, _ in s), s
# three ordered one after another all find room (12-31: the first stood in the middle, the second beside it, none for the can)
rim = {"table": -225.0, "front": [(x, 770.0) for x in range(-370, -9, 20)], "things": np.empty((0, 2))}
at = []
for off in (15.0, -15.0, 0.0):                                         # put down up to 15 mm beside the spot
    s = tr.spots(rim)
    assert s, (at, tr.told(rim))
    at.append(s[0][0] + off)
    one = np.column_stack([rng.uniform(at[-1] - 26, at[-1] + 26, 400), rng.uniform(825, 875, 400)])
    rim = dict(rim, things=np.vstack([rim["things"], one]))
a = sorted(at)
assert min(a[1] - a[0], a[2] - a[1]) >= 95 and at[2] == a[1], at       # apart, the last one between the two at the ends
assert "on it: -" in tr.told(rim) and tr.told(rim).count(" to ") == 4, tr.told(rim)
# two already stand close together at one side: the third takes what is left, near the other end
rim["things"] = np.vstack([np.column_stack([rng.uniform(x - 26, x + 26, 400), rng.uniform(825, 875, 400)]) for x in (-300, -200)])
s = tr.spots(rim)
assert s and s[0][0] >= -105, s
short = dict(rim, front=rim["front"][:-5])                             # its end not made out in the last look
assert tr.widest([rim, short])["front"] == rim["front"] and tr.widest([rim, short])["things"] is short["things"]
print("table rim ok")

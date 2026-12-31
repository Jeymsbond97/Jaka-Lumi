"""A product far to one side: the base turns to it in place, comes in and the waist does the rest; the lowered hand is no
obstacle on that way (no robot): .venv/bin/python tests/test_shop_aside.py"""
import math

import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from tasks import fetch, shop, shop_pick
from vision import products

shop_pick.camera_ahead = lambda: None
shop_pick.log = fetch.log = lambda *a: None
fetch._go_on = lambda: None
fetch._waist_front = lambda: None
fetch._waist_turn = lambda: 0.0
pose = [1.70, 2.27, math.radians(172.0)]
shop.agv.pose = lambda: tuple(pose)
low = [False]
shop._at_look = lambda: low[0]
fetch.arm_points = lambda: [(0.60, 0.10)]           # the lowered hand, ahead of the base


def clearance(x, y):                                # the sensors see only the hand, where it stands now
    if not low[0]:
        return 2.0
    c, s = math.cos(pose[2]), math.sin(pose[2])
    hx, hy = 1.70 + c * 0.60 - s * 0.10, 2.27 + s * 0.60 + c * 0.10
    return math.hypot(hx - x, hy - y)


shop.agv.clearance = clearance


def shelf(a, near):
    a = math.radians(a)
    return {"kind": "lip", "z_mm": -11.8, "near_mm": near, "dir": [-math.sin(a), math.cos(a)], "side_mm": [-400.0, 400.0]}


# 19:03 on 12-30: the bottle within reach of a step and the waist, the hand down
low[0] = True
assert shop._free_ahead(0.36) == 0.36, shop._free_ahead(0.36)
BOTTLE = {"centre_mm": [51.0, 1003.0, 20.0], "front_mm": [51.0, 1003.0, 20.0], "width_mm": 45.0, "height_mm": 50.0}
sup = shelf(1.4, 968.0)
shop_pick.use(shop_pick.nearest(shop_pick.grasp_point(dict(BOTTLE, id="vitaBottle"), sup)))
way = shop._ahead_and_turn("vitaBottle", BOTTLE, [], sup)
assert way is not None and way[0] > 0.15, way
own = shop.agv.clearance
shop.agv.clearance = lambda x, y: min(own(x, y), abs(x - 1.45))        # a real thing before it still ends the way
assert shop._free_ahead(0.36) < 0.2
shop.agv.clearance = own

# 19:02: too far to the right for the arm as the base stands: a turn to the right brings it into reach
low[0] = False
FAR = {"centre_mm": [308.0, 951.0, 20.0], "front_mm": [308.0, 951.0, 20.0], "width_mm": 45.0, "height_mm": 50.0}
sup = dict(shelf(-3.0, 953.8), side_mm=[-92.0, 296.0])         # by the tray's right end
shop_pick.use(shop_pick.nearest(shop_pick.grasp_point(dict(FAR, id="vitaBottle"), sup)))
assert shop._ahead_and_turn("vitaBottle", FAR, [], sup) is None
deg = shop._turn_for("vitaBottle", FAR, [], sup)
assert deg is not None and deg < 0, deg

# _stand_for: that turn once, a new look, and the product is taken from there; never back to the marker
did = []
seen = [([FAR], sup, None), ([BOTTLE], shelf(1.4, 968.0), None)]
products.capture = lambda **k: seen.pop(0)
products.find = lambda pid, things: things[0]
products.taught = lambda: {"shelf": None, "products": {"vitaBottle": {}}}
shop_pick.at_carry = lambda: True
shop._lowered = lambda: did.append("arm still")
fetch._turn = lambda d, holding=False, why="", tucked=False: did.append(("turn", d, tucked)) or True
assert shop._stand_for("vitaBottle", "bottle") == shop.HERE and shop._planned
assert did == ["arm still", ("turn", deg, True)], did
assert not seen and np.isfinite(shop._planned[0][0])
shop._planned.clear()

# the step with the hand down: not cut short by the hand, the rest driven once more
low[0] = True
drove = []


def straight(m, speed=None, stop=True):             # ends 4 cm short, as the timed drive does
    m = m - 0.04 if len(drove) == 0 else m
    drove.append(m)
    pose[0] += m * math.cos(pose[2])
    pose[1] += m * math.sin(pose[2])
    return m


fetch._straight = straight
shop.agv.clearance = lambda x, y: 2.0
assert abs(shop._in_low(0.27) - 0.27) < 1e-6 and len(drove) == 2, drove
print("shop aside ok")

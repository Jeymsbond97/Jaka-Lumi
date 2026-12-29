"""The arm keeps off Lumi's own body, the put down's way up and the way up for home from a low hand. No robot."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from manipulation import arm_route, flower                          # noqa: E402
from robot import agv, motion                                       # noqa: E402
from tasks import fetch, home_hand, shop, shop_pick                 # noqa: E402

LEFT_AT = [66.6, -90.8, -90.4, -203.3, -81.7, 46.8]                 # the arm after the put down of 2026-12-29 17:16
IN = [67.0, -91.0, -115.0, -203.0, -82.0, 47.0]                     # "in", 4 mm from the torso
saved = motion.saved_poses()
look, carry = saved["shop_look"], saved["shop_carry"]

gap, need, _ = arm_route.body_gap(LEFT_AT, IN)
assert gap < need, (gap, need)
try:
    arm_route.check_moves(LEFT_AT, [IN])
    raise SystemExit("the way past the torso was not refused")
except arm_route.RouteError:
    pass
arm_route.check_moves(LEFT_AT, [carry])                             # back by shop_carry passes
arm_route.check_moves(IN, [carry])                                  # and out from too near is not locked in
print("own body ok")

for x in (-100.0, -70.0, -50.0):                                    # around where the base brings the spot to
    j = shop_pick.place_plan((x, shop_pick.PLACE_GOAL_MM[1]), -219.0, carry)["joints"]
    way = [j[k] for k in ("over", "down", "off", "leave")] + [carry]
    assert min(flower.body_path(a, b)[0] for a, b in zip(way, way[1:])) >= 60.0, x
print("put down ok")

agv.pose = lambda: (0.0, 0.0, 0.0)
fetch.arm_yaw, fetch.arm_xy = (lambda: 0.0), (lambda: np.zeros(2))
fetch.to_base = lambda xy, yaw, t: np.asarray(xy, float) / 1000.0
agv.clearance = lambda x, y: abs(float(x))                          # a wall along x = 0
now = [(80.0, 0.0, 0.0)] * 3
away, into = (300.0, 0.0, 0.0), (20.0, 0.0, 0.0)
assert home_hand._nearer(now + [away, (70.0, 0, 0)]) == []          # leaves what it stands by: not in the way
assert home_hand._nearer(now + [away, into]) == [into]              # goes at it: still is
print("way home ok")

speed, clock = shop._slow_first(), [100.0]
shop.time = type("T", (), {"time": staticmethod(lambda: clock[0])})
assert speed() == fetch.AXIS_SPEED
clock[0] += shop.BACK_SLOW_M / fetch.AXIS_SPEED + 0.05
assert speed() == shop.STRAIGHT_M_S
print("slow first ok")

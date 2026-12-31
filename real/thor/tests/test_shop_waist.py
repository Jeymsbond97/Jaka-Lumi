"""Self-check of the shop's waist turns (tasks/shop.py _waist_*): the shelf going round the column, the waist before the
base, the way back after a pick. No robot: python tests/test_shop_waist.py"""
import math

import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from tasks import fetch, shop, shop_pick
from vision import products

shop.shop_pick.camera_ahead = lambda: None          # never the real hand camera
shop._at_look = lambda: None                        # the arm's pose unread

fetch.log = lambda *a: None
fetch._go_on = lambda: None
C = (-93.0, -20.0)
fetch.head_cam.head_centre = lambda: np.array([*C, 500.0])
waist = [0.0]
fetch._waist_turn = lambda: waist[0]
SHELF = {"kind": "lip", "z_mm": -11.0, "near_mm": 680.0, "dir": [0.0, 1.0], "side_mm": [-220.0, 170.0]}
CAN = {"centre_mm": [-265.0, 690.0], "front_mm": [-265.0, 690.0], "width_mm": 50.0}

things, sup = shop._waist_carried([CAN], SHELF, 20.0)
x, y = things[0]["centre_mm"]
r, b = math.hypot(-265 - C[0], 690 - C[1]), math.atan2(-(-265 - C[0]), 690 - C[1])
assert abs(math.hypot(x - C[0], y - C[1]) - r) < 0.2                                  # round the column ...
assert abs(math.degrees(math.atan2(-(x - C[0]), y - C[1]) - b) + 20.0) < 0.1          # ... 20 deg to the right: ahead
e = np.array(sup["dir"])
assert abs((np.array([x, y]) @ e - sup["near_mm"]) - 10.0) < 0.2                      # as far behind the lip as before
side = np.array([e[1], -e[0]])
assert abs((np.array([x, y]) @ side - sup["side_mm"][0]) - (-265.0 + 220.0)) < 0.2    # as far from the tray's end
back, sup0 = shop._waist_carried(things, sup, -20.0)
assert np.allclose(back[0]["centre_mm"], CAN["centre_mm"], atol=0.3) and abs(sup0["near_mm"] - 680.0) < 0.2

shop.motion.saved_poses = lambda: {products.HAND_POSE: [0.0] * 6}
shop_pick.look_clearance = lambda s, t=None: 80.0
reach = lambda g, s, start, others=(), product=None: abs(g[0] + 60.0) < 80.0          # only what is ahead of the arm
shop_pick.can_pick = reach
shop_pick.elbow_left = lambda *a: 40.0 if reach(*a) else None
assert shop._waist_turn_for("vitaCan", CAN, [], SHELF) == 10.0
shop_pick.look_clearance = lambda s, t=None: 80.0 if abs(s["dir"][0]) < 0.05 else 5.0
assert shop._waist_turn_for("vitaCan", CAN, [], SHELF) is None                         # the hand too near the lip on the way
shop_pick.look_clearance = lambda s, t=None: 80.0

shop_pick.can_pick = lambda *a: True               # the elbow all but straight at 10 deg: a turn that leaves it bent
shop_pick.elbow_left = lambda g, s, *a: 45.0 if s["dir"][0] > 0.3 else 5.0 + abs(s["dir"][0])
assert shop._waist_turn_for("vitaCan", CAN, [], SHELF) == 20.0
shop_pick.elbow_left = lambda g, s, *a: 5.0 + abs(s["dir"][0])                          # none does: the best there is
assert abs(shop._waist_turn_for("vitaCan", CAN, [], SHELF)) == 30.0
shop_pick.can_pick, shop_pick.elbow_left = reach, lambda *a: 40.0 if reach(*a) else None

shop._free_ahead = lambda most: most                 # nothing in the way
own_together, own_tuck = shop._turn_and_reach, shop._tuck
shop._turn_and_reach, shop._tuck = lambda *a: False, lambda *a: None
did = []
def turn(rel, in_place=False, look=None, vel=None, lidar=True):
    did.append(("waist", rel, lidar))
    waist[0] = rel
    return True
fetch._waist_to = turn
fetch._straight_clear = lambda d, speed=None, stop=True, front=True: did.append(("base", round(d, 2), front)) or d
shop._hand_find = lambda product, seen, s, moved=False: (seen[0], seen[1:], s)
hit, others, s = shop._close_in("vitaCan", CAN, [], SHELF, "Vita Power")
assert did == [("waist", 10.0, False)] and abs(hit["centre_mm"][0] + 60.0) < 80.0      # the waist, never the base

did.clear()                                         # the way back: straight to where it stood at the store and never
shop.agv.pose = lambda: (0.0, 0.0, 0.0)             # behind it (owner, 12-29), the waist still turned, then to the front
waist[0] = 20.0
shop._back_to((0.17, 0.0, 0.0))
assert did == [("base", -0.17, False), ("waist", 0.0, False)], did
own_clear = shop._clear_from
for turned, back in ((20.0, 0.0), (20.0, 0.08), (0.0, 0.05)):      # too short a way: only when clear of the shelf
    shop._clear_from = lambda shelf, m: None
    did.clear()
    waist[0] = turned
    shop._back_to((back, 0.0, 0.0), SHELF)
    assert did == ([("base", -back, not turned)] if back else []) + ([("waist", 0.0, False)] if turned else []), did
    for clear, shelf in ((lambda shelf, m: "too near", SHELF), (lambda shelf, m: None, None)):
        shop._clear_from = clear
        did.clear()
        waist[0] = turned
        try:
            shop._back_to((back, 0.0, 0.0), shelf)
            raise AssertionError("went on by the shelf")
        except fetch.FetchError:
            assert not [d for d in did if d[0] == "waist"], did
shop._clear_from = own_clear

waist[0] = 20.0                                     # _clear_from: the tips against the lip all the way of the turn
shop._forward = lambda: np.array([0.0, 1.0])
shop.skills._joints = lambda: [0.0] * 6
shop.motion.saved_poses = lambda: {shop_pick.CARRY_POSE: [0.0] * 6}
shop.motion.tcp = lambda: [0.0] * 6
shop_pick.shelf_problem = lambda js, sup, t=None: None
for tip_y, back_m, ok in ((300.0, 0.0, True), (900.0, 0.0, False), (700.0, 0.3, True)):
    shop_pick.tips = lambda f, t=None, y=tip_y: np.array([0.0, y, 0.0])
    assert (shop._clear_from(SHELF, back_m) is None) == ok, (tip_y, back_m, shop._clear_from(SHELF, back_m))

# neither the waist nor a step alone (the soymilk at the tray's left end from the store place, 12-29): both, never backwards
waist[0] = 0.0
shop.motion.saved_poses = lambda: {products.HAND_POSE: [0.0] * 6}
shop_pick.look_clearance = lambda s, t=None: s["near_mm"] - 520.0
near_enough = lambda g, s, start, others=(), product=None: math.hypot(g[0], g[1]) < 760.0 and abs(g[0] + 60.0) < 80.0
shop_pick.can_pick = near_enough
shop_pick.elbow_left = lambda *a: 40.0 if near_enough(*a) else None
FAR = {"centre_mm": [-248.0, 849.0], "front_mm": [-248.0, 829.0], "width_mm": 50.0}
LIP = dict(SHELF, near_mm=800.0)
assert shop._waist_turn_for("soymilk", FAR, [], LIP) is None
m, deg = shop._ahead_and_turn("soymilk", FAR, [], LIP)
assert 0.0 < m < 0.2 and deg > 0, (m, deg)
assert shop._ahead_and_turn("soymilk", FAR, [], dict(LIP, near_mm=530.0)) is None        # no room before the lip to go in
did.clear()
hit, others, s = shop._close_in("soymilk", FAR, [], LIP, "Soymilk")
assert did == [("base", round(m, 2), True), ("waist", deg, False)], did
free = shop._free_ahead                              # a step longer than the way is free is no way to the product
shop._free_ahead = lambda most: m - 0.05
assert shop._ahead_and_turn("soymilk", FAR, [], LIP) is None or shop._ahead_and_turn("soymilk", FAR, [], LIP)[0] <= m - 0.05
shop._free_ahead = free
side = shop._never_back([("back", 0.33), ("turn", 12.7)], (0.0, 0.0, 0.0), (0.2, 0.1, 0.0), "Soymilk")   # by a turn
assert [k for k, _ in side] == ["turn", "straight", "turn"] and side[1][1] > 0 and abs(side[0][1]) < 30, side
for goal in ((-0.2, 0.05, 0.0), (0.03, 0.2, 0.0)):                 # behind it, or all but sideways: the order ends
    try:
        shop._never_back([("back", 0.33)], (0.0, 0.0, 0.0), goal, "Soymilk")
        raise AssertionError("went behind the store place")
    except fetch.FetchError:
        pass
ok = [("turn", 5.0), ("straight", 0.2)]
assert shop._never_back(ok, (0.0, 0.0, 0.0), (0.2, 0.0, 0.0), "Soymilk") is ok

# the smallest waist turn wins over the shortest step (owner, 12-29); straight ahead when that reaches it
waist[0] = 0.0
bent = lambda g, s, *a: 40.0 if g[1] < 700.0 or g[1] < 790.0 and s["dir"][0] > 0.3 else None
shop_pick.elbow_left, shop_pick.can_pick = bent, lambda *a: bent(*a) is not None
shop_pick.look_clearance = lambda s, t=None: s["near_mm"] - 480.0
AHEAD = {"centre_mm": [-60.0, 850.0], "front_mm": [-60.0, 830.0], "width_mm": 50.0}
m, deg = shop._ahead_and_turn("soymilk", AHEAD, [], dict(SHELF, near_mm=830.0))
assert deg == 0.0 and 0.15 <= m <= 0.24, (m, deg)
shop_pick.look_clearance = lambda s, t=None: s["near_mm"] - 660.0                       # no room to go in that far: the waist
assert shop._ahead_and_turn("soymilk", AHEAD, [], dict(SHELF, near_mm=830.0))[1] >= 20.0

# the waist and the arm together: only when the hand clears the lip at every angle and nothing stands in the sweep
shop._turn_and_reach, shop._tuck = own_together, own_tuck
shop_pick.pick_plan = lambda g, sup, start, others=(), product=None, turns=(): {"joints": {"before": [9.0] * 6}, "turn_deg": 0.0}
shop_pick.grasp_point = lambda hit, sup: np.array([*hit["centre_mm"][:2], 12.0])
products.room = lambda hit, others, sup: (None, 60.0)
gone = []
fetch.waist_with_arm = lambda deg, j, speed, vel=None: gone.append((deg, j[0])) or True
waist[0] = 0.0
assert shop._turn_and_reach("soymilk", AHEAD, [], SHELF, 10.0) and gone == [(10.0, 9.0)]
assert shop_pick._ready["plan"]["joints"]["before"] == [9.0] * 6
gone.clear()
shop_pick.shelf_problem = lambda js, sup, t=None: "the fingertips past it" if 0.05 < abs(sup["dir"][0]) < 0.12 else None
assert not shop._turn_and_reach("soymilk", AHEAD, [], SHELF, 10.0) and not gone          # half way round: refused
shop_pick.shelf_problem = lambda js, sup, t=None: None
products.room = lambda hit, others, sup: (2.0, 60.0)
assert not shop._turn_and_reach("soymilk", AHEAD, [], SHELF, 10.0) and not gone          # too close to its neighbour
shop_pick._ready.clear()

# with the product: to shop_look before the waist turns back, unless that way does not pass
moved = []
shop.motion.move_joints = lambda j, speed=None: moved.append(j)
shop.motion.saved_poses = lambda: {products.HAND_POSE: [1.0] * 6, shop_pick.CARRY_POSE: [2.0] * 6}
shop_pick.joint_move = lambda a, b, holding=False: b
waist[0] = 10.0
shop._tuck(SHELF, 0.2)
assert moved == [[1.0] * 6], moved
moved.clear()
shop_pick.shelf_problem = lambda js, sup, t=None: "too near"
shop._tuck(SHELF, 0.0)
def no(*a, **k):
    raise fetch.FetchError("no", "no")
shop_pick.joint_move = no
shop._tuck(SHELF, 0.2)
assert not moved
print("shop waist ok")

"""Self-check of tasks/shop_pick.py: the taught grasp turned with the shelf, the pick's and the put down's moves
checked with the offline kinematics, the hand camera's centring (no robot, no network): python tests/test_shop_pick.py"""
import math
import tempfile
from pathlib import Path

import no_robot                                     # noqa: F401  any connection to the robot fails the test
import numpy as np
from manipulation import skills
from robot import motion
from tasks import fetch
from tasks import shop_pick
from vision import calib, products

tmp = Path(tempfile.mkdtemp())
fetch.STATE_FILE = tmp / "lumi_task.json"           # never the real /dev/shm file
shop_pick.TEACH_FILE = tmp / "shop_grasp_teach.json"
shop_pick.MARK_FILE = tmp / "shop_grasp_mark.json"
fetch.log = lambda *a: None

# ---------- not taught: no pick ----------
try:
    shop_pick.pick("soymilk", {"centre_mm": [-100.0, 620.0]}, {}, "Soymilk", "두유")
    raise AssertionError("picked without a taught grasp")
except fetch.FetchError as e:
    assert e.args == shop_pick.NOT_TAUGHT, e.args

# ---------- a taught grasp: the hand as in shop_look (fingers level, ahead), the grasp point 230 mm out ----------
look = skills._ask("kine_forward", jointPosition=motion.saved_poses()["shop_look"])["cartPosition"]
R0 = calib.rpy_matrix(*look[3:])
OFF = np.array([0.0, 0.0, 230.0])
D = np.array([-0.476, 0.879]) / np.linalg.norm([-0.476, 0.879])
SHELF = {"kind": "lip", "z_mm": -10.0, "near_mm": 560.0, "dir": list(D)}
g_t = np.array([-100.0, 600.0, SHELF["z_mm"] + products.GRASP_ABOVE_LIP_MM])
f_t = list(g_t - R0 @ OFF) + list(look[3:])
assert np.allclose(shop_pick.grasp_offset(f_t, g_t), OFF, atol=1e-6)
T = {"flange": f_t, "grasp_mm": list(g_t), "dir": list(D), "yaw_deg": shop_pick._yaw(D),
     "offset_mm": list(OFF), "shelf": SHELF}
shop_pick.TEACH_FILE.write_text(__import__("json").dumps(T))

back = shop_pick.flange_at(g_t, D)                  # the taught shelf: the taught flange again
assert np.allclose(back[:3], f_t[:3], atol=0.01), (back, f_t)
assert calib.angle_between(calib.rpy_matrix(*back[3:]), R0) < 0.01
turned = shop_pick.flange_at(g_t, shop_pick._rz(10.0)[:2, :2] @ D)   # the shelf turned 10 deg: the hand too
assert abs(calib.angle_between(calib.rpy_matrix(*turned[3:]), R0) - 10.0) < 0.01
assert np.allclose(shop_pick.grasp_offset(turned, g_t), OFF, atol=1e-6)   # the grasp point stays between the fingers
assert np.allclose(shop_pick.product_axis(), R0.T @ [0, 0, 1])
print("taught grasp ok")

# ---------- the grasp point: the middle, the fingers' middle above the lip ----------
gp = shop_pick.grasp_point({"centre_mm": [-100.0, 620.0], "by": "hand + torso"}, SHELF)
assert np.allclose(gp, [-100.0, 620.0, SHELF["z_mm"] + products.GRASP_ABOVE_LIP_MM])
gb = shop_pick.grasp_point({"centre_mm": [-100.0, 620.0], "by": "hand + torso", "id": "vitaBottle"}, SHELF)
assert np.allclose(gb[:2], gp[:2] - 10.0 * np.array(SHELF["dir"])) and gb[2] == gp[2], gb     # the thin bottle: 1 cm less far in
gh = shop_pick.grasp_point({"centre_mm": [-100.0, 620.0], "by": "hand", "id": "soymilk"}, SHELF)
assert np.allclose(gh[:2], np.array([-100.0, 620.0]) + D * 25.0)   # a front seen: half its 50 mm further in
print("grasp point ok")

# ---------- by the shelf: in front of the lip or high over it ----------
own_fk = shop_pick._fk
R_level = list(skills.rpy_of(R0))
def fk_at(depth_mm, z_mm):                           # a flange pose whose grasp point is depth_mm along the shelf
    g_ = np.array([*(D * depth_mm), z_mm])
    return list(g_ - R0 @ OFF) + list(look[3:])
for depth, z, bad in ((450.0, 10.0, False),          # in front of the lip (560), tips too: fine
                      (600.0, 10.0, True),           # past it, low: among the products
                      (600.0, SHELF["z_mm"] + 200.0, False)):   # past it, high over it: fine
    shop_pick._fk = lambda j, depth=depth, z=z: fk_at(depth, z)
    why = shop_pick.shelf_problem([[0.0] * 6, [0.0] * 6], SHELF)
    assert (why is not None) == bad, (depth, z, why)
shop_pick._fk = lambda j: fk_at(500.0 - products.TIP_BEYOND_GRASP_MM / 2, 10.0)   # the grasp point in front, the
assert "fingertips" in shop_pick.shelf_problem([[0.0] * 6] * 2, dict(SHELF, near_mm=500.0))   # tips past: refused
shop_pick._fk = own_fk
print("shelf checks ok")
own_shelf = shop_pick.shelf_problem
shop_pick.shelf_problem = lambda js, sup, t=None: None   # the moves below: their geometry, not this made-up shelf

# ---------- the pick's moves, checked with the offline kinematics ----------
g = np.array([-100.0, 620.0, g_t[2]])
plan = shop_pick.pick_plan(g, SHELF, motion.saved_poses()["shop_look"])
p = plan["poses"]
out = products.out_mm(float(g[:2] @ D), SHELF)
assert out >= products.FINGERS["pad_mm"] / 2 + products.OUT_CLEAR_MM
assert np.allclose(np.array(p["up"][:3]) - p["grasp"][:3], [0, 0, products.LIFT_CLEAR_MM], atol=1e-6)
assert products.LIFT_CLEAR_MM >= 60.0                                 # over the 5 cm lip (owner 12-22)
step = np.array(p["back"][:3]) - p["up"][:3]                          # straight back: along the shelf only
assert abs(step[2]) < 1e-6 and np.allclose(step[:2] / np.linalg.norm(step[:2]), -D, atol=1e-6)
assert abs(np.linalg.norm(step[:2]) - out) < 1e-6
assert np.allclose(p["back"][3:], p["grasp"][3:])                     # no turn on the way out
assert np.allclose(np.array(p["grasp"][:3]) - p["before"][:3], [*(D * out), 0.0], atol=1e-6)
assert set(plan["joints"]) == {"before", "grasp", "up", "back", "carry"}
deeper = shop_pick.pick_plan(g + [*(D * 50.0), 0.0], SHELF, motion.saved_poses()["shop_look"])   # rows: the next
assert abs(deeper["out_mm"] - out - 50.0) < 1e-6                      # one further in comes that much further back
print("pick moves ok")

# ---------- a move that must not run is refused before anything moves ----------
try:
    shop_pick.pick_plan(g + [*(D * 900.0), 0.0], SHELF, motion.saved_poses()["shop_look"])   # out of reach
    raise AssertionError("an unreachable grasp was planned")
except fetch.FetchError as e:
    assert e.args == shop_pick.UNSAFE
print("refusals ok")

# ---------- the put down ----------
pl = shop_pick.place_plan(shop_pick.PLACE_GOAL_MM, -286.0, motion.saved_poses()[shop_pick.CARRY_POSE])
q = pl["poses"]
held = np.array(q["down"][:3]) + calib.rpy_matrix(*q["down"][3:]) @ OFF   # the grasp point at the put down
assert np.allclose(held, [*shop_pick.PLACE_GOAL_MM, -286.0 + shop_pick.BOTTOM_MM + shop_pick.PLACE_EXTRA_MM], atol=0.01)
assert any(abs(q["over"][2] - q["down"][2] - v) < 1e-6 for v in shop_pick.PLACE_ABOVE_MM) and np.allclose(q["over"][:2], q["down"][:2])
c_ = motion.saved_poses()[shop_pick.CARRY_POSE]     # what is held passes over the products put down before (12-30: it threw one over)
for x_ in (-105.0, -70.0, -37.0, 0.0):
    o_ = shop_pick.place_plan((x_, 655.0), -230.0, c_)["joints"]["over"]
    for k in range(21):
        f_ = np.asarray(shop_pick._fk([a + (b - a) * k / 20 for a, b in zip(c_, o_)]), float)
        low_ = (f_[:3] + calib.rpy_matrix(*f_[3:]) @ OFF)[2] - shop_pick.BOTTOM_MM + 230.0
        assert low_ > 140.0 + 15.0, (x_, k, low_)
assert abs(q["leave"][2] - q["off"][2] - shop_pick.LEAVE_UP_MM) < 1e-6 and abs(q["off"][2] - q["down"][2]) < 1e-6
print("put down ok")
shop_pick.shelf_problem = own_shelf

# ---------- the hand camera's centring: sign and size ----------
from vision import wrist_cam                         # noqa: E402
own = wrist_cam.table_to_pixel, shop_pick.product_column
right = np.array([D[1], -D[0], 0.0])
wrist_cam.table_to_pixel = lambda pts, flange, c=None: np.array([[640.0 + 4.0 * float((np.asarray(q_) - g) @ right),
                                                                  360.0] for q_ in pts])   # 4 px per mm to the right
for at, want in ((640.0, 0.0), (660.0, 5.0), (620.0, -5.0), (900.0, None)):
    shop_pick.product_column = lambda img, u, at=at: (int(at - 100), int(at + 100))
    got = shop_pick.centre_error(None, [0] * 6, g, SHELF, calib_=object())
    assert (got is None) if want is None else abs(got - want) < 1e-6, (at, got)
shop_pick.product_column = lambda img, u: (540, 740)
assert abs(shop_pick.centre_error(None, [0] * 6, g, SHELF, calib_=object(), bias_px=-8.0) - 2.0) < 1e-6   # bias
shop_pick.product_column = lambda img, u: None
assert shop_pick.centre_error(None, [0] * 6, g, SHELF, calib_=object()) is None
wrist_cam.table_to_pixel, shop_pick.product_column = own

# a picture before a product: the fingers at the bottom corners, the product between them, a post at the side
import cv2                                           # noqa: E402
img = np.full((720, 1280, 3), 235, np.uint8)         # the white wall
cv2.rectangle(img, (380, 0), (500, 455), (120, 170, 210), -1)   # a wooden post running up out of the picture
cv2.rectangle(img, (600, 240), (760, 440), (60, 170, 120), -1)  # the product's print
for x0 in (250, 870):                                # the fingers (dark grey), up from the bottom edge
    cv2.rectangle(img, (x0, 460), (x0 + 260, 719), (45, 45, 45), -1)
cols = shop_pick.product_column(img, 700.0)
assert cols is not None and abs((cols[0] + cols[1]) / 2 - 680) < 6, cols   # the product, not the post
print("centring ok")
# after the pick: the next product of the row (behind the grasp point) is no miss, one still in front is (12-23)
_cap = shop_pick.products.capture

_d = shop_pick._dir
shop_pick._dir = lambda s: np.array([0.0, 1.0])
shop_pick.products.capture = lambda **k: ([{"centre_mm": [0.0, 625.0]}], None, None)
assert not shop_pick.still_there(np.array([0.0, 605.0, 8.0]), None)
shop_pick.products.capture = lambda **k: ([{"centre_mm": [5.0, 585.0]}], None, None)
assert shop_pick.still_there(np.array([0.0, 605.0, 8.0]), None)
_capture = products.capture


def _blind(**k):
    raise products.ProductError("My camera isn't working right now.")


products.capture = _blind                                             # no picture: the product goes on to the table (12-30)
assert not shop_pick.still_there(np.array([0.0, 605.0, 8.0]), None)
products.capture = _capture
shop_pick.products.capture, shop_pick._dir = _cap, _d

# ---------- the hand may come turned (owner, 2026-12-29) ----------
sh = dict(SHELF, side_mm=[-300.0, 300.0])
for a in (0.0, 20.0, -30.0):
    tt = shop_pick.turned(sh, a, g)
    e = np.array(tt["dir"])
    assert abs(math.degrees(math.acos(min(1.0, float(e @ D)))) - abs(a)) < 1e-6
    at_lip = g[:2] - e * (g[:2] @ e - tt["near_mm"])                 # where the way in crosses the lip's line
    assert abs(at_lip @ D - sh["near_mm"]) < 1e-6
assert products.across("vitaCan", 30.0) == 50.0
assert shop_pick.way_problem(g, sh, 20.0, [], "soymilk") is None
assert "across" in shop_pick.way_problem(g, sh, 30.0, [], "soymilk")  # a carton turned that far is too wide
side = np.array([D[1], -D[0]])
def thing(right_mm, deep_mm, w=50.0):
    return {"centre_mm": [*(g[:2] + side * right_mm + D * deep_mm), 0.0], "width_mm": w}
assert shop_pick.way_problem(g, sh, 20.0, [], "vitaCan") is None
assert shop_pick.way_problem(g, sh, 20.0, [thing(0, 0)], "vitaCan") is None        # itself
assert "beside" in shop_pick.way_problem(g, sh, 20.0, [thing(60, -10)], "vitaCan") # a neighbour the turned hand meets
assert shop_pick.way_problem(g, sh, 20.0, [thing(0, 130)], "vitaCan") is None      # the next one of the row, behind
g_side = float(g[:2] @ side)
assert "end" in shop_pick.way_problem(g, dict(sh, side_mm=[g_side - 40.0, 300.0]), 10.0, [], "vitaCan")
shop_pick.shelf_problem = lambda js, sup, t=None: None
own_plan, tried = shop_pick._plan, []
def only(turn_ok):
    def plan_(g_, sup_, start_, turn):
        tried.append(turn)
        if turn != turn_ok:
            raise fetch.FetchError(*shop_pick.UNSAFE)
        return {"turn_deg": turn}
    return plan_
shop_pick._plan = only(-10.0)
assert shop_pick.pick_plan(g, sh, None, [], "vitaCan")["turn_deg"] == -10.0 and tried == [0.0, 10.0, -10.0]
shop_pick._plan = own_plan
base = shop_pick.pick_plan(g, sh, motion.saved_poses()["shop_look"], [], "vitaCan")
assert base["turn_deg"] == 0.0                                        # straight in whenever that passes
tp = shop_pick.pick_plan(g, sh, motion.saved_poses()["shop_look"], [], "vitaCan", (10.0,))
assert np.allclose(shop_pick.grasp_offset(tp["poses"]["grasp"], g), OFF, atol=1e-6)   # the same grasp, turned
assert abs(calib.angle_between(calib.rpy_matrix(*tp["poses"]["grasp"][3:]),
                               calib.rpy_matrix(*base["poses"]["grasp"][3:])) - 10.0) < 0.01
short = dict(T, offset_mm=[0.0, 0.0, 178.0])                          # taught with shorter fingers: the tips where
assert abs(np.linalg.norm(np.subtract(shop_pick.tips(f_t, short), f_t[:3])) - products.TIP_FLANGE_MM) < 1e-6   # they are now
shop_pick.shelf_problem = own_shelf
print("turned hand ok")

# ---------- a hand shown askew: kept square to the shelf, the product in the fingers' middle ----------
straight = shop_pick.squared(T)
side = np.array([D[1], -D[0], 0.0])
Rk = shop_pick._rz(6.0) @ calib.rpy_matrix(*straight["flange"][3:])   # 6 deg askew, the product 20 mm off the middle
Rs = shop_pick.squared(dict(T, flange=list(f_t[:3]) + list(skills.rpy_of(Rk)), offset_mm=list(OFF + Rk.T @ side * 20.0)))
z = calib.rpy_matrix(*Rs["flange"][3:])[:, 2]
assert abs(z @ side) < 1e-6 and z[:2] @ D > 0.99, z                   # the fingers point along the way in
assert abs(calib.rpy_matrix(*Rs["flange"][3:]) @ np.array(Rs["offset_mm"]) @ side) < 0.2, Rs["offset_mm"]
assert abs(Rs["offset_mm"][2] - OFF[2]) < 3.0                          # as deep as shown
again = shop_pick.squared(Rs)
assert np.allclose(again["offset_mm"], Rs["offset_mm"], atol=0.15) and np.allclose(again["flange"][3:], Rs["flange"][3:], atol=0.01)

fing = np.full((720, 1280, 3), 235, np.uint8)                         # the fingers' middle is read in the picture
assert shop_pick.fingers_middle(fing) is None and shop_pick.fingers_middle(None) is None
for a_, b_ in ((420, 553), (867, 1000)):
    fing[415:, a_:b_] = (25, 25, 25)
mid = shop_pick.fingers_middle(fing)
assert abs(mid - 710) <= 2, mid

# the can before boxes that touch it in the picture (12-29: taken as one thing, the hand went 80 mm aside): found by its
# width and colours, near where it was seen, and not the like-coloured bottle further off
shelf_ = np.full((720, 1280, 3), 205, np.uint8)
shelf_[150:440, 560:700] = (40, 40, 180)                              # a red box behind, a pink one beside
shelf_[150:440, 800:960] = (190, 170, 235)
shelf_[215:470, 660:830] = (30, 160, 240)                             # the can
shelf_[300:380, 680:810] = (160, 60, 30)
shelf_[215:470, 1040:1210] = (30, 160, 240)                           # the bottle's label
for a_, b_ in ((420, 553), (867, 1000)):
    shelf_[415:, a_:b_] = (25, 25, 25)
can_hist = products.hist_of(shelf_[215:445, 660:830])
for near_u in (708, 640, 800):
    got = shop_pick.product_window(shelf_, near_u, 170, 150, can_hist)
    assert got is not None and abs(got[0] - 660) <= 3 and abs(got[1] - 830) <= 3, (near_u, got)
lit = shelf_.copy()
lit[690:, :640] = 215                                                 # light on the metal under the left finger (12-30): still a finger
assert shop_pick.finger_tips(products.finger_mask(lit)) == shop_pick.finger_tips(products.finger_mask(shelf_)) is not None
got = shop_pick.product_window(lit, 708, 170, 150, can_hist)
assert got is not None and abs(got[0] - 660) <= 3, got
dark = shelf_.copy()
dark[60:300, 1050:1200] = (20, 25, 30)                                # a brown bottle beside it, dark and higher than the
got = shop_pick.product_window(dark, 708, 170, 150, can_hist)         # fingers (12-30: taken for a finger, no can found)
assert got is not None and abs(got[0] - 660) <= 3, got
shelf_[215:470, 660:830] = 205                                        # gone: nothing there
assert shop_pick.product_window(shelf_, 708, 170, 150, can_hist) is None
print("square hand ok")
print("all shop pick checks passed")

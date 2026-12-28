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
assert abs(q["over"][2] - q["down"][2] - shop_pick.PLACE_ABOVE_MM) < 1e-6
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
shop_pick.products.capture, shop_pick._dir = _cap, _d
print("all shop pick checks passed")

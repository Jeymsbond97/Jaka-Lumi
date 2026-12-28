"""Self-check of vision/products.py on drawn shelf scenes (no camera, no robot): python tests/test_products.py

A camera above and before a shelf board looks down at three products: a round can, a flat carton and a thin round
bottle, each its own colour. Depth and colour are ray cast, so sizes and places are known exactly.
"""
import json
import math
import tempfile
from pathlib import Path

import numpy as np

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from vision import products

tmp = Path(tempfile.mkdtemp())
products.TAUGHT_FILE = tmp / "shop_products.json"   # never the real data file
products.LOOK_FILE = tmp / "lumi_shop_look.json"

W, H = 1280, 720
INTR = {"fx": 608.3, "fy": 608.4, "cx": 636.9, "cy": 363.2, "dist": [0, 0, 0, 0, 0]}
CAM = np.array([0.0, 0.0, 300.0])                   # mm, arm frame: x right, y forward, z up
TILT = math.radians(35)                             # looking down this much
# camera axes (x right, y down, z forward, tilted down) as columns in the arm frame
R = np.column_stack([[1, 0, 0], [0, -math.sin(TILT), -math.cos(TILT)], [0, math.cos(TILT), -math.sin(TILT)]])
T = np.eye(4)
T[:3, :3], T[:3, 3] = R, CAM
BOARD = (-400.0, 400.0, 250.0, 700.0)               # x0, x1, y0, y1; the board's top at z 0, the wall at y1
ORANGE, GREEN, BROWN, WOOD, WALL = (20, 140, 250), (90, 200, 120), (30, 90, 150), (170, 190, 205), (235, 235, 235)


def can(x, y, colour, r=26.0, h=120.0):
    return ("cyl", x, y, r, h, colour)


def carton(x, y, colour, w=40.0, d=60.0, h=140.0):
    return ("box", x - w / 2, x + w / 2, y - d / 2, y + d / 2, h, colour)


def render(items):
    """Depth (mm, uint16) and colour (BGR) the camera sees of the board, the wall and `items`."""
    us, vs = np.meshgrid(np.arange(W), np.arange(H))
    rays = np.stack([(us - INTR["cx"]) / INTR["fx"], (vs - INTR["cy"]) / INTR["fy"], np.ones_like(us, float)], -1)
    dirs = rays @ R.T                               # arm frame directions, per unit of camera depth
    best = np.full((H, W), np.inf)
    colour = np.zeros((H, W, 3), np.uint8)

    def hit(t, ok, c):
        nonlocal best
        ok = ok & (t > 0) & (t < best)
        best = np.where(ok, t, best)
        colour[ok] = c

    with np.errstate(divide="ignore", invalid="ignore"):
        t = (0.0 - CAM[2]) / dirs[..., 2]           # the board's top
        p = CAM + dirs * t[..., None]
        hit(t, (p[..., 0] > BOARD[0]) & (p[..., 0] < BOARD[1]) & (p[..., 1] > BOARD[2]) & (p[..., 1] < BOARD[3]), WOOD)
        t = (BOARD[3] - CAM[1]) / dirs[..., 1]      # the wall behind it
        p = CAM + dirs * t[..., None]
        hit(t, (p[..., 2] > 0) & (np.abs(p[..., 0]) < 400), WALL)
        for it in items:
            if it[0] == "cyl":
                _, x, y, r, h, c = it
                ox, oy = CAM[0] - x, CAM[1] - y
                a = dirs[..., 0] ** 2 + dirs[..., 1] ** 2
                b = 2 * (ox * dirs[..., 0] + oy * dirs[..., 1])
                disc = b * b - 4 * a * (ox * ox + oy * oy - r * r)
                t = (-b - np.sqrt(disc)) / (2 * a)
                z = CAM[2] + dirs[..., 2] * t
                hit(t, (disc > 0) & (z > 0) & (z < h), c)
                t = (h - CAM[2]) / dirs[..., 2]     # its top
                p = CAM + dirs * t[..., None]
                hit(t, (p[..., 0] - x) ** 2 + (p[..., 1] - y) ** 2 < r * r, c)
            else:
                _, x0, x1, y0, y1, h, c = it
                lo = (np.array([x0, y0, 0.0]) - CAM) / dirs
                hi = (np.array([x1, y1, h]) - CAM) / dirs
                tn = np.nanmax(np.minimum(lo, hi), axis=-1)
                tf = np.nanmin(np.maximum(lo, hi), axis=-1)
                hit(tn, tn < tf, c)
    depth = np.where(np.isfinite(best), best, 0).astype(np.uint16)
    return depth, colour


def look(items):
    depth, colour = render(items)
    found, shelf = products.things(colour, depth, INTR, T)
    return found, shelf, colour


SCENE = [can(-120, 420, ORANGE), carton(0, 450, GREEN), can(120, 420, BROWN, r=20.0, h=110.0)]

# ---------- the board and the things on it ----------
found, shelf, colour = look(SCENE)
assert shelf is not None and abs(shelf["z_mm"]) < 3, shelf
assert len(found) == 3, [(t["width_mm"], t["height_mm"]) for t in found]
c, k, b = found                                     # left to right in the picture
for t, w, h in ((c, 52, 120), (k, 40, 140), (b, 40, 110)):
    assert abs(t["width_mm"] - w) < 6, (t["width_mm"], w)
    assert abs(t["height_mm"] - h) < 8, (t["height_mm"], h)
assert c["round"] and b["round"] and not k["round"], [(t["round"], t["sag_mm"]) for t in found]
assert abs(c["centre_mm"][0] + 120) < 6 and abs(c["centre_mm"][1] - 420) < 10, c["centre_mm"]
assert abs(k["front_mm"][1] - 420) < 8, k["front_mm"]   # a carton's place is its front: its depth is not seen
assert c["colour"] == "orange" and k["colour"] == "green", (c["colour"], k["colour"])
assert products.colour_distance(c["hist"], c["hist"]) < 1e-6
assert products.colour_distance(c["hist"], k["hist"]) > 0.6
print("things ok")

# nothing on the board, nothing in view
assert look([])[0] == []
print("empty ok")

# ---------- several frames ----------
st = products.steady([found] * 5)
assert len(st) == 3 and all(t["seen"] == 5 and t["spread"] == 0 for t in st)
assert products.steady([found] * 3) == []           # seen too few times
print("steady ok")

# ---------- teach, then find again ----------
products.save_look(st, shelf, 40.0)
data = products.teach({1: "vitaCan", 2: "soymilk", 3: "vitaBottle"})
assert set(data["products"]) == {"vitaCan", "soymilk", "vitaBottle"} and data["shelf"]["lift_mm"] == 40.0
assert products.taught()["products"]["soymilk"]["round"] is False

# moved a little and two of them swapped: each is still told by its colour, size and shape
moved, _, _ = look([can(110, 430, ORANGE), carton(-15, 445, GREEN), can(-120, 410, BROWN, r=20.0, h=110.0)])
seen = products.steady([moved] * 5)
for pid, x in (("vitaCan", 110), ("soymilk", -15), ("vitaBottle", -120)):
    hit = products.find(pid, seen)
    assert hit is not None and abs(hit["centre_mm"][0] - x) < 10, (pid, hit and hit["centre_mm"])
print("find ok")

# sold out: not on the shelf, never another product instead
gone, _, _ = look([carton(0, 450, GREEN), can(120, 420, BROWN, r=20.0, h=110.0)])
seen = products.steady([gone] * 5)
assert products.find("vitaCan", seen) is None
assert products.find("soymilk", seen)["product"] == "soymilk"
# a thing of the can's size in another colour is not the can
other, _, _ = look([can(-120, 420, (200, 60, 40))])
assert products.find("vitaCan", products.steady([other] * 5)) is None
print("sold out ok")

try:
    products.find("water", seen)
    raise AssertionError("an untaught product was found")
except products.ProductError:
    pass
try:
    products.teach({4: "water"})
    raise AssertionError("a thing the look did not see was taught")
except products.ProductError:
    pass
print("errors ok")
# ---------- the hand camera: products drawn on a white shelf, seen level from 300 mm ----------
import cv2
from vision import wrist_cam
K = np.array([[900.0, 0, 640], [0, 900.0, 360], [0, 0, 1]])
calib = wrist_cam.Calib(K, np.zeros(5), np.eye(4), (1280, 720), 30, "Rz Ry Rx")
flange = [0.0, 0.0, 40.0, -90.0, 0.0, 0.0]          # camera at (0, 0, 40) looking along +y, picture upright
lip = {"kind": "lip", "z_mm": 0.0, "near_mm": 300.0, "dir": [0.0, 1.0], "side_mm": [-250.0, 250.0], "far_mm": 600.0}
front_y = lip["near_mm"] + products.FRONT_BEHIND_LIP_MM
img = np.full((720, 1280, 3), 235, np.uint8)
lip_px = wrist_cam.table_to_pixel([[-250, 300, -40], [250, 300, -40], [250, 300, 0], [-250, 300, 0]], flange, calib)
cv2.fillPoly(img, [np.round(lip_px).astype(np.int32)], (245, 245, 245))   # the white lip, not a thing
drawn = [(-120.0, 53.0, 70.0, (0, 140, 255)), (-20.0, 62.0, 90.0, (80, 200, 120)), (80.0, 48.0, 110.0, (20, 50, 90))]
for x, w, h, bgr in drawn:                           # orange can, green carton, brown bottle (dark: not background)
    q = [[x - w / 2, front_y, -40], [x + w / 2, front_y, -40], [x + w / 2, front_y, h], [x - w / 2, front_y, h]]
    cv2.fillPoly(img, [np.round(wrist_cam.table_to_pixel(q, flange, calib)).astype(np.int32)], bgr)
post = [[220, front_y, -40], [240, front_y, -40], [240, front_y, 600], [220, front_y, 600]]   # a post going on up
cv2.fillPoly(img, [np.round(wrist_cam.table_to_pixel(post, flange, calib)).astype(np.int32)], (120, 180, 210))
seen = products.hand_things(img, flange, lip, calib)
assert len(seen) == 3, [(t["width_mm"], t["front_mm"]) for t in seen]
for t, (x, w, h, _) in zip(seen, drawn):
    assert abs(t["front_mm"][0] - x) < 4 and abs(t["front_mm"][1] - front_y) < 1, t["front_mm"]
    assert abs(t["width_mm"] - w) < 5 and abs(t["height_mm"] - h) < 6, (t["width_mm"], t["height_mm"])
    assert t["grasp_mm"][2] == lip["z_mm"] + products.GRASP_ABOVE_LIP_MM
assert [t["colour"] for t in seen][0] == "orange", [t["colour"] for t in seen]
# taught by the hand, found again after the carton and the can swapped places
hands = {pid: {"hand": {k: t[k] for k in ("front_mm", "along_mm", "width_mm", "height_mm", "hist", "colour")}}
         for pid, t in zip(("vitaCan", "soymilk", "vitaBottle"), seen)}
img2 = np.full((720, 1280, 3), 235, np.uint8)
for x, w, h, bgr in ((-20.0, 53.0, 70.0, (0, 140, 255)), (-120.0, 62.0, 90.0, (80, 200, 120)),
                     (80.0, 48.0, 110.0, (20, 50, 90))):
    q = [[x - w / 2, front_y, -40], [x + w / 2, front_y, -40], [x + w / 2, front_y, h], [x - w / 2, front_y, h]]
    cv2.fillPoly(img2, [np.round(wrist_cam.table_to_pixel(q, flange, calib)).astype(np.int32)], bgr)
got = products.identify(products.hand_things(img2, flange, lip, calib), hands, products.hand_cost)
assert abs(got["vitaCan"]["front_mm"][0] + 20) < 4 and abs(got["soymilk"]["front_mm"][0] + 120) < 4, got
assert abs(got["vitaBottle"]["front_mm"][0] - 80) < 4

# paired with the torso camera: the can pushed 120 mm further in looks smaller to the hand camera, its size and place
# come from the torso's depth; the bottle has no depth (hand only)
torso_can = {"front_mm": [-20.0, front_y + 120], "centre_mm": [-20.0, front_y + 146.5], "width_mm": 53.0,
             "height_mm": 70.0, "round": True, "grasp_mm": [-20.0, front_y + 146.5, 10.0], "hist": [0], "box": [0] * 4}
torso_carton = {"front_mm": [-120.0, front_y], "centre_mm": [-120.0, front_y], "width_mm": 62.0, "height_mm": 90.0,
                "round": False, "grasp_mm": [-120.0, front_y, 10.0], "hist": [0], "box": [0] * 4}
img3 = np.full((720, 1280, 3), 235, np.uint8)
for x, y, w, h, bgr in ((-20.0, front_y + 120, 53.0, 70.0, (0, 140, 255)), (-120.0, front_y, 62.0, 90.0, (80, 200, 120)),
                        (80.0, front_y, 48.0, 110.0, (20, 50, 90))):
    q = [[x - w / 2, y, -40], [x + w / 2, y, -40], [x + w / 2, y, h], [x - w / 2, y, h]]
    cv2.fillPoly(img3, [np.round(wrist_cam.table_to_pixel(q, flange, calib)).astype(np.int32)], bgr)
hand3 = products.pair(products.hand_things(img3, flange, lip, calib), [torso_carton, torso_can], flange, lip, calib)
assert len(hand3) == 3 and [t["torso"] is not None for t in hand3] == [True, True, False], hand3
assert hand3[1]["width_mm"] < 45                     # the hand camera alone sees the pushed in can too small
taught3 = {"vitaCan": {**{k: torso_can[k] for k in ("width_mm", "height_mm", "round")}, "hand": hands["vitaCan"]["hand"]},
           "soymilk": {**{k: torso_carton[k] for k in ("width_mm", "height_mm", "round")},
                       "hand": hands["soymilk"]["hand"]},
           "vitaBottle": {"round": True, "hand": hands["vitaBottle"]["hand"]}}
got = products.identify(hand3, taught3, products.hand_cost)
assert set(got) == {"vitaCan", "soymilk", "vitaBottle"}, got
assert got["vitaCan"]["torso"]["centre_mm"] == torso_can["centre_mm"]
assert got["vitaBottle"]["torso"] is None
# the torso's depth of the carton run together with a post beside it (85 mm wide): the hand camera's look counts
merged = [dict(t) for t in hand3]
merged[0]["torso"] = dict(merged[0]["torso"], width_mm=85.0, centre_mm=[-60.0, 330.0])
got = products.identify(merged, taught3, products.hand_cost)
assert "soymilk" in got, got.keys()
print("hand camera ok")
# the hand camera tilted on its mount (owner 12-22): measured from the torso camera's products, then read with it
true = {"pitch_deg": 8.0, "yaw_deg": -3.0, "roll_deg": 1.0}
own_load = wrist_cam.load_calib
wrist_cam.load_calib = lambda path=None: calib
tilted = products.hand_calib(true)
img4 = np.full((720, 1280, 3), 235, np.uint8)
torso4 = []
for x, w, h, bgr in drawn:
    q = [[x - w / 2, front_y, 0], [x + w / 2, front_y, 0], [x + w / 2, front_y, h], [x - w / 2, front_y, h]]
    cv2.fillPoly(img4, [np.round(wrist_cam.table_to_pixel(q, flange, tilted)).astype(np.int32)], bgr)
    torso4.append({"front_mm": [x, front_y], "height_mm": h})
fix, n, err = products.measure_fix(img4, flange, lip, torso4)
assert n == 3 and err < 3 and all(abs(fix[k] - true[k]) < 1.0 for k in true), (fix, n, err)
products.HAND_FIX_FILE = Path(tempfile.mkdtemp()) / "fix.json"
assert products.hand_calib() is calib                # no fix saved: the calibration as it is
products.HAND_FIX_FILE.write_text(json.dumps(fix))
seen4 = products.hand_things(img4, flange, lip)      # read with the saved tilt
assert len(seen4) == 3 and all(abs(t["front_mm"][0] - x) < 6 for t, (x, *_) in zip(seen4, drawn)), seen4
wrist_cam.load_calib = own_load
print("hand camera tilt ok")
# room beside a product along the shelf
sup = {"dir": [0.0, 1.0]}
hit = {"centre_mm": [0.0, 500.0], "width_mm": 50.0}
assert products.room(hit, [{"centre_mm": [-80.0, 520.0], "width_mm": 60.0}, {"centre_mm": [100.0, 480.0], "width_mm": 40.0}],
                     sup) == (25.0, 55.0)
assert products.room(hit, [], sup) == (None, None)
assert products.fits(53.0) and products.fits(45.0) and not products.fits(65.0)   # the DH: 66 mm open, closes all the way
assert products.out_mm(900.0, {"near_mm": 780.0}) == 120.0 + products.TIP_BEYOND_GRASP_MM + products.OUT_CLEAR_MM
print("room ok")
print("all products checks passed")

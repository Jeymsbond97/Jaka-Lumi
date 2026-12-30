"""Shop products on a shelf, seen by the torso camera: found by depth, told apart by colour, size and shape.

The products are not COCO classes (a soymilk carton is none), so they are not found by the detector. Depth finds them
above the shelf's support line: the top of the board along the shelf's front (a lip that hides the products' lower
part; the camera, about level with it, never sees the shelf board), else the shelf board itself (the biggest level
surface in view). Everything above that line, in front of the wall and narrower than a product can be, is a thing on
the shelf. Each thing is measured (width, its visible height above the line, round or flat front) and its colours are
kept as a hue-saturation-brightness histogram. With a lip the hand grasps the visible part GRASP_ABOVE_LIP_MM above it
(owner, 2026-12-22). Taught once by name (data/shop_products.json), a product is found again by the thing that
looks most like it, also when it was moved a little or another product stands where it stood.

    python vision/products.py look                          # what stands on the shelf now, numbered left to right
                                                            # (picture: logs/shop_look.jpg)
    python vision/products.py teach 1=vitaCan 2=soymilk     # name the numbers of the last look and keep them
    python vision/products.py learn 1=vitaCan 2=soymilk     # one more look of them with the torso camera (other light,
                                                            # another distance), numbered left to right
    python vision/products.py find vitaCan                  # where that product is now (picture: logs/shop_find.jpg)
    python vision/products.py list                          # what is taught
    python vision/products.py handfix [reset]               # measure (or remove) the hand camera's shop tilt

The hand camera (vision/wrist_cam.py: colour only, calibrated on the flange) looks too when the arm stands at the app
pose HAND_POSE (saved from the app: the camera level with the products, ~30 cm in front). It sees what the depth camera
can't (a brown glass bottle gives no depth) and from closer: with it the things are numbered and found by the hand
camera, placed on the products' front plane FRONT_BEHIND_LIP_MM behind the lip the torso camera found. The command line
only reads the cameras: to look with the hand, put the arm at HAND_POSE from the app first.

Only the camera is read: nothing moves. Positions are mm in the arm base frame (objects.base_from_camera), x and y
level, z up; the products are taught and found with the robot at the same shelf marker and lift, so their places
compare.
"""
import collections
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from vision import camview
from vision import objects

ROOT = Path(__file__).resolve().parents[1]      # the project folder
TAUGHT_FILE = ROOT / "data" / "shop_products.json"
LOOK_FILE = Path("/dev/shm/lumi_shop_look.json")   # the last look, for teach
LOOK_PICTURE = ROOT / "logs" / "shop_look.jpg"
FIND_PICTURE = ROOT / "logs" / "shop_find.jpg"
CAMERA = objects.CAMERA

STRIDE = 2                   # every this many pixels of the depth frame are used (1280 x 720 -> ~230 000 points; a
                             # can 1 m away still gives ~250)
LEVEL_DEG = 12.0             # a point whose surface leans less than this is level (a shelf board, a product's top)
LEVEL_BIN_MM = 5.0           # level points are counted in height bins this tall; the fullest is the shelf board
LEVEL_MIN_POINTS = 400       # ... with at least this many points (a can's top gives ~100 at STRIDE 3)
BOARD_TOL_MM = 10.0          # the board's level points lie within this of its height
LIP_BIN_MM = (30.0, 10.0)    # the lip: points counted in cells this deep (along the view) and this tall
LIP_WIDE_MM = 200.0          # ... a cell of the lip's front spans at least this wide (a product, a shelf post: less)
LIP_CELL_POINTS = 20         # ... with at least this many points
LIP_GAP_MM = 20.0            # ... and no gap wider than this across it (three products in a row are not a lip)
LIP_FILLED = 0.85            # ... at least this share of its width has points
LIP_FRONT_MM = 10.0          # _whole: the front's points lie this near its line (3 mm measured, 12-29; a post beside it 50)
LIP_FRONT_DOWN_MM = 45.0     # ... from its top down to this
LIP_GAP_POINTS = 10          # ... and it goes on where the next LIP_GAP_MM of it has this many points (150 measured)
LIP_TURNS_DEG = range(-30, 31, 5)   # the lip is looked for across the view turned this much from the arm's y
LIP_TALL_MM = (25.0, 120.0)  # ... and the lip's front is this tall (a wall: taller; the floor, a board's top: one cell)
LIP_SAME_MM = (40.0, 40.0)   # lips this near (along the view, in height) are the same one, seen in two cells
LIP_MATCH_MM = (150.0, 40.0)  # a lip this near the taught one in height (the second) is it, at a find
LIP_REACH_MM = 1000.0        # a lip the hand can work at: its front at most this far from the arm base
LIP_Z_MM = (-450.0, 450.0)   # ... and its top between these heights (lower: the floor, a bed; higher: a picture)
SHELF_DEEP_MM = 100.0        # ... and the wall at least this far behind its front (a wall's own ledge: less)
LIP_MIN_THINGS = 2           # ... and at least this many things behind it (the shop shelf holds three)
FINGER_CLEAR_MM = 10.0       # the fingers' lower edge passes this far above the lip's top (owner, 2026-12-22)
FINGER_HEIGHT_MM = 30.0      # the fingers are this tall with the hand level (owner measured, 2026-12-28)
GRASP_ABOVE_LIP_MM = FINGER_CLEAR_MM + FINGER_HEIGHT_MM / 2   # the fingers' middle: where the hand grasps
SHELF_MIN_DEPTH_MM = 60.0    # things are looked for at least this far behind the lip's front
SHELF_MAX_DEPTH_MM = 500.0   # ... and at most this far (no wall seen behind them)
WALL_BIN_MM = 20.0           # the wall behind the products: the fullest depth bin this deep above the lip
LIP_ABOVE_MAX_MM = 200.0     # above a lip things are at most this tall (a mirror or the next shelf hangs higher)
LIP_MIN_POINTS = 40          # ... and a thing has at least this many points (only its top shows above the lip)
LIP_CLOSE_CELLS = 1          # ... and gaps only this wide are closed (products stand ~25 mm apart, beside posts)
EDGE_JUMP_MM = 20.0          # a point whose neighbours' depth differs this much is on an edge (a flying pixel that
                             # fills the gap between two products): left out above a lip
LIP_MIN_WIDTH_MM = 30.0      # ... and is at least this wide (the shelf's posts: 24-28 mm; the products: 45-60)
POST_MM = 15.0               # a thing reaching this near LIP_ABOVE_MAX_MM goes on higher: a shelf post, not a product
SIDE_MARGIN_MM = -5.0        # things beside the lip's ends by more than this are beside the shelf (the posts
                             # stand just outside the tray's ends)
ABOVE_MIN_MM = 12.0          # a thing's points are at least this far above the board (its own edge and depth noise
                             # stay out)
ABOVE_MAX_MM = 320.0         # ... and at most this far (the shelf above, the wall)
BACK_MARGIN_MM = 8.0         # points this near the board's far edge or beyond are the wall behind it
CELL_MM = 6.0                # things are told apart on a top-down grid of cells this size
CLOSE_CELLS = 2              # cells closed over a gap this wide (a can's sides seen in two halves)
MIN_POINTS = 120             # a thing has at least this many points
MAX_WIDTH_MM = 160.0         # wider is a wall or a box of something, not a product
MIN_WIDTH_MM = 15.0
MID_BAND = objects.MID_BAND  # width and shape are measured on this band of the thing's height
EDGE_PCT = objects.EDGE_PCT
ROUND_SAG_MM = 4.0           # a front bulging back this much at its edges (a fitted parabola) is round; a carton's
ROUND_SAG_SHARE = 0.12       # flat front sags ~0 (and at least this share of the width: a thin bottle bulges less)
HUE_BINS, SAT_BINS, VAL_BINS = 30, 4, 3   # colour histogram size (brightness too: an orange can and a brown bottle
                             # share their hue)
DARK_V = objects.DARK_V      # darker pixels have no colour the camera can tell: left out of the histogram
FRAMES = 6                   # depth frames looked at (the camera service writes one every 0.5 s)
FRAME_GAP_S = camview.DEPTH_EVERY_S
FRAME_LAG_S = 0.3            # s; frames written this long after a move ended were taken after it
SAME_MM = 30.0               # things in two frames this near (centre) are the same thing
MIN_SEEN = 4                 # a thing is believed when seen in this many of the frames
COLOUR_MAX = 0.45            # Bhattacharyya distance of the colour histograms: more is another product
SIZE_TOL = 0.25              # width and height may differ this much (share) from the taught ones
SIZE_WEIGHT = 2.0            # a size off by SIZE_TOL costs half as much as no colour in common
PLACE_MM = 300.0             # a thing this far from where the product was taught costs as much as a wrong colour
PLACE_WEIGHT = 0.3
LOOKS_MAX = 12               # looks kept of one product (other light, another distance): it is told by the nearest one
LOOK_NEW = 0.2               # a look at least this unlike the kept ones is worth keeping (the same light: up to 0.18)
LOOK_COLOUR_MAX = 0.40       # soft_distance to the nearest look: more is another product (12-29: own 0.04-0.18, in the
                             # evening light ~0.33; other 0.46-0.79)
LOOK_MARGIN = 0.08           # a thing must be this much more like the product than like any other one
BEHIND_MM = 60.0             # a thing whose front stands this far behind the product's: the fingers (~36 mm past its
                             # front) end before it, so it takes no room beside the product (owner, 12-29: tea boxes)
SHAPE_COST = 0.15            # round taught, flat seen (or the other way)
LOOK_MAX_AGE_S = 600.0       # teach takes the numbers of a look at most this old


class ProductError(RuntimeError):
    pass


# ---------- depth to points ----------
def cloud(depth, intr, T, stride=STRIDE):
    """Points of a depth frame on a grid: (H, W, 3) mm in the arm base frame (NaN without depth) and the (H, W, 2)
    pixel (u, v) of each."""
    h, w = depth.shape
    vs, us = np.mgrid[0:h:stride, 0:w:stride]
    z = depth[vs, us].astype(np.float64)
    K = np.array([[intr["fx"], 0, intr["cx"]], [0, intr["fy"], intr["cy"]], [0, 0, 1]])
    px = np.stack([us.ravel(), vs.ravel()], axis=1).astype(np.float64).reshape(-1, 1, 2)
    n = cv2.undistortPoints(px, K, np.array(intr.get("dist", [0, 0, 0, 0, 0]))).reshape(-1, 2)
    zz = z.ravel()
    cam = np.stack([n[:, 0] * zz, n[:, 1] * zz, zz])
    pts = (T[:3, :3] @ cam + T[:3, 3:4]).T.reshape(vs.shape + (3,))
    pts[z <= 0] = np.nan
    return pts, np.stack([us, vs], axis=-1)


def level_mask(pts):
    """True where the surface through a grid point and its right and lower neighbours leans less than LEVEL_DEG."""
    a = pts[:-1, 1:] - pts[:-1, :-1]
    b = pts[1:, :-1] - pts[:-1, :-1]
    n = np.cross(a, b)
    norm = np.linalg.norm(n, axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        up = np.abs(n[..., 2]) / norm
    out = np.zeros(pts.shape[:2], bool)
    out[:-1, :-1] = up > np.cos(np.radians(LEVEL_DEG))
    return out


def board(pts, level):
    """The shelf board: {"kind": "board", "z_mm", "near_mm", "far_mm" (its far edge along "dir"), "dir" (level unit
    vector from the arm into the shelf), "side_mm" (None: any)}; None when no level surface is big enough."""
    p = pts[level & ~np.isnan(pts[..., 2])]
    if len(p) < LEVEL_MIN_POINTS:
        return None
    lo = np.floor(p[:, 2].min() / LEVEL_BIN_MM) * LEVEL_BIN_MM
    counts, edges = np.histogram(p[:, 2], bins=np.arange(lo, p[:, 2].max() + 2 * LEVEL_BIN_MM, LEVEL_BIN_MM))
    i = int(np.argmax(counts))
    if counts[i] < LEVEL_MIN_POINTS:
        return None
    near = p[np.abs(p[:, 2] - (edges[i] + LEVEL_BIN_MM / 2)) < BOARD_TOL_MM]
    z = float(np.median(near[:, 2]))
    d = near[:, :2].mean(axis=0)
    d = d / np.linalg.norm(d) if np.linalg.norm(d) > 0 else np.array([0.0, 1.0])
    far = float(np.percentile(near[:, :2] @ d, 99)) - BACK_MARGIN_MM
    return {"kind": "board", "z_mm": z, "near_mm": None, "far_mm": far, "dir": [float(d[0]), float(d[1])],
            "side_mm": None}


def lips(p):
    """Fronts of shelf lips in the points (N, 3): wide, 25-120 mm tall, upright, unbroken. [{"kind": "lip", "z_mm"
    (its top), "near_mm" (its front along "dir"), "dir", "side_mm" (its ends across "dir"), "points"}], nearest
    first. The robot may stand turned to the shelf: the lip is looked for along LIP_TURNS_DEG from y."""
    p = p[~np.isnan(p[:, 2])]
    if len(p) < LIP_CELL_POINTS:
        return []
    found = []
    for deg in LIP_TURNS_DEG:
        r = np.radians(deg)
        d, side = np.array([np.sin(r), np.cos(r)]), np.array([np.cos(r), -np.sin(r)])
        a, x = p[:, :2] @ d, p[:, :2] @ side
        ka = np.floor(a / LIP_BIN_MM[0]).astype(np.int64)
        kz = np.floor(p[:, 2] / LIP_BIN_MM[1]).astype(np.int64)
        order = np.lexsort((kz, ka))
        ka_s, kz_s, x_s = ka[order], kz[order], x[order]
        key = (ka_s - ka_s.min()) * (kz_s.max() - kz_s.min() + 2) + (kz_s - kz_s.min())
        starts = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
        count = np.diff(np.r_[starts, len(key)])
        wide = (np.maximum.reduceat(x_s, starts) - np.minimum.reduceat(x_s, starts) >= LIP_WIDE_MM) & \
            (count >= LIP_CELL_POINTS)
        cells = {}
        for s0, n, ok in zip(starts, count, wide):
            if ok and _filled(x_s[s0:s0 + n]):
                cells.setdefault(int(ka_s[s0]), []).append(int(kz_s[s0]))
        for ia, zs in cells.items():
            zs.sort()
            run = [zs[0]]
            for zb in zs[1:] + [None]:
                if zb is not None and zb == run[-1] + 1:
                    run.append(zb)
                    continue
                tall = (run[-1] - run[0] + 1) * LIP_BIN_MM[1]
                if LIP_TALL_MM[0] <= tall <= LIP_TALL_MM[1]:
                    m = (ka == ia) & (kz >= run[0]) & (kz <= run[-1])
                    found.append(_lip(p[m]))
                if zb is not None:
                    run = [zb]
    found = [f for f in found if f is not None]
    found.sort(key=lambda f: -f["points"])
    kept = []
    for f in found:
        if all(abs(f["near_mm"] - k["near_mm"]) > LIP_SAME_MM[0] or abs(f["z_mm"] - k["z_mm"]) > LIP_SAME_MM[1]
               for k in kept):
            kept.append(f)
    return sorted(kept, key=lambda f: f["near_mm"])


def _filled(x):
    """True when points across a cell (their x) leave no wide gap: an unbroken front."""
    bins = np.unique(np.floor(x / LIP_GAP_MM))
    return len(bins) * LIP_GAP_MM >= LIP_FILLED * (x.max() - x.min() + LIP_GAP_MM)


def _lip(q):
    """The lip whose front's points are `q`: its top, front, direction and ends."""
    if len(q) < LIP_CELL_POINTS:
        return None
    if len(q) > 3:                               # the lip's own line, level: its direction across the view
        k = np.polyfit(q[:, 0], q[:, 1], 1)[0]
        side = np.array([1.0, k]) / np.hypot(1.0, k)
    else:
        side = np.array([1.0, 0.0])
    d = np.array([-side[1], side[0]])
    proj = q[:, :2] @ d
    across = q[:, :2] @ side
    lo, hi = np.percentile(across, EDGE_PCT)
    return {"kind": "lip", "z_mm": round(float(np.percentile(q[:, 2], EDGE_PCT[1])), 1),
            "near_mm": round(float(np.median(proj)), 1), "dir": [float(d[0]), float(d[1])],
            "side_mm": [round(float(lo), 1), round(float(hi), 1)], "points": int(len(q))}


def wall_behind(p, lip):
    """How far along the lip's "dir" things on the shelf may be: just before the wall behind them, between
    SHELF_MIN_DEPTH_MM and SHELF_MAX_DEPTH_MM behind the lip's front."""
    d = np.array(lip["dir"])
    a = p[:, :2] @ d
    m = (p[:, 2] > lip["z_mm"] + ABOVE_MIN_MM) & (p[:, 2] < lip["z_mm"] + ABOVE_MAX_MM)
    m &= (a > lip["near_mm"]) & (a < lip["near_mm"] + SHELF_MAX_DEPTH_MM)
    m &= _beside_ok(p, lip)
    if m.sum() < LIP_CELL_POINTS:
        return lip["near_mm"] + SHELF_MAX_DEPTH_MM
    counts, edges = np.histogram(a[m], bins=np.arange(lip["near_mm"], lip["near_mm"] + SHELF_MAX_DEPTH_MM + WALL_BIN_MM,
                                                      WALL_BIN_MM))
    wall = float(edges[int(np.argmax(counts))]) - BACK_MARGIN_MM
    return round(max(lip["near_mm"] + SHELF_MIN_DEPTH_MM, wall), 1)


def _beside_ok(p, sup):
    if not sup.get("side_mm"):
        return np.ones(len(p), bool)
    d = np.array(sup["dir"])
    across = p[:, :2] @ np.array([d[1], -d[0]])
    return (across > sup["side_mm"][0] - SIDE_MARGIN_MM) & (across < sup["side_mm"][1] + SIDE_MARGIN_MM)


def support(pts, prior=None):
    """The line the things stand above, as board() gives it: the taught kind (`prior`: the shelf as taught, a lip found
    again near it, else the taught one as it was), or without one the lip with the most points, else the board.
    None when neither is in view."""
    flat = pts.reshape(-1, 3)
    if prior is not None and prior.get("kind") == "lip":
        # by its height only: the base stands elsewhere at every look (it steps closer to reach a product)
        # nothing standing behind it needed (a frame where a can gave no depth, the last product left): another
        # lip is never taken instead (12-22: the snacks' lip below was, and the hand camera looked there)
        near = [f for f in lips(flat) if abs(f["z_mm"] - prior["z_mm"]) <= LIP_MATCH_MM[1]]
        lip = best_lip(pts, sorted(near, key=lambda f: abs(f["z_mm"] - prior["z_mm"])), min_things=0, highest=False)
        if lip is None:
            return None
    elif prior is not None:
        return prior
    else:
        lip = best_lip(pts, lips(flat))
        if lip is None:
            return board(pts, level_mask(pts))
    return _with_wall(_whole(lip, flat[~np.isnan(flat[:, 2])]), flat)


def _whole(lip, p):
    """`lip` along its whole length: from the piece found it goes on both ways along its own line while the front has
    points there. Seen a little askew the front falls into two depth cells and only one was kept: 28 cm of 40, and
    the soymilk behind the rest was not on the shelf any more (12-29)."""
    for _ in range(2):                                    # the second time along the line of the longer piece
        d = np.array(lip["dir"])
        across = p[:, :2] @ np.array([d[1], -d[0]])
        m = (np.abs(p[:, :2] @ d - lip["near_mm"]) < LIP_FRONT_MM) & (p[:, 2] < lip["z_mm"] + LIP_FRONT_MM) & \
            (p[:, 2] > lip["z_mm"] - LIP_FRONT_DOWN_MM)
        cell = np.floor(across / LIP_GAP_MM).astype(int)
        n = collections.Counter(cell[m].tolist())
        lo, hi = (int(np.floor(v / LIP_GAP_MM)) for v in lip["side_mm"])
        while n[lo - 1] >= LIP_GAP_POINTS:
            lo -= 1
        while n[hi + 1] >= LIP_GAP_POINTS:
            hi += 1
        got = _lip(p[m & (cell >= lo) & (cell <= hi)])
        if got is None or got["side_mm"][1] - got["side_mm"][0] <= lip["side_mm"][1] - lip["side_mm"][0]:
            break
        lip = {**got, "z_mm": lip["z_mm"]}
    return lip


def _with_wall(lip, flat):
    lip = {k: lip[k] for k in ("kind", "z_mm", "near_mm", "dir", "side_mm")}
    lip["far_mm"] = wall_behind(flat[~np.isnan(flat[:, 2])], lip)
    return lip


def best_lip(pts, found, min_things=LIP_MIN_THINGS, highest=True):
    """Of the lips seen, the shelf's: the highest in reach with LIP_MIN_THINGS product sized things standing behind it
    (a bed's edge, a picture frame or the wall's top give one at most; the shop's products stand on the top shelf, snacks below them; owner 12-22).
    None when no lip in reach has any."""
    flat = pts.reshape(-1, 3)
    for f in (sorted(found, key=lambda f: -f["z_mm"]) if highest else found):   # else in the order given
        if f["near_mm"] > LIP_REACH_MM or not LIP_Z_MM[0] <= f["z_mm"] <= LIP_Z_MM[1]:
            continue
        w = _with_wall(f, flat)
        if w["far_mm"] - w["near_mm"] >= SHELF_DEEP_MM and (min_things <= 0 or len(_standing(pts, w)) >= min_things):
            return f
    return None


# ---------- things above the support ----------
def things(color, depth, intr, T, shelf=None, prior=None):
    """What stands on the shelf in one frame: [{centre_mm, front_mm, width_mm, height_mm (visible, above the support),
    top_mm, grasp_mm (with a lip), round, hist, colour, box}] left to right in the picture. `shelf`: the support of an
    earlier frame (kept), else found here near `prior` (the taught shelf). Returns (things, support)."""
    pts, pix = cloud(depth, intr, T)
    b = shelf or support(pts, prior)
    if b is None:
        return [], None
    out = []
    for t, px in _standing(pts, b, pix, T[:3, 3]):
        if b["kind"] == "lip":
            t["grasp_mm"] = t["centre_mm"] + [round(b["z_mm"] + GRASP_ABOVE_LIP_MM, 1)]
        t.update(colour_of(color, px))
        out.append(t)
    out.sort(key=lambda t: t["box"][0])
    return out, b


def edges(pts):
    """True on the grid where the distance from the arm changes more than EDGE_JUMP_MM to a neighbour (NaN: an edge)."""
    r = np.linalg.norm(pts, axis=-1)
    r = np.where(np.isnan(r), np.inf, r)
    jump = np.zeros(r.shape, bool)
    for dv, du in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = r[max(dv, 0):r.shape[0], max(du, 0):r.shape[1] + min(du, 0)]
        c = r[:r.shape[0] - dv, max(-du, 0):r.shape[1] - max(du, 0)]
        with np.errstate(invalid="ignore"):
            j = ~(np.abs(a - c) <= EDGE_JUMP_MM)
        jump[max(dv, 0):, max(du, 0):r.shape[1] + min(du, 0)] |= j
        jump[:r.shape[0] - dv, max(-du, 0):r.shape[1] - max(du, 0)] |= j
    return jump


def _standing(pts, b, pix=None, cam=None):
    """The product sized things above the support `b`: [(measure(), their pixels)]."""
    if cam is None:
        cam = np.array([0.0, 0.0, 0.0])
    if pix is None:
        pix = np.zeros(pts.shape[:2] + (2,), int)
    d = np.array(b["dir"])
    ok = ~np.isnan(pts[..., 2])
    above = pts[..., 2] - b["z_mm"]
    lip = b["kind"] == "lip"
    keep = ok & (above > ABOVE_MIN_MM) & (above < (LIP_ABOVE_MAX_MM if lip else ABOVE_MAX_MM))
    along = pts[..., :2] @ d
    keep &= along < b["far_mm"]
    if b.get("near_mm") is not None:
        keep &= along > b["near_mm"]
    keep &= _beside_ok(pts.reshape(-1, 3), b).reshape(keep.shape)
    if lip:
        keep &= ~edges(pts)
    p, px = pts[keep], pix[keep]
    least = LIP_MIN_POINTS if lip else MIN_POINTS
    if len(p) < least:
        return []
    cells = np.floor(p[:, :2] / CELL_MM).astype(int)
    c0 = cells.min(axis=0)
    cells -= c0
    grid = np.zeros(cells.max(axis=0) + 1, np.uint8)
    grid[cells[:, 0], cells[:, 1]] = 255
    k = 2 * (LIP_CLOSE_CELLS if lip else CLOSE_CELLS) + 1
    grid = cv2.morphologyEx(grid, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    n, labels = cv2.connectedComponents(grid)
    lab = labels[cells[:, 0], cells[:, 1]]
    out = []
    for i in range(1, n):
        m = lab == i
        if m.sum() < least:
            continue
        for m in _apart(p, m, along[keep], cam, b["z_mm"], least) if lip else [m]:
            t = measure(p[m], cam, b["z_mm"])
            if t is not None and not (lip and (t["height_mm"] > LIP_ABOVE_MAX_MM - POST_MM
                                               or t["width_mm"] < LIP_MIN_WIDTH_MM)):
                out.append((t, px[m]))
    return out


TWO_WIDE_MM = 75.0           # a thing wider than a product (50 taped, up to 60 read) may be one before another ...
FRONT_DEEP_MM = 40.0         # ... whose points this near its front are the one in front


def _apart(p, m, along, cam, board_z, least):
    """The points `m` of one thing as [the one in front, what stands behind it] when it is too wide for one product and its
    front alone is as wide as one (12-30: the soymilk before a white box read as one 92 mm wide thing, and was not found)."""
    t = measure(p[m], cam, board_z)
    if t is not None and t["width_mm"] < TWO_WIDE_MM:
        return [m]
    front = m & (along < np.percentile(along[m], 3) + FRONT_DEEP_MM)
    back = m & ~front
    if front.sum() < least or back.sum() < least:
        return [m]
    f = measure(p[front], cam, board_z)
    if f is None or not LIP_MIN_WIDTH_MM <= f["width_mm"] < TWO_WIDE_MM:
        return [m]
    return [front, back]


def measure(p, cam, board_z):
    """Size, shape and place of one thing's points (N, 3); None when it is not product sized."""
    c = p.mean(axis=0)
    view = c[:2] - cam[:2]
    view = view / np.linalg.norm(view)
    side = np.array([-view[1], view[0]])
    top = float(np.percentile(p[:, 2], EDGE_PCT[1]))
    height = top - board_z
    band = p[(p[:, 2] > board_z + MID_BAND[0] * height) & (p[:, 2] < board_z + MID_BAND[1] * height)]
    if len(band) < LIP_MIN_POINTS // 3:
        band = p
    u = (band[:, :2] - c[:2]) @ side
    s = (band[:, :2] - c[:2]) @ view
    lo, hi = np.percentile(u, EDGE_PCT)
    if hi - lo < LIP_MIN_WIDTH_MM and len(band) < len(p):   # glass halfway up gives a few points only: then the width of
        u, s = (p[:, :2] - c[:2]) @ side, (p[:, :2] - c[:2]) @ view   # all of it (a bottle's label; a post stays thin)
        lo, hi = np.percentile(u, EDGE_PCT)
    width = float(hi - lo)
    if not MIN_WIDTH_MM <= width <= MAX_WIDTH_MM:
        return None
    sag = front_sag(u - (lo + hi) / 2, s, width)
    rnd = sag > max(ROUND_SAG_MM, ROUND_SAG_SHARE * width)
    mid = (lo + hi) / 2
    front = c[:2] + mid * side + float(np.percentile(s, 5)) * view
    centre = front + (width / 2 if rnd else 0.0) * view   # a round front is pushed back by its radius; a flat one is
    return {"centre_mm": [round(float(v), 1) for v in centre],   # where the hand meets it (its depth is not seen)
            "front_mm": [round(float(v), 1) for v in front],
            "width_mm": round(width, 1), "height_mm": round(height, 1), "top_mm": round(top, 1),
            "round": bool(rnd), "sag_mm": round(sag, 1), "points": int(len(p))}


def front_sag(u, s, width):
    """How far a front bends back at its edges: a parabola s = a + b u + c u^2 fitted to its points (u across, s along
    the view), c (width / 2)^2. ~0 for a flat front, about the radius for a round one."""
    if len(u) < 6:
        return 0.0
    c = np.polyfit(u, s, 2)[0]
    return float(c * (width / 2) ** 2)


def colour_of(color, px):
    """{"hist", "colour", "box"} of a thing's pixels (N, 2) in the colour picture."""
    h, w = color.shape[:2]
    u = np.clip(px[:, 0], 0, w - 1)
    v = np.clip(px[:, 1], 0, h - 1)
    bgr = color[v, u]
    return {"hist": hist_of(bgr), "colour": objects.colour_name(bgr),
            "box": [int(u.min()), int(v.min()), int(u.max()), int(v.max())]}


def hist_of(bgr):
    """Normalised hue x saturation x brightness histogram (flat list) of (N, 3) BGR pixels, dark ones left out."""
    hsv = cv2.cvtColor(bgr.reshape(-1, 1, 3).astype(np.uint8), cv2.COLOR_BGR2HSV).reshape(-1, 3)
    hsv = hsv[hsv[:, 2] >= DARK_V].astype(np.int32)
    hist = np.zeros((HUE_BINS, SAT_BINS, VAL_BINS), np.float32)
    if len(hsv):
        v = (hsv[:, 2] - DARK_V) * VAL_BINS // (256 - DARK_V)
        np.add.at(hist, (np.minimum(hsv[:, 0] * HUE_BINS // 180, HUE_BINS - 1),
                         np.minimum(hsv[:, 1] * SAT_BINS // 256, SAT_BINS - 1), np.minimum(v, VAL_BINS - 1)), 1.0)
        hist /= hist.sum()
    return [round(float(x), 5) for x in hist.ravel()]


def colour_distance(a, b):
    """Bhattacharyya distance of two histograms: 0 the same colours, 1 nothing in common."""
    return float(cv2.compareHist(np.array(a, np.float32), np.array(b, np.float32), cv2.HISTCMP_BHATTACHARYYA))


# ---------- several frames ----------
def steady(per_frame):
    """Things of several frames grouped by place: the ones seen in MIN_SEEN frames, with median sizes and places, the
    histogram of the frame nearest those, "seen" and "spread" (mm, the furthest from the median centre)."""
    groups = []
    for frame in per_frame:
        for t in frame:
            g = next((g for g in groups if np.hypot(*np.subtract(t["centre_mm"], g[0]["centre_mm"])) < SAME_MM), None)
            (g.append(t) if g else groups.append([t]))
    out = []
    for g in groups:
        if len(g) < MIN_SEEN:
            continue
        centre = np.median([t["centre_mm"] for t in g], axis=0)
        best = min(g, key=lambda t: np.hypot(*np.subtract(t["centre_mm"], centre)))
        out.append({**best,
                    "centre_mm": [round(float(v), 1) for v in centre],
                    "width_mm": round(float(np.median([t["width_mm"] for t in g])), 1),
                    "height_mm": round(float(np.median([t["height_mm"] for t in g])), 1),
                    "top_mm": round(float(np.median([t["top_mm"] for t in g])), 1),
                    **({"grasp_mm": [round(float(v), 1) for v in np.median([t["grasp_mm"] for t in g], axis=0)]}
                       if all("grasp_mm" in t for t in g) else {}),
                    "round": sum(t["round"] for t in g) * 2 > len(g),
                    "seen": len(g),
                    "spread": round(max(float(np.hypot(*np.subtract(t["centre_mm"], centre))) for t in g), 1)})
    out.sort(key=lambda t: t["box"][0])
    return out


FUSE_LEAST = 2               # a pixel of the joined depth needs a depth in this many of the frames


def joined(depths):
    """The depth frames of one look as one (each pixel's median): brown glass and dark print give depth in some frames
    only. The camera and the shelf stand still during a look."""
    a = np.array(depths, np.float32)
    a[a == 0] = np.nan
    some = (~np.isnan(a)).sum(axis=0) >= FUSE_LEAST
    out = np.zeros(a.shape[1:], np.uint16)
    out[some] = np.nanmedian(a[:, some], axis=0).astype(np.uint16)
    return out


on_lip = None                # called with every shelf lip capture() finds (the API: shop_pick.remember_lip)


def capture(frames=FRAMES, after=0.0, prior=None):
    """The things on the shelf over `frames` depth frames written after `after` (time.time(), e.g. when a lift move
    ended), the support line (near `prior`, the taught shelf) and the last colour picture. ProductError when the
    camera is not live or there is no shelf in view."""
    camview.want(CAMERA)
    intr, T = camview.intrinsics(CAMERA), objects.base_from_camera()
    if intr is None or T is None:
        raise ProductError("The torso camera is not calibrated.")
    per_frame, depths, shelf, color, last = [], [], None, None, after
    for _ in range(max(frames, FRAMES) * 3):         # as long for a few frames: one comes every 0.57-0.66 s, and 4 in 3 s
                                                     # was too little (12-30: an order ended with the soymilk in the hand)
        depth = camview.depth(CAMERA)
        mtime = camview.depth_path(CAMERA).stat().st_mtime if depth is not None else 0.0
        if depth is not None and mtime > last:
            last = mtime
            color = cv2.imread(str(camview.raw_path(CAMERA)))
            if color is not None and color.shape[:2] == depth.shape:
                found, shelf = things(color, depth, intr, T, shelf, prior)
                per_frame.append(found)
                depths.append(depth.copy())
                if len(per_frame) == frames:
                    break
        time.sleep(FRAME_GAP_S / 2)
    if len(per_frame) < MIN_SEEN:
        raise ProductError("My camera isn't working right now.")
    if shelf is None:
        raise ProductError("I can't see the shelf.")
    out = steady(per_frame)
    more = things(color, joined(depths), intr, T, shelf, prior)[0]   # what too few single frames made out
    out = together([{**t, "seen": len(depths), "spread": 0.0} for t in more], out)
    out.sort(key=lambda t: t["box"][0])
    if on_lip is not None and shelf.get("kind") == "lip":
        on_lip(shelf)
    return out, shelf, color


def lip_now(prior, frames=3):
    """The shelf's lip in the newest depth picture (at most `frames` of them), on_lip told as capture does; None when it is
    not in view. Only where the lip is, not the things on it: under a second."""
    camview.want(CAMERA)
    intr, T = camview.intrinsics(CAMERA), objects.base_from_camera()
    if intr is None or T is None:
        raise ProductError("The torso camera is not calibrated.")
    last, end = 0.0, time.time() + LIP_NOW_S
    while frames and time.time() < end:
        depth = camview.depth(CAMERA)
        mtime = camview.depth_path(CAMERA).stat().st_mtime if depth is not None else 0.0
        if depth is None or mtime <= last or time.time() - mtime > 1.0:
            time.sleep(0.05)
            continue
        last, frames = mtime, frames - 1
        lip = support(cloud(depth, intr, T)[0], prior)
        if lip is not None and lip.get("kind") == "lip":
            if on_lip is not None:
                on_lip(lip)
            return lip
    return None


LIP_NOW_S = 1.5              # s lip_now looks at most


# ---------- the hand camera ----------
HAND_POSE = "shop_look"      # the app pose (motion.saved_poses) the hand camera looks at the products from (owner)
HAND_AT_DEG = 2.0            # the arm is at HAND_POSE when every joint is this near it
HAND_FOCUS = "table"         # the products are ~30 cm away (wrist_cam.FOCUS: sharp from ~20 cm)
FRONT_BEHIND_LIP_MM = 25.0   # the products' fronts stand about this far behind the lip's front (12-22: 20-65)
HAND_BG_SAT = 45             # the white wall and lip: saturation below this ...
HAND_BG_VAL = 110            # ... and brightness above this; everything else above the lip is a thing
HAND_OPEN_PX = 5             # specks this small are dropped, gaps this small closed
HAND_MIN_AREA_PX = 1200      # a thing covers at least this many pixels (a can 30 cm away: ~25 000)
HAND_TOP_PX = 4              # a thin thing touching the top of the looked-at region goes on higher: a post
HAND_POST_MM = 80.0          # ... narrower than this (posts 24-38 mm, the tilted view of a frame post 55; products don't reach that high)
HAND_LIP_PX = 35             # a thing's lowest pixel this near the lip's line in the hand picture: it stands on the tray
HAND_BEHIND_FINGER = 0.3     # ... or a finger right under this share of its columns: it stands behind the finger
HAND_GAP_PX = 12             # ... or this near side by side (products stand >= 50 px apart in it)
HAND_SAME_COLUMN = 0.5       # pieces sharing this much of the narrower one's columns are one thing
HAND_PICTURE = ROOT / "logs" / "shop_hand.jpg"
HAND_COLOUR_MAX = 0.65       # colour distance a hand thing may have to its product (a white carton shows only its
                             # print, a different part each time: 0.55; other products 0.66-0.94)
PARTIAL_DEPTH = 0.55         # torso depth of a thing under this share of the hand camera's height is only part of it
                             # (a brown bottle's label: 0.3): not kept at teach; the tilted hand camera sees a can 0.7 (12-22)
PAIR_PX = 60                 # a torso thing projects this near a hand thing's columns (the hand camera is ~3.5 deg
                             # off, 12-22; products stand ~150 px apart)
PAIR_UP_MM = 30.0            # ... projected at this height above the lip (or half its height)


HAND_FIX_FILE = ROOT / "data" / "shop_hand_fix.json"   # the hand camera tilted on its mount for the shop (owner 12-22:
                             # raised for the kiosk; data/wrist_cam_calib.json stays as it is for the rose work)
FIX_SEARCH_PX = 300          # a torso product's projection looks this far for its blob in the hand picture (first try)
FIX_NEAR_PX = 60             # and this far once the first correction is in
FIX_MIN_AREA_PX = 1500


def _fix_rotation(fix):
    """Rotation in the camera frame (x right, y down, z ahead) of a fix {pitch_deg (+ = looks further up), yaw_deg
    (+ = looks further right), roll_deg}."""
    p, y, r = (math.radians(fix.get(k, 0.0)) for k in ("pitch_deg", "yaw_deg", "roll_deg"))
    rx = np.array([[1, 0, 0], [0, math.cos(-p), -math.sin(-p)], [0, math.sin(-p), math.cos(-p)]])
    ry = np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])
    rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return rx @ ry @ rz


def hand_fix():
    """The saved shop tilt of the hand camera ({} when none)."""
    try:
        return json.loads(HAND_FIX_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def hand_calib(fix=None):
    """The wrist camera's calibration with the shop's tilt (hand_fix) put on: every hand camera picture of the shop
    is read with it."""
    from dataclasses import replace
    from vision import wrist_cam
    c = wrist_cam.load_calib()
    fix = hand_fix() if fix is None else fix
    if not fix:
        return c
    T = np.array(c.T_flange_cam, float).copy()
    T[:3, :3] = T[:3, :3] @ _fix_rotation(fix)
    return replace(c, T_flange_cam=T)


def _blobs(img):
    """Centres (u, v) of the coloured, not white and not finger, blobs of a hand picture."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    fg = ~((hsv[..., 1] < HAND_BG_SAT) & (hsv[..., 2] > HAND_BG_VAL)) & ~finger_mask(img)
    k = np.ones((HAND_OPEN_PX, HAND_OPEN_PX), np.uint8)
    fg = cv2.morphologyEx(cv2.morphologyEx(fg.astype(np.uint8) * 255, cv2.MORPH_OPEN, k), cv2.MORPH_CLOSE, k)
    n, _, stats, cents = cv2.connectedComponentsWithStats(fg)
    return np.array([cents[i] for i in range(1, n) if stats[i][4] >= FIX_MIN_AREA_PX]).reshape(-1, 2)


def _targets(sup, torso):
    """The torso camera's products as points: the middle of what shows above the lip, on their fronts."""
    return [[*t["front_mm"], sup["z_mm"] + t["height_mm"] / 2] for t in torso]


def _residual(fix, pts, blobs, flange, reach):
    from vision import wrist_cam
    uv = wrist_cam.table_to_pixel(pts, flange, hand_calib(fix))
    out = []
    for p in uv:
        if not np.isfinite(p).all() or not len(blobs):
            continue
        d = np.hypot(*(blobs - p).T)
        if d.min() <= reach:
            out.append(blobs[d.argmin()] - p)
    return np.array(out).reshape(-1, 2)


def measure_fix(img, flange, sup, torso, start=None):
    """The tilt of the hand camera (pitch, yaw, roll deg) that puts the torso camera's products (`torso`, depth:
    their true places) onto their blobs in the hand picture `img` taken at `flange`. ProductError with fewer than 2
    matched. Returns (fix, matched, mean px left)."""
    blobs, pts = _blobs(img), _targets(sup, torso)
    fix = dict(start or {"pitch_deg": 0.0, "yaw_deg": 0.0, "roll_deg": 0.0})
    cost = lambda f, reach: (lambda r: (len(r), float(np.mean(np.hypot(*r.T))) if len(r) else 1e9))(
        _residual(f, pts, blobs, flange, reach))
    for reach, steps in ((FIX_SEARCH_PX, (4.0, 2.0, 1.0)), (FIX_NEAR_PX, (1.0, 0.5, 0.25, 0.1))):
        for step in steps:                               # coordinate search: more matched first, then nearer
            better = True
            while better:
                better = False
                for k in ("pitch_deg", "yaw_deg", "roll_deg"):
                    for sgn in (1, -1):
                        f = dict(fix, **{k: fix[k] + sgn * step})
                        n0, e0 = cost(fix, reach)
                        n1, e1 = cost(f, reach)
                        if (n1, -e1) > (n0, -e0) and abs(f[k]) <= 30:
                            fix, better = f, True
    n, err = cost(fix, FIX_NEAR_PX)
    if n < 2:
        raise ProductError("I can't match the products of both cameras to measure the hand camera's tilt.")
    return {k: round(v, 2) for k, v in fix.items()}, n, round(err, 1)


def hand_region(sup, flange, calib, size):
    """The products' front plane above the lip in the hand picture: (mask, plane (point, normal), side vector)."""
    from vision import wrist_cam
    d = np.array(sup["dir"])
    side = np.array([d[1], -d[0]])
    front = sup["near_mm"] + FRONT_BEHIND_LIP_MM
    s0, s1 = sup.get("side_mm") or (-400.0, 400.0)
    z0, z1 = sup["z_mm"], sup["z_mm"] + LIP_ABOVE_MAX_MM
    corners = np.array([[*(d * front + side * a), z] for a, z in ((s0, z0), (s1, z0), (s1, z1), (s0, z1))])
    uv = wrist_cam.table_to_pixel(corners, flange, calib)
    mask = np.zeros(size[::-1], np.uint8)
    if np.isfinite(uv).all():
        cv2.fillPoly(mask, [np.round(uv).astype(np.int32)], 255)
    plane = (np.array([*(d * front), 0.0]), np.array([d[0], d[1], 0.0]))
    return mask > 0, plane, side


FINGER_GREY_SAT = 40          # the shop fingers in the hand picture: grey (saturation below this, any hue) or
FINGER_SAT = 110              # bluish grey (below this, hue FINGER_HUE; the brown bottle is hue 11, saturation 106-112,
FINGER_HUE = (80, 115)        # the teal box behind them 150+), and dark (value below FINGER_VAL), in pieces touching
FINGER_VAL = 115              # the picture's bottom edge (they come in from below)
FINGER_BRIDGE_PX = 15         # a lighter edge line between a fingertip's top face and its side is bridged
FINGER_AREA_PX = 15000       # an open finger in the hand picture covers at least this (32 000 and more, 12-30)
FINGER_GROW_PX = 9            # and this much around them (their edges are lighter)


def finger_mask(img):
    """The gripper's fingers in the hand picture (owner 12-22: the long shop fingers reach into it and the left tip
    covered the soymilk, split in two). Live from each picture: the gripper's opening may differ."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    grey = (sat < FINGER_GREY_SAT) | ((sat < FINGER_SAT) & (hue >= FINGER_HUE[0]) & (hue <= FINGER_HUE[1]))
    dark = (grey & (val < FINGER_VAL)).astype(np.uint8)
    dark = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, np.ones((FINGER_BRIDGE_PX, FINGER_BRIDGE_PX), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    h = img.shape[0]
    keep = [i for i in range(1, n) if stats[i][4] > 2000 and (stats[i][1] + stats[i][3] >= h - 2 or
            stats[i][4] > FINGER_AREA_PX and stats[i][1] < 0.65 * h and stats[i][1] + stats[i][3] >= 0.9 * h)]   # light on the
    # gripper's metal at the very bottom cut the left finger off from the edge: no finger, no can found (12-30)
    mask = np.isin(labels, keep).astype(np.uint8)
    k = np.ones((FINGER_GROW_PX, FINGER_GROW_PX), np.uint8)
    return cv2.dilate(cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k), k).astype(bool)


def hand_things(img, flange, sup, calib=None):
    """What stands above the lip `sup` (the torso camera's) in the hand picture `img` taken at flange pose `flange`:
    [{front_mm, centre_mm, width_mm, height_mm, top_mm, grasp_mm, hist, colour, box}] left to right along the shelf.
    Positions are where the lines of sight meet the products' front plane."""
    from vision import wrist_cam
    calib = calib or hand_calib()
    h, w = img.shape[:2]
    region, plane, side = hand_region(sup, flange, calib, (w, h))
    if not region.any():
        return []
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    fingers = finger_mask(img)
    fg = ~((hsv[..., 1] < HAND_BG_SAT) & (hsv[..., 2] > HAND_BG_VAL)) & region & ~fingers
    k = np.ones((HAND_OPEN_PX, HAND_OPEN_PX), np.uint8)
    fg = cv2.morphologyEx(cv2.morphologyEx(fg.astype(np.uint8) * 255, cv2.MORPH_OPEN, k), cv2.MORPH_CLOSE, k)
    rows = np.flatnonzero(region.any(axis=1))
    top_of = {u: int(np.flatnonzero(region[:, u])[0]) for u in np.flatnonzero(region.any(axis=0))}
    n, labels, stats, _ = cv2.connectedComponentsWithStats(fg)
    posts = {i for i in range(1, n) if _post(labels == i, top_of, flange, plane, side, calib)}
    bottom_of = {u: int(np.flatnonzero(region[:, u])[-1]) for u in top_of}   # the lip in the picture

    def reaches(i):                                      # down to the lip: standing on the tray (a post or the room
        x, bw = stats[i][0], stats[i][2]                 # behind, seen above the tray, ends higher up)
        b = [bottom_of[u] for u in range(x, x + bw) if u in bottom_of]
        low = stats[i][1] + stats[i][3]
        if bool(b) and low >= float(np.median(b)) - HAND_LIP_PX:
            return True
        below = fingers[low:low + HAND_LIP_PX, x:x + bw]   # its lower part behind a finger (12-23: the soymilk
        return bool(below.any(axis=0).mean() > HAND_BEHIND_FINGER) # behind the left one, dropped)
    groups = []                                          # pieces one above the other are one thing (a white carton
    for i in sorted(set(range(1, n)) - posts, key=lambda i: stats[i][0]):   # shows as its print: logo, circle, text)
        x, bw = stats[i][0], stats[i][2]
        g = next((g for g in groups if min(x + bw, g[1]) - max(x, g[0]) > HAND_SAME_COLUMN * min(bw, g[1] - g[0])
                  or (x - g[1] <= HAND_GAP_PX and reaches(i) and g[3])), None)   # or side by side (overlapping or
        if g is None:                                    # touching), both standing on the tray (a carton's print;
            groups.append([x, x + bw, [i], reaches(i)])  # not a post beside a product, 12-22)
        else:
            g[0], g[1] = min(g[0], x), max(g[1], x + bw)
            g[2].append(i)
            g[3] = g[3] or reaches(i)
    out = []
    for x0, x1, ids, down in groups:
        if sum(stats[i][4] for i in ids) < HAND_MIN_AREA_PX or not len(rows) or not down:
            continue
        vs, us = np.nonzero(np.isin(labels, ids))
        touches = any(v - top_of.get(u, -99) <= HAND_TOP_PX for u, v in zip(us[::7], vs[::7]))
        low = vs > np.percentile(vs, 50)                 # width on its lower half (a bottle's neck is narrower)
        ul, ur = np.percentile(us[low], [2, 98])
        vb = float(np.percentile(vs, 98))
        pts = wrist_cam.pixel_to_table([[ul, vb], [ur, vb], [(ul + ur) / 2, float(vs.min())],
                                        [(ul + ur) / 2, vb]], flange, plane, calib)
        if not np.isfinite(pts).all():
            continue
        width = float(abs((pts[1, :2] - pts[0, :2]) @ side))
        if not MIN_WIDTH_MM <= width <= MAX_WIDTH_MM or (touches and width < HAND_POST_MM):
            continue                                     # touching the top and thin: a post going on up
        front = (pts[0, :2] + pts[1, :2]) / 2
        t = {"front_mm": [round(float(v), 1) for v in front], "centre_mm": [round(float(v), 1) for v in front],
             "width_mm": round(width, 1), "height_mm": round(float(pts[2, 2] - sup["z_mm"]), 1),
             "top_mm": round(float(pts[2, 2]), 1),
             "grasp_mm": [round(float(front[0]), 1), round(float(front[1]), 1),
                          round(sup["z_mm"] + GRASP_ABOVE_LIP_MM, 1)],
             "along_mm": round(float(front @ side), 1)}
        t.update(colour_of(img, np.stack([us, vs], axis=1)))
        out.append(t)
    out.sort(key=lambda t: t["along_mm"])
    return out


def _post(mask, top_of, flange, plane, side, calib):
    """True for a piece of the hand picture touching the top of the looked-at region and thinner than HAND_POST_MM:
    a shelf post going on up (dropped before pieces are joined, else it joins the product beside it)."""
    from vision import wrist_cam
    vs, us = np.nonzero(mask)
    if not len(vs) or not any(v - top_of.get(u, -99) <= HAND_TOP_PX for u, v in zip(us[::7], vs[::7])):
        return False
    v = float(np.median(vs))
    ul, ur = np.percentile(us, [2, 98])
    pts = wrist_cam.pixel_to_table([[ul, v], [ur, v]], flange, plane, calib)
    return bool(np.isfinite(pts).all()) and abs((pts[1, :2] - pts[0, :2]) @ side) < HAND_POST_MM


def hand_ready():
    """True when the arm stands at HAND_POSE and the hand camera is calibrated (a read; nothing moves)."""
    try:
        from robot import motion
        from vision import wrist_cam
        target = motion.saved_poses().get(HAND_POSE)
        wrist_cam.load_calib()
        return target is not None and max(abs(a - b) for a, b in zip(motion.joints(), target)) <= HAND_AT_DEG
    except Exception:
        return False


def hand_look(sup, torso=(), frames=3):
    """The things above `sup` in the hand camera, at the arm's flange pose now, each paired with the torso camera's
    thing in the same place (`torso`; "torso": None without one): (things, picture). The camera is opened here and
    closed again (one program at a time has it)."""
    from robot import motion
    from vision import wrist_cam
    flange = list(motion.tcp())
    with wrist_cam.WristCam(HAND_FOCUS) as cam:
        img = None
        for _ in range(frames):                          # the newest after the lens settled
            img = cam.read()
    return pair(hand_things(img, flange, sup), torso, flange, sup), img


def pair(hand, torso, flange, sup, calib=None):
    """`hand` with each thing's "torso": the torso camera's thing (depth: its true place, size and shape, wherever it
    stands between the lip and the wall) whose front projects into the hand thing's columns (with PAIR_PX for the
    hand camera's calibration), nearest first; None for a hand thing the torso camera did not see (a brown bottle)."""
    from vision import wrist_cam
    hand = [dict(t, torso=None) for t in hand]
    if not torso or not hand:
        return hand
    calib = calib or hand_calib()
    pts = [[*t["front_mm"], sup["z_mm"] + min(PAIR_UP_MM, t["height_mm"] / 2)] for t in torso]
    us = wrist_cam.table_to_pixel(pts, flange, calib)[:, 0]
    options = []
    for i, h in enumerate(hand):
        x0, _, x1, _ = h["box"]
        for j, u in enumerate(us):
            if np.isfinite(u) and x0 - PAIR_PX <= u <= x1 + PAIR_PX:
                options.append((abs(u - (x0 + x1) / 2), i, j))
    used_h, used_t = set(), set()
    for _, i, j in sorted(options):
        if i not in used_h and j not in used_t:
            hand[i]["torso"] = {k: v for k, v in torso[j].items() if k != "box"}   # hist kept: taught too
            used_h.add(i)
            used_t.add(j)
    return hand


def _size_off(seen, ref):
    """The larger share by which width or height of `seen` differ from `ref`."""
    return max(abs(seen["width_mm"] - ref["width_mm"]) / ref["width_mm"],
               abs(seen["height_mm"] - ref["height_mm"]) / max(ref["height_mm"], 1.0))


def _depth_fits(depth, product):
    """True when the torso camera's depth of a thing has the product's taught size: else it is only part of it or
    run together with something beside it, and the hand camera's look counts instead."""
    return product.get("width_mm") is not None and _size_off(depth, product) <= SIZE_TOL


def hand_cost(thing, product):
    """How unlike `product` (taught) a hand camera thing is: its colour against the taught hand look; its size and
    shape from the torso camera's depth when both have it (true wherever it stands: the hand camera sees a product
    further in smaller), else from the hand camera; where it stands counts little (products are moved)."""
    colour = colour_distance(thing["hist"], product["hand"]["hist"])
    t = thing.get("torso")
    if t is not None and t["height_mm"] < PARTIAL_DEPTH * thing["height_mm"]:
        t = None                                         # only part of it has depth (a brown bottle's label)
    if t is not None and _depth_fits(t, product):
        ref, seen, shape = product, t, SHAPE_COST if t["round"] != product["round"] else 0.0
    else:                                                # no depth, or depth of it run together with something
        ref, seen, shape = product["hand"], thing, 0.0   # beside it (12-23: the soymilk 85 mm wide, a post with it)
    size = _size_off(seen, ref)
    place = float(abs(thing["along_mm"] - product["hand"].get("along_mm", thing["along_mm"]))) / PLACE_MM
    return (colour + SIZE_WEIGHT * size + shape + PLACE_WEIGHT * place,
            colour <= HAND_COLOUR_MAX and size <= SIZE_TOL)


def placed(hit, product):
    """`hit` (a hand thing) with its centre behind its front by the product's radius when it is round (taught from
    the torso camera's depth, else as the owner said: two of the three are round)."""
    if not product.get("round"):
        return hit
    d = np.array(taught()["shelf"]["dir"])
    c = np.array(hit["front_mm"]) + d * hit["width_mm"] / 2
    hit = dict(hit, centre_mm=[round(float(v), 1) for v in c])
    hit["grasp_mm"] = hit["centre_mm"] + hit["grasp_mm"][2:]
    return hit


FINGERS = {"open_mm": 66.0, "closed_mm": 0.0, "thick_mm": 17.0, "height_mm": FINGER_HEIGHT_MM,
           "length_mm": 74.0, "pad_mm": 45.0}   # the DH gripper's printed fingers (owner measured, 12-28; 100 mm outside
                             # when open at 75 %, 34 closed; the tips 245 mm from the flange; the pad still the old
                             # fingers'): inner gap open / closed,
                             # each finger's thickness across, height, length from the jaw, the pad at its tip
FINGER_ROOM_MM = FINGERS["thick_mm"] + 10.0   # free mm each side of a product: a finger and a margin (open, the
                             # fingers stand ~8 mm off a product)
FIT_MARGIN_MM = 2.0
LIP_HEIGHT_MM = 50.0         # the shelf's front lip stands this tall above the tray floor (owner, 12-22)
LIFT_CLEAR_MM = LIP_HEIGHT_MM + 10.0   # lift a grasped product at least this much before pulling it back: its
                             # bottom then passes 10 mm over the lip (owner: "at least 6 cm")
TIP_BEYOND_GRASP_MM = 25.0   # the fingertips this far beyond the grasp point, along the fingers: owner 12-23, at the
                             # taught grasp the tips stood flush with the carton's back (in ~38 mm, its depth), so
                             # 19 mm past its middle, + 6 mm. (12-23 the hand touched the cans lowering to shop_look
                             # by the shelf, not from the tips: that way is checked now, shop_pick.shelf_problem)
OUT_CLEAR_MM = 50.0          # after the lift the hand comes straight back (no turn, no raise, no sideways move) until
                             # the fingertips are this far in front of the lip's front: products stand 3-4 deep, each
                             # next one further in, so the hand goes deeper every time (owner 12-23)


def out_mm(grasp_y_mm, sup):
    """How far (mm, along the shelf's depth) the hand must come straight back from a grasp at depth `grasp_y_mm`
    (arm frame, along sup["dir"]) before it may turn or rise: the fingertips' reach past the grasp point
    (TIP_BEYOND_GRASP_MM), out over the lip's front, and OUT_CLEAR_MM."""
    return max(0.0, grasp_y_mm - sup["near_mm"]) + TIP_BEYOND_GRASP_MM + OUT_CLEAR_MM


TRUE_WIDTH_MM = {"vitaCan": 50.0, "soymilk": 50.0,   # owner measured with tape (12-22); the cameras read 48 and 59
                 "vitaBottle": 46.0}   # its label beside the can in the hand picture (12-29), not measured with tape


SHALLOW_MM = {"vitaBottle": 10.0}   # the hand goes this much less far in: the fingertips came ~15 mm out behind the
                                    # thinner bottle, the can and the carton were good (owner, 12-29)
DEPTH_MM = {"soymilk": 40.0}  # a carton's size into the shelf (~38 mm, 12-23): across the fingers when the hand comes turned
TIP_FLANGE_MM = 245.0        # the fingertips from the flange (owner measured, 2026-12-28)


def across(product, turn_deg):
    """How wide (mm) `product` is between the fingers of a hand turned `turn_deg` from straight ahead: a round one
    always the same, a carton wider the more it is turned. Only the hand turns, the product stands as it stood."""
    w, a = TRUE_WIDTH_MM.get(product, 50.0), abs(math.radians(turn_deg))
    return w if ROUND_NAMES.get(product, False) else w * math.cos(a) + DEPTH_MM.get(product, w) * math.sin(a)


def fits(width_mm):
    """True when the open fingers go round a thing this wide and closing them grips it (FIT_MARGIN_MM each way)."""
    return FINGERS["closed_mm"] + FIT_MARGIN_MM < width_mm < FINGERS["open_mm"] - FIT_MARGIN_MM


def room(hit, others, sup):
    """Free mm (left, right) along the shelf between `hit`'s sides and the nearest other thing's (None: nothing on
    that side), from their centres and widths. `others`: what else stands there (the hit itself is left out)."""
    d = np.array(sup["dir"])
    side = np.array([d[1], -d[0]])
    a0, w0 = float(np.array(hit["centre_mm"][:2]) @ side), hit["width_mm"] / 2
    left = right = None
    for o in others:
        a = float(np.array(o["centre_mm"][:2]) @ side)
        if abs(a - a0) < SAME_MM:
            continue
        if float(np.subtract(o.get("front_mm", o["centre_mm"])[:2], hit.get("front_mm", hit["centre_mm"])[:2]) @ d) > BEHIND_MM:
            continue
        gap = abs(a - a0) - w0 - o["width_mm"] / 2
        if a < a0:
            left = gap if left is None else min(left, gap)
        else:
            right = gap if right is None else min(right, gap)
    return (None if left is None else round(left, 1), None if right is None else round(right, 1))


# ---------- taught products ----------
def taught():
    """{"shelf": {...}, "products": {id: {...}}} as taught, empty when nothing is."""
    try:
        return json.loads(TAUGHT_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {"shelf": None, "products": {}}


def match_cost(thing, product):
    """How unlike `product` (taught) `thing` (seen) is, and whether it can be that product at all."""
    colour = colour_distance(thing["hist"], product["hist"])
    size = max(abs(thing["width_mm"] - product["width_mm"]) / product["width_mm"],
               abs(thing["height_mm"] - product["height_mm"]) / product["height_mm"])
    place = float(np.hypot(*np.subtract(thing["centre_mm"], product["centre_mm"]))) / PLACE_MM
    cost = colour + SIZE_WEIGHT * size + PLACE_WEIGHT * place + (SHAPE_COST if thing["round"] != product["round"] else 0.0)
    return cost, colour <= COLOUR_MAX and size <= SIZE_TOL


def soft_distance(a, b):
    """colour_distance with each histogram spread a little over its neighbour bins: a hue on a bin's edge jumps between
    two bins from picture to picture, which alone made a can 0.3 unlike itself."""
    def soft(h):
        h = np.array(h, np.float32).reshape(HUE_BINS, SAT_BINS, VAL_BINS)
        h = (2 * h + np.roll(h, 1, 0) + np.roll(h, -1, 0)) / 4            # hue goes round
        for ax in (1, 2):
            q = np.pad(h, [(1, 1) if i == ax else (0, 0) for i in range(3)], mode="edge")
            n = h.shape[ax]
            h = (2 * h + np.take(q, range(n), ax) + np.take(q, range(2, n + 2), ax)) / 4
        return h.ravel()
    return colour_distance(soft(a), soft(b))


def look_cost(thing, product):
    """match_cost against the nearest of the product's kept `looks` (learn): colours (soft_distance) and width. The height counts only when the looks agree on
    it (brown glass gives depth now and then: a bottle read 26-87 mm tall). Where it stands does not count."""
    looks = product["looks"]
    colour = min(soft_distance(thing["hist"], k["hist"]) for k in looks)
    off = lambda key: min(abs(thing[key] - k[key]) / k[key] for k in looks)
    size, tall = off("width_mm"), [k["height_mm"] for k in looks]
    if max(tall) - min(tall) <= SIZE_TOL * max(tall):
        size = max(size, off("height_mm"))
    return colour + SIZE_WEIGHT * size / 4, colour <= LOOK_COLOUR_MAX and size <= SIZE_TOL


def find_by_looks(pid, seen):
    """Product `pid` among the torso camera's things by its kept looks; None when nothing is like it, or when the most
    alike thing is nearly as much like another product (never the wrong one)."""
    known = {k: v for k, v in taught()["products"].items() if v.get("looks")}
    best = None
    for t in seen:
        cost, ok = look_cost(t, known[pid])
        if ok and all(look_cost(t, v)[0] >= cost + LOOK_MARGIN for k, v in known.items() if k != pid) \
                and (best is None or cost < best[0]):
            best = (cost, t)
    if best is None:
        return None
    hit = {**best[1], "product": pid, "cost": round(best[0], 3), "by": "torso"}
    if "front_mm" not in hit:
        return hit
    if known[pid].get("round"):                          # the shape as taught, not as this look's depth says: the
        return placed({**hit, "round": True}, known[pid])   # bottle's centre jumped 15 mm with it
    hit = {**hit, "round": False, "centre_mm": list(hit["front_mm"])}
    if "grasp_mm" in hit:
        hit["grasp_mm"] = hit["centre_mm"] + hit["grasp_mm"][2:]
    return hit


def learn(names, seen, shelf):
    """Keep one more look of products: `names` {number in `seen` (1 = leftmost): product id}. Looks like one already
    kept are not kept again. Returns {product id: how many looks it has}."""
    data = taught()
    for n, pid in names.items():
        if not 1 <= n <= len(seen):
            raise ProductError(f"There is no thing {n}: the camera saw {len(seen)}.")
        t = seen[n - 1]
        rec = data["products"].setdefault(pid, {"round": bool(ROUND_NAMES.get(pid, t["round"])), "colour": t["colour"]})
        looks = rec.setdefault("looks", [])
        if not looks:                                    # the first look: the record's own sizes and place with it
            rec.update({k: t[k] for k in ("centre_mm", "front_mm", "width_mm", "height_mm", "top_mm", "colour", "hist")})
        new = min((soft_distance(t["hist"], k["hist"]) for k in looks), default=1.0) >= LOOK_NEW or \
            all(abs(t["height_mm"] - k["height_mm"]) > SIZE_TOL * k["height_mm"] for k in looks)
        if new and len(looks) < LOOKS_MAX:
            looks.append({**{k: t[k] for k in ("hist", "width_mm", "height_mm")}, "time": time.strftime("%Y-%m-%d %H:%M")})
        rec["taught"] = time.strftime("%Y-%m-%d %H:%M")
    data["shelf"] = {**(data.get("shelf") or {}), **shelf}
    TAUGHT_FILE.parent.mkdir(exist_ok=True)
    tmp = TAUGHT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(TAUGHT_FILE)
    return {pid: len(data["products"][pid]["looks"]) for pid in names.values()}


def together(first, second):
    """The things of two looks from one place: the second's, and the first's the second missed (a brown bottle gives
    depth in most looks, not in all)."""
    return list(second) + [t for t in first if all(np.hypot(*np.subtract(t["centre_mm"], o["centre_mm"])) >= SAME_MM
                                                   for o in second)]


def identify(seen, products, cost_of=match_cost):
    """{product id: the thing seen that is it} : each thing goes to the product it is most like (when it can be one),
    each product takes the most alike of the things given to it. `cost_of`: match_cost, or hand_cost with the products'
    "hand" looks."""
    best = {}
    for t in seen:
        costs = [(cost_of(t, p)[0], pid) for pid, p in products.items() if cost_of(t, p)[1]]
        if not costs:
            continue
        cost, pid = min(costs)
        if pid not in best or cost < best[pid][0]:
            best[pid] = (cost, t)
    return {pid: {**t, "product": pid, "cost": round(cost, 3)} for pid, (cost, t) in best.items()}


def find(pid, seen=None, after=0.0):
    """Where product `pid` stands now (a thing from capture() with "product" and "cost"), None when it is not on the
    shelf. ProductError when it was never taught or the camera can't look. `after`: see capture()."""
    products = taught()["products"]
    if pid not in products:
        raise ProductError(f"I haven't learned the product {pid} yet.")
    if seen is None:
        seen = capture(after=after, prior=taught()["shelf"])[0]
    if products[pid].get("looks"):
        return find_by_looks(pid, seen)
    with_hist = {k: v for k, v in products.items() if "hist" in v}
    if pid in with_hist:
        return identify(seen, with_hist).get(pid)
    torso = {k: {**v, "width_mm": TRUE_WIDTH_MM.get(k, v["width_mm"])} for k, v in products.items()
             if v.get("width_mm") is not None}       # taught with the hand camera: no torso colour histogram, so the
    return identify(seen, torso, torso_cost).get(pid)   # torso camera's size and colour name (the tape's width)


def torso_cost(thing, product):
    """match_cost without a colour histogram (products taught with the hand camera keep theirs in "hand"): the colour
    name must agree, the size within SIZE_TOL; the shape flag is not used (the torso camera flips it, 12-22)."""
    size = max(abs(thing["width_mm"] - product["width_mm"]) / product["width_mm"],
               abs(thing["height_mm"] - product["height_mm"]) / product["height_mm"])
    place = float(np.hypot(*np.subtract(thing["centre_mm"], product["centre_mm"]))) / PLACE_MM
    same = thing.get("colour") == product.get("colour")
    return (0.0 if same else 1.0) + SIZE_WEIGHT * size + PLACE_WEIGHT * place, same and size <= SIZE_TOL


def find_by_hand(pid, hand_seen):
    """Product `pid` among the hand camera's things (hand_look: paired with the torso camera's), None when it is not
    there. Where it is comes from the paired torso thing (depth: the hand camera's places are 20-35 mm off, 12-22)
    when there is one, else from the hand camera."""
    products = taught()["products"]
    p = products.get(pid)
    if p is None or "hand" not in p:
        raise ProductError(f"I haven't learned the product {pid} with my hand camera yet.")
    hands = {k: v for k, v in products.items() if "hand" in v}
    hit = identify(hand_seen, hands, hand_cost).get(pid)
    if hit is None:
        return None
    depth = hit.get("torso")
    if depth is not None and _depth_fits(depth, p):
        return {**hit, **{k: depth[k] for k in ("centre_mm", "front_mm", "round") if k in depth},
                **({"grasp_mm": depth["grasp_mm"]} if "grasp_mm" in depth else {}), "by": "hand + torso"}
    return {**placed(hit, p), "by": "hand"}


def teach(names, look=None):
    """Keep the things of a look under product names: `names` {number (1 = leftmost): product id}. Products not named
    keep what they had. Returns the saved file's content."""
    look = look or last_look()
    data = taught()
    numbered = look.get("hand") or look["things"]        # with the hand camera its things are the numbered ones
    for n, pid in names.items():
        if not 1 <= n <= len(numbered):
            raise ProductError(f"There is no thing {n}: the last look saw {len(numbered)}.")
        t = numbered[n - 1]
        if look.get("hand"):
            depth = t.get("torso")                       # the torso's depth of it, when it gave all of it
            if depth is not None and depth["height_mm"] < PARTIAL_DEPTH * t["height_mm"]:
                depth = None
            rec = {"hand": {k: t[k] for k in ("front_mm", "along_mm", "width_mm", "height_mm", "hist", "colour")}}
            if depth is not None:
                rec.update({k: depth[k] for k in ("centre_mm", "front_mm", "width_mm", "height_mm", "top_mm",
                                                  "round", "colour", "hist") if k in depth})   # hist: the torso
                                                     # camera alone finds it too (the hand camera may miss it)
            else:
                rec.update({"round": bool(ROUND_NAMES.get(pid, False)), "colour": t["colour"]})
        else:
            rec = {k: t[k] for k in ("centre_mm", "front_mm", "width_mm", "height_mm", "top_mm", "round", "hist",
                                     "colour")}
        if pid in ROUND_NAMES:                           # the owner's word over the depth's: ~1 m away a can and a
            rec["round"] = ROUND_NAMES[pid]              # carton were told apart wrongly (12-22)
        data["products"][pid] = {**rec, "taught": time.strftime("%Y-%m-%d %H:%M")}
    data["shelf"] = {**look["shelf"], **({"lift_mm": look["lift_mm"]} if look.get("lift_mm") is not None else {})}
    TAUGHT_FILE.parent.mkdir(exist_ok=True)
    tmp = TAUGHT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(TAUGHT_FILE)
    return data


ROUND_NAMES = {"vitaCan": True, "vitaBottle": True, "soymilk": False}   # the shapes as the owner said (the carton is
                             # square, the can and the bottle round): kept at teach
def last_look():
    try:
        look = json.loads(LOOK_FILE.read_text())
    except (FileNotFoundError, ValueError):
        raise ProductError("Look at the shelf first (products.py look).")
    if time.time() - look["time"] > LOOK_MAX_AGE_S:
        raise ProductError("The last look is too old: look at the shelf again.")
    return look


def save_look(seen, shelf, lift_mm=None, hand=None):
    tmp = LOOK_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"time": time.time(), "things": seen, "shelf": shelf, "lift_mm": lift_mm,
                               "hand": hand}))
    tmp.replace(LOOK_FILE)


def draw(color, seen, path, label):
    img = color.copy()
    for i, t in enumerate(seen, 1):
        x1, y1, x2, y2 = t["box"]
        cv2.rectangle(img, (x1, y1), (x2, y2), (0, 220, 255), 2)
        cv2.putText(img, label(i, t), (x1, max(20, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 220, 255), 2)
    path.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(path), img)


def _row(i, t):
    return (f"{i}. {'round' if t['round'] else 'flat '}  width {t['width_mm']:5.1f}  height {t['height_mm']:5.1f}  "
            f"{t['colour'] or '?':7s} centre {t['centre_mm']}  grasp {t.get('grasp_mm')}  seen {t['seen']}  "
            f"spread {t['spread']}")


def _lift():
    try:
        from robot import head
        return float(head.status()[0])
    except Exception:
        return None


def _main(args):
    cmd = args[0] if args else "look"
    if cmd == "look":
        seen, shelf, color = capture()
        hand = None
        if shelf["kind"] == "lip" and hand_ready():
            hand, img = hand_look(shelf, seen)
            draw(img, [dict(t, round=False) for t in hand], HAND_PICTURE, lambda i, t: str(i))
        save_look(seen, shelf, _lift(), hand)
        draw(color, seen, LOOK_PICTURE, lambda i, t: str(i) if hand is None else "")
        where = (f"lip top z {shelf['z_mm']:.0f} mm, front {shelf['near_mm']:.0f}, wall {shelf['far_mm']:.0f}"
                 if shelf["kind"] == "lip" else f"shelf board at z {shelf['z_mm']:.0f} mm")
        print(f"{where}; torso camera: {len(seen)} things (picture {LOOK_PICTURE})")
        if hand is None:
            print(f"(the hand camera looks too when the arm stands at the app pose {HAND_POSE})")
            for i, t in enumerate(seen, 1):
                print(_row(i, t))
        else:
            print(f"hand camera: {len(hand)} things, numbered (picture {HAND_PICTURE})")
            for i, t in enumerate(hand, 1):
                d = t["torso"]
                print(f"{i}. {t['colour'] or '?':7s} hand width {t['width_mm']:5.1f}  " + (
                    f"torso {'round' if d['round'] else 'flat'} width {d['width_mm']} height {d['height_mm']} "
                    f"centre {d['centre_mm']} grasp {d.get('grasp_mm')}" if d else "torso: no depth (place by hand)"))
    elif cmd == "teach":
        names = {int(a.split("=")[0]): a.split("=")[1] for a in args[1:]}
        data = teach(names)
        print(f"taught: {', '.join(sorted(data['products']))}")
    elif cmd == "learn":                             # 1=vitaCan 2=soymilk 3=vitaBottle: the torso camera's, left to right
        seen, shelf, color = capture(prior=taught()["shelf"])
        print("looks kept:", learn({int(a.split("=")[0]): a.split("=")[1] for a in args[1:]}, seen, shelf))
    elif cmd == "find":
        seen, shelf, color = capture(prior=taught()["shelf"])
        if not taught()["products"].get(args[1], {}).get("looks") and hand_ready() and "hand" in taught()["products"].get(args[1], {}):
            hand, color = hand_look(shelf, seen)
            hit = find_by_hand(args[1], hand)
            if hit is not None:
                hit = {**hit, "round": hit.get("round", False), "seen": "hand", "spread": 0}
        else:
            hit = find(args[1], seen)
        if hit is None:
            print(f"{args[1]}: not on the shelf")
        else:
            print(f"{args[1]}: cost {hit['cost']}  " + _row(1, hit)[3:])
            draw(color, [hit], FIND_PICTURE, lambda i, t: t["product"])
    elif cmd == "handfix":                           # the hand camera's shop tilt, from both cameras (arm at HAND_POSE)
        if args[1:] == ["reset"]:
            HAND_FIX_FILE.unlink(missing_ok=True)
            print("hand camera shop tilt removed")
            return
        if not hand_ready():
            print(f"put the arm at the app pose {HAND_POSE} first")
            return
        from robot import motion
        from vision import wrist_cam
        seen, shelf, _ = capture(prior=taught()["shelf"])
        if shelf["kind"] != "lip":
            print("I can't see the shelf's front edge")
            return
        flange = list(motion.tcp())
        with wrist_cam.WristCam(HAND_FOCUS) as cam:
            for _ in range(3):
                img = cam.read()
        before = hand_fix()
        fix, n, err = measure_fix(img, flange, shelf, seen)
        HAND_FIX_FILE.write_text(json.dumps({**fix, "matched": n, "px": err, "time": time.strftime("%Y-%m-%d %H:%M")}))
        out = img.copy()
        for p in wrist_cam.table_to_pixel(_targets(shelf, seen), flange, hand_calib(fix)):
            if np.isfinite(p).all():
                cv2.drawMarker(out, tuple(int(v) for v in p), (0, 0, 255), cv2.MARKER_CROSS, 30, 3)
        for b in _blobs(img):
            cv2.circle(out, tuple(int(v) for v in b), 8, (0, 255, 0), 3)
        cv2.imwrite(str(ROOT / "logs" / "shop_handfix.jpg"), out)
        print(f"hand camera tilt for the shop: {fix} (was {before or 'none'}); {n} products matched, "
              f"{err} px left (picture logs/shop_handfix.jpg: red the torso's products, green the hand's blobs)")
    elif cmd == "list":
        data = taught()
        for pid, p in sorted(data["products"].items()):
            size = p if "width_mm" in p else p["hand"]
            print(f"{pid:12s} {'round' if p['round'] else 'flat '}  width {size['width_mm']}  height {size['height_mm']}  "
                  f"{p['colour']}  taught {p['taught']}")
        print(f"shelf: {data['shelf']}")
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        _main(sys.argv[1:])
    except ProductError as e:
        print(e)
        sys.exit(1)

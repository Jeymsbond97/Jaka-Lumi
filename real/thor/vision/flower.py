"""Seeing the rose for the flower hand-over (manipulation/flower.py): where it lies on the table, which end is the
head, where the stalk may be gripped, whether it is in the hand, and where the nearest person is.

The rose (owner's tape, 2026-12-09): 510 mm long, a 4 mm green plastic stalk with thicker knots, the red head the last
~70 mm, the leaves from 300 mm off the free end. It may be gripped 0-300 mm from the free end.

Everything is measured on the table plane: a coloured pixel's line of sight is cut with the plane at the height of
what it shows (the stalk's axis 2 mm above the top, the head's middle ~35 mm). Depth, where there is any, only checks
that a coloured thing lies on the table (the red JAKA letters on the arm, the plants and the wooden shelves do not).

How: colours are taken relative to the bare table's own colour (warm or cool light, a tinted camera); only the table
top counts for the body cameras. Green narrower than the stalk would be at that distance (plus a little) is stalk,
wider is leaves. The stalk is the straight run on the table plane with the most such points (RANSAC, gaps allowed);
it is fitted again on its grippable part only, which lies flat (the last part before the head lifts off the table).
The head is a red blob next to one end of the run in the picture; without it the leaves, or an end running out of the
picture, say which end is the head. The free end is where the bare table shows just past the run; when it is out of
view it comes from the stalk's length (STALK_MM from the head).

    find_rose_torso(frame, depth)          the whole rose from the torso camera -> RoseEstimate
    find_rose_wrist(img, flange_pose)      the same from the wrist camera (e.g. at LOOK_POSE)
    find_stalk_wrist(img, flange_pose)     the stalk's axis at the grasp point (within 2 mm) -> StalkLine
    in_hand(img_grip)                      the stalk between the fingers (focus "grip") -> True / False / None
    rose_on_table(img, ...)                after a release or a drop -> True / False / None
    person_direction()                     the nearest person (bearing, distance, place) or None

    python vision/flower.py torso            # the rose from the torso camera now (read only) -> logs/flower_torso.jpg
    python vision/flower.py head             # the same from the head camera
    python vision/flower.py wrist x y z rx ry rz   # from the wrist camera at that flange pose (the camera must be free)
    python vision/flower.py file img.jpg torso     # a saved torso picture (no depth)
    python vision/flower.py person           # the nearest person: bearing, distance, place in the arm base frame
    python vision/flower.py look [--controller]   # the wrist camera's look pose over the near zone (IK queries only;
                                                  # --controller: the controller's kine_inverse confirms it)

Nothing here moves the robot.
"""
import json
import math
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]

# ---------- the rose (owner's tape, 2026-12-09) ----------
ROSE_MM = 510.0              # whole length, free end to the top of the head
HEAD_MM = 70.0               # the head is the last this much
STALK_MM = ROSE_MM - HEAD_MM # free end to where the head starts
GRIP_MM = 300.0              # may be gripped from the free end up to this far (the leaves begin there)
STALK_D_MM = 4.0             # stalk thickness (knots a little thicker)
HEAD_UP_MM = 35.0            # height of the middle of a head lying on the table (its top read 68 mm, 2026-12-09)
HEAD_GAP_MM = 110.0          # the stalk's last part before the head lifts off the table (and leaves hide it): the head
                             # may be this far past the end of the stalk seen
HEAD_D_MM = 60.0             # the head is about this thick (a red blob 0.3-2.5 times that size in the picture is taken)

# ---------- the table ----------
TABLE_Z_MM = -325.8          # table top in the arm base frame at lift 0: the closed finger tips touching it
                             # (data/flower_tips.json, 2026-12-09); torso depth said -320
TABLE_FILE = ROOT / "data" / "flower_table.json"   # {"point": [x, y, z], "normal": [nx, ny, nz]}: the table plane
                                                   # taught by touch (manipulation/flower.py table); replaces TABLE_Z_MM
TABLE_FIT_MM = 60.0          # torso depth: table points within this of the expected height make the plane fit
TABLE_FIT_DEG = 8.0          # ... and the fitted plane leans at most this
ON_TABLE_MM = (-25.0, 130.0) # a coloured pixel with depth must lie this high above the table plane (head top ~68)
WORK_X_MM = (-750.0, 750.0)  # where a rose may be on the table, arm base frame (anything else is not the table)
WORK_Y_MM = (100.0, 1300.0)

# ---------- colour, relative to the bare table's (b, g, r each divided by the table's, then by their mean) ----------
RED_REL = 0.35               # the head: r above g and b by this (the head 1.6, the orchid's magenta has b up too)
GREEN_REL = 0.05             # stalk and leaves: g above r by this (the torso camera's blurred stalk 0.05-0.12, leaves
                             # 0.11)
GREEN_B_TOL = 0.04           # ... and g not below b by more than this (shadows on the table are bluish: g - b ~ -0.2)
GREEN_REL_NEAR = 0.12        # ... seen from near (the stalk NEAR_STALK_PX wide or more) the colour is clean: g - r
                             # 0.24 on the wrist camera; edge colour fringes stay below
NEAR_STALK_PX = 6.0
DARK_REL = 0.12              # darker than this share of the table's brightness: colour says nothing
TABLE_CHROMA = 0.10          # the table: every channel within this of the table colour ...
TABLE_BRIGHT = 0.5           # ... and at least this bright (the grey floor is darker)
TABLE_MIN_V = 60             # the white table is at least this bright (0-255): a picture this dark cannot say "no rose"
CLIPPED = 250                # a channel this high is clipped (over-exposed): not used for the table's colour
REGION_GROW = 0.06           # the table top found is grown by this share of the picture's width
TABLE_MIN_SHARE = 0.02       # the table must fill at least this share of the picture to be used

# ---------- finding the stalk ----------
RANSAC_TRIES = 500
RANSAC_SEED = 7
GAP_MM = 60.0                # a stalk run may be broken this much (a knot's shine, a finger over it)
MIN_RUN_MM = 60.0            # a stalk shorter than this in view is not trusted
MIN_FILL = 0.25              # ... nor one with fewer than this share of its length seen green
LEAF_MM = 160.0              # leaves are looked for this far in from each end of the stalk seen
LEAF_HSV = ((25, 85), 35, 40)   # leaf green in plain HSV (H range, S and V at least): the pale leaves colour_masks()
                             # misses (2026-12-10 15:25: only a knot's green next to a finger counted as wide, the
                             # leaf cluster at the other end not at all: the head side came out swapped)
FINGER_CLEAR_PX = 40         # a wrist picture: nothing within this many px of the finger tips counts (colour bleeds,
                             # the stalk cut by a finger looks wide)
WIDE_FACTOR = 1.9            # green this many times wider than the stalk would be there is a leaf, not the stalk ...
WIDE_PLUS_PX = 4.0           # ... plus this (colour bleeds 1-2 px each side: blur, JPEG's half-size colour)
CUT_SURE_MM = 300.0          # one end out of the picture orients the rose only with this much stalk seen
LINES_TRIED = 3              # straight runs compared (the one with the head next to it wins)
LOCAL_MM = 70.0              # the wrist camera's line is fitted again on this much either side of the grasp point
MAX_POINTS = 40000           # pixels used at most per mask (evenly thinned beyond)
LENGTH_TOL_MM = (60.0, 40.0) # free end to head end may be this much shorter / longer than STALK_MM and still agree

# ---------- the finger gap (wrist camera at focus "table": since 2026-12-10 the finger tips are in view) ----------
FINGER_V = 45                # the black fingers: V at most this (fingers V 18-28, the green stalk 60-85, table 100+)
FINGER_MIN_PX = 1500         # a finger: a dark patch at least this big touching the picture's bottom edge ...
FINGER_MAX_SHARE = 0.05      # ... at most this share of the picture, its top in the picture's lower part (the fingers
FINGER_REL = 0.25            # and darker than this share of the picture's median V (a dim picture's shadows are not)
FINGER_TOP_MIN = 0.6         # sit on the flange like the camera: ~590 of 720 rows down, ~8000 px each); a dark
                             # picture's shadow is not a finger
FINGER_ROWS = (4, 20)        # the inner edges read this many rows below the higher finger's top (the tips)
GAP_WIDTH_MM = (6.0, 40.0)   # an open gap this wide, else not the fingers

# ---------- in the hand (wrist camera at focus "grip") ----------
GRIP_CENTRE = (0.43, 0.59)   # the held stalk's middle column, share of the picture's width (0.49-0.51 in the frames
                             # of 2026-12-09, the fingers' gap)
GRIP_BAND_X = (0.40, 0.62)   # ... and all of it (5-95 %) within these columns (0.45-0.55 seen)
GRIP_WIDTH = (0.048, 0.10)   # its width (median and 75 %), share of the picture width: held 0.062-0.066 (~47 mm from the
                             # lens, 25 % at least 0.053), at the finger tips 0.050-0.053 (2026-12-10 12:43, 16-17 of 320
                             # columns); a stalk on the table 65 mm away is 0.044-0.045, after a 40 mm lift 0.028
GRIP_EVEN = 1.6              # 75 % / 25 % width at most this: a stalk is even (1.1-1.3 seen), a leaf is not
GRIP_ROWS = 0.55             # it crosses at least this share of the picture's rows
GRIP_H, GRIP_S, GRIP_V = (22, 60), 45, 50   # and green in plain HSV too (the held stalk: H 28-47, S 59-105, V 90+)
GRIP_HUE, GRIP_HUE_S, GRIP_HUE_V = (17, 90), 50, 40   # or any stalk green without colour_masks: backlit at the finger
                             # tips H 18-21 S 110-180 (2026-12-10 12:43), over the table and at the offer a darker,
                             # bluer green H 52-83 S 60-126 V 57+ (13:21-13:40); an orange wall is H 13-16, the room
                             # H 11-16 at S 23-68, glass H 90+ at S ~30
GRIP_MIN_WIDTH = {"lift": GRIP_WIDTH[0], "high": 0.025, "offer": 0.018}   # the band's least width by where it is
                             # checked: 40 mm up a stalk still lying is 0.034 wide (13:43-13:48), held 0.053+; 120 mm up
                             # and at "raise" a lying one is 0.012-0.016, held 0.034+; at the offer nothing lies under
                             # the fingers, held 0.022+ (the stalk further down the fingers)
DARK_V, FLAT_STD = 25, 4.0   # a picture this dark or this flat says nothing (lens covered, camera dead)
HEAD_NEAR_MM = 100.0         # the torso camera: red this near where the held head should be (the offer) ...
HEAD_MIN_POINTS = 25         # ... at this many depth points says the head is up there
HEAD_RED_HSV = (10, 170, 90, 50)   # red in plain HSV: H at most / at least, S and V at least

# ---------- the person ----------
PERSON_FRESH_S = 1.5         # s; older detections are not used
PERSON_CAMERAS = ("head", "torso")

# ---------- the wrist camera's look pose over the near zone ----------
NEAR_ZONE_X = (-50.0, 300.0)  # mm, arm base frame: where a stalk in any direction can be gripped with the fingers
NEAR_ZONE_Y = (250.0, 450.0)  # straight down (PLAN.md, reach 2026-12-09)
LOOK_MARGIN_PX = 40           # the zone's corners at least this far inside the picture
LOOK_TIPS_UP_MM = 150.0       # the finger tips at least this high over the table at the look pose
LOOK_MIN_Y_MM = 200.0         # ... the flange out over the table, not over the robot's own body
LOOK_FROM = "ready"           # the taught pose picks start from: the look is chosen near it in joints ...
LOOK_TRAVEL_PX = 0.3          # ... a degree of the largest joint turn from it weighs as this many px of picture margin
# Computed by `python vision/flower.py look` again on 2026-12-10 15:20 for the wrist calibration of 14:45 (the camera
# had tilted ~12 deg on its mount since 12:16: the 01:21 pose [122.71, 335.53, 39.23, -174.94, 5.77, -45.38] no longer
# saw the zone's far corners): flange pose (x, y, z mm, rx, ry, rz deg) and joints (deg), offline IK from `ready`'s
# configuration, the zone's corners at least 61 px inside the picture. The zone's near edge (y 250) lies at row ~642,
# where the finger tips hide its middle (u ~470-800). The route from `ready` is checked by manipulation/flower.py.
LOOK_POSE = [124.02, 329.03, 25.72, -166.18, 14.01, -43.51]
LOOK_JOINTS = [-236.36, -62.77, -75.52, -259.17, 99.05, -175.52]
# Kept for the wrist calibration of 2026-12-11 12:27 although its zone margin there is 18 px (LOOK_MARGIN_PX 40 is
# for planning a new pose): its look estimates agreed with the align views within 1.5 mm (12:54-13:06, 8 picks).
# The pose 20 mm further out (y 349, 13:56-13:58) put every look estimate 12-15 mm off the align view


# ==================================================================================================== results
@dataclass
class RoseEstimate:
    """A rose on the table, arm base frame (mm). `direction` is a unit vector on the table from the free end toward the
    head. The grippable part runs from `free_end` to `grip_to` (GRIP_MM along `direction`)."""
    free_end: np.ndarray
    head_end: np.ndarray             # where the head begins on the stalk
    direction: np.ndarray
    head: np.ndarray                 # middle of the head
    grip_to: np.ndarray
    visible: tuple                   # (from, to): the stalk seen, in the order free end -> head
    table_z: float
    confidence: float
    head_seen: bool
    free_end_seen: bool
    oriented: bool                   # False: neither the head nor the leaves were seen, the head side is a guess
    camera: str = ""
    rms_mm: float = 0.0
    notes: list = field(default_factory=list)

    @property
    def yaw_deg(self):
        return math.degrees(math.atan2(self.direction[1], self.direction[0]))

    def point_at(self, s_mm):
        """The stalk's axis s_mm from the free end toward the head."""
        return self.free_end + self.direction * s_mm

    def grippable(self, seen_only=True):
        """(from, to) along the stalk (mm from the free end) that may be gripped; with `seen_only` only the part that
        was actually seen. None when nothing is left."""
        a, b = 0.0, GRIP_MM
        if seen_only:
            s0, s1 = sorted(float((p - self.free_end) @ self.direction) for p in self.visible)
            a, b = max(a, s0), min(b, s1)
        return (a, b) if b > a else None

    def to_dict(self):
        r = lambda v: [round(float(x), 1) for x in v]
        return {"free_end": r(self.free_end), "head_end": r(self.head_end), "direction": [round(float(x), 4) for x in
                self.direction], "yaw_deg": round(self.yaw_deg, 1), "head": r(self.head), "grip_to": r(self.grip_to),
                "visible": [r(p) for p in self.visible], "table_z": round(self.table_z, 1),
                "confidence": round(self.confidence, 2), "head_seen": self.head_seen,
                "free_end_seen": self.free_end_seen, "oriented": self.oriented, "camera": self.camera,
                "rms_mm": round(self.rms_mm, 2), "notes": self.notes}


@dataclass
class StalkLine:
    """The stalk's axis seen by the wrist camera, on the table plane, arm base frame (mm). `point` is the axis point
    nearest the hint (or the picture's middle); `direction` a unit vector along it, toward the head when
    `toward_head` is True (None: the head side was not seen)."""
    point: np.ndarray
    direction: np.ndarray
    ends: tuple                      # the stalk seen: (end, end) along `direction`
    toward_head: object              # True / None
    width_mm: float
    rms_mm: float
    confidence: float
    z: float                         # height of the axis (table + half the stalk)
    head: object = None              # the head's middle when it was in view
    notes: list = field(default_factory=list)

    @property
    def yaw_deg(self):
        return math.degrees(math.atan2(self.direction[1], self.direction[0]))

    def nearest(self, p):
        """The axis point nearest p (x, y[, z])."""
        p = np.asarray(p, float)[:2]
        s = (p - self.point[:2]) @ self.direction[:2]
        return self.point + self.direction * s

    def across(self, p):
        """Signed distance (mm) of p from the axis, sideways on the table (+ = left of `direction`)."""
        d = np.asarray(p, float)[:2] - self.point[:2]
        return float(self.direction[0] * d[1] - self.direction[1] * d[0])

    def to_dict(self):
        r = lambda v: [round(float(x), 1) for x in v]
        return {"point": r(self.point), "direction": [round(float(x), 4) for x in self.direction],
                "yaw_deg": round(self.yaw_deg, 1), "ends": [r(p) for p in self.ends], "toward_head": self.toward_head,
                "width_mm": round(self.width_mm, 1), "rms_mm": round(self.rms_mm, 2),
                "confidence": round(self.confidence, 2), "z": round(self.z, 1),
                "head": None if self.head is None else r(self.head), "notes": self.notes}


# ==================================================================================================== geometry
class Camera:
    """A calibrated camera in the arm base frame: lens K, dist and its pose T_base_cam (mm)."""

    def __init__(self, K, dist, T_base_cam, size, name=""):
        self.K, self.T, self.size, self.name = np.asarray(K, float), np.asarray(T_base_cam, float), tuple(size), name
        self.dist = np.zeros(5) if dist is None else np.asarray(dist, float).ravel()
        self.f = float(self.K[0, 0])

    @property
    def centre(self):
        return self.T[:3, 3]

    def _undistort(self, uv):
        uv = np.asarray(uv, np.float64).reshape(-1, 1, 2)
        if len(uv) == 0:
            return np.zeros((0, 2))
        return cv2.undistortPoints(uv, self.K, self.dist).reshape(-1, 2)

    def rays(self, uv):
        xy = self._undistort(uv)
        d = np.column_stack([xy, np.ones(len(xy))]) @ self.T[:3, :3].T
        return d / np.linalg.norm(d, axis=1, keepdims=True)

    def to_plane(self, uv, plane, up_mm=0.0):
        """Base points where pixels' lines of sight meet the plane raised by up_mm; NaN rows where they do not."""
        p0, n = plane
        d = self.rays(uv)
        along = d @ n
        with np.errstate(divide="ignore", invalid="ignore"):
            t = ((p0 + n * up_mm - self.centre) @ n) / along
        t = np.where((t > 0) & np.isfinite(t), t, np.nan)
        return self.centre + d * t[:, None]

    def project(self, P):
        """Pixels of base points (NaN behind the camera)."""
        Ti = np.linalg.inv(self.T)
        C = np.asarray(P, float).reshape(-1, 3) @ Ti[:3, :3].T + Ti[:3, 3]
        if len(C) == 0:
            return np.zeros((0, 2))
        uv, _ = cv2.projectPoints(C.reshape(-1, 1, 3), np.zeros(3), np.zeros(3), self.K, self.dist)
        uv = uv.reshape(-1, 2)
        uv[C[:, 2] <= 1e-6] = np.nan
        return uv

    def inside(self, uv, margin=0):
        uv = np.atleast_2d(uv)
        w, h = self.size
        return np.isfinite(uv).all(1) & (uv[:, 0] >= margin) & (uv[:, 0] <= w - 1 - margin) & \
            (uv[:, 1] >= margin) & (uv[:, 1] <= h - 1 - margin)

    def depth_points(self, uv, depth_mm):
        """Base points of pixels with their depth (mm along the optical axis); NaN where the depth is 0."""
        xy = self._undistort(uv)
        z = np.asarray(depth_mm, float)
        C = np.column_stack([xy * z[:, None], z])
        P = C @ self.T[:3, :3].T + self.T[:3, 3]
        P[z <= 0] = np.nan
        return P


def wrist_camera(flange_position, calib=None, img=None):
    """The wrist camera at `flange_position`. With `img`: raises ValueError unless the picture has the calibrated size
    (another resolution would shift every pixel)."""
    from vision import wrist_cam
    calib = calib or wrist_cam.load_calib()
    if img is not None and (img.shape[1], img.shape[0]) != tuple(int(v) for v in calib.size):
        raise ValueError(f"wrist picture is {img.shape[1]}x{img.shape[0]}, the calibration is for "
                         f"{int(calib.size[0])}x{int(calib.size[1])}")
    return Camera(calib.K, calib.dist, wrist_cam.camera_pose(flange_position, calib), calib.size, "wrist")


def body_camera(name="torso"):
    """The torso or head camera as it stands now (intrinsics from the camera service, pose from the calibration and,
    for the head, the head's yaw and pitch). None when something is missing."""
    from vision import camview
    intr = camview.intrinsics(name)
    if intr is None:
        return None
    K = [[intr["fx"], 0, intr["cx"]], [0, intr["fy"], intr["cy"]], [0, 0, 1]]
    if name == "head":
        from vision import head_cam
        try:
            pose = json.loads(camview.det_path("head").read_text()).get("head_pose")
        except (FileNotFoundError, ValueError):
            pose = None
        T = head_cam.base_from_head(*pose[2:4]) if pose else None
    else:
        try:
            T = json.loads((ROOT / "data" / "camera_extrinsics.json").read_text())["T_base_cam"]
        except (FileNotFoundError, ValueError, KeyError):
            T = None
    if T is None:
        return None
    return Camera(K, intr.get("dist"), T, (intr["width"], intr["height"]), name)


class NoTablePlane(RuntimeError):
    """The table plane is not known: not taught (TABLE_FILE missing), the file is broken, or its normal is zero."""


def table_plane():
    """(point, unit normal) of the table top in the arm base frame, from TABLE_FILE (taught with `table`). Raises
    NoTablePlane when it is missing or broken: a guessed level table would put the rose at the wrong height."""
    try:
        d = json.loads(TABLE_FILE.read_text())
        return as_plane((d["point"], d["normal"]))
    except FileNotFoundError:
        raise NoTablePlane(f"{TABLE_FILE} missing: teach the table first") from None
    except (ValueError, KeyError, TypeError) as e:
        raise NoTablePlane(f"{TABLE_FILE} unusable: {e}") from None


def as_plane(plane):
    """(point, unit normal up) from a plane (point, normal), a table height (mm) or None (the taught plane). Raises
    NoTablePlane for None without a taught plane, ValueError for a zero or broken normal."""
    if plane is None:
        return table_plane()
    if np.isscalar(plane):
        return np.array([0.0, 0.0, float(plane)]), np.array([0.0, 0.0, 1.0])
    p, n = (np.asarray(v, float) for v in plane)
    if p.shape != (3,) or n.shape != (3,) or not (np.isfinite(p).all() and np.isfinite(n).all()):
        raise ValueError(f"plane needs a 3D point and normal, got {plane!r}")
    norm = np.linalg.norm(n)
    if norm < 1e-9 or abs(n[2]) < 1e-6 * norm:
        raise ValueError(f"plane normal {n.tolist()} is zero or lies in the table")
    n = n / norm
    return p, (n if n[2] > 0 else -n)


def plane_z(plane, xy):
    """Height of the plane at (x, y)."""
    p, n = plane
    return float(p[2] - (n[0] * (xy[0] - p[0]) + n[1] * (xy[1] - p[1])) / n[2])


def fit_table(cam, depth_mm, guess=None, step=4, rng=None):
    """Table plane from a depth picture: level points near the expected height (TABLE_FIT_MM), RANSAC, leaning less than
    TABLE_FIT_DEG. None when too little of the table is seen."""
    guess = as_plane(TABLE_Z_MM if guess is None else guess)
    h, w = depth_mm.shape
    vs, us = np.mgrid[0:h:step, 0:w:step]
    d = depth_mm[vs, us].astype(float).ravel()
    keep = d > 0
    if keep.sum() < 300:
        return None
    P = cam.depth_points(np.column_stack([us.ravel()[keep], vs.ravel()[keep]]), d[keep])
    up = (P - guess[0]) @ guess[1]
    P = P[np.abs(up) < TABLE_FIT_MM]
    P = P[(P[:, 0] > WORK_X_MM[0]) & (P[:, 0] < WORK_X_MM[1]) & (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])]
    if len(P) < 300:
        return None
    rng = rng or np.random.default_rng(RANSAC_SEED)
    best, best_n = None, 0
    for _ in range(150):
        a, b, c = P[rng.choice(len(P), 3, replace=False)]
        n = np.cross(b - a, c - a)
        if np.linalg.norm(n) < 1e-6:
            continue
        n = n / np.linalg.norm(n)
        n = n if n[2] > 0 else -n
        if math.degrees(math.acos(min(1.0, n[2]))) > TABLE_FIT_DEG:
            continue
        k = int((np.abs((P - a) @ n) < 4.0).sum())
        if k > best_n:
            best, best_n = (a, n), k
    if best is None or best_n < 300:
        return None
    inl = P[np.abs((P - best[0]) @ best[1]) < 4.0]
    c = inl.mean(0)
    n = np.linalg.svd(inl - c, full_matrices=False)[2][2]
    return c, (n if n[2] > 0 else -n)


# ==================================================================================================== colour
def table_colour(img, cam=None, plane=None):
    """BGR of the bare table in this picture: the bright, evenly coloured pixels where the picture shows the table plane
    inside the work area (all of the picture without a camera)."""
    h, w = img.shape[:2]
    vs, us = np.mgrid[0:h:8, 0:w:8]
    px = img[vs, us].reshape(-1, 3).astype(float)
    if cam is not None:
        P = cam.to_plane(np.column_stack([us.ravel(), vs.ravel()]).astype(float), as_plane(plane))
        ok = np.isfinite(P).all(1) & (P[:, 0] > WORK_X_MM[0]) & (P[:, 0] < WORK_X_MM[1]) & \
            (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])
        if ok.sum() > 50:
            px = px[ok]
    unclipped = px.max(1) < CLIPPED                           # a clipped channel hides the table's real tint
    if unclipped.sum() > 0.2 * len(px):
        px = px[unclipped]
    v = px.mean(1)
    bright = px[v >= np.percentile(v, 60)]
    c = bright / np.maximum(bright.mean(1, keepdims=True), 1.0)
    even = np.abs(c - np.median(c, 0)).max(1) < 0.06
    ref = np.median(bright[even] if even.sum() > 20 else bright, 0)
    return np.maximum(ref, 20.0)


def colour_masks(img, ref=None, green_rel=GREEN_REL):
    """(red, green, table) masks of a BGR picture, each pixel's colour taken relative to the table's (`ref`, BGR): the
    thresholds then hold under warm or cool light and on a table that the camera sees tinted."""
    ref = table_colour(img) if ref is None else np.asarray(ref, float)
    f = img.astype(np.float32) / ref.astype(np.float32)
    m = f.mean(2)
    c = f / np.maximum(m, 1e-3)[..., None]
    b, g, r = c[..., 0], c[..., 1], c[..., 2]
    lit = m > DARK_REL
    red = lit & (r - np.maximum(g, b) > RED_REL) & (r - b > RED_REL)
    green = lit & (m < 1.08) & (g - r > green_rel) & (g - b > -GREEN_B_TOL)
    table = (np.abs(c - 1.0).max(2) < TABLE_CHROMA) & (m > TABLE_BRIGHT)
    return red, green, table


def table_like(img, uv, ref):
    """True where picture pixels look like the bare table."""
    uv = np.round(np.atleast_2d(uv)).astype(int)
    h, w = img.shape[:2]
    ok = (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
    out = np.zeros(len(uv), bool)
    if ok.any():
        f = img[uv[ok, 1], uv[ok, 0]].astype(float) / ref
        m = f.mean(1)
        c = f / np.maximum(m, 1e-3)[:, None]
        out[ok] = (np.abs(c - 1.0).max(1) < TABLE_CHROMA) & (m > TABLE_BRIGHT)
    return out


def depth_region(cam, depth, plane):
    """The table top from depth: pixels whose depth puts them on the table plane or just above it (ON_TABLE_MM) inside
    the work area, gaps closed, the convex hull of the biggest patch. None when depth shows no table."""
    h, w = depth.shape
    vs, us = np.mgrid[0:h:2, 0:w:2]
    z = depth[vs, us].astype(float).ravel()
    P = cam.depth_points(np.column_stack([us.ravel(), vs.ravel()]).astype(float), z)
    up = (P - plane[0]) @ plane[1]
    ok = np.isfinite(up) & (up > ON_TABLE_MM[0]) & (up < ON_TABLE_MM[1]) & (P[:, 0] > WORK_X_MM[0]) & \
        (P[:, 0] < WORK_X_MM[1]) & (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])
    if ok.sum() < TABLE_MIN_SHARE * ok.size:
        return None
    mask = cv2.resize(ok.reshape(vs.shape).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
    return table_region(mask > 0)


def table_region(table, cam=None, plane=None):
    """The part of the picture that is the table top (with whatever lies on it): the biggest patch of table-coloured
    pixels on the table plane, holes filled, its convex hull."""
    h, w = table.shape
    mask = table.astype(np.uint8)
    if cam is not None:
        vs, us = np.mgrid[0:h, 0:w:4]
        P = cam.to_plane(np.column_stack([us.ravel(), vs.ravel()]).astype(float), as_plane(plane))
        ok = (np.isfinite(P).all(1) & (P[:, 0] > WORK_X_MM[0]) & (P[:, 0] < WORK_X_MM[1]) &
              (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])).reshape(vs.shape)
        mask &= cv2.resize(ok.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)
    k = max(3, (min(h, w) // 60) | 1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    if n < 2:
        return np.zeros_like(table, bool)
    big = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    if stats[big, cv2.CC_STAT_AREA] < TABLE_MIN_SHARE * h * w:
        return np.zeros_like(table, bool)
    pts = cv2.findNonZero((lab == big).astype(np.uint8))
    hull = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(hull, cv2.convexHull(pts), 1)
    grow = max(2 * k + 1, int(REGION_GROW * w) | 1)            # a head at the table's edge, a shaded side
    return cv2.dilate(hull, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (grow, grow))) > 0


def _pixels(mask, rng):
    v, u = np.nonzero(mask)
    if len(u) > MAX_POINTS:
        k = rng.choice(len(u), MAX_POINTS, replace=False)
        u, v = u[k], v[k]
    return np.column_stack([u, v]).astype(float)


# ==================================================================================================== the stalk
def _footprint(cam, plane):
    """(stalk width in pixels, mm on the table per pixel) about where the camera looks at the plane."""
    w, h = cam.size
    p = cam.to_plane([[w / 2, h * 0.75]], plane)[0]
    if not np.isfinite(p).all():
        p = cam.to_plane([[w / 2, h - 1]], plane)[0]
    if not np.isfinite(p).all():
        return 3.0, 2.0
    dist = float(np.linalg.norm(p - cam.centre))
    cos_in = abs(float(cam.rays([[w / 2, h * 0.75]])[0] @ plane[1]))
    return cam.f * STALK_D_MM / dist, dist / cam.f / max(cos_in, 0.3)


def stalk_width_px(cam, plane, shape):
    """Expected width (px) of the stalk at every pixel, were it lying on the plane there (0 where the pixel does not see
    the plane)."""
    h, w = shape
    step = 16
    vs, us = np.mgrid[0:h + step:step, 0:w + step:step]
    P = cam.to_plane(np.column_stack([us.ravel(), vs.ravel()]).astype(float), plane, STALK_D_MM / 2)
    dist = np.linalg.norm(P - cam.centre, axis=1)
    px = np.where(np.isfinite(dist), cam.f * STALK_D_MM / np.where(np.isfinite(dist), dist, 1.0), 0.0)
    return cv2.resize(px.reshape(vs.shape).astype(np.float32), (w + step, h + step))[:h, :w]


def _thin_and_wide(green, width_px):
    """Split a green mask into the thin stalk and the wide parts (leaves, sepals): a part is wide where it is more than
    WIDE_FACTOR times as wide as the stalk would be there, plus WIDE_PLUS_PX (knots are ~1.5 times)."""
    g = green.astype(np.uint8)
    half = cv2.distanceTransform(g, cv2.DIST_L2, 3)               # distance to the mask's edge: half the local width
    core = (half > (WIDE_FACTOR * np.maximum(width_px, 1.0) + WIDE_PLUS_PX) / 2) & green
    if not core.any():
        return green.copy(), np.zeros_like(green)
    r = int(np.clip(np.percentile(half[core], 90), 1, 20))
    wide = cv2.dilate(core.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 3, 2 * r + 3))) > 0
    wide &= green
    return green & ~wide, wide


def _runs(s, gap):
    """Index groups of sorted positions s split where they are more than gap apart."""
    if len(s) == 0:
        return []
    cut = np.nonzero(np.diff(s) > gap)[0] + 1
    return np.split(np.arange(len(s)), cut)


def _best_run(P, a, d, band):
    """Points of P (Nx2) within band of the line a + t d, their longest dense run: (index array, t of those)."""
    rel = P - a
    off = np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0])
    idx = np.nonzero(off < band)[0]
    if len(idx) < 2:
        return idx[:0], np.zeros(0)
    t = rel[idx] @ d
    order = np.argsort(t)
    idx, t = idx[order], t[order]
    runs = _runs(t, GAP_MM)
    r = max(runs, key=len)
    return idx[r], t[r]


def find_line(P, band, rng, tries=RANSAC_TRIES, min_len=MIN_RUN_MM):
    """The stalk as the straight run with the most points in a band of +-band mm: (a, d, inlier index, t, rms) or None.
    P: Nx2 table points (mm). Lines are first scored by the points in their band (on a thinned set), the best few by
    their longest run."""
    n = len(P)
    if n < 10:
        return None
    S = P if n <= 6000 else P[rng.choice(n, 6000, replace=False)]
    i, j = rng.integers(0, len(S), (2, tries))
    v = S[j] - S[i]
    L = np.linalg.norm(v, axis=1)
    keep = L >= 15.0
    if not keep.any():
        return None
    A, D = S[i[keep]], v[keep] / L[keep, None]
    counts = np.array([int((np.abs((S[:, 0] - a[0]) * d[1] - (S[:, 1] - a[1]) * d[0]) < band).sum())
                       for a, d in zip(A, D)])
    best, best_k = None, 0
    for k in np.argsort(-counts)[:12]:
        idx, t = _best_run(S, A[k], D[k], band)
        if len(idx) > best_k and len(t) and t[-1] - t[0] <= ROSE_MM * 1.1:
            best, best_k = (A[k], D[k]), len(idx)
    if best is None:
        return None
    a, d = best
    for b in (band, band, 0.7 * band):                       # refit on the run with every point, narrower at the end
        idx, t = _best_run(P, a, d, b)
        if len(idx) < 10:
            return None
        Q = P[idx]
        c = Q.mean(0)
        d_new = np.linalg.svd(Q - c, full_matrices=False)[2][0]
        d = d_new if d_new @ d >= 0 else -d_new
        a = c
    idx, t = _best_run(P, a, d, 0.7 * band)
    if len(idx) < 10 or t[-1] - t[0] < min_len:
        return None
    rel = P[idx] - a
    rms = float(np.sqrt(np.mean((rel[:, 0] * d[1] - rel[:, 1] * d[0]) ** 2)))
    return a, d, idx, t, rms


def _lift(xy, plane, up_mm):
    n = plane[1]
    return np.array([xy[0], xy[1], plane_z(plane, xy) + up_mm / n[2]])


def _see(img, cam, plane, depth=None, rng=None):
    """Everything the colour picture says about a rose on the plane. dict or None when no stalk is seen."""
    rng = rng or np.random.default_rng(RANSAC_SEED)
    plane = as_plane(plane)
    stalk_px, mm_px = _footprint(cam, plane)
    ref = table_colour(img, cam, plane)
    red, green, table = colour_masks(img, ref, GREEN_REL_NEAR if stalk_px >= NEAR_STALK_PX else GREEN_REL)
    region = None
    if cam.name != "wrist":                                   # a body camera sees the room too: only the table top
        if depth is not None:                                 # where depth says the table is
            region = depth_region(cam, depth, plane)
        else:                                                 # the biggest table-coloured patch on the plane
            region = table_region(table, cam, plane) if ref.mean() >= TABLE_MIN_V else None
        if region is None or not region.any():
            return None
        red, green = red & region, green & region
    if cam.name == "wrist":                                   # the finger tips in view: not the rose
        near_fingers = finger_mask(img, FINGER_CLEAR_PX)
        red, green = red & ~near_fingers, green & ~near_fingers
    width_px = stalk_width_px(cam, plane, green.shape)
    thin, wide = _thin_and_wide(green, width_px)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    (l_lo, l_hi), l_s, l_v = LEAF_HSV
    l_v = min(l_v, 0.25 * float(np.median(hsv[..., 2])))      # a dim picture: relative to its table
    leafy = (hsv[..., 0] >= l_lo) & (hsv[..., 0] <= l_hi) & (hsv[..., 1] >= l_s) & (hsv[..., 2] >= l_v)
    if cam.name == "wrist":
        leafy &= ~near_fingers
    elif region is not None:
        leafy &= region
    wide = wide | _thin_and_wide(leafy, width_px)[1]          # the leaves in either colour test
    notes = []

    def on_table(uv, up_mm):
        """Table points (Nx3) of pixels uv at up_mm over the plane, and which of them pass the depth and work-area
        checks."""
        P = cam.to_plane(uv, plane, up_mm)
        ok = np.isfinite(P).all(1)
        ok &= (P[:, 0] > WORK_X_MM[0]) & (P[:, 0] < WORK_X_MM[1]) & (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])
        if depth is not None and len(uv):
            ui, vi = np.round(uv[:, 0]).astype(int), np.round(uv[:, 1]).astype(int)
            z = depth[np.clip(vi, 0, depth.shape[0] - 1), np.clip(ui, 0, depth.shape[1] - 1)].astype(float)
            D = cam.depth_points(uv, z)
            has = np.isfinite(D).all(1)
            up = (D[has] - plane[0]) @ plane[1]
            bad = np.zeros(len(uv), bool)
            bad[np.nonzero(has)[0]] = (up < ON_TABLE_MM[0]) | (up > ON_TABLE_MM[1])
            ok &= ~bad
        return P, ok

    uv_thin = _pixels(thin, rng)
    P3, ok = on_table(uv_thin, STALK_D_MM / 2)
    P3, uv_thin = P3[ok], uv_thin[ok]
    band = STALK_D_MM / 2 + 2.0 * mm_px + 1.0
    blobs = _red_blobs(red, cam, plane, on_table, rng)
    uv_wide = _pixels(wide, np.random.default_rng(RANSAC_SEED + 1))   # own draws: the leaves do not move the line
    W = np.zeros((0, 2))
    if len(uv_wide):
        W, okw = on_table(uv_wide, 5.0)
        W = W[okw][:, :2]
    # a few straight runs, each with what lies at its ends: a run with the head next to it is the rose (a plant's
    # stem or an edge on the table has none)
    best, P = None, P3[:, :2]
    left = np.ones(len(P), bool)
    for _ in range(LINES_TRIED):
        line = find_line(P[left], band, rng)
        if line is None:
            break
        a, d, idx, t, rms = line
        idx = np.nonzero(left)[0][idx]
        ends2 = [a + d * t[0], a + d * t[-1]]
        run_len = float(t[-1] - t[0])
        bins = np.unique(np.floor((t - t[0]) / 5.0))          # the share of the run's length covered (5 mm bins)
        cover = len(bins) / max(1.0, run_len / 5.0 + 1)
        head, head_end_i = _join_head(blobs, cam, plane, a, d, ends2)
        score = len(idx) * (3.0 if head is not None else 1.0) * min(1.0, cover / 0.6)
        if best is None or score > best["score"]:
            best = {"a": a, "d": d, "t": t, "ends": ends2, "rms": rms, "run_len": run_len, "cover": cover,
                    "width_mm": len(idx) * mm_px * mm_px / max(run_len, 1.0), "head": head,
                    "head_end_i": head_end_i, "leaf_side": _leaf_side(W, a, d, t), "n": len(idx), "score": score}
        rel = P - a                                           # the next run from what is left
        left &= ~(np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0]) < 3.0 * band)
        if left.sum() < 30:
            break
    if best is None:
        return None
    best.update(plane=plane, mm_px=mm_px, stalk_px=stalk_px, notes=notes, ref=ref, P=P, band=band)
    return best


def _red_blobs(red, cam, plane, on_table, rng):
    """Red patches on the table the size of the head (smaller ones only where the picture cuts them)."""
    out = []
    n_lab, lab, stats, _ = cv2.connectedComponentsWithStats(red.astype(np.uint8), 8)
    for k in range(1, n_lab):
        if stats[k, cv2.CC_STAT_AREA] < 6:
            continue
        uv = _pixels(lab == k, rng)
        P, okk = on_table(uv, HEAD_UP_MM)
        if okk.mean() < 0.5:
            continue
        c = cam.to_plane(uv[okk].mean(0, keepdims=True), plane, HEAD_UP_MM)[0]
        if not np.isfinite(c).all():
            continue
        across_px = 2.0 * math.sqrt(stats[k, cv2.CC_STAT_AREA] / math.pi)
        head_px = cam.f * HEAD_D_MM / float(np.linalg.norm(c - cam.centre))
        x, y, bw, bh = stats[k, :4]
        cut = x <= 1 or y <= 1 or x + bw >= cam.size[0] - 1 or y + bh >= cam.size[1] - 1   # partly out of the picture
        if across_px > 2.5 * head_px or (across_px < 0.3 * head_px and not cut):
            continue
        out.append({"uv": uv, "c": c, "across_px": across_px, "centre_px": uv[okk].mean(0)})
    return out


def _join_head(blobs, cam, plane, a, d, ends2):
    """The head next to one end of a stalk run: ({"centre", "start"}, end index 0 / 1) or (None, None). Judged in the
    picture: an oblique view puts a lifted stalk end and the head beside it far apart on the table plane, but next to
    each other in the picture."""
    end_px = cam.project(np.array([_lift(e, plane, STALK_D_MM / 2) for e in ends2]))
    in_px = cam.project(np.array([_lift(ends2[0] + d * 30.0, plane, STALK_D_MM / 2),
                                  _lift(ends2[1] - d * 30.0, plane, STALK_D_MM / 2)]))
    cands = []
    for b in blobs:
        c, across_px, centre_px, uv = b["c"], b["across_px"], b["centre_px"], b["uv"]
        for e_i in (0, 1):
            e, i = end_px[e_i], in_px[e_i]
            if not (np.isfinite(e).all() and np.isfinite(i).all()):
                continue
            u = (e - i) / max(np.linalg.norm(e - i), 1e-6)
            gap = float(np.min(np.linalg.norm(uv - e, axis=1)))            # blob to the stalk's end, px
            beyond = float((centre_px - e) @ u)                            # the blob's middle past the end, px
            aside = abs(float(u[0] * (centre_px - e)[1] - u[1] * (centre_px - e)[0]))   # and off the line, px
            lost_px = cam.f * HEAD_GAP_MM / float(np.linalg.norm(c - cam.centre))      # the lifted end may be lost
            if gap <= 0.6 * across_px + lost_px and beyond >= -across_px and aside <= across_px + lost_px / 2:
                cands.append((gap + aside, e_i, c[:2]))
    if not cands:
        return None, None
    _, e_i, c = min(cands, key=lambda x: x[0])
    towards = d if e_i == 1 else -d
    start = a + towards * (float((c - a) @ towards) - HEAD_MM / 2)        # where the head begins on the stalk's line
    return {"centre": c, "start": start}, e_i


def _leaf_side(W, a, d, t):
    """Which end of the run (0 / 1) has the leaves (wide green points W near it), None when it is not clear."""
    if len(W) == 0:
        return None
    rel = W - a
    near = np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0]) < 70.0
    s = rel @ d
    n0 = int((near & (s > t[0] - 40) & (s < t[0] + LEAF_MM)).sum())
    n1 = int((near & (s < t[-1] + 40) & (s > t[-1] - LEAF_MM)).sum())
    if max(n0, n1) >= 20 and max(n0, n1) > 2.5 * max(1, min(n0, n1)):
        return 1 if n1 > n0 else 0
    return None


def _end_seen(img, cam, plane, end, out_dir, ref):
    """Does the stalk really end at `end` (going `out_dir`)? Just beyond it the bare table must be in the picture."""
    probes = np.array([_lift(end[:2] + out_dir * s, plane, 0.0) for s in (12.0, 20.0, 30.0)])
    uv = cam.project(probes)
    inside = cam.inside(uv, 3)
    if not inside.all():
        return False
    return bool(table_like(img, uv, ref).sum() >= 2)


def _confidence(seen, head_seen, end_seen, length_ok, oriented):
    c = 0.35 * min(1.0, seen["cover"] / 0.6) + 0.15 * min(1.0, seen["run_len"] / 150.0)
    c += 0.2 * head_seen + 0.1 * end_seen + 0.1 * length_ok + 0.1 * oriented
    c *= 1.0 if seen["rms"] < 3.0 else 0.7
    return float(round(min(1.0, c), 3))


def _refit(seen, t_lo, t_hi):
    """The line fitted again on the stalk seen between t_lo and t_hi along it (mm, seen's own line): the grippable part
    lies flat on the table, the part near the head is lifted by it and would bend the line. Updates seen."""
    a, d, P, band = seen["a"], seen["d"], seen["P"], seen["band"]
    rel = P - a
    t = rel @ d
    near = (np.abs(rel[:, 0] * d[1] - rel[:, 1] * d[0]) < 0.7 * band) & (t >= t_lo) & (t <= t_hi)
    if near.sum() < 10:
        return
    Q = P[near]
    c = Q.mean(0)
    d2 = np.linalg.svd(Q - c, full_matrices=False)[2][0]
    d2 = d2 if d2 @ d >= 0 else -d2
    if np.ptp(Q @ d2) < 0.5 * MIN_RUN_MM:
        return
    ends = [c + d2 * float((e - c) @ d2) for e in seen["ends"]]
    rel = Q - c
    seen.update(a=c, d=d2, ends=ends, rms=float(np.sqrt(np.mean((rel[:, 0] * d2[1] - rel[:, 1] * d2[0]) ** 2))))


def _t(seen, p):
    return float((np.asarray(p, float)[:2] - seen["a"]) @ seen["d"])


def find_rose(img, cam, depth=None, plane=None, fit_plane=True):
    """A rose on the table seen by any calibrated camera (Camera). RoseEstimate or None. The table plane: `plane`, else
    the taught one (TABLE_FILE), else fitted to the depth (fit_plane). Raises NoTablePlane when there is none."""
    if plane is None and not TABLE_FILE.exists() and depth is not None and fit_plane:
        plane = fit_table(cam, depth)
        if plane is None:
            raise NoTablePlane(f"{TABLE_FILE} missing and the depth shows too little of the table")
    plane = as_plane(plane)
    seen = _see(img, cam, plane, depth)
    if seen is None or seen["cover"] < MIN_FILL:
        return None
    a, d, ends = seen["a"], seen["d"], seen["ends"]
    notes = list(seen["notes"])
    oriented = True
    leaf = seen["leaf_side"]
    if seen["head_end_i"] is not None:
        hi = seen["head_end_i"]
        notes.append("head side: the head seen")
        if leaf is not None and leaf != hi:
            oriented = False
            notes.append("head side: the head and the leaves disagree")
    elif leaf is not None:
        hi = leaf
        notes.append("head side from the leaves")
        cut = [not cam.inside(cam.project([_lift(e + o * 15.0, seen["plane"], STALK_D_MM / 2)]), 3)[0]
               for e, o in ((ends[0], -d), (ends[1], d))]
        if cut[0] != cut[1] and (0 if cut[0] else 1) != leaf and \
                abs(_t(seen, ends[1]) - _t(seen, ends[0])) >= CUT_SURE_MM:
            oriented = False
            notes.append("head side: the leaves and the end out of the picture disagree")
    else:
        # neither: when one end runs out of the picture, the head is likely there, but a dull or washed out head in view
        # is missed too; only a long run (more than the free part could be) makes it sure
        cut = [not cam.inside(cam.project([_lift(e + o * 15.0, seen["plane"], STALK_D_MM / 2)]), 3)[0]
               for e, o in ((ends[0], -d), (ends[1], d))]
        if cut[0] != cut[1]:
            hi = 0 if cut[0] else 1
            run = abs(_t(seen, ends[1]) - _t(seen, ends[0]))
            if run >= CUT_SURE_MM:
                notes.append("head beyond the picture")
            else:
                oriented = False
                notes.append(f"head side guessed: beyond the picture ({run:.0f} mm seen)")
        else:
            hi = 1
            oriented = False
            notes.append("head side not seen")
    sign = 1 if hi == 1 else -1                               # +1: the head lies toward +d
    t_free = _t(seen, ends[1 - hi])
    t_far = t_free + sign * (GRIP_MM + 40.0)                  # the grippable part only: it lies flat on the table ...
    if seen["head"] is not None:                              # ... and not the last part before the head (lifted)
        t_lift = _t(seen, seen["head"]["start"]) - sign * HEAD_GAP_MM
        t_far = min(t_far, t_lift) if sign > 0 else max(t_far, t_lift)
    if sign * (t_far - t_free) >= MIN_RUN_MM:
        _refit(seen, *sorted((t_free - sign * 5.0, t_far)))
    a, d, ends = seen["a"], seen["d"], seen["ends"]
    towards = d if hi == 1 else -d
    head_run_end, free_run_end = ends[hi], ends[1 - hi]
    head_seen = seen["head"] is not None
    free_seen = _end_seen(img, cam, seen["plane"], free_run_end, -towards, seen["ref"])
    length_ok = False
    if head_seen:
        start = seen["head"]["start"]
        head_end = a + towards * float((start - a) @ towards)
        measured = float((head_end - free_run_end) @ towards)
        length_ok = free_seen and abs(measured - STALK_MM) <= LENGTH_TOL_MM[measured > STALK_MM]
        if free_seen and measured >= STALK_MM - LENGTH_TOL_MM[0]:
            free_end = free_run_end
        else:                                                 # the free end from the length
            if free_seen:
                notes.append(f"stalk seen {measured:.0f} mm, expected {STALK_MM:.0f}: free end from the length")
                free_seen = False
            free_end = head_end - towards * STALK_MM
    else:
        free_end = free_run_end
        head_end = free_end + towards * STALK_MM              # the head end from the length
        if not free_seen:
            notes.append("free end not seen")
    plane = seen["plane"]
    z = lambda xy, up: _lift(xy, plane, up)
    head_c = seen["head"]["centre"] if head_seen else head_end + towards * HEAD_MM / 2
    est = RoseEstimate(
        free_end=z(free_end, STALK_D_MM / 2), head_end=z(head_end, STALK_D_MM / 2),
        direction=np.array([towards[0], towards[1], 0.0]), head=z(head_c, HEAD_UP_MM),
        grip_to=z(free_end + towards * GRIP_MM, STALK_D_MM / 2),
        visible=(z(free_run_end, STALK_D_MM / 2), z(head_run_end, STALK_D_MM / 2)),
        table_z=plane_z(plane, free_end), confidence=0.0, head_seen=head_seen, free_end_seen=bool(free_seen),
        oriented=oriented, camera=cam.name, rms_mm=seen["rms"], notes=notes)
    est.confidence = _confidence(seen, head_seen, free_seen, length_ok, est.oriented)
    return est


def _table_points(cam, plane, depth):
    """on_table(uv, up_mm) as in _see: table points (Nx3) of pixels and which pass the work-area and depth checks."""
    def on_table(uv, up_mm):
        P = cam.to_plane(uv, plane, up_mm)
        ok = np.isfinite(P).all(1)
        ok &= (P[:, 0] > WORK_X_MM[0]) & (P[:, 0] < WORK_X_MM[1]) & (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])
        if depth is not None and len(uv):
            ui, vi = np.round(uv[:, 0]).astype(int), np.round(uv[:, 1]).astype(int)
            z = depth[np.clip(vi, 0, depth.shape[0] - 1), np.clip(ui, 0, depth.shape[1] - 1)].astype(float)
            D = cam.depth_points(uv, z)
            has = np.isfinite(D).all(1)
            up = (D[has] - plane[0]) @ plane[1]
            bad = np.zeros(len(uv), bool)
            bad[np.nonzero(has)[0]] = (up < ON_TABLE_MM[0]) | (up > ON_TABLE_MM[1])
            ok &= ~bad
        return P, ok
    return on_table


def red_heads(img, cam, plane=None, depth=None, rng=None):
    """Middles (x, y mm, arm base frame) of head-size red blobs lying on the table in a picture (BGR). A body camera
    needs its depth (only the table top where depth says it is: no flower elsewhere in the room). [] when none."""
    rng = rng or np.random.default_rng(RANSAC_SEED)
    plane = as_plane(plane)
    ref = table_colour(img, cam, plane)
    red, _, _ = colour_masks(img, ref)
    if cam.name != "wrist":
        if depth is None:
            return []
        region = depth_region(cam, depth, plane)
        if region is None or not region.any():
            return []
        red = red & region
    return [np.asarray(b["c"][:2], float) for b in _red_blobs(red, cam, plane, _table_points(cam, plane, depth), rng)]


def head_up_torso(frame, depth, centre, cam=None):
    """Is the rose's red head held up at `centre` (x, y, z mm, arm base frame: where the held head should be)? From a
    torso picture and its depth: red pixels whose depth points lie within HEAD_NEAR_MM of it. True / False; None when
    there is no picture or depth, or the camera does not see that point."""
    cam = cam or body_camera("torso")
    if cam is None or frame is None or depth is None:
        return None
    if not cam.inside(cam.project([centre]))[0]:
        return None
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    h_lo, h_hi, s_min, v_min = HEAD_RED_HSV
    red = ((hsv[..., 0] <= h_lo) | (hsv[..., 0] >= h_hi)) & (hsv[..., 1] >= s_min) & (hsv[..., 2] >= v_min)
    vs, us = np.nonzero(red[::2, ::2])
    if len(vs) == 0:
        return False
    vs, us = vs * 2, us * 2
    dh, dw = depth.shape[:2]
    ok = (vs < dh) & (us < dw)
    P = cam.depth_points(np.column_stack([us[ok], vs[ok]]).astype(float), depth[vs[ok], us[ok]].astype(float))
    d = np.linalg.norm(P - np.asarray(centre, float)[None, :3], axis=1)
    return bool(np.sum(np.isfinite(d) & (d <= HEAD_NEAR_MM)) >= HEAD_MIN_POINTS)


def head_side_torso(frame, depth, head_at, other_at, cam=None):
    """Which end of the held rose its red head is at, from a torso picture and its depth: "head" when the head is seen
    at `head_at` (where the plan puts it) and not at `other_at` (where it would be with the ends swapped), "other" for
    the reverse, None when neither or both, or the camera does not see them."""
    here = head_up_torso(frame, depth, head_at, cam)
    there = head_up_torso(frame, depth, other_at, cam)
    if here is None or there is None or here == there:
        return None
    return "head" if here else "other"


def heads_torso(frame, depth, cam=None, plane=None):
    """red_heads() of a torso picture with its depth."""
    cam = cam or body_camera("torso")
    if cam is None or frame is None or depth is None:
        return []
    return red_heads(frame, cam, plane, depth)


def heads_wrist(img, flange_pose, plane=None, calib=None):
    """red_heads() of a wrist picture (focus "table") taken at `flange_pose`."""
    if img is None:
        return []
    return red_heads(img, wrist_camera(flange_pose, calib, img), plane)


def find_rose_torso(frame, depth=None, cam=None, plane=None):
    """The rose from the torso camera's colour picture (BGR, as the camera service writes it) and its aligned depth (mm,
    or None). `cam`: a Camera (default: the torso camera's calibration). RoseEstimate in the arm base frame or None."""
    cam = cam or body_camera("torso")
    if cam is None or frame is None:
        return None
    return find_rose(frame, cam, depth, plane)


def find_rose_wrist(img, flange_pose, plane=None, calib=None):
    """The whole rose from a wrist camera picture (BGR, focus "table") at `flange_pose`, e.g. from the look pose over
    the near zone. RoseEstimate or None."""
    if img is None:
        return None
    return find_rose(img, wrist_camera(flange_pose, calib, img), None, plane)


def finger_mask(img, grow_px=0):
    """The finger tips in a wrist picture: the dark patches touching its bottom edge (FINGER_V, FINGER_MIN_PX), grown
    by `grow_px`. bool mask (all False when none)."""
    lab, keep = _finger_blobs(img)
    mask = np.isin(lab, keep).astype(np.uint8) if keep else np.zeros(lab.shape, np.uint8)
    if grow_px and keep:
        mask = cv2.dilate(mask, np.ones((2 * grow_px + 1, 2 * grow_px + 1), np.uint8))
    return mask > 0


def _finger_blobs(img):
    """(labels, [label of each finger tip]) of a wrist picture: dark patches touching the bottom edge, finger sized,
    in the picture's lower part."""
    v = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[..., 2]
    thr = min(FINGER_V, FINGER_REL * float(np.median(v)))
    dark = cv2.morphologyEx((v <= thr).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    h, w = dark.shape
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dark, 8)
    keep = [k for k in range(1, n) if FINGER_MIN_PX <= stats[k, cv2.CC_STAT_AREA] <= FINGER_MAX_SHARE * h * w and
            stats[k, cv2.CC_STAT_TOP] + stats[k, cv2.CC_STAT_HEIGHT] >= h and
            stats[k, cv2.CC_STAT_TOP] >= FINGER_TOP_MIN * h]
    return lab, keep


def finger_gap(img, flange_pose, tips_z, calib=None):
    """Where the open fingers' gap is, from a wrist picture (focus "table") at `flange_pose` with the finger tips in
    view at the bottom: the two dark fingers touching the bottom edge, their inner edges just below their tips,
    back-projected onto the horizontal plane at the tips' height `tips_z` (mm, base frame). {"centre": (x, y, z) mm,
    "width": mm} or None when the two fingers are not seen."""
    if img is None:
        return None
    cam = wrist_camera(flange_pose, calib, img)
    lab, fingers = _finger_blobs(img)
    h = lab.shape[0]
    if len(fingers) != 2:
        return None
    left, right = sorted(fingers, key=lambda k: np.nonzero(lab == k)[1].min())
    top = max(np.nonzero(lab == left)[0].min(), np.nonzero(lab == right)[0].min())
    rows, edges = [], []
    for y in range(top + FINGER_ROWS[0], min(h, top + FINGER_ROWS[1])):
        xl, xr = np.nonzero(lab[y] == left)[0], np.nonzero(lab[y] == right)[0]
        if len(xl) and len(xr) and xl.max() < xr.min():
            rows.append(y)
            edges.append((xl.max() + 0.5, xr.min() - 0.5))
    if not rows:
        return None
    y = float(np.median(rows))
    ul, ur = np.median(np.array(edges), axis=0)
    plane = (np.array([0.0, 0.0, float(tips_z)]), np.array([0.0, 0.0, 1.0]))
    P = cam.to_plane(np.array([[ul, y], [ur, y]]), plane)
    if not np.isfinite(P).all():
        return None
    width = float(np.linalg.norm(P[0] - P[1]))
    if not GAP_WIDTH_MM[0] <= width <= GAP_WIDTH_MM[1]:
        return None
    return {"centre": (P[0] + P[1]) / 2, "width": width}


def find_stalk_wrist(img, flange_pose, plane=None, calib=None, hint=None):
    """The stalk's axis on the table from a wrist camera picture (BGR, focus "table") taken at `flange_pose`
    (get_data's actual_position). `hint`: (x, y) mm near which the grasp is wanted (default: the picture's middle).
    StalkLine or None."""
    if img is None:
        return None
    cam = wrist_camera(flange_pose, calib, img)
    plane = as_plane(plane)
    seen = _see(img, cam, plane)
    if seen is None or seen["cover"] < MIN_FILL:
        return None
    if hint is None:
        w, h = cam.size
        hint = cam.to_plane([[w / 2, h / 2]], plane, STALK_D_MM / 2)[0][:2]
    t_hint = _t(seen, hint)
    _refit(seen, t_hint - LOCAL_MM, t_hint + LOCAL_MM)       # the line where the fingers will close
    a, d, ends = seen["a"], seen["d"], seen["ends"]
    toward_head, head = None, None
    hi = seen["head_end_i"] if seen["head_end_i"] is not None else seen["leaf_side"]
    if hi is not None:
        toward_head = True
        if hi == 0:
            d, ends = -d, ends[::-1]
    if seen["head"] is not None:
        head = _lift(seen["head"]["centre"], plane, HEAD_UP_MM)
    s = float((np.asarray(hint, float)[:2] - a) @ d)
    s0, s1 = sorted(float((e - a) @ d) for e in ends)
    s = min(max(s, s0), s1)
    z = lambda xy: _lift(xy, plane, STALK_D_MM / 2)
    point = z(a + d * s)
    line = StalkLine(point=point, direction=np.array([d[0], d[1], 0.0]), ends=(z(ends[0]), z(ends[1])),
                     toward_head=toward_head, width_mm=seen["width_mm"], rms_mm=seen["rms"], confidence=0.0,
                     z=float(point[2]), head=head, notes=seen["notes"])
    line.confidence = _confidence(seen, head is not None, False, True, toward_head is not None)
    return line


# ==================================================================================================== in the hand
def in_hand(img_grip, stage="lift"):
    """Is the stalk between the fingers? From a wrist camera picture at focus "grip": the held stalk is a green band
    from the top to the bottom of the fingers' columns, evenly as wide as a stalk held there. True / False; None only
    when the picture says nothing (dark, flat). `stage`: "lift" (40 mm up, the default), "high" (120 mm and more over
    the table) or "offer" (held out, no table below): the least width (GRIP_MIN_WIDTH)."""
    if img_grip is None or img_grip.size == 0:
        return None
    grey = cv2.cvtColor(img_grip, cv2.COLOR_BGR2GRAY)
    if grey.mean() < DARK_V or grey.std() < FLAT_STD:
        return None
    small = cv2.resize(img_grip, (320, int(320 * img_grip.shape[0] / img_grip.shape[1])), interpolation=cv2.INTER_AREA)
    _, green, _ = colour_masks(small)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    green &= (hue >= GRIP_H[0]) & (hue <= GRIP_H[1]) & (sat >= GRIP_S) & (val >= GRIP_V)
    green |= (hue >= GRIP_HUE[0]) & (hue <= GRIP_HUE[1]) & (sat >= GRIP_HUE_S) & (val >= GRIP_HUE_V)
    min_w = GRIP_MIN_WIDTH.get(stage, GRIP_WIDTH[0])
    green = cv2.morphologyEx(green.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    green = cv2.morphologyEx(green, cv2.MORPH_CLOSE, np.ones((7, 3), np.uint8))       # knots' shine, seams
    h, w = green.shape
    n, lab, stats, _ = cv2.connectedComponentsWithStats(green, 8)
    for k in range(1, n):
        if stats[k, cv2.CC_STAT_HEIGHT] < GRIP_ROWS * h:
            continue
        ys, xs = np.nonzero(lab == k)
        rows = np.unique(ys)
        if len(rows) < GRIP_ROWS * h:
            continue
        widths = np.bincount(ys, minlength=h)[rows] / w
        centres = np.bincount(ys, weights=xs, minlength=h)[rows] / np.bincount(ys, minlength=h)[rows] / w
        w25, w50, w75 = np.percentile(widths, [25, 50, 75])
        c5, c50, c95 = np.percentile(centres, [5, 50, 95])
        if not GRIP_CENTRE[0] <= c50 <= GRIP_CENTRE[1] or c5 < GRIP_BAND_X[0] or c95 > GRIP_BAND_X[1]:
            continue                                  # not where the fingers hold it
        if not min_w <= w50 <= GRIP_WIDTH[1] or w75 > GRIP_WIDTH[1] or w75 > GRIP_EVEN * w25:
            continue                                  # too thin (further away), too wide or uneven (a leaf)
        return True
    return False


# ================================================================================================== after a release
def rose_on_table(img, depth=None, cam=None, flange_pose=None, calib=None, plane=None, min_confidence=0.35):
    """Is a rose lying on the table in this picture? True / False, None when the picture cannot tell (no table seen).
    Torso / head: give `cam` (default torso) and the depth if there is one; wrist: give `flange_pose`."""
    if img is None:
        return None
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if grey.mean() < DARK_V or grey.std() < FLAT_STD:
        return None
    if flange_pose is not None:
        cam = wrist_camera(flange_pose, calib, img)
        depth = None
    cam = cam or body_camera("torso")
    if cam is None:
        return None
    est = find_rose(img, cam, depth, plane)
    if est is not None and est.confidence >= min_confidence:
        return True
    # no rose: only a "no" when a good part of the picture is bare table
    plane = as_plane(plane)
    h, w = img.shape[:2]
    vs, us = np.mgrid[0:h:16, 0:w:16]
    uv = np.column_stack([us.ravel(), vs.ravel()]).astype(float)
    P = cam.to_plane(uv, plane)
    ok = np.isfinite(P).all(1) & (P[:, 0] > WORK_X_MM[0]) & (P[:, 0] < WORK_X_MM[1]) & \
        (P[:, 1] > WORK_Y_MM[0]) & (P[:, 1] < WORK_Y_MM[1])
    ref = table_colour(img, cam, plane)
    if ref.mean() < TABLE_MIN_V:                              # what passes for the table is too dark to be it
        return None
    table = table_like(img, uv[ok], ref).sum() if ok.any() else 0
    return False if table >= 0.1 * len(uv) else None


def rose_moved(before, after, mm=40.0):
    """Two RoseEstimates (or None): did the rose move or go? True / False."""
    if before is None or after is None:
        return (before is None) != (after is None)
    return bool(np.linalg.norm(before.free_end[:2] - after.free_end[:2]) > mm or
                np.linalg.norm(before.head_end[:2] - after.head_end[:2]) > mm)


def rose_now(camera="torso"):
    """The rose now from the torso or head camera (read only: the camera service's newest picture and depth)."""
    from vision import camview
    camview.want(camera)
    img = cv2.imread(str(camview.raw_path(camera)))
    cam = body_camera(camera)
    if img is None or cam is None:
        return None
    return find_rose(img, cam, camview.depth(camera, max_age=3.0))


# ==================================================================================================== the person
def nearest_person(dets, now=None, fresh_s=PERSON_FRESH_S, max_m=None, waist=None, intrinsics=None):
    """The nearest person in camera service detections {camera: det dict}: dict(bearing_deg, distance_m, camera,
    position_mm, base_bearing_deg) or None. bearing: deg from the waist's front, + to the left (the robot's own
    frame); base_bearing adds the waist's turn (from the AGV base's front): the head's detections carry it
    (head_pose), for the torso give `waist` (deg); None when it is not known. chest_mm: the person's chest in the arm
    base frame from the torso camera's box and depth (_chest_mm; `intrinsics` default the camera service's), or None."""
    now = time.time() if now is None else now
    best = None
    for cam, d in dets.items():
        if not d or now - d.get("time", 0) > fresh_s:
            continue
        for p in d.get("people", []):
            dist = p.get("distance_m")
            if dist is None or (max_m is not None and dist > max_m):
                continue
            if best is None or dist < best[0]:
                pose = d.get("head_pose")
                turn = pose[1] if pose and pose[1] is not None else waist
                best = (dist, float(p["angle_deg"]), cam, None if turn is None else float(turn), p.get("box"))
    if best is None:
        return None
    dist, bearing, cam, waist, box = best
    a = math.radians(bearing)
    origin = _camera_origin(cam)
    pos = origin + np.array([-math.sin(a), math.cos(a), 0.0]) * dist * 1000.0     # base x right, y forward
    chest = _chest_mm(cam, box, dist, intrinsics)
    return {"bearing_deg": round(bearing, 1), "distance_m": round(dist, 2), "camera": cam,
            "position_mm": [round(float(v)) for v in pos], "base_bearing_deg": None if waist is None else round(bearing + waist, 1),
            "chest_mm": None if chest is None else [round(float(v)) for v in chest]}


CHEST_ROW = 0.375            # the person box's row (from its top) at the middle of the patch camview's distance is read on


def _chest_mm(cam, box, dist_m, intrinsics=None):
    """The person's chest (mm, arm base frame): the torso camera's pixel at the middle of the depth patch the person's
    distance was read on (camview: the box's centre half across, its second quarter down), at that depth. None for the
    head camera, without a box or an intrinsics file, or when the box's top touches the picture's edge (the head is cut
    off: that row is not the chest)."""
    if cam != "torso" or box is None or dist_m is None:
        return None
    try:
        K = intrinsics or __import__("vision.camview", fromlist=["intrinsics"]).intrinsics(cam)
        if not K:
            return None
        x1, y1, x2, y2 = (float(v) for v in box)
        if y1 <= 2.0:
            return None
        u, v, z = (x1 + x2) / 2, y1 + CHEST_ROW * (y2 - y1), dist_m * 1000.0
        p = np.array([(u - K["cx"]) / K["fx"] * z, (v - K["cy"]) / K["fy"] * z, z, 1.0])
        T = np.array(json.loads((ROOT / "data" / "camera_extrinsics.json").read_text())["T_base_cam"], float)
        return (T @ p)[:3]
    except Exception:
        return None


def _camera_origin(cam):
    """Where a body camera sits in the arm base frame (mm): the torso camera's calibration, the head's turning
    centre."""
    try:
        if cam == "head":
            from vision import head_cam
            c = head_cam.head_centre()
            if c is not None:
                return np.array([c[0], c[1], c[2]], float)
        T = json.loads((ROOT / "data" / "camera_extrinsics.json").read_text())["T_base_cam"]
        return np.array(T, float)[:3, 3]
    except Exception:
        return np.zeros(3)


def person_direction(max_m=None, fresh_s=PERSON_FRESH_S):
    """The nearest person either body camera sees now (the camera service's detections), see nearest_person; None
    when nobody is seen."""
    from vision import camview
    dets = {}
    for cam in PERSON_CAMERAS:
        try:
            dets[cam] = json.loads(camview.det_path(cam).read_text())
        except (FileNotFoundError, ValueError):
            pass
    try:
        from robot import head
        waist = float(head.status()[1])                       # a status read, no motion
    except Exception:
        waist = None
    return nearest_person(dets, fresh_s=fresh_s, max_m=max_m, waist=waist)


# ==================================================================================================== look pose
def look_camera_ok(cam, plane=None, margin=LOOK_MARGIN_PX):
    """The near zone's corners all inside the picture of `cam` (with margin), and the smallest margin in px. `plane`:
    default the level table at TABLE_Z_MM (planning only)."""
    plane = as_plane(TABLE_Z_MM if plane is None else plane)
    corners = np.array([_lift((x, y), plane, 0.0) for x in NEAR_ZONE_X for y in NEAR_ZONE_Y])
    uv = cam.project(corners)
    if not np.isfinite(uv).all():
        return False, -1e9
    w, h = cam.size
    m = float(min(uv[:, 0].min(), uv[:, 1].min(), w - 1 - uv[:, 0].max(), h - 1 - uv[:, 1].max()))
    return m >= margin, m


def plan_look(calib=None, plane=None, heights=range(280, 560, 20), yaws=range(0, 360, 5),
              tilts=(-20, -10, 0, 10, 20, 30), controller=False):
    """A flange pose from which the wrist camera sees the whole near zone, reachable within the joint limits (offline
    IK from the taught poses' configurations, the controller's kine_inverse confirms the best when `controller`).
    (flange pose, joints, picture margin px) or None. Pure calculation: nothing moves."""
    from robot import kinematics, motion
    from vision import calib as vcalib
    from vision import wrist_cam
    calib = calib or wrist_cam.load_calib()
    plane = as_plane(plane)
    taught = motion.poses()
    seeds = [taught[n] for n in ("ready", "look", "give", "carry") if n in taught]
    seeds += [[j[0], j[1], j[2], j[3] + 180.0, -j[4], j[5] + 180.0] for j in list(seeds)]
    centre = _lift(((NEAR_ZONE_X[0] + NEAR_ZONE_X[1]) / 2, (NEAR_ZONE_Y[0] + NEAR_ZONE_Y[1]) / 2), plane, 0.0)
    X_inv = np.linalg.inv(calib.T_flange_cam)
    tips = np.array([1.0, 1.0, 122.0])                       # closed finger tips on the flange (data/flower_tips.json)
    found = []
    for tilt in tilts:
        for yaw in yaws:
            # camera: optical axis down, tilted `tilt` toward the robot, picture's x along `yaw`
            Rz = vcalib.rpy_matrix(0, 0, yaw)
            R_down = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], float)    # x right, y toward the robot, z down
            R_tilt = vcalib.rpy_matrix(tilt, 0, 0)
            R = Rz @ R_tilt @ R_down
            for hgt in heights:
                T_cam = np.eye(4)
                T_cam[:3, :3] = R
                T_cam[:3, 3] = centre - R[:, 2] * hgt
                cam = Camera(calib.K, calib.dist, T_cam, calib.size, "wrist")
                ok, margin = look_camera_ok(cam, plane)
                if not ok:
                    continue
                F = T_cam @ X_inv
                tip_z = (F[:3, :3] @ tips + F[:3, 3])[2]
                if tip_z - plane_z(plane, F[:2, 3]) < LOOK_TIPS_UP_MM or F[1, 3] < LOOK_MIN_Y_MM:
                    continue
                pose = list(F[:3, 3]) + _rpy_of(F[:3, :3])
                for seed in seeds:
                    j = kinematics.ik(pose, seed)
                    if j is None:
                        continue
                    j = motion.nearest(j, seed)
                    try:
                        motion.check(j)
                    except motion.MotionError:
                        continue
                    if abs(j[4]) < 10.0:                      # near J5 = 0 the wrist swings round
                        continue
                    travel = max(abs(a - b) for a, b in zip(j, taught.get(LOOK_FROM, seed)))
                    found.append((margin - LOOK_TRAVEL_PX * travel, pose, j, margin, hgt, yaw, tilt))
                break                                         # the lowest height that sees the zone is enough
    if not found:
        return None
    found.sort(key=lambda r: -r[0])
    for _, pose, j, margin, hgt, yaw, tilt in found[:10]:
        if controller and not _controller_agrees(pose, j):
            continue
        return [round(float(v), 2) for v in pose], [round(float(v), 2) for v in j], round(margin, 1)
    return None


def _rpy_of(R):
    return [math.degrees(math.atan2(R[2, 1], R[2, 2])), math.degrees(math.asin(-max(-1.0, min(1.0, R[2, 0])))),
            math.degrees(math.atan2(R[1, 0], R[0, 0]))]


def _controller_agrees(pose, joints, tol_deg=2.0):
    """The controller's own kine_inverse (a query, no motion) gives the same joints."""
    from robot import arm, motion
    for _ in range(4):
        try:
            r = arm.cmd("kine_inverse", jointPosition=[float(v) for v in joints], cartPosition=[float(v) for v in pose])
        except (ConnectionError, OSError):
            time.sleep(0.3)
            continue
        if r.get("errorCode") == "0" and "jointPosition" in r:
            j = motion.nearest(r["jointPosition"][:6], joints)
            return max(abs(a - b) for a, b in zip(j, joints)) <= tol_deg
        if r.get("errorCode") not in (None, "0"):
            return False
        time.sleep(0.3)
    return False


# ==================================================================================================== CLI
def _draw(img, cam, est):
    out = img.copy()
    if est is None:
        return out
    if isinstance(est, RoseEstimate):
        pts = [est.free_end, est.grip_to, est.head_end, est.head]
        colours = [(255, 0, 255), (0, 255, 255), (0, 128, 255), (0, 0, 255)]
        uv = cam.project(np.array(pts))
        seg = cam.project(np.array(list(est.visible)))
    else:
        uv = cam.project(np.array([est.point]))
        colours = [(255, 0, 255)]
        seg = cam.project(np.array(list(est.ends)))
    if np.isfinite(seg).all():
        cv2.line(out, tuple(int(v) for v in seg[0]), tuple(int(v) for v in seg[1]), (255, 255, 0), 1, cv2.LINE_AA)
    for p, c in zip(uv, colours):
        if np.isfinite(p).all() and cam.inside(p):
            cv2.circle(out, (int(p[0]), int(p[1])), 6, c, 2)
    return out


if __name__ == "__main__":
    args = sys.argv[1:]
    what = args[0] if args else "torso"
    if what in ("torso", "head"):
        est = rose_now(what)
        print(json.dumps(est.to_dict() if est else None, indent=1))
        from vision import camview
        img, cam = cv2.imread(str(camview.raw_path(what))), body_camera(what)
        if img is not None and cam is not None:
            (ROOT / "logs").mkdir(exist_ok=True)
            cv2.imwrite(str(ROOT / "logs" / f"flower_{what}.jpg"), _draw(img, cam, est))
    elif what == "file":
        img = cv2.imread(args[1])
        cam = body_camera(args[2] if len(args) > 2 else "torso")
        est = find_rose(img, cam)
        print(json.dumps(est.to_dict() if est else None, indent=1))
        cv2.imwrite(str(ROOT / "logs" / "flower_file.jpg"), _draw(img, cam, est))
    elif what == "wrist":
        from vision import wrist_cam
        pose = [float(v) for v in args[1:7]]
        with wrist_cam.WristCam("table") as wc:
            img = wc.read()
        line = find_stalk_wrist(img, pose)
        print(json.dumps(line.to_dict() if line else None, indent=1))
        cv2.imwrite(str(ROOT / "logs" / "flower_wrist.jpg"), _draw(img, wrist_camera(pose), line))
    elif what == "person":
        print(person_direction())
    elif what == "look":
        print(plan_look(controller="--controller" in args))

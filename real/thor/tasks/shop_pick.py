"""Taking a shop product off the shelf and putting it down on the counter table (owner 12-23).

The grasp is taught once, by the owner's hand: the hand open around a product on the shelf, the cameras having
found the product first. Every pick then puts the hand the same way around the product where the cameras find it,
turned about the vertical with the shelf:

    shop_look --joint--> before it (fingertips OUT_CLEAR_MM in front of the lip, at the grasp height)
              --the hand camera centres it, up to CENTRE_TRIES small moves sideways--> straight in (IN_MM_S)
              --close--> straight up LIFT_CLEAR_MM --> straight back out_mm (no turn, no raise, nothing sideways:
              products stand 3-4 deep, the hand goes deeper for each next one) --the base backs slowly to where
              it stood at the store marker--> --joint, slow--> shop_carry

    shop_carry --joint, slow--> over the spot --down--> open --straight back--> up --> look -> wave_start

The fingers hold the product as it stood, so it stays upright in shop_carry (the cup checks of manipulation/
arm_route.py use a cup's axis and would refuse these moves: the product's own axis is checked here, LEAN_DEG).
The new gripper tells nothing about its fingers (robot/gripper.py FITTED False): the torso camera checks that the
product left the shelf.

    python tasks/shop_pick.py mark soymilk    # the torso camera finds the product (or: mark soymilk 0, its thing)
    python tasks/shop_pick.py teach           # the hand is now open around it (owner): the grasp kept
    python tasks/shop_pick.py bias            # from the taught grasp straight back, the hand camera's centre kept
    python tasks/shop_pick.py reach -213      # where a level hand holds a product at that grasp height
    python tasks/shop_pick.py show            # what is taught
"""
import json
import math
import sys
import threading
import time
from pathlib import Path

import numpy as np

from manipulation import arm_route, skills
from robot import agv, gripper, motion
from tasks import fetch
from vision import calib, products

ROOT = Path(__file__).resolve().parents[1]      # the project folder
TEACH_FILE = ROOT / "data" / "shop_grasp_teach.json"
MARK_FILE = ROOT / "data" / "shop_grasp_mark.json"
POINTS_FILE = ROOT / "data" / "shop_grasps.json"   # more grasps taught by hand, one per place on the shelf (12-24)
SLOTS = ("left", "middle", "right")
CARRY_POSE = "shop_carry"    # the app pose a held product drives in (owner 12-23: look with the wrist turned, the
                             # product stands upright there; from shop_look one joint move, 19 deg at most on the way)
UP_POSE = "wave_start"       # the empty arm after the product is down (tasks/shop.py drives in it)
IN_MM_S = 20.0               # mm/s the open hand goes in around the product (slow: 4.5 mm of room each side)
MOVE_SPEED = "slow"          # every other move of a pick or a put down, joint and straight
CARRY_SPEED = "carry"        # ... but the moves away from the shelf and the table (owner, 12-29: faster)
LEAN_DEG = 25.0              # deg the held product's axis may lean on a move (sealed cans and cartons; a cup: 15)
LINE_STEPS = 10              # points a straight move is checked at (IK, joint jumps, lean, head)
LINE_STEP_DEG = 25.0         # ... no joint turning more than this between two
CENTRE_LOOKS = 2             # pictures from one place before the product counts as not seen
CENTRE_TRIES = 3             # hand camera looks (and moves sideways) at most before going in
CENTRE_TOL_MM = 2.0          # sideways off by this little: in
STILL_FRONT_MM = 5.0         # a thing's front this much before the grasp point after the pick: the product is still there
CENTRE_SEEN_MAX_MM = 100.0   # mm; with the product's colour checked a larger error is still it (12-23: 80 mm off
                             # after the base came closer); the hand moves sideways in front of the lip
CENTRE_MAX_MM = 40.0         # mm; a larger error is no product seen (12-23: 20 refused a carton half behind a finger in
                             # the look before; the hand moves sideways only in front of the lip, out_mm)
BOTTOM_MM = products.LIP_HEIGHT_MM + products.GRASP_ABOVE_LIP_MM   # a held product's bottom below the grasp point
                             # (it stands on the tray, the lip's height under the lip's top edge)
DOWN_MM_S = 25.0             # mm/s from over the spot down onto the table
PLACE_EXTRA_MM = -10.0       # put down this much above the table, every product the same: the fingers hold each as high above its
                             # bottom (owner, 12-30: from -7.0 the soymilk stood well and still fell a little: 3 mm lower)
PLACE_ABOVE_MM = (200.0, 170.0)   # the hand comes over the spot this high (the first that is in reach), then straight down: what is
                             # held passes over the products put down before (up to 140 mm tall; at 45 the soymilk's bottom
                             # went 70 mm over the table and threw them over, owner 12-30)
PLACE_SLOW_MM = 45.0         # ... fast down to this far over it
PLACE_FAST_MM_S = 100.0
SETTLE_S = 0.5               # s after a move before a hand camera picture (as tasks/shop.py HAND_SETTLE_S)
PLACE_GOAL_MM = (-70.0, 630.0)   # the base brings the table spot here (arm frame): a level hand reaches a table
                             # this low only near it (offline, a 230 mm grasp offset: x -140 yes, -160 no; fetch's
                             # PLACE_GOAL for cups, (-160, 670), is out of reach). Check again once taught: reach
PLACE_BODY_MM = 40.0         # no part of the arm nearer than this to Lumi's own body on the put down (at (-70, 645): 80 mm;
                             # 45 mm nearer in 43 mm; the hand comes back toward the body after letting go)
CHECK_FROM_DEG = 100.0        # the arm this near shop_carry is out of the way of what the torso camera sees of the shelf
LEAVE_UP_MM = 60.0            # after letting go and backing off: straight up this much before the way home

NOT_TAUGHT = ("I haven't learned how to hold the shop products yet.", "아직 상품 잡는 법을 배우지 못했어요.")
UNSAFE = ("I can't move my arm there safely.", "팔을 거기로 안전하게 움직일 수 없어요.")
LOST = ("I can't see the {en} well enough with my hand camera to take it.",
        "손 카메라로 {ko}가 잘 보이지 않아서 집을 수 없어요.")
MISSED = ("I didn't get hold of the {en}.", "{ko}를 잡지 못했어요.")
NO_TABLE = ("I can't find a free spot on the table.", "테이블에 놓을 자리를 찾을 수 없어요.")


def log(*a):
    fetch.log(*a)


# ---------- what is taught ----------
_active = None              # the grasp an order uses now (use()), None: the first taught one (TEACH_FILE)


def taught():
    """{"flange", "joints", "grasp_mm", "dir", "offset_mm", "yaw_deg", "bias_px"?, "product", "time", "slot"?} or
    None: the grasp chosen by use(), else the first one taught."""
    if _active is not None:
        return _active
    return first_taught()


def first_taught():
    try:
        return json.loads(TEACH_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return None


def points():
    """{slot: grasp} taught by teach(slot), {} when none."""
    try:
        return json.loads(POINTS_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def nearest(g, first=None, more=None):
    """The taught grasp whose grasp point is nearest `g` (arm frame mm): the base then moves least and the hand goes
    the way the owner showed for that place. Without its own bias_px a point takes the first grasp's. None when
    nothing is taught."""
    first = first_taught() if first is None else first
    more = points() if more is None else more
    cands = ([first] if first else []) + list(more.values())
    if not cands:
        return None
    t = min(cands, key=lambda c: float(np.linalg.norm(np.asarray(c["grasp_mm"][:2], float) - np.asarray(g[:2], float))))
    if "bias_px" not in t and first and "bias_px" in first:
        t = dict(t, bias_px=first["bias_px"])
    return t


def use(t):
    """The grasp the order uses from now (nearest()), None: back to the first taught."""
    global _active
    _active = t


def _need():
    t = taught()
    if t is None:
        raise fetch.FetchError(*NOT_TAUGHT)
    return t


def _dir(sup):
    d = np.array(sup["dir"][:2], float)
    return d / np.linalg.norm(d)


def _yaw(d):
    return math.degrees(math.atan2(d[1], d[0]))


def _rz(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def grasp_offset(flange, grasp):
    """The grasp point in the flange frame (mm) for a hand at `flange` [x, y, z, rx, ry, rz] around `grasp` [x, y, z]."""
    R = calib.rpy_matrix(*flange[3:])
    return R.T @ (np.asarray(grasp, float) - np.asarray(flange[:3], float))


def hand_rotation(d, t=None):
    """The flange rotation of the taught grasp turned about the vertical from the taught shelf's direction to `d`."""
    t = t or _need()
    return _rz(_yaw(d) - t["yaw_deg"]) @ calib.rpy_matrix(*t["flange"][3:])


def flange_at(g, d, t=None):
    """The flange pose [x, y, z, rx, ry, rz] holding a product's grasp point `g` the taught way, facing along `d`."""
    t = t or _need()
    R = hand_rotation(d, t)
    f = np.asarray(g, float) - R @ np.asarray(t["offset_mm"], float)
    return [float(v) for v in f] + [float(v) for v in skills.rpy_of(R)]


def product_axis(t=None):
    """A held product's upright axis in the flange frame (the taught grasp holds it standing)."""
    t = t or _need()
    return calib.rpy_matrix(*t["flange"][3:]).T @ np.array([0.0, 0.0, 1.0])


def tip_beyond(t):
    """mm the fingertips are past the grasp point of the taught grasp `t`, along the fingers: from the fingers' measured
    length (a grasp taught with shorter fingers put the tips 4 cm too near, 2026-12-29)."""
    return max(products.TIP_BEYOND_GRASP_MM, products.TIP_FLANGE_MM - float(t["offset_mm"][2]))


def tips(flange, t=None):
    """Where the fingertips are (mm, arm frame) with the flange at `flange`: tip_beyond() past the taught
    grasp point along the fingers (the flange's z axis)."""
    t = t or _need()
    R = calib.rpy_matrix(*flange[3:])
    return np.asarray(flange[:3], float) + R @ (np.asarray(t["offset_mm"], float)
                                                 + [0.0, 0.0, tip_beyond(t)])


SHELF_FRONT_MM = 10.0        # on every arm move by the shelf the fingertips and the grasp point stay this far in front
SHELF_OVER_MM = 90.0         # of the lip's front, or this high over its top (over the products: the can's and the
                             # carton's tops ~20 mm over it, the bottle's ~70; shop_look holds the fingers ~115 over it)
TIPS_OVER_LIP_MM = 30.0      # at shop_look the fingertips reach at most this far past the lip's front (owner 12-23:
                             # lowered near the shelf the hand touched it and the cans)


def shelf_problem(js, sup, t=None):
    """None when along the joint moves js[0] -> js[1] -> ... (J1 / J4 / J6 nearest, 21 points each) the fingertips
    and the grasp point stay SHELF_FRONT_MM in front of the lip `sup` or SHELF_OVER_MM over it; else why not."""
    t = t or _need()
    d, off = _dir(sup), np.asarray(t["offset_mm"], float)
    for a, b in zip(js, js[1:]):
        a = np.array(a, float)
        b = np.array(motion.nearest(list(b), list(a)), float)
        for k in range(21):
            f = _fk(a + (b - a) * k / 20)
            grasp = np.asarray(f[:3], float) + calib.rpy_matrix(*f[3:]) @ off
            for name, pt in (("fingertips", tips(f, t)), ("hand", grasp)):
                past = float(pt[:2] @ d - sup["near_mm"])
                if past > -SHELF_FRONT_MM and pt[2] < sup["z_mm"] + SHELF_OVER_MM:
                    return f"the {name} {past:+.0f} mm past the lip's front, {pt[2] - sup['z_mm']:.0f} mm over it"
    return None


SAME_PLACE_MM, SAME_TURN_DEG = 20.0, 1.0   # a shelf seen before is still there with the base and the waist this near
_lip = None                  # (the lip seen last, the base's pose, the waist) in this process


def _stand():
    from robot import agv
    return agv.pose(), fetch._waist_turn()


def remember_lip(sup):
    global _lip
    try:
        _lip = (dict(sup), *_stand())
    except Exception as e:
        log(f"shop pick: the shelf's place not kept: {e}")


SHELF_MARKER = "store"        # the shelf stands in front of this marker ...
SHELF_FAR_M = 1.5            # ... and is out of the arm's reach this far from it


def lip_here():
    """The shelf's lip in front of Lumi: seen now, else (the arm in the camera's view) as seen last from this very
    place; None when there is none."""
    shelf = agv.marker_xy(SHELF_MARKER)
    if shelf is not None:
        x, y, _th = _stand()[0]
        if np.hypot(x - shelf[0], y - shelf[1]) > SHELF_FAR_M:      # no shelf anywhere near: no look (12-30: 5 s of looking
            return None                                             # before every arm pose from the app, at home too)
    try:
        products.lip_now(products.taught()["shelf"])         # keeps what it sees (remember_lip)
    except products.ProductError:
        pass
    if _lip is None:
        return None
    sup, (x, y, th), waist = _lip
    (x1, y1, th1), waist1 = _stand()
    turned_by = abs((np.degrees(th1 - th) + 180.0) % 360.0 - 180.0)
    same = np.hypot(x1 - x, y1 - y) * 1000.0 <= SAME_PLACE_MM and max(turned_by, abs(waist1 - waist)) <= SAME_TURN_DEG
    return sup if same else None


def way_by_shelf(js, sup):
    """arm_route.in_the_way: why the joint moves `js` must not run by the shelf `sup`; None without a shelf."""
    return None if sup is None or taught() is None else shelf_problem(js, sup)


def look_problem(seq, now, sup):
    """Why the way `seq` (arm_route.plan_saved to shop_look, from the joints `now`) must not run by the shelf
    `sup`, None when it may (no taught grasp: nothing checked)."""
    t = taught()
    if t is None or not seq:
        return None
    clear = look_clearance(sup, t)
    if clear is not None and clear < -TIPS_OVER_LIP_MM:
        return f"at shop_look the fingertips would reach {-clear:.0f} mm past the lip's front"
    return shelf_problem([now] + [j for _, j in seq], sup, t)


def look_clearance(sup, t=None):
    """mm the fingertips stay in front of the lip's front (along the shelf) with the arm at shop_look from here;
    None when nothing is taught."""
    t = t or taught()
    if t is None or sup.get("kind") != "lip":
        return None
    look = _fk(motion.saved_poses()[products.HAND_POSE])
    return float(sup["near_mm"] - tips(look, t)[:2] @ _dir(sup))


def elbow_left(g, sup, start, others=(), product=None):
    """deg the elbow (J3) stays bent at least while the product at `g` is taken, lifted and drawn back: how far the arm
    is from fully stretched. None when it can't be taken from here."""
    if taught() is None:
        return None
    try:
        plan = pick_plan(g, sup, start, others, product)
    except fetch.FetchError:
        return None
    return min(abs(plan["joints"][k][2]) for k in ("grasp", "up"))


def can_pick(g, sup, start, others=(), product=None):
    """True when the pick's moves for the grasp point `g` pass from the joints `start`, from any of TURNS_DEG (nothing
    moves)."""
    try:
        pick_plan(g, sup, start, others, product)
        return True
    except fetch.FetchError:
        return False


def grasp_point(hit, sup):
    """Where the hand holds the product (mm, arm frame): its middle (SHALLOW_MM before it), GRASP_ABOVE_LIP_MM above the lip. A place seen
    by the hand camera alone is its front: half its width further in."""
    xy = np.array(hit["centre_mm"][:2], float)
    if hit.get("by") == "hand":
        xy = xy + _dir(sup) * products.TRUE_WIDTH_MM.get(hit.get("id"), hit.get("width_mm", 50.0)) / 2
    xy = xy - _dir(sup) * products.SHALLOW_MM.get(hit.get("id"), 0.0)
    return np.array([*xy, sup["z_mm"] + products.GRASP_ABOVE_LIP_MM])


# ---------- checks (nothing moves) ----------
def _fk(j):
    return skills._ask("kine_forward", jointPosition=[float(v) for v in j])["cartPosition"]


def _lean(R, axis):
    return math.degrees(math.acos(float(np.clip((R @ axis)[2], -1.0, 1.0))))


def joint_move(j0, j1, holding=False):
    """The joint target of the move j0 -> j1 (J1 / J4 / J6 nearest), checked: head, dip, travel (arm_route), and
    with a product held its lean at every point. fetch.FetchError when it must not run."""
    try:
        j1 = arm_route.check_moves(j0, [j1])[0]
    except arm_route.RouteError as e:
        raise fetch.FetchError(*e.args) from e
    if holding:
        axis, a, b = product_axis(), np.array(j0, float), np.array(j1, float)
        worst = max(_lean(calib.rpy_matrix(*_fk(a + (b - a) * k / 20)[3:]), axis) for k in range(21))
        if worst > LEAN_DEG:
            log(f"shop pick: the joint move would lean the product {worst:.0f} deg")
            raise fetch.FetchError(*UNSAFE)
    return j1


def line(c0, j0, c1, holding=False, label="line"):
    """Joints along the straight flange move c0 (joints j0) -> c1 at LINE_STEPS points, checked: IK, joint jumps,
    the head, and with a product held its lean. fetch.FetchError when it must not run."""
    c0, c1 = np.array(c0, float), np.array(c1, float)
    dc = c1 - c0
    dc[3:] = (dc[3:] + 180.0) % 360.0 - 180.0
    rows = skills.ik_chain([(f"{label} {k}", [float(v) for v in c0 + dc * k / LINE_STEPS])
                            for k in range(1, LINE_STEPS + 1)], j0)
    if rows[-1][3]:
        log(f"shop pick: straight move {label} refused at {rows[-1][0]}: {rows[-1][3]}")
        raise fetch.FetchError(*UNSAFE)
    js = [list(j0)] + [r[2] for r in rows]
    jump = max(abs(b - a) for p, q in zip(js, js[1:]) for a, b in zip(p, q))
    if jump > LINE_STEP_DEG:
        log(f"shop pick: straight move {label}: a joint jumps {jump:.0f} deg")
        raise fetch.FetchError(*UNSAFE)
    centre = arm_route.head_cam.head_centre()
    if centre is None or min(arm_route.flange_clearance(r[1], centre) for r in rows) < arm_route.HEAD_CLEAR_MM:
        log(f"shop pick: straight move {label}: too near the head (or its place not measured)")
        raise fetch.FetchError(*UNSAFE)
    if holding:
        axis = product_axis()
        worst = max(_lean(calib.rpy_matrix(*r[1][3:]), axis) for r in rows)
        if worst > LEAN_DEG:
            log(f"shop pick: straight move {label} would lean the product {worst:.0f} deg")
            raise fetch.FetchError(*UNSAFE)
    return js[-1]


def solve(pose, near):
    """Joints putting the flange at `pose`, the answer nearest `near` (joint limits checked): IK from `near` first,
    else from a grid of arm shapes around it (one seed alone misses: shop_look's J2 stands at -119.8 by its limit).
    None when out of reach."""
    from robot import kinematics
    if kinematics.out_of_reach(pose):
        return None
    r = skills.ik_chain([("to", pose)], near)[-1]
    if not r[3]:
        return r[2]
    best = None
    bases = [near] + [j for j in ((taught() or {}).get("joints"), motion.saved_poses().get(products.HAND_POSE)) if j]
    seeds = [[b[0] + dj1, j2, j3, *b[3:]] for b in bases for dj1 in (0.0, -20.0, 20.0)   # the wrist of the taught
             for j2 in (-40.0, -60.0, -80.0, -100.0, -115.0) for j3 in (-20.0, -50.0, -80.0, -110.0, -140.0)]   # grasp too
    for j in kinematics.ik_many(pose, seeds):
        if j is None:
            continue
        j = motion.nearest(j, near)
        try:
            motion.check(j)
        except motion.MotionError:
            continue
        if best is None or max(abs(a - b) for a, b in zip(j, near)) < max(abs(a - b) for a, b in zip(best, near)):
            best = j
    return best


TURNS_DEG = (0.0, 10.0, -10.0, 20.0, -20.0, 30.0, -30.0)   # the ways the hand may come to a product, turned about the
                             # vertical from straight into the shelf: the first whose every move passes (owner, 12-29: one
                             # way only gave up as soon as a product stood a little aside)
TURN_ROOM_MM = 5.0           # the open fingers leave this much in all around a product they come to turned
SIDE_CLEAR_MM = 3.0          # the open hand's outside stays this far from other things and inside the tray


def turned(sup, turn_deg, g):
    """The shelf `sup` as a hand turned `turn_deg` about the vertical meets it on its way to the grasp point `g`: "dir"
    its way in, "near_mm" the lip along it."""
    if not turn_deg:
        return sup
    d = _dir(sup)
    e = _rz(turn_deg)[:2, :2] @ d
    g = np.asarray(g[:2], float)
    return dict(sup, dir=[float(v) for v in e],
                near_mm=float(g @ e - (g @ d - sup["near_mm"]) / math.cos(math.radians(turn_deg))))


def way_problem(g, sup, turn_deg, others=(), product=None):
    """Why the open hand must not come to `g` turned `turn_deg`: the product too wide across the fingers, another thing
    of `others` in the hand's way or beside it, or the tray's end; None when it may."""
    if product is not None and products.across(product, turn_deg) > products.FINGERS["open_mm"] - TURN_ROOM_MM:
        return f"{products.across(product, turn_deg):.0f} mm across the fingers"
    t, d = _need(), _dir(sup)
    e, g = _dir(turned(sup, turn_deg, g)), np.asarray(g[:2], float)
    right, half = np.array([e[1], -e[0]]), products.FINGERS["open_mm"] / 2 + products.FINGERS["thick_mm"] + SIDE_CLEAR_MM
    for o in others:
        v = np.asarray(o["centre_mm"][:2], float) - g
        r = float(o["width_mm"]) / 2
        if np.linalg.norm(v) >= products.SAME_MM and float(v @ e) < tip_beyond(t) + r and abs(float(v @ right)) < half + r:
            return f"a thing {float(v @ right):+.0f} mm beside the way in"
    if sup.get("side_mm"):
        along = np.array([d[1], -d[0]])
        ends = [float((g + e * k + right * s) @ along) for k in (0.0, tip_beyond(t)) for s in (-half, half)]
        if min(ends) < sup["side_mm"][0] or max(ends) > sup["side_mm"][1]:
            return "the tray's end"
    return None


def pick_plan(g, sup, start, others=(), product=None, turns=TURNS_DEG):
    """The pick's poses and joints for the grasp point `g` from the joints `start` (shop_look), all checked, the hand
    turned by the first of `turns` that passes: {"dir", "out_mm", "turn_deg", "poses": {before, grasp, up, back},
    "joints": {same + carry}}. fetch.FetchError when none does (nothing has moved). `others`: what else stands there."""
    _need()
    for turn in turns:
        why = way_problem(g, sup, turn, others, product) if turn else None   # straight: the order checked the room
        if why:
            log(f"shop pick: turned {turn:+.0f} deg: {why}")
            continue
        try:
            plan = _plan(g, sup, start, turn)
        except fetch.FetchError:
            continue
        if turn:
            log(f"shop pick: the hand comes turned {turn:+.0f} deg")
        return plan
    raise fetch.FetchError(*UNSAFE)


def _plan(g, sup, start, turn):
    """pick_plan() with the hand turned `turn` deg."""
    t = _need()
    lip, sup = sup, turned(sup, turn, g)
    d = _dir(sup)
    out = products.out_mm(float(np.asarray(g[:2]) @ d), sup) + tip_beyond(t) - products.TIP_BEYOND_GRASP_MM
    back2 = np.array([*(-d * out), 0.0])
    pts = {"before": g + back2, "grasp": np.array(g, float), "up": g + [0.0, 0.0, products.LIFT_CLEAR_MM]}
    pts["back"] = pts["up"] + back2
    poses = {k: flange_at(v, d, t) for k, v in pts.items()}
    seed = solve(poses["before"], start)
    if seed is None:
        log("shop pick: no way to before the product (out of reach)")
        raise fetch.FetchError(*UNSAFE)
    j = {"before": joint_move(start, seed)}
    why = shelf_problem([start, j["before"]], lip, t)
    if why:
        log(f"shop pick: the way down before the product: {why}")
        raise fetch.FetchError(*UNSAFE)
    j["grasp"] = line(poses["before"], j["before"], poses["grasp"], label="in")
    j["up"] = line(poses["grasp"], j["grasp"], poses["up"], holding=True, label="up")
    j["back"] = line(poses["up"], j["up"], poses["back"], holding=True, label="back")
    j["carry"] = joint_move(j["back"], motion.saved_poses()[CARRY_POSE], holding=True)
    return {"dir": d, "out_mm": out, "turn_deg": turn, "poses": poses, "joints": j}


def place_plan(spot, table_z, start):
    """_place_plan() coming from the first of PLACE_ABOVE_MM that is in reach."""
    for above in PLACE_ABOVE_MM:
        try:
            return _place_plan(spot, table_z, start, above)
        except fetch.FetchError as e:
            why = e
    raise why


def _place_plan(spot, table_z, start, above):
    """The put down's poses and joints for a table spot (x, y mm, arm frame) with its top at `table_z`, from the
    joints `start` (shop_carry), checked: {"poses": {over, near, down, off, leave}, "joints": same}. The hand faces the
    taught way (the fingers level, pointing as at the taught shelf): turned towards the spot it can't reach a table
    this low (offline: a level hand turned 17 deg had no answer at any height, the taught way down to -220 mm)."""
    t = _need()
    s = np.array(spot[:2], float)
    d = _dir(t["shelf"])
    g = np.array([*s, table_z + BOTTOM_MM + PLACE_EXTRA_MM])
    off = g + [*(-d * (tip_beyond(t) + products.OUT_CLEAR_MM)), 0.0]
    pts = {"over": g + [0.0, 0.0, above], "near": g + [0.0, 0.0, PLACE_SLOW_MM], "down": g,
           "off": off, "leave": off + [0.0, 0.0, LEAVE_UP_MM]}
    poses = {k: flange_at(v, d, t) for k, v in pts.items()}
    seed = solve(poses["over"], start)
    if seed is None:
        log("shop pick: no way over the table spot (out of reach)")
        raise fetch.FetchError(*UNSAFE)
    j = {"over": joint_move(start, seed, holding=True)}
    j["near"] = line(poses["over"], j["over"], poses["near"], holding=True, label="over it")
    j["down"] = line(poses["near"], j["near"], poses["down"], holding=True, label="down")
    j["off"] = line(poses["down"], j["down"], poses["off"], label="off")
    j["leave"] = line(poses["off"], j["off"], poses["leave"], label="leave")
    from manipulation import flower
    near = min(flower.body_path(j[a], j[b])[0] for a, b in (("over", "near"), ("near", "down"), ("down", "off"), ("off", "leave")))
    if near < PLACE_BODY_MM:
        log(f"shop pick: putting it down there brings my arm {near:.0f} mm from my own body")
        raise fetch.FetchError(*UNSAFE)
    return {"poses": poses, "joints": j}


# ---------- the hand camera centres the product ----------
CLOSE_OPEN_PX = 7            # product_column: specks this small dropped ...
CLOSE_JOIN_PX = 25           # ... and gaps this small closed (a white carton shows as its print: circle, text)
WARM_HUE_MAX = 60            # product_column with a colour: a pale pixel of hue below this (OpenCV 0-180) is a thing
COOL_HUE_MAX = 140           # ... above it too; pale between them is the wall or the lip
GREY_SAT = 15                # ... and below this saturation it is grey whatever its hue
COLUMN_COLOUR_MAX = 0.8      # ... and no part less like the product than this (a post edge, 0.97)
POST_ROWS = 80               # ... columns filled in this many top rows are a shelf post
FINGERS_EVEN_PX = 12         # fingers_middle: the middle wanders less than this along the fingers (2 px, 12-29)
WINDOW_REACH_MM = 45.0       # product_window: the product at most this far from where the torso camera put it (10-12 mm, 12-29)
WINDOW_ROWS = (205, 30)      # ... looked at from this far over the fingers' tips to this far below them
WINDOW_SEEN = 0.5            # ... with this much of it not behind a finger or too dark
WINDOW_FAR = 0.1             # ... what being that far away costs, in colour distance
WINDOW_MAX = 0.57            # ... and at most this unlike (can 0.21-0.35, soymilk 0.40-0.53; the soymilk against anything else
                             # there 0.66 and more, 12-30: at 0.5 it was refused standing right between the fingers)
CLOSE_MIN_AREA_PX = 3000     # a product this close covers far more (the soymilk's print ~26 000, 12-23)


def product_column(img, near_u, hist=None, others=()):
    """(left, right) pixel columns of the product nearest column `near_u` in a hand picture taken just before it
    (the fingers in view at the bottom): what is neither the white wall and lip nor a finger, above the fingers'
    tips, not running up out of the picture (a shelf post). None when nothing is there. products.hand_things looks
    from shop_look: its lip region does not fit this close (12-23)."""
    import cv2
    h, w = img.shape[:2]
    fingers = products.finger_mask(img)
    rows = np.flatnonzero(fingers.any(axis=1))
    top = int(rows[0]) if len(rows) else h
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    bg = (hsv[..., 1] < products.HAND_BG_SAT) & (hsv[..., 2] > products.HAND_BG_VAL)
    if hist is not None:                         # the wall and lip are bluish grey, a cream carton is warm (12-23:
        hue = hsv[..., 0]                        # its print alone was too pale, the carton was not found)
        bg = (bg & (hue >= WARM_HUE_MAX) & (hue <= COOL_HUE_MAX)) | (hsv[..., 1] < GREY_SAT)
    fg = ~bg & ~fingers
    fg[top:] = False
    if hist is not None:                         # a shelf post runs up the picture: its columns are left out (a
        fg[:, fg[:POST_ROWS].mean(axis=0) > 0.5] = False   # carton beside it joined it and went with it, 12-23)
    fg = cv2.morphologyEx(fg.astype(np.uint8) * 255, cv2.MORPH_OPEN, np.ones((CLOSE_OPEN_PX,) * 2, np.uint8))
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((CLOSE_JOIN_PX,) * 2, np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(fg)
    keep = [i for i in range(1, n) if st[i][4] >= CLOSE_MIN_AREA_PX and st[i][1] > 0]
    if hist is not None:                         # only what has the product's colours (12-23: the can beside the
        lab = cv2.connectedComponents(fg)[1]     # soymilk was taken, it stood nearer the middle)
        def unlike(i):
            ys, xs = np.nonzero(lab == i)
            return products.colour_distance(products.hist_of(img[ys, xs]), hist)
        def unlike_others(i):
            ys, xs = np.nonzero(lab == i)
            h = products.hist_of(img[ys, xs])
            return min((products.colour_distance(h, o) for o in others), default=1.0)
        cost = {i: (unlike(i), unlike_others(i)) for i in keep}
        log("shop pick: hand picture parts " + ", ".join(
            f"{st[i][0]}-{st[i][0] + st[i][2]} px colour {c:.2f} (others {o:.2f})" for i, (c, o) in cost.items()))
        keep = [i for i in keep if cost[i][0] < cost[i][1] and cost[i][0] <= COLUMN_COLOUR_MAX]   # more like the product than any other product (a
                                                              # carton's white is not in the picture's parts)
    if not keep:
        return None
    i = min(keep, key=lambda i: abs(st[i][0] + st[i][2] / 2 - near_u))
    return int(st[i][0]), int(st[i][0] + st[i][2])


def fingers_middle(img):
    """The pixel column midway between the open fingers in a hand picture, None when both are not seen. The hand goes in
    along its fingers, so what stands at this column at any depth ends between them; measured in the picture itself, no
    camera calibration needed (it was 7 mm off here, 12-29)."""
    if img is None:
        return None
    m = products.finger_mask(img)
    h, w = m.shape
    mids = []
    for y in range(int(h * 0.6), int(h * 0.88), 8):
        left, right = np.flatnonzero(m[y, :w // 2]), np.flatnonzero(m[y, w // 2:])
        if len(left) and len(right):
            mids.append((left[-1] + w // 2 + right[0]) / 2)
    if len(mids) < 10 or np.ptp(np.percentile(mids, (10, 90))) > FINGERS_EVEN_PX:
        return None
    return float(np.median(mids))


def finger_tips(mask):
    """The row the fingers' tips are at in a products.finger_mask: of the dark parts that come up from the bottom, one on
    each side, the lower top. Not the first dark row: that was the brown bottle beside the can, and the wall behind was
    looked at for the can (12-30). None when a finger is not seen."""
    import cv2
    h, w = mask.shape
    _, lab = cv2.connectedComponents(mask.astype(np.uint8))
    tops = []
    for side in (slice(0, w // 2), slice(w // 2, w)):
        ids = lab[int(h * 0.75), side]
        ids = ids[ids > 0]
        if not len(ids):
            return None
        tops.append(int(np.flatnonzero((lab[:, side] == np.bincount(ids).argmax()).any(axis=1))[0]))
    return max(tops)


def product_window(img, near_u, wide_px, reach_px, hist):
    """(left, right) columns `wide_px` apart, their middle at most `reach_px` from `near_u`, whose picture looks most
    like the product's colours `hist`; None when none does (WINDOW_MAX). Found by its known width and not as one part of
    the picture: the tray's white end and the boxes behind joined the soymilk and the can, and the hand went 10 and 80 mm
    aside (12-29)."""
    import cv2
    fingers = products.finger_mask(img)
    tips = finger_tips(fingers)
    if tips is None:
        return None
    a, b = max(0, tips - WINDOW_ROWS[0]), tips + WINDOW_ROWS[1]
    hsv = cv2.cvtColor(img[a:b], cv2.COLOR_BGR2HSV).astype(int)
    seen = (hsv[..., 2] >= products.DARK_V) & ~fingers[a:b]
    bins = products.HUE_BINS, products.SAT_BINS, products.VAL_BINS       # as products.hist_of
    k = [np.minimum(hsv[..., 0] * bins[0] // 180, bins[0] - 1), np.minimum(hsv[..., 1] * bins[1] // 256, bins[1] - 1),
         np.minimum((hsv[..., 2] - products.DARK_V) * bins[2] // (256 - products.DARK_V), bins[2] - 1)]
    at = np.broadcast_to(np.arange(img.shape[1]), seen.shape)
    count = np.zeros((img.shape[1] + 1, *bins), np.float32)              # colours of every column, summed from the left
    np.add.at(count, (at[seen] + 1, *(c[seen] for c in k)), 1.0)
    count = count.cumsum(axis=0)
    w, best = int(round(wide_px)), None
    for left in range(max(0, int(near_u - reach_px - w / 2)), min(img.shape[1] - w, int(near_u + reach_px - w / 2)) + 1):
        h = count[left + w] - count[left]
        if h.sum() < WINDOW_SEEN * w * (b - a):
            continue
        d = products.soft_distance(h / h.sum(), hist)
        cost = d + WINDOW_FAR * abs(left + w / 2 - near_u) / reach_px     # two alike (can and bottle): the nearer one
        if best is None or cost < best[0]:
            best = cost, d, left
    if best is None or best[1] > WINDOW_MAX:
        return None
    return best[2], best[2] + w


def centre_error(img, flange, g, sup, calib_=None, bias_px=0.0, hist=None, others=(), width_mm=None):
    """mm the product stands to the right (+, looking into the shelf) of where the hand would hold it, from the hand
    camera's picture `img` at flange pose `flange` (the hand before it); None when no product is near there."""
    from vision import wrist_cam
    calib_ = calib_ or products.hand_calib()
    d = _dir(sup)
    right = np.array([d[1], -d[0], 0.0])
    u0, u1 = wrist_cam.table_to_pixel([list(g), list(np.asarray(g, float) + right * 10.0)], flange, calib_)[:, 0]
    px_mm = (u1 - u0) / 10.0
    if not (np.isfinite(u0) and np.isfinite(px_mm)) or abs(px_mm) < 1e-6:
        return None
    want = fingers_middle(img)
    if want is None:
        want = u0 + bias_px                      # bias_px: the calibration's turn, measured by bias()
    if hist is not None and width_mm is not None:
        cols = product_window(img, want, width_mm * abs(px_mm), WINDOW_REACH_MM * abs(px_mm), hist)
    else:
        cols = product_column(img, want, *([hist, others] if hist is not None else []))
    if cols is None:
        return None
    err = ((cols[0] + cols[1]) / 2 - want) / px_mm
    limit = CENTRE_SEEN_MAX_MM if hist is not None else CENTRE_MAX_MM   # its colour checked: it is the product
    return None if abs(err) > limit else float(err)


def _hand_picture(cam=None):
    if cam is None:
        from vision import wrist_cam
        with wrist_cam.WristCam(products.HAND_FOCUS) as own:
            return _hand_picture(own)
    flange = list(motion.tcp())
    img = None
    for _ in range(4):                           # the newest, not one from before the arm stood still
        img = cam.read()
    return img, flange


_cam = {}                    # the hand camera opened ahead (camera_ahead)


def camera_ahead():
    """Opens the hand camera in the background, 2-3 s before _centre needs it (12-30: opened only once the hand stood before
    the product). One program at a time has it: camera_drop() when the pick does not come."""
    if "thread" in _cam:
        return

    def run():
        from vision import wrist_cam
        try:
            _cam["cam"] = wrist_cam.WristCam(products.HAND_FOCUS)
        except Exception as e:                   # _camera() opens it anew and says why it does not
            log(f"hand camera not opened ahead: {e!r}")
    _cam["thread"] = threading.Thread(target=run, name="hand camera", daemon=True)
    _cam["thread"].start()


def _camera():
    """The hand camera: the one opened ahead, else opened now."""
    t = _cam.get("thread")
    if t is not None:
        t.join()
    cam = _cam.pop("cam", None)
    _cam.clear()
    if cam is not None:
        return cam
    from vision import wrist_cam
    return wrist_cam.WristCam(products.HAND_FOCUS)


def camera_drop():
    """Closes the camera opened ahead when nothing took it."""
    t = _cam.get("thread")
    if t is not None:
        t.join()
    cam = _cam.pop("cam", None)
    _cam.clear()
    if cam is not None:
        cam.close()


def _centre(g, lip, en, ko, product=None, turn=0.0):
    """_centred() with the hand camera opened once for all its looks (12-30: opened for each, 5 s a look)."""
    with _camera() as cam:
        return _centred(cam, g, lip, en, ko, product, turn)


def _centred(cam, g, lip, en, ko, product, turn):
    """The grasp point moved sideways until the hand camera sees the product in the middle of the fingers (the
    arm moves sideways at the before pose each time), the hand turned `turn` deg to the shelf `lip`. Returns the grasp
    point."""
    t = _need()
    sup = turned(lip, turn, g)
    right = np.array([_dir(sup)[1], -_dir(sup)[0], 0.0])
    for i in range(CENTRE_TRIES):
        time.sleep(SETTLE_S)                     # the arm still and its pose read anew before the picture
        hands = {k: v["hand"]["hist"] for k, v in products.taught()["products"].items() if "hist" in v.get("hand", {})}
        hist = hands.get(product) if product else None
        for _ in range(CENTRE_LOOKS):            # one unclear picture is no reason to give up
            img, flange = _hand_picture(cam)
            err = centre_error(img, flange, g, sup, bias_px=t.get("bias_px", 0.0), hist=hist,
                               others=[h for k, h in hands.items() if k != product],
                               width_mm=products.TRUE_WIDTH_MM[product] * (1.0 if products.ROUND_NAMES.get(product) else math.cos(math.radians(turn)))
                               if product in products.TRUE_WIDTH_MM else None)
            if err is not None:
                break
        if err is None:
            if img is not None:
                import cv2
                cv2.imwrite(str(ROOT / "logs" / "shop_centre.jpg"), img)
            log("shop pick: no product in the middle of the hand picture (logs/shop_centre.jpg)")
            raise fetch.FetchError(LOST[0].format(en=en), LOST[1].format(ko=ko))
        log(f"shop pick: the {en} is {err:+.1f} mm to the right of the fingers' middle ({i + 1}/{CENTRE_TRIES})")
        if abs(err) <= CENTRE_TOL_MM:
            return g
        g = g + right * err
        sup = turned(lip, turn, g)
        out = products.out_mm(float(g[:2] @ _dir(sup)), sup) + tip_beyond(t) - products.TIP_BEYOND_GRASP_MM
        before = flange_at(g + [*(-_dir(sup) * out), 0.0], _dir(sup), t)
        line(motion.tcp(), skills._joints(), before, label="sideways")
        fetch._go_on()
        motion.move_linear(target=before, speed=MOVE_SPEED, path_checked=True)
    return g


# ---------- the moves ----------
_ready = {}                  # the plan the arm stands at the start of already ("before"), and its grasp point


def ready(plan, g):
    """The arm went to before the product of `plan` (for the grasp point `g`) while the waist turned: pick() goes on there."""
    _ready.update(plan=plan, g=np.array(g, float))


def _take_ready(g):
    plan, at = _ready.get("plan"), _ready.get("g")
    _ready.clear()
    if plan is None or not np.allclose(at, g, atol=3.0) or \
            arm_route._deg(skills._joints(), plan["joints"]["before"]) > arm_route.AT_POSE_DEG:
        return None
    return plan


def pick(product, hit, sup, en, ko, step_back=None, others=()):
    """Take `product` (found at `hit` on the shelf `sup`, within reach) and bring the arm to shop_carry with it.
    `step_back`: called once the hand is out of the shelf, before the arm goes up to shop_carry (the base backs
    away from the shelf first, owner 12-23). Before the hand goes in, a refusal brings the arm back to shop_look;
    once it is in, the arm stays where it stopped (the owner takes over). The task state says holding when it
    returns."""
    _need()
    gripper.open_(wait=gripper.state()["closed"])    # open already: no stroke to wait for (1.5 s)
    fetch._go_on()
    g = grasp_point(dict(hit, id=product), sup)
    plan = _take_ready(g)
    there = plan is not None
    if not there:
        arm_route.goto_saved(products.HAND_POSE, speed=MOVE_SPEED)   # there already after the order's look
        plan = pick_plan(g, sup, skills._joints(), others, product)
    log(f"shop pick: grasp at {[round(float(v)) for v in g]}, straight back {plan['out_mm']:.0f} mm after the lift")
    fetch._go_on()
    if not there:
        motion.move_joints(plan["joints"]["before"], CARRY_SPEED)
    try:
        g2 = _centre(g, sup, en, ko, product, plan["turn_deg"])
        if not np.allclose(g2, g):               # what stands beside it is as far off as it was itself
            others = [dict(o, centre_mm=[float(o["centre_mm"][k] + g2[k] - g[k]) for k in (0, 1)] + list(o["centre_mm"][2:]))
                      for o in others]
            plan = pick_plan(g2, sup, skills._joints(), others, product, (plan["turn_deg"],))   # the before pose is where the arm is now
        fetch._go_on()
    except fetch.FetchError:
        motion.move_joints(arm_route.check_moves(skills._joints(), [motion.saved_poses()[products.HAND_POSE]])[0],
                           MOVE_SPEED)
        raise
    p = plan["poses"]
    log(f"shop pick: in around the {en}")
    motion.move_linear(target=p["grasp"], mm_s=IN_MM_S, path_checked=True)
    fetch._go_on()                               # never gripped after a stop
    gripper.close()
    fetch._set(holding=True, held_object={"object": en, "colour": None})   # as fetch keeps it (a bare id broke held_name)
    for k in ("up", "back"):
        fetch._go_on()
        motion.move_linear(target=p[k], speed=MOVE_SPEED, path_checked=True)
    g = np.asarray(g2, float)                    # where it was taken (after the sideways centring; 12-23 the check
                                                 # looked 34 mm aside, at the old point)
    world = fetch.map_xy({"x": float(g[0]), "y": float(g[1])})   # where it stood, kept on the map: the base moves
    if step_back is not None:
        fetch._go_on()
        step_back()
    log(f"shop pick: out of the shelf, to {CARRY_POSE}")
    fetch._go_on()
    carry = plan["joints"]["carry"]
    if arm_route._deg(skills._joints(), plan["joints"]["back"]) > arm_route.AT_POSE_DEG:   # step_back moved the arm
        carry = joint_move(skills._joints(), motion.saved_poses()[CARRY_POSE], holding=True)
    told = gripper.state().get("grip")           # the gripper's own word first, the camera's when it says nothing
    left = _check_on_the_way(g if world is None else fetch.arm_frame(world), sup) if told is None else None
    try:                                         # None: the arm's yaw not measured yet
        motion.move_joints(carry, CARRY_SPEED)
    finally:
        there_still = left() if left else False
    if told is None:
        told = gripper.state().get("grip")
    if told == "empty" or told is None and there_still:
        fetch._set(holding=False, held_object=None)   # the gripper stays shut: open it here and a product held
                                                      # after all falls (12-23 a false miss dropped the soymilk)
        raise fetch.FetchError(MISSED[0].format(en=en), MISSED[1].format(ko=ko))
    log(f"shop pick: the {en} is in my hand")


def _check_on_the_way(g, sup):
    """still_there() while the arm goes up to shop_carry, from CHECK_FROM_DEG before it (12-30: 4 s stood there for it).
    Returns a function that waits for the answer; an error of the look is raised there."""
    target, out = motion.saved_poses()[CARRY_POSE], {}
    ended = threading.Event()

    def look():
        try:
            while not ended.is_set() and arm_route._deg(skills._joints(), target) > CHECK_FROM_DEG:
                time.sleep(0.1)
            out["there"] = still_there(g, sup)
        except Exception as e:
            out["error"] = e
    t = threading.Thread(target=look, name="shop taken?", daemon=True)
    t.start()

    def answer():
        ended.set()
        t.join()
        if "error" in out:
            raise out["error"]
        return out["there"]
    return answer


def still_there(g, sup):
    """True when the torso camera still sees a thing where the product stood (it was not taken): its front within
    SAME_MM sideways of the grasp point `g` and nearer than it along the shelf. The next product of the row stands
    behind (12-23: its front, behind the grasp point, read as the product not taken)."""
    try:
        seen, _, _ = products.capture(frames=products.MIN_SEEN, after=time.time() + products.FRAME_LAG_S,
                                      prior=products.taught()["shelf"])
    except products.ProductError as e:           # not seen is not "still there": what is in the hand goes on to the table
        log(f"shop pick: the shelf not looked at again: {e}")
        return False
    d = _dir(sup)
    for t in seen:
        v = np.subtract(t["centre_mm"][:2], g[:2])
        side, along = abs(float(v @ [d[1], -d[0]])), float(v @ d)
        if side < products.SAME_MM and along < -STILL_FRONT_MM:
            log(f"shop pick: a thing still where it stood ({side:.0f} mm aside, its front {-along:.0f} mm before the grasp)")
            return True
    return False


def put_down(spot, table_z, en, step_back=None, plan=None):
    """From shop_carry: over the spot, down, open, back off, a little up, then `step_back` (the base away from the table with
    the arm still, owner 12-30) and the empty arm to UP_POSE."""
    plan = plan or place_plan(spot, table_z, skills._joints())       # `plan`: place_plan from here, made already
    p, j = plan["poses"], plan["joints"]
    log(f"shop pick: putting the {en} down at ({spot[0]:.0f}, {spot[1]:.0f}), the table at {table_z:.0f}")
    fetch._go_on()
    motion.move_joints(j["over"], CARRY_SPEED)
    fetch._go_on()
    motion.move_linear(target=p["near"], mm_s=PLACE_FAST_MM_S, path_checked=True, wait=False)   # sent together: the hand does
    fetch._go_on()                                                               # not stand between them (owner, 12-30)
    motion.move_linear(target=p["down"], mm_s=DOWN_MM_S, path_checked=True)
    gripper.open_()
    fetch._set(holding=False, held_object=None)
    for k in ("off", "leave"):
        fetch._go_on()
        motion.move_linear(target=p[k], speed=MOVE_SPEED, path_checked=True)
    if step_back is not None:
        fetch._go_on()
        step_back()
    fetch._go_on()                               # back the way it came, by shop_carry (12-29: straight from the table to
    try:                                         # the graph it swung round by the pose "in", close to the owner)
        motion.move_joints(joint_move(skills._joints(), motion.saved_poses()[CARRY_POSE]), CARRY_SPEED)
    except (fetch.FetchError, KeyError):
        log(f"no way back to {CARRY_POSE} from the table: by the pose graph")
    arm_route.goto(UP_POSE)


def at_carry():
    target = motion.saved_poses().get(CARRY_POSE)
    return target is not None and arm_route._deg(skills._joints(), target) <= arm_route.AT_POSE_DEG


# ---------- teaching ----------
def mark(product, index=None):
    """The torso camera finds `product` on the shelf (the arm out of its view): kept for teach(). `index`: its
    thing (left to right) when the camera does not tell it by itself (a carton's depth run together with the post
    beside it, 12-23). Its error sideways does not matter: bias() measures the hand camera's middle from the same
    point, and the pick centres the product by both."""
    seen, shelf, _ = products.capture(after=time.time() + products.FRAME_LAG_S, prior=products.taught()["shelf"])
    for i, t in enumerate(seen):
        print(f"{i}: {t.get('colour')} {t['width_mm']} x {t['height_mm']} at {t['centre_mm']}")
    hit = products.find(product, seen) if index is None else dict(seen[index], by="torso")
    if hit is None or shelf.get("kind") != "lip":
        raise SystemExit(f"not found: {product} (shelf {shelf.get('kind')})")
    g = grasp_point(dict(hit, id=product), shelf)
    MARK_FILE.write_text(json.dumps({"product": product, "grasp_mm": [round(float(v), 1) for v in g],
                                     "shelf": shelf, "time": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    print(f"{product}: grasp point {[round(float(v)) for v in g]}, lip z {shelf['z_mm']}, front {shelf['near_mm']}")


def squared(t):
    """The taught grasp `t` with the hand square to the shelf: the fingers point exactly along the way in and the grasp
    point lies in their middle (on the flange's axis, owner measured), its depth and height as taught. A hand shown by
    hand is a little askew: 5.8 deg over the 149 mm way in carried the soymilk 15 mm aside, against a finger (12-29)."""
    d = _dir(t["shelf"] if "shelf" in t else {"dir": t["dir"]})
    R = calib.rpy_matrix(*t["flange"][3:])
    R = _rz(_yaw(d) - _yaw(R[:2, 2])) @ R
    side = R.T @ np.array([d[1], -d[0], 0.0])
    off = np.asarray(t["offset_mm"], float)
    off = off - side * float(off @ side)
    f = np.asarray(t["grasp_mm"], float) - R @ off
    return dict(t, offset_mm=[round(float(v), 1) for v in off], yaw_deg=_yaw(d),
                flange=[float(v) for v in f] + [float(v) for v in skills.rpy_of(R)])


def teach(slot=None):
    """The hand is open around the marked product (owner): the flange pose around its grasp point is kept. `slot`
    (left / middle / right): kept as one more grasp in POINTS_FILE, the first one stays."""
    m = json.loads(MARK_FILE.read_text())
    flange, joints = [float(v) for v in motion.tcp()], [float(v) for v in skills._joints()]
    off = grasp_offset(flange, m["grasp_mm"])
    t = {"product": m["product"], "flange": flange, "joints": joints, "grasp_mm": m["grasp_mm"],
         "dir": m["shelf"]["dir"], "yaw_deg": _yaw(_dir(m["shelf"])), "shelf": m["shelf"],
         "offset_mm": [round(float(v), 1) for v in off], "time": time.strftime("%Y-%m-%d %H:%M")}
    t = squared(t)
    if slot is None:
        TEACH_FILE.write_text(json.dumps(t, indent=1))
    else:
        if slot not in SLOTS:
            raise SystemExit(f"slot must be one of {', '.join(SLOTS)}")
        pts = points()
        pts[slot] = dict(t, slot=slot)
        POINTS_FILE.write_text(json.dumps(pts, indent=1))
    print(f"taught{' ' + slot if slot else ''}: grasp point {[round(float(v)) for v in m['grasp_mm']]} mm, "
          f"at {t['offset_mm']} mm in the flange frame, joints {[round(v, 1) for v in joints]}")


def bias():
    """From the taught grasp (the arm there, the hand open around the product) straight back to the before pose;
    the hand camera's product column there is the middle of the fingers (bias_px against the calibration)."""
    t = _need()
    sup, g = t["shelf"], np.array(t["grasp_mm"], float)
    d = _dir(sup)
    out = products.out_mm(float(g[:2] @ d), sup) + tip_beyond(t) - products.TIP_BEYOND_GRASP_MM
    before = flange_at(g + [*(-d * out), 0.0], d, t)
    if np.linalg.norm(np.array(motion.tcp()[:3]) - before[:3]) > 2.0:   # not there yet
        line(motion.tcp(), skills._joints(), before, label="back")
        motion.move_linear(target=before, speed=MOVE_SPEED, path_checked=True)
    time.sleep(SETTLE_S)
    img, flange = _hand_picture()
    t["bias_px"] = 0.0
    from vision import wrist_cam
    u0 = float(wrist_cam.table_to_pixel([list(g)], flange, products.hand_calib())[0, 0])
    cols = product_column(img, u0)
    if cols is None:
        raise SystemExit("the hand camera found no product in front of the fingers")
    t["bias_px"] = round((cols[0] + cols[1]) / 2 - u0, 1)
    TEACH_FILE.write_text(json.dumps(t, indent=1))
    import cv2
    cv2.imwrite(str(ROOT / "logs" / "shop_bias.jpg"), img)
    print(f"bias {t['bias_px']} px: the product's middle at column {(cols[0] + cols[1]) / 2:.0f}, its grasp point "
          f"projected at {u0:.0f}")


def reach_map(z_mm):
    """Rows of "o" (a level hand holds a product there, the taught way) and "." for grasp heights `z_mm` over x
    -250..50, y 400..750 (arm frame). Nothing moves."""
    start = motion.saved_poses()[CARRY_POSE]
    d = _dir(_need()["shelf"])
    rows = []
    for z in z_mm:
        for y in range(400, 751, 50):
            rows.append(f"z {z:5.0f} y {y}: " + " ".join("o" if solve(flange_at([x, y, z], d), start) else "."
                                                       for x in range(-250, 51, 50)))
    return rows


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "show"
    if what == "mark":                           # python tasks/shop_pick.py mark soymilk [its thing's number]
        mark(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None)
    elif what == "teach":                        # python tasks/shop_pick.py teach [left|middle|right]
        teach(sys.argv[2] if len(sys.argv) > 2 else None)
    elif what == "points":
        for k, v in points().items():
            print(f"{k}: grasp point {v['grasp_mm']} taught {v['time']}")
    elif what == "bias":
        bias()
    elif what == "reach":                        # python tasks/shop_pick.py reach -213 (the grasp height)
        print("\n".join(reach_map([float(v) for v in sys.argv[2:]] or [-213.0])))
    else:
        print(json.dumps(taught(), indent=1))

"""Shop orders from the app's kiosk: drive to the shelf, find the product, bring it to the counter.

An order runs in the fetch runner (tasks/fetch.py), so it shares its state file, its STOP, pause and "busy" with every
other task: /stop ends an order like any fetch, and no order starts while another task runs.

    shelf marker --drive--> find the product (vision/products.py) --pick--> counter marker --drive--> done

With "pick": true in data/shop.json the hand takes the product off the shelf and puts it down on the counter table
(tasks/shop_pick.py; the grasp taught once by the owner); with "pick": false the order drives to the shelf, finds
the product, says where it is and drives on to the counter with an empty hand, which tests the whole trip. The
markers are named in data/shop.json too ("shelf", "counter" by default).

    python tasks/shop.py state        # the order as the kiosk sees it (any process may read it)
"""
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

from manipulation import arm_route, skills
from robot import agv
from robot import motion
from tasks import fetch
from tasks import shop_pick
from vision import products

ROOT = Path(__file__).resolve().parents[1]      # the project folder
CONFIG_FILE = ROOT / "data" / "shop.json"
DEFAULTS = {"shelf": "shelf", "counter": "counter", "pick": False, "off": []}   # off: products not sold for now
PRODUCTS = {                                     # the app's product ids -> (English, Korean) names
    "vitaCan": ("Vita Power", "비타파워"),
    "soymilk": ("Yonsei Soymilk", "연세우유 두유"),
    "vitaBottle": ("Vita Power bottle", "비타파워 병"),
}
# the steps of an order as fetch's state "step" and the kiosk's step number (0 received ... 4 delivered)
STEP_RECEIVED, STEP_SHELF, STEP_FIND, STEP_PICK, STEP_COUNTER = (
    "shop: order received", "shop: driving to the shelf", "shop: finding the product", "shop: picking it up",
    "shop: driving to the counter")
KIOSK_STEP = {STEP_RECEIVED: 0, STEP_SHELF: 1, STEP_FIND: 1, STEP_PICK: 2, STEP_COUNTER: 3}
DELIVERED_STEP = 4
STATES = {"running": "running", "waiting": "running", "holding": "done", "done": "done", "stopped": "stopped",
          "failed": "failed", "idle": "idle"}
FAILED_PREFIX = "failed: "


def config():
    try:
        return {**DEFAULTS, **json.loads(CONFIG_FILE.read_text())}
    except (FileNotFoundError, ValueError):
        return dict(DEFAULTS)


def problems(product, markers, taught):
    """Why an order of `product` can't start, in plain words (empty when it can). `markers`: the map's marker names;
    `taught`: the product ids vision/products.py has learned."""
    cfg = config()
    out = []
    if product not in PRODUCTS:
        out.append(f"I don't sell {product}.")
    elif product in cfg["off"]:
        out.append(f"I can't bring the {PRODUCTS[product][0]} right now.")
    elif product not in taught:
        out.append(f"I haven't learned what the {PRODUCTS[product][0]} looks like yet.")
    for key in ("shelf", "counter"):
        if cfg[key] not in markers:
            out.append(f"There is no {cfg[key]} marker on the map.")
    return out


def start(product, say=None):
    """Start an order in the fetch runner; fetch.FetchError when it can't start (busy, holding, a problem above)."""
    fetch._adopt()
    with fetch._lock:
        if fetch._busy():
            raise fetch.FetchError("I'm busy with another task.", "지금 다른 일을 하고 있어요.")
        if fetch._state["holding"]:
            raise fetch.FetchError(f"I'm holding {fetch.held_name()}, where should I put it first?")
    wrong = problems(product, agv.markers(), products.taught()["products"])
    if wrong:
        raise fetch.FetchError(" ".join(wrong))
    fetch._task["start_pose"] = fetch._task["trip_from"] = agv.pose()
    fetch._new_run()
    fetch._set(status="running", step=STEP_RECEIVED, task={"shop": product}, log=[])
    fetch.log(f"shop order: {PRODUCTS[product][0]}")
    fetch._launch(_run, product, say)


UP_POSE = "wave_start"       # the empty arm drives the whole order with the hand up (owner, 12-22): from home to the
                             # shelf, while stepping closer, to the counter, and after the product is put down


def _run(product, say):
    cfg = config()
    en, ko = PRODUCTS[product]
    own = fetch.drive_arm, fetch._aim_head, fetch._straight_clear, fetch._drive_pose, fetch._grip_holds
    fetch.drive_arm = lambda: UP_POSE            # every empty-arm drive pose of this order (fetch._drive_pose, also in
                                                 # its turns) is the hand up; put back when the order ends
    fetch._aim_head = lambda thing=None, wait=True: None   # the head is not held on the product while the base steps
                                                 # closer (the torso camera finds it again): it faces where Lumi drives

    def straight(*a, **k):                       # a turn's check looks the way it turns: ahead again before driving
        _head_ahead()                            # straight (owner 12-23: it drove looking left)
        return own[2](*a, **k)
    fetch._straight_clear = straight

    def drive_pose(holding=False):               # a held product drives in shop_carry, where the pick left it; the
        if not fetch.state().get("holding"):     # cup's way to look would lay it on its side
            return own[3](holding)
        if not shop_pick.at_carry():
            fetch.log(f"holding the product with the arm away from {shop_pick.CARRY_POSE}: no drive")
            raise fetch.FetchError(*shop_pick.UNSAFE)
    fetch._drive_pose = drive_pose
    fetch._grip_holds = lambda: True if fetch.state().get("holding") else own[4]()   # the new gripper tells nothing
    try:                                         # of its fingers (robot/gripper.py FITTED False)
        _order(product, say, cfg, en, ko)
    finally:
        shop_pick.use(None)                      # the next order chooses its grasp again
        (fetch.drive_arm, fetch._aim_head, fetch._straight_clear, fetch._drive_pose, fetch._grip_holds) = own


def _head_ahead():
    try:
        fetch.head_ahead()
    except Exception as e:                       # a head error never ends the order
        fetch.log(f"head not turned ahead: {e!r}")


def _order(product, say, cfg, en, ko):
    try:
        fetch._step(STEP_SHELF)
        fetch._drive_pose()
        fetch._drive_to({"marker": cfg["shelf"]}, say)
        _onto_marker(cfg["shelf"])
        fetch._step(STEP_FIND)
        lift = (products.taught()["shelf"] or {}).get("lift_mm")
        if lift is not None:
            fetch._lift_to(lift)                 # the camera sees the shelf as it did when the products were taught
        try:
            at_store = agv.pose()                # where the base stood at the store marker: back here with the
            if cfg["pick"] and shop_pick.taught() and "hand" in products.taught()["products"].get(product, {}):
                _stand_for(product, en)          # wherever it stands on the shelf
            hit, others, shelf = _find(product)  # product before the arm goes up
            if hit is None:
                fetch._drive_pose()              # the hand up again
                raise fetch.FetchError(f"I can't find the {en} on the shelf.", f"선반에서 {ko}를 찾을 수 없어요.")
            fetch.log(f"{en} at {hit['centre_mm']} mm, width {hit['width_mm']}, height {hit['height_mm']}, "
                      f"cost {hit['cost']}")
            if cfg["pick"] and shop_pick.first_taught() and shop_pick._active is None:   # no stand: chosen here
                shop_pick.use(shop_pick.nearest(shop_pick.grasp_point(dict(hit, id=product), shelf)))
            near = None
            if cfg["pick"] and _at_look() and shop_pick.taught():
                near = _close_in(product, hit, others, shelf, en)
            if near is not None:
                hit, others, shelf = near
                if hit is None:
                    fetch._drive_pose()
                    raise fetch.FetchError(f"I lost the {en} while coming closer.", f"가까이 가는 동안 {ko}를 놓쳤어요.")
            if near is None and cfg["pick"] and shop_pick.taught() and _at_look():
                near = _reposition_low(product, hit, others, shelf, en)   # the arm stays down (owner 12-24)
                if near is not None and near[0] is None:
                    fetch._drive_pose()
                    raise fetch.FetchError(f"I lost the {en} while coming closer.", f"가까이 가는 동안 {ko}를 놓쳤어요.")
            if near is not None:
                hit, others, shelf = near
            elif cfg["pick"] and shop_pick.taught():   # out of reach straight ahead: the hand up, the base to the
                fetch._drive_pose()                     # pick place, a new look (never closer with the hand down
                goal = _pick_goal(shelf)                # sideways: owner 12-23)
                hit, others, shelf = _come_near(product, hit, others, shelf, en, ko, goal)
                hit, others, shelf = _find(product)
                if hit is None:
                    fetch._drive_pose()
                    raise fetch.FetchError(f"I lost the {en} while coming closer.", f"가까이 가는 동안 {ko}를 놓쳤어요.")
                near = _close_in(product, hit, others, shelf, en) if _at_look() else None
                if near is None:
                    fetch._drive_pose()
                    raise fetch.FetchError(f"I can't get close enough to the {en}.", f"{ko}에 충분히 가까이 갈 수 없어요.")
                hit, others, shelf = near
                if hit is None:
                    fetch._drive_pose()
                    raise fetch.FetchError(f"I lost the {en} while coming closer.", f"가까이 가는 동안 {ko}를 놓쳤어요.")
            else:                                       # picking off: the hand up, closer, as before
                fetch._drive_pose()
                hit, others, shelf = _come_near(product, hit, others, shelf, en, ko)
        except products.ProductError as e:
            raise fetch.FetchError(str(e)) from e
        fetch._step(STEP_PICK)
        left, right = products.room(hit, others, shelf)
        width = products.TRUE_WIDTH_MM.get(product, hit["width_mm"])   # the tape beats the camera
        fetch.log(f"room beside the {en}: left {left} mm, right {right} mm; "
                  f"{'fits' if products.fits(width) else 'may not fit'} the fingers "
                  f"(width {width} mm, open {products.FINGERS['open_mm']:.0f}, "
                  f"closed {products.FINGERS['closed_mm']:.0f})")
        if cfg["pick"]:
            if any(r is not None and r < products.FINGER_ROOM_MM for r in (left, right)):
                raise fetch.FetchError(f"Something stands too close to the {en}: my fingers would touch it.",
                                       f"{ko} 옆에 다른 상품이 너무 가까워서 집을 수 없어요.")
            shop_pick.pick(product, hit, shelf, en, ko, step_back=lambda: _back_to(at_store))
        else:
            fetch.log("picking is off (data/shop.json): going on with an empty hand")
            fetch._drive_pose()                  # the hand up from the look
        fetch._lift_to(fetch.LIFT_DRIVE_MM)
        fetch._step(STEP_COUNTER)
        fetch._drive_pose()                      # held: refused unless the arm is in shop_carry (_run)
        fetch._drive_to({"marker": cfg["counter"]}, say)
        _at_counter(say, en)
        fetch._drive_pose()                      # the empty arm up again (UP_POSE) before home or the next order
        fetch._set(status="done", step="")
        fetch.log("done")
    except Exception as e:
        fetch._fail(e, say)


PARTIAL_SHARE = 0.7         # a product seen narrower than this share of its true width is partly hidden
SWEET_SIDE_MM = 100.0        # sweet_spot: this far right of the taught grasp ...
SWEET_DEPTH_MM = 50.0        # ... and this far deeper into the shelf
STAND_BACK_M = 0.18          # the base stands this far back from where the grasp was taught (the lip about as far as
                             # at the store marker), the hand up; the arm goes down to shop_look there and closes in
STAND_TRIES = 3              # torso looks and drives to stand for the product at most
STAND_POS_M = 0.015          # nearer than this: no drive
STAND_SIDE_OK_M = 0.03       # this near to a side (and facing within ALIGN_DEG): no turn, the hand centres it
LOW_TURN_MAX_DEG = 15.0      # with the arm down at shop_look the base turns at most this far (else the hand goes up)
LOW_CLEAR_MM = 20.0          # ... and the fingertips stay this far in front of the lip all the way round
LOW_SWEEP_STEPS = 8          # a turn is checked at this many angles
STAND_DEG = 2.0              # a turn smaller than this: none
STAND_RUN_M = 0.35           # a goal to a side less than this far ahead: the base backs first (small turns)
STAND_BACK_MAX_M = 0.4       # ... at most this far
TABLE_TRIES = 3             # looks for the table before the put down, the torso camera's taken first
MARKER_TOL_M = 0.03         # the base this far from the store marker along its heading: driven straight onto it
MARKER_FIX_MAX_M = 0.5       # ... at most this far
ALIGN_DEG = 4.0              # the shelf further than this from its taught direction: the base turns first (hand up)
LOOK_BACK_M = 0.05           # the way down to shop_look too near the shelf (shop_pick.look_problem): the base backs
LOOK_BACK_TRIES = 4          # this far, at most this often, the hand still up
CLOSE_STEP_M = 0.03          # in reach from shop_look: the base comes straight in with the arm down, tried in these
CLOSE_MAX_M = 0.36           # steps up to this far (owner 12-23: not the hand up, closer and down again)
LIP_GOAL_MM = 600.0          # out of reach straight ahead: the base brings the lip this far and the product this much
SIDE_GOAL_MM = 40.0          # to the arm's right (offline 12-23: a level hand reaches products 590-620 mm out on
                             # the right, a narrow band) with the hand up, then a new look
HAND_SETTLE_S = 1.0          # s after the arm reached shop_look before the hand camera's picture (estimate)
NEAR_MM = 60.0               # a product this near fetch.PICK_ZONE_CENTRE is in reach: no base move
TRACK_MM = 60.0              # after a base move the product is the torso camera's thing this near where it was (map)


def _come_near(product, hit, others, shelf, en, ko, goal=None):
    """Bring the product into the arm's reach: from the store marker it is out of it (owner 12-22). The base steps
    closer (fetch._go_to: turns and short straight drives checked against the map, the arm in its drive pose) and the
    product is found again after every step: the torso camera's thing where it was on the map, else a new look with
    both cameras. Returns (hit, others, shelf) once it is within NEAR_MM of the pick zone (`goal`, arm frame mm;
    fetch.PICK_ZONE_CENTRE by default)."""
    goal = tuple(goal) if goal is not None else fetch.PICK_ZONE_CENTRE
    tried = set()
    for i in range(fetch.APPROACH_TRIES):
        off = math.hypot(hit["centre_mm"][0] - goal[0], hit["centre_mm"][1] - goal[1])
        if off <= NEAR_MM:
            return hit, others, shelf
        fetch.log(f"the {en} is {off:.0f} mm from where I can take it: stepping closer ({i + 1}/{fetch.APPROACH_TRIES})")
        world = fetch.map_xy({"x": hit["centre_mm"][0], "y": hit["centre_mm"][1]})
        fetch._drive_pose()
        if fetch._go_to({"x": hit["centre_mm"][0], "y": hit["centre_mm"][1]}, goal, tried) is False:
            return hit, others, shelf                    # the base can't bring it any nearer
        hit, others, shelf = _refind(product, world, hit)
        if hit is None:
            raise fetch.FetchError(f"I lost the {en} while coming closer.", f"가까이 가는 동안 {ko}를 놓쳤어요.")
    raise fetch.FetchError(f"I can't get close enough to the {en}.", f"{ko}에 충분히 가까이 갈 수 없어요.")


def _refind(product, world, last):
    """The product after a base move: the torso camera's thing nearest where it was on the map (`world`), within
    TRACK_MM; else where it was on the map (the hand up while the base steps: the hand camera looks again once the
    base is there, owner 12-23: never the arm up and down on every step)."""
    seen, shelf, _ = products.capture(after=time.time() + products.FRAME_LAG_S, prior=products.taught()["shelf"])
    x, y = fetch.arm_frame(world)
    near = [t for t in seen if math.hypot(t["centre_mm"][0] - x, t["centre_mm"][1] - y) <= TRACK_MM]
    if near:
        t = min(near, key=lambda t: math.hypot(t["centre_mm"][0] - x, t["centre_mm"][1] - y))
        return {**last, **{k: t[k] for k in ("centre_mm", "front_mm", "width_mm", "height_mm")},
                **({"grasp_mm": t["grasp_mm"]} if "grasp_mm" in t else {})}, [o for o in seen if o is not t], shelf
    fetch.log("the torso camera did not tell it again: where it was on the map")
    return {**last, "centre_mm": [round(float(x), 1), round(float(y), 1)]}, seen, shelf


def _find(product):
    """Where `product` stands: the torso camera finds the shelf's lip (and what has depth), then, when the product's
    hand look is taught and the app pose products.HAND_POSE is saved, the arm goes there and the hand camera finds it
    from close (a brown glass bottle gives the torso camera no depth). Returns (hit or None, the other things there,
    the shelf's lip)."""
    data = products.taught()
    seen, shelf, color = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
    if color is not None:
        products.draw(color, seen, products.ROOT / "logs" / "shop_order_torso.jpg", lambda i, t: str(i))
    fetch.log(f"torso camera: shelf {shelf.get('kind')} z {shelf.get('z_mm')} front {shelf.get('near_mm')}, "
              f"{len(seen)} things: " + ", ".join(f"{t.get('colour')} {t['width_mm']}x{t['height_mm']} at "
                                                    f"{t['centre_mm']}" for t in seen))
    if "hand" not in data["products"].get(product, {}) or products.HAND_POSE not in motion.saved_poses():
        hit = products.find(product, seen)
        return hit, _others(hit, seen), shelf
    if shelf.get("kind") != "lip":
        raise products.ProductError("I can't see the shelf's front edge.")
    turn = _align_turn(shelf)
    if turn is not None:                                 # shop_look looks where the shelf stood when the grasp was
        fetch.log(f"the shelf stands {-turn:+.1f} deg from where shop_look looks: the base turns {turn:+.1f} deg first, "
                  f"the hand up")                        # taught (12-23: at the new store marker it looked at the wall)
        fetch._go_on()
        if fetch._turn(turn, why="to face the shelf as taught") is False:
            raise products.ProductError("I can't turn to face the shelf.")
        seen, shelf, color = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
        if shelf.get("kind") != "lip":
            raise products.ProductError("I can't see the shelf's front edge.")
    for i in range(LOOK_BACK_TRIES + 1):                # the way down kept clear of the shelf (12-23: lowered near it
        seq = arm_route.plan_saved(products.HAND_POSE)  # the hand touched it and the cans): else the base backs first,
        why = shop_pick.look_problem(seq, skills._joints(), shelf)   # the hand still up
        if why is None:
            break
        if i == LOOK_BACK_TRIES:
            raise products.ProductError("I can't get far enough from the shelf to look at it with my hand.")
        fetch.log(f"shop_look from here: {why}; backing {LOOK_BACK_M:.2f} m first")
        fetch._go_on()
        fetch._straight_clear(-LOOK_BACK_M)
        seen, shelf, color = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
        if shelf.get("kind") != "lip":
            raise products.ProductError("I can't see the shelf's front edge.")
    fetch._go_on()
    fetch.log(f"arm to {products.HAND_POSE} slowly: the hand camera looks at the shelf")
    arm_route.goto_saved(products.HAND_POSE, holding=False, speed=shop_pick.MOVE_SPEED, seq=seq)
    return _hand_find(product, seen, shelf)


def _hand_find(product, seen, shelf):
    """The hand camera's look from where the arm is (shop_look), its things paired with the torso camera's `seen`:
    (hit or None, the others, shelf)."""
    time.sleep(HAND_SETTLE_S)                            # the arm still and its pose read anew before the picture
    fetch._go_on()
    hand, img = products.hand_look(shelf, seen)
    products.draw(img, [dict(t, round=False) for t in hand], products.HAND_PICTURE, lambda i, t: str(i))
    fetch.log(f"hand camera: {len(hand)} things on the shelf: " + ", ".join(
        f"{t.get('colour')} {t['width_mm']} {'paired' if t['torso'] else 'no depth'}" for t in hand)
        + f" (tilt {products.hand_fix() or 'none'})")
    hit = products.find_by_hand(product, hand)
    if hit is None and products.taught()["products"][product].get("width_mm") is not None:
        hit = products.find(product, seen)               # the hand camera missed it (a finger in its view, 12-22):
        if hit is not None:                              # the torso camera's shape, size and colour
            hit = {**hit, "by": "torso"}
            fetch.log(f"hand camera did not find the {PRODUCTS[product][0]}: the torso camera did")
    extra = [h for h in hand if h["torso"] is None]      # what only the hand camera saw (a bottle) stands there too
    return hit, _others(hit, seen + extra), shelf


def _onto_marker(name):
    """The base's own drive ends within its goal tolerance (12-23: 24 cm short of the store marker, sent again it
    stayed): straight ahead or back onto the marker when it is more than MARKER_TOL_M off along the base's heading
    (the sideways part is logged, the base does not slide)."""
    goal = agv.marker_xy(name)
    if goal is None:
        return
    x, y, th = agv.pose()
    dx, dy = goal[0] - x, goal[1] - y
    ahead = dx * math.cos(th) + dy * math.sin(th)
    side = -dx * math.sin(th) + dy * math.cos(th)
    if abs(ahead) <= MARKER_TOL_M:
        return
    ahead = max(-MARKER_FIX_MAX_M, min(MARKER_FIX_MAX_M, ahead))
    fetch.log(f"the base stopped {ahead:+.2f} m from the {name} marker along its heading ({side:+.2f} m to the side): "
              f"straight onto it")
    fetch._go_on()
    fetch._straight_clear(ahead)


def _wrap(rad):
    return (rad + math.pi) % (2 * math.pi) - math.pi


def sweet_spot(taught):
    """Where in the arm frame (mm) a product is grasped with the most room in the joints: SWEET_SIDE_MM to the right
    of the taught grasp and SWEET_DEPTH_MM deeper along the taught shelf direction (offline IK, 12-23: every place
    within 50 mm of it is reachable with 15-30 deg to the joints' limits; the taught grasp itself is 50 mm from the
    edge, products further left of it out of reach)."""
    g = np.array(taught["grasp_mm"][:2], float)
    if "dir" not in taught or taught.get("slot"):   # a grasp the owner showed at that place: its own point
        return g
    d = np.array(taught["dir"][:2], float)
    d = d / np.linalg.norm(d)
    return g + np.array([d[1], -d[0]]) * SWEET_SIDE_MM + d * SWEET_DEPTH_MM


def stand_pose(g_mm, d, pose, yaw, t, taught, back_m=0.0):
    """The base pose (x, y, theta; map) from which the product's grasp point `g_mm` (arm frame now, at base `pose`)
    stands at sweet_spot() and the shelf's direction `d` (arm frame now) as when the grasp was taught (taught "dir"),
    `back_m` further back along that heading. Nothing moves."""
    turn = math.atan2(d[1], d[0]) - math.atan2(taught["dir"][1], taught["dir"][0])   # + left: things turn right
    th = _wrap(pose[2] + turn)
    w = np.array(pose[:2]) + fetch._rot(math.degrees(pose[2])) @ fetch.to_base(g_mm[:2], yaw, t)   # map, m
    p = w - fetch._rot(math.degrees(th)) @ fetch.to_base(sweet_spot(taught), yaw, t)
    return float(p[0] - back_m * math.cos(th)), float(p[1] - back_m * math.sin(th)), th


def drive_plan(pose, goal, run_m, side_ok_m=0.0):
    """[("back", m), ("turn", deg), ("straight", m), ("turn", deg)] that bring the base from `pose` to `goal` (x, y,
    theta): straight back first when the goal is less than `run_m` ahead and to a side (the turns stay small near
    the shelf), then a turn, a straight drive and the last turn. Steps too small to drive are left out. A goal at
    most `side_ok_m` to a side and facing within ALIGN_DEG: straight ahead or back only (the hand's centring takes
    the rest, owner 12-24: it turned 26 deg for 1.5 cm)."""
    steps = []
    x, y, th = pose
    u = np.array([math.cos(th), math.sin(th)])
    v = np.array(goal[:2]) - [x, y]
    along, side = float(v @ u), float(u[0] * v[1] - u[1] * v[0])
    if abs(side) <= side_ok_m and abs(math.degrees(_wrap(goal[2] - th))) < ALIGN_DEG:
        return [("straight", along)] if abs(along) > STAND_POS_M else []
    if abs(side) > STAND_POS_M and along < run_m:
        b = min(run_m - along, STAND_BACK_MAX_M)
        steps.append(("back", b))
        x, y = x - b * u[0], y - b * u[1]
        v = np.array(goal[:2]) - [x, y]
    head = th
    if float(np.linalg.norm(v)) > STAND_POS_M:
        head = math.atan2(v[1], v[0])
        dist = float(np.linalg.norm(v))
        if abs(_wrap(head - th)) > math.pi / 2:          # behind: drive backwards
            head, dist = _wrap(head + math.pi), -dist
        if abs(math.degrees(_wrap(head - th))) >= STAND_DEG:
            steps.append(("turn", math.degrees(_wrap(head - th))))
        else:
            head = th
        steps.append(("straight", dist))
    last = math.degrees(_wrap(goal[2] - head))
    if abs(last) >= STAND_DEG:
        steps.append(("turn", last))
    return steps


def _stand_for(product, en):
    """The base to where the product stands for the arm as it stood when the grasp was taught (wherever it is on
    the shelf, owner 12-23), STAND_BACK_M back from there: the torso camera finds it (the hand up), the base turns,
    drives straight and turns, and the torso camera looks again, at most STAND_TRIES times. False when the torso
    camera does not find it (the look from the store goes on as before)."""
    taught = shop_pick.taught()
    data = products.taught()
    for i in range(STAND_TRIES):
        try:
            seen, shelf, color = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
            if color is not None:
                products.draw(color, seen, products.ROOT / "logs" / "shop_order_torso.jpg", lambda i, t: str(i))
            hit = products.find(product, seen) if shelf.get("kind") == "lip" else None
        except products.ProductError as e:
            fetch.log(f"standing for the {en}: {e}")
            return False
        if hit is None:
            fetch.log(f"the torso camera does not find the {en} to stand by it")
            return False
        g = shop_pick.grasp_point(dict(hit, id=product), shelf)
        if i == 0:                                       # the taught grasp nearest the product (owner 12-24)
            shop_pick.use(shop_pick.nearest(g))
            taught = shop_pick.taught()
            fetch.log(f"grasp taught at {taught.get('slot', 'first')} ({taught['grasp_mm'][:2]}) for the {en}")
        pose = agv.pose()
        goal = stand_pose(g, shelf["dir"], pose, fetch.arm_yaw(), fetch.arm_xy(), taught, STAND_BACK_M)
        steps = drive_plan(pose, goal, STAND_RUN_M, STAND_SIDE_OK_M)
        fetch.log(f"torso camera: the {en} at {[round(float(v)) for v in g[:2]]} mm; standing for it at "
                  f"({goal[0]:.3f}, {goal[1]:.3f}, {math.degrees(goal[2]):.1f} deg): "
                  + (", ".join(f"{k} {v:+.2f}" for k, v in steps) or "here already"))
        if not steps:
            return True
        while steps:                                    # each step from where the base really is: a drive cut
            k, v = steps.pop(0)                         # short by an obstacle must not push the rest at the shelf
            fetch._go_on()
            if k == "turn":
                if fetch._turn(v, why=f"to stand for the {en}") is False:
                    raise fetch.FetchError(f"I can't turn to reach the {en}.", "상품 쪽으로 돌 수 없어요.")
            elif k == "back":
                fetch._straight_clear(-v)
                steps = drive_plan(agv.pose(), goal, -math.inf, STAND_SIDE_OK_M)   # no second back
            else:
                fetch._straight_clear(v)
                last = math.degrees(_wrap(goal[2] - agv.pose()[2]))
                steps = [("turn", last)] if abs(last) >= STAND_DEG else []
    return True


def _arm_to_map(p_mm, pose, yaw, t):
    return np.array(pose[:2]) + fetch._rot(math.degrees(pose[2])) @ fetch.to_base(p_mm[:2], yaw, t)


def _map_to_arm(w, pose, yaw, t):
    b = fetch._rot(-math.degrees(pose[2])) @ (np.asarray(w, float) - pose[:2])
    return fetch._rot(-yaw) @ (b - t) * 1000.0


def carried(things, shelf, before, after, yaw, t):
    """`things` and the lip `shelf` (arm frame mm, seen with the base at map pose `before`) as seen with the base at
    `after`: (things, shelf). Nothing moves."""
    out = []
    for th in things:
        th = dict(th)
        for k in ("centre_mm", "front_mm", "grasp_mm"):
            if k in th:
                q = _map_to_arm(_arm_to_map(th[k], before, yaw, t), after, yaw, t)
                th[k] = [round(float(q[0]), 1), round(float(q[1]), 1), *th[k][2:]]
        out.append(th)
    sup = dict(shelf)
    if "dir" in shelf and "near_mm" in shelf:
        d = np.array(shelf["dir"][:2], float)
        d = d / np.linalg.norm(d)
        p0 = _map_to_arm(_arm_to_map(d * shelf["near_mm"], before, yaw, t), after, yaw, t)
        d2 = fetch._rot(math.degrees(before[2] - after[2])) @ d
        sup["dir"] = [float(d2[0]), float(d2[1]), *shelf["dir"][2:]]
        sup["near_mm"] = float(p0 @ d2)
    return out, sup


def low_plan_problem(steps, pose, shelf, yaw, t):
    """Why `steps` (drive_plan) must not run with the arm at shop_look by the lip `shelf` (seen at map pose `pose`),
    None when they may: every turn at most LOW_TURN_MAX_DEG with the fingertips LOW_CLEAR_MM in front of the lip at
    every angle, every drive with them at most shop_pick.TIPS_OVER_LIP_MM past it. Nothing moves."""
    x, y, th = pose
    for k, v in steps:
        if k == "turn":
            if abs(v) > LOW_TURN_MAX_DEG:
                return f"a {v:+.0f} deg turn"
            for i in range(1, LOW_SWEEP_STEPS + 1):
                at = (x, y, th + math.radians(v) * i / LOW_SWEEP_STEPS)
                clear = shop_pick.look_clearance(carried([], shelf, pose, at, yaw, t)[1])
                if clear is not None and clear < LOW_CLEAR_MM:
                    return f"turning {v:+.0f} deg the fingertips come {clear:.0f} mm from the lip"
            th += math.radians(v)
        else:
            m = -v if k == "back" else v
            x, y = x + m * math.cos(th), y + m * math.sin(th)
            clear = shop_pick.look_clearance(carried([], shelf, pose, (x, y, th), yaw, t)[1])
            if clear is not None and clear < -shop_pick.TIPS_OVER_LIP_MM:
                return f"after {k} {v:+.2f} m the fingertips {-clear:.0f} mm past the lip"
    return None


def _turn_low(deg, why):
    """fetch._turn without its drive pose: the arm stays where it is (shop_look). False when it must not."""
    if fetch.stay_put or fetch._charging():
        fetch.log("not turning: Patrol is off or on the charger")
        return False
    if fetch._sweep_blocked(deg, "turning"):
        return False
    fetch.log(f"turning {deg:+.0f} deg with the arm down {why}")
    x, y, th = agv.pose()
    target = th + math.radians(deg)

    def rest():
        left = _wrap(target - agv.pose()[2])
        return (None, "done") if abs(left) < math.radians(fetch.TURN_MIN_DEG) else agv.turn_by(left)
    ok, msg = agv.turn_by(math.radians(deg))
    if not ok:
        raise fetch.FetchError(f"I couldn't turn ({msg}).")
    fetch._wait_drive(again=rest, goal=(x, y, target))
    return True


def _reposition_low(product, hit, others, shelf, en):
    """With the arm at shop_look and no straight step bringing the product into reach: the base stands for it with the
    arm down (owner 12-24: the hand goes down once at the shelf, the hand camera does the rest): back, a small turn,
    straight and the last turn (drive_plan to stand_pose), every step checked against the lip first (low_plan_problem)
    and planned again after the back; then the hand camera looks and _close_in brings it into reach. (hit, others,
    shelf) as _close_in, None when the base can't do it with the arm down (the hand-up way then)."""
    taught = shop_pick.taught()
    if taught is None or "dir" not in taught or "dir" not in shelf:
        return None
    yaw, t = fetch.arm_yaw(), fetch.arm_xy()
    start = agv.pose()
    g = shop_pick.grasp_point(dict(hit, id=product), shelf)
    goal = stand_pose(g, shelf["dir"], start, yaw, t, taught, STAND_BACK_M)
    steps = drive_plan(start, goal, STAND_RUN_M, STAND_SIDE_OK_M)
    why = low_plan_problem(steps, start, shelf, yaw, t)
    fetch.log(f"standing for the {en} with the arm down: " + (", ".join(f"{k} {v:+.2f}" for k, v in steps)
                                                             or "here already") + (f" refused: {why}" if why else ""))
    if why is not None or not steps:
        return None
    while steps:
        k, v = steps.pop(0)
        fetch._go_on()
        if k == "turn":
            if _turn_low(v, f"to stand for the {en}") is False:
                return None
        elif k == "back":
            fetch._straight_clear(-v)
            now = agv.pose()
            steps = drive_plan(now, goal, -math.inf, STAND_SIDE_OK_M)
            sup = carried([], shelf, start, now, yaw, t)[1]
            why = low_plan_problem(steps, now, sup, yaw, t)
            if why is not None:
                fetch.log(f"the rest with the arm down refused: {why}")
                return None
        else:
            fetch._straight_clear(v)
            last = math.degrees(_wrap(goal[2] - agv.pose()[2]))
            steps = [("turn", last)] if abs(last) >= STAND_DEG else []
    seen, sup = carried([hit] + list(others), shelf, start, agv.pose(), yaw, t)
    got = _hand_find(product, seen, sup)
    if got[0] is None:
        got = _hand_find(product, seen, sup)
    if got[0] is None:
        fetch.log(f"the hand camera did not make out the {en} after standing for it: where it was, moved with the base")
        got = (seen[0], got[1], got[2])
    return _close_in(product, *got, en)


def _align_turn(shelf):
    """The base's turn (deg, + left) that brings the shelf's lip to the direction it had when the grasp was taught
    (shop_look looks there), None when it is within ALIGN_DEG or nothing is taught."""
    t = shop_pick.taught()
    if t is None or "dir" not in shelf:
        return None
    c, w = np.array(shelf["dir"][:2], float), np.array(t["shelf"]["dir"][:2], float)
    phi = math.degrees(math.atan2(c[0] * w[1] - c[1] * w[0], float(c @ w)))   # things turn by -turn in the arm frame
    return None if abs(phi) < ALIGN_DEG else -phi


def _pick_goal(shelf):
    """Where the base brings the product for a pick from shop_look (arm frame, mm): the lip LIP_GOAL_MM out, the
    product's middle behind it, SIDE_GOAL_MM to the arm's right."""
    d = np.array(shelf["dir"][:2], float)
    d = d / np.linalg.norm(d)
    p = d * (LIP_GOAL_MM + products.TRUE_WIDTH_MM["soymilk"] / 2) + np.array([d[1], -d[0]]) * SIDE_GOAL_MM
    return float(p[0]), float(p[1])


def _forward():
    """The base's straight ahead as a unit vector in the arm frame now."""
    return np.array([1.0, 0.0]) @ fetch._rot(-fetch.arm_yaw()).T


def _moved(things, shift):
    """`things` (arm frame mm) as seen after the base moved: every place shifted by `shift` (x, y mm)."""
    out = []
    for t in things:
        t = dict(t)
        for k in ("centre_mm", "front_mm", "grasp_mm"):
            if k in t:
                t[k] = [round(float(t[k][0] + shift[0]), 1), round(float(t[k][1] + shift[1]), 1), *t[k][2:]]
        out.append(t)
    return out


def _close_in(product, hit, others, shelf, en):
    """With the arm at shop_look: the base straight ahead (no turn, the arm stays down) by the least of
    CLOSE_STEP_M steps that brings the product into the pick's reach, the fingertips never more than
    shop_pick.TIPS_OVER_LIP_MM past the lip's front; then the hand camera looks again from there. (hit, others,
    shelf) when the product is in reach (no move when it is already), None when no straight step brings it."""
    look = motion.saved_poses()[products.HAND_POSE]
    g = shop_pick.grasp_point(dict(hit, id=product), shelf)
    if shop_pick.can_pick(g, shelf, look):
        fetch.log(f"the {en} is in reach from shop_look: no step closer, the arm stays down")
        return hit, others, shelf
    f = _forward()
    d = np.array(shelf["dir"][:2], float)
    d = d / np.linalg.norm(d)
    t = shop_pick.taught() or {}
    sweet = sweet_spot(t) if "grasp_mm" in t else np.array(g[:2], float)
    fits = []                                    # every step that brings it into reach: the one nearest the sweet
    for s in np.arange(CLOSE_STEP_M, CLOSE_MAX_M + 1e-9, CLOSE_STEP_M):   # spot, not the first (12-23: the first
        shift = -f * s * 1000.0                  # left the grasp at the edge of the arm's reach)
        sup = dict(shelf, near_mm=float(shelf["near_mm"] + shift @ d))
        clear = shop_pick.look_clearance(sup)
        if clear is not None and clear < -shop_pick.TIPS_OVER_LIP_MM:
            break
        g2 = np.array([g[0] + shift[0], g[1] + shift[1], g[2]])
        if shop_pick.can_pick(g2, sup, look):
            fits.append((float(np.linalg.norm(g2[:2] - sweet)), float(s)))
    if fits:
        if True:
            s = min(fits)[1]
            shift = -f * s * 1000.0
            fetch.log(f"the {en} comes into reach {s:.2f} m straight ahead (nearest the arm's sweet spot of "
                      f"{len(fits)} steps): the base comes in, the arm stays down")
            fetch._go_on()
            went = fetch._straight_clear(float(s))
            shift = -f * float(went) * 1000.0
            sup = dict(shelf, near_mm=float(shelf["near_mm"] + shift @ d))
            seen = _moved([hit] + list(others), shift)   # the torso camera's things where they are now (its view
            got = _hand_find(product, seen, sup)         # is behind the arm): the hand camera looks again
            if got[0] is None:                           # once more before anything else
                got = _hand_find(product, seen, sup)
            if got[0] is None and seen:                  # 12-23: the carton split in two narrow parts by its print
                fetch.log(f"the hand camera did not make out the {en} from here: where the look before saw it, "
                          f"moved with the base (the centring checks its colour)")
                return seen[0], got[1], got[2]
            true = products.TRUE_WIDTH_MM.get(product)
            if (got[0] is not None and true and got[0].get("width_mm", true) < PARTIAL_SHARE * true
                    and hit.get("width_mm", 0) > got[0]["width_mm"]):
                fetch.log(f"the {en} seen only {got[0]['width_mm']:.0f} mm wide from here (behind a finger): where "
                          f"the look before saw it, moved with the base")   # 12-23: its centre came out 17 mm off
                return seen[0], got[1], got[2]
            return got
    fetch.log(f"no straight step brings the {en} into reach from shop_look")
    return None


def _at_look():
    """True when the arm stands at shop_look (the hand camera's look), False when not, None when it can't be read."""
    try:
        return products.hand_ready()
    except Exception:
        return None


def _others(hit, things):
    if hit is None:
        return list(things)
    return [t for t in things if math.hypot(t["centre_mm"][0] - hit["centre_mm"][0],
                                            t["centre_mm"][1] - hit["centre_mm"][1]) >= products.SAME_MM]


def _at_counter(say, en=""):
    """At the counter marker: the table is found by the cameras, not by the marker (it may have been moved a little
    or its height changed; owner 12-22). Holding the product: fetch's put down (the table seen, the base steps
    closer or turns until a free spot of it is in reach, put down at the height seen). With an empty hand (picking
    off): the table is only looked for and logged."""
    if fetch.state().get("holding"):
        _put_down(en)
        return
    far = fetch.far_table()
    if far is None:
        fetch.log("no table in view at the counter")
    else:
        fetch.log(f"the table at ({far['x']:.0f}, {far['y']:.0f}) mm, its top at {far['table']:.0f} mm "
                  f"({far['camera']} camera): with the product I would put it down there")


BACK_MAX_M = 0.5             # the base backs from the shelf at most this far after a pick (it stepped ~0.25 m closer)
BACK_MIN_M = 0.03            # ... short of that by more than this: logged
BACK_ALWAYS_M = 0.10         # ... and at least this far, also when it took the product from where it stood (owner 12-23:
                             # the store marker moved close to the shelf)


def _back_to(pose):
    """The base straight back (slowly, no turn: the hand is still low in front of the shelf) by how far it stands
    from `pose` (x, y, theta: where it was at the store marker), BACK_ALWAYS_M at least, the arm where the pick left
    it (owner 12-23)."""
    x, y, _ = agv.pose()
    dist = min(max(math.hypot(x - pose[0], y - pose[1]), BACK_ALWAYS_M), BACK_MAX_M)
    fetch.log(f"backing {dist:.2f} m away from the shelf before the arm goes up")
    got = fetch._straight_clear(-dist)           # AXIS_SPEED, 5 cm/s
    if got is not None and abs(got) + BACK_MIN_M < dist:
        fetch.log(f"backed only {abs(got):.2f} m: something behind")


def _put_down(en):
    """The held product onto the table: the base brings its spot (FAR_IN_MM in from the edge) into reach, then the
    arm puts it down there (tasks/shop_pick.py) and goes up again."""
    _head_ahead()                                # the head camera looks ahead too (12-23: turned right it found
    far = None                                   # another table 1.6 m away when the torso camera missed once)
    for _ in range(TABLE_TRIES):
        far = fetch.far_table()
        if far is not None and far["camera"] == "torso":
            break
    if far is None:
        raise fetch.FetchError(*shop_pick.NO_TABLE)
    w = fetch.map_xy(far)
    fetch.log(f"the table at ({far['x']:.0f}, {far['y']:.0f}) mm, its top at {far['table']:.0f} mm ({far['camera']} "
              f"camera)" + (f", map ({w[0]:.2f}, {w[1]:.2f})" if w is not None else ""))
    fetch._go_to(far, shop_pick.PLACE_GOAL_MM, set(), holding=True)
    far = fetch.far_table() or far
    shop_pick.put_down((far["x"], far["y"]), far["table"], en)


def kiosk_state(st=None):
    """The order as the kiosk shows it: {"product", "step" (0-4), "state" (running / paused / stopped / failed / done / idle),
    "reason" (why it failed), "since"}; product None when the last task was no shop order."""
    st = fetch.state() if st is None else st
    task = st.get("task") or {}
    product = task.get("shop") if isinstance(task, dict) else None
    if product is None:
        return {"product": None, "step": 0, "state": "idle", "reason": None, "since": None}
    state = STATES.get(st.get("status"), "running")
    if state == "running" and st.get("paused"):
        state = "paused"                         # the kiosk shows Play: /tasks/resume goes on where it was
    step = DELIVERED_STEP if state == "done" else KIOSK_STEP.get(st.get("step"), _last_step(st.get("log") or []))
    reason = next((line.split(FAILED_PREFIX, 1)[1] for line in reversed(st.get("log") or []) if FAILED_PREFIX in line),
                  None) if state == "failed" else None
    return {"product": product, "step": step, "state": state, "reason": reason, "since": st.get("since")}


def _last_step(log):
    """The kiosk step of the last shop step in the log (a stopped or failed order keeps no "step")."""
    for line in reversed(log):
        for name, n in KIOSK_STEP.items():
            if line.endswith(name):
                return n
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["state"]:
        print(json.dumps(kiosk_state(), indent=1))
    else:
        print(__doc__)

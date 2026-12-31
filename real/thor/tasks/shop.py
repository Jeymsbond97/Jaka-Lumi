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
import threading
import time
from pathlib import Path

import numpy as np

from manipulation import arm_route, skills
from robot import agv
from robot import motion
from tasks import fetch
from tasks import shop_pick
from vision import camview, products, table_rim

ROOT = Path(__file__).resolve().parents[1]      # the project folder
CONFIG_FILE = ROOT / "data" / "shop.json"
DEFAULTS = {"shelf": "shelf", "counter": "counter", "pick": False, "off": [], "counter_mm": 770.0}   # off: products not sold for now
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
    threading.Thread(target=_warm_up, daemon=True).start()
    own = fetch.drive_arm, fetch._aim_head, fetch._straight_clear, fetch._drive_pose, fetch._grip_holds
    fetch.drive_arm = lambda: UP_POSE            # every empty-arm drive pose of this order (fetch._drive_pose, also in
                                                 # its turns) is the hand up; put back when the order ends
    fetch._aim_head = lambda thing=None, wait=True: None   # the head is not held on the product while the base steps
                                                 # closer (the torso camera finds it again): it faces where Lumi drives

    def straight(*a, **k):                       # a turn's check looks the way it turns: ahead again before driving
        if len(a) < 2:
            k.setdefault("speed", STRAIGHT_M_S)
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


def _warm_up():
    """The model of Lumi's own body read (3 s) while the base drives, not at the shelf."""
    try:
        from manipulation import flower
        flower._body_mesh()
    except Exception as e:
        fetch.log(f"body model not read yet: {e!r}")


def _head_ahead():
    try:
        fetch.head_ahead()
    except Exception as e:                       # a head error never ends the order
        fetch.log(f"head not turned ahead: {e!r}")


def _order(product, say, cfg, en, ko, again=False):
    try:
        fetch._step(STEP_SHELF)
        fetch._drive_pose()
        fetch._drive_to({"marker": cfg["shelf"]}, say)
        fetch._waist_front()                     # the shelf is looked at and measured from the front only
        _onto_marker(cfg["shelf"])
        fetch._step(STEP_FIND)
        lift = (products.taught()["shelf"] or {}).get("lift_mm")
        if lift is not None:
            fetch._lift_to(lift)                 # the camera sees the shelf as it did when the products were taught
        try:
            planned = False
            at_store = agv.pose()                # where the base stood at the store marker: back here with the
            _planned.clear()
            if cfg["pick"] and shop_pick.taught() and "hand" in products.taught()["products"].get(product, {}):
                try:
                    _lower_early()
                    planned = _stand_for(product, en) == HERE   # wherever it stands on the shelf
                finally:
                    _lowered()                   # after an error too: the arm stands still before anything else moves
            got = _look_then_step(product, en) if planned else None
            hit, others, shelf = got or _find(product, face=not planned)   # product before the arm goes up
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
            elif cfg["pick"] and shop_pick.taught():   # out of reach: once more from the store marker with a new look, then
                fetch._drive_pose()                     # it says so. Never round the shelf (12-30: it drove in and out of it
                if again:                               # and off to the side for a can)
                    raise fetch.FetchError(f"I can't get close enough to the {en}.", f"{ko}에 충분히 가까이 갈 수 없어요.")
                fetch.log(f"the {en} out of reach: once more from the store marker")
                return _order(product, say, cfg, en, ko, again=True)
            else:                                       # picking off: the hand up, closer, as before
                fetch._drive_pose()
                hit, others, shelf = _come_near(product, hit, others, shelf, en, ko)
        except products.ProductError as e:
            raise fetch.FetchError(str(e)) from e
        except FromHere:                         # the base stopped 9 cm beside the marker (12-30); ordered again it stood
            fetch._drive_pose()                  # right and took the can: so once by itself, the hand up first
            if again:
                raise
            fetch.log(f"the {en} not from here: once more from the store marker")
            shop_pick.use(None)
            return _order(product, say, cfg, en, ko, again=True)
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
            shop_pick.pick(product, hit, shelf, en, ko, step_back=lambda: _back_to(at_store, shelf), others=others)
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
    finally:
        shop_pick.camera_drop()


PARTIAL_SHARE = 0.7         # a product seen narrower than this share of its true width is partly hidden
SWEET_SIDE_MM = 100.0        # sweet_spot: this far right of the taught grasp ...
SWEET_DEPTH_MM = 50.0        # ... and this far deeper into the shelf
STAND_BACK_M = 0.18          # the base stands this far back from where the grasp was taught (the lip about as far as
                             # at the store marker), the hand up; the arm goes down to shop_look there and closes in
STAND_LOOKS = 3              # looks of the torso camera for it from one place
STAND_TRIES = 3              # torso looks and drives to stand for the product at most
STAND_POS_M = 0.015          # nearer than this: no drive
STAND_SIDE_OK_M = 0.03       # this near to a side (and facing within ALIGN_DEG): no turn, the hand centres it
LOW_TURN_MAX_DEG = 15.0      # with the arm down at shop_look the base turns at most this far (else the hand goes up)
LOW_CLEAR_MM = 20.0          # ... and the fingertips stay this far in front of the lip all the way round
LOW_SWEEP_STEPS = 8          # a turn is checked at this many angles
STAND_DEG = 2.0              # a turn smaller than this: none
STAND_RUN_M = 0.35           # a goal to a side less than this far ahead: the base backs first (small turns)
STAND_BACK_MAX_M = 0.4       # ... at most this far
SIDE_TURN_MAX_DEG = 60.0     # never backwards from the store place (_never_back): to the side by a turn of at most this
TABLE_TRIES = 6             # looks for a free spot on the table at most (beside another product some looks show none, 12-30)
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


def _find(product, face=True):
    """Where `product` stands: the torso camera finds the shelf's lip (and what has depth), then, when the product's
    hand look is taught and the app pose products.HAND_POSE is saved, the arm goes there and the hand camera finds it
    from close (a brown glass bottle gives the torso camera no depth). Returns (hit or None, the other things there,
    the shelf's lip). `face`: the base first turns to the shelf as taught; not when _stand_for found the way from how it
    stands (12-29: the turn put the soymilk out of the reach that had just been worked out)."""
    data = products.taught()
    known = list(_seen_here) if not face else []
    _seen_here.clear()
    if known:
        (seen, shelf), color = known, None
    else:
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
    turn = _align_turn(shelf) if face else None
    if turn is not None:
        hit = products.find(product, seen)               # in reach as the base stands: turned away from it the waist had
        if hit is not None and _ahead_and_turn(product, hit, _others(hit, seen), shelf) is not None:   # to go 30 deg (12-29)
            turn = None
    tucked = turn is not None and shop_pick.at_carry()   # lowered already: not up again for the turn (owner, 12-30)
    if turn is not None:                                 # shop_look looks where the shelf stood when the grasp was
        fetch.log(f"the shelf stands {-turn:+.1f} deg from where shop_look looks: the base turns {turn:+.1f} deg first, "
                  f"the hand {'tucked in' if tucked else 'up'}")     # taught (12-23: at the new store marker it looked at the wall)
        fetch._go_on()
        if fetch._turn(turn, why="to face the shelf as taught", **({"tucked": True} if tucked else {})) is False:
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
        known = []
        seen, shelf, color = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
        if shelf.get("kind") != "lip":
            raise products.ProductError("I can't see the shelf's front edge.")
    fetch._go_on()
    fetch.log(f"arm to {products.HAND_POSE} slowly: the hand camera looks at the shelf")
    arm_route.goto_saved(products.HAND_POSE, holding=False, speed=LOOK_SPEED, seq=seq, last_speed=shop_pick.CARRY_SPEED)
    hit = products.find(product, seen) if known else None
    if hit is not None:                                  # seen from right here before the arm came down: no second look
        return hit, _others(hit, seen), shelf
    return _hand_find(product, seen, shelf)


LOOK_SPEED = "normal"        # the arm's way to shop_look, its last move down by the shelf shop_pick.MOVE_SPEED (12-29: 106 s
                             # when all of it was slow)
LOOK_TRIES_MOVED = 2         # ... and after a step straight in: where the base brought it is known (12-29: 16 s of looks)
LOOK_TRIES = 3               # looks of the torso camera for a product before the hand camera is asked


def _torso_find(product, seen, shelf, moved):
    """`product` by its kept looks with the torso camera, the arm at shop_look: (hit, others, shelf), None when it has no
    looks or is not made out in LOOK_TRIES looks. `seen`: the things of the look before, `moved` when the base or the
    waist moved since (then only for what stands beside it)."""
    if not products.taught()["products"].get(product, {}).get("looks"):
        return None
    now, sup = ([], shelf) if moved else (seen, shelf)
    for _ in range(LOOK_TRIES_MOVED if moved else LOOK_TRIES):
        fetch._go_on()
        try:
            new, lip, _ = products.capture(after=time.time() + products.FRAME_LAG_S, prior=shelf)
        except products.ProductError as e:
            fetch.log(f"torso camera: {e}")
            continue
        if lip.get("kind") != "lip":
            continue
        now, sup = products.together(now, new), lip
        hit = products.find(product, now)
        if hit is not None:
            fetch.log(f"torso camera: the {PRODUCTS[product][0]} at {hit['centre_mm']}, cost {hit['cost']}, "
                      f"{len(now)} things there")
            return hit, _others(hit, products.together(seen, now)), sup
    return None


def _hand_find(product, seen, shelf, moved=False):
    """Where the product is, the arm at shop_look: the torso camera by the product's kept looks first (the gripper's
    fingers cover much of the hand camera's view since 12-28: a can stood wholly behind one), else the hand camera, its
    things paired with the torso camera's `seen`: (hit or None, the others, shelf)."""
    fetch._go_on()
    got = _torso_find(product, seen, shelf, moved)
    if got is not None:
        return got
    time.sleep(HAND_SETTLE_S)                            # the arm still and its pose read anew before the picture
    shop_pick.camera_drop()                              # hand_look opens it itself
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


_seen_here = []              # [things, shelf] of that look: _find goes on with it, the base has not moved since
HERE = "here"                # _stand_for: the product is taken from where the base stands (a step ahead and the waist at most)


class FromHere(fetch.FetchError):
    """The product is out of reach only from where the base stopped."""


def _never_back(steps, pose, goal, en):
    """`steps` without backing away: the base never goes behind the store place (what stands there is right behind it;
    owner, 12-29). A way that starts backwards is planned again as a turn, straight ahead and the last turn; the order
    ends and says so when that would go backwards too or turn further than SIDE_TURN_MAX_DEG."""
    if not any(k == "back" or k == "straight" and v < 0 for k, v in steps):
        return steps
    steps = drive_plan(pose, goal, -math.inf, STAND_SIDE_OK_M)
    if any(k == "straight" and v < 0 or k == "turn" and abs(v) > SIDE_TURN_MAX_DEG for k, v in steps):
        fetch.log(f"the {en} only by backing away from the store place: not done")
        raise FromHere(f"I can't reach the {en} from here.", "여기서는 상품에 손이 닿지 않아요.")
    return steps


def _likeness(product, seen):
    """How like `product` each thing seen is, for the log."""
    known = products.taught()["products"].get(product, {})
    if not known.get("looks"):
        return f"{len(seen)} things"
    return ", ".join(f"{t.get('colour')} {products.look_cost(t, known)[0]:.2f}" for t in seen if "hist" in t) or "nothing there"


_planned = []                # _stand_for's way (m, deg) to the product, for _close_in from the same place
_lowering = {}               # the arm on its way to shop_carry while the torso camera looks (_lower_early)


def _lower_early():
    """At the shelf the empty arm goes down to shop_carry, tucked in front of the body and out of the torso camera's view,
    while that camera looks and the way is worked out (12-30: 24 s stood at the shelf). Not when its way there comes
    near the shelf as taught, nor when the arm is not up. _lowered() waits for it."""
    shelf = products.taught().get("shelf")
    if shelf is None or shop_pick.CARRY_POSE not in motion.saved_poses() or arm_route.where() != UP_POSE:
        return
    try:
        seq = arm_route.plan_saved(shop_pick.CARRY_POSE)
        if not seq or shop_pick.shelf_problem([skills._joints()] + [j for _, j in seq], shelf):
            return
    except arm_route.RouteError:
        return

    def run():
        try:
            arm_route.goto_saved(shop_pick.CARRY_POSE, speed=LOOK_SPEED, seq=seq)
        except Exception as e:
            _lowering["error"] = e
    _lowering.clear()
    _lowering["thread"] = threading.Thread(target=run, name="shop arm down", daemon=True)
    _lowering["thread"].start()


def _lowered():
    """Waits for _lower_early()'s move, before the base, the waist or the arm moves on; its error (a STOP) is raised here."""
    t = _lowering.pop("thread", None)
    if t is not None:
        t.join()
    e = _lowering.pop("error", None)
    if e is not None:
        raise e
    fetch._go_on()


def _look_then_step(product, en):
    """From shop_carry on to shop_look at the store marker, then _stand_for's step to the shelf with the hand down (owner,
    12-30: never down beside the shelf, it could touch it there) and a new look. (hit, others, shelf), None when there is
    no such step or the way is not clear (_find looks anew)."""
    if not _planned or not _seen_here or not _planned[0][0] or not shop_pick.at_carry():
        return None
    (m, deg), (seen, shelf) = _planned.pop(), list(_seen_here)
    _seen_here.clear()
    yaw, t, start = fetch.arm_yaw(), fetch.arm_xy(), agv.pose()
    seq = arm_route.plan_saved(products.HAND_POSE)
    why = shop_pick.look_problem(seq, skills._joints(), shelf)
    if why is not None:
        fetch.log(f"shop_look from here: {why}")
        return None
    x, y, th = start
    there = carried(seen, shelf, start, (x + m * math.cos(th), y + m * math.sin(th), th), yaw, t)[1]
    room = shop_pick.look_clearance(there)
    if room is not None and room < LOW_CLEAR_MM:
        fetch.log(f"no step of {m:.2f} m with the hand down: the fingertips {room:.0f} mm from the lip")
        return None
    fetch.log(f"arm to {products.HAND_POSE}, then {m:.2f} m straight ahead")
    arm_route.goto_saved(products.HAND_POSE, holding=False, speed=LOOK_SPEED, seq=seq, last_speed=shop_pick.CARRY_SPEED)
    for _ in range(STEP_GOES):                           # the drive is timed and ends a few cm short: the rest once more
        x, y, _th = agv.pose()
        rest = m - math.hypot(x - start[0], y - start[1])
        if rest < STEP_REST_M or _step_low(rest) < rest - 1e-6:
            break
    fetch._go_on()
    seen, sup = carried(seen, shelf, start, agv.pose(), yaw, t)
    try:
        new, lip = products.capture(after=time.time() + products.FRAME_LAG_S, prior=sup)[:2]
    except products.ProductError as e:
        fetch.log(f"torso camera: {e}")
        new, lip = [], None
    hit = products.find(product, new) if lip is not None and lip.get("kind") == "lip" else None
    if hit is not None:
        fetch.log(f"torso camera: the {en} at {hit['centre_mm']}, cost {hit['cost']}, {len(new)} things there")
        return hit, _others(hit, new), lip
    hit = products.find(product, seen)                   # not made out this time: where the look before saw it, moved with
    if hit is None:                                      # the base (the hand camera's centring checks its colour)
        return None
    fetch.log(f"the {en} not made out from here: where the look before saw it, moved with the base")
    return hit, _others(hit, seen), sup


def _free_low(m, tell=False):
    """How far (m, at most `m`) the way straight ahead is free with the hand down at shop_look. The base's sensors give only
    the distance to the nearest thing: when that is as far as Lumi's own hand is, it is the hand (12-30: 0.24 m were free
    with the hand up and 0.15 m with it down); anything nearer ends the way as ever. `tell`: logs what it was."""
    x, y, th = agv.pose()
    c, s = math.cos(th), math.sin(th)
    hand = [(x + c * px - s * py, y + s * px + c * py) for px, py in fetch.arm_points()]
    free, last, own = 0.0, agv.clearance(x, y), False
    for k in range(1, math.ceil(m / fetch.PROBE_STEP_M - 1e-9) + 1):
        at = min(k * fetch.PROBE_STEP_M, m)
        px, py = x + at * c, y + at * s
        near = agv.clearance(px, py)
        if near < fetch.BASE_HALF_M + fetch.CLEAR_M and near < last:
            to_hand = min(math.hypot(hx - px, hy - py) for hx, hy in hand)
            if near < to_hand - OWN_HAND_M:
                if tell:
                    fetch.log(f"an obstacle {near:.2f} m from the way after {free:.2f} m (my hand {to_hand:.2f} m)")
                break
            if tell and not own:
                fetch.log(f"{near:.2f} m from the way after {free:.2f} m: my own hand ({to_hand:.2f} m)")
            own = True
        else:
            last = near
        free = at
    return free


def _step_low(m):
    """fetch._straight_clear's drive with the hand down at shop_look (_free_low). Returns the distance driven (m)."""
    fetch._go_on()
    fetch._waist_front()
    free = _free_low(m, tell=True)
    if free > 0:
        fetch.log(f"straight +{free:.2f} m")
        fetch._straight(free, STEP_IN_M_S)
    return free


def _in_low(m):
    """_step_low by `m`, the rest once more: the drive is timed and ends a few cm short. The way made by the odometry (m)."""
    x0, y0, _th = agv.pose()
    went = 0.0
    for _ in range(STEP_GOES):
        rest = m - went
        if rest < STEP_REST_M:
            break
        free = _step_low(rest)
        x, y, _th = agv.pose()
        went = math.hypot(x - x0, y - y0)
        if free < rest - 1e-6:
            break
    return went


OWN_HAND_M = 0.08            # _free_low: a thing at most this much nearer than the hand's points is the hand (its width)
STEP_GOES = 2                # drives of the step to the shelf at most
STEP_REST_M = 0.02           # ... none for less than this


def _stand_for(product, en):
    """The base to where the product stands for the arm as it stood when the grasp was taught (wherever it is on
    the shelf, owner 12-23), STAND_BACK_M back from there: the torso camera finds it (the hand up), the base turns,
    drives straight and turns, and the torso camera looks again, at most STAND_TRIES times. False when the torso
    camera does not find it (the look from the store goes on as before)."""
    taught = shop_pick.taught()
    data = products.taught()
    turned = False
    for i in range(STAND_TRIES):
        try:
            seen, shelf, color = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
            if color is not None:
                products.draw(color, seen, products.ROOT / "logs" / "shop_order_torso.jpg", lambda i, t: str(i))
            hit = products.find(product, seen) if shelf.get("kind") == "lip" else None
            for _ in range(STAND_LOOKS - 1):             # missed in one look: once more before the way without it (12-29)
                if hit is not None or shelf.get("kind") != "lip":
                    break
                fetch.log(f"the {en} not made out, looking again: " + _likeness(product, seen))
                new, shelf, _ = products.capture(after=time.time() + products.FRAME_LAG_S, prior=data["shelf"])
                seen = products.together(seen, new)
                hit = products.find(product, seen) if shelf.get("kind") == "lip" else None
        except products.ProductError as e:
            fetch.log(f"standing for the {en}: {e}")
            return False
        if hit is None:
            fetch.log(f"the torso camera does not find the {en} to stand by it")
            return False
        g = shop_pick.grasp_point(dict(hit, id=product), shelf)
        if i == 0 or turned:                             # the taught grasp nearest the product (owner 12-24)
            shop_pick.use(shop_pick.nearest(g))
            taught = shop_pick.taught()
            fetch.log(f"grasp taught at {taught.get('slot', 'first')} ({taught['grasp_mm'][:2]}) for the {en}")
            both = _ahead_and_turn(product, hit, _others(hit, seen), shelf)     # no step too (0.0 m)
            if both is None and _in_reach_here(product, hit, _others(hit, seen), shelf):
                fetch.log(f"the {en} is in reach from here: the base stays")
                _seen_here[:] = [seen, shelf]
                return HERE
            if both is not None:
                fetch.log(f"the {en} is in reach {both[0]:.2f} m straight ahead with the waist turned {both[1]:+.0f} deg")
                _seen_here[:] = [seen, shelf]
                _planned[:] = [both]
                return HERE
            deg = None if turned else _turn_for(product, hit, _others(hit, seen), shelf)
            turned = False
            if deg is not None:                          # from the same place, the hand tucked in, and a new look
                _lowered()
                fetch.log(f"the {en} is too far to one side: the base turns {deg:+.0f} deg to it")
                if fetch._turn(deg, why=f"to the {en}", **({"tucked": True} if shop_pick.at_carry() else {})) is not False:
                    turned = True
                    continue
        pose = agv.pose()
        goal = stand_pose(g, shelf["dir"], pose, fetch.arm_yaw(), fetch.arm_xy(), taught, STAND_BACK_M)
        steps = drive_plan(pose, goal, STAND_RUN_M, STAND_SIDE_OK_M)
        fetch.log(f"torso camera: the {en} at {[round(float(v)) for v in g[:2]]} mm; standing for it at "
                  f"({goal[0]:.3f}, {goal[1]:.3f}, {math.degrees(goal[2]):.1f} deg): "
                  + (", ".join(f"{k} {v:+.2f}" for k, v in steps) or "here already"))
        _lowered()
        if not steps:
            return True
        steps = _never_back(steps, pose, goal, en)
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
    ahead = _never_back(steps, start, goal, en)
    if ahead is not steps:
        steps, why = ahead, low_plan_problem(ahead, start, shelf, yaw, t)
        if why is not None or not steps:
            fetch.log(f"standing for the {en} with the arm down, never backwards, refused: {why}")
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
    got = _hand_find(product, seen, sup, moved=True)
    if got[0] is None:
        got = _hand_find(product, seen, sup, moved=True)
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


WAIST_TURNS_DEG = tuple(float(k * a) for a in range(5, 31, 5) for k in (1, -1))   # the waist carries the arm to a product to its side: tried in
                             # this order before the base comes closer (owner, 12-29: with 20 deg all three were in reach
                             # from where only the middle one was)
WAIST_CLEAR_MM = 20.0        # the fingertips stay this far in front of the lip all the way of such a turn, at shop_look
WAIST_SPARE_MM = 15.0        # ... and the product could stand this much deeper: not at the very end of the reach
WAIST_STEP_DEG = 5.0
LIP_NEAR_MM = 90.0           # the base comes in only until the fingertips at shop_look are this far from the lip (_ahead_and_turn)
WAIST_ASIDE_MM = 150.0        # a product further than this to one side: only turns to that side are tried
ELBOW_LEFT_DEG = 30.0       # the elbow this much bent through the whole pick is room enough (12-29: the soymilk at the
                             # tray's left end left 3 deg with the waist at 20, 53 at 30)
WAIST_BACK_M = 0.15          # backed less than this after a pick with the waist turned: it turns back only when clear of the shelf


def _waist_carried(things, shelf, deg):
    """(things, shelf) in the arm frame after the waist turned `deg` (+ left): the arm goes round the column with it, so
    they go round the other way."""
    c, R = np.asarray(fetch.head_cam.head_centre()[:2], float), fetch._rot(-deg)
    turn = lambda p: c + R @ (np.asarray(p[:2], float) - c)
    d = np.array(shelf["dir"][:2], float)
    d = d / np.linalg.norm(d)
    side, e = np.array([d[1], -d[0]]), R @ d
    sup = dict(shelf, dir=[float(v) for v in e], near_mm=float(turn(d * shelf["near_mm"]) @ e))
    if shelf.get("side_mm"):
        sup["side_mm"] = [float(turn(d * shelf["near_mm"] + side * s) @ np.array([e[1], -e[0]])) for s in shelf["side_mm"]]
    out = []
    for t in things:
        t = dict(t)
        for k in ("centre_mm", "front_mm", "grasp_mm"):
            if k in t:
                t[k] = [*(round(float(v), 1) for v in turn(t[k])), *t[k][2:]]
        out.append(t)
    return out, sup


def _left_after(product, hit, others, shelf, deg):
    """How far the elbow stays bent (deg) while the arm takes the product with the waist turned `deg` (+ left) from the
    front; None when it does not reach it or the hand at shop_look would come too near the lip on the way. Nothing moves."""
    look = motion.saved_poses()[products.HAND_POSE]
    d = np.array(shelf["dir"][:2], float)
    if deg:
        f = _forward()
        aside = float(np.array([-f[1], f[0]]) @ np.array(hit["centre_mm"][:2]))   # + the product to the left
        if abs(aside) > WAIST_ASIDE_MM and aside * deg < 0:              # away from it: not worth the second it takes
            return None
        way = np.linspace(0.0, deg, int(abs(deg) / WAIST_STEP_DEG) + 1)
        clear = [shop_pick.look_clearance(_waist_carried([], shelf, a)[1]) for a in way]
        if any(c is None or c < WAIST_CLEAR_MM for c in clear):
            return None
    deeper = dict(hit, centre_mm=[*(np.array(hit["centre_mm"][:2]) + d / np.linalg.norm(d) * WAIST_SPARE_MM),
                                  *hit["centre_mm"][2:]])
    moved, sup = [hit, deeper] + list(others), shelf
    if deg:
        moved, sup = _waist_carried(moved, shelf, deg)
    left = shop_pick.elbow_left(shop_pick.grasp_point(dict(moved[0], id=product), sup), sup, look, moved[2:], product)
    if left is None or not shop_pick.can_pick(shop_pick.grasp_point(dict(moved[1], id=product), sup), sup, look,
                                              moved[2:], product):
        return None
    return left


def _waist_turn_for(product, hit, others, shelf):
    """The waist turn (deg, + left) after which the arm takes the product from where the base stands, None when none of
    WAIST_TURNS_DEG does: the smallest that leaves the elbow ELBOW_LEFT_DEG bent, else the one that leaves it bent the
    most. Nothing moves."""
    if fetch.head_cam.head_centre() is None or abs(fetch._waist_turn()) > 1.0:
        return None
    best = None
    for deg in WAIST_TURNS_DEG:
        left = _left_after(product, hit, others, shelf, deg)
        if left is None:
            continue
        if left >= ELBOW_LEFT_DEG:
            return deg
        if best is None or left > best[0]:
            best = (left, deg)
    return best and best[1]


def _waist_in(product, hit, others, shelf, en):
    """With the arm at shop_look: the waist turned to the product when that brings it into reach (_waist_turn_for), the
    hand going to before the product meanwhile (owner, 12-29). (hit, others, shelf) as _close_in, where the look
    before saw them, turned with the waist: the torso camera sees no shelf then (three looks for it took 17 s, 12-29), and
    the hand camera centres the product (0-2 mm off). None when no turn does or the way is not clear."""
    deg = _waist_turn_for(product, hit, others, shelf)
    if deg is None:
        return None
    fetch.log(f"the {en} comes into reach with the waist turned {deg:+.0f} deg: the base stays")
    fetch._go_on()
    if not _turn_and_reach(product, hit, others, shelf, deg) and \
            not fetch._waist_to(deg, in_place=True, vel=fetch.WAIST_SLOW_VEL, lidar=False):
        return None
    seen, sup = _waist_carried([hit] + list(others), shelf, fetch._waist_turn())
    return seen[0], seen[1:], sup


def _turn_and_reach(product, hit, others, shelf, deg):
    """The waist to `deg` and the arm from shop_look to before the product at the same time. Checked first: the
    fingertips stay in front of the lip at every arm point with every waist angle of the turn (whichever is
    ahead), and the depth cameras see nothing in the sweep. False (nothing moved) when a check refuses."""
    seen, sup = _waist_carried([hit] + list(others), shelf, deg)
    if any(r is not None and r < products.FINGER_ROOM_MM for r in products.room(hit, others, shelf)):
        return False                                     # _order says so, the arm still at shop_look
    now = skills._joints()
    try:
        g = shop_pick.grasp_point(dict(seen[0], id=product), sup)
        plan = shop_pick.pick_plan(g, sup, now, seen[1:], product)
    except fetch.FetchError:
        return False
    to = plan["joints"]["before"]
    for a in np.linspace(0.0, deg, int(abs(deg) / WAIST_STEP_DEG) * 2 + 1):
        why = shop_pick.shelf_problem([now, to], _waist_carried([], shelf, float(a))[1])
        if why:
            fetch.log(f"the waist first, then the arm: together {why}")
            return False
    if not fetch.waist_with_arm(deg, to, shop_pick.CARRY_SPEED, vel=fetch.WAIST_SLOW_VEL):
        return False
    shop_pick.ready(plan, g)
    return True


def _in_reach_here(product, hit, others, shelf):
    """The arm takes the product from where the base stands, the waist turned or not: no drive to stand for it."""
    clear = shop_pick.look_clearance(shelf)
    if clear is None or clear < WAIST_CLEAR_MM:
        return False
    g = shop_pick.grasp_point(dict(hit, id=product), shelf)
    return shop_pick.can_pick(g, shelf, motion.saved_poses()[products.HAND_POSE], others, product) or \
        _waist_turn_for(product, hit, others, shelf) is not None


TURN_IN_DEG = (8.0, 15.0, 22.0, 30.0)   # _turn_for: the base's turns towards a product too far to one side, tried in this order


def _turn_for(product, hit, others, shelf):
    """The base's turn in place (deg, + left) after which a step straight in and the waist bring the product into reach,
    the smallest of TURN_IN_DEG towards it; None when none does (12-30: the base stopped askew, the bottle 0.31 m to the
    right, and Lumi drove to the marker again instead). Nothing moves."""
    f = _forward()
    aside = float(np.array([-f[1], f[0]]) @ np.array(hit["centre_mm"][:2]))   # + the product to the left
    x, y, th = agv.pose()
    yaw, t = fetch.arm_yaw(), fetch.arm_xy()
    for deg in TURN_IN_DEG:
        deg = math.copysign(deg, aside)
        seen, sup = carried([hit] + list(others), shelf, (x, y, th), (x, y, th + math.radians(deg)), yaw, t)
        if _ahead_and_turn(product, seen[0], seen[1:], sup, turn=deg) is not None:
            return deg
    return None


def _free_ahead(most, turn=0.0):
    """m the base can go straight ahead from here (at most `most`) before fetch._straight_clear stops it for an obstacle: a
    step longer than that is no way to the product (12-29: 0.27 m planned, 0.15 m driven, the soymilk out of reach).
    `turn`: after the base turned this much (deg). With the hand down it is not taken for an obstacle (_free_low; 12-30:
    0.15 m, so no way to the bottle was found with any turn of the waist)."""
    if not turn and _at_look():
        return _free_low(most)
    x, y, th = agv.pose()
    th += math.radians(turn)
    free, last, k = 0.0, agv.clearance(x, y), 1
    while free < most - 1e-9:
        at = min(k * fetch.PROBE_STEP_M, most)
        c = agv.clearance(x + at * math.cos(th), y + at * math.sin(th))
        if c < fetch.BASE_HALF_M + fetch.CLEAR_M and c < last:
            break
        free, last, k = at, c, k + 1
    return free


def _ahead_and_turn(product, hit, others, shelf, turn=0.0):
    """(m, deg): the base's straight step and the waist turn that bring the product into reach with the smallest turn
    (owner, 12-29: at 30 deg the hand swung far past the soymilk and the torso camera lost the shelf; 12 cm further in
    10 deg are enough), then the shortest step and one CLOSE_STEP_M more when that is as good (a drive cut a little
    short). The hand at shop_look stays LIP_NEAR_MM in front of the lip. None when nothing does. Nothing moves. `turn`: the
    things and the shelf are given as after a turn of the base by this much (deg)."""
    f, d = _forward(), np.array(shelf["dir"][:2], float)
    d = d / np.linalg.norm(d)
    ways = []
    for m in np.arange(0.0, (_free_ahead(CLOSE_MAX_M, turn) if turn else _free_ahead(CLOSE_MAX_M)) + 1e-9, CLOSE_STEP_M):
        shift = -f * m * 1000.0
        sup = dict(shelf, near_mm=float(shelf["near_mm"] + shift @ d))
        clear = shop_pick.look_clearance(sup)
        if clear is None or m and clear < LIP_NEAR_MM:
            break
        there = _moved([hit] + list(others), shift)
        ways.append((float(m), there[0], there[1:], sup))
    turns = WAIST_TURNS_DEG if fetch.head_cam.head_centre() is not None and abs(fetch._waist_turn()) <= 1.0 else ()
    best = None
    for deg in (0.0, *turns):
        for k, (m, h, o, sup) in enumerate(ways):
            left = _left_after(product, h, o, sup, deg)
            if left is None:
                continue
            if left >= ELBOW_LEFT_DEG:
                if m and k + 1 < len(ways) and (_left_after(product, *ways[k + 1][1:], deg) or 0.0) >= ELBOW_LEFT_DEG:
                    m = ways[k + 1][0]
                return m, deg
            if best is None or left > best[0]:
                best = (left, m, deg)
    return best and best[1:]


def _step_in(product, hit, others, shelf, en, s):
    """With the arm at shop_look: the base `s` m straight ahead, then the hand camera looks again: (hit, others, shelf)."""
    f = _forward()
    d = np.array(shelf["dir"][:2], float)
    d = d / np.linalg.norm(d)
    shift = -f * s * 1000.0
    fetch.log(f"the {en} comes into reach {s:.2f} m straight ahead: the base comes in, the arm stays down")
    fetch._go_on()
    went = _in_low(float(s)) if _at_look() else fetch._straight_clear(float(s), speed=STEP_IN_M_S)
    shift = -f * float(went) * 1000.0
    sup = dict(shelf, near_mm=float(shelf["near_mm"] + shift @ d))
    seen = _moved([hit] + list(others), shift)   # the torso camera's things where they are now (its view
    got = _hand_find(product, seen, sup, moved=True)         # is behind the arm): the hand camera looks again
    if got[0] is None and not products.taught()["products"].get(product, {}).get("looks"):   # once more before anything else
        got = _hand_find(product, seen, sup, moved=True)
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


def _close_in(product, hit, others, shelf, en):
    """With the arm at shop_look: the base straight ahead (no turn, the arm stays down) by the least of
    CLOSE_STEP_M steps that brings the product into the pick's reach, the fingertips never more than
    shop_pick.TIPS_OVER_LIP_MM past the lip's front; then the hand camera looks again from there. (hit, others,
    shelf) when the product is in reach (no move when it is already), None when no straight step brings it."""
    shop_pick.camera_ahead()
    look = motion.saved_poses()[products.HAND_POSE]
    g = shop_pick.grasp_point(dict(hit, id=product), shelf)
    if shop_pick.can_pick(g, shelf, look, others, product):
        fetch.log(f"the {en} is in reach from shop_look: no step closer, the arm stays down")
        return hit, others, shelf
    both = _planned.pop() if _planned else None          # worked out just before from this place, the way still free
    if both is None or _free_ahead(both[0]) < both[0] - 1e-6:
        both = _ahead_and_turn(product, hit, others, shelf)
    if both is not None and not both[0]:
        return _waist_in(product, hit, others, shelf, en)
    if both is not None:
        fetch.log(f"the {en} comes into reach {both[0]:.2f} m straight ahead with the waist turned {both[1]:+.0f} deg")
        near = _step_in(product, hit, others, shelf, en, both[0])
        if (_left_after(product, *near, 0.0) or 0.0) < ELBOW_LEFT_DEG:    # looked at again from there: the waist does
            g = shop_pick.grasp_point(dict(near[0], id=product), near[2])   # the rest, rather than a stretched arm
            stay = near if shop_pick.can_pick(g, near[2], look, near[1], product) else None
            near = _waist_in(product, *near, en) or stay
        if near is None:                         # the base moved: what was seen before does not hold any more
            raise fetch.FetchError(f"I can't get close enough to the {en}.", "상품에 충분히 가까이 갈 수 없어요.")
        return near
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
STRAIGHT_M_S = 0.10          # m/s of the straight moves of an order (fetch.AXIS_SPEED 0.05: the owner found it slow, 12-29)
STEP_IN_M_S = 0.10           # ... of the step to the shelf (0.07 until 12-30: "too long at shop_look")
BACK_SLOW_M = 0.05           # ... back from the shelf this far at fetch.AXIS_SPEED first
BACK_MIN_M = 0.03            # ... short of that by more than this: logged
BACK_ALWAYS_M = 0.10         # ... backed less than this, the arm goes up only when it stays clear of the shelf


def _clear_from(shelf, back_m):
    """Why the held hand must not turn to the front with the waist and go up to shop_carry after the base backed `back_m`
    from the shelf `shelf` (arm frame, as before backing); None when the fingertips stay in front of the lip."""
    d = np.array(shelf["dir"][:2], float)
    sup = dict(shelf, near_mm=float(shelf["near_mm"] + back_m * 1000 * (_forward() @ (d / np.linalg.norm(d)))))
    js, w = skills._joints(), fetch._waist_turn()
    tip = np.asarray(shop_pick.tips(motion.tcp())[:2], float)
    for a in np.linspace(0.0, -w, max(2, int(abs(w) / WAIST_STEP_DEG) + 1)):
        turned = _waist_carried([], sup, float(a))[1]
        gap = turned["near_mm"] - float(tip @ np.array(turned["dir"]))
        if gap < WAIST_CLEAR_MM:
            return f"the fingertips {gap:.0f} mm from the lip with the waist at {w + a:.0f} deg"
    return shop_pick.shelf_problem([js, motion.saved_poses()[shop_pick.CARRY_POSE]], turned)


def _slow_first():
    """A speed for fetch._straight: AXIS_SPEED for the first BACK_SLOW_M, then STRAIGHT_M_S."""
    t = []

    def now():
        t.append(t[0] if t else time.time())
        return fetch.AXIS_SPEED if time.time() - t[0] < BACK_SLOW_M / fetch.AXIS_SPEED else STRAIGHT_M_S
    return now


def _back_to(pose, shelf=None):
    """The base straight back (slowly, no turn: the hand is still low in front of the shelf) to `pose` (x, y, theta:
    where it was at the store marker) and never behind it (owner, 12-29), the arm where the pick left it. Shorter than
    BACK_ALWAYS_M (WAIST_BACK_M with the waist turned): the waist and the arm move only when _clear_from() the shelf."""
    x, y, _ = agv.pose()
    dist = min(math.hypot(x - pose[0], y - pose[1]), BACK_MAX_M)
    turned = abs(fetch._waist_turn()) > 1.0
    got = 0.0
    if dist >= BACK_MIN_M:
        fetch.log(f"backing {dist:.2f} m to where I stood at the store, before the arm goes up")
        got = fetch._straight_clear(-dist, speed=_slow_first(), **({"front": False} if turned else {}))
        if got is not None and abs(got) + BACK_MIN_M < dist:
            fetch.log(f"backed only {abs(got):.2f} m: something behind")
    if abs(got or 0.0) < (WAIST_BACK_M if turned else BACK_ALWAYS_M):
        why = "no shelf known" if shelf is None else _clear_from(shelf, abs(got or 0.0))
        if why:
            fetch.log(f"too near the shelf to go on: {why}")
            raise fetch.FetchError("I can't back away from the shelf.", "선반에서 뒤로 물러날 수 없어요.")
    if turned and not _front_and_carry(shelf, abs(got or 0.0)):
        _tuck(shelf, abs(got or 0.0))            # not swinging the stretched arm round (owner, 12-29)
        fetch._waist_to(0.0, in_place=True, vel=fetch.WAIST_SLOW_VEL, lidar=False)


def _front_and_carry(shelf, back_m):
    """After the base backed off: the waist to the front and the held product to shop_carry at the same time (12-30: one after
    the other took 12 s). Checked first: every arm point of the way with every waist angle clear of the shelf. False,
    nothing moved, when a check refuses (then one after the other)."""
    if shelf is None or shop_pick.CARRY_POSE not in motion.saved_poses():
        return False
    try:
        now = skills._joints()
        to = shop_pick.joint_move(now, motion.saved_poses()[shop_pick.CARRY_POSE], holding=True)
        d = np.array(shelf["dir"][:2], float)
        sup = dict(shelf, near_mm=float(shelf["near_mm"] + back_m * 1000 * (_forward() @ (d / np.linalg.norm(d)))))
        w = fetch._waist_turn()
        for a in np.linspace(0.0, -w, max(3, int(abs(w) / WAIST_STEP_DEG) * 2 + 1)):
            why = shop_pick.shelf_problem([now, to], _waist_carried([], sup, float(a))[1])
            if why:
                fetch.log(f"the waist and the product one after the other: together {why}")
                return False
        fetch._go_on()
        fetch.log("the waist to the front, the product to shop_carry meanwhile")
        return bool(fetch.waist_with_arm(0.0, to, shop_pick.CARRY_SPEED, vel=fetch.WAIST_SLOW_VEL))
    except (fetch.Stopped, motion.MotionError):
        raise
    except fetch.FetchError as e:
        fetch.log(f"the waist and the product one after the other: {e.args[0]}")
        return False


def _tuck(shelf, back_m):
    """The held product slowly to shop_look, in front of the body, before the waist turns to the front. Left where it is
    when that way, the turn there or the way on to shop_carry does not pass."""
    look, carry = (motion.saved_poses()[k] for k in (products.HAND_POSE, shop_pick.CARRY_POSE))
    try:
        to = shop_pick.joint_move(skills._joints(), look, holding=True)
        shop_pick.joint_move(to, carry, holding=True)
    except fetch.FetchError:
        fetch.log("no way to shop_look with the product: the waist turns with the arm as it is")
        return
    if shelf is not None:
        d = np.array(shelf["dir"][:2], float)
        sup = dict(shelf, near_mm=float(shelf["near_mm"] + back_m * 1000 * (_forward() @ (d / np.linalg.norm(d)))))
        w = fetch._waist_turn()
        why = shop_pick.shelf_problem([skills._joints(), to], sup) or next(filter(None, (
            shop_pick.shelf_problem([to, to], _waist_carried([], sup, float(a))[1]) for a in np.linspace(0.0, -w, 7))), None)
        if why:
            fetch.log(f"not to shop_look with the product: {why}")
            return
    fetch.log("the product to shop_look, then the waist to the front")
    fetch._go_on()
    motion.move_joints(to, shop_pick.CARRY_SPEED)


RIM_FRAMES = 5               # the table's rim is looked for in this many torso depth frames together
RIM_EXTRA_MM = 3.0           # ... and its top taken this much higher (the rim is rounded): let go just above, never pressed on (8: the
                             # product dropped audibly, owner 12-29)
FLOOR_Z_MM = -1000.0         # the floor in the arm frame (URDF: the wheels' foot; the torso camera sees it at -989 to -1019)
COUNTER_NEAR_MM = 40.0       # a table seen this near config()["counter_mm"] (the owner's tape, over the floor) is at that height
TABLE_FAR_MM = 1300.0        # a level top further than this from the arm is not the counter's table
COUNTER_MOVES = 3            # the base moves at most this often to bring a free spot of the table into reach


def _counter_top(seen):
    """The table's top (mm, arm frame) for the one seen at `seen`: the owner's measured height when it is that table (the
    camera read its rim 9 mm too high and the soymilk was dropped and fell over, 12-30), else as seen."""
    known = config().get("counter_mm")
    if known is None or abs(FLOOR_Z_MM + known - seen) > COUNTER_NEAR_MM:
        return seen
    return FLOOR_Z_MM + known


def _put_down(en):
    """The held product onto the table: the base brings its spot (FAR_IN_MM in from the edge) into reach, then the
    arm puts it down there (tasks/shop_pick.py) and goes up again."""
    came = agv.pose()                            # back here with the arm still before it folds (owner, 12-30)
    _head_ahead()                                # the head camera looks ahead too (12-23: turned right it found
    rim, rims = None, []                         # another table 1.6 m away when the torso camera missed once)
    for _ in range(TABLE_TRIES):                 # a hand over the table for a moment: looked at again
        got = _table_rim()
        if got is None:
            continue
        rims.append(got)
        rim = table_rim.widest(rims)
        if table_rim.spots(rim):
            break
    if rim is not None:
        spots, table = table_rim.spots(rim), rim["table"] + RIM_EXTRA_MM
        table, read = _counter_top(table), rim["table"]
        if not spots:
            fetch.log(f"the table is full where I can put something down: {table_rim.told(rim)}")
            raise fetch.FetchError(*shop_pick.NO_TABLE)
    else:
        far = None
        for _ in range(TABLE_TRIES):
            far = fetch.far_table()
            if far is not None and far["camera"] == "torso":
                break
        if far is None or math.hypot(far["x"], far["y"]) > TABLE_FAR_MM:      # the wall behind it (12-29)
            raise fetch.FetchError(*shop_pick.NO_TABLE)
        spots, table, read = [(far["x"], far["y"])], _counter_top(far["table"]), far["table"]
    kept = [fetch.map_xy({"x": x, "y": y}) for x, y in spots]      # on the map: the table is out of view up close
    fetch.log(f"the table's {'rim' if rim is not None else 'top'} seen: a free spot at ({spots[0][0]:.0f}, "
              f"{spots[0][1]:.0f}) mm, its top at {table:.0f} mm (the camera read {read:.0f})"
              + (f"; {table_rim.told(rim)}" if rim is not None else ""))
    tried = set()
    for _ in range(COUNTER_MOVES):
        x, y = (float(v) for v in fetch.arm_frame(kept[0]))
        moved = fetch._go_to({"x": x, "y": y}, shop_pick.PLACE_GOAL_MM, tried, holding=True)
        now = [tuple(float(v) for v in fetch.arm_frame(w)) for w in kept]
        plan = None
        spot = next((p for p in now if (plan := _can_put(p, table))), None)
        if spot is not None or moved is False:
            break
    shop_pick.put_down(spot or now[0], table, en, step_back=lambda: _back_from_table(came), plan=plan)


def _back_from_table(came):
    """The base straight back from the table, level with where it stood at the counter marker (`came`: x, y, theta), slowly at
    first; no turn, and nothing when it did not come nearer. Something behind it: as far as is free."""
    x, y, th = agv.pose()
    dist = min((x - came[0]) * math.cos(th) + (y - came[1]) * math.sin(th), BACK_MAX_M)
    if dist >= BACK_MIN_M:
        fetch.log(f"backing {dist:.2f} m from the table, the arm still")
        fetch._straight_clear(-dist, speed=_slow_first())


def _can_put(spot, table):
    try:
        return shop_pick.place_plan(spot, table, skills._joints())
    except fetch.FetchError:
        return None


def _table_rim():
    """The table by its rim (vision/table_rim.py) in RIM_FRAMES torso frames together; None when none is in view."""
    camview.want(products.CAMERA)
    intr, T = camview.intrinsics(products.CAMERA), skills.objects.base_from_camera()
    if intr is None or T is None:
        return None
    pts, last = [], time.time()
    for _ in range(RIM_FRAMES * 6):
        d = camview.depth(products.CAMERA)
        at = camview.depth_path(products.CAMERA).stat().st_mtime if d is not None else 0.0
        if at > last:
            last = at
            pts.append(products.cloud(d, intr, T)[0].reshape(-1, 3))
            if len(pts) == RIM_FRAMES:
                break
        time.sleep(0.05)
    return table_rim.find(np.vstack(pts), fetch.place_band()) if pts else None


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

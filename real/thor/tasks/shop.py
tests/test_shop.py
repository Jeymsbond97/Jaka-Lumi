"""Shop orders from the app's kiosk: drive to the shelf, find the product, bring it to the counter.

An order runs in the fetch runner (tasks/fetch.py), so it shares its state file, its STOP, pause and "busy" with every
other task: /stop ends an order like any fetch, and no order starts while another task runs.

    shelf marker --drive--> find the product (vision/products.py) --pick--> counter marker --drive--> done

Picking is off until the fingers for the shop products are on the gripper (data/shop.json "pick": false): the
order then drives to the shelf, finds the product, says where it is and drives on to the counter with an empty hand,
which tests the whole trip. The markers are named in data/shop.json too ("shelf", "counter" by default).

    python tasks/shop.py state        # the order as the kiosk sees it (any process may read it)
"""
import json
import math
import sys
import time
from pathlib import Path

from manipulation import arm_route
from robot import agv
from robot import motion
from tasks import fetch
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
    own = fetch.drive_arm
    fetch.drive_arm = lambda: UP_POSE            # every empty-arm drive pose of this order (fetch._drive_pose, also in
    try:                                         # its turns) is the hand up; put back when the order ends
        _order(product, say, cfg, en, ko)
    finally:
        fetch.drive_arm = own


def _order(product, say, cfg, en, ko):
    try:
        fetch._step(STEP_SHELF)
        fetch._drive_pose()
        fetch._drive_to({"marker": cfg["shelf"]}, say)
        fetch._step(STEP_FIND)
        lift = (products.taught()["shelf"] or {}).get("lift_mm")
        if lift is not None:
            fetch._lift_to(lift)                 # the camera sees the shelf as it did when the products were taught
        try:
            hit, others, shelf = _find(product)
            fetch._drive_pose()                  # the arm back from the hand camera's look before anything moves
            if hit is None:
                raise fetch.FetchError(f"I can't find the {en} on the shelf.", f"선반에서 {ko}를 찾을 수 없어요.")
            fetch.log(f"{en} at {hit['centre_mm']} mm, width {hit['width_mm']}, height {hit['height_mm']}, "
                      f"cost {hit['cost']}")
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
            raise fetch.FetchError("Picking shop products is not ready yet.", "아직 상품을 집을 수 없어요.")
        fetch.log("picking is off (data/shop.json): going on with an empty hand")
        fetch._lift_to(fetch.LIFT_DRIVE_MM)
        fetch._step(STEP_COUNTER)
        fetch._drive_to({"marker": cfg["counter"]}, say)
        _at_counter(say)
        fetch._drive_pose()                      # the empty arm up again (UP_POSE) before home or the next order
        fetch._set(status="done", step="")
        fetch.log("done")
    except Exception as e:
        fetch._fail(e, say)


CARRY_POSE = products.HAND_POSE   # a held product drives shelf -> counter with the arm here (owner, 12-22); the empty
                             # arm drives in UP_POSE and goes back there after the product is put down.
                             # Not used until picking is on: the base's 3D camera saw a hand held forward as an
                             # obstacle before (fetch LOOK_POSE note), try a short drive in it first.
HAND_LOOK_MIN_FRONT_MM = 700.0   # the arm goes to shop_look only with the lip at least this far (taught at 780 mm, the
                             # fingertips then ~25 cm from it; 12-22 after a 24 cm step it went there with the lip at 559
                             # mm and passed ~3 cm in front of it: owner)
HAND_SETTLE_S = 1.0          # s after the arm reached shop_look before the hand camera's picture (estimate)
NEAR_MM = 60.0               # a product this near fetch.PICK_ZONE_CENTRE is in reach: no base move
TRACK_MM = 60.0              # after a base move the product is the torso camera's thing this near where it was (map)


def _come_near(product, hit, others, shelf, en, ko):
    """Bring the product into the arm's reach: from the store marker it is out of it (owner 12-22). The base steps
    closer (fetch._go_to: turns and short straight drives checked against the map, the arm in its drive pose) and the
    product is found again after every step: the torso camera's thing where it was on the map, else a new look with
    both cameras. Returns (hit, others, shelf) once it is within NEAR_MM of the pick zone."""
    tried = set()
    for i in range(fetch.APPROACH_TRIES):
        off = math.hypot(hit["centre_mm"][0] - fetch.PICK_ZONE_CENTRE[0], hit["centre_mm"][1] - fetch.PICK_ZONE_CENTRE[1])
        if off <= NEAR_MM:
            return hit, others, shelf
        fetch.log(f"the {en} is {off:.0f} mm from where I can take it: stepping closer ({i + 1}/{fetch.APPROACH_TRIES})")
        world = fetch.map_xy({"x": hit["centre_mm"][0], "y": hit["centre_mm"][1]})
        fetch._drive_pose()
        if fetch._go_to({"x": hit["centre_mm"][0], "y": hit["centre_mm"][1]}, fetch.PICK_ZONE_CENTRE, tried) is False:
            return hit, others, shelf                    # the base can't bring it any nearer
        hit, others, shelf = _refind(product, world, hit)
        if hit is None:
            raise fetch.FetchError(f"I lost the {en} while coming closer.", f"가까이 가는 동안 {ko}를 놓쳤어요.")
    raise fetch.FetchError(f"I can't get close enough to the {en}.", f"{ko}에 충분히 가까이 갈 수 없어요.")


def _refind(product, world, last):
    """The product after a base move: the torso camera's thing nearest where it was on the map (`world`), within
    TRACK_MM; else (the bottle has no depth) a new look with both cameras."""
    seen, shelf, _ = products.capture(after=time.time() + products.FRAME_LAG_S, prior=products.taught()["shelf"])
    x, y = fetch.arm_frame(world)
    near = [t for t in seen if math.hypot(t["centre_mm"][0] - x, t["centre_mm"][1] - y) <= TRACK_MM]
    if near:
        t = min(near, key=lambda t: math.hypot(t["centre_mm"][0] - x, t["centre_mm"][1] - y))
        return {**last, **{k: t[k] for k in ("centre_mm", "front_mm", "width_mm", "height_mm")},
                **({"grasp_mm": t["grasp_mm"]} if "grasp_mm" in t else {})}, [o for o in seen if o is not t], shelf
    return _find(product)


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
    near = shelf.get("kind") == "lip" and shelf["near_mm"] < HAND_LOOK_MIN_FRONT_MM
    if near or "hand" not in data["products"].get(product, {}) or products.HAND_POSE not in motion.saved_poses():
        if near:                                         # stepped closer: shop_look would bring the fingers to the lip
            fetch.log(f"the shelf is {shelf['near_mm']:.0f} mm away: too near for the hand camera's look, "
                      f"the torso camera finds it")
        hit = products.find(product, seen)
        return hit, _others(hit, seen), shelf
    if shelf.get("kind") != "lip":
        raise products.ProductError("I can't see the shelf's front edge.")
    fetch._go_on()
    fetch.log(f"arm to {products.HAND_POSE}: the hand camera looks at the shelf")
    arm_route.goto_saved(products.HAND_POSE, holding=False)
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


def _others(hit, things):
    if hit is None:
        return list(things)
    return [t for t in things if math.hypot(t["centre_mm"][0] - hit["centre_mm"][0],
                                            t["centre_mm"][1] - hit["centre_mm"][1]) >= products.SAME_MM]


def _at_counter(say):
    """At the counter marker: the table is found by the cameras, not by the marker (it may have been moved a little
    or its height changed; owner 12-22). Holding the product: fetch's put down (the table seen, the base steps
    closer or turns until a free spot of it is in reach, put down at the height seen). With an empty hand (picking
    off): the table is only looked for and logged."""
    if fetch.state().get("holding"):
        fetch._put_down(say)
        return
    far = fetch.far_table()
    if far is None:
        fetch.log("no table in view at the counter")
    else:
        fetch.log(f"the table at ({far['x']:.0f}, {far['y']:.0f}) mm, its top at {far['table']:.0f} mm "
                  f"({far['camera']} camera): with the product I would put it down there")


def kiosk_state(st=None):
    """The order as the kiosk shows it: {"product", "step" (0-4), "state" (running / stopped / failed / done / idle),
    "reason" (why it failed), "since"}; product None when the last task was no shop order."""
    st = fetch.state() if st is None else st
    task = st.get("task") or {}
    product = task.get("shop") if isinstance(task, dict) else None
    if product is None:
        return {"product": None, "step": 0, "state": "idle", "reason": None, "since": None}
    state = STATES.get(st.get("status"), "running")
    if state == "running" and st.get("paused"):
        state = "stopped"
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

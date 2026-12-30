"""Self-check of tasks/shop.py with fake drives, lift, arm and camera (no robot, no network): python tests/test_shop.py"""
import tempfile
import time
from pathlib import Path

import no_robot                                     # noqa: F401  any connection to the robot fails the test
import math
import numpy as np
from tasks import fetch
from tasks import shop
shop.shop_pick.camera_ahead = lambda: None          # never the real hand camera

shop._stand_for = lambda product, en: False   # the order runs here as from the store marker (its own checks at the end)
from vision import products

tmp = Path(tempfile.mkdtemp())
fetch.STATE_FILE = tmp / "lumi_task.json"           # never the real /dev/shm file
shop.CONFIG_FILE = tmp / "shop.json"
products.TAUGHT_FILE = tmp / "shop_products.json"
shop.shop_pick.TEACH_FILE = tmp / "shop_grasp_teach.json"   # no taught grasp unless a check writes one
shop._at_look = lambda: None                             # the arm's pose unread (no robot: reading it only times out)
own_onto = shop._onto_marker
shop._onto_marker = lambda name: None                    # the fake base stops on the marker (its own check below)
own_align = shop._align_turn
shop._align_turn = lambda shelf: None                    # the shelf as taught (its own check below)
MARKERS = ["shelf", "counter", "home"]
TAUGHT = {"vitaCan": {}, "soymilk": {}}

# ---------- what can start ----------
assert shop.config() == shop.DEFAULTS
assert shop.problems("vitaCan", MARKERS, TAUGHT) == []
assert shop.problems("water", MARKERS, TAUGHT) == ["I don't sell water."]
assert "learned" in shop.problems("vitaBottle", MARKERS, TAUGHT)[0]
assert shop.problems("vitaCan", ["home"], TAUGHT) == ["There is no shelf marker on the map.",
                                                      "There is no counter marker on the map."]
shop.CONFIG_FILE.write_text('{"shelf": "rack", "pick": false}')
assert shop.config() == {"shelf": "rack", "counter": "counter", "pick": False, "off": [], "counter_mm": 770.0}
assert shop.problems("vitaCan", MARKERS, TAUGHT) == ["There is no rack marker on the map."]
shop.CONFIG_FILE.write_text('{"off": ["vitaCan"]}')
assert shop.problems("vitaCan", MARKERS, TAUGHT) == ["I can't bring the Vita Power right now."]
shop.CONFIG_FILE.unlink()
print("problems ok")

# ---------- the order as the kiosk sees it ----------
assert shop.kiosk_state({"status": "idle", "task": None}) == {"product": None, "step": 0, "state": "idle",
                                                              "reason": None, "since": None}
assert shop.kiosk_state({"status": "running", "task": {"object": "cup"}})["product"] is None   # a fetch, no order
run = {"status": "running", "task": {"shop": "soymilk"}, "since": 5.0}
assert shop.kiosk_state({**run, "step": shop.STEP_RECEIVED})["step"] == 0
assert shop.kiosk_state({**run, "step": shop.STEP_FIND})["step"] == 1
assert shop.kiosk_state({**run, "step": shop.STEP_PICK})["step"] == 2
assert shop.kiosk_state({**run, "step": shop.STEP_COUNTER}) == {"product": "soymilk", "step": 3, "state": "running",
                                                               "reason": None, "since": 5.0}
assert shop.kiosk_state({**run, "step": shop.STEP_COUNTER, "paused": True})["state"] == "paused"
assert shop.kiosk_state({**run, "status": "done", "step": ""})["step"] == shop.DELIVERED_STEP
log = ["10:00:00 shop order: Yonsei Soymilk", f"10:00:01 {shop.STEP_SHELF}", f"10:00:09 {shop.STEP_FIND}",
       "10:00:12 failed: I can't find the Yonsei Soymilk on the shelf."]
k = shop.kiosk_state({**run, "status": "failed", "step": "", "log": log})
assert k["state"] == "failed" and k["step"] == 1 and k["reason"] == "I can't find the Yonsei Soymilk on the shelf.", k
assert shop.kiosk_state({**run, "status": "stopped", "step": "", "log": log[:2]})["step"] == 1
print("kiosk state ok")

# ---------- a whole order with picking off ----------
calls = []
shop.agv.markers = lambda: MARKERS
shop.agv.pose = lambda: (0.0, 0.0, 0.0)
shop._free_ahead = lambda most: most                 # nothing in the base's way
fetch._drive_pose = lambda holding=False: calls.append("arm to drive pose") or poses_seen.append(fetch.drive_arm())
poses_seen = []
fetch._drive_to = lambda place, say, watch_holding=False: calls.append(f"drive {place['marker']}")
fetch._lift_to = lambda mm: calls.append(f"lift {mm:.0f}")
fetch.head_ahead = lambda: None
fetch._waist_turn = lambda: 0.0                       # the waist at the front
fetch._waist_to = lambda *a, **k: True                   # ... and no body to turn it
fetch.far_table = lambda around=None, band=None: {"x": -150.0, "y": 700.0, "table": -230.0, "camera": "torso",
                                                  "points": []}
fetch.skills.cancel = lambda: calls.append("arm stop")   # fetch.stop() must not reach the arm or the base
fetch.agv.cancel = lambda: calls.append("base stop")
fetch.skills._held.clear()
found = {"centre_mm": [-100.0, 575.0], "width_mm": 52.0, "height_mm": 120.0, "cost": 0.1, "product": "vitaCan"}
LIP = {"kind": "lip", "z_mm": 0.0, "near_mm": 800.0, "dir": [0.0, 1.0], "side_mm": [-300.0, 300.0], "far_mm": 700.0}
products.find = lambda pid, seen=None, after=0.0: found if pid == "vitaCan" else None
products.capture = lambda frames=6, after=0.0, prior=None: ([], LIP, None)
products.taught = lambda: {"shelf": {**LIP, "lift_mm": 40.0}, "products": TAUGHT}
shop.motion.saved_poses = lambda: {}
shop._warm_up = lambda: None                        # 3 s of reading meshes beside the 5 s wait_end() gives


def wait_end():
    fetch._thread.join(5)
    assert not fetch._busy(), fetch.state()["log"][-6:]


shop.start("vitaCan")
wait_end()
st = fetch.state()
assert st["status"] == "done" and shop.kiosk_state(st)["step"] == shop.DELIVERED_STEP, st
assert calls == ["arm to drive pose", "drive shelf", "lift 40", "arm to drive pose", "arm to drive pose",
                 f"lift {fetch.LIFT_DRIVE_MM:.0f}", "arm to drive pose", "drive counter", "arm to drive pose"], calls
assert any("picking is off" in line for line in st["log"])
assert set(poses_seen) == {"wave_start"}, poses_seen
assert fetch._aim_head.__name__ == "_aim_head" and fetch._straight_clear.__name__ == "_straight_clear"   # put back
assert fetch.drive_arm.__name__ == "drive_arm", "the order's hand-up drive pose was not put back"
assert any("the table at (-150, 700) mm, its top at -230 mm" in line for line in st["log"]), st["log"]
print("order ok")

# the product is not on the shelf: failed at the shelf, with a reason the kiosk shows
calls.clear()
shop.start("soymilk")
wait_end()
k = shop.kiosk_state()
assert k["state"] == "failed" and k["step"] == 1 and "can't find" in k["reason"], k
assert "drive counter" not in calls
print("not found ok")

# with the hand look taught and the app pose saved: the arm looks with the hand camera, the hand finds it
calls.clear()
hand_can = {"front_mm": [-120.0, 425.0], "width_mm": 53.0, "height_mm": 60.0, "hist": [1.0] + [0.0] * 359,
            "colour": "orange"}
TAUGHT["vitaCan"] = {**TAUGHT["vitaCan"], "round": True, "hand": dict(hand_can, along_mm=-120.0)}
shop.motion.saved_poses = lambda: {products.HAND_POSE: [0.0] * 6}
shop.arm_route.goto_saved = lambda name, holding=False, speed=None, seq=None, last_speed=None: calls.append(f"arm to {name}")
shop.arm_route.plan_saved = lambda name, holding=False, now=None: [(name, [0.0] * 6)]
shop.skills._joints = lambda: [0.0] * 6
shop._clear_from = lambda shelf, back_m: None            # its own check: tests/test_shop_waist.py
seen_by_hand = [dict(hand_can, front_mm=[-110.0, 426.0], centre_mm=[-110.0, 426.0], grasp_mm=[-110.0, 426.0, 10.0], box=[0, 0, 9, 9],
                     along_mm=-110.0, torso=None)]
products.hand_look = lambda sup, torso=(), frames=3: (seen_by_hand, np.zeros((8, 8, 3), np.uint8))
products.draw = lambda *a, **k: None
zone = fetch.PICK_ZONE_CENTRE                            # out of reach from the marker: the base steps closer
fetch.map_xy = lambda t: (t["x"] / 1000.0, t["y"] / 1000.0)
moved = []
fetch.arm_frame = lambda w: zone if moved else (w[0] * 1000.0, w[1] * 1000.0)
def go_to(thing, goal, tried, holding=False):
    calls.append("base closer")
    moved.append(1)
    return True
fetch._go_to = go_to
near_zone = {"centre_mm": [zone[0] + 10, zone[1]], "front_mm": [zone[0] + 10, zone[1] - 26], "width_mm": 52.0,
             "height_mm": 62.0, "grasp_mm": [zone[0] + 10, zone[1], 10.0]}
beside = {"centre_mm": [zone[0] - 70, zone[1]], "width_mm": 50.0, "height_mm": 70.0}
products.capture = lambda frames=6, after=0.0, prior=None: (([near_zone, beside] if moved else []), LIP, None)
shop.start("vitaCan")
wait_end()
st = fetch.state()
assert st["status"] == "done", st
assert calls[:4] == ["arm to drive pose", "drive shelf", "lift 40", f"arm to {products.HAND_POSE}"], calls
assert "base closer" in calls and any("stepping closer" in x for x in st["log"]), calls
assert any("room beside the Vita Power: left 29.0 mm" in x for x in st["log"]), st["log"]
moved.clear()
products.capture = lambda frames=6, after=0.0, prior=None: ([], LIP, None)
line = next(x for x in st["log"] if "Vita Power at" in x)
assert "[-110.0, 452.5]" in line, line                   # round: its centre is half its width behind its front
shop.CONFIG_FILE.write_text('{"pick": true}')            # picking on: a neighbour 25 mm away stops it (27 needed)
moved.clear()
beside["centre_mm"] = [zone[0] - 66, zone[1]]
products.capture = lambda frames=6, after=0.0, prior=None: (([near_zone, beside] if moved else []), LIP, None)
shop.start("vitaCan")
wait_end()
assert "fingers would touch" in (shop.kiosk_state()["reason"] or ""), shop.kiosk_state()
shop.CONFIG_FILE.unlink()
moved.clear()
products.capture = lambda frames=6, after=0.0, prior=None: ([], LIP, None)
seen_by_hand.clear()                                     # the hand camera sees nothing: failed at the shelf
shop.start("vitaCan")
wait_end()
assert shop.kiosk_state()["state"] == "failed" and shop.kiosk_state()["step"] == 1
calls.clear()                                            # the way down to shop_look too near the shelf: the base
problems = ["the fingertips +20 mm past the lip's front", "the hand +5 mm past the lip's front"]   # backs first, the
own_problem, own_straight = shop.shop_pick.look_problem, fetch._straight_clear   # hand still up (12-23)
shop.shop_pick.look_problem = lambda seq, now, sup: problems.pop(0) if problems else None
fetch._straight_clear = lambda dist, speed=None, stop=True: calls.append(f"straight {dist:+.2f}") or dist
products.capture = lambda frames=6, after=0.0, prior=None: ([near_zone, beside], LIP, None)
shop.start("vitaCan")
wait_end()
assert calls.count("straight -0.05") == 2 and calls.index("straight -0.05") < calls.index(f"arm to {products.HAND_POSE}"), calls
assert sum("backing 0.05 m first" in x for x in fetch.state()["log"]) == 2, fetch.state()["log"][-6:]
problems[:] = ["too near"] * 9                           # never clear: no look, failed at the shelf
calls.clear()
shop.start("vitaCan")
wait_end()
assert f"arm to {products.HAND_POSE}" not in calls and shop.kiosk_state()["state"] == "failed", calls
shop.shop_pick.look_problem, fetch._straight_clear = (lambda seq, now, sup: None), own_straight
shop.motion.saved_poses = lambda: {}
print("hand camera ok")

# picking on, the grasp not taught yet: refused at the pick
products.capture = lambda frames=6, after=0.0, prior=None: ([], LIP, None)   # nothing beside the can
shop.shop_pick.TEACH_FILE = tmp / "shop_grasp_teach.json"
shop.CONFIG_FILE.write_text('{"pick": true}')
shop.start("vitaCan")
wait_end()
k = shop.kiosk_state()
assert k["state"] == "failed" and k["step"] == 2 and "learned" in k["reason"], k

# picking on: picked, driven in shop_carry, put down at the table; the empty arm up again
own_pick, own_put, own_carry, own_grip = shop.shop_pick.pick, shop._put_down, shop.shop_pick.at_carry, fetch._grip_holds
at_carry = [True]
base_at = [(0.0, 0.0, 0.0)]                              # the base 0.25 m closer to the shelf after stepping in
shop.agv.pose = lambda: base_at[0]
own_straight = fetch._straight_clear
fetch._straight_clear = lambda dist, speed=None, stop=True: calls.append(f"straight {dist:+.2f}") or dist


def fake_pick(product, hit, sup, en, ko, step_back=None, others=()):
    calls.append("pick")
    fetch._set(holding=True, held_object=product)
    base_at[0] = (0.25, 0.0, 0.0)
    step_back()
    calls.append("arm to shop_carry")


shop.shop_pick.pick = fake_pick
shop.shop_pick.at_carry = lambda: at_carry[0]
grip_seen = []
shop._put_down = lambda en: calls.append("put down") or grip_seen.append(fetch._grip_holds()) or fetch._set(
    holding=False, held_object=None)
fetch._grip_holds = lambda: False                        # the new gripper reads open whatever it holds
calls.clear()
shop.start("vitaCan")
wait_end()
k = shop.kiosk_state()
assert k["state"] == "done", (k, fetch.state()["log"][-5:])
assert calls.index("pick") < calls.index("drive counter") < calls.index("put down"), calls
assert calls.index("straight -0.25") < calls.index("arm to shop_carry"), calls   # back from the shelf, then the arm up
assert calls[-1] == "arm to drive pose" and grip_seen == [True], (calls, grip_seen)   # held: no drop read from it
assert fetch._grip_holds() is False                      # put back after the order
# in reach from shop_look: no step closer, the arm never up between the look and the pick (owner 12-23)
own_taught, own_can = shop.shop_pick.taught, shop.shop_pick.can_pick
shop._at_look = lambda: True
shop.shop_pick.taught = lambda: {"offset_mm": [0, 0, 178]}
shop.shop_pick.can_pick = lambda g, sup, start, others=(), product=None: True
own_clear, own_fwd = shop.shop_pick.look_clearance, shop._forward
shop.shop_pick.look_clearance = lambda sup, t=None: 100.0
shop._forward = lambda: np.array([0.0, 1.0])
shop.motion.saved_poses = lambda: {products.HAND_POSE: [0.0] * 6}
seen_by_hand[:] = [dict(hand_can, front_mm=[-110.0, 426.0], centre_mm=[-110.0, 426.0], grasp_mm=[-110.0, 426.0, 10.0],
                        box=[0, 0, 9, 9], along_mm=-110.0, torso=None)]
calls.clear()
shop.start("vitaCan")
wait_end()
assert shop.kiosk_state()["state"] == "done", fetch.state()["log"][-5:]
assert "base closer" not in calls and calls[3:5] == [f"arm to {products.HAND_POSE}", "pick"], calls
assert any("in reach from shop_look" in x for x in fetch.state()["log"])
shop.shop_pick.elbow_left = lambda *a: None              # no waist turn brings it into reach either
shop.shop_pick.can_pick = lambda g, sup, start, others=(), product=None: False   # out of reach: hand up, closer, a new look (_at_look False)
look_seq = iter([True, False])
shop._at_look = lambda: next(look_seq, None)
own_frame = fetch.arm_frame
fetch.arm_frame = lambda w: shop._pick_goal(LIP) if moved else (w[0] * 1000.0, w[1] * 1000.0)   # brought to the
moved.clear()                                                                                 # pick goal
calls.clear()
shop.start("vitaCan")
wait_end()
i = calls.index("base closer")
assert calls[i - 1] == "arm to drive pose" and f"arm to {products.HAND_POSE}" in calls[i:], calls
assert calls.count("base closer") == 1, calls
fetch.arm_frame = own_frame
shop._at_look, shop.shop_pick.taught, shop.shop_pick.can_pick = (lambda: None), own_taught, own_can
shop.shop_pick.look_clearance, shop._forward = own_clear, own_fwd
shop.shop_pick.look_problem = own_problem
shop.motion.saved_poses = lambda: {}
at_carry[0] = False                                      # holding with the arm away from shop_carry: no drive
calls.clear()
shop.start("vitaCan")
wait_end()
k = shop.kiosk_state()
assert k["state"] == "failed" and "drive counter" not in calls, (k, calls)
fetch._set(holding=False, held_object=None)
shop.shop_pick.pick, shop._put_down, shop.shop_pick.at_carry, fetch._grip_holds = own_pick, own_put, own_carry, own_grip
fetch._straight_clear = own_straight
shop.CONFIG_FILE.unlink()
print("pick on ok")

# ---------- the base turns to face the shelf as the grasp was taught ----------
own_taught = shop.shop_pick.taught
shop.shop_pick.taught = lambda: {"shelf": {"dir": [-0.285, 0.959]}}
assert own_align({"dir": [-0.285, 0.959]}) is None                         # as taught: no turn
assert abs(own_align({"dir": [0.0, 1.0]}) + 16.6) < 0.5                     # 12-23 at the new store: 16.6 right
assert abs(own_align({"dir": [-0.5, 0.866]}) - 13.4) < 0.5                  # the other way: left
shop.shop_pick.taught = lambda: None
assert own_align({"dir": [0.0, 1.0]}) is None                              # nothing taught: no turn
shop.shop_pick.taught = own_taught
print("align ok")

# ---------- onto the store marker when the base stopped short ----------
own_mxy, own_pose, own_straight2 = shop.agv.marker_xy, shop.agv.pose, fetch._straight_clear
shop.agv.marker_xy = lambda name: (5.3318, -1.5646)
shop.agv.pose = lambda: (5.2889, -1.2738, 1.5586)        # 12-23: 29 cm short along +y, facing +y
went = []
fetch._straight_clear = lambda dist, speed=None, stop=True: went.append(round(dist, 2)) or dist
own_onto("store")
assert went == [-0.29], went
shop.agv.pose = lambda: (5.33, -1.55, 1.5586)            # on it: no move
went.clear()
own_onto("store")
assert went == [], went
shop.agv.marker_xy, shop.agv.pose, fetch._straight_clear = own_mxy, own_pose, own_straight2
print("onto marker ok")

# STOP during the drive to the counter
def slow_drive(place, say, watch_holding=False):
    calls.append(f"drive {place['marker']}")
    if place["marker"] == "counter":
        fetch.stop()
        fetch._go_on()


fetch._drive_to = slow_drive
shop.start("vitaCan")
wait_end()
k = shop.kiosk_state()
assert k["state"] == "stopped" and k["step"] == 3, k
print("stop ok")

# busy, holding, unknown product: no order starts
for setup, product in ((lambda: fetch._set(holding=True), "vitaCan"), (lambda: None, "water")):
    setup()
    try:
        shop.start(product)
        raise AssertionError("an order started")
    except fetch.FetchError:
        pass
    fetch._set(holding=False)
print("refusals ok")
# standing for a product wherever it is (12-23): where it was taught -> no drive; 12 cm to the side -> back first,
# then small turns
T = {"grasp_mm": [-166.2, 542.0, 5.5], "dir": [-0.2848, 0.9586]}
P0 = (1.0, 2.0, 0.3)
at_sweet = np.array([*shop.sweet_spot(T), 5.5])   # a product at the arm's sweet spot: no drive
assert shop.drive_plan(P0, shop.stand_pose(at_sweet, T["dir"], P0, -95.5, np.array([0.074, -0.085]), T), 0.35) == []
side = at_sweet + [120.0, 0.0, 0.0]
g = shop.stand_pose(side, T["dir"], P0, -95.5, np.array([0.074, -0.085]), T, 0.18)
plan = shop.drive_plan(P0, g, 0.35)
assert plan[0][0] == "back" and all(abs(v) < 30 for k, v in plan if k == "turn"), plan
# 2 cm to the side (12-24): no turn, only straight; the hand's centring takes the rest
near = shop.stand_pose(at_sweet + [20.0, 0.0, 0.0], T["dir"], P0, -95.5, np.array([0.074, -0.085]), T, 0.18)
assert all(k == "straight" for k, v in shop.drive_plan(P0, near, 0.35, 0.03)), shop.drive_plan(P0, near, 0.35, 0.03)
assert any(k == "turn" for k, v in shop.drive_plan(P0, near, 0.35)), "without the tolerance it turns"
# things carried with the base: straight 0.1 m ahead shifts them as _moved does; a turn and back is the same place
Y, TT = -95.5, np.array([0.074, -0.085])
fwd = np.array([1.0, 0.0]) @ fetch._rot(-Y).T
P1 = (P0[0] + 0.1 * math.cos(P0[2]), P0[1] + 0.1 * math.sin(P0[2]), P0[2])
lip = {"kind": "lip", "dir": [-0.2848, 0.9586, 0.0], "near_mm": 700.0, "z_mm": -10.0}
thing = {"centre_mm": [-100.0, 750.0, 5.0]}
got, sup = shop.carried([thing], lip, P0, P1, Y, TT)
want = np.array([-100.0, 750.0]) - fwd * 100.0
assert np.allclose(got[0]["centre_mm"][:2], want, atol=0.2), (got, want)
d = np.array(lip["dir"][:2]) / np.linalg.norm(lip["dir"][:2])
assert abs(sup["near_mm"] - (700.0 - 100.0 * float(fwd @ d))) < 0.5, sup
P2 = (P0[0], P0[1], P0[2] + 0.2)
back = shop.carried(*shop.carried([thing], lip, P0, P2, Y, TT), P2, P0, Y, TT)
assert np.allclose(back[0][0]["centre_mm"][:2], thing["centre_mm"][:2], atol=0.2) and abs(back[1]["near_mm"] - 700) < 0.5
# the arm-down plan: a big turn refused, a near lip refused, a small clear plan passes
own_clear = shop.shop_pick.look_clearance
shop.shop_pick.look_clearance = lambda sup, t=None: sup["near_mm"] - 600.0   # the tips 600 mm out along the shelf
assert "turn" in shop.low_plan_problem([("turn", 25.0)], P0, lip, Y, TT)
assert shop.low_plan_problem([("back", 0.1), ("turn", 5.0), ("straight", 0.05)], P0, lip, Y, TT) is None
assert shop.low_plan_problem([("straight", 0.2)], P0, lip, Y, TT) is not None     # the tips past the lip
shop.shop_pick.look_clearance = own_clear
# several grasps taught by hand (12-24): the nearest one is used, its own point is the stand target
A = {"grasp_mm": [-166.2, 542.0, 5.5], "dir": [-0.2848, 0.9586], "bias_px": 111.3}
L = {"grasp_mm": [-260.0, 560.0, 5.5], "dir": [-0.2848, 0.9586], "slot": "left"}
R = {"grasp_mm": [-40.0, 600.0, 5.5], "dir": [-0.2848, 0.9586], "slot": "right"}
pick = shop.shop_pick.nearest([-250.0, 570.0], A, {"left": L, "right": R})
assert pick["slot"] == "left" and pick["bias_px"] == 111.3, pick
assert shop.shop_pick.nearest([-150.0, 540.0], A, {"left": L, "right": R}) is A
assert shop.shop_pick.nearest([0.0, 0.0], None, {}) is None
assert list(shop.sweet_spot(L)) == [-260.0, 560.0]
shop.shop_pick.use(L)
assert shop.shop_pick._active is L
shop.shop_pick.use(None)
print("all shop checks passed")

"""Self-check of tasks/shop.py with fake drives, lift, arm and camera (no robot, no network): python tests/test_shop.py"""
import tempfile
import time
from pathlib import Path

import no_robot                                     # noqa: F401  any connection to the robot fails the test
import numpy as np
from tasks import fetch
from tasks import shop
from vision import products

tmp = Path(tempfile.mkdtemp())
fetch.STATE_FILE = tmp / "lumi_task.json"           # never the real /dev/shm file
shop.CONFIG_FILE = tmp / "shop.json"
products.TAUGHT_FILE = tmp / "shop_products.json"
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
assert shop.config() == {"shelf": "rack", "counter": "counter", "pick": False, "off": []}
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
assert shop.kiosk_state({**run, "step": shop.STEP_COUNTER, "paused": True})["state"] == "stopped"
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
fetch._drive_pose = lambda holding=False: calls.append("arm to drive pose") or poses_seen.append(fetch.drive_arm())
poses_seen = []
fetch._drive_to = lambda place, say, watch_holding=False: calls.append(f"drive {place['marker']}")
fetch._lift_to = lambda mm: calls.append(f"lift {mm:.0f}")
fetch.head_ahead = lambda: None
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


def wait_end():
    fetch._thread.join(5)
    assert not fetch._busy(), fetch.state()["log"][-6:]


shop.start("vitaCan")
wait_end()
st = fetch.state()
assert st["status"] == "done" and shop.kiosk_state(st)["step"] == shop.DELIVERED_STEP, st
assert calls == ["arm to drive pose", "drive shelf", "lift 40", "arm to drive pose", f"lift {fetch.LIFT_DRIVE_MM:.0f}",
                 "drive counter", "arm to drive pose"], calls
assert any("picking is off" in line for line in st["log"])
assert set(poses_seen) == {"wave_start"}, poses_seen   # the empty arm drives the order with the hand up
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
shop.arm_route.goto_saved = lambda name, holding=False: calls.append(f"arm to {name}")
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
shop.CONFIG_FILE.write_text('{"pick": true}')            # picking on: the neighbour 29 mm away stops it (30 needed)
moved.clear()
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
calls.clear()                                            # the shelf already near (after a step closer): never shop_look,
near_lip = dict(LIP, near_mm=shop.HAND_LOOK_MIN_FRONT_MM - 150.0)   # the fingers would pass at the lip (owner 12-22)
products.capture = lambda frames=6, after=0.0, prior=None: ([near_zone, beside], near_lip, None)
shop.start("vitaCan")
wait_end()
assert f"arm to {products.HAND_POSE}" not in calls, calls
assert any("too near for the hand camera" in x for x in fetch.state()["log"]), fetch.state()["log"][-5:]
shop.motion.saved_poses = lambda: {}
print("hand camera ok")

# picking on: refused at the pick until it is written for the shop fingers
shop.CONFIG_FILE.write_text('{"pick": true}')
shop.start("vitaCan")
wait_end()
k = shop.kiosk_state()
assert k["state"] == "failed" and k["step"] == 2, k
shop.CONFIG_FILE.unlink()
print("pick on ok")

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
print("all shop checks passed")

"""Going home with the hand down: the end of the drive before is not taken for arriving, the hand goes up on the way, at the
latest right before the charger. No robot: .venv/bin/python tests/test_home_start.py"""
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from assistant import lumi                          # noqa: E402
from robot import agv                               # noqa: E402
from tasks import fetch, home_hand                  # noqa: E402

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "lumi_task.json"
clock, st, did = [1000.0], {"move_status": "succeeded", "current_pose": {"x": 1.71, "y": 2.39, "theta": 3.0}}, []
lumi.time.time = lambda: clock[0]
real_sleep = time.sleep
lumi.time.sleep = lambda s: clock.__setitem__(0, clock[0] + s)
agv.status = lambda: dict(st)
agv.go = lambda m: did.append("go") or (True, "")
agv.cancel = lambda: did.append("cancel") or st.update(move_status="cancelled")
agv.dock_marker = lambda: "dock"
agv.marker_xy = lambda n: (0.0, 0.0)
lumi.waist_home = lambda why, fold=False, home=False: True
lumi.waist_home_rest = lambda *a, **k: None
lumi.base_stopped = lambda *a, **k: True
lumi.wave_greet_on = lambda: False
lumi.wave_greet.drive_wave_busy = lambda: False
lumi.wave_greet.note_quiet_start = lambda: None
lumi.arm_route.where = lambda: None                                  # shop_carry: the hand not up
home_hand.is_home = lambda t: t == "home"
clear, ups = [False], ["up"]
home_hand.Watch.clear = staticmethod(lambda: clear[0])
home_hand.prepare = lambda: did.append("raise") or ups[0]


def step(p, s=1.1):
    clock[0] += s
    p.tick()
    if p.waving is not None:
        p.waving.join(5)


def at(x, ms="running"):
    st.update(move_status=ms, current_pose={"x": x, "y": 0.0, "theta": 3.0})


p = lumi.Patrol(["home"], once=True)
step(p)
assert did == ["go"] and p.moving and p.home_watch is not None
step(p)                                                              # the base still says "succeeded" of the drive before
assert p.moving and p.mode == "patrol" and p.home_watch is not None, "taken for arrived"
at(2.9)
step(p)
assert did == ["go"]                                                 # not clear here: on
clear[0] = True
at(2.5)
step(p)
assert did == ["go", "cancel", "raise"], did                         # clear: it stops and the hand goes up
step(p)
assert did[-1] == "go"

did.clear()
clear[0] = False
at(3.0, "succeeded")
p = lumi.Patrol(["home"], once=True)
step(p)
at(2.0)
step(p)
at(1.5)                                                              # never clear: right before the charger all the same
step(p)
assert did == ["go", "cancel", "raise"] and p.mode == "patrol", did
did.clear()
ups[0] = "blocked"
at(3.0, "succeeded")
p = lumi.Patrol(["home"], once=True)
step(p)
at(1.5)
step(p)
assert p.mode == "done" and p.stuck == "home" and did.count("go") == 1, (p.mode, did)      # it does not dock with the hand out

did.clear()
at(0.0, "succeeded")
p = lumi.Patrol(["home"], once=True)
step(p)
for _ in range(7):
    step(p)
assert p.mode == "done" and p.stuck is None                          # there already: it ends after START_ANSWER_S

# the API's own leg (Patrol off)
did.clear()
ups[0], clear[0] = "blocked", True
seq = [("succeeded", 3.0), ("running", 2.8), ("running", 2.0), ("succeeded", 0.0)]


def answers():
    ms, x = seq.pop(0) if len(seq) > 1 else seq[0]
    return {"move_status": ms, "current_pose": {"x": x, "y": 0.0, "theta": 3.0}}


home_hand._held_out = lambda: False
home_hand._stand = lambda stop: True
agv.status = answers
seq.insert(0, ("succeeded", 3.0))
home_hand.time.time, home_hand.time.sleep = lumi.time.time, lumi.time.sleep
assert home_hand.drive_home(lambda: did.append("go") or (True, ""), threading.Event()) == "succeeded"
assert did[:2] == ["raise", "go"] and "cancel" in did and did.count("raise") >= 2, did
print("home start ok")

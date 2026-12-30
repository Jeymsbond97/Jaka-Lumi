"""Home from any arm pose: up without going lower first, the waist to the front with the hand up. No robot."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from assistant import lumi                          # noqa: E402
from robot import motion                            # noqa: E402
from tasks import fetch, home_hand, shop_pick       # noqa: E402

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "lumi_task.json"      # never the live task state
S, G = motion.saved_poses(), motion.poses()
for j in (S["shop_look"], S["shop_carry"], G["look"], G["rest"], G["give"], G["ready"], G["carry"],
          [122.9, -119.8, -56.6, -146.4, -82.8, 41.7]):               # the last: stopped before the shelf (12-30)
    motion.joints = lambda j=j: list(j)
    way = home_hand.way_up()
    assert way and way[-1][0] == "wave_start" and not {"look", "rest", "give", "ready"} & {n for n, _ in way}, (j, way)

did, waist, where = [], [5.0], [None]
lumi.log, lumi.flower_running, lumi.on_charger = (lambda *a: None), (lambda: False), (lambda: False)
lumi.undock = lambda why: True
fetch.state = lambda: {}
fetch._waist_turn = lambda: waist[0]
fetch._waist_to = lambda rel, **k: did.append("waist") or waist.__setitem__(0, rel) or True
lumi.wave_greet.lower = lambda *a, **k: did.append("LOWER")
lumi.wave_greet.front_hand_up = lambda *a: False
lumi.arm_route.move = lambda *a, **k: did.append("MOVE")
lumi.arm_route.where = lambda now=None: where[0]
shop_pick.at_carry = lambda: False
answer = ["up"]
lumi.home_hand.prepare = lambda: did.append("up?") or answer[0]
assert lumi.waist_home("t", fold=True, home=True) and did == ["up?", "waist", "up?"], did      # up first, then the waist
did[:], waist[0], answer[0] = [], 5.0, "blocked"
assert not lumi.waist_home("t", fold=True, home=True) and "MOVE" not in did and "LOWER" not in did, did   # held out: no drive
shop_pick.at_carry = lambda: True
assert lumi.waist_home("t", fold=True, home=True) and "MOVE" not in did and "LOWER" not in did, did       # tucked in: as it is

# the API's drive home (12-30: an odd answer of the arm, and it drove off with the hand held out)
import importlib                                    # noqa: E402
import threading                                    # noqa: E402

h = importlib.reload(home_hand)
h._head_ahead, h.time.sleep, h.log = (lambda: None), (lambda s: None), (lambda *a: None)
went, base = [], ["idle"]
h.agv.status = lambda: {"move_status": base[0]}
h.agv.cancel = lambda: went.append("cancel") or base.__setitem__(0, "canceled")
h._stand = lambda stop: True
go = lambda: went.append("go") or base.__setitem__(0, "succeeded") or (True, "")      # noqa: E731
OUT = [95.6, -96.7, -89.6, -174.3, -93.9, 47.9]      # held out before the shelf
motion.joints = lambda: list(OUT)
h.arm_route.where = lambda now=None: None
h.prepare = lambda: "down"
assert h.drive_home(go, threading.Event()).startswith("refused") and went == [], went
motion.joints = lambda: list(S["shop_carry"])
assert h.drive_home(go, threading.Event()) == "succeeded" and went == ["go"]              # tucked in: it may
h.prepare, went[:], base[0] = (lambda: went.append("up") or "up"), [], "running"
assert h.drive_home(go, threading.Event()) == "succeeded" and went == ["cancel", "up", "go"], went   # pressed on the way
replies = [ConnectionError("closed"), None]
h = importlib.reload(home_hand)
h._head_ahead, h.time.sleep, h.log = (lambda: None), (lambda s: None), (lambda *a: None)
raised = []
h._raise = lambda seq, what="up": raised.append([n for n, _ in seq])


def free():
    r = replies.pop(0)
    if r is not None:
        raise r


h._not_free = free
motion.joints = lambda: list(OUT)
h.agv.pose, h.agv.clearance = (lambda: (0.0, 0.0, 0.0)), (lambda x, y: 2.0)
fetch.turn_hits, fetch._sweep_blocked = (lambda *a, **k: None), (lambda *a, **k: False)
assert h.prepare() == "up" and raised and raised[0][-1] == "wave_start" and replies == []   # no answer once: asked again
print("home up ok")

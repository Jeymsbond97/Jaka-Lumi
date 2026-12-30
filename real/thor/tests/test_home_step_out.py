"""Home after a STOP with the hand in the shelf or over the table: straight back first, then up. No robot."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from robot import agv, motion                       # noqa: E402
from tasks import fetch, home_hand, shop_pick       # noqa: E402

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "lumi_task.json"      # never the live task state
pose, did, held = [[1.4568, 2.2718, 3.0493]], [], [False]            # 12-30 17:23: in the shelf, 0.27 m ahead of the marker
MARK = {"store": (1.7232, 2.341), "table": (1.2858, 1.5843), "home": (-0.013, -0.033)}
agv.pose = lambda: tuple(pose[0])
agv.marker_xy = MARK.get
fetch.state = lambda: {"holding": held[0], "status": "stopped"}
home_hand._head_ahead = lambda: None
home_hand._fold = lambda: False
home_hand._held_out = lambda: not any(d[0] == "fold" for d in did)
home_hand._raise = lambda seq, what="up": did.append(("up",))
free = [9.0]


def back(dist, speed=None, front=True):
    assert front is False and dist < 0                # the waist and the arm still, never forward
    went = min(-dist, free[0])
    did.append(("back", round(went, 2)))
    return went


fetch._straight_clear = back


def check(full=True):
    if held[0]:
        return None, "holding"
    out = any(d[0] == "back" and d[1] > 0.15 for d in did)
    return ([("wave_start", [0.0] * 6)], "") if out else (None, "blocked")


home_hand.check = check
assert home_hand.prepare() == "up" and [d[0] for d in did] == ["back", "up"], did          # back first, then up
assert 0.2 < did[0][1] <= 0.28, did                                                       # to the marker, never behind it

did.clear()
free[0] = 0.05                                                                            # something right behind
assert home_hand.prepare() == "blocked" and [d[0] for d in did] == ["back"], did           # the arm does not move
free[0] = 9.0

did.clear()
pose[0] = [0.5, 0.5, 3.0]                                                                 # somewhere else: as before
assert home_hand.prepare() == "blocked" and did == [], did

did.clear()
pose[0], held[0] = [1.0728, 1.5685, 3.0941], True                                         # over the table with the can (17:05)
shop_pick.line = lambda *a, **k: None
shop_pick.joint_move = lambda a, b, holding=False: did.append(("checked", holding)) or b
motion.tcp = lambda: [0.0, 600.0, -100.0, 0.0, 0.0, 0.0]
motion.joints = lambda: [0.0] * 6
motion.move_linear = lambda target=None, **k: did.append(("lift", target[2]))
motion.move_joints = lambda j, speed=None: did.append(("fold",))
assert home_hand.prepare() == "down", did
assert [d[0] for d in did] == ["lift", "back", "checked", "fold"] and did[0][1] >= -50.0, did   # tucked in: it may drive
assert not home_hand._held_out()


def stopped(*a, **k):
    raise fetch.Stopped("stopped")


did.clear()
held[0], pose[0], fetch._straight_clear = False, [1.4568, 2.2718, 3.0493], stopped
assert home_hand.prepare() == "down" and did == []                                         # a STOP: nothing after it
print("home step out ok")

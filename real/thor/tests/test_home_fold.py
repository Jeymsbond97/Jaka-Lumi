"""Home with the hand stretched out and the way up blocked: folded in first, then up when it is clear. No robot."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from robot import motion                            # noqa: E402
from tasks import fetch, home_hand                  # noqa: E402

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "lumi_task.json"      # never the live task state
S = motion.saved_poses()
at, moved, blocked, seen = [list(S["shop_look"])], [], [], []
motion.joints = lambda: list(at[0])
home_hand._head_ahead = lambda: None
home_hand._step_out = lambda: False                 # not at the shelf or the table (tests/test_home_step_out.py)
home_hand._shelf_clear = lambda js: False           # no shelf in front
home_hand.time.sleep = lambda s: None
fetch._waist_turn = lambda: 0.0
hits, asked = [], []
fetch.turn_hits = lambda deg, pts=None, pose=None: asked.append(len(pts)) or (hits[0] if hits else None)
fetch._sweep_blocked = lambda deg, what, pts=None, lidar=True: bool(seen)


def raised(seq, what="up"):
    moved.append((seq[-1][0], what))
    at[0] = list(seq[-1][1])


def check(full=True):
    return (None, blocked.pop(0)) if blocked else ([("wave_start", motion.poses()["wave_start"])], "")


home_hand._raise, home_hand.check = raised, check
assert home_hand.prepare() == "up" and moved == [("wave_start", "up")]                     # clear: straight up
at[0], moved[:], blocked[:] = list(S["shop_look"]), [], ["blocked", "blocked"]
assert home_hand.prepare() == "up"                                                         # someone stepped aside
assert moved == [("shop_carry", "folded in"), ("wave_start", "up")], moved
at[0], moved[:], blocked[:] = list(S["shop_look"]), [], ["blocked"] * 10 ** 6
home_hand.WAIT_CLEAR_S = 0.05
assert asked and asked[-1] > 0                      # the wrist turning over reaches further out: looked at
assert home_hand.prepare() == "blocked" and moved == [("shop_carry", "folded in")]         # tucked in for the drive
at[0], moved[:], blocked[:], seen[:] = list(S["shop_look"]), [], ["blocked"], [1]
assert home_hand.prepare() == "blocked" and moved == []                                    # the cameras see something there
at[0], moved[:], blocked[:], seen[:], hits[:] = list(S["shop_look"]), [], ["blocked"], [], [(1.0, 2.0)]
assert home_hand.prepare() == "blocked" and moved == []                                    # something right in front
at[0], moved[:], blocked[:], hits[:] = list(S["shop_look"]), [], ["holding"], []
assert home_hand.prepare() == "down" and moved == []                                       # something held: never


def stopped(seq, what="up"):
    raise motion.MotionError("stopped")


home_hand._raise, blocked[:] = stopped, ["blocked"]
assert home_hand.prepare() == "down"                                                       # a STOP: no other move
print("home fold ok")

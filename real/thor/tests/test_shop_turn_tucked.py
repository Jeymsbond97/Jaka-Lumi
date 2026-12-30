"""A turn of the base with the hand tucked in at shop_carry leaves the arm where it is. No robot."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from tasks import fetch                             # noqa: E402

did, near = [], [False]
fetch._charging, fetch._waist_front = (lambda: False), (lambda: None)
fetch._drive_pose = lambda holding=False: did.append("arm")
fetch._sweep_blocked = lambda deg, what, **k: near[0]
fetch.agv.pose = lambda: (0.0, 0.0, 0.0)
fetch.agv.turn_by = lambda rad: did.append("turn") or (True, "")
fetch._wait_drive = lambda **k: None
fetch.stay_put = False
assert fetch._turn(-10) and did == ["arm", "turn"], did
did.clear()
assert fetch._turn(-10, tucked=True) and did == ["turn"], did
did.clear()
near[0] = True
assert fetch._turn(-10, tucked=True) is False and did == [], did      # something in the way: no turn
print("shop turn tucked ok")

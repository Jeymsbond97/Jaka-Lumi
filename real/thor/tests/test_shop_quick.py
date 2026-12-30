"""The table's true height at the put down, and the arm going down while the camera looks at the shelf. No robot."""
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from robot import motion                            # noqa: E402
from tasks import shop, shop_pick                   # noqa: E402

shop.fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "lumi_task.json"      # never the live task state

shop.config = lambda: {"counter_mm": 770.0}
assert shop._counter_top(-218.0) == -230.0 and shop._counter_top(-240.0) == -230.0     # the owner's tape
assert shop._counter_top(-150.0) == -150.0          # another table: as the camera sees it
shop.config = lambda: {"counter_mm": None}
assert shop._counter_top(-218.0) == -218.0

poses, went, gate = motion.poses(), [], threading.Event()
shop.arm_route.where = lambda now=None: "wave_start"
shop.skills._joints = lambda: list(poses["wave_start"])
shop.fetch._go_on = lambda: None
shop.products.taught = lambda: {"shelf": {"z_mm": -20.0, "near_mm": 920.0, "dir": [-0.164, 0.986], "kind": "lip"}, "products": {}}


def goto(name, speed=None, seq=None, **k):
    gate.wait(2.0)
    went.append((name, [n for n, _ in seq]))


shop.arm_route.goto_saved = goto
shop._lower_early()
assert went == []                                   # the camera looks meanwhile
gate.set()
shop._lowered()
assert went == [("shop_carry", ["wave", "shop_carry"])]
shop._lowered()                                     # nothing on its way: nothing to wait for

shop.arm_route.goto_saved = lambda *a, **k: (_ for _ in ()).throw(motion.MotionError("stopped"))
shop._lower_early()
try:
    shop._lowered()
    raise SystemExit("the STOP was not passed on")
except motion.MotionError:
    pass
went.clear()
shop.arm_route.goto_saved = goto
real, shop_pick.shelf_problem = shop_pick.shelf_problem, lambda js, sup, t=None: "too near"
shop._lower_early()
time.sleep(0.05)
assert went == [] and not shop._lowering            # by the shelf: the hand stays up until it is measured
shop_pick.shelf_problem = real
shop.arm_route.where = lambda now=None: "look"
shop._lower_early()
assert not shop._lowering
print("shop quick ok")

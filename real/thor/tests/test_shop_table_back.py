"""The way back from the table and the look while the arm goes up. No robot."""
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

went = []
shop.fetch._straight_clear = lambda d, speed=None, **k: went.append(round(d, 3)) or d
shop.agv.pose = lambda: (1.0, 2.3, 1.5708)          # 0.3 m further along its heading than it came
shop._back_from_table((1.1, 2.0, 1.4))
assert went == [-0.3]
shop.agv.pose = lambda: (1.0, 2.0, 1.5708)          # it never came nearer
shop._back_from_table((1.0, 2.0, 1.5708))
shop.agv.pose = lambda: (1.0, 1.8, 1.5708)          # behind it already: never forward
shop._back_from_table((1.0, 2.0, 1.5708))
assert went == [-0.3]
shop.agv.pose = lambda: (1.0, 5.0, 1.5708)
shop._back_from_table((1.0, 2.0, 1.5708))
assert went[-1] == -shop.BACK_MAX_M

carry, at, asked = [0.0] * 6, [[170.0] + [0.0] * 5], []
motion.saved_poses = lambda: {shop_pick.CARRY_POSE: carry}
shop_pick.skills._joints = lambda: at[0]
shop_pick.still_there = lambda g, sup: asked.append(at[0][0]) or True
answer = shop_pick._check_on_the_way([0, 0, 0], {})
time.sleep(0.3)
assert asked == []                                  # the arm still before the shelf: no look yet
at[0] = [90.0] + [0.0] * 5
time.sleep(0.3)
assert asked == [90.0] and answer() is True
at[0], asked[:] = [170.0] + [0.0] * 5, []
answer = shop_pick._check_on_the_way([0, 0, 0], {})
assert answer() is True and asked == [170.0]        # the move ended elsewhere: it looks all the same, no endless wait


def broken(g, sup):
    raise RuntimeError("no camera")


shop_pick.still_there = broken
try:
    shop_pick._check_on_the_way([0, 0, 0], {})()
    raise SystemExit("the look's error was not passed on")
except RuntimeError:
    pass
assert threading.active_count() == 1
print("shop table back ok")

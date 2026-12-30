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
print("home up ok")

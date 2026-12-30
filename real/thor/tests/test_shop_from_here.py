"""Out of reach from where the base stopped: once more from the marker by itself, then a refusal (no robot):
.venv/bin/python tests/test_shop_from_here.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import no_robot                                     # noqa: E402,F401  any connection to the robot fails the test
from tasks import fetch, shop, shop_pick            # noqa: E402
from vision import products                         # noqa: E402

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "state.json"
did = []
fetch._step = lambda s: None
fetch._drive_pose = lambda *a, **k: did.append("hand up")
fetch._drive_to = lambda goal, say: did.append("to the marker")
fetch._waist_front = lambda: None
fetch._lift_to = lambda mm: None
fetch.log = lambda *a: None
shop._onto_marker = lambda name: None
shop.agv.pose = lambda: (1.72, 2.34, 3.0)
products.taught = lambda: {"shelf": None, "products": {"vitaCan": {"hand": {}}}}
shop_pick.taught = lambda: True
shop_pick.use = lambda g: None
shop._lower_early = lambda: did.append("hand down")
shop._lowered = lambda: None
shop._look_then_step = lambda product, en: None


def refuse(product, en):
    did.append("look")
    raise shop.FromHere("I can't reach the can from here.", "x")


def reach(*a, **k):
    raise RuntimeError("reached")


failed = []
fetch._fail = lambda e, say: failed.append(str(e))
CFG = {"shelf": "store", "pick": True}
shop._stand_for = refuse
shop._order("vitaCan", None, CFG, "can", "ko")
assert len(failed) == 1 and "from here" in failed[0], failed
assert did.count("look") == 2 and did.count("to the marker") == 2, did       # twice, never a third time
second = [i for i, d in enumerate(did) if d == "to the marker"][1]
assert "hand up" in did[did.index("look"):second], did                       # the hand up before the base drives again
assert did[-1] == "hand up", did                                             # and never left down after the refusal

did.clear()
failed.clear()
answers = [refuse, lambda product, en: shop.HERE]
shop._stand_for = lambda product, en: answers.pop(0)(product, en)
shop._find = reach
shop._order("vitaCan", None, CFG, "can", "ko")      # the second time it stands right: the order goes on
assert failed == ["reached"], failed
assert not answers and did.count("to the marker") == 2, did
print("shop from here ok")

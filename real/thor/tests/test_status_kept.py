"""One lost answer of the arm or the body does not show them as off. No robot."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from api import server                              # noqa: E402

ON, LOST, OFF = {"power": True}, {"error": "no reply"}, {"power": False}
clock = [0.0]
server.time.time = lambda: clock[0]
st = lambda arm: server._kept({"base": {}, "body": {"enabled": True}, "arm": arm})["arm"]      # noqa: E731
assert st(LOST) == LOST and st(ON) == ON
clock[0] = 3.0
assert st(LOST) == ON                               # one lost answer
clock[0] = 9.0
assert st(LOST) == LOST                             # silent for longer: said so
assert st(ON) == ON and st(OFF) == OFF              # really off: at once
print("status kept ok")

"""One waist turn at a time, and no rest turn once a task runs (12-29). No robot: python tests/test_waist_one_turn.py"""
import threading
import time

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from tasks import fetch

fetch.log = lambda *a: None
fetch._busy = lambda: False
fetch._stop.clear()
waist, turns, checking = [0.0], [], threading.Event()


def turn(rel, *a, **k):
    turns.append(rel)
    checking.set()
    time.sleep(0.4)                                 # the sweep is checked, then the body moves
    waist[0] = rel
    return True


fetch._waist_turn_to = turn
fetch._state["status"] = "idle"
rest = threading.Thread(target=lambda: fetch._waist_to(-29.0, in_place=True, idle=True))
rest.start()                                        # the charger's rest turn has begun ...
checking.wait(2)
fetch._state["status"] = "running"                  # ... when the order comes: its turn to the front waits for it
fetch._waist_to(0.0)
rest.join()
assert turns == [-29.0, 0.0] and waist[0] == 0.0, (turns, waist)
assert fetch._waist_to(-29.0, in_place=True, idle=True) is False and waist[0] == 0.0    # a task runs: no rest turn
fetch._state["status"] = "idle"
fetch._busy = lambda: True
assert fetch._waist_to(-29.0, in_place=True, idle=True) is False

fetch._busy = lambda: False                         # a STOP ends the wait
checking.clear()
rest = threading.Thread(target=lambda: fetch._waist_to(-29.0, in_place=True, idle=True))
rest.start()
checking.wait(2)
fetch._stop.set()
t0 = time.time()
try:
    fetch._waist_to(0.0)
    raise AssertionError("turned after a STOP")
except fetch.Stopped:
    assert time.time() - t0 < 0.35
rest.join()
fetch._stop.clear()
print("waist one turn ok")

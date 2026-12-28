"""Self-check of robot/gripper.py's finger gap from AI_1 (no robot): python tests/test_gripper.py"""
import no_robot                                     # noqa: F401  any connection to the robot fails the test
from robot import gripper as g

assert g.gap_mm(g.AI_OPEN) == 102.0 and g.gap_mm(g.AI_SHUT) == 77.0        # belly, open / closed (owner)
assert g.gap_mm(50) == 102.0 and g.gap_mm(5000) == 77.0                     # readings past the ends are clamped
assert abs(g.gap_mm((g.AI_OPEN + g.AI_SHUT) / 2) - 89.5) < 0.01   # linear between
assert g.gap_mm(g.AI_SHUT, "tips") == 73.0 and g.gap_mm(g.AI_OPEN, "shank") == 66.0
assert all(hasattr(g, n) for n in ("MOVE_S", "SENSOR_DI", "READ_TRIES", "READ_GAP_S", "CLOSED_AI", "EMPTY_AI"))

reply = {"tio_ain": [486.0, 486.0], "tio_din": [0, 0], "tio_dout": [0, 1]}   # AI_1 floating with no gripper on
g.arm.cmd = lambda *a, **k: reply
for fitted, holding in ((True, True), (False, False)):
    g.FITTED = fitted
    s = g.state()
    assert s["holding"] is holding and s["closed"] is True and s["ai"] == reply["tio_ain"], (fitted, s)


def controller(cmd, **k):                           # the DH: DO_1 alone opens (on) and closes (off), DO_2 stays off
    if cmd == "set_digital_output":
        assert k["type"] == g.TOOL
        reply["tio_dout"][k["index"]] = k["value"]
        sent.append((k["index"], k["value"]))
        return {"errorCode": "0"}
    return reply


sent, g.arm.cmd = [], controller
s = g.open_(wait=False)
assert reply["tio_dout"] == [1, 0] and not s["closed"] and not s["holding"], s
s = g.close(wait=False)
assert reply["tio_dout"] == [0, 0] and s["closed"] and not s["holding"], s
assert sent == [(1, 0), (0, 1), (1, 0), (0, 0)], sent   # DO_2 off first, DO_1 last
print("gripper ok")

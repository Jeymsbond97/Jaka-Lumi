"""The API's own greeting rests the waist toward the door on the charger, at the front elsewhere. No robot."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from api import server                              # noqa: E402
from tasks import fetch, wave_greet as g            # noqa: E402

st = {"charge_state": True, "move_status": "succeeded"}
server.agv.status = lambda: st
assert server.waist_rest() == g.DOOR_REST_DEG
st["move_status"] = "running"                       # leaving the charger
assert server.waist_rest() == 0.0
st.update(charge_state=False, move_status="succeeded")
assert server.waist_rest() == 0.0


def down():
    """Where the waist goes when the switches are off at the start with the hand up."""
    turned = []
    fetch._waist_to = lambda rel, **k: turned.append(rel) or True
    g._rest, g._at_dock, g.waist_now = server.waist_rest, server.on_charger, lambda: 0.0
    g.arm_route.where, g._turn_head, g._settle = (lambda: "wave_start"), (lambda *a: None), (lambda: None)
    g._on, g._arm_stopped, g._st["up"] = (lambda: False), (lambda: False), True
    g.step(1.0)
    return turned


assert down() == [0.0]
st["charge_state"] = True
assert down() == [g.DOOR_REST_DEG]


def no_answer():
    raise ConnectionError


server.agv.status = no_answer                       # the base silent: the front, no turn guessed
assert server.waist_rest() == 0.0
print("api rest ok")

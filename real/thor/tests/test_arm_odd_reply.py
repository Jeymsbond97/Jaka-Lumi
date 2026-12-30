"""An odd reply of the arm's controller is asked again; a program that runs still stops a move. No robot."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from robot import arm, motion                       # noqa: E402

arm.time.sleep = lambda s: None
IDLE, ON = {"cmdName": "get_program_state", "programState": "idle"}, {"cmdName": "get_robot_state", "power": True, "enable": True}
state = []
arm._send = lambda name, args: ON if name == "get_robot_state" else state.pop(0)
state[:] = [{"cmdName": "get_data"}, {"errorCode": "0"}, IDLE]      # another command's reply, one without the state
motion._ready()
assert state == []
state[:] = [{**IDLE, "programState": "running"}, IDLE]
motion._ready()
state[:] = [{**IDLE, "programState": "running"}] * 3
try:
    motion._ready()
    raise SystemExit("moved while a program runs")
except motion.MotionError:
    pass
print("arm odd reply ok")

"""A STOP while an arm move is still being worked out ends it: nothing is sent, or it is stopped again. No robot."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from robot import motion                            # noqa: E402

J, P, sent, when = [100.0, -80.0, -50.0, -170.0, -50.0, 45.0], [0.0, 500.0, 0.0, -90.0, 47.0, 0.0], [], [None]
motion.check = lambda j: None
motion._ready = lambda: when[0] == "ready" and motion.stop()
motion._wait = lambda *a, **k: {"actual_position": P, "joint_actual_position": J}
motion.joints, motion.tcp = lambda: list(J), lambda: list(P)


def cmd(name, **k):
    if name == "kine_inverse":
        if when[0] == "ik":
            motion.stop()
        return {"jointPosition": list(J), "errorCode": "0"}
    sent.append(name)
    if name in ("moveL", "joint_move") and when[0] == "sending":
        when[0] = None
        motion.stop()
    return {"errorCode": "0"}


motion.arm.cmd = cmd
for go in (lambda: motion.move_linear(delta=[0.0, 50.0, 0.0]), lambda: motion.move_path([(J, "slow")])):
    for at in ("ik", "ready", "sending"):
        if at == "ik" and go.__code__.co_names[0] == "motion" and "move_path" in go.__code__.co_names:
            continue
        sent.clear()
        when[0] = at
        try:
            go()
            raise AssertionError(f"a move went on after a stop ({at})")
        except motion.MotionError as e:
            assert e.args == ("stopped",), e
        moves = [i for i, s in enumerate(sent) if s in ("moveL", "joint_move")]
        assert not moves if at != "sending" else sent[-1] == "stop_program" and moves[-1] < len(sent) - 1, (at, sent)
    when[0] = None
    sent.clear()
    motion.stop()                                   # a stop before: forgotten by the next move
    go()
    assert sent[-1] in ("moveL", "joint_move"), sent

# people's talk beside a running order does not end it, a stop word does
from assistant import lumi                          # noqa: E402
from tasks import fetch                             # noqa: E402
state = {"status": "running", "task": {"shop": "vitaCan"}}
fetch.state = lambda: state
ended, said = [], []
fetch.end = lambda *a: ended.append(1)
L = lumi.Lumi.__new__(lumi.Lumi)
L.markers, L.current, L.closing_pending = ["home", "store", "table"], None, None
L.brain = type("B", (), {"history": []})()
L.chain_busy = lambda: False
L.follow_stop = lambda text: False
L.fetch_say = lambda en, ko: said.append(en)
passed = []
L.flower_voice = lambda text: passed.append(text) or True
lumi.ears.understood = lambda: True
for text in ("어제 그 가게에서 이것저것 많이 가져와서", "Go to the table.", "What is the head of the head?"):
    L._answer(text)
assert not ended and not said and not passed, (ended, said, passed)
L._answer("Lumi, go home.")
assert not ended and len(said) == 1 and not passed, said
L._answer("Stop.")
assert passed == ["Stop."]                          # a stop word goes on as before
state["status"] = "done"
L._answer("Go to the table.")
assert passed[-1] == "Go to the table."             # no order: as before
print("stop race ok")

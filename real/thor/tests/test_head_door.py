"""Self-check of the head's rest toward the door on the charger in the assistant (assistant/lumi.py, tasks/wave_greet.py
DOOR, owner 2026-12-11): the end of a talk and the passers-by. No robot: python tests/test_head_door.py"""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from assistant import lumi                          # noqa: E402
from tasks import fetch, wave_greet                 # noqa: E402

lumi.log = lambda *a: None
DOOR_POSE = (-60.0, 4.5)                            # the door's middle at (2.61 right, 0.94 ahead) m: 70 deg right, the
                                                    # head cut at its YAW_LIMIT with the waist at the front; the faces
                                                    # 0.22 m above the head camera 2.77 m away
REST_POSE = (-9.4, 4.5)                             # the waist at its rest toward the door: the head the rest of the way


waist = {"at": 0.0}
fetch._waist_turn = lambda: waist["at"]             # never the body API


def fresh(charger, welcome=True):
    lumi.on_charger, lumi.welcome_on = (lambda: charger), (lambda: welcome)
    waist["at"] = 0.0
    L = lumi.Lumi.__new__(lumi.Lumi)
    L.moves = []
    L.turn_head = lambda yaw=None, pitch=None, force=False: L.moves.append((yaw, pitch))
    L.waist_rest = lambda *a, **k: None
    L.look_held = lambda: False
    return L


def test_rest_pose():
    assert wave_greet.door_head() == DOOR_POSE
    for charger, pose in ((True, DOOR_POSE), (False, (0.0, lumi.head.HEAD_REST_PITCH))):
        L = fresh(charger)
        L.head_rest()
        assert L.moves == [pose], (charger, L.moves)
        L = fresh(charger)
        L.current, L.voice_until, L.closing_pending, L.lang = object(), 0.0, None, "ko"
        L.brain = types.SimpleNamespace(reset=lambda: None, farewell=lambda text, lang: "")
        L.traveling = lambda: False
        L.end_conversation(None, quiet=True)
        assert L.moves == [pose], (charger, L.moves)
    L = fresh(True, welcome=False)                  # Welcome off: ahead, looking down, as before
    L.head_rest()
    assert L.moves == [(0.0, lumi.head.HEAD_REST_PITCH)], L.moves
    L = fresh(True)                                 # the waist already rests toward the door: the head the rest
    waist["at"] = wave_greet.DOOR_REST_DEG
    L.head_rest()
    assert L.moves == [REST_POSE], L.moves
    real = wave_greet.DOOR
    wave_greet.DOOR = None                          # no door: ahead, looking down, as before
    try:
        L = fresh(True)
        L.head_rest()
        assert L.moves == [(0.0, lumi.head.HEAD_REST_PITCH)], L.moves
    finally:
        wave_greet.DOOR = real


def test_waist_rest():
    """With Welcome on the charger the waist rests toward the door (the torso camera faces it), within WAIST_MAX_DEG;
    else at HOME_WAIST_DEG as before."""
    fresh(True)
    assert lumi.home_waist() == wave_greet.door_waist() == -27.9
    fresh(True, welcome=False)
    assert lumi.home_waist() == lumi.HOME_WAIST_DEG
    real = wave_greet.DOOR
    try:
        wave_greet.DOOR = ((-3.0, 1.0), (-2.0, 3.0))   # a door far to the left: cut at WAIST_MAX_DEG
        fresh(True)
        assert lumi.home_waist() == wave_greet.WAIST_MAX_DEG
        wave_greet.DOOR = None
        assert lumi.home_waist() == lumi.HOME_WAIST_DEG
    finally:
        wave_greet.DOOR = real
    src = Path(lumi.__file__).read_text()
    assert "rest=lambda: home_waist() if on_charger() else 0.0" in src
    assert "fetch._waist_to(rest, in_place=True)" in src            # the checked waist turn, its sweep tested


def test_passers_then_the_door():
    """The head follows someone passing on the charger, then goes back toward the door once nobody is near."""
    L = fresh(True)
    real_busy, wave_greet.busy = wave_greet.busy, (lambda: False)
    try:
        people = [(40.0, 2.0)]
        L.vision = types.SimpleNamespace(seen=lambda m: list(people))
        L.det_yaw = lambda: 0.0
        L.passer_at = 0.0
        L.watch_passers()
        assert L.moves == [(lumi.HEAD_SIGN * 40.0, None)], L.moves
        people.clear()
        L.det_yaw = lambda: 40.0
        L.passer_at = 0.0
        L.passer_turned -= wave_greet.HEAD_BACK_GONE_S + 0.1   # they passed a while ago
        L.watch_passers()
        assert L.moves[-1] == DOOR_POSE and len(L.moves) == 2, L.moves
        L.passer_at = 0.0
        L.watch_passers()
        assert len(L.moves) == 2                      # once
    finally:
        wave_greet.busy = real_busy


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("head toward the door: ok")

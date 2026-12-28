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
# these checks were written in the old office (2026-12-17): its door, whatever door tasks/wave_greet.py holds now
LIVE_AIM = wave_greet.DOOR_AIM                       # the live setting, checked in test_faces_the_front
wave_greet.DOOR, wave_greet.DOOR_AIM = ((3.10, 1.72), (2.80, -0.18)), (2.61, 0.94)
wave_greet.DOOR_PITCH_DEG, wave_greet.WAIST_LEFT_DEG = None, 120.0

lumi.log = lambda *a: None
DOOR_POSE = (-60.0, 4.5)                            # the door's middle at (2.61 right, 0.94 ahead) m: 70 deg right, the
                                                    # head cut at its YAW_LIMIT with the waist at the front; the faces
                                                    # 0.22 m above the head camera 2.77 m away
REST_POSE = (-9.4, 4.5)                             # the waist turned 60.8 deg toward it: the head the rest of the way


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
    L = fresh(True)                                 # the waist turned toward the door: the head the rest
    waist["at"] = -60.8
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


def test_faces_the_front():
    """On the charger the base faces the door (owner, 2026-12-28): the waist rests at the front with Welcome on or off,
    and with the live setting the head looks straight ahead."""
    for welcome in (True, False):
        fresh(True, welcome=welcome)
        assert lumi.home_waist() == lumi.HOME_WAIST_DEG == 0.0
    real, wave_greet.DOOR_AIM = wave_greet.DOOR_AIM, LIVE_AIM
    try:
        assert wave_greet.door_head()[0] == 0.0
    finally:
        wave_greet.DOOR_AIM = real
    src = Path(lumi.__file__).read_text()
    assert "rest=lambda: home_waist() if on_charger() else 0.0" in src
    assert "fetch._waist_to(rest, in_place=True, " in src           # the checked waist turn, its sweep tested


def test_slow_to_the_rest_on_arriving():
    """Arriving at the charger the waist turns slowly to its rest (fetch.WAIST_SLOW_VEL, owner 2026-12-17); the other
    rest turns at the usual speed."""
    assert fetch.WAIST_SLOW_VEL < fetch.WAIST_VEL
    src = Path(lumi.__file__).read_text()
    assert 'args=("docked", True)' in src and 'waist_home_rest("at home", True)' in src
    assert '**({"vel": fetch.WAIST_SLOW_VEL} if slow else {})' in src


def test_look_turn_limits():
    """A voice or a person past the head's reach on the charger: the waist turns WAIST_MAX_DEG to the right and
    WAIST_LEFT_DEG to the left at most, the head looks on; off the charger LOOK_WAIST_MAX both ways."""
    turns = []
    real_to = fetch._waist_to
    fetch._waist_to = lambda rel, in_place=False, look=None, vel=None: turns.append(rel) or True
    try:
        for charger, angle, want in ((True, -80.0, -wave_greet.WAIST_MAX_DEG), (True, 130.0, wave_greet.WAIST_LEFT_DEG),
                                     (False, -80.0, -80.0)):
            L = fresh(charger)
            L.modes = types.SimpleNamespace(patrol=False)
            turns.clear()
            L.turn_body_to(angle)
            assert len(turns) == 1 and abs(turns[0] - want) < 0.01, (charger, angle, turns)
    finally:
        fetch._waist_to = real_to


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

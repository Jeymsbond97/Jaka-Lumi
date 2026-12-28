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
LIVE = wave_greet.DOOR, wave_greet.DOOR_AIM, wave_greet.DOOR_REST_DEG, wave_greet.DOOR_PITCH_DEG   # the settings in use
LIVE_LEFT = wave_greet.WAIST_LEFT_DEG
# these checks were written in the old office (2026-12-17): its door, whatever door tasks/wave_greet.py holds now
wave_greet.DOOR, wave_greet.DOOR_AIM, wave_greet.DOOR_REST_DEG = ((3.10, 1.72), (2.80, -0.18)), (2.61, 0.94), -60.8
wave_greet.DOOR_PITCH_DEG, wave_greet.WAIST_LEFT_DEG = None, 120.0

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
    """On the charger the waist rests toward the door, where the owner turned it by hand after the charger moved
    (DOOR_REST_DEG, 2026-12-17), with Welcome on or off, never cut back to WAIST_MAX_DEG; without a door at
    HOME_WAIST_DEG as before."""
    fresh(True)
    assert lumi.home_waist() == wave_greet.door_waist() == wave_greet.DOOR_REST_DEG == -60.8
    assert -75.0 < wave_greet.door_bearing() < -65.0                  # the door's middle (both cameras, the lidar)
    assert abs(wave_greet.door_waist() - wave_greet.door_bearing()) < 12.0   # the head covers the rest
    assert abs(wave_greet.door_waist()) > wave_greet.WAIST_MAX_DEG    # not cut to the waver turns' limit
    fresh(True, welcome=False)                      # Welcome off: it stands the same (owner, 2026-12-17)
    assert lumi.home_waist() == wave_greet.DOOR_REST_DEG
    lo, hi = lumi.head.AXIS_LIMITS[1]
    assert lo < wave_greet.DOOR_REST_DEG < hi       # within the body's waist range
    real = wave_greet.DOOR
    try:
        wave_greet.DOOR = None
        assert lumi.home_waist() == lumi.HOME_WAIST_DEG
    finally:
        wave_greet.DOOR = real
    src = Path(lumi.__file__).read_text()
    assert "rest=lambda: home_waist() if on_charger() else 0.0" in src
    assert "fetch._waist_to(rest, in_place=True, " in src           # the checked waist turn, its sweep tested


def test_live_rest_head_straight():
    """The settings in use (owner, 2026-12-28): at the rest toward the door the head is straight on the body."""
    old = wave_greet.DOOR, wave_greet.DOOR_AIM, wave_greet.DOOR_REST_DEG, wave_greet.DOOR_PITCH_DEG
    try:
        wave_greet.DOOR, wave_greet.DOOR_AIM, wave_greet.DOOR_REST_DEG, wave_greet.DOOR_PITCH_DEG = LIVE
        fresh(True)
        assert lumi.home_waist() == wave_greet.DOOR_REST_DEG == -29.0
        assert wave_greet.door_head(wave_greet.DOOR_REST_DEG) == (0.0, -5.0)
    finally:
        wave_greet.DOOR, wave_greet.DOOR_AIM, wave_greet.DOOR_REST_DEG, wave_greet.DOOR_PITCH_DEG = old


def test_live_turns_to_both_sides_and_back():
    """The settings in use (owner, 2026-12-28): from the rest at -29 the waist turns to people on both sides, within its
    limits; the turn back to the rest needs no lidar check with the hand up on the charger, a turn past the span does."""
    from robot import agv
    old = wave_greet.DOOR, wave_greet.DOOR_REST_DEG, wave_greet.WAIST_LEFT_DEG, wave_greet._rest
    real = fetch._waist_to, fetch._waist_turn, fetch.arm_route.where, agv.status
    turns, at = [], {"v": -29.0}
    try:
        wave_greet.DOOR, _, wave_greet.DOOR_REST_DEG, _ = LIVE
        wave_greet.WAIST_LEFT_DEG, wave_greet._rest = LIVE_LEFT, wave_greet.door_waist
        fetch._waist_turn = lambda: at["v"]
        fetch._waist_to = lambda rel, in_place=False, look=None, vel=None: turns.append(rel) or at.update(v=rel) or True
        assert wave_greet._waist_span() == (-45.0, 30.0)
        for bearing, want in ((-40.0, -45.0), (50.0, 21.0), (90.0, 30.0)):    # right, left, far left
            at["v"] = -29.0
            wave_greet._face(bearing)
            assert turns[-1] == want, (bearing, turns)
        fetch.arm_route.where = lambda: "wave_start"
        agv.status = lambda: {"charge_state": True, "move_status": "idle"}
        for start in (-45.0, 30.0):
            at["v"] = start
            assert fetch._dock_span(-29.0)                                  # back to the rest from both ends
        assert not fetch._dock_span(-45.0) and not fetch._dock_span(30.0)   # out past it: the lidar is asked
    finally:
        wave_greet.DOOR, wave_greet.DOOR_REST_DEG, wave_greet.WAIST_LEFT_DEG, wave_greet._rest = old
        fetch._waist_to, fetch._waist_turn, fetch.arm_route.where, agv.status = real


def test_slow_to_the_rest_on_arriving():
    """Arriving at the charger the waist turns slowly to its rest (fetch.WAIST_SLOW_VEL, owner 2026-12-17); the other
    rest turns at the usual speed."""
    assert fetch.WAIST_SLOW_VEL < fetch.WAIST_VEL
    src = Path(lumi.__file__).read_text()
    assert 'args=("docked", True)' in src and 'waist_home_rest("at home", True)' in src
    assert '**({"vel": fetch.WAIST_SLOW_VEL} if slow else {})' in src


def test_look_turn_never_right_of_the_rest():
    """A voice or a person to the right past the head's reach on the charger: the waist stops at the door rest, the
    head looks on (owner, 2026-12-17); to the left it turns as far as LOOK_WAIST_MAX; off the charger both ways."""
    turns = []
    real_to = fetch._waist_to
    fetch._waist_to = lambda rel, in_place=False, look=None, vel=None: turns.append(rel) or True
    try:
        for charger, angle, want in ((True, -80.0, -60.8), (True, 90.0, 29.2), (False, -80.0, -lumi.LOOK_WAIST_MAX)):
            L = fresh(charger)
            waist["at"] = wave_greet.DOOR_REST_DEG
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

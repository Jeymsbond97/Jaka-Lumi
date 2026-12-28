"""The door greeter after the live test of 2026-12-17 (owner, 10:57-11:02, Welcome on): leaves dropped as "too late to
see off" while the swings held the greeter up, the door line 0.75 m too near at its hinge end, slow arrivals from the
door line not counted, a fragment "진심으로 환영합니다." for more of a group, staff lines for guests on the 입주식 day,
the room's hello before the door's welcome. No robot.

    PYTHONPATH=$PWD:$PWD/tests .venv/bin/python -m pytest -q tests/test_door_live.py"""
import math
import threading
import time

import no_robot                                     # noqa: F401  any connection to the robot fails the test
import pytest

from tasks import door_lines as dl
from tasks import greetings
from tasks import wave_greet as g

WAIST_THEN = -47.0   # deg the waist rested at when this was recorded (another place since 2026-12-28)
A, B = [1.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 1.0]   # clothes signatures (vision/reid.py) of two people


@pytest.fixture
def door(monkeypatch):
    """The door watch empty, the live door, nothing said."""
    said = []
    monkeypatch.setattr(g, "DOOR", g.DOOR)
    monkeypatch.setattr(g, "log", lambda *a: None)
    monkeypatch.setattr(g, "_door_events", [])
    monkeypatch.setattr(g, "_door_tracks", {c: [] for c in g.CAMERAS})
    monkeypatch.setattr(g, "_door_lost", {c: [] for c in g.CAMERAS})
    monkeypatch.setattr(g, "_door_said", {"in": 0.0, "out": 0.0})
    monkeypatch.setattr(g, "_spoke", {"end": 0.0, "until": 0.0, "asked": False})
    monkeypatch.setattr(g, "_bye_said", {"t": 0.0, "heard": 0.0})
    monkeypatch.setattr(g, "_door_memory", g._DoorMemory())
    monkeypatch.setattr(g, "_say", lambda lines, lang, always=False, bearing=None: said.append(lines[0][lang]) or True)
    monkeypatch.setattr(greetings, "EVENT_FORCE", False)
    return said


def _middle_normal():
    (ax, ay), (bx, by) = g.DOOR
    mid = ((ax + bx) / 2, (ay + by) / 2)
    n = g._door_side((mid[0] + 1e-3, mid[1]))[0] - g._door_side(mid)[0], \
        g._door_side((mid[0], mid[1] + 1e-3))[0] - g._door_side(mid)[0]
    k = math.hypot(*n)
    return mid, (n[0] / k, n[1] / k)


def _spot(inside):
    mid, n = _middle_normal()
    return (mid[0] + inside * n[0], mid[1] + inside * n[1])


def test_door_line_where_the_owner_stood(door):
    """The owner on the door line read 3.2 m from the torso camera at about -9 deg, the waist at WAIST_THEN: on the line
    (the first DOOR counted them 0.45 m outside: its hinge end was the open leaf's free edge)."""
    s, along = g._door_side(g._floor(-9.0, 3.2, 0.0, WAIST_THEN))
    assert abs(s) < 0.15, s
    (ax, ay), (bx, by) = g.DOOR
    assert 0.0 <= along <= math.hypot(bx - ax, by - ay)
    s, _ = g._door_side(g._floor(-12.0, 3.0, 0.0, WAIST_THEN))   # a "leave" live: still on the line, not out
    assert s > -g.DOOR_CROSS_M, s


def test_slow_arrival_from_the_door_line(door):
    """Seen on the door line, then nearer, stopping a while 0.7 m inside (6 s) before going on: they came in (owner,
    2026-12-17: seen at the door line, then nearer, is coming in)."""
    path = [0.0, 0.0, 0.1] + [0.7] * 27 + [0.8, 1.0, 1.1]
    for i, p in enumerate(path):
        g._door_look("torso", [(0.0, 3.0, _spot(p))], 1000.0 + i * 0.22)
    assert [e["kind"] for e in g._door_events] == ["in"], g._door_events


def test_goodbye_after_the_sentence_it_waited_for(door):
    """A leave while Lumi says a welcome is seen off once the sentence ends, a little late (live: dropped 4 s after
    the leave); never DOOR_BYE_MAX_S after it."""
    g._door_note("out", 100.0, -12.0, 3.0)
    g._spoke["end"] = 106.0                       # the welcome said from 99 to 106
    out = g._door_take("out", 107.0)
    assert len(out) == 1, g._door_events
    g._door_note("out", 200.0, -12.0, 3.0)
    assert g._door_take("out", 206.0)                                        # 6 s late, nothing said before: said
    g._door_note("out", 300.0, -12.0, 3.0)
    assert not g._door_take("out", 300.0 + g.DOOR_BYE_FRESH_S + 0.5)        # nobody could say it in time: dropped
    g._door_note("out", 400.0, -12.0, 3.0)
    g._spoke["end"] = 400.0 + g.DOOR_BYE_MAX_S - 0.5
    assert not g._door_take("out", 400.0 + g.DOOR_BYE_MAX_S + 0.5)          # a long sentence: not that late


def test_door_voice_while_the_greeter_is_held_up(door, monkeypatch):
    """The goodbye comes from its own thread while step is held up by swings (live: 8 of 17 leaves dropped)."""
    monkeypatch.setattr(g, "_on", lambda: True)
    monkeypatch.setattr(g, "_door_home", lambda: True)
    monkeypatch.setattr(g, "_lang", lambda: 1)
    monkeypatch.setattr(g, "_task_running", lambda: False)
    stop = threading.Event()
    th = threading.Thread(target=g._voice_run, args=(stop,), daemon=True)
    th.start()
    try:
        g._door_note("out", time.time(), -12.0, 3.0)
        end = time.time() + g.DOOR_GATHER_MAX_S + 2.0
        while not door and time.time() < end:
            time.sleep(0.05)
    finally:
        stop.set()
        th.join(2.0)
    assert len(door) == 1 and door[0] in [ko for _, ko in dl.SINGLE_BYE], door


def test_more_of_a_group_hears_a_whole_line(door):
    """One more coming in just after a welcome: a whole welcome, never a short word (live: '진심으로 환영합니다.'); two
    more: the group's line."""
    short = {ko for _, ko in dl.NEUTRAL_SHORT}
    for _ in range(20):
        one = dl.welcome(1, more=True)[1]
        assert one not in short and one in {ko for _, ko in dl.SINGLE_WELCOME + [x for v in dl.TIMED_WELCOME.values()
                                                                                for x in v]}, one
        assert dl.welcome(2, more=True)[1] in {ko for _, ko in dl.GROUP_WELCOME[2]}
        assert dl.goodbye(1, more=True)[1] in {ko for _, ko in dl.SINGLE_BYE}
    greetings.EVENT_FORCE = True
    for _ in range(20):
        line = dl.welcome(2, more=True)[1]
        assert line not in short and dl.syllables(line) >= 15 and ("두 분" in line or "여러분" in line), line


def test_more_of_a_group_at_the_door(door, monkeypatch):
    """Two come in 3 s after a welcome (live 11:02:22): their group line, not the fragment."""
    monkeypatch.setattr(g, "_talk", lambda: True)
    monkeypatch.setattr(g, "_lang", lambda: 1)
    g._door_said["in"] = 999.0
    ins = [{"kind": "in", "t": 1002.0, "bearing": 22.0, "d": 2.2, "spot": None, "cam": "torso", "said": False},
           {"kind": "in", "t": 1002.5, "bearing": 32.0, "d": 2.1, "spot": None, "cam": "torso", "said": False}]
    g._door_welcome(ins, 1004.0)
    assert len(door) == 1 and door[0] in {ko for _, ko in dl.GROUP_WELCOME[2]}, door


def _cross(kind, t, look=A):
    return g._door_staff([{"t": t, "cam": "torso", "track": {"look": look, "face": None}}], kind, t)


def test_staff_on_the_event_day(door):
    """On the 입주식 day guests come first: back in within minutes of going out is staff ("다녀오셨습니까?"), later a
    guest again; going out as staff only after real come-and-go (out and back in before)."""
    greetings.EVENT_FORCE = True
    t = 10_000.0
    assert _cross("in", t) is None                      # a guest comes in
    assert _cross("out", t + 600) is None               # ... leaves after a visit: the guest goodbye
    assert _cross("in", t + 1800) is None               # back 20 min later: a guest again (was "back")
    assert _cross("out", t + 1900) is None              # 4 crossings, but never out and back within minutes
    assert _cross("in", t + 1960) is None               # back within a minute once: a guest who stepped out (owner,
    assert _cross("out", t + 2000) is None              # 2026-12-17: the return word, test_door_return.py)
    assert _cross("in", t + 2050) == "back"             # again within minutes: clearly staff
    assert _cross("out", t + 2100) in ("out", "done")   # real come-and-go: the staff's goodbye
    assert _cross("in", t + 3000, look=B) is None       # someone else: a guest


def test_staff_on_other_days(door):
    """Other days as before (owner, 2026-12-11): back within STAFF_BACK_S, or STAFF_CROSSINGS crossings."""
    t = 10_000.0
    assert _cross("in", t) is None
    assert _cross("out", t + 600) is None
    assert _cross("in", t + 1800) == "back"             # back 20 min later: staff
    assert _cross("out", t + 1900) in ("out", "done")   # crossed twice already


def test_room_hello_waits_for_the_door(door):
    """The room's hello waits while someone comes in through the door (live 10:57:54: it took the voice first)."""
    assert not g._door_coming(500.0)
    g._door_look("torso", [(0.0, 3.0, _spot(-0.2))], 500.0)       # on the door line, from outside
    g._door_look("torso", [(0.0, 3.0, _spot(0.2))], 500.2)
    assert g._door_coming(500.3)
    g._door_tracks["torso"] = []
    g._door_note("in", 501.0, 10.0, 2.0)
    assert g._door_coming(501.1)
    g._door_events[0]["said"] = True
    assert not g._door_coming(501.2)

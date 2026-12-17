"""Someone back through the door (owner, 2026-12-17): within RETURN_S (30 min) of their last crossing, in or out, no
welcome and no introduction again, only a short return word (door_lines.return_line, no 환영, no 손님); later the
whole welcome. On the 입주식 day "다녀오셨습니까" only for someone clearly staff (came back within minutes before).
No robot: the door's people are faked.

    PYTHONPATH=$PWD:$PWD/tests .venv/bin/python -m pytest -q tests/test_door_return.py"""
import pytest

from tasks import door_lines as dl
from tasks import greetings
from tasks import wave_greet as g

A, B = [1.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 1.0]   # clothes signatures (vision/reid.py) of two people
RETURN = {ko for _, ko in dl.RETURN}


@pytest.fixture
def said(monkeypatch):
    out = []
    monkeypatch.setattr(g, "log", lambda *a: None)
    monkeypatch.setattr(g, "_door_said", {"in": 0.0, "out": 0.0})
    monkeypatch.setattr(g, "_door_memory", g._DoorMemory())
    monkeypatch.setattr(g, "_door_again", {"in": False, "out": False})
    monkeypatch.setattr(g, "_talk", lambda: True)
    monkeypatch.setattr(g, "_lang", lambda: 1)
    monkeypatch.setattr(g, "_say", lambda lines, lang, always=False, bearing=None: out.append(lines[0][lang]) or True)
    monkeypatch.setattr(greetings, "EVENT_FORCE", True)
    return out


def _in(t, *looks):
    g._door_welcome([{"kind": "in", "t": t, "bearing": 10.0 * i, "d": 2.0, "cam": "torso", "said": False,
                      "track": {"look": look, "face": None}} for i, look in enumerate(looks)], t)


def _out(t, look=A):
    g._door_staff([{"t": t, "cam": "torso", "track": {"look": look, "face": None}}], "out", t)


def test_back_within_30_min_no_welcome(said):
    t = 50_000.0
    _in(t, A)
    assert "루미" in said[-1] and said[-1] not in RETURN               # first time: the whole welcome
    _out(t + 120)
    _in(t + 300, A)                                                     # back 3 min after going out
    assert said[-1] in RETURN
    _out(t + 400)
    _in(t + 400 + 1200, A)                                              # 20 min out: still no welcome again
    assert said[-1] in RETURN
    _out(t + 1700)
    _in(t + 1700 + 1801, A)                                             # over 30 min: the whole welcome again
    assert "루미" in said[-1] and said[-1] not in RETURN
    for ko in RETURN:
        assert "환영" not in ko and "루미" not in ko and "손님" not in ko and "?" not in ko, ko


def test_came_in_and_in_again(said):
    t = 60_000.0
    _in(t, A)
    _in(t + 500, A)                                                     # seen coming in again (the out was missed)
    assert said[-1] in RETURN


def test_someone_new_among_them_gets_the_welcome(said):
    t = 70_000.0
    _in(t, A)
    _out(t + 60)
    _in(t + 200, A, B)                                                  # back with someone new: their group welcome
    assert said[-1] not in RETURN and "두 분" in said[-1]
    g._door_welcome([{"kind": "in", "t": t + 900, "bearing": 0.0, "d": 2.0, "cam": "torso", "said": False}], t + 900)
    assert said[-1] not in RETURN                                       # someone without a look: a new guest


def test_event_day_staff_only_when_clear(said):
    t = 80_000.0
    _in(t, A)
    _out(t + 600)
    _in(t + 660, A)                                                     # back within a minute, the first time:
    assert said[-1] in RETURN                                           # a guest who stepped out, no 다녀오셨습니까
    _out(t + 700)
    _in(t + 760, A)                                                     # real come-and-go: clearly staff now
    assert said[-1] in {ko for _, ko in dl.STAFF_LINES["back"]}


def test_return_line_varies():
    seen = [dl.return_line()[1] for _ in range(8)]
    assert all(seen[i] != seen[i - 1] for i in range(1, len(seen)))

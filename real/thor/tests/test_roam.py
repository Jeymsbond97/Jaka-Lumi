"""The gentle word to someone looking around the room (tasks/wave_greet._roamer, owner 2026-12-17): only after they
stay ROAM_DWELL_S in view within ROAM_M, once a person until they were out of view ROOM_GONE_S (the room memory,
30 min), at most one word every ROAM_EVERY_S, never while Lumi speaks, while a reply window is open or while someone
talks to Lumi (_home is false then). No robot: the cameras' people are faked.

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_roam.py"""
import numpy as np

from tasks import greetings, wave_greet as wg


def person(i, dist=2.0, bearing=10.0):
    face = np.zeros(8)
    face[i] = 1.0                                    # one face each: alike only to itself
    return (bearing, dist, None, face.tolist(), False, False)


def setup(monkeypatch, people):
    monkeypatch.setattr(wg, "_in_range", lambda now: [p for p in people() if p is not None])
    monkeypatch.setattr(wg, "_home", lambda: True)
    monkeypatch.setattr(wg, "invite", lambda now=None: {"until": 0.0, "bearing_deg": None, "line": ""})
    monkeypatch.setattr(wg._passed, "known", [])
    monkeypatch.setattr(wg._lingering, "known", [])
    monkeypatch.setitem(wg._st, "roam_at", 0.0)


def test_after_a_stay_and_once_a_person(monkeypatch):
    seen = [person(0)]
    setup(monkeypatch, lambda: seen)
    t = 1_000_000.0
    assert wg._roamer(t) is None                                  # just came into view
    assert wg._roamer(t + wg.ROAM_DWELL_S - 1) is None
    p = wg._roamer(t + wg.ROAM_DWELL_S + 0.5)
    assert p is not None and p[1] == 2.0
    wg._mark_passed(t + wg.ROAM_DWELL_S + 0.5)                    # the word was said: never again to them ...
    for dt in (10, 600, 1500):
        assert wg._roamer(t + dt) is None
    seen[:] = []                                                  # ... until out of view the room memory (30 min)
    t2 = t + 1500
    assert wg._roamer(t2) is None
    seen[:] = [person(0)]
    assert wg._roamer(t2 + 600) is None                          # back after 10 min: still remembered
    seen[:] = []
    wg._roamer(t2 + 601)
    back = t2 + 601 + wg.ROOM_GONE_S + 1
    seen[:] = [person(0)]
    assert wg._roamer(back) is None and wg._roamer(back + wg.ROAM_DWELL_S + 1) is not None


def test_far_people_and_newcomers(monkeypatch):
    seen = [person(1, dist=wg.ROAM_M + 0.5)]
    setup(monkeypatch, lambda: seen)
    t = 2_000_000.0
    wg._roamer(t)
    assert wg._roamer(t + 30) is None                             # beyond ROAM_M: no word
    seen.append(person(2, dist=1.5))
    assert wg._roamer(t + 31) is None and wg._roamer(t + 31 + wg.ROAM_DWELL_S) is not None


def test_pace(monkeypatch):
    setup(monkeypatch, lambda: [])
    t = 3_000_000.0
    assert wg._roam_ok(t)
    wg._st["roam_at"] = t                                         # a word now: none to anyone for ROAM_EVERY_S
    assert not wg._roam_ok(t + wg.ROAM_EVERY_S - 1) and wg._roam_ok(t + wg.ROAM_EVERY_S + 0.1)
    assert 30 <= wg.ROAM_EVERY_S <= 120 and wg.ROAM_DWELL_S >= 3
    monkeypatch.setattr(wg, "invite", lambda now=None: {"until": now + 5, "bearing_deg": 0.0, "line": "x"})
    assert not wg._roam_ok(t + 1000)                              # someone may be answering a greeting
    monkeypatch.setattr(wg, "invite", lambda now=None: {"until": 0.0, "bearing_deg": None, "line": ""})
    monkeypatch.setattr(wg, "_home", lambda: False)               # someone is talking to Lumi (or it is away)
    assert not wg._roam_ok(t + 1000)
    monkeypatch.setattr(wg, "_home", lambda: True)
    assert wg._speaking.acquire(blocking=False)
    try:
        assert not wg._roam_ok(t + 1000)                          # still saying something
    finally:
        wg._speaking.release()
    assert wg._roam_ok(t + 1000)


def test_roam_lines():
    for kind in ("roam", "event_roam"):
        talk_on, quiet = greetings.lines(kind), greetings.lines(kind, False)
        assert len(talk_on) >= 1500 and len(quiet) >= 100, kind
        for en, ko in talk_on:
            assert "둘러보시고" in ko and greetings.sentences(ko)[0].startswith(("안녕", "반갑", "손님", "만나")), ko
            assert greetings.asks(ko) and not greetings.problems(ko, greetings.span(kind)), ko
        assert all(not greetings.promises(ko) for _, ko in quiet)
    assert any("입주식" in ko or "새 사무실" in ko or "보금자리" in ko for _, ko in greetings.lines("event_roam"))

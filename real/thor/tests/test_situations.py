"""Each situation gets its own bank (owner, 2026-12-17): one person or a group, coming in, in the room, looking
around, waving, leaving, back through the door, the staff, someone talking to Lumi, the time of day; the 입주식's
banks while it is on. No robot.

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_situations.py"""
import calendar
import random

import pytest

from tasks import bye_lines, door_lines as dl, greetings as g, hello_lines, wave_lines


def kst(h, m=0):
    return calendar.timegm((2026, 12, 18, h - 9, m, 0))


def bank(kind, talk=True, period=None):
    return {ko for _, ko in g.lines(kind, talk, period)}


@pytest.fixture(params=[False, True], ids=["everyday", "event"])
def event(request, monkeypatch):
    monkeypatch.setattr(g, "EVENT_FORCE", request.param)
    return request.param


def kind(name, event):
    return g.EVENT_KIND.get(name, name) if event else name


def test_each_situation_its_bank(event):
    rng = random.Random(5)
    for _ in range(5):
        assert dl.welcome(1, rng=rng)[1] in set().union(*(bank(kind("welcome", event), True, p) for p in dl.PERIODS)) \
            if not event else dl.welcome(1, rng=rng)[1] in bank("event_welcome")
        for n in (2, 3, 5):
            assert dl.welcome(n, rng=rng)[1] in bank(kind(f"group_{min(n, 4)}", event))          # a group: plural
            assert dl.goodbye(n, rng=rng)[1] in bank(kind(f"group_bye_{min(n, 4)}", event))
        assert hello_lines.line(rng)[1] in bank("event_room" if event else "wave")                             # the Wave button
        assert hello_lines.line(rng, people=3)[1] in bank("event_group_room_3" if event else "group_room_3")
        assert wave_lines.room_line(rng)[1] in bank(kind("room", event))                         # in the room
        assert wave_lines.roam_line(rng)[1] in bank(kind("roam", event))                         # looking around
        ko = wave_lines.intro_line(rng)[1]; assert ko.startswith("안녕하세요") and (ko in bank(kind("waved", event)) | bank(kind("waved", event), False) or ko[len("안녕하세요. "):] in bank(kind("waved", event)) | bank(kind("waved", event), False))
        assert dl.return_line(rng)[1] in {ko for _, ko in dl.RETURN}                             # back within 30 min
        assert dl.staff_line("back", rng)[1] in {ko for _, ko in dl.STAFF_LINES["back"]}         # the staff
    if not event:
        assert bye_lines.line(rng)[1] in bank("bye", True, None) | bank("bye", True, "evening")


def test_group_lines_say_the_number(event):
    for n, word in ((2, "두 분"), (3, "세 분"), (4, "여러분")):
        assert all(word in ko for ko in bank(kind(f"group_{n}", event)))
        assert all(word in ko for ko in bank(kind(f"group_bye_{n}", event)))
    assert not any(w in ko for w in ("두 분", "세 분", "여러분") for ko in bank(kind("welcome", event)))


def test_time_of_day_everyday(monkeypatch):
    monkeypatch.setattr(g, "EVENT_FORCE", False)
    assert any("아침 일찍" in ko for ko in bank("welcome", True, dl.period(kst(8))))
    assert not any("저녁" in ko for ko in bank("welcome", True, dl.period(kst(10))))
    assert any("저녁" in ko for ko in bank("bye", True, dl.period(kst(18, 30))))


def test_in_a_talk_only_a_short_word():
    assert dl.CHAT_WELCOME == [("Welcome.", "어서 오세요.")]    # someone comes in while Lumi talks with another

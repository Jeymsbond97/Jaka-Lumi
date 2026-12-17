"""The 입주식 event bank (tasks/greetings.py, owner 2026-12-17): on from 2026-12-17 to 2026-12-31 KST unless
data/event_off exists; while on, every welcome, hello, wave reply and goodbye is a host's event line, thousands of
them, 합쇼체, to 손님 or a group by its number, the welcome first and then Lumi's intro and an offer; the goodbye wishes
a good year-end and new year; the talk's model hears today's event and is told to invent nothing.

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_event.py"""
import calendar
import random
import re

from tasks import greetings as g

WELCOMES = ("event_welcome", "event_group_2", "event_group_3", "event_group_4")
ROOMS = ("event_room", "event_group_room_2", "event_group_room_3", "event_group_room_4")   # in the room: no 어서
BYES = ("event_bye", "event_group_bye_2", "event_group_bye_3", "event_group_bye_4")


def kst(y, m, d, h=12):
    return calendar.timegm((y, m, d, h - 9, 0, 0))


def test_on_by_the_dates_and_the_switch(tmp_path):
    real = g.EVENT_FORCE, g.EVENT_OFF
    try:
        g.EVENT_FORCE, g.EVENT_OFF = None, tmp_path / "event_off"
        assert g.event_on(kst(2026, 12, 17)) and g.event_on(kst(2026, 12, 31, 23))
        assert not g.event_on(kst(2027, 1, 1, 1)) and not g.event_on(kst(2026, 12, 16, 23))
        g.EVENT_OFF.touch()                                  # touch data/event_off: off at once
        assert not g.event_on(kst(2026, 12, 17)) and g.event_fact(kst(2026, 12, 17)) == ""
    finally:
        g.EVENT_FORCE, g.EVENT_OFF = real


def test_thousands_and_rules():
    for kind in WELCOMES:
        assert len(g.lines(kind)) >= 250, (kind, len(g.lines(kind)))
        assert len(g.lines(kind, False)) >= 150, kind
    assert len(g.lines("event_welcome")) >= 600
    assert all(len(g.lines(k)) >= 170 for k in BYES)
    for kind in WELCOMES + BYES:
        for talk in ((True,) if "bye" in kind else (True, False)):
            for en, ko in g.lines(kind, talk):
                assert not g.problems(ko, g.span(kind)), (kind, ko, g.problems(ko))
                assert ko.count("연말") <= 1 and len(re.findall(r"바랍니다|기다리겠습니다", ko)) <= 1, ko
                assert "들어오십시오" not in ko and "걸음으로 왕림" not in ko, ko
                assert "보내 주신" not in ko and "편안한 시간" not in ko, ko
                assert en and not re.search(r"[가-힣]", en), en
                assert "고객님" not in ko and "찾아 주" not in ko and "이민석" not in ko, ko


def test_welcome_first_then_intro_and_offer():
    for kind, who in list(zip(WELCOMES, ("", "두 분", "세 분", "여러분"))) + list(zip(ROOMS, ("", "두 분", "세 분", "여러분"))):
        for talk in (True, False):
            for en, ko in g.lines(kind, talk):
                assert who in ko and "루미" in ko and "손님" not in ko, ko   # no 손님 (owner, 2026-12-17)
                assert re.search(r"연말|한 해|입주식|새 사무실|보금자리|왕림|축하|새 출발", ko), ko   # the event, before the intro
                ss = g.sentences(ko)
                intro = next(i for i, s in enumerate(ss) if "루미" in s)
                assert intro >= 2 and re.search(r"연말|한 해|입주식|사무실|보금자리|왕림|축하|출발", " ".join(ss[:intro])), ko
                assert g.asks(ko) if talk else not g.promises(ko), (talk, ko)
            assert kind in WELCOMES or all("어서" not in ko for _, ko in g.lines(kind, talk))
            assert g.sentences(g.lines(kind, talk)[0][1])[1].endswith(("감사합니다.", "감사드립니다.", "환영합니다."))
            if kind not in ("event_welcome", "event_room"):
                assert all("손님" not in ko for _, ko in g.lines(kind, talk))


def test_goodbye_wishes_the_year_end():
    for kind in BYES:
        lines = [ko for _, ko in g.lines(kind)]
        assert all(re.search(r"연말|새해|한 해", ko) for ko in lines), kind
        assert all("?" not in ko and not g.OFFERS.search(ko) for ko in lines), kind
        assert any("새해 복 많이 받으십시오" in ko for ko in lines)


def test_pick_swaps_while_on():
    real = g.EVENT_FORCE
    try:
        rng = random.Random(3)
        g.EVENT_FORCE = True
        for kind, ev in (("welcome", "event_welcome"), ("group_2", "event_group_2"), ("bye", "event_bye"),
                         ("group_bye_4", "event_group_bye_4")):
            assert g.pick(kind, rng=rng) in g.lines(ev), kind
        # people already in the room, mostly the staff, get the everyday lines, no event thanks (owner, 2026-12-17)
        for kind in ("room", "wave", "waved", "roam", "group_room_2"):
            for _ in range(30):
                line = g.pick(kind, rng=rng)
                assert line in g.lines(kind) and "입주식" not in line[1] and "새 사무실" not in line[1], (kind, line)
        assert g.pick("welcome", False, rng=rng) in g.lines("event_welcome", False)
        assert "입주식" in g.event_fact() and "never guess" in g.event_fact()
        g.EVENT_FORCE = False
        assert g.pick("welcome", rng=rng) in g.lines("welcome") and g.event_fact() == ""
    finally:
        g.EVENT_FORCE = real


def test_buttons_and_door_say_event_lines():
    from tasks import bye_lines, door_lines, hello_lines, wave_lines
    real = g.EVENT_FORCE
    try:
        g.EVENT_FORCE = True
        rng = random.Random(4)
        # the WAVE button greets a guest from outside: the event's lines (owner, 2026-12-17)
        assert hello_lines.line(rng)[1] in {k for _, k in g.lines("event_room")}
        assert hello_lines.line(rng, people=3)[1] in {k for _, k in g.lines("event_group_room_3")}
        assert bye_lines.line(rng)[1] in {k for _, k in g.lines("event_bye")}
        assert door_lines.welcome(1, rng=rng)[1] in {k for _, k in g.lines("event_welcome")}
        assert door_lines.goodbye(2, rng=rng)[1] in {k for _, k in g.lines("event_group_bye_2")}
        assert "입주식" not in wave_lines.room_line(rng)[1]
    finally:
        g.EVENT_FORCE = real


def test_waved_thanks_the_wave():
    for talk in (True, False):
        lines = [ko for _, ko in g.lines("event_waved", talk)]
        assert len(lines) >= 20 and all("인사해 주셔서" in ko or "손 흔들어 주셔서" in ko for ko in lines)
        assert all("어서" not in ko and "루미" in ko for ko in lines)

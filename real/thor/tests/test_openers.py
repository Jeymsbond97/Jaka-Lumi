"""Every welcome starts with "어서 오세요" or "안녕하세요", every goodbye with "안녕히 가세요", "조심히 가세요" or
"살펴 가세요" (after a group's 두 분 / 세 분 / 여러분), no goodbye word again at the end (owner, 2026-12-17).

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_openers.py"""
import collections
import random
import re

from tasks import door_lines as dl, greetings as g, wave_lines

GROUP = r"(?:(?:두 분|세 분|여러분), )?"
HELLO = re.compile(rf"^{GROUP}(?:어서 오세요|안녕하세요)\. ")
BYE = re.compile(rf"^{GROUP}(?:안녕히 가세요|조심히 가세요|살펴 가세요)\. ")
OLD = ("반갑습니다,", "만나 뵙게 되어 반갑습니다,", "안녕하십니까", "어서 오십시오")


def test_composed_banks():
    for kind in g.KINDS + g.EVENT_KINDS:
        for talk in ((True,) if "bye" in kind else (True, False)):
            for en, ko in g.lines(kind, talk):
                if g._room_kind(kind):                  # the room: words to the moment (test_room_style)
                    assert "어서 오" not in ko and not ko.startswith("반갑습니다"), (kind, ko)
                elif "bye" in kind:
                    assert BYE.match(ko), (kind, ko)
                    assert not re.search(r"(?:안녕히|조심히|살펴) (?:들어)?가(?:십시오|세요)\.$", ko[8:]), (kind, ko)
                else:
                    assert HELLO.match(ko) and not any(w in ko for w in OLD), (kind, ko)
                    assert not ko.startswith("반갑"), ko


def test_other_welcomes_and_goodbyes():
    for _, ko in dl.RETURN + dl.CHAT_WELCOME + wave_lines.GREET + list(dl.NEUTRAL_WELCOME):
        assert HELLO.match(ko + " ") or HELLO.match(ko), ko
    for v in (dl.NEUTRAL_BYE,):
        for _, ko in v:
            assert BYE.match(ko + " ") or BYE.match(ko), ko


def test_mix_door_and_room():
    rng = random.Random(2)
    door = collections.Counter(g.pick("welcome", rng=rng)[1].split(".")[0] for _ in range(300))

    bye = collections.Counter(g.pick("bye", rng=rng)[1].split(".")[0] for _ in range(300))
    assert door["어서 오세요"] > door["안녕하세요"] > 40, door
    assert bye["안녕히 가세요"] > bye["조심히 가세요"] and bye["안녕히 가세요"] > bye["살펴 가세요"] and len(bye) == 3, bye


def test_room_style():
    """People already in the room (owner, 2026-12-17): short words to the moment; 안녕하세요 at most about 1 in 4,
    who Lumi is about 1 in 10, never the same as one of the last lines; groups by their number."""
    rng = random.Random(9)
    for kind in ("room", "roam", "waved", "group_room_2", "group_room_4"):
        said = [g.pick(kind, rng=rng)[1] for _ in range(400)]
        hello = sum(re.match(rf"^{GROUP}안녕하세요", ko) is not None for ko in said) / len(said)
        intro = sum("루미" in ko for ko in said) / len(said)
        assert hello <= 0.27 and intro <= 0.15, (kind, hello, intro)
        assert all(said[i] not in said[max(0, i - 50):i] for i in range(len(said))), kind
        assert len(g.lines(kind)) >= 130, kind
        assert all(not re.search(r"[?？]\s*$", ko) for ko in said), kind
        if kind.startswith("group_room_"):
            assert all(ko.startswith(("두 분", "여러분")) for ko in said), kind
    assert len(g.lines("room")) >= 250
    assert not any(re.search(r"입주식|연말|왕림|축하", ko) for _, ko in g.lines("room") + g.lines("roam"))

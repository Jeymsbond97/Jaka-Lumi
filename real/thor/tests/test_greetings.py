"""The composed greetings (tasks/greetings.py, owner 2026-12-15): thousands of lines per kind, every one in 합쇼체,
to 손님 (a group by its number), never 고객님 or 찾아 주셔서, the length the voice says in about 8-10 s, one question
at most and only at the end, no word stem twice, the welcome invites an answer (talk on) or promises nothing (talk
off), the goodbye offers no chat, no line or opener back to back.

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_greetings.py"""
import random
import re

from tasks import greetings as g

g.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)

WELCOMES = ("welcome", "wave")   # the room kinds: tests/test_openers.py test_room_style
GROUPS = {"group_2": "두 분", "group_3": "세 분", "group_4": "여러분", "group_room_2": "두 분",
          "group_room_4": "여러분"}
BYES = {"bye": "", "group_bye_2": "두 분", "group_bye_3": "세 분", "group_bye_4": "여러분"}
PERIODS = (None, "early", "morning", "lunch", "afternoon", "evening", "late")
TIME_WORDS = ("아침", "오전", "점심", "오후", "저녁", "밤", "새벽")


def every(kind, talk=True, period=None):
    return g.lines(kind, talk, period)


def test_thousands_per_kind():
    assert len(every("room")) >= 250
    for kind in ("welcome", "wave"):
        assert len(every(kind)) >= 1000 and len(every(kind, False)) >= 1000, (kind, len(every(kind)))
    for kind in GROUPS:
        lo = (130, 25) if "room" in kind else (600, 400)
        assert len(every(kind)) >= lo[0] and len(every(kind, False)) >= lo[1], (kind, len(every(kind, False)))
    assert len(every("waved")) >= 100 and len(every("waved", False)) >= 40 and len(every("bye")) >= 1000
    assert all(len(every(k)) >= 150 for k in BYES)


def test_rules_hold_for_every_line():
    for kind in WELCOMES + tuple(GROUPS) + tuple(BYES):
        for talk in ((True,) if "bye" in kind else (True, False)):
            for en, ko in every(kind, talk):
                assert not g.problems(ko, g.span(kind)), (kind, ko, g.problems(ko))
                assert en and not re.search(r"[가-힣]", en), (kind, en)


def test_hapsyo_endings_and_words():
    for kind in WELCOMES + tuple(GROUPS) + tuple(BYES):
        for en, ko in every(kind):
            for s in g.sentences(g.OPENER.sub("", ko)):              # after the 해요체 greeting (2026-12-17)
                assert re.search(r"(니다|니까|시오)(, (손님|두 분|세 분|여러분))?[.?!]$", s), (kind, s)
            assert "고객님" not in ko and "찾아 주" not in ko and "컷션" not in ko, ko
            assert not re.search(r"요[.?!]", g.OPENER.sub("", ko)), ko


def test_length_in_seconds():
    for kind in WELCOMES:
        for en, ko in every(kind) + every(kind, False):
            assert 7.0 <= g.speech_s(ko) <= 11.0, (kind, g.speech_s(ko), ko)
    for kind in BYES:
        for en, ko in every(kind):
            assert 5.0 <= g.speech_s(ko) <= 10.5, (kind, ko)


def test_single_introduces_lumi_without_an_address():
    for kind in WELCOMES:
        for talk in (True, False):
            for en, ko in every(kind, talk):
                assert "손님" not in ko and "루미" in ko and "Lumi" in en and "guest" not in en, ko
                assert not any(w in ko for w in ("두 분", "세 분", "여러분")), ko
                assert g.asks(ko) if talk else not g.promises(ko), (kind, talk, ko)


def test_group_plural_never_one_guest():
    for kind, word in GROUPS.items():
        for talk in (True, False):
            for en, ko in every(kind, talk):
                assert word in ko and "손님" not in ko and ("루미" in ko or "room" in kind), ko
    for kind, word in BYES.items():
        for en, ko in every(kind):
            assert word in ko, ko
            assert "루미" not in ko and not g.OFFERS.search(ko) and "?" not in ko, ko   # no offer of a chat


def test_room_and_wave_never_welcome_at_the_door():
    for kind in ("room", "wave", "waved", "group_room_2", "group_room_4"):
        for en, ko in every(kind) + every(kind, False):
            assert not re.search(r"어서 (?:들어)?오|환영|오신 것", ko), (kind, ko)


def test_time_of_day_only_by_the_clock():
    for kind in WELCOMES + tuple(GROUPS) + tuple(BYES):
        for en, ko in every(kind):
            assert not any(w in ko for w in TIME_WORDS), (kind, ko)
    assert any("아침 일찍" in ko for _, ko in every("welcome", True, "early"))
    assert not any("저녁" in ko for _, ko in every("welcome", True, "morning"))
    assert any("저녁" in ko for _, ko in every("bye", True, "evening"))


def test_address_before_and_after():
    """No address for one person (owner, 2026-12-17: the staff hear the lines too): the greeting alone starts the
    line ("어서 오십시오. ...", "안녕히 가십시오. ...")."""
    kos = [ko for _, ko in every("welcome")]
    assert any(ko.startswith("어서 오세요. ") for ko in kos) and any(ko.startswith("안녕하세요. ") for ko in kos)
    assert any(ko.startswith("안녕히 가세요. ") for _, ko in every("bye"))
    assert not any("손님" in ko for _, ko in every("welcome") + every("bye") + every("room"))


def test_no_repeat_and_no_opener_back_to_back():
    rng = random.Random(1)
    for kind in ("welcome", "wave", "bye", "group_2"):
        said = [g.pick(kind, rng=rng) for _ in range(300)]
        assert all(said[i] not in said[max(0, i - g.RECENT):i] for i in range(len(said))), kind
        # two openers only now (owner, 2026-12-17: 어서 오세요 / 안녕하세요): the same may come twice running
        assert len(set(said)) >= 200, kind          # repeats only 100 lines apart or more (the room banks are smaller since b7a3eb2)


def test_full_four_part_welcomes_are_said_often():
    """The thanks part ("와 주셔서 감사합니다") is in a good share of what is said, not only in the bank."""
    rng = random.Random(2)
    said = [g.pick("welcome", rng=rng)[1] for _ in range(400)]
    four = sum(len(g.sentences(ko)) == 4 for ko in said)
    assert four >= 80, four


def test_rules_catch_bad_lines():
    """The lines the Korean review (2026-12-17) found odd are kept out."""
    for ko in ("손님, 반갑습니다. 이렇게 뵙게 되어 기쁩니다. 저는 쿳션의 안내 로봇 루미입니다. 도와드릴 일이 있으십니까?",
               "손님, 안녕히 돌아가십시오. 와 주셔서 감사합니다. 돌아가시는 길 편안하시길 바랍니다.",
               "손님, 안녕히 가십시오. 만나 뵙게 되어 반가웠습니다. 다음에 또 뵙겠습니다."):
        assert g.problems(ko), ko
    every_line = [ko for k in WELCOMES + tuple(GROUPS) + tuple(BYES) for _, ko in every(k) + every(k, False)]
    for odd in ("루미이며", "제 이름은 루미이고", "쿳션 로봇", "이곳 안내", "수고", "찾으시는 분", "되십시오", "되시길",
                "푹 쉬", "두 분, 모두", "어떻게 도와드리면"):
        assert not any(odd in ko for ko in every_line), odd
    assert not any("대화할 수" in ko for k in WELCOMES for _, ko in every(k, False))   # talk off promises nothing
    for ko in ("안녕하세요! 저는 루미입니다. 도와드릴 일이 있으신가요?", "손님, 반갑습니다. 만나 뵙게 되어 반갑습니다.",
               "어서 오십시오, 고객님. 저는 안내 로봇 루미입니다.", "손님, 찾아 주셔서 감사합니다. 저는 안내 로봇 루미입니다.",
               "손님, 무엇을 도와드릴까요? 저는 안내 로봇 루미입니다. 궁금하신 점이 있으십니까?"):
        assert g.problems(ko), ko


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("greetings: ok")

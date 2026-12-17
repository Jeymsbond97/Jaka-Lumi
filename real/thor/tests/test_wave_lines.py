"""Self-check of what Lumi says while it greets (tasks/wave_lines.py): pairs, the polite formal Korean register (합쇼체),
no time of day, no repeat of the last RECENT room lines (the door's own lines: tests/test_door_lines.py, the connected
greeting rules: tests/test_greeting_flow.py): python tests/test_wave_lines.py"""
import random
import re
import time

from tasks import wave_lines as w
from tasks import greetings as _greetings  # noqa: E402

_greetings.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)

BANKS = ("INTRO", "GREET", "LONG", "ROOM", "ROOM_QUIET", "BYE", "ASKED", "STOPPED", "GENTLE", "GENTLE_EVENT")
POLITE_END = re.compile(r"(?:니다|니까|시오|님|여러분)$")   # 합쇼체 only (owner, 2026-12-11), or an address
CASUAL_END = re.compile(r"(?:야|해|어|아|지|냐|니|자|라|다)$")   # 반말 and the plain 해라체 ("좋다", "했어", "가자")


def sentences(ko):
    """The sentences of a Korean line without their punctuation and quotes ('루미야' inside a sentence stays)."""
    return [t.strip(" '\"~,") for t in re.split(r"[.!?]+", ko) if t.strip(" '\"~,")]


def test_pairs():
    for name in BANKS:
        bank = getattr(w, name)
        assert bank and all(len(p) == 2 and all(p) for p in bank), name
        assert all(re.search(r"[가-힣]", ko) and not re.search(r"[가-힣]", en) for en, ko in bank), name


def test_room_bank():
    """In-room people get a hello, the introduction, an offer to help: never the door's welcome."""
    assert len(w.ROOM) >= 20 and len(set(w.ROOM)) == len(w.ROOM)
    assert not any(re.search(r"어서 오|환영|오신 것", ko) or re.search(r"\bwelcome\b", en, re.I) for en, ko in w.ROOM)


def test_formal_register():
    for name in BANKS:
        for en, ko in getattr(w, name):
            assert "당신" not in ko and "너는" not in ko and "니가" not in ko, ko
            for s in sentences(__import__("tasks.greetings").greetings.OPENER.sub("", ko)):
                assert POLITE_END.search(s) and not (CASUAL_END.search(s) and not s.endswith("니다")), (name, ko, s)


DAY_WORDS = re.compile(r"아침|오전|점심|오후|저녁|밤|morning|afternoon|evening|night|tonight", re.I)
UNTIMED = ("INTRO", "GREET", "LONG", "ROOM", "ROOM_QUIET", "BYE", "ASKED", "STOPPED")


def test_untimed_lines_name_no_time_of_day():
    """A part of the day is said only by the clock (door_lines.TIMED): "this evening" was heard at 10:40 (owner,
    2026-12-11)."""
    for name in UNTIMED:
        for en, ko in getattr(w, name):
            assert not DAY_WORDS.search(en) and not DAY_WORDS.search(ko), (name, en, ko)


def test_no_repeat():
    rng = random.Random(1)
    for talk in (True, False):
        room = [w.room_line(rng, talk) for _ in range(200)]
        assert all(room[i] not in room[max(0, i - w.RECENT):i] for i in range(len(room)))
        assert len(set(room)) > (100 if talk else 20)                        # the bank is really used


def test_no_odd_lines():
    """Owner review, 2026-12-11: no "아직 계셨군요", no weight or body jokes, nobody watching; the other jokes stay.
    The room offer asks to be called; the WAVE button's hello presumes no first visit. The guest is 손님, never 고객님."""
    from tasks import hello_lines
    every = [l for n in dir(w) if n.isupper() and isinstance(getattr(w, n), list) for l in getattr(w, n)]
    for _, ko in every + hello_lines.HELLO:
        assert not any(x in ko for x in ("아직 계셨군요", "살이 빠진다면", "손님 팔이 더", "누가 저희를 보고",
                                         "첫걸음", "첫 방문", "고객님")), ko   # 손님 only (owner, 2026-12-11)
    assert len(w.LONG) >= 20
    assert any(ko.endswith("도움이 필요하시면 언제든 말씀해 주십시오.") for _, ko in w.ROOM)


def test_gentle_lines():
    """Someone who goes on waving (owner, 2026-12-17): a few hundred gentle, polite lines, everyday and 입주식; warm,
    no jokes, no questions, no 손님, 합쇼체, the greeting rules; never the same line twice in a row; with talk off none
    that offers or asks."""
    assert len(w.GENTLE) >= 250 and len(w.GENTLE_EVENT) >= 250, (len(w.GENTLE), len(w.GENTLE_EVENT))
    assert not set(w.GENTLE) & set(w.LONG) and not set(w.GENTLE_EVENT) & set(w.LONG)   # never the jokes
    for en, ko in w.GENTLE + w.GENTLE_EVENT:
        assert "?" not in ko + en and "손님" not in ko and not _greetings.problems(ko), ko
        assert all(POLITE_END.search(s) for s in sentences(ko)), ko
    assert not any("입주식" in ko or "새 사무실" in ko for _, ko in w.GENTLE)        # the event only in its bank
    rng = random.Random(1)
    for event in (False, True):
        _greetings.EVENT_FORCE = event
        got = [w.gentle_line(rng) for _ in range(300)]
        assert all(a != b for a, b in zip(got, got[1:])) and set(got) <= set(w.GENTLE)   # wavers are in the room: everyday words (owner, 2026-12-17)
        quiet = [w.gentle_line(rng, talk=False)[1] for _ in range(100)]
        assert not any(w.door_lines.promises(k) for k in quiet), quiet
    _greetings.EVENT_FORCE = False


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("wave lines: all checks passed")


def test_company_name_spelling():
    """The company is 쿳션 in Korean (owner, 2026-12-11), never 컷션 or 커션, in every greeting bank."""
    from tasks import bye_lines, hello_lines
    banks = [getattr(w, n) for n in dir(w) if n.isupper() and isinstance(getattr(w, n), list)]
    banks += [bye_lines.BYE, hello_lines.HELLO]
    for bank in banks:
        for pair in bank:
            for text in pair:
                assert "컷션" not in text and "커션" not in text, text

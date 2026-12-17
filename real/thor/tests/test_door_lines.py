"""The door's lines (tasks/door_lines.py): bank sizes, no duplicates, every line complete, formal and polite, a twin in
English, to 손님 only, a single welcome of about 9 s, one shared line for a group by its number, no address or number
when the count is unsure, the staff's own lines, no time of day but by the KST clock, none of the last 20 again.

    PYTHONPATH=$PWD .venv/bin/python tests/test_door_lines.py      (or with pytest)"""
import calendar
import random
import re

from tasks import door_lines as dl
from tasks import greetings as _greetings  # noqa: E402

_greetings.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)

POLITE_END = re.compile(r"(니다|니까|시오)(, [^,.?!]+)?[.?!]$")   # the sentence's own 합쇼체 (one register)
CASUAL = ("당신", "너는", "너의", "해라", "하자", "했어", "할게", "이야.", "거야", "인데.", "고마워", "미안해", "안녕.",
          "반가워", "잘 가")                                                                     # ending, or a
SENTENCE = re.compile(r"[^.?!]+[.?!]")                                                            # vocative after it
BANKS = {"single welcome": dl.SINGLE_WELCOME, "quiet welcome": dl.SINGLE_WELCOME_QUIET,
         "neutral welcome": dl.NEUTRAL_WELCOME, "single goodbye": dl.SINGLE_BYE,
         "neutral short": dl.NEUTRAL_SHORT, "neutral goodbye": dl.NEUTRAL_BYE,
         **{f"group welcome {n}": v for n, v in dl.GROUP_WELCOME.items()},
         **{f"group goodbye {n}": v for n, v in dl.GROUP_BYE.items()},
         **{f"staff {k}": v for k, v in dl.STAFF_LINES.items()},
         **{f"{k} welcome": v for k, v in dl.TIMED_WELCOME.items()}}
PER_PERSON = ("함께 오신", "뒤에 오신", "함께 가시는", "뒤이어 가시는", "이쪽 손님")


def sentences(text):
    parts = SENTENCE.findall(text)
    assert "".join(parts).replace(" ", "") == text.replace(" ", ""), f"a piece without an ending: {text!r}"
    return [p.strip() for p in parts]


def kst(hour, minute=0):
    return calendar.timegm((2026, 12, 11, hour - 9, minute, 0))   # that time KST (UTC + 9), whatever the Thor's zone


def test_sizes():
    """Hundreds of single welcomes (with and without talk) and goodbyes; each group size and the count-neutral
    welcome varied; at least 20 lines for each staff case (owner, 2026-12-11)."""
    assert len(dl.SINGLE_WELCOME) >= 300 and len(dl.SINGLE_WELCOME_QUIET) >= 300, len(dl.SINGLE_WELCOME)
    assert len(dl.SINGLE_WELCOME) >= 2500 and len(dl.SINGLE_BYE) >= 1200 and len(dl.NEUTRAL_WELCOME) >= 100
    assert all(len(v) >= 800 for v in dl.GROUP_WELCOME.values()) and all(len(v) >= 150 for v in dl.GROUP_BYE.values())
    assert all(len(v) >= 20 for v in dl.STAFF_LINES.values()), {k: len(v) for k, v in dl.STAFF_LINES.items()}
    assert all(len(v) >= 8 for v in dl.TIMED_WELCOME.values())


def test_no_duplicates():
    for name, bank in BANKS.items():
        for lang in (0, 1):
            texts = [line[lang] for line in bank]
            assert len(set(texts)) == len(texts), (name, lang, [t for t in texts if texts.count(t) > 1][:2])


def test_complete_polite_and_twinned():
    for name, bank in BANKS.items():
        for en, ko in bank:
            assert en and ko, (name, en, ko)                         # an English twin for each
            for s in sentences(__import__("tasks.greetings").greetings.OPENER.sub("", ko)):   # after the 해요체 greeting
                assert POLITE_END.search(s), (name, s)
            assert not any(c in ko for c in CASUAL), (name, ko)      # no 반말, no 당신
            assert "컷션" not in ko and "커션" not in ko, ko         # the company is 쿳션
            assert "고객님" not in ko, ko                            # 손님 only (owner, 2026-12-11)
            for s in sentences(en):
                assert s[0].isupper() or s[0] == "'", (name, s)
            assert not re.search(r"[가-힣]", en), en


def test_single_welcome_about_9_s():
    """A greeting to 손님, a welcome or thanks, what Lumi is, an offer that follows (a call or a short question): about
    8-10 s by the voice's measured rate (owner, 2026-12-11 and 12-15, tasks/greetings.py). With talk off nothing that
    promises help or asks anything."""
    for en, ko in dl.SINGLE_WELCOME + [l for v in dl.TIMED_WELCOME.values() for l in v]:
        assert "손님" not in ko and "루미" in ko and "Lumi" in en, ko
        assert 7.0 <= dl.speech_s(ko) <= 11.0, ko
        assert dl.asks(ko), ko
    for en, ko in dl.SINGLE_WELCOME_QUIET:
        assert "손님" not in ko and "루미" in ko and not dl.promises(ko), ko
    rng = random.Random(4)
    for _ in range(100):
        assert not dl.promises(dl.welcome(1, talk=False, rng=rng)[1])
        assert not dl.promises(dl.welcome(3, talk=False, rng=rng)[1])


def test_group_one_line_by_number():
    """ONE shared line: "두 분" / "세 분" / "여러분" by n, one help sentence at most, nobody addressed alone."""
    for n, word in ((2, "두 분"), (3, "세 분"), (4, "여러분")):
        for en, ko in dl.GROUP_WELCOME[n] + dl.GROUP_BYE[n]:
            assert word in ko and not any(w in ko for w in PER_PERSON) and "손님" not in ko, ko
            assert len(sentences(ko)) <= 4 and sum(dl.asks(s) for s in sentences(ko)) <= 1, ko
    rng = random.Random(5)
    assert "두 분" in dl.welcome(2, rng=rng)[1] and "세 분" in dl.welcome(3, rng=rng)[1]
    assert "여러분" in dl.welcome(6, rng=rng)[1] and "여러분" in dl.goodbye(5, rng=rng)[1]


def test_unsure_count_names_nobody():
    """Two cameras within 3 s: no address, no number (owner review). One more just after a welcome hears a whole
    line of their own (owner, 2026-12-17: no fragments), tests/test_door_live.py."""
    rng = random.Random(6)
    for _ in range(100):
        for en, ko in (dl.welcome(2, sure=False, rng=rng), dl.goodbye(2, sure=False, rng=rng)):
            assert not re.search(r"(^|, |\. )손님|손님,|두 분|세 분|여러분", ko), ko


def test_staff():
    """The staff never hear the introduction, 방문, 처음 뵙겠습니다 or 와 주셔서 감사합니다; 수고 많으셨습니다 only
    from 17:30 KST."""
    for case, bank in dl.STAFF_LINES.items():
        for en, ko in bank:
            assert not any(w in ko for w in dl.STAFF_NEVER), (case, ko)
    assert all("다녀오" in ko or "돌아오" in ko for _, ko in dl.STAFF_LINES["back"])
    assert all("다녀오" in ko for _, ko in dl.STAFF_LINES["out"])
    assert all("수고" in ko or "고생" in ko or "애쓰" in ko for _, ko in dl.STAFF_LINES["done"])
    assert dl.staff_case("in", True) == "back" and dl.staff_case("in", False) == "hello"
    assert dl.staff_case("out", False, kst(17, 29)) == "out" and dl.staff_case("out", False, kst(17, 30)) == "done"


def test_time_of_day_only_by_the_clock():
    for name, bank in BANKS.items():
        if name.endswith(" welcome") and name.split()[0] in dl.TIMED or name == "staff done":
            continue
        for en, ko in bank:
            assert not any(w in ko or w in en.lower() for w in dl.TIME_WORDS), (name, ko, en)
    times = {"early": (8, 0), "morning": (9, 30), "lunch": (12, 0), "afternoon": (15, 0), "evening": (18, 30),
             "late": (20, 0)}
    morning = ("오후", "저녁", "점심", "afternoon", "evening")
    other = {"early": morning, "morning": morning + ("일찍", "early"), "lunch": ("아침", "저녁", "morning", "evening"),
             "afternoon": ("아침", "저녁", "morning", "evening"),
             "evening": ("아침", "오후", "점심", "늦은", "morning", "afternoon", "late"),
             "late": ("아침", "오후", "점심", "morning", "afternoon")}
    for part, (hour, minute) in times.items():
        now = kst(hour, minute)
        assert dl.period(now) == part, (part, dl.period(now))
        rng = random.Random(1)
        for _ in range(200):
            for talk in (True, False):
                en, ko = dl.single_welcome(now, rng, talk)
                assert not any(w in ko or w in en.lower() for w in other[part]), (part, ko)


def test_no_odd_lines():
    """Owner review, 2026-12-11: no presumptions ("먼 길", "처음 뵙겠습니다"), no past tense of Lumi itself, no
    "영광" or "함께해서 즐거웠습니다" to someone who only passed by, no guiding promise without a facility sheet, no
    per-person address, no lunch or afternoon small talk questions."""
    odd = ("먼 길", "처음 뵙겠습니다", "루미였습니다", "영광이었습니다", "함께해서 즐거웠습니다", "길 안내", "장소",
           "점심 식사는", "즐거운 오후") + PER_PERSON
    every = [l for bank in BANKS.values() for l in bank] + [l for v in dl.TIMED.values() for l in v]
    for en, ko in every:
        assert not any(w in ko for w in odd), ko
    assert any("아침 일찍" in ko for _, ko in dl.TIMED["early"]) and \
        not any("아침 일찍" in ko for k, v in dl.TIMED.items() if k != "early" for _, ko in v)
    assert any("늦은 저녁" in ko for _, ko in dl.TIMED["late"]) and \
        not any("늦은 저녁" in ko for k, v in dl.TIMED.items() if k != "late" for _, ko in v)


def test_no_word_twice_in_a_line():
    """No REPEAT_ONCE word in two parts of a line ("반갑습니다 ... 반갑습니다")."""
    for name, bank in dl._COMBOS.items():
        for line, parts in bank:
            for w in dl.REPEAT_ONCE + (dl.SAY_ONCE if not name.startswith(("single", "neutral", "timed")) else ()):
                assert sum(w in p[1] for p in parts) <= 1, (name, line[1])


def test_no_repeat_within_20():
    rng = random.Random(3)
    said = []
    for i in range(400):
        said.append(dl.welcome(1 + i % 3, rng=rng))
        said.append(dl.goodbye(1 + i % 2, rng=rng))
    for i, line in enumerate(said):
        assert line not in said[max(0, i - 20):i], (i, line)
    rng, said = random.Random(8), []
    for i in range(100):
        said.append(dl.staff_line("back", rng))
    assert all(said[i] not in said[max(0, i - 20):i] for i in range(len(said)))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("door lines: ok", {k: len(v) for k, v in BANKS.items()})

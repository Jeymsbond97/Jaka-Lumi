"""The door's lines (tasks/door_lines.py): bank sizes, no duplicates, every line complete, formal and polite, a twin in
English, no time of day but by the KST clock, none of the last 20 again, and a group spoken to as a host would.

    PYTHONPATH=$PWD .venv/bin/python tests/test_door_lines.py      (or with pytest)"""
import calendar
import random
import re

from tasks import door_lines as dl

POLITE_END = re.compile(r"(니다|니까|시오|세요|까요|어요|에요|해요|네요)(, [^,.?!]+)?[.?!]$")   # the sentence's own
CASUAL = ("당신", "너는", "너의", "해라", "하자", "했어", "할게", "이야.", "거야", "인데.", "고마워", "미안해", "안녕.",
          "반가워", "잘 가")                                                                     # ending, or a
SENTENCE = re.compile(r"[^.?!]+[.?!]")                                                            # vocative after it
BANKS = {"single welcome": dl.SINGLE_WELCOME, "short welcome": dl.SHORT_WELCOME, "group welcome": dl.GROUP_WELCOME,
         "single goodbye": dl.SINGLE_BYE, "short goodbye": dl.SHORT_BYE, "group goodbye": dl.GROUP_BYE,
         **{f"{k} welcome": v for k, v in dl.TIMED_WELCOME.items()}}


def sentences(text):
    parts = SENTENCE.findall(text)
    assert "".join(parts).replace(" ", "") == text.replace(" ", ""), f"a piece without an ending: {text!r}"
    return [p.strip() for p in parts]


def test_sizes():
    """Owner, 2026-12-11: hundreds of single welcomes and goodbyes, 60 short welcomes, 100 group intros and goodbyes."""
    assert len(dl.SINGLE_WELCOME) >= 300 and len(dl.SINGLE_BYE) >= 200, (len(dl.SINGLE_WELCOME), len(dl.SINGLE_BYE))
    assert len(dl.SHORT_WELCOME) >= 60 and len(dl.SHORT_BYE) >= 60
    assert len(dl.GROUP_WELCOME) >= 100 and len(dl.GROUP_BYE) >= 100
    assert all(len(v) >= 100 for v in dl.TIMED_WELCOME.values())


def test_no_duplicates():
    for name, bank in BANKS.items():
        for lang in (0, 1):
            texts = [line[lang] for line in bank]
            assert len(set(texts)) == len(texts), (name, lang)


def test_complete_polite_and_twinned():
    for name, bank in BANKS.items():
        for en, ko in bank:
            assert en and ko, (name, en, ko)                         # an English twin for each
            for s in sentences(ko):                                  # every sentence finished, formal or polite
                assert POLITE_END.search(s), (name, s)
            assert not any(c in ko for c in CASUAL), (name, ko)      # no 반말, no 당신
            assert "컷션" not in ko and "커션" not in ko, ko         # the company is 쿳션
            for s in sentences(en):
                assert s[0].isupper(), (name, s)
            assert not re.search(r"[가-힣]", en), en


def test_welcome_says_it_all():
    """A welcome: 손님 or 고객님, a greeting, Lumi introducing itself, an offer to help; a group's shared part to 여러분."""
    for en, ko in dl.SINGLE_WELCOME + [l for v in dl.TIMED_WELCOME.values() for l in v]:
        assert ("손님" in ko or "고객님" in ko) and "루미" in ko and "Lumi" in en, ko
        assert any(w in ko for w in ("말씀해 주", "불러 주", "물어봐 주", "도와드릴까요", "안내해 드리")), ko
    for en, ko in dl.GROUP_WELCOME:
        assert "여러분" in ko and "루미" in ko, ko
    for en, ko in dl.GROUP_BYE:
        assert "여러분" in ko, ko
    for en, ko in dl.SINGLE_BYE:
        assert "손님" in ko or "고객님" in ko, ko


def test_time_of_day_only_by_the_clock():
    for name in ("single welcome", "short welcome", "group welcome", "single goodbye", "short goodbye",
                 "group goodbye"):
        for en, ko in BANKS[name]:
            assert not any(w in ko or w in en.lower() for w in dl.TIME_WORDS), (name, ko, en)
    hours = {"early": (8, 0), "morning": (9, 30), "lunch": (12, 0), "afternoon": (15, 0), "evening": (18, 30),
             "late": (20, 0)}
    morning = ("오후", "저녁", "점심", "afternoon", "evening")
    other = {"early": morning, "morning": morning + ("일찍", "early"), "lunch": ("아침", "저녁", "morning", "evening"),
             "afternoon": ("아침", "저녁", "morning", "evening"),
             "evening": ("아침", "오후", "점심", "늦은", "morning", "afternoon", "late"),
             "late": ("아침", "오후", "점심", "morning", "afternoon")}
    for part, (hour, minute) in hours.items():
        now = calendar.timegm((2026, 12, 11, hour - 9, minute, 0))   # that time KST (UTC + 9), whatever the Thor's zone
        assert dl.period(now) == part, (part, dl.period(now))
        rng = random.Random(1)
        for _ in range(200):
            en, ko = dl.single_welcome(now, rng)
            assert not any(w in ko or w in en.lower() for w in other[part]), (part, ko)


def test_no_odd_lines():
    """Owner review, 2026-12-11: no presumptions ("먼 길", "처음 뵙겠습니다"), no past tense of Lumi itself, no
    "영광" or "함께해서 즐거웠습니다" to someone who only passed by, no guiding promise without a facility sheet, no
    "이쪽 손님", no lunch or afternoon small talk questions."""
    odd = ("먼 길", "처음 뵙겠습니다", "루미였습니다", "영광이었습니다", "함께해서 즐거웠습니다", "길 안내", "장소",
           "이쪽 손님", "점심 식사는", "즐거운 오후")
    every = [l for bank in BANKS.values() for l in bank] + [l for v in dl.TIMED.values() for l in v]
    for en, ko in every:
        assert not any(w in ko for w in odd), ko
    assert any("아침 일찍" in ko for _, ko in dl.TIMED["early"]) and \
        not any("아침 일찍" in ko for k, v in dl.TIMED.items() if k != "early" for _, ko in v)
    assert any("늦은 저녁" in ko for _, ko in dl.TIMED["late"]) and \
        not any("늦은 저녁" in ko for k, v in dl.TIMED.items() if k != "late" for _, ko in v)


def test_no_repeat_within_20():
    rng = random.Random(3)
    said = []
    for i in range(400):
        said.append(dl.welcome(1 + i % 3, more=i % 5 == 4, rng=rng))
        said.append(dl.goodbye(1 + i % 2, rng=rng))
    for i, line in enumerate(said):
        assert line not in said[max(0, i - 20):i], (i, line)


def test_nothing_twice_in_one_go():
    """Owner review, 2026-12-11: no SAY_ONCE word in two parts of what is said at once (the short welcomes and the
    shared part together), never the same address twice ("함께 오신 손님 ... 함께 오신 손님")."""
    rng = random.Random(7)
    shorts = {l[1] for l in dl.SHORT_WELCOME + dl.SHORT_BYE}
    for i in range(600):
        n, more = 2 + i % 4, i % 3 == 2
        en, ko = (dl.welcome if i % 2 else dl.goodbye)(n, more=more, rng=rng)
        said = sentences(ko)
        parts = [p for p in said if p in shorts]
        assert parts == said[:len(parts)] and len(parts) >= 1, ko
        parts.append(" ".join(said[len(parts):]))                # the shared part (empty for `more`)
        to = [dl._address(p) for p in parts[:-1]]
        assert len(to) == len(set(to)), ko
        for w in dl.SAY_ONCE:
            assert sum(w in p for p in parts) <= 1, (w, ko)


def test_group_like_a_host():
    rng = random.Random(5)
    en, ko = dl.welcome(1, rng=rng)
    assert ko.count("루미") == 1 and "여러분" not in ko                      # one guest: the whole welcome
    en, ko = dl.welcome(3, rng=rng)                                          # three: three short welcomes, then the
    assert ko.count("루미") == 1 and "여러분" in ko and len(sentences(ko)) >= 5, ko   # shared part once
    assert any(ko.startswith(s[1]) for s in dl.SHORT_FIRST), ko
    en, ko = dl.welcome(5, rng=rng)
    shorts = {l[1] for l in dl.SHORT_WELCOME}
    assert sum(s in shorts for s in sentences(ko)) == dl.SHORTS_MAX, ko     # a crowd: not a list of five
    en, ko = dl.welcome(2, more=True, rng=rng)                               # two more of the group: short ones only
    assert "루미" not in ko and all(s in [l[1] for l in dl.SHORT_NEXT] for s in sentences(ko)), ko
    en, ko = dl.goodbye(1, rng=rng)
    assert "여러분" not in ko
    en, ko = dl.goodbye(2, rng=rng)
    assert "여러분" in ko and any(ko.startswith(s[1]) for s in dl.SHORT_BYE_FIRST), ko
    en, ko = dl.goodbye(1, more=True, rng=rng)
    assert ko in [l[1] for l in dl.SHORT_BYE_NEXT], ko


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("door lines: ok", {k: len(v) for k, v in BANKS.items()})

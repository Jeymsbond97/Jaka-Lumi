"""Self-check of what Lumi says while it greets (tasks/wave_lines.py): the door bank's size and variety, no duplicates,
the polite formal Korean register, the clock's time-of-day lines and no repeat of the last DOOR_RECENT lines:
python tests/test_wave_lines.py"""
import random
import re
import time

from tasks import wave_lines as w

BANKS = ("INTRO", "GREET", "LONG", "DOOR", "ROOM", "BYE", "ASKED", "STOPPED")
POLITE_END = re.compile(r"(?:니다|요|니까|시오|님|여러분)$")   # 합쇼체 / 해요체, or a polite address (손님)
CASUAL_END = re.compile(r"(?:야|해|어|아|지|냐|니|자|라|다)$")   # 반말 and the plain 해라체 ("좋다", "했어", "가자")


def sentences(ko):
    """The sentences of a Korean line without their punctuation and quotes ('루미야' inside a sentence stays)."""
    return [t.strip(" '\"~,") for t in re.split(r"[.!?]+", ko) if t.strip(" '\"~,")]


def test_pairs():
    for name in BANKS:
        bank = getattr(w, name)
        assert bank and all(len(p) == 2 and all(p) for p in bank), name
        assert all(re.search(r"[가-힣]", ko) and not re.search(r"[가-힣]", en) for en, ko in bank), name


def test_door_bank():
    assert len(w.DOOR) >= 150, len(w.DOOR)
    assert len(set(w.DOOR)) == len(w.DOOR)                                  # no pair twice
    assert len({ko for _, ko in w.DOOR}) == len(w.DOOR)                      # no Korean line twice
    assert len({en for en, _ in w.DOOR}) == len(w.DOOR)                      # no English line twice
    for kind in (w.DOOR_WELCOME, w.DOOR_INTRO, w.DOOR_HELP, w.DOOR_MORNING, w.DOOR_LUNCH, w.DOOR_AFTERNOON,
                 w.DOOR_EVENING):
        assert len(kind) >= 5
    assert all("루미" in ko for _, ko in w.DOOR_INTRO)                        # the introduction names Lumi
    assert ("Hello, welcome! I'm Lumi, the assistant robot. How may I help you?",
            "안녕하십니까, 손님. 어서 오십시오. 저는 어시스턴트 로봇 루미입니다. 무엇을 도와드릴까요?") in w.DOOR_HELP   # the owner's
    assert ("Welcome, dear guest! Welcome to Cutshion.", "어서 오세요, 손님! 쿳션에 오신 것을 환영합니다.") in w.DOOR_WELCOME


BARE = re.compile(r"^(?:어서 (?:오세요|오십시오|들어오세요|들어오십시오)|안녕하세요|안녕하십니까|환영합니다|반갑습니다|좋은 아침입니다)$")


def test_door_lines_address_the_guest():
    """Never a bare "어서 오세요": every door line addresses the guest (손님) and says more, a welcome to the
    place, the introduction, an offer to help or a time-of-day wish (owner, 2026-12-11)."""
    for _, ko in w.DOOR:
        assert re.search(r"손님|고객님", ko), ko
        more = [s for s in sentences(ko) if not BARE.match(re.sub(r",? ?(?:손님|고객님)$|^(?:손님|고객님),? ?", "", s))]
        assert more and len(ko) > len("어서 오세요, 손님!") + 4, ko


def test_room_bank():
    """In-room people get a hello, the introduction, an offer to help: never the door's welcome."""
    assert len(w.ROOM) >= 20 and len(set(w.ROOM)) == len(w.ROOM)
    assert not set(w.ROOM) & set(w.DOOR) and not {ko for _, ko in w.ROOM} & {ko for _, ko in w.DOOR}
    assert not any(re.search(r"어서 오|환영|오신 것|welcome", ko + en, re.I) for en, ko in w.ROOM)


def test_formal_register():
    for name in BANKS:
        for en, ko in getattr(w, name):
            assert "당신" not in ko and "너는" not in ko and "니가" not in ko, ko
            for s in sentences(ko):
                assert POLITE_END.search(s) and not (CASUAL_END.search(s) and not s.endswith("니다")), (name, ko, s)


def test_time_of_day():
    def at(hour):
        return time.mktime((2026, 12, 11, hour, 30, 0, 0, 0, -1))
    for hour, kind in ((6, w.DOOR_MORNING), (11, w.DOOR_MORNING), (12, w.DOOR_LUNCH), (15, w.DOOR_AFTERNOON),
                       (19, w.DOOR_EVENING), (2, w.DOOR_EVENING)):
        assert w.door_time(hour) is kind, hour
        rng = random.Random(hour)
        timed = set()
        for _ in range(300):
            line = w.door_line(at(hour), rng)
            if line in w.DOOR_TIMED:
                timed.add(line)
        assert timed and timed <= set(kind), (hour, timed - set(kind))       # never a morning line at night


DAY_WORDS = re.compile(r"아침|오전|점심|오후|저녁|밤|morning|afternoon|evening|night|tonight", re.I)
UNTIMED = ("INTRO", "GREET", "LONG", "DOOR_WELCOME", "DOOR_INTRO", "DOOR_HELP", "ROOM", "BYE", "ASKED", "STOPPED")


def test_untimed_lines_name_no_time_of_day():
    """A part of the day is said only by the clock (the DOOR_* time banks): "this evening" was heard at 10:40 (owner,
    2026-12-11)."""
    for name in UNTIMED:
        for en, ko in getattr(w, name):
            assert not DAY_WORDS.search(en) and not DAY_WORDS.search(ko), (name, en, ko)
    assert set(w.DOOR) == set(w.DOOR_WELCOME) | set(w.DOOR_INTRO) | set(w.DOOR_HELP) | set(w.DOOR_TIMED)


def test_morning_never_evening():
    t = time.mktime((2026, 12, 11, 10, 40, 0, 0, 0, -1))
    rng = random.Random(7)
    other = set(w.DOOR_TIMED) - set(w.DOOR_MORNING)
    for _ in range(2000):                                       # the time lines used up: still never another part
        assert w.door_line(t, rng) not in other


PART_HOURS = ((re.compile(r"morning|아침|오전", re.I), range(5, 12)),
              (re.compile(r"lunch|점심", re.I), range(11, 14)),
              (re.compile(r"afternoon|오후", re.I), range(12, 18)),
              (re.compile(r"evening|night|tonight|저녁|밤", re.I), [*range(17, 24), *range(0, 5)]))


def test_every_hour_the_right_part_of_the_day():
    """Every hour 0-23: no line picked names a part of the day other than the clock's ("Good afternoon!" was heard at
    10:50, owner 2026-12-11), in English or in Korean."""
    for hour in range(24):
        t = time.mktime((2026, 12, 11, hour, 20, 0, 0, 0, -1))
        rng = random.Random(hour)
        for _ in range(400):
            for text in w.door_line(t, rng):
                for words, hours in PART_HOURS:
                    assert not words.search(text) or hour in hours, (hour, text)
        for bank in ("ROOM", "INTRO", "GREET", "LONG", "BYE", "ASKED"):   # the untimed picks of wave_greet
            for pair in getattr(w, bank):
                assert not any(words.search(x) for x in pair for words, _ in PART_HOURS), (bank, pair)


def test_no_repeat():
    rng = random.Random(1)
    said = [w.door_line(rng=rng) for _ in range(500)]
    for i in range(len(said)):
        assert said[i] not in said[max(0, i - w.DOOR_RECENT):i], i
    assert len(set(said)) > 100                                              # the bank is really used
    kinds = {"intro": 0, "help": 0, "welcome": 0}
    for line in said:
        for k, bank in (("intro", w.DOOR_INTRO), ("help", w.DOOR_HELP), ("welcome", w.DOOR_WELCOME)):
            kinds[k] += line in bank
    assert kinds["welcome"] > kinds["intro"] > 0 and kinds["help"] > 0, kinds   # mostly a welcome, sometimes more
    room = [w.room_line(rng) for _ in range(100)]
    assert all(room[i] not in room[max(0, i - w.DOOR_RECENT // 2):i] for i in range(len(room)))


def test_no_odd_lines():
    """Owner review, 2026-12-11: no "아직 계셨군요", no weight or body jokes, nobody watching; the other jokes stay.
    The room offer asks to be called; the WAVE button's hello presumes no first visit. The guest is 손님, never 고객님."""
    from tasks import hello_lines
    every = [l for n in dir(w) if n.isupper() and isinstance(getattr(w, n), list) for l in getattr(w, n)]
    for _, ko in every + hello_lines.HELLO:
        assert not any(x in ko for x in ("아직 계셨군요", "살이 빠진다면", "손님 팔이 더", "누가 저희를 보고",
                                         "첫걸음", "첫 방문", "고객님")), ko   # 손님 only (owner, 2026-12-11)
    assert len(w.LONG) >= 20
    assert any(ko.endswith("제가 도와드릴 일이 있으면 불러 주십시오.") for _, ko in w.ROOM)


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

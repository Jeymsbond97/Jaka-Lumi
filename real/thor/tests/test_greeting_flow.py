"""Every greeting is ONE connected utterance (owner, 2026-12-11 evening: "안녕하세요! 루미입니다. 반갑습니다." sounded
like fragments glued together): about 300 lines sampled from each bank (door, room, wave, staff, WAVE and goodbye
buttons) are checked for the rules of tasks/door_lines.greeting:

- no bare "루미입니다." / "저는 루미입니다.": the intro always says what Lumi is
- no free-floating sentence ("손 인사를 참 좋아합니다", "덕분에 기분이 좋아졌습니다", "반갑습니다" after the intro)
- an offer only after the intro, in the banks built from parts (door single, room, first wave, WAVE button)
- one register, 합쇼체: no 해요체 ending ("-요") anywhere
- one greeting word at most ("안녕하십니까", "어서 오십시오", "반갑습니다", "좋은 아침입니다", "안녕히 가")

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_greeting_flow.py
    PYTHONPATH=$PWD .venv/bin/python tests/test_greeting_flow.py      # also prints 40 lines of each bank to read"""
import random
import re

from tasks import bye_lines, door_lines as dl, hello_lines, wave_lines as wl
from tasks import greetings as _greetings  # noqa: E402

_greetings.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)

SAMPLES = 300
BANKS = {
    "door single": dl.SINGLE_WELCOME, "door single quiet": dl.SINGLE_WELCOME_QUIET,
    **{f"door timed {k}": v for k, v in dl.TIMED_WELCOME.items()},
    "door count unsure": dl.NEUTRAL_WELCOME, "door one more": dl.NEUTRAL_SHORT,
    **{f"door group {n}": v for n, v in dl.GROUP_WELCOME.items()},
    "door goodbye": dl.SINGLE_BYE, "door goodbye unsure": dl.NEUTRAL_BYE,
    **{f"door group goodbye {n}": v for n, v in dl.GROUP_BYE.items()},
    **{f"staff {k}": v for k, v in dl.STAFF_LINES.items()},
    "room": wl.ROOM, "room quiet": wl.ROOM_QUIET, "wave first": wl.INTRO, "wave again": wl.GREET,
    "wave long": wl.LONG, "wave goodbye heard": wl.BYE, "WAVE button": wl.ASKED,
    "WAVE button hello": hello_lines.HELLO, "goodbye button": bye_lines.BYE,
}
BUILT = ("door single", "door single quiet", "door timed", "door count unsure",
         "WAVE button hello")   # the room's words offer first, rarely an intro (owner, 2026-12-17)                     # built from parts: an offer only after the intro
BARE_INTRO = re.compile(r"^(?:저는 |제 이름은 )?(?:로봇 )?루미(?:입니다|라고 합니다)$")
FLOATING = ("손 인사를 참 좋아합니다", "덕분에 기분이 좋아졌습니다", "로봇도 손 인사를 좋아합니다", "반가운 얼굴이네요")
NICE = re.compile(r"^(?:만나서 |만나 뵙게 되어 |뵙게 되어 )?반갑습니다$")
HAEYO = re.compile(r"요(?=[\s,.!?'\"]|$)")
OFFER = re.compile(r"도와드|도움|불러 주|말씀해 주|물어봐 주|찾으시는 분|어떤 일로")


def sentences(ko):
    return [t.strip(" '\"") for t in re.split(r"(?<=[.!?])\s+", ko) if t.strip()]


def bare(s):
    return s.rstrip(".!?").strip()


def problems(name, ko):
    """What breaks the rules in the Korean line `ko` of bank `name` ([] when nothing)."""
    out, ss = [], [bare(s) for s in sentences(ko)]
    for i, s in enumerate(ss):
        if BARE_INTRO.match(s):
            out.append(f"bare intro: {s}")
        if i and "루미" in ss[i - 1] and NICE.match(s):
            out.append(f"반갑습니다 after the intro: {s}")
        if name.startswith(BUILT) and OFFER.search(s) and not any("루미" in t for t in ss[:i + 1]):
            out.append(f"an offer before any intro: {s}")
    out += [f"free-floating: {f}" for f in FLOATING if f in ko]
    if HAEYO.search(__import__("tasks.greetings").greetings.OPENER.sub("", ko).replace("필요", "")):
        out.append("해요체")
    if name != "wave long" and len(dl.GREETING_WORDS.findall(ko)) > 1:
        out.append(f"greeting words: {dl.GREETING_WORDS.findall(ko)}")
    if ko.count("환영") > 1:
        out.append("환영 twice")
    return out


def sample(bank, n=SAMPLES, seed=0):
    rng = random.Random(seed)
    return bank if len(bank) <= n else rng.sample(bank, n)


def test_every_bank_connected():
    bad = {}
    for name, bank in BANKS.items():
        assert bank, name
        for en, ko in sample(bank):
            if p := problems(name, ko):
                bad.setdefault(name, []).append((ko, p))
    assert not bad, {k: v[:3] for k, v in bad.items()}


def test_the_owner_s_complaints_are_caught():
    """The lines heard live on 2026-12-11 16:43-17:15 break the rules."""
    for ko in ("안녕하세요! 저는 루미입니다. 손 인사를 참 좋아합니다.", "안녕하십니까! 저는 루미입니다. 반갑습니다.",
               "안녕하세요! 루미입니다. 덕분에 기분이 좋아졌습니다.", "안녕하십니까! 루미입니다. 궁금하신 점이 있으신가요?"):
        assert problems("room", ko), ko
    assert not problems("room", "안녕하십니까, 손님. 저는 이곳에서 손님을 맞이하는 안내 로봇 루미라고 합니다. "
                                "궁금하신 점이 있으시면 편하게 '루미야' 하고 불러 주십시오.")


def test_sizes():
    """Hundreds still where a guest hears them often."""
    for name in ("door single", "door single quiet", "room", "WAVE button hello"):
        assert len(BANKS[name]) >= (250 if name == "room" else 300), (name, len(BANKS[name]))


if __name__ == "__main__":
    test_the_owner_s_complaints_are_caught()
    test_every_bank_connected()
    test_sizes()
    for name, bank in BANKS.items():
        print(f"\n== {name} ({len(bank)})")
        for en, ko in sample(bank, 40, seed=11):
            print("  " + ko)
    print("\ngreeting flow: ok")

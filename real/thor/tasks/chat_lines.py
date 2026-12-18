"""What Lumi says on the app's small HELLO button next to STOP (api/server.py POST /arm/wave_chat, owner 2026-12-18):
Korean only, a plain formal greeting the way Koreans greet: 안녕하세요, a polite welcome, how they are, who Lumi is,
and last an offer of help. No small talk (owner: no weather, office talk or jokes). The hand swings the whole time
Lumi speaks. Composed from parts, thousands of lines; never one of the last said."""
import collections
import random

OPEN = ["안녕하세요.", "안녕하십니까."]
GREET = [
    "만나 뵙게 되어 반갑습니다.",
    "이렇게 뵙게 되어 정말 반갑습니다.",
    "찾아 주셔서 감사합니다.",
    "방문해 주셔서 진심으로 감사드립니다.",
    "와 주셔서 감사합니다.",
    "뵙게 되어 영광입니다.",
    "쿳션에 오신 것을 환영합니다.",
    "저희 사무실에 오신 것을 환영합니다.",
    "이렇게 인사드리게 되어 기쁩니다.",
    "시간 내어 찾아 주셔서 감사합니다.",
    "귀한 걸음 해 주셔서 감사합니다.",
    "반갑습니다.",
    "오늘 이렇게 뵙게 되어 기쁩니다.",
    "어서 오십시오.",
]
HOW = [
    "그동안 잘 지내셨습니까?",
    "오늘 하루 잘 보내고 계십니까?",
    "별일 없으셨습니까?",
    "오늘 하루는 어떠십니까?",
    "평안하셨습니까?",
]
INTRO = [
    "저는 쿳션의 안내 로봇 루미입니다.",
    "저는 안내 로봇 루미라고 합니다.",
    "저는 쿳션에서 안내를 맡고 있는 로봇 루미입니다.",
    "저는 루미입니다.",
]
HELP = [
    "도움이 필요하시면 언제든지 말씀해 주십시오.",
    "필요하신 것이 있으시면 편하게 말씀해 주십시오.",
    "궁금하신 점이 있으시면 언제든 불러 주십시오.",
    "제가 도와드릴 일이 있으면 말씀해 주십시오.",
    "무엇이든 도움이 필요하시면 루미야 하고 불러 주십시오.",
    "안내가 필요하시면 언제든 말씀해 주십시오.",
]
RECENT = 30                                      # never one of the last this many

_last = collections.deque(maxlen=RECENT)


def all_lines():
    """Every line the parts make (tests)."""
    return [" ".join(p) for p in ((o, g, h, i, e) for o in OPEN for g in GREET for h in HOW for i in INTRO for e in HELP)]


def line(rng=random):
    """One formal Korean hello: 안녕하세요, a welcome, how they are, who Lumi is, an offer of help."""
    for _ in range(50):
        text = " ".join([rng.choice(OPEN), rng.choice(GREET), rng.choice(HOW), rng.choice(INTRO), rng.choice(HELP)])
        if text not in _last:
            break
    _last.append(text)
    return text

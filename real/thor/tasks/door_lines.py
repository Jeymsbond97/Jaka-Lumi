"""What Lumi says at the door (tasks/wave_greet.py): the welcome for someone who comes in, the goodbye for someone who
leaves, and the host's way with a group (owner, 2026-12-11): each guest gets a short welcome as they step in, then the
shared part (the introduction, the offer to help) is said once for all, plural ("손님 여러분"); a group leaving gets a
short goodbye each and one shared goodbye.

Each line is an (English, Korean) pair. Korean first: formal and warm (합쇼체, 해요체 where it sounds natural), to
손님 / 고객님, the company is 쿳션. Every line is put together from whole sentences, so each one ends finished. No
time of day in any of them except TIMED's openers, picked by the KST hour. None of the last RECENT lines said comes
again (and no part of the last PART_RECENT).

    single_welcome()   OPEN x INTRO x HELP: a greeting to the guest, Lumi's introduction, the offer to help
    short_welcome(i)   the i-th guest of a group: one short sentence
    group_welcome()    GROUP_INTRO x GROUP_HELP: the shared part, once for the group
    single_bye()       BYE_A x BYE_B
    short_bye(i)       the i-th of a group leaving
    group_bye()        GROUP_BYE_A x GROUP_BYE_B
    welcome(n, ...)    / goodbye(n, ...): what to say for n people at once, as a host would
"""
import collections
import random
import time

KST_S = 9 * 3600             # s; Korea's clock (no summer time), whatever the Thor's own time zone
EARLY_END = 9.5              # KST hour (9:30) before which "아침 일찍" (early morning) may be said
LATE_FROM = 19.0             # KST hour from which "늦은 저녁" (late evening) may be said
TIMED_SHARE = 0.25           # how often a single welcome opens with the time of day (owner: only by the clock)
RECENT = 20                  # lines of a bank said lately that are not said again (owner, 2026-12-11)
PART_RECENT = 4              # parts said lately that are not used again in the next lines
SHORTS_MAX = 3               # short welcomes in one go at most (a bigger group: the shared part covers the rest); a
                             # group's later ones get one per way to address them (_HI_NEXT) at most

# ---------- one guest comes in: OPEN + INTRO + HELP ----------
OPEN = [
    ("Welcome, dear guest.", "어서 오십시오, 손님."),
    ("Welcome, dear guest. Thank you for visiting Cutshion.", "어서 오십시오, 손님. 쿳션을 찾아 주셔서 감사합니다."),
    ("Hello, dear guest, and welcome.", "안녕하십니까, 손님. 어서 오십시오."),
    ("Welcome to Cutshion, dear guest.", "손님, 쿳션에 오신 것을 환영합니다."),
    ("Welcome, dear customer. It is a pleasure to see you.", "어서 오세요, 고객님. 이렇게 뵙게 되어 반갑습니다."),
    ("Hello, dear customer. Welcome to Cutshion.", "안녕하십니까, 고객님. 쿳션에 오신 것을 환영합니다."),
    ("Please come in, dear guest.", "어서 들어오십시오, 손님."),
    ("Welcome, dear guest. We are so glad you came.", "어서 오세요, 손님. 와 주셔서 정말 반갑습니다."),
    ("Welcome, dear customer. Thank you for your visit.", "어서 오십시오, 고객님. 방문해 주셔서 감사합니다."),
    ("Dear guest, a warm welcome to you.", "손님, 진심으로 환영합니다."),
    ("Welcome, dear guest. Thank you for taking the time to visit us.",
     "어서 오십시오, 손님. 귀한 시간 내어 찾아 주셔서 감사합니다."),
    ("Hello, dear guest. Welcome to our office.", "안녕하세요, 손님. 저희 사무실에 오신 것을 환영합니다."),
    ("Welcome, dear customer. Please come right in.", "어서 오십시오, 고객님. 편하게 들어오십시오."),
    ("Dear guest, welcome. Thank you for honouring us with your visit.", "손님, 어서 오십시오. 귀한 걸음 해 주셔서 감사합니다."),
    ("Welcome, dear customer. Thank you for finding your way to Cutshion.",
     "어서 오세요, 고객님. 저희 쿳션을 찾아와 주셔서 감사합니다."),
    ("Hello, dear customer, and welcome.", "안녕하세요, 고객님. 어서 오세요."),
    ("Welcome, dear guest. It is lovely to see you.", "어서 오십시오, 손님. 뵙게 되어 기쁩니다."),
]

INTRO = [
    ("I'm Lumi, Cutshion's assistant robot.", "저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("My name is Lumi, and I'm the assistant robot here.", "제 이름은 루미이며, 이곳의 어시스턴트 로봇입니다."),
    ("I'm Lumi, the robot who welcomes guests here.", "저는 이곳에서 손님을 맞이하는 로봇 루미입니다."),
    ("I'm Lumi, an assistant robot made by Cutshion.", "저는 쿳션에서 만든 어시스턴트 로봇 루미입니다."),
    ("Let me introduce myself. I'm Lumi, Cutshion's assistant robot.",
     "제 소개를 드리겠습니다. 저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("I'm Lumi, the guide robot of this office.", "저는 이 사무실의 안내 로봇 루미입니다."),
    ("I'm the assistant robot Lumi, and I'm glad to meet you.", "저는 어시스턴트 로봇 루미이며, 만나 뵙게 되어 반갑습니다."),
    ("I'm Lumi, and I'll be your guide here.", "저는 이곳 안내를 맡은 로봇 루미입니다."),
    ("I'm Lumi, the assistant robot working at Cutshion.", "저는 쿳션에서 일하는 어시스턴트 로봇 루미입니다."),
    ("I'm Lumi, the robot who looks after visitors here.", "저는 이곳에서 방문객을 도와드리는 로봇 루미입니다."),
    ("I'm Lumi, Cutshion's robot, and I'm happy to welcome you.", "저는 쿳션의 로봇 루미이며, 이렇게 맞이하게 되어 기쁩니다."),
]

HELP = [
    ("If you need anything, please tell me at any time.", "필요하신 것이 있으시면 언제든 말씀해 주십시오."),
    ("If there is anything I can do for you, please let me know.", "제가 도와드릴 일이 있으면 편하게 말씀해 주십시오."),
    ("If you have any questions, please feel free to ask me.", "궁금하신 점이 있으시면 언제든지 물어봐 주십시오."),
    ("Just call my name whenever you need help.", "도움이 필요하시면 언제든 제 이름을 불러 주십시오."),
    ("Please tell me whenever there is something you need.", "필요하신 것이 있으시면 언제든 말씀해 주세요."),
    ("I'm happy to help, so please tell me whenever you need anything.",
     "무엇이든 기꺼이 도와드릴 테니 필요하실 때 말씀해 주십시오."),
    ("You can talk to me in Korean or English whenever you need help.", "도움이 필요하시면 한국어나 영어로 편하게 말씀해 주십시오."),
    ("If you are looking for someone, please let me know.", "찾으시는 분이 계시면 말씀해 주십시오."),
    ("How may I help you?", "무엇을 도와드릴까요?"),
]

# openers by the KST hour (door_period): said in place of OPEN now and then (TIMED_SHARE)
TIMED = {
    "morning": [
        ("Good morning, dear guest. Welcome.", "좋은 아침입니다, 손님. 어서 오십시오."),
        ("Good morning, dear customer. Welcome to Cutshion.", "좋은 아침입니다, 고객님. 쿳션에 오신 것을 환영합니다."),
        ("Good morning, and welcome, dear guest.", "좋은 아침입니다, 손님. 어서 오세요."),
    ],
    "lunch": [
        ("Welcome, dear customer. Thank you for coming at lunchtime.", "어서 오세요, 고객님. 점심시간에 찾아 주셔서 감사합니다."),
        ("Hello, dear guest. Thank you for visiting over lunch.", "안녕하십니까, 손님. 점심시간에 들러 주셔서 감사합니다."),
    ],
    "afternoon": [
        ("Good afternoon, dear guest. Welcome.", "안녕하십니까, 손님. 오후에 찾아 주셔서 감사합니다."),
        ("Good afternoon, dear customer. Welcome to Cutshion.", "어서 오세요, 고객님. 오후에 쿳션을 찾아 주셔서 감사합니다."),
    ],
    "evening": [
        ("Good evening, dear guest. Welcome.", "안녕하십니까, 손님. 저녁 시간에 찾아 주셔서 감사합니다."),
        ("Good evening, dear guest, and welcome to Cutshion.", "안녕하십니까, 손님. 저녁에 쿳션을 찾아 주셔서 감사합니다."),
    ],
}
TIMED["early"] = TIMED["morning"] + [   # before EARLY_END only (owner, 2026-12-11)
    ("Good morning, dear guest. Thank you for coming so early.", "안녕하십니까, 손님. 아침 일찍 와 주셔서 감사합니다.")]
TIMED["late"] = TIMED["evening"] + [    # from LATE_FROM on only
    ("Good evening, dear customer. Thank you for coming so late.", "어서 오세요, 고객님. 늦은 저녁에 와 주셔서 감사합니다.")]
TIME_WORDS = ("아침", "오전", "점심", "오후", "저녁", "밤", "새벽", "morning", "afternoon", "evening", "lunch",
              "night", "tonight")

# ---------- a group comes in: a short welcome each, then GROUP_INTRO + GROUP_HELP once ----------
_HI = [   # (Korean, English) short greetings, each a whole sentence after "<who>, "
    ("어서 오십시오", "welcome"),
    ("어서 오세요", "welcome in"),
    ("환영합니다", "you are most welcome"),
    ("진심으로 환영합니다", "a warm welcome to you"),
    ("반갑습니다", "it is nice to see you"),
    ("만나 뵙게 되어 반갑습니다", "it is a pleasure to meet you"),
    ("어서 들어오십시오", "please come in"),
    ("편하게 들어오세요", "please come right in"),
    ("와 주셔서 감사합니다", "thank you for coming"),
    ("찾아 주셔서 감사합니다", "thank you for visiting"),
    ("쿳션에 오신 것을 환영합니다", "welcome to Cutshion"),
    ("이렇게 뵙게 되어 기쁩니다", "I am glad to see you"),
    ("안녕하십니까", "hello"),
    ("안녕하세요", "hello there"),
    ("귀한 걸음 해 주셔서 감사합니다", "thank you for honouring us with your visit"),
    ("발밑 조심해서 들어오십시오", "please mind your step as you come in"),
]
_HI_FIRST = [("손님", "Dear guest"), ("고객님", "Dear customer")]                  # the first one of a group
_HI_NEXT = [("함께 오신 손님", "And you who came along"), ("뒤에 오신 손님", "And you just behind")]   # the others
SHORT_FIRST = [(f"{en}, {hi_en}.", f"{ko}, {hi}.") for ko, en in _HI_FIRST for hi, hi_en in _HI]
SHORT_NEXT = [(f"{en}, {hi_en}.", f"{ko}, {hi}.") for ko, en in _HI_NEXT for hi, hi_en in _HI]
SHORT_WELCOME = SHORT_FIRST + SHORT_NEXT

GROUP_INTRO = [
    ("Everyone, I'm Lumi, Cutshion's assistant robot.", "손님 여러분, 저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("Welcome to Cutshion, everyone. I'm the assistant robot Lumi.",
     "여러분, 쿳션에 오신 것을 환영합니다. 저는 어시스턴트 로봇 루미입니다."),
    ("Thank you all for coming. I'm Lumi, the robot who welcomes guests here.",
     "여러분 모두 와 주셔서 감사합니다. 저는 이곳에서 손님을 맞이하는 로봇 루미입니다."),
    ("It's a pleasure to meet you all. I'm Lumi, Cutshion's robot.", "여러분, 만나 뵙게 되어 반갑습니다. 저는 쿳션의 로봇 루미입니다."),
    ("Dear guests, let me introduce myself. I'm Lumi, the assistant robot here.",
     "손님 여러분, 제 소개를 드리겠습니다. 저는 이곳의 어시스턴트 로봇 루미입니다."),
    ("Welcome, everyone. My name is Lumi, and I'm Cutshion's assistant robot.",
     "여러분, 어서 오십시오. 제 이름은 루미이며, 쿳션의 어시스턴트 로봇입니다."),
    ("Thank you all for visiting Cutshion. I'm Lumi, your guide robot.",
     "손님 여러분, 쿳션을 찾아 주셔서 감사합니다. 저는 안내 로봇 루미입니다."),
    ("Dear customers, welcome. I'm Lumi, an assistant robot made by Cutshion.",
     "고객님 여러분, 환영합니다. 저는 쿳션에서 만든 어시스턴트 로봇 루미입니다."),
    ("Everyone, I'm Lumi, the robot who looks after visitors here.", "여러분, 저는 이곳에서 방문객을 도와드리는 로봇 루미입니다."),
    ("Welcome, all of you. I'm the assistant robot Lumi, and I'm glad to meet you.",
     "손님 여러분, 어서 오십시오. 저는 어시스턴트 로봇 루미이며, 여러분을 만나 뵙게 되어 기쁩니다."),
    ("Thank you all for coming together. I'm Lumi, Cutshion's assistant robot.",
     "여러분, 함께 와 주셔서 감사합니다. 저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("It's lovely to have you all here. I'm Lumi, the robot of this office.",
     "손님 여러분, 이렇게 와 주셔서 기쁩니다. 저는 이 사무실의 로봇 루미입니다."),
]
GROUP_HELP = [
    ("If any of you need anything, please tell me at any time.", "필요하신 것이 있으시면 언제든 말씀해 주십시오."),
    ("If any of you have questions, please feel free to ask me.", "여러분 중 궁금하신 점이 있으시면 편하게 물어봐 주십시오."),
    ("Whoever needs help, just call my name.", "도움이 필요하신 분은 언제든 제 이름을 불러 주십시오."),
    ("If there is anything I can do for any of you, please let me know.", "제가 도와드릴 일이 있으면 어느 분이든 말씀해 주십시오."),
    ("Please tell me whenever any of you need something.", "필요하신 것이 있으시면 어느 분이든 언제든 말씀해 주세요."),
    ("If you are looking for someone, please let me know.", "찾으시는 분이 계시면 저에게 말씀해 주십시오."),
    ("Whoever needs help, please talk to me in Korean or English.", "도움이 필요하신 분은 한국어나 영어로 편하게 말씀해 주십시오."),
    ("I'll gladly help each of you, so please call me anytime.", "한 분 한 분 기꺼이 도와드릴 테니 언제든 불러 주십시오."),
    ("Please enjoy your visit, and tell me if you need anything.", "편안한 방문 되시고, 필요하신 것이 있으시면 말씀해 주십시오."),
]

# ---------- one guest leaves: BYE_A + BYE_B ----------
BYE_A = [
    ("Goodbye, dear guest. Thank you for visiting Cutshion.", "안녕히 가십시오, 손님. 쿳션을 찾아 주셔서 감사합니다."),
    ("Dear guest, thank you so much for coming.", "손님, 와 주셔서 정말 감사합니다."),
    ("Goodbye, dear customer. Thank you for your visit.", "안녕히 가십시오, 고객님. 방문해 주셔서 감사합니다."),
    ("Dear customer, thank you for taking the time to visit us.", "고객님, 귀한 시간 내어 찾아 주셔서 감사합니다."),
    ("Goodbye, dear guest. It was a pleasure to have you here.", "안녕히 가세요, 손님. 와 주셔서 반가웠습니다."),
    ("Dear guest, thank you for stopping by Cutshion.", "손님, 쿳션에 들러 주셔서 감사합니다."),
    ("Goodbye, dear guest. Thank you for your time.", "안녕히 가십시오, 손님. 시간 내 주셔서 감사합니다."),
    ("Dear customer, thank you for your interest in Cutshion.", "고객님, 저희 쿳션에 관심을 가져 주셔서 감사합니다."),
    ("Dear guest, thank you sincerely for your visit.", "손님, 방문해 주셔서 진심으로 감사드립니다."),
    ("Goodbye, dear customer. Thank you for coming in person.", "안녕히 가십시오, 고객님. 직접 찾아 주셔서 감사합니다."),
    ("Dear guest, it was lovely to see you.", "손님, 만나 뵙게 되어 반가웠습니다."),
    ("Dear customer, thank you for being with us.", "고객님, 함께해 주셔서 감사합니다."),
    ("Goodbye, dear guest. Thank you for coming today.", "안녕히 가십시오, 손님. 오늘 와 주셔서 감사합니다."),
    ("Dear customer, it was lovely to see you.", "고객님, 뵙게 되어 반가웠습니다."),
    ("Goodbye, dear customer. Thank you for stopping by.", "안녕히 가세요, 고객님. 들러 주셔서 감사합니다."),
]
BYE_B = [
    ("Please take care on your way.", "조심히 들어가십시오."),
    ("We look forward to seeing you again.", "다음에 또 뵙기를 기대하겠습니다."),
    ("Have a wonderful day.", "좋은 하루 보내십시오."),
    ("Please come and see us again.", "다음에 또 찾아 주십시오."),
    ("I hope you have a pleasant trip back.", "돌아가시는 길 편안하시길 바랍니다."),
    ("We will always be glad to welcome you again.", "언제든 다시 오시면 반갑게 맞이하겠습니다."),
    ("I wish you good health and happiness.", "늘 건강하시고 행복하시길 바랍니다."),
    ("See you again soon.", "곧 다시 뵙겠습니다."),
    ("I hope the rest of your day goes well.", "남은 하루도 잘 보내시길 바랍니다."),
    ("Cutshion will be waiting for your next visit.", "쿳션은 다음 방문을 기다리겠습니다."),
    ("I wish you all the best.", "좋은 일만 가득하시길 바랍니다."),
    ("Please drop by again any time.", "언제든 편하게 다시 들러 주십시오."),
    ("Have a safe trip, and see you next time.", "안전히 가시고, 다음에 또 뵙겠습니다."),
    ("I hope the rest of your plans go smoothly.", "남은 일정도 순조롭게 마무리하시길 바랍니다."),
]

# ---------- a group leaves: a short goodbye each, then GROUP_BYE_A + GROUP_BYE_B once ----------
_BYE = [
    ("안녕히 가십시오", "goodbye"),
    ("안녕히 가세요", "goodbye now"),
    ("조심히 들어가십시오", "take care on your way"),
    ("살펴 가십시오", "please go safely"),
    ("와 주셔서 감사합니다", "thank you for coming"),
    ("찾아 주셔서 감사합니다", "thank you for visiting"),
    ("또 뵙겠습니다", "see you again"),
    ("다음에 또 오십시오", "please come again"),
    ("좋은 하루 보내십시오", "have a good day"),
    ("감사합니다", "thank you"),
    ("편안히 가십시오", "have a pleasant trip back"),
    ("다음에 또 뵙기를 바랍니다", "I hope to see you again"),
    ("즐거운 하루 되십시오", "enjoy your day"),
    ("만나 뵙게 되어 반가웠습니다", "it was nice to see you"),
    ("늘 건강하십시오", "stay well"),
    ("안전히 가십시오", "travel safely"),
]
_BYE_FIRST = [("손님", "Dear guest"), ("고객님", "Dear customer")]
_BYE_NEXT = [("함께 가시는 손님", "And you going along"), ("뒤이어 가시는 손님", "And you following on")]
SHORT_BYE_FIRST = [(f"{en}, {b_en}.", f"{ko}, {b}.") for ko, en in _BYE_FIRST for b, b_en in _BYE]
SHORT_BYE_NEXT = [(f"{en}, {b_en}.", f"{ko}, {b}.") for ko, en in _BYE_NEXT for b, b_en in _BYE]
SHORT_BYE = SHORT_BYE_FIRST + SHORT_BYE_NEXT

GROUP_BYE_A = [
    ("Goodbye, everyone. Thank you for visiting Cutshion.", "손님 여러분, 안녕히 가십시오. 쿳션을 찾아 주셔서 감사합니다."),
    ("Thank you all so much for coming.", "여러분, 와 주셔서 정말 감사합니다."),
    ("Goodbye, everyone. It was a pleasure to have you here.", "여러분, 안녕히 가십시오. 함께해 주셔서 반가웠습니다."),
    ("Dear guests, thank you for taking the time to visit us.", "손님 여러분, 귀한 시간 내어 찾아 주셔서 감사합니다."),
    ("Goodbye, dear customers. Thank you for your visit.", "고객님 여러분, 안녕히 가십시오. 방문해 주셔서 감사합니다."),
    ("Dear guests, thank you for stopping by together.", "손님 여러분, 함께 들러 주셔서 감사합니다."),
    ("Thank you all for your interest in Cutshion.", "여러분, 저희 쿳션에 관심을 가져 주셔서 감사합니다."),
    ("Dear customers, thank you for coming in person.", "고객님 여러분, 직접 찾아 주셔서 감사합니다."),
    ("Goodbye, everyone. Thank you for coming today.", "여러분, 안녕히 가십시오. 오늘 와 주셔서 감사합니다."),
    ("Dear guests, thank you for your visit.", "손님 여러분, 방문해 주셔서 감사합니다."),
    ("Goodbye, dear customers. It was lovely to see you all.", "고객님 여러분, 안녕히 가세요. 모두 뵙게 되어 반가웠습니다."),
    ("Thank you all for your time today.", "여러분, 오늘 귀한 시간 내 주셔서 감사합니다."),
    ("Goodbye, everyone. Thank you for stopping by Cutshion.", "여러분, 안녕히 가십시오. 쿳션에 들러 주셔서 감사합니다."),
]
GROUP_BYE_B = [
    ("Please all take care on your way.", "모두 조심히 들어가십시오."),
    ("We look forward to seeing all of you again.", "다음에 또 모두 뵙기를 기대하겠습니다."),
    ("Have a wonderful day, everyone.", "모두 좋은 하루 보내십시오."),
    ("Please come and see us again together.", "다음에 또 함께 찾아 주십시오."),
    ("I hope you all have a pleasant trip back.", "돌아가시는 길 모두 편안하시길 바랍니다."),
    ("We will always be glad to welcome you all again.", "언제든 다시 오시면 모두 반갑게 맞이하겠습니다."),
    ("I wish you all good health and happiness.", "여러분 모두 늘 건강하시고 행복하시길 바랍니다."),
    ("See you all again soon.", "모두 곧 다시 뵙겠습니다."),
    ("I hope the rest of the day goes well for all of you.", "남은 하루도 모두 잘 보내시길 바랍니다."),
    ("I wish all of you the very best.", "여러분 모두에게 좋은 일만 가득하시길 바랍니다."),
]


def _join(*pairs):
    return " ".join(p[0] for p in pairs), " ".join(p[1] for p in pairs)


SAY_ONCE = ("반갑", "기쁩", "환영", "쿳션", "감사", "루미", "어서", "안녕히", "또 뵙", "조심", "발밑", "안녕하",
            "반가웠", "하루")
# said in one part only of what is said at once (no "반갑습니다 ... 반갑습니다", owner review 2026-12-11)


def _all(*parts):
    """Every (line, its parts) two or three part lists make, in order, but those that say one of SAY_ONCE in two
    parts."""
    out = [()]
    for part in parts:
        out = [o + (p,) for o in out for p in part]
    return [(_join(*o), o) for o in out if not any(sum(w in p[1] for p in o) > 1 for w in SAY_ONCE)]


_COMBOS = {"single": _all(OPEN, INTRO, HELP), "group": _all(GROUP_INTRO, GROUP_HELP), "bye": _all(BYE_A, BYE_B),
           "group_bye": _all(GROUP_BYE_A, GROUP_BYE_B), "short": _all(SHORT_FIRST), "short_next": _all(SHORT_NEXT),
           "sbye": _all(SHORT_BYE_FIRST), "sbye_next": _all(SHORT_BYE_NEXT),
           **{f"timed_{k}": _all(v, INTRO, HELP) for k, v in TIMED.items()}}
SINGLE_WELCOME = [l for l, _ in _COMBOS["single"]]                     # the banks, whole
TIMED_WELCOME = {k: [l for l, _ in _COMBOS[f"timed_{k}"]] for k in TIMED}
GROUP_WELCOME = [l for l, _ in _COMBOS["group"]]
SINGLE_BYE = [l for l, _ in _COMBOS["bye"]]
GROUP_BYE = [l for l, _ in _COMBOS["group_bye"]]

_recent = collections.defaultdict(lambda: collections.deque(maxlen=RECENT))   # whole lines said lately, per bank
_parts = collections.deque(maxlen=PART_RECENT * 3)                    # parts of the last lines


def period(now=None):
    """The part of the day at `now` by the KST clock: early 05:00-09:30, morning until 12, lunch 12-13 h, afternoon
    14-17 h, evening 18 h, late from 19 h (and before 5)."""
    t = time.gmtime((time.time() if now is None else now) + KST_S)
    hour = t.tm_hour + t.tm_min / 60
    if 5 <= hour < EARLY_END:
        return "early"
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 14:
        return "lunch"
    if 14 <= hour < 18:
        return "afternoon"
    if 18 <= hour < LATE_FROM:
        return "evening"
    return "late"


def _says(ko):
    """The SAY_ONCE words a Korean line says."""
    return {w for w in SAY_ONCE if w in ko}


def _address(ko):
    """Who a short line speaks to ("함께 오신 손님" of "함께 오신 손님, 어서 오십시오."), None for a longer line."""
    head = ko.split(".")[0]
    return head.split(",")[0] if "," in head else None


def _line(bank, rng, said=None):
    """A line of the bank `bank` (_COMBOS) not among the last RECENT said, none of its parts among the last ones used
    when there is such a line. `said`: what the utterance it joins said so far ({"words", "to"}): a line that says a
    SAY_ONCE word again, or speaks to the same "함께 오신 손님" again, only when there is no other (owner review,
    2026-12-11: never "반갑습니다 ... 반갑습니다" in one go)."""
    every = _COMBOS[bank]
    fresh = [c for c in every if c[0] not in _recent[bank]]
    if said is not None:
        new = [c for c in every if not _says(c[0][1]) & said["words"] and _address(c[0][1]) not in said["to"]]
        fresh_new = [c for c in new if c in fresh] if len(new) < len(every) else fresh
    else:
        new = fresh_new = fresh
    pick = [c for c in fresh_new if not any(p in _parts for p in c[1])] or fresh_new or new or fresh or every
    line, parts = rng.choice(pick)
    _recent[bank].append(line)
    _parts.extend(parts)
    if said is not None:
        said["words"] |= _says(line[1])
        said["to"].add(_address(line[1]))
    return line


def _new_said():
    return {"words": set(), "to": set()}


def single_welcome(now=None, rng=random):
    """(English, Korean) welcome for one guest: a greeting to them (now and then by the KST time of day), Lumi's
    introduction, the offer to help."""
    return _line(f"timed_{period(now)}" if rng.random() < TIMED_SHARE else "single", rng)


def short_welcome(i=0, rng=random, said=None):
    """A short welcome for the `i`-th guest of a group (0: the first)."""
    return _line("short" if i == 0 else "short_next", rng, said)


def group_welcome(rng=random, said=None):
    """The shared part for a group, once: the introduction and the offer to help, plural."""
    return _line("group", rng, said)


def single_bye(rng=random):
    return _line("bye", rng)


def short_bye(i=0, rng=random, said=None):
    return _line("sbye" if i == 0 else "sbye_next", rng, said)


def group_bye(rng=random, said=None):
    return _line("group_bye", rng, said)


def welcome(n, more=False, now=None, rng=random):
    """What to say for `n` people who came in at once, as a host: one alone, the whole welcome; a group, a short
    welcome each (SHORTS_MAX at most) and the shared part once. `more`: others came in just before and heard the
    shared part already: only the short welcomes (as the next ones of the group, one per way to address them). No
    SAY_ONCE word and no address twice in what is said in one go."""
    said = _new_said()
    if more:
        return _join(*(short_welcome(i + 1, rng, said) for i in range(min(n, len(_HI_NEXT)))))
    if n <= 1:
        return single_welcome(now, rng)
    shared = group_welcome(rng, said)          # picked first: the short ones have more ways round its words
    return _join(*(short_welcome(i, rng, said) for i in range(min(n, SHORTS_MAX))), shared)


def goodbye(n, more=False, rng=random):
    """What to say for `n` people who left at once: one, the whole goodbye; a group, a short goodbye each and the
    shared goodbye once; `more` (others of the group were seen off just before): only the short goodbyes. No
    SAY_ONCE word and no address twice in one go."""
    said = _new_said()
    if more:
        return _join(*(short_bye(i + 1, rng, said) for i in range(min(n, len(_BYE_NEXT)))))
    if n <= 1:
        return single_bye(rng)
    shared = group_bye(rng, said)
    return _join(*(short_bye(i, rng, said) for i in range(min(n, SHORTS_MAX))), shared)

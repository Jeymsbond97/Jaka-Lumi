"""Lumi's composed greetings (owner, 2026-12-15): every welcome, hello and goodbye is ONE warm, connected utterance put
together from meaning-connected parts, like a polite host, so there are thousands of distinct lines per kind instead
of a few hundred hand-written ones.

    welcome  (the door, one guest)   OPEN  ->  THANKS  ->  INTRO  ->  OFFER        ("어서 오십시오, 손님. 와 주셔서 ...")
    room     (someone already in)    OPEN  ->  THANKS  ->  INTRO  ->  OFFER        (no "어서 오십시오", no 환영)
    wave     (the app's WAVE button) OPEN  ->  THANKS  ->  INTRO  ->  OFFER        (Lumi says hello first)
    waved    (someone waved first)   OPEN  ->  thanks for the wave -> INTRO -> OFFER
    group_n  (2, 3, 4+ together)     ONE shared line: "두 분" / "세 분" / "여러분", never 손님
    bye      (one guest leaves)      FAREWELL -> THANKS -> WISH (-> SEE YOU AGAIN), or THANKS -> WISH -> FAREWELL
    group_bye_n

Some forms skip the THANKS part. INTRO and OFFER are never fused into one sentence ("저는 ... 루미이며, ... 말씀해
주십시오." joined a statement and a request: broken when spoken, Korean review 2026-12-17).
`talk` off (only Welcome, nobody would answer): a quiet wish in place of the offer and no promise of help.

The owner's rules (2026-12-11, kept): 합쇼체 only; the guest is 손님, never 고객님; the company is 쿳션; 와 주셔서 /
방문해 주셔서, never 찾아 주셔서; a welcome runs about 8-10 s; no gender guesses, no flirting, no presumption ("먼 길",
"처음 뵙겠습니다"), no guiding promise ("길 안내", "장소": no facility sheet); goodbyes offer no chat. Lumi promises only
what it does: answer questions about Cutshion and its robots, talk in Korean and English.

problems() is the rule set that keeps a combination out: a word stem twice, two questions or a question before the end, a
sentence not in 합쇼체, two greeting words, 반갑습니다 next to 기쁩니다, 뵙 twice, two safe-trip wishes, too short or too
long for the voice. Each line is (English, Korean).
pick(kind) never says one of the last RECENT lines of that kind nor a part (the opener above all) of the last
PART_RECENT lines said by any kind.
"""
import collections
import itertools
import pathlib
import random
import re
import time

SYLLABLES_PER_S = 4.3        # Korean syllables a second of the voice (Supertonic F1, speed 0.92, measured 2026-12-15:
                             # 3.9-4.3 over 4 welcomes, sentence gaps counted apart)
PAUSE_S = 0.25               # s between two sentences (measured with the same lines)
WORDS_PER_S = 2.5            # English words a second (estimate)
WELCOME_S = (7.0, 11.0)      # s a welcome / hello runs (owner: about 8-10 s; the measured voice varies by 0.5 s)
GROUP_S = (6.0, 11.0)
BYE_S = (5.0, 10.5)          # a goodbye: warm but short, the guest is leaving
RECENT = 100                 # lines of a kind not said again yet
PART_RECENT = 2              # lines whose parts (the opener above all) are not used in the next line

# ---------- parts ----------
# every welcome starts with "어서 오세요" or "안녕하세요" (owner, 2026-12-17: service speech, a 해요체 greeting before
# the 합쇼체 body); "어서 오세요" more often at the door, "안녕하세요" in the room (_open_weight)
OPEN_DOOR = [("Welcome.", "어서 오세요."), ("Hello.", "안녕하세요.")]
OPEN_ROOM = [("Hello.", "안녕하세요.")]   # in the room no 어서 (owner, 2026-12-11)
OPEN_MORNING = []

THANKS_ANY = [
    ("Thank you for coming.", "와 주셔서 감사합니다."),
    ("Thank you for your visit.", "방문해 주셔서 감사합니다."),
    ("Thank you for coming to Cutshion.", "쿳션에 와 주셔서 감사합니다."),
    ("Thank you for visiting Cutshion.", "쿳션을 방문해 주셔서 감사합니다."),
    ("Thank you so much for coming today.", "오늘 와 주셔서 정말 감사합니다."),
    ("Thank you for making the trip.", "귀한 걸음 해 주셔서 감사합니다."),
    ("Thank you for coming on such a busy day.", "바쁘신 중에 와 주셔서 감사합니다."),
    ("Thank you for visiting us today.", "오늘 저희 쿳션을 방문해 주셔서 감사합니다."),
    ("Thank you sincerely for your visit.", "방문해 주셔서 진심으로 감사드립니다."),
    ("Thank you kindly for coming.", "와 주셔서 고맙습니다."),
    ("Thank you for coming today.", "오늘 와 주셔서 감사합니다."),
    ("Thank you for coming like this.", "이렇게 와 주셔서 감사합니다."),
]
THANKS_WELCOME = [   # the door: welcome to the place
    ("Welcome to Cutshion.", "쿳션에 오신 것을 환영합니다."),
    ("A warm welcome to Cutshion.", "쿳션에 오신 것을 진심으로 환영합니다."),
]
THANKS_ROOM = [("I am glad to meet you like this.", "이렇게 뵙게 되어 기쁩니다."),
               ("I am glad to meet you.", "만나 뵙게 되어 기쁩니다.")]
THANKS_WAVE = [("Glad to see you, I wave hello.", "반가운 마음에 손 흔들어 인사드립니다.")]   # the WAVE button: Lumi first
THANKS_WAVED = [   # someone waved at Lumi first
    ("Thank you for waving.", "손 흔들어 주셔서 감사합니다."),
    ("Thank you for the kind wave.", "반갑게 손 흔들어 주셔서 감사합니다."),
    ("Thank you for saying hello first.", "먼저 인사해 주셔서 감사합니다."),
    ("Thank you for the warm greeting.", "반갑게 인사해 주셔서 감사합니다."),
]
THANKS_TIMED = {   # said in place of THANKS by the KST clock only (door_lines.period)
    "early": [("Thank you for coming so early.", "아침 일찍 와 주셔서 감사합니다.")],
    "lunch": [("Thank you for coming at lunchtime.", "점심시간에 와 주셔서 감사합니다."),
              ("Thank you for stopping by over lunch.", "점심시간에 들러 주셔서 감사합니다.")],
    "afternoon": [("Thank you for coming this afternoon.", "오후에 와 주셔서 감사합니다."),
                  ("Thank you for visiting this afternoon.", "오후에 방문해 주셔서 감사합니다.")],
    "evening": [("Thank you for coming this evening.", "저녁에 와 주셔서 감사합니다."),
                ("Thank you for visiting this evening.", "저녁 시간에 방문해 주셔서 감사합니다.")],
}
THANKS_TIMED["late"] = THANKS_TIMED["evening"] + [("Thank you for coming so late.", "늦은 저녁에 와 주셔서 감사합니다.")]
THANKS_TIMED["morning"] = []                 # the morning says it in the opener (OPEN_MORNING)

WHO = [   # what Lumi is: "저는 {who} 루미입니다."
    ("the guide robot here", "이곳의 안내 로봇"),
    ("Cutshion's guide robot", "쿳션의 안내 로봇"),
    ("Cutshion's assistant robot", "쿳션의 어시스턴트 로봇"),
    ("Cutshion's helper robot", "쿳션의 도우미 로봇"),
    ("the helper robot working at Cutshion", "쿳션에서 일하는 도우미 로봇"),
    ("the robot working at Cutshion", "쿳션에서 일하는 로봇"),
    ("a robot made by Cutshion", "쿳션이 만든 로봇"),
    ("the guide robot working at Cutshion", "쿳션에서 일하는 안내 로봇"),
    ("the assistant robot working at Cutshion", "쿳션에서 일하는 어시스턴트 로봇"),
    ("the robot who introduces Cutshion", "쿳션을 소개해 드리는 로봇"),
    ("an assistant robot made by Cutshion", "쿳션이 만든 어시스턴트 로봇"),
    ("the robot who welcomes visitors here", "이곳에서 오시는 분들을 맞이하는 로봇"),
    ("the guide robot", "안내 로봇"),
    ("the assistant robot", "어시스턴트 로봇"),
]
INTRO = [(f"I'm Lumi, {we}.", f"저는 {wk} 루미입니다.") for we, wk in WHO] + \
        [(f"My name is Lumi, {we}.", f"저는 {wk} 루미라고 합니다.") for we, wk in WHO] + \
        [(f"I am Lumi, and I am {we}.", f"저는 {wk}인 루미입니다.") for we, wk in WHO if wk.endswith("로봇")]
# no "저는 ... 로봇, 루미입니다.": the comma put an odd pause before the name (review, 2026-12-17)
INTRO_ABLE = [   # what Lumi does: a promise, never said with talk off
    ("I'm Lumi, and I tell you what you would like to know about Cutshion.",
     "저는 쿳션에 대해 궁금하신 점을 알려 드리는 로봇 루미입니다."),
    ("I'm Lumi, a robot who can talk with you in Korean and English.",
     "저는 한국어와 영어로 대화할 수 있는 로봇 루미입니다."),
    ("I'm Lumi, Cutshion's robot, and I can answer your questions.",
     "저는 쿳션의 로봇 루미이고, 궁금하신 점에 답해 드릴 수 있습니다."),
]
FUSED = []   # "저는 ... 루미이며, ... 말씀해 주십시오." joined a statement and a request: broken when spoken (review)

OFFER_IF = [   # a request with a condition: may end the FUSED sentence; every one invites an answer
    ("If you have any questions, please feel free to tell me.", "궁금하신 점이 있으시면 편하게 말씀해 주십시오."),
    ("If you need anything, please tell me any time.", "필요하신 것이 있으시면 언제든 말씀해 주십시오."),
    ("If you need help, please just call me.", "도움이 필요하시면 편하게 불러 주십시오."),
    ("If you have a question, just say 'Lumi' any time.", "궁금하신 점이 있으시면 언제든 '루미야' 하고 불러 주십시오."),
    ("Please ask me anything you are curious about.", "궁금하신 것은 무엇이든 물어봐 주십시오."),
    ("If you need help, please call me any time.", "도움이 필요하시면 언제든 불러 주십시오."),
]
OFFER_SHORT = [   # short requests, alone in their sentence
    ("Please feel free to tell me what you would like to know.", "궁금하신 점은 편하게 말씀해 주십시오."),
    ("Please ask me anything.", "무엇이든 편하게 질문해 주십시오."),
    ("Please call me any time.", "언제든 불러 주십시오."),
    ("Please ask me whatever you are curious about.", "궁금하신 점은 편하게 물어봐 주십시오."),
]
OFFER_ASK = [   # a plain offer, never a question (owner, 2026-12-17): still an invite (ASKS), the window opens
    ("If you have any questions, please feel free to ask me.", "궁금하신 점이 있으시면 편하게 물어봐 주십시오."),
    ("If you are curious about anything, please ask me any time.", "궁금하신 것이 있으시면 언제든 물어봐 주십시오."),
    ("If you need anything, please feel free to tell me.", "필요하신 것이 있으시면 편하게 말씀해 주십시오."),
    ("If you have any questions, I will tell you.", "궁금하신 점이 있으시면 제가 알려 드리겠습니다."),
    ("If you are looking for something, please tell me.", "찾으시는 것이 있으시면 말씀해 주십시오."),
    ("If you need help, please tell me.", "도움이 필요하시면 말씀해 주십시오."),
    ("Please tell me anything you would like to know.", "궁금하신 점은 무엇이든 말씀해 주십시오."),
    ("If you have a question, I will answer it.", "궁금하신 점이 있으시면 제가 답해 드리겠습니다."),
    ("If you need anything, just say the word.", "필요하신 것이 있으시면 말씀만 해 주십시오."),
    ("Please feel free to ask me anything.", "무엇이든 편하게 물어봐 주십시오."),
    ("If you need anything, I will gladly help.", "필요하신 것이 있으시면 기꺼이 도와드리겠습니다."),
]
OFFER_DOOR = [("If you need anything, I will help you.", "필요하신 것이 있으시면 제가 도와드리겠습니다.")]
OFFER = OFFER_IF + OFFER_ASK + OFFER_SHORT
QUIET = [   # talk off: no promise, no question, and no send-off ("좋은 하루 보내십시오" ended a welcome like a goodbye)
    ("Have a pleasant time here.", "편안한 시간 보내십시오."),
    ("I hope you have a good time.", "즐거운 시간 보내시길 바랍니다."),
    ("Please make yourself comfortable.", "편히 계십시오."),
    ("Please take your time and look around.", "천천히 둘러보십시오."),
    ("Have a good time here.", "좋은 시간 보내십시오."),
    ("Please feel at home.", "내 집처럼 편안히 계십시오."),
]
# someone looking around the room (wave_greet._roamer): Lumi speaks first, gently, once a person (owner, 2026-12-17)
ROAM_S = (4.0, 11.5)
EVENT_ROAM_S = (4.0, 12.5)
LOOK = [
    ("Please take your time and look around.", "천천히 둘러보십시오."),
    ("Please look around at your ease.", "편하게 둘러보십시오."),
    ("Please take a relaxed look around.", "여유롭게 둘러보십시오."),
    ("Please feel free to look around.", "마음껏 둘러보십시오."),
    ("Please take your time and look around Cutshion's office.", "쿳션 사무실을 천천히 둘러보십시오."),
    ("Please make yourself comfortable and look around.", "편안히 둘러보십시오."),
]
OFFER_PAIR = [   # two sentences: a request, then what Lumi will do
    ("If you are looking for something, please tell me. I will help you.",
     "찾으시는 것이 있으시면 말씀해 주십시오. 제가 도와드리겠습니다."),
    ("Please feel free to ask me anything. I will answer what I know.",
     "궁금하신 점은 편하게 물어봐 주십시오. 제가 아는 만큼 답해 드리겠습니다."),
    ("If you need anything, please tell me. I will gladly help.",
     "필요하신 것이 있으시면 말씀해 주십시오. 기꺼이 도와드리겠습니다."),
]
QUIET_ROAM = [
    ("Have a pleasant time here.", "편안한 시간 보내십시오."),
    ("I hope you have a good time.", "즐거운 시간 보내시길 바랍니다."),
    ("Have a good time here.", "좋은 시간 보내십시오."),
]
OFFER_ROAM = OFFER + OFFER_PAIR
LOOK_STEM = [   # "...둘러보시고," + an offer (LOOK_TAIL) or a wish (LOOK_QUIET) in the same sentence
    ("Please take your time looking around", "천천히 둘러보시고"),
    ("Please look around at your ease", "편하게 둘러보시고"),
    ("Please take a relaxed look around", "여유롭게 둘러보시고"),
    ("Please feel free to look around", "마음껏 둘러보시고"),
    ("Please look around Cutshion's office at your ease", "쿳션 사무실을 천천히 둘러보시고"),
    ("Please make yourself comfortable looking around", "편안히 둘러보시고"),
]
LOOK_STEM_EVENT = [
    ("Please take your time looking around our new office", "새 사무실을 천천히 둘러보시고"),
    ("Please look around Cutshion's new office at your ease", "쿳션의 새 사무실을 편하게 둘러보시고"),
    ("Please take a relaxed look around our new office", "새 사무실을 여유롭게 둘러보시고"),
    ("Please feel free to look around our new home", "새 보금자리를 둘러보시고"),
    ("Please take your time looking around", "천천히 둘러보시고"),
    ("Please look around at your ease", "편하게 둘러보시고"),
]
LOOK_TAIL = [
    ("and feel free to ask me anything.", "궁금하신 점은 편하게 물어봐 주십시오."),
    ("and if you have a question, please ask me any time.", "궁금하신 점이 있으시면 언제든 물어봐 주십시오."),
    ("and if you need anything, please tell me any time.", "필요하신 것이 있으시면 언제든 말씀해 주십시오."),
    ("and if you need help, please call me any time.", "도움이 필요하시면 언제든 불러 주십시오."),
    ("and if you are looking for something, please tell me.", "찾으시는 것이 있으시면 말씀해 주십시오."),
    ("and please call me any time.", "언제든 불러 주십시오."),
    ("and tell me anything you would like to know.", "궁금하신 점은 무엇이든 말씀해 주십시오."),
    ("and if you have a question, I will tell you.", "궁금하신 점이 있으시면 제가 알려 드리겠습니다."),
]
LOOK_QUIET = [
    ("and have a pleasant time.", "즐거운 시간 보내십시오."),
    ("and have a good time here.", "좋은 시간 보내십시오."),
    ("and I hope you enjoy your visit.", "즐거운 시간 보내시길 바랍니다."),
]


def _look_tail(stems, talk):
    """One sentence: look around, and an offer (talk on) or a wish (talk off)."""
    return [(f"{e}, {t}", f"{k}, {u}") for e, k in stems for t, u in (LOOK_TAIL if talk else LOOK_QUIET)]


QUIET_DOOR = [("Please come in and look around at your ease.", "들어오셔서 천천히 둘러보십시오.")]

# a group: {who} is 두 분 / 세 분 / 여러분 (English: both of you / all three of you / everyone)
WHO_GROUP = {2: ("both of you", "두 분"), 3: ("all three of you", "세 분"), 4: ("everyone", "여러분")}
OPEN_GROUP = [("{who}, welcome.", "{who}, 어서 오세요."), ("{who}, hello.", "{who}, 안녕하세요.")]   # (owner, 2026-12-17)
THANKS_GROUP = [
    ("Thank you for coming together.", "함께 와 주셔서 감사합니다."),
    ("Welcome to Cutshion.", "쿳션에 오신 것을 환영합니다."),
    ("Thank you for your visit.", "방문해 주셔서 감사합니다."),
    ("You are all most welcome.", "모두 진심으로 환영합니다."),
    ("Thank you for visiting Cutshion.", "쿳션을 방문해 주셔서 감사합니다."),
    ("Thank you all for coming.", "모두 와 주셔서 감사합니다."),
    ("Thank you for making the trip together.", "함께 귀한 걸음 해 주셔서 감사합니다."),
]
THANKS_GROUP_ROOM = [t for t in THANKS_GROUP if "환영" not in t[1]] + [
    ("I am glad to meet you all like this.", "이렇게 뵙게 되어 기쁩니다.")]

# ---------- goodbyes ----------
FAREWELL = [   # every goodbye starts with one of these, 안녕히 가세요 most often (owner, 2026-12-17; _open_weight)
    ("Goodbye.", "안녕히 가세요."),
    ("Please take care.", "조심히 가세요."),
    ("Please go safely.", "살펴 가세요."),
]   # 조심히 들어가십시오 / 안녕히 돌아가십시오 only at the end (FAREWELL_END): said first, the talk went on after the
    # send-off (review, 2026-12-17)
FAREWELL_END = []   # no goodbye said again at the end: every goodbye starts with one (forms with it are empty)
THANKS_BYE = [
    ("Thank you for coming today.", "오늘 와 주셔서 감사합니다."),
    ("Thank you sincerely for visiting Cutshion.", "쿳션을 방문해 주셔서 진심으로 감사드립니다."),
    ("Thank you for making the trip.", "귀한 걸음 해 주셔서 감사합니다."),
    ("Thank you for taking the time on such a busy day.", "바쁘신 중에 시간 내 주셔서 감사합니다."),
    ("Thank you for being with us.", "함께해 주셔서 감사합니다."),
    ("It was a pleasure to meet you.", "만나 뵙게 되어 반가웠습니다."),
    ("Thank you so much for coming.", "와 주셔서 정말 감사했습니다."),
    ("Thank you for your visit.", "방문해 주셔서 감사합니다."),
    ("Thank you for your interest in Cutshion.", "저희 쿳션에 관심을 가져 주셔서 감사합니다."),
    ("Thank you for your precious time.", "소중한 시간 내 주셔서 감사합니다."),
    ("Thank you for stopping by.", "들러 주셔서 감사합니다."),
    ("Thank you for coming like this.", "이렇게 와 주셔서 감사합니다."),
    ("Thank you kindly for your visit.", "방문해 주셔서 고맙습니다."),
    ("It was good to see you today.", "오늘 뵙게 되어 반가웠습니다."),
    ("Thank you for spending time with us.", "저희와 함께 시간 보내 주셔서 감사합니다."),
]
WISH_BYE = [
    ("Have a good rest of the day.", "남은 하루도 잘 보내십시오."),
    ("I wish you good health and happiness.", "늘 건강하시고 행복하시길 바랍니다."),
    ("I wish you all the best.", "좋은 일만 가득하시길 바랍니다."),
    ("I hope the rest of your plans go well.", "남은 일정도 잘 마무리하시길 바랍니다."),
    ("I hope you have a comfortable trip back.", "돌아가시는 길 편안하시길 바랍니다."),
    ("Have a comfortable day.", "편안한 하루 보내십시오."),
    ("I hope today was a meaningful visit.", "오늘 방문이 뜻깊은 시간이 되었기를 바랍니다."),
    ("Have a wonderful day.", "즐거운 하루 보내십시오."),
    ("Have a good day.", "좋은 하루 보내십시오."),
    ("I wish you a happy day.", "행복한 하루 보내십시오."),
    ("Enjoy the rest of your time.", "남은 시간도 즐겁게 보내십시오."),
]
WISH_BYE_EVENING = [("Have a relaxing evening.", "편안한 저녁 보내십시오."),
                    ("Have a pleasant evening.", "즐거운 저녁 보내십시오.")]
AGAIN_BYE = [
    ("We look forward to seeing you again.", "다음에 또 뵙기를 기다리겠습니다."),
    ("Please drop by again any time.", "언제든 다시 들러 주십시오."),
    ("See you again next time.", "다음에 또 뵙겠습니다."),
    ("We will always be glad to welcome you again.", "언제든 다시 오시면 반갑게 맞이하겠습니다."),
    ("I hope to see you again soon.", "곧 다시 뵙기를 바랍니다."),
    ("Please visit us again.", "다음에 또 방문해 주십시오."),
]
FAREWELL_GROUP = [
    ("{who}, goodbye.", "{who}, 안녕히 가세요."),
    ("{who}, please take care.", "{who}, 조심히 가세요."),
    ("{who}, please go safely.", "{who}, 살펴 가세요."),
]
THANKS_BYE_GROUP = [
    ("Thank you for coming together.", "함께 와 주셔서 감사합니다."),
    ("Thank you for your visit.", "방문해 주셔서 감사합니다."),
    ("Thank you sincerely for visiting Cutshion.", "쿳션을 방문해 주셔서 진심으로 감사드립니다."),
    ("Thank you for making the trip.", "귀한 걸음 해 주셔서 감사합니다."),
    ("It was a pleasure to meet you all.", "만나 뵙게 되어 반가웠습니다."),
    ("Thank you all for coming.", "모두 와 주셔서 감사합니다."),
    ("Thank you for being with us.", "함께해 주셔서 감사합니다."),
]

# ---------- the rules ----------
STEMS = [re.compile(p) for p in (
    r"반[갑가]|기쁩", r"감사", r"뵙|뵈", r"돌아가|살펴 가|조심히", r"저는", r"제가|제 ", r"답해|답을", r"둘러|구경",
    r"마음껏|기꺼이", r"환영", r"쿳션", r"루미(?!야)", r"손님", r"안내", r"궁금", r"도와|도움", r"말씀", r"편[하안히]",
    r"언제든", r"오늘", r"하루", r"시간", r"진심", r"정말", r"와 주|오신|방문|걸음|들러|오시", r"모두", r"함께", r"보내",
    r"필요", r"찾으", r"혹시", r"인사", r"좋은", r"즐거", r"다음에", r"어서", r"주십시오", r"이렇게")]
GREETING_WORDS = re.compile(r"안녕하십니까|안녕하세요|어서 (?:들어)?오(?:십시오|세요)|반갑습니다|좋은 아침입니다|"
                            r"안녕히 (?:가|돌아가)|살펴 가|조심히 (?:들어)?가")
OPENER = re.compile(r"^(?:(?:두 분|세 분|여러분), )?(?:어서 오세요|안녕하세요|안녕히 가세요|조심히 가세요|살펴 가세요)\. ?")
# the greeting that starts a line, in 해요체 (owner, 2026-12-17): the rest of the line is 합쇼체
HAPSYO = re.compile(r"(?:니다|니까|시오)(?:, (?:손님|두 분|세 분|여러분))?[.?!]$")   # the address may follow
NEVER = ("고객님", "찾아 주", "먼 길", "처음 뵙겠습니다", "길 안내", "장소", "당신")
ASKS = re.compile(r"[?？]\s*$|말씀해 주|말씀하세요|불러 주|물어봐 주|물어보십시오|질문해 주|여쭤봐 주|말씀 걸어|"
                  r"도와드리겠습니다|답해 드리겠습니다|알려 드리겠습니다|말씀만 해 주|돕겠습니다")   # a plain offer invites too
OFFERS = re.compile(r"도와드|도움|안내해|안내를|안내 드|답해 드|풀어 드|알려 드|대화할 수|무엇이든")


def sentences(ko):
    return [s.strip() for s in re.findall(r"[^.?!]+[.?!]", ko)]


def syllables(ko):
    return len(re.findall(r"[가-힣]", ko))


def speech_s(text):
    """Seconds the voice takes to say `text` (SYLLABLES_PER_S, PAUSE_S between sentences; measured)."""
    n = syllables(text)
    pauses = PAUSE_S * max(0, len(re.findall(r"[.?!]", text)) - 1)
    return (n / SYLLABLES_PER_S if n else len(text.split()) / WORDS_PER_S) + pauses


def asks(ko):
    """A sentence of the line is a question or asks to be told or called: the guest is invited to answer."""
    return any(ASKS.search(s) for s in sentences(ko))


def promises(ko):
    return asks(ko) or bool(OFFERS.search(ko))


def problems(ko, span=None):
    """Why the Korean line `ko` may not be said ([] when it may)."""
    whole, ko = ko, OPENER.sub("", ko)       # the rules below are for the 합쇼체 body
    out, ss = [], sentences(ko)
    if "".join(ss).replace(" ", "") != ko.replace(" ", ""):
        out.append("a piece without an ending")
    out += [f"not 합쇼체: {s}" for s in ss if not HAPSYO.search(s)]
    out += [f"never: {w}" for w in NEVER if w in ko]
    if re.search(r"요(?=[\s,.!?'\"]|$)", ko.replace("필요", "")):
        out.append("해요체")
    out += [f"twice: {p.pattern}" for p in STEMS if len(p.findall(ko)) > 1]
    if re.search(r"[?？]\W*$|(?:니까|까요)\W*$", ko):   # a plain offer ends every greeting (owner, 2026-12-17); a
        # short question before it ("혹시 찾으시는 것이 있으십니까?") is fine
        out.append("a question")
    if len(GREETING_WORDS.findall(whole)) > 1:
        out.append("two greeting words")
    if span and not span[0] <= speech_s(whole) <= span[1]:
        out.append(f"{speech_s(whole):.1f} s")
    return out


def unaddressed(pair):
    """(en, ko) without the address 손님 / "dear guest" (owner, 2026-12-17: the staff and others who are not guests hear
    every line too): "어서 오십시오, 손님." -> "어서 오십시오.", "손님, 반갑습니다." -> "반갑습니다."; groups keep
    두 분 / 세 분 / 여러분."""
    e, k = pair
    k = re.sub(r",\s*손님(?=[,.?!])", "", k)
    k = re.sub(r"(^|(?<=[.?!] ))손님,\s*", "", k)
    e = re.sub(r",\s*dear guest(?=[,.?!])", "", e)
    e = re.sub(r"(^|(?<=[.?!] ))[Dd]ear guest,\s*(\w)", lambda m: m.group(1) + m.group(2).upper(), e)
    return e, k


def unaddressed_all(pairs):
    """unaddressed() of each pair, each line once (two parts that differed only by where 손님 stood become one)."""
    return list(dict.fromkeys(unaddressed(p) for p in pairs))


def _join(parts):
    """One line of the parts: the English of a FUSED intro goes on in the same sentence."""
    en, ko = [], []
    for i, (e, k) in enumerate(parts):
        if i and en[-1].endswith(", and"):
            e = e[:1].lower() + e[1:]
        en.append(e)
        ko.append(k)
    return " ".join(en), " ".join(ko)


def _fill(parts, n):
    we, wk = WHO_GROUP[min(n, 4)]
    filled = [(e.replace("{who}", we), k.replace("{who}", wk)) for e, k in parts]
    return [(e[:1].upper() + e[1:], k) for e, k in filled]


# ---------- people already in the room (owner, 2026-12-17): short warm words to the moment, not the introduction ----------
# room (a hello to someone coming toward Lumi), roam (someone looking around), waved (someone waved first) and
# group_room_n: asking after them, an offer, an invitation to ask, "혹시 찾으시는 ...": mostly no 안녕하세요 (at most
# about 1 in 4) and rarely who Lumi is (about 1 in 10, ROOM_FORM_W); a short question may come first, the line ends
# on a plain offer.
ROOM_TALK_S = (2.5, 9.5)
HELLO_R = [("Hello.", "안녕하세요.")]
CARE_R = [
    ("How is your day going?", "오늘 하루 잘 보내고 계십니까?"),
    ("I hope you are having a good day.", "오늘도 좋은 하루 보내고 계시길 바랍니다."),
    ("Please look around at your ease.", "편하게 둘러보십시오."),
    ("Please take your time looking around.", "천천히 둘러보십시오."),
    ("Are you enjoying your time here?", "즐거운 시간 보내고 계십니까?"),
    ("Is everything comfortable for you?", "불편하신 점은 없으십니까?"),
    ("Are you looking for something?", "혹시 찾으시는 것이 있으십니까?"),
    ("Do you need any help?", "혹시 도움이 필요하십니까?"),
    ("Please feel free to look around Cutshion's office.", "쿳션 사무실을 편하게 둘러보십시오."),
    ("I hope you are having a pleasant time.", "즐거운 시간 보내고 계시길 바랍니다."),
]
OFFER_R = [
    ("If you are looking for something, I will help you.", "혹시 찾으시는 것이 있으시면 제가 도와드리겠습니다."),
    ("If you have any questions, please feel free to ask me.", "궁금하신 점이 있으시면 편하게 물어봐 주십시오."),
    ("If you need help, please tell me any time.", "도움이 필요하시면 언제든 말씀해 주십시오."),
    ("If you need anything, please call me.", "필요하신 것이 있으시면 불러 주십시오."),
    ("If you need help, please call me.", "혹시 도움이 필요하시면 저를 불러 주십시오."),
    ("Please tell me anything you would like to know.", "궁금하신 것은 무엇이든 말씀해 주십시오."),
    ("If you need me, please call me any time.", "필요하시면 언제든 저를 불러 주십시오."),
    ("If you have a question, please tell me.", "혹시 궁금하신 점이 있으시면 말씀해 주십시오."),
    ("If there is anything I can do, please feel free to tell me.", "제가 도와드릴 일이 있으면 편하게 말씀해 주십시오."),
    ("If you are curious about Cutshion, I will tell you.", "쿳션에 대해 궁금하신 점이 있으시면 제가 알려 드리겠습니다."),
    ("If you have a question, please feel free to tell me any time.", "질문이 있으시면 언제든 편하게 말씀해 주십시오."),
    ("Please feel free to ask me anything.", "무엇이든 편하게 물어봐 주십시오."),
    ("I am close by, so please call me if you need me.", "제가 가까이 있으니 필요하시면 불러 주십시오."),
    ("Just call me and I will help you.", "언제든 불러 주시면 도와드리겠습니다."),
    ("Please feel free to ask me your questions.", "궁금하신 점은 저에게 편하게 물어봐 주십시오."),
    ("If you need anything, I will help you.", "필요하신 것이 있으시면 제가 도와드리겠습니다."),
]
QUIET_R = [
    ("I hope you have a pleasant time.", "즐거운 시간 보내시길 바랍니다."),
    ("I hope you enjoy the rest of your visit.", "남은 방문도 즐겁게 보내시길 바랍니다."),
    ("Have a good time here.", "좋은 시간 보내십시오."),
    ("Please make yourself comfortable.", "편히 머무르십시오."),
    ("Have a comfortable time.", "편안한 시간 보내십시오."),
    ("I hope the rest of your day goes well.", "남은 시간도 잘 보내시길 바랍니다."),
]
INTRO_R = [
    ("I'm Lumi, the guide robot here.", "저는 이곳의 안내 로봇 루미입니다."),
    ("I'm Lumi, Cutshion's robot.", "저는 쿳션의 로봇 루미입니다."),
    ("I'm Lumi, the guide robot.", "저는 안내 로봇 루미입니다."),
]
ROOM_FORM_W = {"room": (2.0, 5.0, 0.8, 0.6, 0.8), "roam": (2.0, 5.0, 0.8, 0.6, 0.8, 2.0),
               "waved": (3.0, 3.0, 1.0, 0.6)}   # by form (_room_forms): 안녕하세요 about 1 in 6, the intro 1 in 10


def _room_kind(kind):
    return kind in ("room", "roam", "waved") or kind.startswith("group_room_")


def _room_forms(kind, talk):
    """The part lists of a room kind (ROOM_FORM_W gives each form its share)."""
    offer = OFFER_R if talk else QUIET_R
    if kind == "waved":
        forms = [[THANKS_WAVED, offer], [THANKS_WAVED, CARE_R, offer], [HELLO_R, THANKS_WAVED, offer],
                 [THANKS_WAVED, INTRO_R, offer]]
    else:
        forms = [[offer], [CARE_R, offer], [HELLO_R, CARE_R, offer], [HELLO_R, offer], [INTRO_R, offer]]
        if kind == "roam":
            forms.append([[(e[7:] if e.startswith("Hello. ") else e, k) for e, k in _look_tail(LOOK_STEM, talk)]])
    if kind.startswith("group_room_"):            # the same words to a group: "두 분, 혹시 ..." / "여러분, 안녕하세요."
        n = int(kind.rsplit("_", 1)[1])
        forms = [[_fill([(f"{{who}}, {e[:1].lower() + e[1:]}", f"{{who}}, {k}") for e, k in f[0]], n)] + f[1:]
                 for f in forms]
    return forms


def _form_weight(kind, form):
    w = ROOM_FORM_W.get("room" if kind.startswith("group_room_") else kind)
    return w[form] if w and form < len(w) else 1.0


def _forms(kind, talk, period):
    """The part lists of `kind`: each a list of slots, each slot a list of (en, ko) parts."""
    if _room_kind(kind):
        return _room_forms(kind, talk)
    offer = OFFER if talk else QUIET
    intro = INTRO + (INTRO_ABLE if talk else [])
    fused = [[FUSED, OFFER_IF]] if talk else []
    if kind in ("welcome", "room", "wave", "waved"):
        if kind == "welcome":
            opens, thanks = OPEN_DOOR, THANKS_ANY + THANKS_WELCOME
            offer = offer + (OFFER_DOOR if talk else QUIET_DOOR)
            if period in ("early", "morning"):
                opens = opens + OPEN_MORNING
            if THANKS_TIMED.get(period):
                thanks = thanks + THANKS_TIMED[period]
        elif kind == "room":
            opens, thanks = OPEN_ROOM, THANKS_ANY + THANKS_ROOM
        elif kind == "wave":
            opens, thanks = OPEN_ROOM, THANKS_ANY + THANKS_ROOM + THANKS_WAVE
        else:
            opens, thanks = OPEN_ROOM, THANKS_WAVED
        forms = [[opens, thanks, intro, offer], [opens, intro, offer]]
        return forms + [[opens, thanks] + f for f in fused] + [[opens] + f for f in fused]
    if kind.startswith("group_bye_"):
        n = int(kind.rsplit("_", 1)[1])
        thanks = [t for t in THANKS_BYE_GROUP if n > 2 or "모두" not in t[1]]
        addressed = _fill([(f"{{who}}, {e[:1].lower() + e[1:]}", f"{{who}}, {k}") for e, k in thanks], n)
        addressed = [(e[:1].upper() + e[1:], k) for e, k in addressed]
        return [[_fill(FAREWELL_GROUP, n), thanks, WISH_BYE + AGAIN_BYE],
                [_fill(FAREWELL_GROUP, n), thanks, WISH_BYE, AGAIN_BYE],
                [addressed, WISH_BYE + AGAIN_BYE, FAREWELL_END]]
    if kind.startswith("group"):           # group_2 / group_room_3 ...
        n = int(kind.rsplit("_", 1)[1])
        opens = _fill([o for o in OPEN_GROUP if "어서" not in o[1]] if "room" in kind else OPEN_GROUP, n)
        thanks = THANKS_GROUP_ROOM if "room" in kind else THANKS_GROUP
        if n == 2:                         # "두 분, ... 모두 와 주셔서": 모두 for two, cut off by a comma (review)
            thanks = [t for t in thanks if "모두" not in t[1]]
        return [[opens, thanks, intro, offer], [opens, intro, offer]] + \
            [[opens, thanks] + f for f in fused] + [[opens] + f for f in fused]
    if kind == "roam":                     # someone looking around: a greeting, (who Lumi is,) look around and an offer
        tail = _look_tail(LOOK_STEM, talk)  # in one sentence ("천천히 둘러보시고, ... 물어봐 주십시오."; review)
        return [[OPEN_ROOM, tail], [OPEN_ROOM, intro, tail]]
    if kind == "bye":
        wish = WISH_BYE + (WISH_BYE_EVENING if period in ("evening", "late") else [])
        addressed = [(f"Dear guest, {e[:1].lower() + e[1:]}", f"손님, {k}") for e, k in THANKS_BYE]
        return [[FAREWELL, THANKS_BYE, wish], [FAREWELL, THANKS_BYE, AGAIN_BYE],
                [FAREWELL, THANKS_BYE, wish, AGAIN_BYE], [addressed, wish, FAREWELL_END],
                [addressed, AGAIN_BYE, FAREWELL_END]]
    raise KeyError(kind)


# ---------- an event: 쿳션's 입주식 (owner, 2026-12-17) ----------
# While an event is on, every welcome, hello, wave reply and goodbye is said from its own bank (pick swaps the kind):
# a host's welcome first (thanks for coming in the busy year-end, welcome to the new office and the ceremony), then who
# Lumi is and an offer; the goodbye thanks for the congratulations and wishes a good year-end and new year. On from EVENT["from"] to EVENT["until"] (KST dates), unless
# EVENT_OFF exists (touch data/event_off to turn it off at once, no restart) or EVENT_FORCE says otherwise (tests).
EVENT = {"name": "입주식", "from": "2026-12-17", "until": "2026-12-31"}
EVENT_OFF = pathlib.Path(__file__).resolve().parents[1] / "data" / "event_off"
EVENT_FORCE = None           # True / False: on / off whatever the date (tests); None: by the dates and EVENT_OFF
EVENT_S = (7.5, 13.0)        # s an event welcome runs (owner: 8-12 s; the host's welcome comes first, so a little more)
EVENT_BYE_S = (6.0, 12.0)
KST_S = 9 * 3600


def event_on(now=None):
    """The event bank is used now: EVENT_FORCE, else EVENT's KST dates and no EVENT_OFF file."""
    if EVENT_FORCE is not None:
        return EVENT_FORCE
    day = time.strftime("%Y-%m-%d", time.gmtime((time.time() if now is None else now) + KST_S))
    return EVENT["from"] <= day <= EVENT["until"] and not EVENT_OFF.exists()


def event_fact(now=None):
    """What the talk's model is told while the event is on ("" when off): today is the 입주식, nothing invented."""
    if not event_on(now):
        return ""
    return ("\n(Today is Cutshion's move-in ceremony, 입주식: Cutshion recently bought this office and moved in, and "
            "guests have come to celebrate. Welcome and thank them warmly when it fits. You do not know the programme, "
            "the times, the food, the floors, parking, restrooms or who is coming: never guess them. Answer what you "
            "do know (the company, yourself, that today is the 입주식). Only when you cannot answer a question about the "
            "event or the office (a fact you don't have), say in Korean that you don't know it exactly, then: "
            "직원에게 문의해 주시면 안내해 드리겠습니다. Use those words, not \"물어봐 주세요\".)\n")


OPEN_EVENT = [o for o in OPEN_DOOR if "들어오" not in o[1]]   # review: "어서 들어오십시오" orders a guest already in
OPEN_EVENT_ROOM = OPEN_ROOM                                  # in the room, a hello or a wave: no 어서
THANKS_EVENT = [
    ("Thank you for coming in this busy year-end.", "바쁘신 연말에도 와 주셔서 감사합니다."),
    ("Thank you for making the trip at the year-end.", "연말에 귀한 걸음 해 주셔서 감사합니다."),
    ("Thank you for honouring us with your visit on such a busy day.", "바쁘신 중에도 왕림해 주셔서 감사합니다."),
    ("Thank you for coming to celebrate with us.", "이렇게 축하하러 와 주셔서 감사합니다."),
    ("Thank you sincerely for coming in this busy year-end.", "바쁘신 연말에도 와 주셔서 진심으로 감사드립니다."),
    ("Thank you for coming despite the busy end of the year.", "한 해 마무리로 바쁘실 텐데 이렇게 와 주셔서 감사합니다."),
    ("Thank you for making the trip to celebrate with us.", "오늘 축하하러 귀한 걸음 해 주셔서 감사합니다."),
]
WELCOME_EVENT = [
    ("Welcome to Cutshion's move-in ceremony.", "쿳션 입주식에 오신 것을 환영합니다."),
    ("Welcome to Cutshion's new office.", "쿳션의 새 사무실에 오신 것을 환영합니다."),
    ("A warm welcome to our move-in ceremony.", "저희 입주식에 오신 것을 진심으로 환영합니다."),
    ("Welcome to the new home of Cutshion.", "쿳션의 새 보금자리에 오신 것을 환영합니다."),
]
THANKS_WELCOME_EVENT = [   # the thanks and the event in one sentence
    ("Thank you for coming to Cutshion's move-in ceremony in this busy year-end.", "바쁘신 연말에도 쿳션 입주식에 와 주셔서 감사합니다."),
    ("Thank you for honouring our move-in ceremony on such a busy day.", "바쁘신 중에도 저희 입주식에 왕림해 주셔서 감사합니다."),
    ("Thank you for coming all the way to Cutshion's new office at the year-end.", "연말에 쿳션의 새 사무실까지 와 주셔서 감사합니다."),
    ("Thank you for coming to celebrate Cutshion's new start.", "쿳션의 새 사무실 입주를 축하하러 와 주셔서 감사합니다."),
    ("Thank you for gracing our move-in ceremony.", "귀한 걸음으로 저희 입주식을 빛내 주셔서 감사합니다."),
]
INTRO_EVENT = [(e, k) for e, k in INTRO if syllables(k) <= 14] + [
    ("I'm Lumi, Cutshion's robot, welcoming everyone today.", "저는 오늘 오시는 분들을 맞이하는 로봇 루미입니다."),
]
OFFER_EVENT = [o for o in OFFER if syllables(o[1]) <= 16] + [
    ("Please look around at your ease, and ask me anything.", "편히 둘러보시고, 궁금하신 점은 언제든 물어봐 주십시오."),
]
QUIET_EVENT = [
    ("I hope you have a lovely time today.", "오늘 즐거운 시간 보내시길 바랍니다."),
    ("Please look around at your ease.", "편히 둘러보십시오."),
    ("I hope you enjoy the day with us.", "저희와 함께 즐거운 시간 보내시길 바랍니다."),
]
LOOK_EVENT = [
    ("Please take your time and look around our new office.", "새 사무실을 천천히 둘러보십시오."),
    ("Please look around Cutshion's new office at your ease.", "쿳션의 새 사무실을 편하게 둘러보십시오."),
    ("Please feel free to look around our new home.", "새 보금자리를 마음껏 둘러보십시오."),
    ("Please take your time and look around.", "천천히 둘러보십시오."),
    ("Please look around at your ease.", "편하게 둘러보십시오."),
    ("Please take a relaxed look around our new office.", "새 사무실을 여유롭게 둘러보십시오."),
]
OPEN_EVENT_GROUP = OPEN_GROUP
OPEN_EVENT_GROUP_ROOM = [o for o in OPEN_GROUP if "어서" not in o[1]]
THANKS_EVENT_GROUP = [
    ("Thank you for coming together in this busy year-end.", "바쁘신 연말에도 함께 와 주셔서 감사합니다."),
    ("Thank you for coming to celebrate with us.", "이렇게 축하하러 와 주셔서 감사합니다."),
    ("Thank you for making the trip to celebrate with us.", "오늘 축하하러 귀한 걸음 해 주셔서 감사합니다."),
    ("Thank you all for coming at the year-end.", "연말에 모두 와 주셔서 감사합니다."),
]
THANKS_EVENT_BYE = [
    ("Thank you for coming to our move-in ceremony today.", "오늘 입주식에 와 주셔서 감사합니다."),
    ("Thank you for coming to celebrate in this busy year-end.", "바쁘신 연말에도 축하하러 와 주셔서 감사합니다."),
    ("Thank you for honouring the day with your presence.", "귀한 걸음으로 자리를 빛내 주셔서 감사합니다."),
    ("Thank you sincerely for celebrating with us today.", "오늘 함께 축하해 주셔서 진심으로 감사드립니다."),
    ("We will not forget your congratulations and support.", "오늘 주신 축하와 응원을 잊지 않겠습니다."),
    ("Your congratulations today gave us great strength.", "오늘 축하해 주셔서 큰 힘이 되었습니다."),
]
WISH_EVENT_BYE = [
    ("Wrap up the year well, and happy new year.", "연말 잘 마무리하시고 새해 복 많이 받으십시오."),
    ("I hope you round off the year well.", "올 한 해 잘 마무리하시길 바랍니다."),
    ("Happy new year to you.", "새해 복 많이 받으십시오."),
    ("Have a warm year-end.", "따뜻한 연말 보내십시오."),
    ("I wish you health and all the best in the new year.", "새해에도 건강하시고 좋은 일만 가득하시길 바랍니다."),
]
AGAIN_EVENT_BYE = AGAIN_BYE + [("We look forward to seeing you again at our new office.",
                                "새 사무실에서 또 뵙기를 기다리겠습니다.")]
# The event lines only for those who come in from outside through the door and for goodbyes: people already in the
# room (room hello, wave, waved, looking around), mostly the staff, get the everyday lines (owner, 2026-12-17).
EVENT_KIND = {"welcome": "event_welcome", "bye": "event_bye",
              **{f"group_{n}": f"event_group_{n}" for n in (2, 3, 4)},
              **{f"group_bye_{n}": f"event_group_bye_{n}" for n in (2, 3, 4)}}


def _event_forms(kind, talk):
    offer = OFFER_EVENT if talk else QUIET_EVENT
    intro = INTRO_EVENT if talk else [i for i in INTRO_EVENT if not OFFERS.search(i[1])]
    if kind in ("event_welcome", "event_room"):   # the host welcomes first, then thanks (review: not thanks first)
        opens = OPEN_EVENT if kind == "event_welcome" else OPEN_EVENT_ROOM
        return [[opens, THANKS_EVENT, intro, offer], [opens, WELCOME_EVENT, intro, offer],
                [opens, THANKS_WELCOME_EVENT, intro, offer]]
    if kind == "event_waved":                      # someone waved first: thank the wave, then the event
        return [[OPEN_EVENT_ROOM, THANKS_WAVED, WELCOME_EVENT, intro, offer], [OPEN_EVENT_ROOM, THANKS_WAVED, intro, offer]]
    if kind == "event_roam":
        tail = _look_tail(LOOK_STEM_EVENT, talk)
        return [[OPEN_ROOM, tail], [OPEN_ROOM, THANKS_EVENT, tail], [OPEN_ROOM, intro, tail]]
    if kind.startswith("event_group_bye_"):
        n = int(kind.rsplit("_", 1)[1])
        thanks = THANKS_EVENT_BYE
        addressed = _fill([(f"{{who}}, {e[:1].lower() + e[1:]}", f"{{who}}, {k}") for e, k in thanks], n)
        return [[_fill(FAREWELL_GROUP, n), thanks, WISH_EVENT_BYE], [_fill(FAREWELL_GROUP, n), thanks, WISH_EVENT_BYE,
                                                                     AGAIN_EVENT_BYE],
                [addressed, WISH_EVENT_BYE, FAREWELL_END]]
    if kind.startswith("event_group_"):
        n = int(kind.rsplit("_", 1)[1])
        opens = _fill(OPEN_EVENT_GROUP_ROOM if kind.startswith("event_group_room_") else OPEN_EVENT_GROUP, n)
        thanks = [t for t in THANKS_EVENT_GROUP if n > 2 or "모두" not in t[1]]
        return [[opens, thanks, intro, offer], [opens, WELCOME_EVENT, intro, offer],
                [opens, THANKS_WELCOME_EVENT, intro, offer]]
    if kind == "event_bye":
        addressed = [(f"Dear guest, {e[:1].lower() + e[1:]}", f"손님, {k}") for e, k in THANKS_EVENT_BYE]
        return [[FAREWELL, THANKS_EVENT_BYE, WISH_EVENT_BYE], [FAREWELL, THANKS_EVENT_BYE, WISH_EVENT_BYE, AGAIN_EVENT_BYE],
                [addressed, WISH_EVENT_BYE, FAREWELL_END], [addressed, WISH_EVENT_BYE, AGAIN_EVENT_BYE, FAREWELL_END]]
    raise KeyError(kind)


def span(kind):
    if _room_kind(kind):
        return ROOM_TALK_S
    if kind.endswith("roam"):
        return EVENT_ROAM_S if kind.startswith("event") else ROAM_S
    if kind.startswith("event"):
        return EVENT_BYE_S if "bye" in kind else EVENT_S
    return BYE_S if "bye" in kind else GROUP_S if kind.startswith("group") else WELCOME_S


_banks = {}


def _event_twice(ko):
    """An event line says 연말 once and ends one sentence in a wish (바랍니다 / 기다리겠습니다) at most (review)."""
    return ko.count("연말") > 1 or len(re.findall(r"바랍니다|기다리겠습니다", ko)) > 1


def bank(kind, talk=True, period=None):
    """Every line of `kind` ([(en, ko)], and the parts of each) that passes the rules; built once, then kept."""
    if "bye" in kind:                      # a goodbye knows only the evening (its wishes) from the rest of the day
        period = "evening" if period in ("evening", "late") else None
    key = (kind, talk, period)
    if key not in _banks:
        out, seen, lo, hi = [], set(), *span(kind)
        forms = _event_forms(kind, talk) if kind.startswith("event") else _forms(kind, talk, period)
        forms = [[unaddressed_all(slot) for slot in form] for form in forms]   # no 손님 in any line (owner, 2026-12-17)
        for i, form in enumerate(forms):
            for parts in itertools.product(*form):
                syl = sum(syllables(p[1]) for p in parts) / SYLLABLES_PER_S + PAUSE_S * (len(parts) - 1)
                if not lo - 1 <= syl <= hi + 1:   # far too short or long: not worth the rules
                    continue
                en, ko = _join(parts)
                if ko in seen or problems(ko, span(kind)) or (kind.startswith("event") and _event_twice(ko)):
                    continue
                if talk and kind not in ("bye",) and "bye" not in kind and not asks(ko):
                    continue                  # talk on: the welcome invites an answer (the reply window opens)
                if not talk and promises(ko):
                    continue
                seen.add(ko)
                out.append(((en, ko), parts, i))
        _banks[key] = out
    return _banks[key]


def lines(kind, talk=True, period=None):
    return [c[0] for c in bank(kind, talk, period)]


_recent = collections.defaultdict(lambda: collections.deque(maxlen=RECENT))
_parts = collections.deque(maxlen=PART_RECENT)        # the parts of the last lines, any kind
_opens = collections.deque(maxlen=1)                  # the opener of the last line: never twice in a row


def pick(kind, talk=True, period=None, rng=random):
    """One (English, Korean) line of `kind`: none of the last RECENT of that kind, no part (the opener first) of the
    last PART_RECENT lines said. Each form of the kind (with or without the thanks, fused or not) is as likely."""
    if kind in EVENT_KIND and event_on():   # the event's own lines while it is on (owner, 2026-12-17)
        kind, period = EVENT_KIND[kind], None
    every = bank(kind, talk, period)
    fresh = [c for c in every if c[0] not in _recent[kind]] or \
        [c for c in every if c[0] not in list(_recent[kind])[-(len(every) // 2):]] or every   # a small bank: the older half
    forms = sorted({c[2] for c in fresh})   # each form as often (the long, full ones too; a room kind by ROOM_FORM_W)
    form = rng.choices(forms, [_form_weight(kind, f) for f in forms])[0]
    every = [c for c in every if c[2] == form]
    used = {p for ps in _parts for p in ps}
    fresh = [c for c in fresh if c[2] == form]
    cands = [c for c in fresh if not used.intersection(c[1][1:])] or fresh or every   # the opener may come again:
    line, parts, _ = rng.choices(cands, [_open_weight(kind, c[1][0][1]) for c in cands])[0]   # two only (owner)
    _opens.append(parts[0])
    _recent[kind].append(line)
    _parts.append(set(parts[1:]))
    return line


def _open_weight(kind, opener):
    """How often a line with `opener` is picked: 안녕히 가세요 most often of the goodbyes, 어서 오세요 at the door and
    안녕하세요 in the room, the other one too (owner, 2026-12-17)."""
    if "bye" in kind:
        return 3.0 if "안녕히" in opener else 1.0
    door = kind in ("welcome", "event_welcome") or re.match(r"(?:event_)?group_\d", kind) is not None
    if "어서 오세요" in opener:
        return 2.0 if door else 1.0
    return 1.0 if door else 2.0


EVENT_KINDS = ("event_welcome", "event_room", "event_waved", "event_roam", "event_group_2", "event_group_3", "event_group_4",
               "event_group_room_2", "event_group_room_3", "event_group_room_4", "event_bye", "event_group_bye_2",
               "event_group_bye_3", "event_group_bye_4")
KINDS = ("welcome", "room", "wave", "waved", "roam", "group_2", "group_3", "group_4", "group_room_2", "group_room_4", "bye",
         "group_bye_2", "group_bye_3", "group_bye_4")


if __name__ == "__main__":
    import sys
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    for kind in KINDS:
        for talk in ((True,) if "bye" in kind else (True, False)):
            b = lines(kind, talk)
            print(f"\n== {kind}{'' if talk else ' (quiet)'}: {len(b)}")
            for en, ko in random.Random(7).sample(b, min(n, len(b))):
                print(f"  {speech_s(ko):4.1f}s  {ko}")

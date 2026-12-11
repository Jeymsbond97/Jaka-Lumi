"""What Lumi says at the door (tasks/wave_greet.py): the welcome for someone who comes in, the goodbye for someone who
leaves, and the lines for the staff who come and go (owner, 2026-12-11).

Each line is an (English, Korean) pair. Korean first: formal and warm (합쇼체, 해요체 where it sounds natural), to
손님 only (never 고객님), the company is 쿳션. Every line is put together from whole sentences, so each one ends
finished. No time of day in any of them except TIMED's openers, picked by the KST clock, and the staff's evening
goodbye. None of the last RECENT lines of a bank comes again (and no part of the last PART_RECENT).

    single_welcome()   GREET x INTRO x HELP: a greeting to the guest, a short self-introduction, an offer to help (a
                       call "루미야" or a short question), WELCOME_SYLLABLES at most: about 9 s
    group_welcome(n)   ONE shared line for n people, by n ("두 분", "세 분", "여러분"), one short help sentence at most
    neutral_welcome()  the count is unsure (two cameras, a late one of a group): no address, no number
    single_bye()       BYE_A x BYE_B;  group_bye(n);  neutral_bye()
    staff_line(case)   someone who came and went today (STAFF): no introduction, no thanks for the visit
    welcome(n, ...)    / goodbye(n, ...): what to say for n people at once

talk=False (only Welcome on, no conversation to answer): HELP_QUIET, help lines that promise nothing and ask nothing.
"""
import collections
import random
import re
import time

KST_S = 9 * 3600             # s; Korea's clock (no summer time), whatever the Thor's own time zone
EARLY_END = 9.5              # KST hour (9:30) before which "아침 일찍" (early morning) may be said
LATE_FROM = 19.0             # KST hour from which "늦은 저녁" (late evening) may be said
STAFF_DONE_FROM = 17.5       # KST hour (17:30) from which the staff leaving hear "오늘도 수고 많으셨습니다"
TIMED_SHARE = 0.25           # how often a single welcome opens with the time of day (owner: only by the clock)
RECENT = 20                  # lines of a bank said lately that are not said again (owner, 2026-12-11)
PART_RECENT = 4              # parts said lately that are not used again in the next lines
WELCOME_SYLLABLES = 40       # Korean syllables of a single welcome at most: about 9 s at SYLLABLES_PER_S (owner)
SYLLABLES_PER_S = 4.5        # Korean syllables the voice says a second (audio/mouth.py SPEED 0.92; estimate)
WORDS_PER_S = 2.5            # English words a second (estimate)
PAUSE_S = 0.3                # s between two sentences (estimate)

# ---------- one guest comes in: GREET + INTRO + HELP ----------
GREET = [
    ("Welcome, dear guest.", "어서 오십시오, 손님."),
    ("Welcome in, dear guest.", "어서 오세요, 손님."),
    ("Hello, dear guest.", "안녕하십니까, 손님."),
    ("Hello there, dear guest.", "안녕하세요, 손님."),
    ("Dear guest, welcome.", "손님, 어서 오십시오."),
    ("Dear guest, it is nice to see you.", "손님, 반갑습니다."),
    ("Welcome, dear guest. It is nice to see you.", "어서 오십시오, 손님. 반갑습니다."),
    ("Hello, dear guest. You are most welcome.", "안녕하십니까, 손님. 환영합니다."),
    ("Dear guest, welcome to Cutshion.", "손님, 쿳션에 오신 것을 환영합니다."),
    ("Welcome, dear guest. Thank you for visiting.", "어서 오세요, 손님. 찾아 주셔서 감사합니다."),
    ("Welcome, dear guest. Thank you for your visit.", "어서 오십시오, 손님. 방문해 주셔서 감사합니다."),
    ("Dear guest, a warm welcome to you.", "손님, 진심으로 환영합니다."),
    ("Please come in, dear guest.", "어서 들어오십시오, 손님."),
    ("Hello, dear guest. It is a pleasure to meet you.", "안녕하세요, 손님. 만나 뵙게 되어 반갑습니다."),
    ("Dear guest, I am glad to see you.", "손님, 이렇게 뵙게 되어 기쁩니다."),
    ("Dear guest, thank you for coming.", "손님, 와 주셔서 감사합니다."),
]

INTRO = [
    ("I'm Lumi.", "저는 루미입니다."),
    ("I'm Cutshion's robot, Lumi.", "저는 쿳션의 로봇 루미입니다."),
    ("I'm the assistant robot Lumi.", "저는 어시스턴트 로봇 루미입니다."),
    ("My name is Lumi.", "제 이름은 루미입니다."),
    ("I'm Lumi, Cutshion's assistant robot.", "저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("I'm Lumi, the robot of this office.", "저는 이곳의 로봇 루미입니다."),
    ("I'm a robot called Lumi.", "로봇 루미라고 합니다."),
    ("I'm Lumi, the robot who welcomes guests.", "저는 손님을 맞이하는 로봇 루미입니다."),
]

HELP = [   # talk on: Lumi answers a call or the answer to its question (the invite window, wave_greet.invite)
    ("If you need help, just say 'Lumi'.", "도움이 필요하시면 '루미야' 하고 불러 주십시오."),
    ("If you need anything, just call 'Lumi'.", "필요하신 것이 있으면 '루미야' 하고 불러 주십시오."),
    ("For any question, just call 'Lumi'.", "궁금하신 점은 '루미야' 하고 불러 주십시오."),
    ("Whenever you need help, just say 'Lumi'.", "도움이 필요하시면 '루미야' 하고 불러 주세요."),
    ("How may I help you?", "무엇을 도와드릴까요?"),
    ("Is there anything I can do for you?", "도와드릴 일이 있으신가요?"),
    ("Are you looking for someone?", "찾으시는 분이 계신가요?"),
    ("Do you have any questions?", "궁금하신 점이 있으신가요?"),
]
HELP_QUIET = [   # talk off (only Welcome): no promise, no question, nobody would answer (owner review, 2026-12-11)
    ("Have a pleasant time here.", "편안한 시간 보내십시오."),
    ("Have a good time.", "좋은 시간 되십시오."),
    ("I hope you have a pleasant visit.", "편안한 방문 되십시오."),
    ("Have a good day.", "좋은 하루 보내십시오."),
    ("I hope you enjoy your time here.", "즐거운 시간 되시길 바랍니다."),
    ("Please make yourself comfortable.", "편히 계십시오."),
]

# openers by the KST clock (period): said in place of GREET now and then (TIMED_SHARE)
TIMED = {
    "morning": [
        ("Good morning, dear guest.", "좋은 아침입니다, 손님."),
        ("Good morning, dear guest. Welcome.", "좋은 아침입니다, 손님. 어서 오십시오."),
        ("Good morning, dear guest. You are most welcome.", "좋은 아침입니다, 손님. 환영합니다."),
    ],
    "lunch": [
        ("Welcome, dear guest. Thank you for coming at lunchtime.", "어서 오세요, 손님. 점심시간에 찾아 주셔서 감사합니다."),
        ("Hello, dear guest. Thank you for visiting over lunch.", "안녕하십니까, 손님. 점심시간에 들러 주셔서 감사합니다."),
    ],
    "afternoon": [
        ("Good afternoon, dear guest. Thank you for coming.", "안녕하십니까, 손님. 오후에 찾아 주셔서 감사합니다."),
        ("Good afternoon, dear guest. Welcome.", "어서 오세요, 손님. 오후에 와 주셔서 감사합니다."),
    ],
    "evening": [
        ("Good evening, dear guest. Thank you for coming.", "안녕하십니까, 손님. 저녁 시간에 찾아 주셔서 감사합니다."),
        ("Good evening, dear guest. Welcome.", "어서 오세요, 손님. 저녁에 와 주셔서 감사합니다."),
    ],
}
TIMED["early"] = TIMED["morning"] + [   # before EARLY_END only (owner, 2026-12-11)
    ("Good morning, dear guest. Thank you for coming so early.", "안녕하십니까, 손님. 아침 일찍 와 주셔서 감사합니다.")]
TIMED["late"] = TIMED["evening"] + [    # from LATE_FROM on only
    ("Good evening, dear guest. Thank you for coming so late.", "어서 오세요, 손님. 늦은 저녁에 와 주셔서 감사합니다.")]
TIME_WORDS = ("아침", "오전", "점심", "오후", "저녁", "밤", "새벽", "morning", "afternoon", "evening", "lunch",
              "night", "tonight")

# ---------- the count is unsure: no address, no number (owner review, 2026-12-11) ----------
NEUTRAL_GREET = [
    ("Welcome, you are most welcome.", "어서 오십시오, 환영합니다."),
    ("Welcome in, it is nice to see you.", "어서 오세요, 반갑습니다."),
    ("Hello, and welcome.", "안녕하십니까, 어서 오십시오."),
    ("Welcome to Cutshion.", "쿳션에 오신 것을 환영합니다."),
    ("Hello, thank you for visiting.", "안녕하세요, 찾아 주셔서 감사합니다."),
    ("Welcome, thank you for coming.", "어서 오십시오, 와 주셔서 감사합니다."),
]
NEUTRAL_SHORT = [   # one more coming in just after a welcome (a late one of a group): a short word, no address
    ("Welcome, you are most welcome.", "어서 오십시오, 환영합니다."),
    ("Welcome in, it is nice to see you.", "어서 오세요, 반갑습니다."),
    ("Welcome, please come in.", "어서 들어오십시오."),
    ("You are most welcome.", "환영합니다, 어서 오십시오."),
    ("Hello, welcome in.", "안녕하세요, 어서 오세요."),
    ("Welcome, thank you for coming.", "어서 오십시오, 와 주셔서 감사합니다."),
]
CHAT_WELCOME = [("Welcome.", "어서 오십시오.")]   # someone comes in while Lumi talks with someone else: between its
                                                # sentences, nothing more (owner review, 2026-12-11)
NEUTRAL_BYE = [
    ("Goodbye, thank you.", "안녕히 가십시오, 감사합니다."),
    ("Goodbye, take care.", "안녕히 가세요, 조심히 들어가십시오."),
    ("Thank you for coming. Goodbye.", "와 주셔서 감사합니다. 안녕히 가십시오."),
    ("Goodbye, see you again.", "안녕히 가십시오, 또 뵙겠습니다."),
    ("Please go safely.", "살펴 가십시오."),
    ("Thank you for visiting. Have a good day.", "찾아 주셔서 감사합니다. 좋은 하루 보내십시오."),
]

# ---------- a group comes in (leaves): ONE shared line by n, one short help sentence at most (owner, 2026-12-11) ----
_WHO = {2: ("두 분", "both of you"), 3: ("세 분", "all three of you")}
_ALL = ("여러분", "all of you")
GROUP_GREET = [   # {who}: 두 분 / 세 분 / 여러분
    ("Welcome. A warm welcome to {who}.", "어서 오십시오. {who} 모두 환영합니다."),
    ("Welcome in. It is nice to see {who}.", "어서 오세요. {who} 모두 반갑습니다."),
    ("Hello. You are most welcome, {who}.", "안녕하십니까. {who} 모두 환영합니다."),
    ("Welcome, {who}. Welcome to Cutshion.", "{who}, 어서 오십시오. 쿳션에 오신 것을 환영합니다."),
    ("Welcome in, {who}. Thank you for coming.", "{who}, 어서 오세요. 와 주셔서 감사합니다."),
    ("Welcome, {who}. I'm the robot Lumi.", "{who} 모두 어서 오십시오. 저는 로봇 루미입니다."),
    ("Welcome. It is a pleasure to meet {who}.", "어서 오십시오. {who} 모두 만나 뵙게 되어 반갑습니다."),
    ("A warm welcome, {who}. I'm Cutshion's robot Lumi.", "{who}, 환영합니다. 저는 쿳션의 로봇 루미입니다."),
    ("Welcome in. Thank you for coming together, {who}.", "어서 오세요. {who} 함께 와 주셔서 감사합니다."),
    ("Hello. A heartfelt welcome to {who}.", "안녕하세요. {who} 모두 진심으로 환영합니다."),
    ("Welcome, {who}. Thank you for visiting.", "{who}, 어서 오십시오. 찾아 주셔서 감사합니다."),
    ("Hello, {who}. Welcome to Cutshion.", "{who}, 안녕하십니까. 쿳션에 오신 것을 환영합니다."),
    ("Welcome, {who}. I'm Lumi.", "{who}, 어서 오세요. 저는 루미입니다."),
    ("Hello, {who}. It is nice to see you.", "{who}, 안녕하세요. 반갑습니다."),
    ("Welcome, {who}. Thank you for your visit.", "{who} 모두 어서 오십시오. 방문해 주셔서 감사합니다."),
]
GROUP_HELP = [   # talk on
    ("If you need help, just say 'Lumi'.", "도움이 필요하시면 '루미야' 하고 불러 주십시오."),
    ("How may I help you?", "무엇을 도와드릴까요?"),
    ("For any question, just call 'Lumi'.", "궁금하신 점은 '루미야' 하고 불러 주십시오."),
]
GROUP_HELP_QUIET = [
    ("Have a pleasant time here.", "편안한 시간 보내십시오."),
    ("Have a good time.", "좋은 시간 되십시오."),
]
GROUP_BYE_LINE = [
    ("Goodbye. Thank you for coming, {who}.", "안녕히 가십시오. {who} 모두 와 주셔서 감사합니다."),
    ("Goodbye, {who}. Thank you for visiting.", "{who}, 안녕히 가십시오. 찾아 주셔서 감사합니다."),
    ("Goodbye, {who}. Thank you for your visit.", "{who} 모두 안녕히 가세요. 방문해 주셔서 감사합니다."),
    ("Take care on your way, {who}. Thank you for coming.", "{who}, 조심히 들어가십시오. 와 주셔서 감사합니다."),
    ("Goodbye. Have a good day, {who}.", "안녕히 가십시오. {who} 모두 좋은 하루 보내십시오."),
    ("Goodbye, {who}. See you again.", "{who}, 안녕히 가십시오. 다음에 또 뵙겠습니다."),
    ("Please go safely, {who}. Thank you.", "{who} 모두 살펴 가십시오. 감사합니다."),
    ("Thank you, {who}. Goodbye.", "{who}, 감사합니다. 안녕히 가십시오."),
    ("Goodbye. It was nice to see {who}.", "안녕히 가세요. {who} 모두 만나 뵙게 되어 반가웠습니다."),
    ("Goodbye, {who}. Please come and see us again.", "{who}, 안녕히 가십시오. 다음에 또 함께 찾아 주십시오."),
]
GROUP_BYE_MORE = [
    ("Please take care on your way.", "조심히 들어가십시오."),
    ("Have a good day.", "좋은 하루 보내십시오."),
    ("See you again.", "또 뵙겠습니다."),
]

# ---------- one guest leaves: BYE_A + BYE_B ----------
BYE_A = [
    ("Goodbye, dear guest. Thank you for visiting Cutshion.", "안녕히 가십시오, 손님. 쿳션을 찾아 주셔서 감사합니다."),
    ("Dear guest, thank you so much for coming.", "손님, 와 주셔서 정말 감사합니다."),
    ("Goodbye, dear guest. Thank you for your visit.", "안녕히 가십시오, 손님. 방문해 주셔서 감사합니다."),
    ("Dear guest, thank you for taking the time to visit us.", "손님, 귀한 시간 내어 찾아 주셔서 감사합니다."),
    ("Goodbye, dear guest. It was a pleasure to have you here.", "안녕히 가세요, 손님. 와 주셔서 반가웠습니다."),
    ("Dear guest, thank you for stopping by Cutshion.", "손님, 쿳션에 들러 주셔서 감사합니다."),
    ("Goodbye, dear guest. Thank you for your time.", "안녕히 가십시오, 손님. 시간 내 주셔서 감사합니다."),
    ("Dear guest, thank you for your interest in Cutshion.", "손님, 저희 쿳션에 관심을 가져 주셔서 감사합니다."),
    ("Dear guest, thank you sincerely for your visit.", "손님, 방문해 주셔서 진심으로 감사드립니다."),
    ("Goodbye, dear guest. Thank you for coming in person.", "안녕히 가십시오, 손님. 직접 찾아 주셔서 감사합니다."),
    ("Dear guest, it was lovely to see you.", "손님, 만나 뵙게 되어 반가웠습니다."),
    ("Dear guest, thank you for being with us.", "손님, 함께해 주셔서 감사합니다."),
    ("Goodbye, dear guest. Thank you for coming today.", "안녕히 가십시오, 손님. 오늘 와 주셔서 감사합니다."),
    ("Dear guest, it was nice to see you.", "손님, 뵙게 되어 반가웠습니다."),
    ("Goodbye, dear guest. Thank you for stopping by.", "안녕히 가세요, 손님. 들러 주셔서 감사합니다."),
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

# ---------- the staff: back within 4 h, or crossed the door twice today (wave_greet's door memory) ----------
STAFF = {
    "back": [   # comes in again after going out
        ("Welcome back.", "다녀오셨습니까?"),
        ("Welcome back. Please come in.", "다녀오셨습니까? 어서 오십시오."),
        ("Come in. Welcome back.", "어서 오십시오. 다녀오셨습니까?"),
        ("Welcome back, I hope it went well.", "잘 다녀오셨습니까?"),
        ("Welcome back. Come on in.", "다녀오셨어요? 어서 오세요."),
        ("Welcome back, did it go well?", "잘 다녀오셨어요?"),
        ("Welcome back. Thank you for your hard work.", "다녀오셨습니까? 수고 많으셨습니다."),
        ("Come in, welcome back.", "어서 오세요, 잘 다녀오셨습니까?"),
        ("Welcome back. Nice to see you again.", "다녀오셨습니까? 다시 뵈니 반갑습니다."),
        ("Welcome back. Please come right in.", "잘 다녀오셨습니까? 어서 들어오십시오."),
        ("Welcome back. Well done.", "다녀오셨어요? 수고하셨습니다."),
        ("Come in, I hope it went well.", "어서 오십시오, 잘 다녀오셨어요?"),
        ("Welcome back. Keep it up today.", "다녀오셨습니까? 오늘도 힘내십시오."),
        ("You're back. Come in.", "돌아오셨습니까? 어서 오십시오."),
        ("Hello again, welcome back.", "어서 오세요, 다녀오셨습니까?"),
        ("Welcome back. Good to see you.", "잘 다녀오셨습니까? 반갑습니다."),
        ("Welcome back. Please come on in.", "다녀오셨습니까? 편히 들어오십시오."),
        ("Welcome back. Nice to see you.", "다녀오셨어요? 반갑습니다."),
        ("Come in, did it go well?", "어서 오세요, 잘 다녀오셨어요?"),
        ("Welcome back. Thank you for your trouble.", "잘 다녀오셨습니까? 수고하셨습니다."),
        ("Welcome back. Come in and rest a little.", "다녀오셨습니까? 들어오셔서 잠시 쉬십시오."),
    ],
    "hello": [   # comes in, came and went today already
        ("Hello, have a good day.", "안녕하세요, 좋은 하루 되십시오."),
        ("Hello, I wish you a good day.", "안녕하십니까, 좋은 하루 되십시오."),
        ("Hello, have a good day today too.", "안녕하세요, 오늘도 좋은 하루 되세요."),
        ("Hello, keep it up today.", "안녕하십니까, 오늘도 힘내십시오."),
        ("Come in, have a good day.", "어서 오세요, 좋은 하루 되십시오."),
        ("Hello, all the best for today.", "안녕하세요, 오늘도 수고하십시오."),
        ("Hello, nice to see you again.", "안녕하십니까, 다시 뵙네요."),
        ("Come in, have a good day today.", "어서 오십시오, 오늘도 좋은 하루 되세요."),
        ("Hello, nice to see you.", "안녕하세요, 반갑습니다."),
        ("Hello, have a comfortable day.", "안녕하세요, 편안한 하루 되십시오."),
        ("Hello, good to see you today too.", "안녕하십니까, 오늘도 반갑습니다."),
        ("Hello, have a pleasant day.", "안녕하세요, 즐거운 하루 되십시오."),
        ("Hello, enjoy your day.", "안녕하십니까, 즐거운 하루 되세요."),
        ("Come in, nice to see you.", "어서 오십시오, 반갑습니다."),
        ("Hello, keep it up today as well.", "안녕하세요, 오늘 하루도 힘내세요."),
        ("Hello, have a good day ahead.", "안녕하십니까, 좋은 하루 보내십시오."),
        ("Come in, good to see you.", "어서 오세요, 반갑습니다."),
        ("Hello, I look forward to today.", "안녕하세요, 오늘도 잘 부탁드립니다."),
        ("Hello, I count on you today too.", "안녕하십니까, 오늘도 잘 부탁드립니다."),
        ("Come in, have a comfortable day.", "어서 오세요, 편안한 하루 되세요."),
        ("Hello, I hope today goes well.", "안녕하세요, 오늘 하루도 잘 보내십시오."),
    ],
    "out": [   # goes out before STAFF_DONE_FROM
        ("See you later.", "다녀오십시오."),
        ("Have a good trip out.", "잘 다녀오십시오."),
        ("See you soon.", "다녀오세요."),
        ("Take care out there.", "잘 다녀오세요."),
        ("Go safely, and come back safely.", "조심히 다녀오십시오."),
        ("See you later, I'll be here.", "다녀오세요, 이따 뵙겠습니다."),
        ("Have a good trip, see you later.", "잘 다녀오십시오, 이따 뵙겠습니다."),
        ("See you later, I'll be waiting.", "다녀오십시오, 기다리고 있겠습니다."),
        ("Take care, I'll be waiting.", "조심히 다녀오세요, 기다리겠습니다."),
        ("See you later, have a good day.", "다녀오세요, 좋은 하루 되십시오."),
        ("Take care, and good work.", "잘 다녀오세요, 수고하십시오."),
        ("See you later, good work.", "다녀오십시오, 수고하세요."),
        ("Have an easy trip.", "편히 다녀오십시오."),
        ("Have a good trip, have a good time.", "잘 다녀오십시오, 좋은 시간 되세요."),
        ("See you later, mind the road.", "다녀오세요, 길 조심하십시오."),
        ("Take care on your way.", "조심히 다녀오세요."),
        ("Take care, see you again later.", "잘 다녀오세요, 이따 다시 뵙겠습니다."),
        ("See you later, I'll welcome you back.", "다녀오십시오, 오시면 반갑게 맞이하겠습니다."),
        ("See you later, see you soon.", "다녀오세요, 금방 뵙겠습니다."),
        ("Have a good trip, go safely.", "잘 다녀오십시오, 조심히 가세요."),
        ("See you later, take your time.", "다녀오십시오, 천천히 다녀오세요."),
    ],
    "done": [   # goes out from STAFF_DONE_FROM on: the day's work is done
        ("Thank you for your hard work today. Goodbye.", "오늘도 수고 많으셨습니다. 안녕히 가십시오."),
        ("Thank you for all your work today. Goodbye.", "오늘 하루 수고 많으셨습니다. 안녕히 가세요."),
        ("Thank you for your hard work. Take care going home.", "수고 많으셨습니다. 조심히 들어가십시오."),
        ("You worked hard today. Goodbye.", "오늘도 고생 많으셨습니다. 안녕히 가십시오."),
        ("Thank you for your work. See you tomorrow.", "수고하셨습니다. 내일 뵙겠습니다."),
        ("Thank you for your hard work today. Rest well.", "오늘도 수고 많으셨습니다. 편히 쉬십시오."),
        ("Thank you for your hard work. Have a good evening.", "수고 많으셨습니다. 좋은 저녁 되십시오."),
        ("You worked hard today too. Take care.", "오늘 하루도 고생하셨습니다. 조심히 가세요."),
        ("Thank you for your work. Goodbye.", "수고하셨습니다. 안녕히 가십시오."),
        ("Thank you so much for your work today. Rest well.", "오늘도 정말 수고 많으셨습니다. 푹 쉬십시오."),
        ("You worked hard. Take care going home.", "고생 많으셨습니다. 조심히 들어가세요."),
        ("Thank you for your hard work. Have a relaxing evening.", "수고 많으셨습니다. 편안한 저녁 보내십시오."),
        ("Thank you for your work today too. Goodbye.", "오늘 하루도 수고하셨습니다. 안녕히 가세요."),
        ("Thank you for your hard work. See you again.", "수고 많으셨습니다. 또 뵙겠습니다."),
        ("You did a lot today. Goodbye.", "오늘도 애쓰셨습니다. 안녕히 가십시오."),
        ("Thank you for your work. Rest well.", "수고하셨습니다. 편히 쉬세요."),
        ("You worked hard. Have a safe way home.", "고생하셨습니다. 안녕히 들어가십시오."),
        ("Thank you for your hard work today. Take care going home.", "오늘도 수고 많으셨습니다. 조심히 들어가세요."),
        ("Thank you for your hard work. See you again tomorrow.", "수고 많으셨습니다. 내일 또 뵙겠습니다."),
        ("You worked hard all day. Rest well.", "오늘 하루 고생 많으셨습니다. 편히 쉬십시오."),
        ("Thank you for your work. Go safely.", "수고하셨습니다. 조심히 가십시오."),
    ],
}
STAFF_NEVER = ("루미", "방문", "처음 뵙", "와 주셔서 감사", "환영", "손님")   # the staff never hear these (owner)

ASKS = re.compile(r"[?？]\s*$|말씀해 주|말씀하세요|불러 주|물어봐 주|여쭤봐 주|말씀 걸어")
OFFERS = re.compile(r"도와드|도움|안내|답해 드|무엇이든")


def asks(ko):
    """The Korean line invites an answer: a sentence of it is a question, or it asks to be told or called
    (wave_greet.invite)."""
    return any(ASKS.search(s.strip()) for s in re.findall(r"[^.?!]+[.?!]?", ko))


def promises(ko):
    """The Korean line asks for an answer or offers help: not to be said with talk off (nobody would answer)."""
    return asks(ko) or bool(OFFERS.search(ko))


def syllables(ko):
    """Korean syllables of a line (what the voice takes its time over)."""
    return len(re.findall(r"[가-힣]", ko))


def speech_s(text):
    """Seconds the voice takes to say `text` (estimate: SYLLABLES_PER_S, WORDS_PER_S, PAUSE_S between sentences)."""
    n = syllables(text)
    pauses = PAUSE_S * max(0, len(re.findall(r"[.?!]", text)) - 1)
    return (n / SYLLABLES_PER_S if n else len(text.split()) / WORDS_PER_S) + pauses


def _join(*pairs):
    return " ".join(p[0] for p in pairs), " ".join(p[1] for p in pairs)


SAY_ONCE = ("반갑", "기쁩", "환영", "쿳션", "감사", "루미", "어서", "안녕히", "또 뵙", "조심", "발밑", "안녕하",
            "반가웠", "하루", "시간")
# said in one part only of a line (no "반갑습니다 ... 반갑습니다", owner review 2026-12-11)


def _all(*parts, most=None):
    """Every (line, its parts) the part lists make, in order, but those that say one of SAY_ONCE in two parts or are
    longer than `most` Korean syllables."""
    out = [()]
    for part in parts:
        out = [o + (p,) for o in out for p in part]
    return [(_join(*o), o) for o in out if not any(sum(w in p[1] for p in o) > 1 for w in SAY_ONCE)
            and (most is None or syllables(_join(*o)[1]) <= most)]


def _fill(lines, n):
    ko, en = _WHO.get(n, _ALL)
    return [(e.replace("{who}", en), k.replace("{who}", ko)) for e, k in lines]


def _group(lines, more, n):
    """Combos of a group line for `n`, alone or with one short sentence of `more`."""
    return _all(_fill(lines, n)) + _all(_fill(lines, n), more)


_COMBOS = {"single": _all(GREET, INTRO, HELP, most=WELCOME_SYLLABLES),
           "single_quiet": _all(GREET, INTRO, HELP_QUIET, most=WELCOME_SYLLABLES),
           "neutral": _all(NEUTRAL_GREET, INTRO, HELP, most=WELCOME_SYLLABLES),
           "neutral_quiet": _all(NEUTRAL_GREET, INTRO, HELP_QUIET, most=WELCOME_SYLLABLES),
           "neutral_short": _all(NEUTRAL_SHORT), "neutral_bye": _all(NEUTRAL_BYE),
           "bye": _all(BYE_A, BYE_B),
           **{f"group_{n}": _group(GROUP_GREET, GROUP_HELP, n) for n in (2, 3, 4)},
           **{f"group_quiet_{n}": _group(GROUP_GREET, GROUP_HELP_QUIET, n) for n in (2, 3, 4)},
           **{f"group_bye_{n}": _group(GROUP_BYE_LINE, GROUP_BYE_MORE, n) for n in (2, 3, 4)},
           **{f"staff_{k}": _all(v) for k, v in STAFF.items()},
           **{f"timed_{k}": _all(v, INTRO, HELP, most=WELCOME_SYLLABLES) for k, v in TIMED.items()},
           **{f"timed_quiet_{k}": _all(v, INTRO, HELP_QUIET, most=WELCOME_SYLLABLES) for k, v in TIMED.items()}}
SINGLE_WELCOME = [l for l, _ in _COMBOS["single"]]                     # the banks, whole
SINGLE_WELCOME_QUIET = [l for l, _ in _COMBOS["single_quiet"]]
NEUTRAL_WELCOME = list(dict.fromkeys(l for l, _ in _COMBOS["neutral"] + _COMBOS["neutral_quiet"]))
TIMED_WELCOME = {k: [l for l, _ in _COMBOS[f"timed_{k}"]] for k in TIMED}
GROUP_WELCOME = {n: list(dict.fromkeys(l for l, _ in _COMBOS[f"group_{n}"] + _COMBOS[f"group_quiet_{n}"]))
                 for n in (2, 3, 4)}
SINGLE_BYE = [l for l, _ in _COMBOS["bye"]]
GROUP_BYE = {n: [l for l, _ in _COMBOS[f"group_bye_{n}"]] for n in (2, 3, 4)}
STAFF_LINES = {k: [l for l, _ in _COMBOS[f"staff_{k}"]] for k in STAFF}

_recent = collections.defaultdict(lambda: collections.deque(maxlen=RECENT))   # whole lines said lately, per bank
_parts = collections.deque(maxlen=PART_RECENT * 3)                    # parts of the last lines


def _hour(now):
    t = time.gmtime((time.time() if now is None else now) + KST_S)
    return t.tm_hour + t.tm_min / 60


def day(now=None):
    """The KST date at `now` (the door memory is cleared when it changes: at midnight)."""
    return time.strftime("%Y-%m-%d", time.gmtime((time.time() if now is None else now) + KST_S))


def period(now=None):
    """The part of the day at `now` by the KST clock: early 05:00-09:30, morning until 12, lunch 12-13 h, afternoon
    14-17 h, evening 18 h, late from 19 h (and before 5)."""
    hour = _hour(now)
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


def _line(bank, rng):
    """A line of the bank `bank` (_COMBOS) not among the last RECENT said, none of its parts among the last ones used
    when there is such a line."""
    every = _COMBOS[bank]
    fresh = [c for c in every if c[0] not in _recent[bank]]
    line, parts = rng.choice([c for c in fresh if not any(p in _parts for p in c[1])] or fresh or every)
    _recent[bank].append(line)
    _parts.extend(parts)
    return line


def single_welcome(now=None, rng=random, talk=True):
    """(English, Korean) welcome for one guest, about 9 s: a greeting (now and then by the KST time of day), a short
    self-introduction, an offer to help (`talk` off: a wish that promises nothing)."""
    q = "" if talk else "quiet_"
    if rng.random() < TIMED_SHARE:
        return _line(f"timed_{q}{period(now)}", rng)
    return _line("single" if talk else "single_quiet", rng)


def group_welcome(n, rng=random, talk=True):
    """ONE line for `n` (2 or more) people who came in together: "두 분", "세 분", "여러분" by n."""
    return _line(f"group_{'' if talk else 'quiet_'}{min(n, 4)}", rng)


def neutral_welcome(rng=random, talk=True, short=False):
    """A welcome without address or number: the count is unsure, or one more came in just after a welcome."""
    return _line("neutral_short" if short else "neutral" if talk else "neutral_quiet", rng)


def single_bye(rng=random):
    return _line("bye", rng)


def group_bye(n, rng=random):
    return _line(f"group_bye_{min(n, 4)}", rng)


def neutral_bye(rng=random):
    return _line("neutral_bye", rng)


def staff_case(kind, back, now=None):
    """Which STAFF lines: coming in ("in") after going out within the staff window (`back`): "back", else "hello";
    going out: "done" from STAFF_DONE_FROM KST on, else "out"."""
    if kind == "in":
        return "back" if back else "hello"
    return "done" if _hour(now) >= STAFF_DONE_FROM else "out"


def staff_line(case, rng=random):
    return _line(f"staff_{case}", rng)


def welcome(n, more=False, now=None, rng=random, talk=True, sure=True):
    """What to say for `n` people who came in at once: one, the whole welcome; a group, ONE shared line by n. `more`
    (more of a group just welcomed) or not `sure` of the count: no address and no number (owner review, 2026-12-11).
    `talk` off: nothing that promises help or asks anything."""
    if more:
        return neutral_welcome(rng, talk, short=True)
    if not sure:
        return neutral_welcome(rng, talk)
    if n <= 1:
        return single_welcome(now, rng, talk)
    return group_welcome(n, rng, talk)


def goodbye(n, more=False, rng=random, sure=True):
    """What to say for `n` people who left at once: one, the whole goodbye; a group, ONE shared line by n; `more` or
    not `sure` of the count: a goodbye without address or number."""
    if more or not sure:
        return neutral_bye(rng)
    if n <= 1:
        return single_bye(rng)
    return group_bye(n, rng)

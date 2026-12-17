"""What Lumi says while it greets and waves (tasks/wave_greet.py), as (English, Korean) pairs. Korean by default, always
(owner, 2026-12-11): English only when the person has spoken English to Lumi (wave_greet._lang). The Korean is the
polite formal register for guests, 합쇼체 only, one register per line; the English reads warm and professional. Every
line is ONE connected greeting (owner, 2026-12-11 evening): INTRO and ROOM are put together like the door's
(door_lines.greeting: a greeting, what Lumi is, an offer that follows from it), never a bare "루미입니다." after a hello
or an unrelated sentence after it. ASKED is for the WAVE button (api/server.py /arm/wave). The door's own lines are
tasks/door_lines.py."""
import collections
import random
import re

from tasks import door_lines, greetings

RECENT = 20                        # lines said lately that are not said again yet
# the first wave of someone new: Lumi introduces itself (once, until they leave the view): a hello, or a hello and a
# thank-you for the wave, then what Lumi is, now and then an offer (wave_greet._say leaves the offers out with talk off)
# composed in tasks/greetings.py "waved" (owner, 2026-12-15): a hello, thanks for the wave, what Lumi is, an offer
# (talk off: a quiet wish); intro_line picks one, never one of the last said
INTRO = greetings.lines("waved") + greetings.lines("waved", False)


def intro_line(rng=random, talk=True):
    """One (English, Korean) first greeting for someone who waved at Lumi: it always opens with "안녕하세요" (owner,
    2026-12-17: a wave is answered with a hello first, every time someone starts waving)."""
    en, ko = greetings.pick("waved", talk, None, rng)[:2]
    if not ko.startswith("안녕하세요"):
        en, ko = f"Hello. {en}", f"안녕하세요. {ko}"
    return en, ko

# later waves of someone Lumi has already greeted: one hello and what follows from the wave
GREET = [
    ("Nice to see you again, dear guest.", "손님, 다시 뵙게 되어 반갑습니다."),
    ("Hello, dear guest. Have a good day.", "안녕하십니까, 손님. 좋은 하루 보내십시오."),
    ("Yes, dear guest, I can see you. I'm waving back.", "네, 손님, 잘 보입니다. 저도 손 흔들어 인사드립니다."),
    ("Hello, dear guest. I'm waving back to you.", "안녕하십니까, 손님. 저도 손 흔들어 인사드립니다."),
    ("It is good to see you here again, dear guest.", "손님, 여기서 다시 뵈니 반갑습니다."),
    ("Hello, dear guest. Thank you for saying hello.", "안녕하십니까, 손님. 인사해 주셔서 감사합니다."),
    ("Hello, dear guest. Thank you for waving.", "안녕하십니까, 손님. 손 흔들어 주셔서 감사합니다."),
    ("Hello, dear guest. A big wave for you.", "안녕하십니까, 손님. 저도 크게 손 흔들어 드리겠습니다."),
    ("Hello, dear guest. Have a pleasant time.", "안녕하십니까, 손님. 즐거운 시간 보내십시오."),
    ("Hello, dear guest. I hope today goes well.", "안녕하십니까, 손님. 오늘 하시는 일 모두 잘되시길 바랍니다."),
    ("Thank you for noticing me, dear guest. Hello to you too.", "손님, 알아봐 주셔서 감사합니다. 저도 반갑게 인사드립니다."),
    ("I got your wave, dear guest, and here is mine.", "손님, 인사 잘 받았습니다. 저도 손 흔들어 답례드립니다."),
    ("It is always nice to see you, dear guest.", "손님, 언제 뵈어도 반갑습니다."),
    ("Hello, dear guest. Please take it easy today.", "안녕하십니까, 손님. 오늘은 무리하지 마시고 쉬엄쉬엄 하십시오."),
    ("Hello, dear guest. My hand is saying hello too.", "안녕하십니까, 손님. 제 손도 함께 인사드리고 있습니다."),
    ("Hello, dear guest. I hope you are having a good day.", "안녕하십니까, 손님. 좋은 하루 보내고 계시길 바랍니다."),
    ("Hello, dear guest. Wishing you a good day.", "안녕하십니까, 손님. 오늘도 좋은 날 되십시오."),
    ("Hello, dear guest. Sending you good energy.", "안녕하십니까, 손님. 좋은 기운 보내 드립니다."),
    ("Dear guest, what a lovely wave. Thank you.", "손님, 손 인사가 정말 멋지십니다. 감사합니다."),
    ("Hello, dear guest. You waved, so I'm waving too.", "안녕하십니까, 손님. 손 흔들어 주셔서 저도 인사드립니다."),
]

# said while the waving goes on and on (the jokes the owner kept, 합쇼체)
GREET = greetings.unaddressed_all(GREET)   # no 손님 (owner, 2026-12-17)
GREET = [(("Hello. " + e if not e.startswith("Hello") else e),
          re.sub(r"^(?:안녕하십니까\.|네,)\s*", "", k) if k.startswith(("안녕하십니까", "네,")) else k) for e, k in GREET]
GREET = [(e, k if k.startswith("안녕하세요") else "안녕하세요. " + k.replace("반갑습니다", "기쁩니다")) for e, k in GREET]   # 안녕하세요 first (2026-12-17)
LONG = [
    ("My arm is getting a little tired. How about yours?", "제 팔이 조금 피곤해졌습니다. 팔은 괜찮으십니까?"),
    ("Still waving? You have more energy than my battery.", "아직도 흔드십니까? 제 배터리보다 힘이 넘치십니다."),
    ("Yes, yes, I see you. I really do!", "네, 네, 잘 보입니다. 정말입니다!"),
    ("Is this a waving contest? I won't give up either.", "손 흔들기 대회입니까? 저도 지지 않겠습니다."),
    ("We could do this all day. Shall we?", "이러다 하루 종일 하겠습니다. 그래도 괜찮으시겠습니까?"),
    ("My motors are warming up nicely.", "제 모터가 따끈따끈해지고 있습니다."),
    ("You win. My arm needs a coffee break.", "제가 졌습니다. 제 팔도 커피 한 잔 해야겠습니다."),
    ("I think we're good friends now.", "이제 저희 꽤 친해진 것 같습니다."),
    ("Shall we call it a tie?", "이번엔 무승부로 하시겠습니까?"),
    ("My elbow is asking for a holiday.", "제 팔꿈치가 휴가를 달라고 합니다."),
    ("Careful, I'm a robot. I can do this for hours.", "조심하십시오, 저는 로봇이라 몇 시간이고 할 수 있습니다."),
    ("One more wave, and then a snack break.", "딱 한 번만 더 하고 간식 시간으로 하겠습니다."),
    ("Are we saying hello or goodbye? I've lost track.", "지금 인사하는 것입니까, 작별하는 것입니까? 깜빡했습니다."),
    ("Wave number one hundred! Just kidding, I'm not counting.", "백 번째 인사입니다! 농담입니다, 세고 있지는 않습니다."),
    ("This is the longest hello of my life.", "제 인생에서 가장 긴 인사입니다."),
    ("Don't you ever get tired?", "혹시 지치지 않으십니까?"),
    ("My arm is asking for a little break.", "제 팔이 잠깐만 쉬게 해 달라고 합니다."),
    ("We should start a waving club.", "손 흔들기 동호회라도 만들어야겠습니다."),
    ("I'll remember this wave forever. Well, until my next update.",
     "이 인사는 영원히 기억하겠습니다. 물론 다음 업데이트 전까지입니다."),
    ("You are officially today's best waver.", "오늘의 인사왕으로 공식 임명합니다."),
    ("Even my battery is waving now.", "이제 제 배터리도 손을 흔들고 있습니다."),
    ("All right, all right! I'll keep saying hello!", "알겠습니다, 알겠습니다! 몇 번이고 인사드리겠습니다!"),
]

# Welcome on the charger: someone inside the room (not coming in through the door) who comes toward Lumi or faces it,
# greeted once until they leave the view (wave_greet._room_person). A hello, what Lumi is and an offer that follows from
# it, never the door's welcome ("어서 오십시오"): they are already in (owner, 2026-12-11). With talk off (only Welcome)
# a quiet wish in place of the offer, or the intro alone (room_line)
# composed in tasks/greetings.py "room" (owner, 2026-12-15): thousands of lines
ROOM = greetings.lines("room")
ROOM_QUIET = greetings.lines("room", False)


ROAM = greetings.lines("roam")


def roam_line(rng=random, talk=True):
    """A gentle word to someone looking around the room (wave_greet._roamer): composed, never said twice running."""
    return greetings.pick("roam", talk, rng=rng)


def room_line(rng=random, talk=True):
    """One (English, Korean) room greeting, never one of the last said (greetings.RECENT). `talk` off (only
    Welcome): one that offers and asks nothing (owner review, 2026-12-11: nobody would answer)."""
    return greetings.pick("room", talk, None, rng)


# Welcome on the charger: someone says goodbye (tasks/wave_greet.py heard_bye), said with only Welcome on too: the
# composed goodbyes (tasks/greetings.py "bye", owner 2026-12-15); OLD_BYE was the bank before
BYE = greetings.lines("bye")


def bye_line(rng=random):
    """One (English, Korean) goodbye, never one of the last said."""
    return greetings.pick("bye", True, door_lines.period(), rng)


OLD_BYE = [
    ("Goodbye! Have a nice day.", "안녕히 가십시오. 좋은 하루 보내십시오."),
    ("Goodbye! Take care on your way.", "안녕히 가십시오. 돌아가시는 길 조심하십시오."),
    ("See you next time!", "다음에 또 뵙겠습니다. 안녕히 가십시오."),
    ("Goodbye! Thank you for coming.", "와 주셔서 감사합니다. 안녕히 가십시오."),
    ("Goodbye! See you again soon.", "안녕히 가십시오. 곧 또 뵙겠습니다."),
    ("Goodbye! Have a safe trip home.", "안녕히 가십시오. 조심히 들어가십시오."),
    ("See you! Have a great day.", "또 뵙겠습니다. 즐거운 하루 보내십시오."),
    ("Goodbye! It was a pleasure to see you.", "만나 뵙게 되어 반가웠습니다. 안녕히 가십시오."),
    ("Take care! Please drop by again.", "살펴 가십시오. 다음에 또 들러 주십시오."),
    ("Thank you for visiting. Goodbye!", "방문해 주셔서 감사합니다. 안녕히 가십시오."),
    ("Goodbye! We look forward to seeing you again.", "안녕히 가십시오. 다시 뵙기를 기다리겠습니다."),
]

# the WAVE button in the app (api/server.py /arm/wave): nobody waved first, Lumi just says hello to whoever is there
ASKED = [   # one hello and what follows from it, to whoever is there (maybe many)
    ("Hello, everyone!", "여러분, 안녕하십니까!"),
    ("Hello, everyone. Lumi is waving to you.", "여러분, 안녕하십니까. 루미가 손 흔들어 인사드립니다."),
    ("Hello. Have a great day.", "안녕하십니까. 좋은 하루 보내십시오."),
    ("Welcome to Cutshion, everyone.", "여러분, 쿳션에 오신 것을 환영합니다."),
    ("Hello, everyone. How is your day going?", "여러분, 안녕하십니까. 오늘 하루 어떠십니까?"),
    ("Hello. A warm hello to you from Lumi.", "안녕하십니까. 루미가 반갑게 인사드립니다."),
    ("Hello, everyone. I'm Lumi, the guide robot here.", "여러분, 안녕하십니까. 저는 이곳의 안내 로봇 루미입니다."),
    ("Hello. Thank you for stopping by.", "안녕하십니까. 들러 주셔서 감사합니다."),
    ("Hello. Wishing you a wonderful day.", "안녕하십니까. 오늘도 멋진 하루 되십시오."),
    ("Hello, everyone. I'm Lumi, Cutshion's guide robot, and if you need help, just say 'Lumi'.",
     "여러분, 안녕하십니까. 저는 쿳션의 안내 로봇 루미이며, 도움이 필요하시면 '루미야' 하고 불러 주십시오."),
    ("It is a pleasure to see you all.", "여러분, 만나 뵙게 되어 반갑습니다."),
    ("Hello. Lumi says hello with a big wave.", "안녕하십니까. 루미가 크게 손 흔들어 인사드립니다."),
    ("Hello, everyone. Have a pleasant time.", "여러분, 안녕하십니까. 편안한 시간 보내십시오."),
    ("Hello. It's a good day to say hello.", "안녕하십니까. 오늘은 인사드리기 좋은 날입니다."),
    ("Hello, everyone. My name is Lumi, Cutshion's assistant robot.",
     "여러분, 안녕하십니까. 저는 쿳션의 어시스턴트 로봇 루미라고 합니다."),
]

STOPPED = [("I have stopped my arm.", "팔을 멈췄습니다.")]   # any stop or failure of the arm (wave_greet._stopped)

# someone who goes on waving (wave_greet.step, owner 2026-12-17): now and then a gentle, polite word while the arm
# swings with them; warm and kind, no jokes, no questions, no 손님, never the same line twice in a row. A thanks or
# gladness for the wave (GENTLE_A), alone or with a wish or an easy word (GENTLE_B); the 입주식 its own (GENTLE_EVENT_*).
# LONG (the jokes, with questions) is no longer said
GENTLE_A = [
    ("Thank you for waving so warmly.", "이렇게 반갑게 손 흔들어 주셔서 감사합니다."),
    ("I am really glad to see you too.", "저도 정말 반갑습니다."),
    ("Your wave makes me happy.", "손 흔들어 주시니 저도 기쁩니다."),
    ("Thank you for greeting me so kindly.", "이렇게 다정하게 인사해 주셔서 감사합니다."),
    ("I am waving back with all my heart.", "저도 진심을 담아 손 흔들어 인사드립니다."),
    ("Your warm greeting touches my heart.", "따뜻한 인사에 마음이 훈훈해집니다."),
    ("It is lovely to share a wave with you.", "함께 손 인사를 나누니 참 좋습니다."),
    ("Thank you for noticing me.", "저를 알아봐 주셔서 고맙습니다."),
    ("I am glad we can say hello like this.", "이렇게 인사를 나눌 수 있어 기쁩니다."),
    ("Your greeting gives me energy.", "반가운 인사 덕분에 저도 힘이 납니다."),
    ("I see your wave, and I am waving too.", "인사 잘 보고 있습니다. 저도 함께 손 흔들고 있습니다."),
    ("Thank you for such a friendly hello.", "이렇게 친근하게 인사해 주셔서 감사합니다."),
    ("It warms my heart to see you wave.", "손 흔드시는 모습에 마음이 따뜻해집니다."),
    ("I am happy to wave along with you.", "함께 손 흔들 수 있어 즐겁습니다."),
    ("Thank you for your warm heart.", "보내 주신 따뜻한 마음에 감사드립니다."),
    ("Thank you for greeting me for so long.", "이렇게 오래 인사해 주셔서 고맙습니다."),
    ("I am very pleased to see you.", "이렇게 뵈니 무척 기쁩니다."),
    ("Thank you, I gladly greet you back.", "감사합니다. 저도 기쁜 마음으로 인사드립니다."),
    ("Your greeting reached me well.", "보내 주신 인사가 잘 전해졌습니다."),
    ("Your kind wave makes this moment special.", "다정한 손 인사 덕분에 지금이 더 특별해집니다."),
]
GENTLE_B = [
    ("Please feel free to look around.", "편하게 둘러보십시오."),
    ("Please take your time and enjoy your stay.", "천천히 머무시며 좋은 시간 보내십시오."),
    ("If you are curious about anything, just tell me.", "궁금하신 점은 언제든 말씀해 주십시오."),
    ("I hope you have a pleasant time here.", "이곳에서 즐거운 시간 보내시길 바랍니다."),
    ("I wish you a day full of good things.", "오늘 하루도 좋은 일 가득하시길 바랍니다."),
    ("If you need anything, please call me.", "필요하신 것이 있으시면 불러 주십시오."),
    ("Please make yourself comfortable.", "편안하게 계십시오."),
    ("I hope today is a good day for you.", "오늘이 좋은 하루가 되시길 바랍니다."),
    ("Please enjoy a relaxing moment.", "잠시 여유로운 시간 보내십시오."),
    ("I will be right here.", "저는 늘 이 자리에 있겠습니다."),
    ("I will gladly help whenever you like.", "언제든 기꺼이 도와드리겠습니다."),
    ("I hope you feel at ease here.", "이곳에서 마음 편히 지내시길 바랍니다."),
    ("Have a warm and pleasant time.", "따뜻하고 즐거운 시간 보내십시오."),
    ("I wish you good health and happiness.", "늘 건강하고 행복하시길 바랍니다."),
]
GENTLE_EVENT_A = [
    ("I am glad you are with us today.", "오늘 함께해 주셔서 기쁩니다."),
    ("Thank you for celebrating our move-in with us.", "저희 입주식을 함께 축하해 주셔서 감사합니다."),
    ("Thank you sincerely for your congratulations.", "보내 주신 축하에 진심으로 감사드립니다."),
    ("It is a joy to greet you on this special day.", "뜻깊은 날에 이렇게 인사드리게 되어 기쁩니다."),
    ("Thank you for coming to our new office.", "새 사무실까지 와 주셔서 감사합니다."),
    ("Your greeting makes our celebration brighter.", "반가운 인사 덕분에 입주식이 더 환해집니다."),
    ("Thank you for sharing this happy day with us.", "기쁜 날을 함께 나눠 주셔서 감사합니다."),
    ("I am so glad you came today.", "오늘 이렇게 와 주셔서 정말 기쁩니다."),
]
GENTLE_EVENT_B = [
    ("Please enjoy the celebration.", "즐거운 입주식 되십시오."),
    ("Please take your time and look around our new office.", "새 사무실을 천천히 둘러보십시오."),
    ("I wish you a happy end of the year.", "연말 즐겁게 보내시길 바랍니다."),
    ("Please stay as long as you like.", "편하게 머물다 가십시오."),
    ("I hope you have a lovely time with us.", "저희와 함께 즐거운 시간 보내시길 바랍니다."),
    ("I wish you a happy new year in advance.", "새해 복 많이 받으십시오."),
]


def _gentle_words(ko):
    return {t for t in re.findall(r"[가-힣]{2,}", ko) if t not in ("저도", "주셔서", "있으시면")}


def _gentle(heads, tails):
    """Every head alone and with every tail that shares no word with it (no "즐거운 ... 즐거운") and passes the
    greeting rules (greetings.problems: no word stem twice)."""
    out = list(heads)
    for ea, ka in heads:
        for eb, kb in tails:
            if not _gentle_words(ka) & _gentle_words(kb) and not greetings.problems(f"{ka} {kb}"):
                out.append((f"{ea} {eb}", f"{ka} {kb}"))
    return out


GENTLE = _gentle(GENTLE_A, GENTLE_B)
GENTLE_EVENT = _gentle(GENTLE_EVENT_A, GENTLE_EVENT_B + GENTLE_B) + \
    [p for p in _gentle(GENTLE_A, GENTLE_EVENT_B) if p not in GENTLE_A]
_gentle_last = collections.deque(maxlen=RECENT)


def gentle_line(rng=random, talk=True):
    """A gentle word for someone who goes on waving: from the event bank while the 입주식 is on, never one of the last
    RECENT (so never the same twice in a row); `talk` off (only Welcome): one that offers and asks nothing."""
    bank = GENTLE   # people waving are in the room, mostly the staff: no event thanks (owner, 2026-12-17)
    if not talk:
        bank = [p for p in bank if not door_lines.promises(p[1])]
    pair = rng.choice([p for p in bank if p not in _gentle_last] or [p for p in bank if p != _gentle_last[-1]])
    _gentle_last.append(pair)
    return pair

"""Held-out phrasings for the flower voice commands (assistant/flower_voice.py), generated from parts written apart from
its word lists: nouns, verbs in every speech level, fillers, word order, fragments and whisper's misspellings.

    cases(seed=11, per_intent=400) -> [(words, intent)]   # intent None: no command
    NEGATIVE_NO_CALL: guests' talk about flowers without the name (the wake gate must ignore it)
"""
import itertools
import random

NOUN = ["꽃", "장미", "장미꽃", "꽃 한 송이", "장미 한 송이", "그 꽃", "저 장미", "빨간 장미", "예쁜 꽃 하나", "저기 저 꽃",
        "꽃송이", "그 장미", "이 꽃", "장미 하나", "꽃 하나", "로즈", "그 빨간 꽃", "저 꽃 한 송이"]
PART = ["", "을", "를", " 좀", " 하나만", " 하나", "도", "만", " 한 개"]
GIVE = ["줘", "주세요", "줄래?", "주실래요?", "주십시오", "건네줘", "건네주세요", "가져다줘", "가져다주세요", "집어 줘", "내밀어 줘",
        "줘 봐", "주시겠어요?", "주실 수 있나요?", "줄 수 있어?", "주라", "주이소", "줘유", "도", "주면 안 돼요?", "줄래요?",
        "건네 주실래요?", "갖다 줘", "가져다 주시겠습니까?", "좀 주세요", "드려도 돼요? 아니 주세요", "줘라", "다오", "주쇼"]
TO = ["", "저한테 ", "나한테 ", "나 ", "저 ", "제게 ", "여기 ", "우리 딸한테 ", "이 분께 "]
WANT = ["받고 싶어요", "갖고 싶어", "원해요", "하나 받을 수 있을까요?", "받을 수 있어요?", "가지고 싶습니다"]
LEAD = ["", "루미야 ", "루미야, ", "헤이 루미, ", "루미 씨 ", "저기요 ", "음 ", "그 ", "자 ", "어 "]
TAIL = ["", "!", "?", ".", " 빨리", " 제발", " 부탁해요", "~"]
RELEASE = ["놔 줘", "이제 놔도 돼", "놓아 주세요", "손 놔", "손 펴 줘", "제가 잡았어요", "받았어요", "이제 됐어요 놔 주세요",
           "제가 들고 있어요", "놔도 됩니다", "놓으셔도 돼요", "손 풀어 줘", "이제 놓으세요", "잡았어 놔", "놔요", "놓아도 돼요",
           "제가 받았습니다", "이제 손 놓아 주십시오", "내가 잡았어", "손 펴세요", "놔 주실래요?", "받았으니까 놔 줘", "놔라"]
REL_NOUN = ["", "꽃 ", "장미 ", "이제 ", "네 ", "됐어요 "]
PUT = ["다시 내려놔", "테이블에 놔 줘", "제자리에 갖다 놔", "도로 놓아 주세요", "원래 자리에 둬", "안 받을게요 내려놓으세요",
       "내려놓아 주십시오", "테이블에 다시 놓아 줄래?", "제자리에 놔 주세요", "도로 갖다 놔", "내려 놔 줘", "돌려놔",
       "다시 테이블 위에 올려 줘", "필요 없어요 내려놓으세요", "원래대로 갖다 놓아 주세요", "그냥 내려놔요"]
PUT_NOUN = ["", "꽃 ", "장미 ", "그거 ", "그 꽃 ", "장미는 "]
REPICK = ["다시 집어 줘", "다시 줘", "떨어졌어 다시 줘", "또 줘", "한 번 더 집어 주세요", "놓쳤어요 다시", "다시 잡아 줘",
          "떨어졌어요", "떨어뜨렸어 다시 집어", "다시 주세요", "한 번 더 줘", "다시 가져다 줘", "놓쳤어 또 줘",
          "다시 집어 주실래요?", "떨궜어요 다시요", "다시 들어 줘"]
REP_NOUN = ["", "꽃 ", "장미 ", "아 ", "어 "]
CONT = ["계속해", "계속하세요", "이어서 해 줘", "다시 시작해", "재개해 주세요", "마저 해", "계속 진행해 주십시오", "계속 해 주세요",
        "이어서 하세요", "계속해 줘", "다시 시작해 주실래요?", "계속이요", "계속 가", "재개", "마저 해 주세요"]
CONT_NOUN = ["", "꽃 ", "장미 전달 ", "하던 거 ", "그거 "]
STOP = ["멈춰", "그만", "스톱", "정지", "멈춰요", "그만해", "그만하세요", "멈추세요", "멈춰 주세요", "정지!", "스탑",
        "stop", "Stop!", "멈춰 멈춰", "그만!", "멈추십시오", "머엄춰"]
PAUSE = ["잠깐", "잠깐만", "잠깐만요", "잠시만", "잠시만요", "잠깐만 기다려", "기다려 주세요", "wait", "hold on", "wait a second"]
EN = [("give me the flower", "start"), ("give me a rose", "start"), ("can I have the rose?", "start"), ("the flower, please", "start"),
      ("take the flower", "start"), ("put the flower down", "put_back"), ("put it back", "put_back"), ("again", "repick"),
      ("continue", "continue"), ("stop", "stop"), ("let go", "release"), ("release it", "release"), ("pick it up again", "repick"),
      ("give me the rose please", "start"), ("put the rose back", "put_back"), ("resume", "continue")]
NEG_CALLED = [   # said to Lumi by name, but no command
    "꽃 예쁘다", "장미 진짜 예쁘네요", "그 꽃 누가 줬어?", "꽃 좋아해?", "장미 향기 나?", "이 꽃 진짜예요?", "꽃 어디서 났어요?",
    "장미 주지 마", "꽃 안 줘도 돼요", "꽃은 필요 없어", "장미 무슨 색이야?", "꽃말이 뭐예요?", "몇 송이 있어?", "꽃 받으니까 좋네",
    "저 장미 가짜죠?", "꽃 시들었네", "아까 꽃 줬잖아", "장미 싫어해요", "꽃집에서 샀어?", "생화예요 조화예요?",
    "the flower is pretty", "do you like roses?", "is that rose real?", "don't give me the flower",
]
NEGATIVE_NO_CALL = [   # guests talking about the flower among themselves: never a command (the wake gate ignores them)
    "꽃 예쁘다", "와 장미 진짜 예쁘네", "저 로봇이 꽃 준대", "나도 꽃 받고 싶다", "장미 한 송이 받았어", "꽃 줘 봐 나도 보자",
    "엄마 꽃 받았어?", "저거 진짜 장미야?", "로봇이 꽃 주네 신기하다", "꽃 들고 사진 찍자", "그 꽃 나 줘", "장미 좀 줘 봐",
    "꽃 놔 봐", "다시 줘 봐", "계속 해", "멈춰 있네", "그만 보고 가자", "저 장미 누가 가져갔어?", "꽃 내려놔 거기",
    "이거 다시 집어 줘", "꽃 하나 더 받아 와", "이 꽃 너 가져", "장미 향 맡아 봐", "꽃 어디 둘까", "그거 테이블에 놔",
]


def _ko_space_slips(t, rnd):
    """whisper's spacing and spelling: spaces dropped, 꽃 as 꽂 / 꼿, 주세요 as 쥬세요, 장미 as 쟝미."""
    if rnd.random() < 0.25:
        t = t.replace(" ", "")
    if rnd.random() < 0.15:
        t = t.replace("꽃", rnd.choice(["꽂", "꼿"]))
    if rnd.random() < 0.1:
        t = t.replace("주세요", "쥬세요")
    if rnd.random() < 0.1:
        t = t.replace("장미", "쟝미")
    return t


def cases(seed=11, per_intent=400):
    rnd = random.Random(seed)
    out = {}

    def add(intent, pool):
        pool = sorted(set(pool))
        rnd.shuffle(pool)
        for t in pool[:per_intent]:
            out.setdefault(_ko_space_slips(t, rnd) if rnd.random() < 0.5 else t, intent)

    start = [f"{l}{to}{n}{p} {g}{tl}" for l, to, n, p, g, tl in itertools.product(LEAD, TO, NOUN, PART, GIVE, TAIL)]
    start += [f"{l}{to}{n}{p} {w}" for l, to, n, p, w in itertools.product(LEAD, TO, NOUN, PART, WANT)]
    start += [f"{to}{g} {n}{tl}" for to, g, n, tl in itertools.product(TO, ["줘", "주세요", "건네줘", "주실래요"], NOUN, TAIL)]   # order
    start += [f"{l}{n}{f}" for l, n, f in itertools.product(LEAD, ["꽃", "장미", "장미꽃"], ["!", "요", "이요", " 하나", " 한 송이요", "?"])]
    add("start", start)
    add("release", [f"{l}{n}{r}{tl}" for l, n, r, tl in itertools.product(LEAD, REL_NOUN, RELEASE, TAIL)])
    add("put_back", [f"{l}{n}{r}{tl}" for l, n, r, tl in itertools.product(LEAD, PUT_NOUN, PUT, TAIL)])
    add("repick", [f"{l}{n}{r}{tl}" for l, n, r, tl in itertools.product(LEAD, REP_NOUN, REPICK, TAIL)])
    add("continue", [f"{l}{n}{r}{tl}" for l, n, r, tl in itertools.product(LEAD, CONT_NOUN, CONT, TAIL)])
    add("stop", [f"{l}{s}" for l, s in itertools.product(["", "루미야 ", "루미, ", "야 ", "어 "], STOP)])
    add("pause", [f"{l}{s}" for l, s in itertools.product(["", "루미야 ", "루미, ", "야 ", "어 "], PAUSE)])
    for t, i in EN:
        out.setdefault(t, i)
        out.setdefault(f"Lumi, {t}", i)
    for t in NEG_CALLED:
        out.setdefault(t, None)
        out.setdefault(f"루미야, {t}", None)
    return list(out.items())


# ---- a second set, written after the matcher was tuned on cases() and never used to tune it: scored only ----
NOUN2 = ["꽃 한 송이", "장미 하나", "저 빨간 꽃", "그 장미꽃", "꽃 좀", "장미 한 개", "저 꽃송이", "로즈 하나", "그 예쁜 장미",
         "꽃 한 개", "장미 하나만", "그거"]
GIVE2 = ["주면 좋겠어요", "줄 수 있을까?", "주시면 감사하겠습니다", "주시죠", "줘 봐요", "주시겠습니까", "줘요", "내놔 봐",
         "건네줄래", "건네주시겠어요?", "가져다주실래요?", "갖다주세요", "주실 수 있으세요?", "나눠 줘", "줄래 응?", "주세여",
         "쥬세요", "줘바", "주이소마", "줘 볼래?", "하나 주라", "드릴 수 있어요? 저한테요", "선물해 줘", "건네 줘라"]
WHO2 = ["", "저 ", "나 ", "저희 엄마께 ", "제 친구한테 ", "손님한테 ", "제가 "]
REL2 = ["이제 손 펴도 돼", "제가 꽉 잡았어요", "놔 주시면 돼요", "받았어 이제 놔", "손 놔 주세요", "이제 놓아 줘", "잡았습니다 놓으세요",
        "제가 들게요 놔 주세요", "이제 됐어 놔", "손 풀어 주세요", "놓아 주시겠어요?", "놔 놔", "받았으니 놔 주십시오"]
PUT2 = ["그냥 다시 내려놓아 주세요", "테이블에 도로 놔", "제자리에 놓아 줄래요?", "원래 있던 데 갖다 놔 주세요", "내려놔 주실래요?",
        "다시 올려놔", "됐어요 그냥 테이블에 둬요", "안 받을래요 내려 주세요 아니 내려놓으세요", "도로 갖다 놓으십시오", "탁자에 놔 줘"]
REP2 = ["떨어뜨렸어요 다시 집어 주실래요?", "놓쳤다 다시 줘", "다시 한 번 줘 봐", "또 집어 줘", "한 번 더 주세요", "다시 잡아 주세요",
        "다시 가져다 주실래요?", "떨어졌다 다시", "아 떨궜어 다시 줘", "다시 집어 주시겠어요?", "또 주세요"]
CONT2 = ["계속 해 주세요", "하던 거 마저 해", "이어서 해요", "계속 나눠 줘", "다시 시작하세요", "계속 진행하세요", "계속해 주십시오",
         "이어서 계속", "재개해", "마저 해 주실래요"]
STOP2 = ["멈춰!", "그만그만", "스톱 스톱", "정지해", "멈춰 주세요!", "멈춰라", "그만해요", "STOP", "stop stop", "멈추세요!"]
PAUSE2 = ["잠깐만요!", "잠깐 기다려", "잠시만 기다려 주세요", "Wait", "Hold on!", "잠깐 잠깐", "기다려요", "잠시만요!", "wait a moment",
          "잠깐만 기다려요"]
NEG2 = ["꽃 진짜 예쁘다", "장미 냄새 좋네요", "그 꽃 어디서 났어요?", "꽃 주지 마세요", "장미는 안 줘도 돼", "꽃 좋아하세요?",
        "이 장미 생화예요?", "꽃이 몇 송이예요?", "아까 받은 꽃 시들었어", "장미꽃 색깔 예쁘네"]


def cases2(seed=5, per_intent=300):
    rnd = random.Random(seed)
    out = {}

    def add(intent, pool):
        pool = sorted(set(pool))
        rnd.shuffle(pool)
        for t in pool[:per_intent]:
            out.setdefault(_ko_space_slips(t, rnd) if rnd.random() < 0.4 else t, intent)

    add("start", [f"{l}{w}{n} {g}{t}" for l, w, n, g, t in itertools.product(LEAD, WHO2, NOUN2, GIVE2, TAIL)])
    add("release", [f"{l}{r}{t}" for l, r, t in itertools.product(LEAD, REL2, TAIL)])
    add("put_back", [f"{l}{n}{r}{t}" for l, n, r, t in itertools.product(LEAD, ["", "꽃 ", "장미 "], PUT2, TAIL)])
    add("repick", [f"{l}{n}{r}{t}" for l, n, r, t in itertools.product(LEAD, ["", "꽃 ", "장미 "], REP2, TAIL)])
    add("continue", [f"{l}{r}{t}" for l, r, t in itertools.product(LEAD, CONT2, TAIL)])
    add("stop", [f"{l}{s}" for l, s in itertools.product(["", "루미야 ", "어 "], STOP2)])
    add("pause", [f"{l}{s}" for l, s in itertools.product(["", "루미야 ", "어 "], PAUSE2)])
    for t in NEG2:
        out.setdefault(f"루미야, {t}", None)
    return list(out.items())


# ---- a third set, written after all tuning and scored once, as written (the honest held-out number) ----
def cases3():
    out = {}
    lead = ["", "루미야 ", "루미 ", "헤이 루미 ", "저 루미야 "]
    start = ["꽃 한 송이만요", "장미 하나 받을게요", "그 장미 저 주세요", "꽃 주실 수 있으세요", "꽃 한 송이 부탁드려요",
             "장미 좀 갖다 줄래", "나도 꽃", "저도 장미 주세요", "꽃 하나만 건네줘요", "장미 가져다 줄 수 있어?", "로즈 한 송이 주세요",
             "꽃 내밀어 주세요", "장미꽃 하나 줘 봐", "꽃 좀 주라", "그 꽃 나 주면 안 돼?", "꽃 하나 주시겠어요", "장미 하나 주십쇼",
             "꽃 줘잉", "장미 한 송이 건네 주시겠습니까", "꽃을 저에게 주세요"]
    release = ["이제 놔 주셔도 돼요", "손 놓으세요", "잡았으니까 놓아요", "놔줘", "놓아 줘요", "됐어 놔", "제가 받았어요 놔 주세요",
               "꽉 잡았어", "이제 놓아도 됩니다", "손 펴 주세요"]
    put = ["장미 도로 갖다 놓으세요", "테이블에 내려놔 주세요", "그냥 제자리에 둬 주세요", "꽃 내려놔요", "원래 자리에 놔 줘",
           "꽃 테이블에 올려놔 주세요", "다시 내려놓아 주세요", "장미 탁자에 둬"]
    rep = ["다시 한 번 집어 줘", "떨어뜨렸어요", "꽃 떨어졌어요 다시 주세요", "놓쳤어요", "다시 줘요", "또 집어 주세요",
           "한 번만 더 줘", "다시 잡아 줄래요"]
    cont = ["계속하셔도 돼요", "계속 해 줄래", "이어서 해 주세요", "다시 시작하자", "계속 진행해", "하던 거 계속해요"]
    stop = ["멈춰요!", "그만해!", "스톱!", "정지", "Stop.", "멈춰 멈춰!", "그만 그만"]
    pause = ["잠깐!", "잠시만요", "잠깐만 기다려 주세요", "Hold on."]
    neg = ["꽃 냄새 맡아도 돼?", "장미 정말 예쁘네요", "그 꽃 어디서 샀어요?", "꽃 안 줘도 돼요", "장미 몇 송이 있어요?",
           "꽃 받으면 뭐 해?", "장미 주지 마세요", "꽃 색깔이 예쁘다"]
    for intent, pool in (("start", start), ("release", release), ("put_back", put), ("repick", rep), ("continue", cont),
                         ("stop", stop), ("pause", pause), (None, neg)):
        for l in lead:
            for t in pool:
                out.setdefault(l + t, intent)
    return list(out.items())

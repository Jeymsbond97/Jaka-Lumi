"""Self-check of assistant/wake_gate.py: Lumi answers only when called by name, or the reply to its own question.
Real cases from logs/lumi.log (2026-11-06 .. 2026-12-11) where it answered guests talking among themselves are kept
here as regressions. No robot, no models: python tests/test_wake_gate.py"""
from assistant import wake_gate as g

# ---- called by name: (words, the request left after the call) ----
CALLS = [
    ("루미야 저거 봐", "저거 봐"), ("루미, 이거 뭐야?", "이거 뭐야"), ("루미 이거 봐 줘", "이거 봐 줘"), ("루미 뭐 해?", "뭐 해"),
    ("이리 와 Lumi", "이리 와"), ("꽃 하나 주세요, Lumi.", "꽃 하나 주세요"),   # whisper's Latin name after Korean words
    ("Lumi.", ""), ("Lumi?", ""), ("Hey Lumi", ""), ("Hi Lumi.", ""), ("Hello, Lumi!", ""), ("Okay Lumi", ""),
    ("Wake up Lumi.", ""), ("Lumi, wake up.", ""), ("Hey Lumi, wake up!", ""), ("Lumi. Lumi. Lumi.", ""),
    ("루미야.", ""), ("루미야", ""), ("루미!", ""), ("루미?", ""), ("헤이 루미", ""), ("헤이루미", ""), ("하이 루미!", ""),
    ("루미 씨", ""), ("루미 씨!", ""), ("루미님", ""), ("안녕 루미야", ""), ("루미야 일어나", ""), ("일어나 루미야", ""),
    ("루미야. 루미야.", ""), ("누미야", ""), ("루비야!", ""), ("헤이 루비", ""), ("류미야", ""), ("Rumi.", ""), ("Hi, Loomi.", ""),
    ("Lummy?", ""), ("Hello, Rumi.", ""), ("고마워 루미야", ""), ("Thanks Lumi", ""), ("Bye, Lumi!", ""),
    # with the request in the same breath
    ("루미야, 화장실 어디예요?", "화장실 어디예요"), ("루미야 화장실 어디야", "화장실 어디야"), ("헤이 루미, 몇 시야?", "몇 시야"),
    ("루미 씨, 이 회사 뭐 하는 곳이에요?", "이 회사 뭐 하는 곳이에요"), ("루미 몇 살이야?", "몇 살이야"), ("루미 손 흔들어 줘", "손 흔들어 줘"),
    ("루미야 이리 와", "이리 와"), ("하이 루미야, 몇 살이야?", "몇 살이야"), ("뭐 해 루미?", "뭐 해"), ("화장실 어디예요, 루미?", "화장실 어디예요"),
    ("Lumi, what time is it?", "what time is it"), ("What time is it, Lumi?", "What time is it"), ("Lumi what time is it", "what time is it"),
    ("Lumi can you wave?", "can you wave"), ("Okay, Lumi, go home.", "go home"), ("Oh Lumi, sing a song", "sing a song"),
    ("Come here Lumi.", "Come here"), ("Stop Lumi.", "Stop"), ("Give me your hand Lumi.", "Give me your hand"),
    ("Hi Lumi. Go home.", "Go home"), ("Lumi. Look at me.", "Look at me"), ("Stop, 루미.", "Stop"), ("Lumi야 노래 불러 줘", "노래 불러 줘"),
    ("그리고 나랑, 루미야.", "그리고 나랑"), ("알아요, 루미야.", "알아요"), ("루미야, 쿳션 대표님 이름이 뭐예요?", "쿳션 대표님 이름이 뭐예요"),
    ("루미 씨 이리 와", "이리 와"), ("Lumi, Lumi, come here", "come here"),
]
# ---- greetings and small words alone: guests say them to each other (2026-12-11: "안녕하세요." woke Lumi 18 times) ----
NOT_CALLS = [
    "루미 고장났나", "루미 이거 뭐야", "루미 저거 봐", "루미 뭐 하는 로봇이야?", "루미 저래",   # mentions (review, 2026-12-11)
    "안녕하세요.", "안녕.", "안녕~", "안녕하십니까.", "하이.", "Hi.", "Hey.", "Hello.", "How are you?", "Hi, how are you?",
    "Wake up.", "일어나세요.", "네, 감사합니다.", "감사합니다.", "반갑습니다.", "네.", "Okay.", "Bye.", "잘 가.",
    # Lumi talked about, not called (third person)
    "루미 귀엽다", "루미 진짜 귀엽네", "저 로봇 루미래", "저 로봇 이름이 루미래요", "쟤 이름이 루미야", "저건 루미야",
    "루미가 인사드립니다", "안녕하세요. Lumi가 인사드립니다.", "루미입니다. 반갑습니다.", "루미는 뭐 하는 로봇이야?",
    "루미한테 물어봐", "루미 씨가 왔어요", "루미도 데려가자", "루미랑 사진 찍자", "루미 진짜 똑똑하네", "루미 말 잘하네",
    "I like Lumi.", "Lumi is cute", "Lumi's arm is long", "So Lumi is cute", "me and Lumi went there",
    "Hi. A big wave from Lumi.", "My name is Lumi.", "Lumi says hello.", "I want to talk to Lumi", "Your Lumi.",
    "안녕하세요. 이 로고에서 이름은 루미야.", "저희 가면 Lumi.",
    # not the name
    "일루미네이션 보러 가자", "루비 반지 예쁘다", "루미나리에 가 봤어?", "illumination is nice",
]
# ---- logs/lumi.log: guests' words Lumi answered though nobody called it and it had asked nothing ----
LOGGED = [
    "내일 어때요?", "잠시만요. 이거는", "괜찮네.", "아 그렇습니까? 서로 못 갇혀요.", "거기는...", "여기만 길어서",
    "대구가 있으면 어떠세요?", "그래가지고 안 되는 텐데", "안 치겠네. 안 치워.", "아멘", "공주가 안 좋아.",
    "그래서 이거 준비하실 때 다 오이 들어가면 더 좋아하는 듯.", "요건데 요건데 이렇게 슬램 기반인 제품이 있어요.",
    "아이 이게. 네. 네. 네.", "근데 이거 이해하시는 분이였어요?", "이사할 게 또 의외로 많지 않을 수도 있긴 한데",
    "경험이 이제 왔다.", "이 시간에서 열 시간인데. 근데 손도 세팅하는데 지금은 네 시간", "이거 없으면 여기 안에 있어요.",
    "아니 그게 왜 손을 잡지?", "깜짝이야.", "특정 포인트에만 가면 돼요? 네.", "날씨 어때요?", "그리고...",
    "우리가 미국에 법인이 하나 있잖아요.", "네, 안녕하세요.", "그런데 지금은", "조심해요. 조심해.", "아 불편하셨어요?",
    "그러면 그냥 말해주세요.", "원하는 날씨가 어때요?", "여기가 안 나와요. 여기가 안 나와요.", "아이, 나 뽑아야 돼.",
    "사는 거 같다.", "어려워, 어려워.", "어? 어? 어? 어? 어?", "아 그래요?", "볼펜이 저걸로 그래요?", "그것만 더.",
    "자, 가볍게 해주세요.", "오늘 날씨 어때요? 반가워요. 오늘 날씨 어때요?", "밥은 좀 이따 그런 거고.", "그래요?",
    "중국 브랜드인데요. 곳곳으로는 중국 넘버원입니다.", "저 큰일 날 좀 더 오래 좀 해봐주시겠어요?", "지금 없는데 이쪽에서",
    "잘 아세요? 오이스에 좀", "어디 어디가 많냐. 이거 빼고.", "여기 넣어봐.", "질문이 있다면. 한국말 잘 하시네요. 네 한국어 조금 알아요.",
    "비쏘러 오기야 하고", "아, 좀 맛있겠다. 그래서. 아.", "나머지는 다음주에 한다고? 여기를 해야 되는데.", "저쪽으로.",
    "여기에서 기속으로 타고 내려서", "여러분께 손 흔들어 인사드립니다.", "이걸로 보장. 여기 길이 안 나와요.",
    "동선을 하나 만들었을 때, 멀티는 것이 더 문제가 있는 것 같아요.", "저는 여기다 놓은 콘셉트는", "손님이 와서 왔는데 하나 뽑아주고",
    "그냥 그런 레이 아웃이니까. 내가 그린 레이 아웃이니까 이렇게 세우는 거 있잖아요.", "이렇게도 초콜릿이.", "아 여기가 모니클 빼는 거구나.",
    "It's not bad.", "Good job.", "You know what I feel like.", "It's not enough.", "What's going on?", "I love the voice.",
    "Two, they're talking to another person.", "That's too cold here.", "Is that blue?", "I love you.", "What is it?",
]
for words, rest in CALLS:
    d = g.decide(words)
    assert d.kind == "wake" and d.rest.rstrip("?!") == rest, (words, d)   # the ? / ! kept
for words in NOT_CALLS + LOGGED:
    d = g.decide(words)
    assert d.kind == "ignore", (words, d)
    assert g.decide(words, followup=True).kind == "followup", words     # the reply to Lumi's own question
assert g.decide("루미 귀엽다").why == "Lumi mentioned, not called" and g.decide("안녕하세요.").why == "no wake word"
assert g.decide("루미야, 뭐 보여?", followup=True) == g.decide("루미야, 뭐 보여?")   # a call is a call in the window too
assert g.called("Hey Lumi") and not g.called("Hey") and not g.called("")

# ---- Lumi's own words: the follow-up window opens only when they ask the person something ----
for said in ("네? 무엇을 도와드릴까요?", "쿳션은 서울에 있는 로봇 회사예요. 더 궁금하신 점이 있으세요?", "네, 말씀하세요.",
             "네, 듣고 있어요.", "Yes? How can I help?", "I'm listening.", "어디서 오셨어요?", "Is it for the demo?",
             "안녕하십니까, 저는 어시스턴트 로봇 루미입니다. 무엇을 도와드릴까요?"):
    assert g.asks(said), said
for said in ("저는 두 살이에요.", "네, 알겠어요.", "Thanks! That means a lot coming from you.", "I am glad you feel that way.",
             "Did you like it? I sang my best. Okay, that was the song.", "", "안녕히 가세요!"):
    assert not g.asks(said), said
for said in ("죄송해요, 잘 못 알아들었어요. 다시 한번 말씀해 주시겠어요?", "Sorry, I didn't catch that. Could you say it again?",
             "죄송해요, 무슨 말씀인지 잘 이해하지 못했어요."):
    assert g.asks_again(said), said
assert not g.asks_again("저는 두 살이에요. 더 궁금하신 점이 있으세요?")
print(f"ok: wake gate ({len(CALLS)} calls, {len(NOT_CALLS)} no calls, {len(LOGGED)} logged guests' words ignored)")

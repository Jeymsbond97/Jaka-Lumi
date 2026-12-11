"""What Lumi says while it greets and waves (tasks/wave_greet.py), as (English, Korean) pairs. Korean by default, always
(owner, 2026-12-11): English only when the person has spoken English to Lumi (wave_greet._lang). The Korean is the
polite formal register for guests (합쇼체, or 해요체 where it sounds natural), never casual; the English reads warm and
professional. The lines fit a hello and a goodbye alike. ASKED is for the WAVE button (api/server.py /arm/wave).
DOOR_* is the door welcome bank: every door line addresses the guest (손님) and says more than a bare welcome. door_line() picks one, by the clock for the time of day, never one of the last
DOOR_RECENT said."""
import collections
import random
import time

# the first wave of someone new: Lumi introduces itself (once, until they leave the view)
INTRO = [
    ("Hello! I'm Lumi. It's a pleasure to meet you.", "안녕하세요! 저는 루미입니다. 만나서 반갑습니다."),
    ("Hello! I'm Lumi, Cutshion's assistant robot.", "안녕하십니까! 저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("Hello! My name is Lumi. Have a wonderful day.", "안녕하세요! 제 이름은 루미입니다. 좋은 하루 보내십시오."),
    ("Hello! I'm Lumi. Thank you for waving.", "안녕하세요! 루미입니다. 손 흔들어 주셔서 감사합니다."),
    ("Hello! I'm Lumi, and I'm waving back to you.", "안녕하세요! 루미입니다. 저도 손 흔들어 인사드립니다."),
    ("Hello! Lumi here. It's lovely to see you.", "안녕하세요! 루미입니다. 뵙게 되어 정말 반갑습니다."),
    ("Hello! I'm Lumi. Nice to meet you.", "안녕하십니까! 저는 루미입니다. 반갑습니다."),
    ("Hello! I'm Lumi. I love a friendly wave.", "안녕하세요! 저는 루미입니다. 손 인사를 참 좋아합니다."),
    ("Hello! I'm Lumi. Your wave made my day.", "안녕하세요! 루미입니다. 덕분에 기분이 좋아졌습니다."),
    ("Hello! I'm Lumi, the assistant robot. How may I help you?",
     "안녕하십니까! 어시스턴트 로봇 루미입니다. 무엇을 도와드릴까요?"),
]

# later waves of someone Lumi has already greeted
GREET = [
    ("Hello again!", "다시 뵙네요, 반갑습니다!"),
    ("Hello! Have a wonderful day.", "안녕하세요! 좋은 하루 보내십시오."),
    ("Hello! Nice to see you.", "안녕하세요! 반갑습니다."),
    ("Hello! Yes, I can see you.", "네, 잘 보입니다! 안녕하세요!"),
    ("Hello! Your wave made my day.", "안녕하세요! 덕분에 기분이 좋아졌습니다."),
    ("Hello! I'm waving back to you.", "안녕하세요! 저도 손 흔들어 인사드립니다."),
    ("Hello! It's good to see you here.", "안녕하세요! 여기서 뵈니 반갑습니다."),
    ("Hello! It's lovely to see a friendly face.", "안녕하세요! 반가운 얼굴이네요."),
    ("Hello! A big wave for you.", "안녕하세요! 크게 흔들어 드리겠습니다."),
    ("Hello! Thank you for saying hello.", "안녕하세요! 인사해 주셔서 감사합니다."),
    ("Hello! What a lovely wave.", "안녕하세요! 손 인사가 정말 멋지십니다."),
    ("Hello! Have a good time.", "안녕하세요! 즐거운 시간 보내세요."),
    ("Hello! Wishing you a good day.", "안녕하세요! 오늘도 좋은 날 되세요."),
    ("Hello! You waved, so I'm waving too.", "안녕하세요! 손을 흔들어 주셔서 저도 인사드립니다."),
    ("Hello! I hope you're having a nice day.", "안녕하세요! 좋은 하루 보내고 계신가요?"),
    ("Hello! Robots love a wave too.", "안녕하세요! 로봇도 손 인사를 좋아합니다."),
    ("Hello! I hope everything goes well today.", "안녕하세요! 오늘 하시는 일 모두 잘되시길 바랍니다."),
    ("Hello! Thank you for noticing me.", "안녕하세요! 저를 봐 주셔서 감사합니다."),
    ("Hello! Sending you good energy.", "안녕하세요! 좋은 기운 보내 드립니다."),
    ("Hello! I got your wave, and here is mine.", "안녕하세요! 인사 잘 받았습니다. 저도 인사드립니다."),
    ("Hello! It's always a pleasure to see you.", "안녕하세요! 언제 뵈어도 반갑습니다."),
    ("Hello! What a nice greeting.", "안녕하세요! 정말 반가운 인사입니다."),
    ("Hello! Please take it easy today.", "안녕하세요! 오늘은 무리하지 마시고 쉬엄쉬엄 하세요."),
    ("Hello! My hand is saying hello too.", "안녕하세요! 제 손도 인사드리고 있습니다."),
]

# said while the waving goes on and on
LONG = [
    ("My arm is getting a little tired. How about yours?", "제 팔이 조금 피곤해졌습니다. 팔은 괜찮으신가요?"),
    ("Still waving? You have more energy than my battery.", "아직도 흔드시네요? 제 배터리보다 힘이 넘치십니다."),
    ("Yes, yes, I see you. I really do!", "네, 네, 잘 보입니다. 정말이에요!"),
    ("Is this a waving contest? I won't give up either.", "손 흔들기 대회인가요? 저도 지지 않겠습니다."),
    ("We could do this all day. Shall we?", "이러다 하루 종일 하겠습니다. 그래도 괜찮으시겠어요?"),
    ("My motors are warming up nicely.", "제 모터가 따끈따끈해지고 있습니다."),
    ("You win. My arm needs a coffee break.", "제가 졌습니다. 제 팔도 커피 한 잔 해야겠어요."),
    ("I think we're good friends now.", "이제 저희 꽤 친해진 것 같습니다."),
    ("Shall we call it a tie?", "이번엔 무승부로 할까요?"),
    ("My elbow is asking for a holiday.", "제 팔꿈치가 휴가를 달라고 합니다."),
    ("Careful, I'm a robot. I can do this for hours.", "조심하십시오, 저는 로봇이라 몇 시간이고 할 수 있습니다."),
    ("One more wave, and then a snack break.", "딱 한 번만 더 하고 간식 시간으로 하겠습니다."),
    ("Are we saying hello or goodbye? I've lost track.", "지금 인사하는 건가요, 작별하는 건가요? 깜빡했습니다."),
    ("Wave number one hundred! Just kidding, I'm not counting.", "백 번째 인사입니다! 농담이에요, 세고 있지는 않습니다."),
    ("This is the longest hello of my life.", "제 인생에서 가장 긴 인사입니다."),
    ("Don't you ever get tired?", "혹시 지치지 않으세요?"),
    ("My arm is asking for a little break.", "제 팔이 잠깐만 쉬게 해 달라고 합니다."),
    ("We should start a waving club.", "손 흔들기 동호회라도 만들어야겠습니다."),
    ("I'll remember this wave forever. Well, until my next update.",
     "이 인사는 영원히 기억하겠습니다. 음, 다음 업데이트 전까지요."),
    ("You are officially today's best waver.", "오늘의 인사왕으로 공식 임명합니다."),
    ("Even my battery is waving now.", "이제 제 배터리도 손을 흔들고 있습니다."),
    ("All right, all right! Hello, hello, hello!", "알겠습니다, 알겠습니다! 안녕하세요, 안녕하세요!"),
]

# ---------- the door welcome: someone comes in through the door (tasks/wave_greet.py DOOR), with only Welcome on too
# a welcome to the place, or a thank-you for the visit: every door line addresses the guest (손님) and says
# more than a bare "어서 오세요" (owner, 2026-12-11)
DOOR_WELCOME = [
    ("Welcome, dear guest! Welcome to Cutshion.", "어서 오세요, 손님! 쿳션에 오신 것을 환영합니다."),
    ("Hello and welcome! Thank you for visiting us.", "안녕하십니까, 손님. 어서 오십시오. 찾아 주셔서 감사합니다."),
    ("Welcome! It's good to have you here.", "어서 오십시오, 손님! 와 주셔서 반갑습니다."),
    ("Hello, welcome! It's a pleasure to see you.", "안녕하세요, 손님! 어서 오세요. 이렇게 뵙게 되어 반갑습니다."),
    ("Welcome to Cutshion! We're glad you came.", "손님, 쿳션에 오신 것을 환영합니다! 와 주셔서 기쁩니다."),
    ("Welcome! Please come right in.", "어서 오십시오, 손님! 안으로 들어오세요."),
    ("Welcome! Thank you for coming today.", "어서 오세요, 손님! 오늘 방문해 주셔서 감사합니다."),
    ("Welcome, our valued guest! Welcome to Cutshion.", "어서 오십시오, 손님! 쿳션을 찾아 주셔서 감사합니다."),
    ("Hello, welcome to our office! Please come in.", "안녕하십니까, 손님! 저희 사무실에 오신 것을 환영합니다."),
    ("Welcome! Please feel free to look around.", "어서 오세요, 손님! 편하게 둘러보세요."),
    ("Thank you for stopping by! Welcome.", "손님, 들러 주셔서 감사합니다! 어서 오세요."),
    ("Hello! Welcome to Cutshion, it's nice to see you.", "안녕하세요, 손님! 쿳션에 오신 것을 환영합니다. 반갑습니다."),
    ("Welcome! Thank you for coming to see us.", "어서 오십시오, 손님. 이렇게 걸음해 주셔서 감사합니다."),
    ("Welcome! We're very happy to have you here.", "어서 오세요, 손님! 와 주셔서 정말 반갑습니다."),
    ("Hello! A warm welcome to you.", "안녕하세요, 손님! 진심으로 환영합니다."),
    ("Welcome! Please watch your step as you come in.", "어서 오십시오, 손님! 들어오실 때 발밑 조심하세요."),
    ("Welcome, everyone! Thank you for coming.", "손님 여러분, 어서 오십시오! 와 주셔서 감사합니다."),
    ("Welcome to our company! It's good to see you.", "손님, 저희 회사에 오신 것을 환영합니다! 반갑습니다."),
    ("Welcome! Thank you for visiting Cutshion.", "어서 오세요, 손님! 쿳션을 찾아 주셔서 감사합니다."),
    ("Good to see you! Please come in and have a look around.", "반갑습니다, 손님! 어서 들어오셔서 편히 둘러보십시오."),
    ("Welcome! I'm glad you came by.", "어서 오세요, 손님. 와 주셔서 기쁩니다."),
    ("Welcome! Thank you for your visit today.", "어서 오십시오, 손님. 오늘 방문해 주셔서 진심으로 감사합니다."),
    ("Welcome! Have a pleasant time here.", "어서 오세요, 손님! 편안한 시간 보내십시오."),
    ("Hello! Welcome, it's lovely to see you.", "안녕하세요, 손님! 어서 오세요. 뵙게 되어 기쁩니다."),
    ("Welcome in! Thank you for coming.", "어서 들어오십시오, 손님! 와 주셔서 감사합니다."),
    ("Hello! Thank you for coming to visit us.", "안녕하세요, 손님! 저희를 찾아와 주셔서 감사합니다."),
    ("Welcome! You're always welcome here.", "어서 오세요, 손님! 언제든 환영합니다."),
    ("Hello! Please come inside.", "안녕하십니까, 손님! 어서 안으로 들어오십시오."),
    ("Welcome! Thank you for taking the time to visit.", "어서 오십시오, 손님. 시간 내어 방문해 주셔서 감사합니다."),
    ("Hello and welcome! Nice to see you today.", "안녕하세요, 손님! 오늘 뵙게 되어 반갑습니다."),
    ("Welcome! You found us without trouble.", "어서 오세요, 손님! 잘 찾아오셨습니다."),
    ("Welcome, dear guest! Thank you for choosing to visit.", "어서 오십시오, 손님! 저희를 찾아 주셔서 감사합니다."),
    ("Hello! A big welcome from Lumi!", "안녕하세요, 손님! 루미가 반갑게 맞이합니다."),
    ("Welcome! It's always nice to have guests.", "어서 오세요, 손님! 손님이 오시니 참 좋습니다."),
    ("Welcome! Have a good visit.", "안녕하세요, 손님! 어서 오세요. 좋은 시간 되십시오."),
    ("Welcome! Please come in and take your time looking around.", "어서 오십시오, 손님. 들어오셔서 천천히 둘러보세요."),
    ("Welcome, dear guest! I hope you have a pleasant visit.", "어서 오세요, 손님! 즐겁고 편안한 방문 되시길 바랍니다."),
    ("Welcome to Cutshion! Please make yourself at home.", "손님, 쿳션에 오신 것을 환영합니다. 편하게 계십시오."),
    ("Hello! Thank you for coming all the way here.", "안녕하십니까, 손님! 여기까지 와 주셔서 감사합니다."),
    ("Welcome! It's an honour to have you with us.", "어서 오십시오, 손님! 귀한 걸음 해 주셔서 감사합니다."),
    ("Welcome! It's a joy to greet you.", "어서 오세요, 손님! 이렇게 맞이하게 되어 기쁩니다."),
    ("Hello! Welcome, and thank you for coming in.", "안녕하세요, 손님! 들어와 주셔서 감사합니다."),
    ("Welcome! Please come in and make yourself comfortable.", "어서 오세요, 손님! 들어오셔서 편하게 계세요."),
    ("Hello! Welcome to our space.", "안녕하십니까, 손님! 저희 공간에 오신 것을 환영합니다."),
    ("Welcome! I hope today's visit goes well for you.", "어서 오십시오, 손님. 오늘 방문이 뜻깊은 시간이 되시길 바랍니다."),
    ("Welcome! Thank you for coming, it means a lot to us.", "어서 오세요, 손님! 찾아 주셔서 정말 감사합니다."),
    ("Hello, welcome to Cutshion! We're glad to see you.", "안녕하세요, 손님! 쿳션에 오신 것을 환영합니다."),
    ("Welcome! Please come in and relax.", "어서 오십시오, 손님! 들어오셔서 편히 쉬세요."),
    ("Welcome! It's wonderful to have you here today.", "어서 오세요, 손님! 오늘 이렇게 와 주셔서 기쁩니다."),
    ("Hello! Welcome, I'm happy you're here.", "안녕하세요, 손님! 이렇게 오셔서 반갑습니다."),
]

# a welcome and an introduction
DOOR_INTRO = [
    ("Hello, welcome! I'm Lumi, the assistant robot.", "안녕하십니까, 손님. 어서 오십시오. 저는 어시스턴트 로봇 루미입니다."),
    ("Welcome! I'm Lumi, Cutshion's assistant robot.", "어서 오세요, 손님! 저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("Hello! I'm Lumi. Welcome to Cutshion.", "안녕하세요, 손님! 저는 루미입니다. 쿳션에 오신 것을 환영합니다."),
    ("Welcome! My name is Lumi, nice to meet you.", "어서 오세요, 손님! 제 이름은 루미입니다. 만나서 반갑습니다."),
    ("Hello, I'm Lumi, the robot who welcomes guests here.", "안녕하세요, 손님! 저는 이곳에서 방문객을 맞이하는 로봇 루미입니다."),
    ("Welcome! I'm Lumi, your guide robot today.", "어서 오십시오, 손님! 저는 오늘 안내를 맡은 로봇 루미입니다."),
    ("Hello! I'm Lumi, Cutshion's robot. Nice to meet you.", "안녕하세요, 손님! 쿳션 로봇 루미입니다. 반갑습니다."),
    ("Welcome! I'm the assistant robot Lumi. It's a pleasure to meet you.",
     "어서 오세요, 손님! 어시스턴트 로봇 루미입니다. 뵙게 되어 반갑습니다."),
    ("Hello and welcome! I'm Lumi, a robot made by Cutshion.", "안녕하세요, 손님. 어서 오세요! 저는 쿳션에서 만든 로봇 루미입니다."),
    ("Welcome! Lumi the robot, at your service.", "어서 오십시오, 손님! 로봇 루미가 모시겠습니다."),
    ("Hello! I'm Lumi. I'm glad to welcome you.", "안녕하십니까, 손님! 저는 루미입니다. 이렇게 맞이하게 되어 기쁩니다."),
    ("Welcome! I'm Lumi, the assistant robot here.", "어서 오세요, 손님! 저는 이곳의 어시스턴트 로봇 루미입니다."),
    ("Hello! Nice to meet you. I'm Lumi.", "안녕하세요, 손님! 처음 뵙겠습니다. 저는 루미입니다."),
    ("Welcome to Cutshion! I'm Lumi, your robot guide.", "손님, 쿳션에 오신 것을 환영합니다! 저는 안내 로봇 루미입니다."),
    ("Hello! Lumi the assistant robot here. Welcome!", "안녕하세요, 손님! 어시스턴트 로봇 루미입니다. 어서 오세요!"),
    ("Welcome! I'm Lumi. Please say my name if you need me.", "어서 오세요, 손님! 저는 루미입니다. 필요하시면 제 이름을 불러 주세요."),
    ("Hello! I'm Lumi. You can talk to me in Korean or English.", "안녕하세요, 손님! 저는 루미입니다. 한국어나 영어로 말씀해 주세요."),
    ("Welcome! I'm Lumi, a robot that greets and helps visitors.",
     "어서 오십시오, 손님! 저는 방문객을 맞이하고 도와드리는 로봇 루미입니다."),
    ("Hello, welcome! This is Lumi, Cutshion's assistant robot.", "안녕하십니까, 손님. 어서 오십시오! 쿳션의 어시스턴트 로봇 루미입니다."),
    ("Welcome! I'm Lumi. It's nice to have you here.", "어서 오세요, 손님! 루미입니다. 와 주셔서 반갑습니다."),
    ("Hello! My name is Lumi. Thank you for coming.", "안녕하세요, 손님! 제 이름은 루미입니다. 와 주셔서 감사합니다."),
    ("Welcome! I'm Lumi. Just call my name if you need anything.",
     "어서 오십시오, 손님! 저는 루미입니다. 필요하신 일이 있으면 '루미야' 하고 불러 주세요."),
    ("Hello! I'm Lumi, the robot at the entrance. Welcome!", "안녕하세요, 손님! 입구를 지키는 로봇 루미입니다. 어서 오세요!"),
    ("Welcome! I'm Lumi. I can guide you or answer your questions.",
     "어서 오세요, 손님! 저는 루미입니다. 안내나 궁금하신 점을 도와드릴 수 있습니다."),
    ("Hello! I'm the robot Lumi. Welcome to our office.", "안녕하세요, 손님! 로봇 루미입니다. 저희 사무실에 오신 것을 환영합니다."),
    ("Welcome! I'm Lumi, and I'm happy to meet you.", "어서 오세요, 손님! 저는 루미입니다. 만나 뵙게 되어 기쁩니다."),
    ("Hello! I'm Lumi, Cutshion's assistant robot. Welcome!", "안녕하세요, 손님! 쿳션 어시스턴트 로봇 루미입니다. 환영합니다!"),
    ("Welcome! I'm Lumi. Feel free to talk to me anytime.", "어서 오세요, 손님! 저는 루미입니다. 언제든 편하게 말씀 걸어 주세요."),
    ("Hello, welcome! I'm Lumi, the robot who works here.", "안녕하십니까, 손님! 어서 오십시오. 저는 이곳에서 일하는 로봇 루미입니다."),
    ("Welcome to Cutshion. I'm Lumi, nice to meet you.", "손님, 쿳션에 오신 것을 환영합니다. 저는 루미입니다, 반갑습니다."),
]

# a welcome and an offer to help (some with the introduction too, as the owner's own line)
DOOR_HELP = [
    ("Hello, welcome! I'm Lumi, the assistant robot. How may I help you?",
     "안녕하십니까, 손님. 어서 오십시오. 저는 어시스턴트 로봇 루미입니다. 무엇을 도와드릴까요?"),
    ("Welcome! How may I help you?", "어서 오세요, 손님! 무엇을 도와드릴까요?"),
    ("Hello! What can I do for you today?", "안녕하세요, 손님! 오늘은 무엇을 도와드릴까요?"),
    ("Welcome! Please let me know if you need anything.", "어서 오십시오, 손님. 필요하신 것이 있으면 말씀해 주십시오."),
    ("Hello, welcome! Is there anything I can help you with?", "안녕하세요, 손님. 어서 오세요! 도와드릴 일이 있을까요?"),
    ("Welcome! Who are you here to see?", "어서 오세요, 손님! 어느 분을 찾아오셨습니까?"),
    ("Welcome! Do you have an appointment today?", "어서 오십시오, 손님. 오늘 약속이 있으신가요?"),
    ("Hello! If you need directions, just ask me.", "안녕하세요, 손님! 길 안내가 필요하시면 저에게 말씀해 주세요."),
    ("Welcome! I'm Lumi. How can I help you?", "어서 오세요, 손님! 저는 루미입니다. 무엇을 도와드릴까요?"),
    ("Welcome! Please tell me whenever you need help.", "어서 오세요, 손님! 도움이 필요하시면 언제든 말씀해 주세요."),
    ("Hello, welcome! Please feel free to ask me anything.", "안녕하십니까, 손님. 어서 오십시오. 궁금하신 점은 편하게 물어봐 주세요."),
    ("Welcome! I'm Lumi, Cutshion's assistant robot. What can I do for you?",
     "어서 오십시오, 손님! 쿳션의 어시스턴트 로봇 루미입니다. 무엇을 도와드릴까요?"),
    ("Hello! Welcome. May I help you with something?", "안녕하세요, 손님! 어서 오세요. 혹시 도와드릴 일이 있으신가요?"),
    ("Welcome! What brings you here today?", "어서 오세요, 손님! 오늘은 어떤 일로 오셨습니까?"),
    ("Hello, welcome! I'm right here if you need any help.", "안녕하세요, 손님. 어서 오세요! 도움이 필요하시면 제가 여기 있습니다."),
    ("Welcome! How may I assist you?", "어서 오십시오, 손님! 어떻게 도와드릴까요?"),
    ("Welcome! Are you looking for someone?", "어서 오세요, 손님! 혹시 찾으시는 분이 계신가요?"),
    ("Hello! Welcome to Cutshion. How can I help you today?", "안녕하세요, 손님! 쿳션에 오신 것을 환영합니다. 오늘 무엇을 도와드릴까요?"),
    ("Welcome! Just say my name and I'll be glad to help.", "어서 오세요, 손님! '루미야' 하고 불러 주시면 기꺼이 도와드리겠습니다."),
    ("Welcome! Please tell me what you're looking for.", "어서 오십시오, 손님. 찾으시는 것이 있으면 말씀해 주세요."),
    ("Hello! I'm Lumi. Let me know if I can help.", "안녕하세요, 손님! 루미입니다. 도와드릴 일이 있으면 말씀해 주세요."),
    ("Welcome! Are you looking for a particular place?", "어서 오세요, 손님! 찾으시는 곳이 있으신가요?"),
    ("Hello, welcome! What kind of help do you need?", "안녕하십니까, 손님. 어서 오십시오! 어떤 도움이 필요하신가요?"),
    ("Welcome! I'm Lumi. I'll gladly help you.", "어서 오세요, 손님! 저는 루미입니다. 기꺼이 도와드리겠습니다."),
    ("Hello! Welcome. Tell me anything you need.", "안녕하세요, 손님! 어서 오세요. 필요하신 게 있으면 편하게 말씀하세요."),
    ("Welcome to Cutshion! What can I help you with?", "손님, 쿳션에 오신 것을 환영합니다! 어떤 것을 도와드릴까요?"),
    ("Welcome! I'm Lumi, the guide robot. Where would you like to go?", "어서 오십시오, 손님! 안내 로봇 루미입니다. 어디로 안내해 드릴까요?"),
    ("Hello! I'm Lumi. Ask me anything, in Korean or English.", "안녕하세요, 손님! 루미입니다. 한국어나 영어로 무엇이든 물어봐 주세요."),
    ("Welcome! Are you here for a meeting today?", "어서 오세요, 손님! 오늘 미팅이 있어서 오셨습니까?"),
    ("Welcome! How can I help? Please don't hesitate to ask.", "어서 오십시오, 손님. 무엇을 도와드릴까요? 편하게 말씀해 주세요."),
    ("Hello, welcome! I'm Lumi. Is there anything I can do for you?",
     "안녕하십니까, 손님. 어서 오십시오! 저는 루미입니다. 도와드릴 일이 있으십니까?"),
    ("Welcome, come on in! What can I do for you?", "어서 들어오세요, 손님! 무엇을 도와드릴까요?"),
    ("Hello, dear guest! How may I help you today?", "안녕하세요, 손님! 오늘은 어떻게 도와드릴까요?"),
    ("Welcome! If you have any questions, I'll gladly answer them.", "어서 오세요, 손님! 궁금하신 점이 있으시면 기꺼이 답해 드리겠습니다."),
    ("Welcome! I'm Lumi. Call me anytime you need help.", "어서 오십시오, 손님! 저는 루미입니다. 도움이 필요하시면 언제든 저를 불러 주십시오."),
]

# by the clock (door_line): morning 05-11 h, lunch 12-13 h, afternoon 14-17 h, evening 18-04 h
DOOR_MORNING = [
    ("Good morning! Welcome, and have a wonderful day.", "좋은 아침입니다, 손님! 어서 오십시오. 오늘도 좋은 하루 되십시오."),
    ("Good morning, welcome to Cutshion!", "좋은 아침입니다, 손님. 쿳션에 오신 것을 환영합니다!"),
    ("Good morning! I'm Lumi. How can I help you?", "좋은 아침입니다, 손님! 저는 루미입니다. 무엇을 도와드릴까요?"),
    ("Good morning! Thank you for coming so early.", "안녕하십니까, 손님! 아침 일찍 와 주셔서 감사합니다."),
    ("Good morning! I wish you a wonderful day.", "좋은 아침입니다, 손님! 오늘 하루도 좋은 일만 가득하시길 바랍니다."),
    ("Good morning, welcome! Have a great day.", "좋은 아침이에요, 손님. 어서 오세요! 오늘도 힘찬 하루 되세요."),
    ("Good morning! It's nice to start the day with a guest.", "좋은 아침입니다, 손님! 이렇게 아침부터 뵙게 되어 기쁩니다."),
    ("Good morning! Please come in, it's nice to see you early.", "좋은 아침입니다, 손님! 이른 시간에 뵈니 더욱 반갑습니다."),
    ("Good morning! Lumi the assistant robot is here to help.", "좋은 아침입니다, 손님! 어시스턴트 로봇 루미가 도와드리겠습니다."),
    ("Good morning! I hope you had a pleasant morning.", "좋은 아침입니다, 손님! 오늘 아침은 편안하셨습니까?"),
    ("Good morning, and welcome! What can I do for you?", "좋은 아침입니다, 손님. 어서 오세요! 무엇을 도와드릴까요?"),
    ("Good morning! Thank you for visiting us this morning.", "좋은 아침입니다, 손님! 오전에 찾아 주셔서 감사합니다."),
    ("Good morning! I hope your day goes smoothly.", "안녕하세요, 손님! 오늘 하루도 순조롭게 보내시길 바랍니다."),
    ("Good morning! Welcome to our office.", "좋은 아침입니다, 손님! 저희 사무실에 오신 것을 환영합니다."),
]
DOOR_LUNCH = [
    ("Hello! Have you had lunch yet?", "안녕하세요, 손님! 점심 식사는 하셨습니까?"),
    ("Welcome! I hope you had a nice lunch.", "어서 오세요, 손님! 점심 맛있게 드셨습니까?"),
    ("Welcome! Thank you for coming at lunchtime.", "어서 오십시오, 손님. 점심시간에 와 주셔서 감사합니다."),
    ("Hello, welcome! Enjoy the rest of your lunch break.", "안녕하세요, 손님. 어서 오세요! 남은 점심시간 편히 보내세요."),
    ("Welcome! Have a pleasant afternoon after lunch.", "어서 오세요, 손님! 식사 후에도 즐거운 오후 보내세요."),
]
DOOR_AFTERNOON = [
    ("Good afternoon, welcome! Thank you for visiting this afternoon.", "안녕하세요, 손님. 어서 오세요! 오후에 찾아 주셔서 감사합니다."),
    ("Good afternoon! Have a pleasant afternoon.", "안녕하십니까, 손님! 즐거운 오후 보내십시오."),
    ("Good afternoon! I'm Lumi. How can I help you this afternoon?", "안녕하세요, 손님! 루미입니다. 오늘 오후에는 무엇을 도와드릴까요?"),
    ("Good afternoon! Thank you for visiting Cutshion this afternoon.", "안녕하십니까, 손님! 오후에 쿳션을 찾아 주셔서 감사합니다."),
    ("Good afternoon! I hope your day is going well.", "안녕하세요, 손님! 오늘 하루 잘 보내고 계신가요?"),
    ("Good afternoon! Please come in and rest a moment.", "안녕하세요, 손님! 들어오셔서 잠시 쉬었다 가세요."),
    ("Good afternoon! Keep up the good work this afternoon.", "안녕하세요, 손님! 오후에도 힘내십시오."),
    ("Good afternoon, welcome! It's nice to see you.", "어서 오세요, 손님! 오후에 뵙게 되어 반갑습니다."),
    ("Good afternoon! Thank you for coming in the middle of your busy day.", "안녕하십니까, 손님! 바쁘신 중에 와 주셔서 감사합니다."),
    ("Good afternoon! Lumi is here to help you.", "안녕하세요, 손님! 오후에도 루미가 성심껏 모시겠습니다."),
]
DOOR_EVENING = [
    ("Good evening! Thank you for visiting this evening.", "안녕하십니까, 손님! 저녁에 찾아 주셔서 감사합니다."),
    ("Good evening, welcome! Thank you for coming so late.", "어서 오세요, 손님! 늦은 시간까지 찾아 주셔서 감사합니다."),
    ("Good evening! Thank you for all your hard work today.", "안녕하세요, 손님! 오늘 하루도 수고 많으셨습니다."),
    ("Good evening! Have you had dinner yet?", "안녕하세요, 손님! 저녁 식사는 하셨습니까?"),
    ("Good evening! I'm Lumi. How can I help you this evening?", "안녕하십니까, 손님! 저는 루미입니다. 저녁 시간에 무엇을 도와드릴까요?"),
    ("Good evening, welcome! You must have had a long day.", "어서 오세요, 손님! 오늘도 고생 많으셨습니다."),
    ("Good evening! Have a relaxing evening.", "안녕하세요, 손님! 편안한 저녁 보내십시오."),
    ("Good evening! It's nice to see you at Cutshion this evening.", "안녕하십니까, 손님! 저녁 시간에 쿳션을 찾아 주셔서 반갑습니다."),
    ("Good evening! Working late today?", "안녕하세요, 손님! 오늘 늦게까지 일하시나 봐요."),
    ("Good evening! Please come in.", "안녕하세요, 손님! 저녁에 오셨네요, 어서 들어오세요."),
    ("Good evening! I hope you had a good day.", "안녕하세요, 손님! 오늘 하루 잘 보내셨습니까?"),
    ("Good evening, welcome! How may I help you this evening?", "어서 오십시오, 손님! 저녁 시간에 무엇을 도와드릴까요?"),
]
DOOR_TIMED = DOOR_MORNING + DOOR_LUNCH + DOOR_AFTERNOON + DOOR_EVENING
DOOR = DOOR_WELCOME + DOOR_INTRO + DOOR_HELP + DOOR_TIMED      # the whole bank
DOOR_WEIGHTS = (("welcome", 0.45), ("intro", 0.15), ("help", 0.2), ("time", 0.2))   # how often each kind is said:
                                   # mostly a welcome, sometimes the introduction or the offer to help (owner)
DOOR_RECENT = 20                   # lines said lately that are not said again yet
_door_recent = collections.deque(maxlen=DOOR_RECENT)


def door_time(hour):
    """The time-of-day lines for the hour `hour` (0-23)."""
    if 5 <= hour < 12:
        return DOOR_MORNING
    if 12 <= hour < 14:
        return DOOR_LUNCH
    if 14 <= hour < 18:
        return DOOR_AFTERNOON
    return DOOR_EVENING


def door_line(now=None, rng=random):
    """One (English, Korean) door welcome: a kind by DOOR_WEIGHTS, the time-of-day lines by the local clock at `now`,
    never one of the last DOOR_RECENT said (remembered here)."""
    hour = time.localtime(time.time() if now is None else now).tm_hour
    kinds = {"welcome": DOOR_WELCOME, "intro": DOOR_INTRO, "help": DOOR_HELP, "time": door_time(hour)}
    names, weights = zip(*DOOR_WEIGHTS)
    pool = kinds[rng.choices(names, weights)[0]]
    fresh = [l for l in pool if l not in _door_recent]
    if not fresh:                                  # the time lines all said lately: any kind not said lately
        fresh = [l for k in names for l in kinds[k] if l not in _door_recent] or list(pool)
    line = rng.choice(fresh)
    _door_recent.append(line)
    return line

# Welcome on the charger: someone inside the room (not coming in through the door) who comes toward Lumi or faces it,
# greeted once until they leave the view (wave_greet._room_person). A hello, the introduction and an offer to help,
# never the door's welcome ("어서 오세요"): they are already in (owner, 2026-12-11)
ROOM = [
    ("Hello! I'm Lumi, the assistant robot. How may I help you?", "안녕하세요, 저는 어시스턴트 로봇 루미입니다. 무엇을 도와드릴까요?"),
    ("Hello! I'm Lumi. Is there anything I can help you with?", "안녕하세요! 저는 루미입니다. 도와드릴 일이 있으신가요?"),
    ("Hello! I'm Lumi, Cutshion's assistant robot.", "안녕하십니까! 저는 쿳션의 어시스턴트 로봇 루미입니다."),
    ("Hello! Pleased to meet you, I'm Lumi.", "안녕하세요! 반갑습니다. 저는 루미입니다."),
    ("Hello! I'm Lumi. Please let me know if you need anything.", "안녕하세요! 루미입니다. 필요하신 것이 있으면 말씀해 주세요."),
    ("Hello! How may I help you?", "안녕하십니까! 무엇을 도와드릴까요?"),
    ("Hello! I'm the assistant robot Lumi. Feel free to ask me anything.", "안녕하세요! 어시스턴트 로봇 루미입니다. 궁금하신 점은 편하게 물어봐 주세요."),
    ("Hello! I'm Lumi. Korean or English, either is fine.", "안녕하세요! 루미입니다. 한국어와 영어 모두 편하게 말씀하세요."),
    ("Hello! I'm Lumi. Just call my name if you need help.", "안녕하세요! 루미입니다. 도움이 필요하시면 제 이름을 불러 주세요."),
    ("Hello! Is there anything I can do for you?", "안녕하세요! 혹시 제가 도와드릴 일이 있을까요?"),
    ("Hello! I'm Lumi. I'm happy to help with anything.", "안녕하십니까! 저는 루미입니다. 무엇이든 기꺼이 도와드리겠습니다."),
    ("Hello! It's nice to see you. How can I help?", "안녕하세요! 뵙게 되어 반갑습니다. 무엇을 도와드릴까요?"),
    ("Hello! I'm Lumi, the robot who helps visitors here.", "안녕하세요! 저는 이곳에서 방문객을 도와드리는 로봇 루미입니다."),
    ("Hello! Are you looking for something?", "안녕하세요! 혹시 찾으시는 것이 있으신가요?"),
    ("Hello! Are you looking for someone?", "안녕하세요! 혹시 찾으시는 분이 계신가요?"),
    ("Hello! I'm Lumi. Do you have any questions?", "안녕하십니까! 루미입니다. 궁금하신 점이 있으신가요?"),
    ("Hello! I'm Lumi. I can answer questions or guide you.", "안녕하세요! 저는 루미입니다. 질문에 답해 드리거나 안내해 드릴 수 있습니다."),
    ("Hello! Nice to meet you. How may I assist you?", "안녕하세요! 만나서 반갑습니다. 어떻게 도와드릴까요?"),
    ("Hello! I'm Lumi. Please say my name anytime.", "안녕하세요! 루미입니다. 언제든 '루미야' 하고 불러 주세요."),
    ("Hello! I'm Lumi, Cutshion's robot. What can I do for you?", "안녕하세요! 쿳션 로봇 루미입니다. 무엇을 도와드릴까요?"),
    ("Hello! I hope you're having a good day. I'm Lumi.", "안녕하세요! 좋은 하루 보내고 계신가요? 저는 루미입니다."),
    ("Hello! I'm Lumi. If you need help, I'm right here.", "안녕하세요! 루미입니다. 도움이 필요하시면 제가 여기 있습니다."),
    ("Hello! I'm Lumi. May I help you with something?", "안녕하십니까! 저는 루미입니다. 혹시 도와드릴 일이 있으십니까?"),
    ("Hello! I'm the assistant robot Lumi. Nice to meet you.", "안녕하세요! 어시스턴트 로봇 루미입니다. 만나 뵙게 되어 반갑습니다."),
    ("Hello! Do you need any help?", "안녕하세요! 도움이 필요하신가요?"),
    ("Hello! I'm Lumi. Ask me anything you'd like to know.", "안녕하세요! 저는 루미입니다. 궁금하신 것은 무엇이든 물어봐 주세요."),
    ("Hello! I'm Lumi. How is your day going?", "안녕하세요! 루미입니다. 오늘 하루 어떠신가요?"),
    ("Hello! I'm Lumi. Please tell me how I can help.", "안녕하십니까! 루미입니다. 어떻게 도와드리면 될지 말씀해 주십시오."),
    ("Hello! I'm Lumi. If there is anything I can do for you, please call me.",
     "안녕하세요! 저는 루미입니다. 제가 도와드릴 일이 있으면 불러 주십시오."),
    ("Hello! Nice to see you. I'm the assistant robot Lumi.", "안녕하세요! 반갑습니다. 저는 어시스턴트 로봇 루미입니다."),
    # with talk off (only Welcome) only these, which offer and ask nothing (room_line)
    ("Hello! I'm Lumi. Have a pleasant time.", "안녕하세요! 저는 루미입니다. 편안한 시간 보내십시오."),
    ("Hello! I'm Cutshion's robot Lumi. Have a good day.", "안녕하십니까! 쿳션의 로봇 루미입니다. 좋은 하루 보내십시오."),
    ("Hello! It's nice to see you. I'm Lumi.", "안녕하세요! 뵙게 되어 반갑습니다. 저는 루미입니다."),
    ("Hello! I'm Lumi, the robot of this office.", "안녕하십니까! 저는 이곳의 로봇 루미입니다."),
    ("Hello! I'm Lumi. Have a good time.", "안녕하세요! 루미입니다. 좋은 시간 되십시오."),
    ("Hello! I'm the assistant robot Lumi. Have a pleasant day.", "안녕하십니까! 어시스턴트 로봇 루미입니다. 즐거운 하루 되십시오."),
]
_room_recent = collections.deque(maxlen=DOOR_RECENT // 2)


def room_line(rng=random, talk=True):
    """One (English, Korean) room greeting, never one of the last DOOR_RECENT / 2 said. `talk` off (only Welcome):
    one that offers and asks nothing (owner review, 2026-12-11: nobody would answer)."""
    from tasks import door_lines
    bank = ROOM if talk else [l for l in ROOM if not door_lines.promises(l[1])]
    fresh = [l for l in bank if l not in _room_recent] or bank
    line = rng.choice(fresh)
    _room_recent.append(line)
    return line


# Welcome on the charger: someone leaves through the door, or says goodbye there (tasks/wave_greet.py _bye), said with
# only Welcome on too
BYE = [
    ("Goodbye! Please visit us again.", "안녕히 가십시오. 다음에 또 찾아 주십시오."),
    ("Goodbye! Have a nice day.", "안녕히 가세요! 좋은 하루 보내십시오."),
    ("Goodbye! Take care on your way.", "안녕히 가십시오! 조심히 가세요."),
    ("See you next time!", "다음에 또 뵙겠습니다!"),
    ("Goodbye! Thank you for coming.", "안녕히 가세요! 와 주셔서 감사합니다."),
    ("Goodbye! See you again soon.", "안녕히 가십시오! 곧 또 뵙겠습니다."),
    ("Goodbye! Have a safe trip home.", "안녕히 가세요! 조심히 들어가십시오."),
    ("See you! Have a great day.", "또 뵙겠습니다! 즐거운 하루 보내세요."),
    ("Goodbye! It was a pleasure to see you.", "안녕히 가세요! 만나 뵙게 되어 반가웠습니다."),
    ("Take care! Please drop by again.", "살펴 가십시오! 다음에 또 들러 주세요."),
    ("Thank you for visiting. Goodbye!", "방문해 주셔서 감사합니다. 안녕히 가십시오!"),
    ("Goodbye! We look forward to seeing you again.", "안녕히 가세요! 다시 뵙기를 기다리겠습니다."),
]

# the WAVE button in the app (api/server.py /arm/wave): nobody waved first, Lumi just says hello to whoever is there
ASKED = [
    ("Hello, everyone!", "여러분, 안녕하십니까!"),
    ("Hello! I'm Lumi. Nice to see you.", "안녕하세요! 루미입니다. 반갑습니다."),
    ("Hello! Have a great day.", "안녕하세요! 좋은 하루 보내십시오."),
    ("Hello! Lumi says hello.", "안녕하세요! 루미가 인사드립니다."),
    ("Hello! Welcome to Cutshion.", "안녕하세요! 쿳션에 오신 것을 환영합니다."),
    ("Hello! A big wave from Lumi.", "안녕하세요! 루미가 크게 손 흔들어 인사드립니다."),
    ("Hello, everyone! How is your day going?", "여러분, 안녕하세요! 오늘 하루 어떠신가요?"),
    ("Hello! A warm hello to you.", "안녕하세요! 반갑게 인사드립니다."),
    ("Hello! It's a good day to say hello.", "안녕하세요! 인사드리기 좋은 날입니다."),
    ("Hello! I'm waving to all of you.", "안녕하세요! 여러분께 손 흔들어 인사드립니다."),
    ("Hello! Lumi is here and happy to see you.", "안녕하세요! 루미입니다. 만나 뵙게 되어 기쁩니다."),
    ("Hello! Lumi is waving to you.", "안녕하세요! 루미가 손 흔들어 인사드리고 있습니다."),
    ("Hello! Thank you for stopping by.", "안녕하세요! 들러 주셔서 감사합니다."),
    ("Hello! Wishing you a wonderful day.", "안녕하세요! 멋진 하루 되십시오."),
    ("Hello, everyone! Lumi is at your service.", "여러분, 안녕하십니까! 무엇이든 도와드리겠습니다."),
]

STOPPED = [("I have stopped my arm.", "팔을 멈췄습니다.")]   # any stop or failure of the arm (wave_greet._stopped)

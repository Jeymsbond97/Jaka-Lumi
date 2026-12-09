"""What Lumi says while it waves back at someone (tasks/wave_greet.py), (English, Korean). One language per wave,
picked at random: a passer-by's language is not known. The lines fit a hello and a goodbye alike.
ASKED is for the WAVE button (api/server.py /arm/wave), said only with Greeter or Patrol on."""

# the first wave of someone new: Lumi introduces itself (once, until they leave the view)
INTRO = [
    ("Hi! I'm Lumi. Nice to meet you!", "안녕하세요! 저는 루미예요. 만나서 반가워요!"),
    ("Hello! I'm Lumi, the robot of Cutshion!", "안녕하세요! 저는 컷션의 로봇 루미예요!"),
    ("Hi there! My name is Lumi. Have a great day!", "안녕하세요! 제 이름은 루미예요. 좋은 하루 보내세요!"),
    ("Hello! I'm Lumi. Thanks for waving!", "안녕하세요! 루미예요. 손 흔들어 주셔서 고마워요!"),
    ("Hey! I'm Lumi. Waving back at you!", "안녕하세요! 루미예요. 저도 손 흔들어요!"),
    ("Hi! Lumi here. Lovely to see you!", "안녕하세요! 루미예요. 만나서 정말 좋아요!"),
    ("Hello, hello! I'm Lumi, nice to meet you!", "안녕하세요! 저는 루미, 반갑습니다!"),
    ("Hi! I'm Lumi. I love a friendly wave!", "안녕하세요! 저는 루미예요. 손 인사 정말 좋아해요!"),
    ("Hello! I'm Lumi. You made my day!", "안녕하세요! 루미예요. 덕분에 기분이 좋아졌어요!"),
    ("Hi! I'm Lumi, your robot friend!", "안녕하세요! 여러분의 로봇 친구 루미예요!"),
]

# later waves of someone Lumi has already greeted
GREET = [
    ("Hello again!", "또 만났네요!"),
    ("Hi again! Still here?", "또 안녕하세요! 아직 계셨네요?"),
    ("Hi there! Have a wonderful day!", "안녕하세요! 좋은 하루 보내세요!"),
    ("Hello, hello! Nice to see you!", "안녕하세요! 반가워요!"),
    ("Hey! I see you!", "어! 저 보여요, 보여요!"),
    ("Hi! You made my day!", "안녕하세요! 덕분에 기분이 좋아졌어요!"),
    ("Hello! Waving back at you!", "안녕하세요! 저도 손 흔들어요!"),
    ("Hi friend! Take care!", "안녕하세요, 친구! 잘 지내요!"),
    ("Hello! Lovely to see a friendly face!", "안녕하세요! 반가운 얼굴이네요!"),
    ("Hey there! Big wave for you!", "안녕하세요! 크게 흔들어 드릴게요!"),
    ("Hi! Thanks for saying hello!", "안녕하세요! 인사해 주셔서 고마워요!"),
    ("Hello! You have a great wave!", "안녕하세요! 손 흔드는 모습이 멋져요!"),
    ("Hey! Have a good one!", "안녕하세요! 좋은 시간 보내세요!"),
    ("Hello! Smile, it's a good day!", "안녕하세요! 웃어요, 좋은 날이에요!"),
    ("Hi! You waved, so I wave!", "안녕하세요! 손 흔드시니까 저도 흔들어요!"),
    ("Hello there! See you around!", "안녕하세요! 또 만나요!"),
    ("Hi! Robots love waves too!", "안녕하세요! 로봇도 손 인사를 좋아해요!"),
    ("Hi! Hope everything goes well today!", "안녕하세요! 오늘 일 다 잘 되길 바라요!"),
    ("Hello! Thanks for noticing me!", "안녕하세요! 저를 봐 주셔서 고마워요!"),
    ("Hi there! Sending you good energy!", "안녕하세요! 좋은 기운 보내 드려요!"),
    ("Hello! Wave received, wave returned!", "안녕하세요! 인사 받았어요, 저도 인사해요!"),
    ("Hi! Always happy to see you!", "안녕하세요! 언제 봐도 반가워요!"),
    ("Hey! What a nice wave!", "안녕하세요! 정말 멋진 인사예요!"),
    ("Hello! Take it easy!", "안녕하세요! 편하게 쉬엄쉬엄 하세요!"),
    ("Hi! My hand says hello too!", "안녕하세요! 제 손도 인사하고 있어요!"),
]

# said while the waving goes on and on
LONG = [
    ("My arm is getting tired. Isn't yours?", "제 팔이 좀 아파요. 그쪽 팔은 괜찮아요?"),
    ("Still waving? You have more energy than my battery!", "아직도요? 제 배터리보다 힘이 넘치시네요!"),
    ("Okay, okay, I see you! Really!", "네, 네, 보여요! 정말 보여요!"),
    ("Is this a waving contest? I'm not giving up!", "손 흔들기 대회인가요? 저도 안 져요!"),
    ("We could do this all day. Should we?", "이러다 하루 종일 하겠어요. 그럴까요?"),
    ("My motors are warming up nicely!", "제 모터가 따끈따끈해지고 있어요!"),
    ("You win. My arm needs a coffee break.", "졌어요. 제 팔도 커피 한 잔 해야겠어요."),
    ("I think we are best friends now.", "이제 우리 완전 친한 친구 같아요."),
    ("Let's call it a tie, okay?", "우리 무승부로 할까요?"),
    ("My elbow is asking for a holiday.", "제 팔꿈치가 휴가 달래요."),
    ("If waving burned calories, I'd be very slim.", "손 흔들기로 살이 빠지면 저는 벌써 날씬해졌을 거예요."),
    ("Careful, I can do this for hours. I'm a robot.", "조심하세요, 저는 로봇이라 몇 시간도 할 수 있어요."),
    ("Your arm is stronger than mine, and mine is made of metal!", "제 팔은 금속인데도 그쪽 팔이 더 세네요!"),
    ("Okay, one more wave, and then a snack.", "좋아요, 한 번만 더 하고 간식 먹어요."),
    ("Are we saying hello or goodbye? I forgot.", "지금 인사하는 거예요, 헤어지는 거예요? 까먹었어요."),
    ("Wave number one hundred! Just kidding, I'm not counting.", "백 번째 인사! 농담이에요, 세고 있진 않아요."),
    ("I hope nobody is watching us.", "누가 우리 보고 있는 건 아니겠죠?"),
    ("This is the longest hello of my life.", "제 인생에서 제일 긴 인사예요."),
    ("You don't get tired, do you?", "혹시 안 지치세요?"),
    ("My arm says: please, a little break!", "제 팔이 말해요: 잠깐만 쉬어요, 제발!"),
    ("We should start a waving club.", "우리 손 흔들기 동아리 만들어야겠어요."),
    ("I'll remember this wave forever. Well, until my next update.", "이 인사 영원히 기억할게요. 음, 다음 업데이트 전까지요."),
    ("Okay, you are officially the best waver today.", "공식적으로 오늘 최고의 인사왕이세요."),
    ("Even my battery is waving goodbye now.", "이제 제 배터리도 손 흔들고 있어요."),
    ("Alright, alright! Hello, hello, hello!", "알았어요, 알았어요! 안녕, 안녕, 안녕하세요!"),
]

# Welcome on the charger: someone comes in through the door (tasks/wave_greet.py DOOR), said with only Welcome on too
DOOR = [
    ("Hello, welcome!", "안녕하세요, 어서 오세요!"),
    ("Hi! Welcome to Cutshion!", "안녕하세요! 컷션에 오신 걸 환영해요!"),
    ("Hello! Nice to see you!", "안녕하세요! 반갑습니다!"),
    ("Hello! Come on in!", "안녕하세요! 어서 들어오세요!"),
]

# Welcome on the charger: someone leaves through the door, or says goodbye there (tasks/wave_greet.py _bye), said with
# only Welcome on too
BYE = [
    ("Goodbye, see you again!", "안녕히 가세요, 또 오세요!"),
    ("Goodbye! Have a nice day!", "안녕히 가세요! 좋은 하루 보내세요!"),
    ("Bye! Take care!", "안녕히 가세요! 조심히 가세요!"),
    ("See you next time!", "다음에 또 만나요!"),
    ("Goodbye! Thank you for coming!", "안녕히 가세요! 와 주셔서 감사합니다!"),
    ("Bye bye! See you soon!", "안녕히 가세요! 곧 또 봬요!"),
    ("Goodbye! Take care on your way!", "안녕히 가세요! 조심히 들어가세요!"),
    ("See you! Have a great day!", "또 봬요! 즐거운 하루 보내세요!"),
    ("Goodbye! It was nice to see you!", "안녕히 가세요! 만나서 반가웠어요!"),
    ("Take care! Please come again!", "살펴 가세요! 다음에 또 오세요!"),
]

# the WAVE button in the app (api/server.py /arm/wave): nobody waved first, Lumi just says hello to whoever is there
ASKED = [
    ("Hello everyone!", "여러분, 안녕하세요!"),
    ("Hi! I'm Lumi. Nice to see you!", "안녕하세요! 루미예요. 반가워요!"),
    ("Hello there! Have a great day!", "안녕하세요! 좋은 하루 보내세요!"),
    ("Hi hi! Lumi says hello!", "안녕, 안녕! 루미가 인사해요!"),
    ("Hello! Welcome to Cutshion!", "안녕하세요! 컷션에 오신 걸 환영해요!"),
    ("Hi! A big wave from Lumi!", "안녕하세요! 루미가 크게 손 흔들어요!"),
    ("Hello, friends! How are you today?", "친구들, 안녕하세요! 오늘 기분 어때요?"),
    ("Hi there! Sending you a friendly hello!", "안녕하세요! 반갑게 인사 드려요!"),
    ("Hello! It's a good day to say hi!", "안녕하세요! 인사하기 좋은 날이에요!"),
    ("Hi! I'm waving just for you!", "안녕하세요! 여러분을 위해 손 흔들어요!"),
    ("Hello! Lumi is here and happy to see you!", "안녕하세요! 루미가 여기 있어요, 만나서 기뻐요!"),
    ("Hey! Smile, Lumi is waving!", "안녕하세요! 웃어요, 루미가 손 흔들고 있어요!"),
    ("Hi! Thanks for stopping by!", "안녕하세요! 들러 주셔서 고마워요!"),
    ("Hello! Wishing you a wonderful day!", "안녕하세요! 멋진 하루 되세요!"),
    ("Hi everyone! Lumi at your service!", "여러분 안녕하세요! 무엇이든 도와드릴게요!"),
]

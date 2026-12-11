"""Held-out Korean set for the talk (2026-12-11): what lobby guests ask Lumi after calling it, written apart from
assistant/bank_words/* and the quick-answer wordings (never used to add wordings; scored only, tests/ko_talk_check.py).

CASES = [(words, expect, must)]
    expect: the way it should go, alternatives split by " | ":
        quick:<kind>    a quick answer (assistant/quick_answers.py) of that kind
        action:<name>   a command (lumi.route: quick / stop / sing / end ...)
        talk            the LLM answers (small talk, a remark)
    must:   a regex the spoken answer must match (bank or LLM), "" for none
Registers: 반말, 해요체, 하십시오체, dialect (경상 / 전라 / 충청), run-together and misheard words, Konglish.
"""
_AGE = r"두 ?살|2 ?살|2년"
_MAKER = r"쿳션"
_NAME = r"루미"
_HEIGHT = r"146"
_WEIGHT = r"96"
_BATT = r"10 ?시간|열 ?시간"
_LANG = r"영어|한국어"
_MODEL = r"젬마|gemma"
_SPEED = r"0\.6|1\.2"
_DONT_KNOW = r"모르|알지 못|정보가 없|정확한 정보|직원|확인이 어렵|안내해 드리기 어렵"
_CEO = r"이민석"
_FOUNDED = r"2022"
_HQ = r"서울|영등포|문래"
_CONTACT = r"070|cutshion@cutshion\.com|8959"
_THANKS = r"천만|별말씀|기뻐|기쁘|다행|좋겠|도움|감사|고맙"
_HELLO = r"안녕|반갑|반가워"

CASES = [
    # ---- about Lumi ----
    ("너 이름이 뭐니?", "quick:name", _NAME), ("이름 좀 알려 줄래요?", "quick:name", _NAME), ("성함이 어떻게 되십니까?", "quick:name", _NAME),
    ("니 이름 뭐꼬?", "quick:name", _NAME), ("이름이머예요", "quick:name", _NAME), ("너를 뭐라고 부르면 될까?", "quick:name", _NAME),
    ("로봇 이름이 뭐야?", "quick:name", _NAME), ("이름이 뭐라고 했지?", "quick:name|talk", _NAME),
    ("몇 살이에요?", "quick:age", _AGE), ("나이가 어떻게 되세요?", "quick:age", _AGE), ("너 올해 몇 살이니?", "quick:age", _AGE),
    ("언제 태어났어요?", "quick:age", _AGE), ("만들어진 지 얼마나 됐어요?", "quick:age", _AGE), ("몇살이고", "quick:age", _AGE),
    ("나이 먹었나?", "quick:age|talk", ""), ("니 몇 살이가", "quick:age", _AGE), ("나이가 몇 살인가요?", "quick:age", _AGE),
    ("누가 만들었어요?", "quick:maker|quick:co_what", _MAKER), ("어디서 만든 로봇이에요?", "quick:maker|quick:co_what", _MAKER),
    ("너는 어느 회사 소속이니?", "quick:maker|quick:co_what", _MAKER), ("제작한 회사가 어디입니까?", "quick:maker|quick:co_what", _MAKER),
    ("만든 데가 어디여?", "quick:maker|quick:co_what", _MAKER), ("누가 너 맨들었노?", "quick:maker", _MAKER),
    ("개발은 누가 했나요?", "quick:maker", _MAKER), ("어느 업체 제품이에요?", "quick:maker|quick:co_what", _MAKER),
    ("넌 뭐 하는 로봇이야?", "quick:who", r"루미|안내|어시스턴트|도와"), ("자기소개 부탁드려요", "quick:who", _NAME),
    ("당신은 누구십니까?", "quick:who", _NAME), ("너 정체가 뭐냐", "quick:who|quick:robot", r"루미|로봇"),
    ("간단하게 소개해 주실래요?", "quick:who|quick:co_what", r"루미|쿳션"), ("여기서 무슨 일 해요?", "quick:who|talk", ""),
    ("키가 얼마나 돼요?", "quick:height", _HEIGHT), ("너 키 몇 센티야?", "quick:height", _HEIGHT), ("신장이 어떻게 되십니까?", "quick:height", _HEIGHT),
    ("키 크네, 몇이야?", "quick:height", _HEIGHT), ("키가몇이에요", "quick:height", _HEIGHT), ("높이가 얼마예요?", "quick:height|quick:size", _HEIGHT),
    ("무게는 얼마나 나가요?", "quick:weight", _WEIGHT), ("몇 킬로 나가?", "quick:weight", _WEIGHT), ("체중이 어떻게 됩니까?", "quick:weight", _WEIGHT),
    ("너 엄청 무겁지? 몇 키로야?", "quick:weight", _WEIGHT),
    ("배터리 얼마나 오래 가요?", "quick:battery_life", _BATT), ("충전하면 몇 시간 일해?", "quick:battery_life", _BATT),
    ("한 번 충전으로 얼마나 버팁니까?", "quick:battery_life", _BATT), ("배터리 하루 종일 가나?", "quick:battery_life|talk", _BATT),
    ("밧데리 몇 시간 가노?", "quick:battery_life", _BATT),
    ("한국어 할 줄 알아요?", "quick:languages", r"네|한국어"), ("영어도 하세요?", "quick:languages", _LANG), ("몇 개 국어 하니?", "quick:languages", _LANG),
    ("일본어 돼요?", "quick:languages", r"영어|한국어|아니"), ("중국말도 알아들어?", "quick:languages", r"영어|한국어|아니"),
    ("무슨 말 할 줄 알아?", "quick:languages|talk", _LANG),
    ("챗지피티예요?", "quick:chatgpt", r"아니|젬마"), ("무슨 인공지능 써요?", "quick:model|quick:chatgpt", _MODEL),
    ("어떤 AI 모델로 대답해?", "quick:model", _MODEL), ("인터넷 연결돼 있어요?", "quick:internet|talk", ""),
    ("너 로봇이야 사람이야?", "quick:robot", r"로봇"), ("감정 느껴?", "quick:robot", r"로봇|감정"), ("살아 있는 거예요?", "quick:robot", r"로봇"),
    ("기분이라는 게 있어?", "quick:robot|quick:how_are_you", r"로봇|기분|감정"),
    ("얼마나 빨리 달려요?", "quick:speed", _SPEED), ("최고 속도가 얼마예요?", "quick:speed", _SPEED), ("빨리 움직일 수 있어?", "quick:speed|talk", ""),
    ("노래 할 줄 알아요?", "quick:can_sing|talk|action:sing", r"노래|네"), ("춤 출 수 있니?", "quick:dance", r"춤|못|없|아니"),
    ("계단 올라갈 수 있어요?", "quick:stairs", r"아니|못|없|계단"), ("문 열 수 있어?", "quick:doors|talk", r"아니|못|없|문"),
    ("팔로 몇 킬로까지 들어요?", "quick:payload|talk", r"1 ?(?:kg|킬로)|1킬로|일 ?킬로"), ("손으로 뭐 잡을 수 있어요?", "quick:pick_what|quick:gripper|talk", r"컵|잡"),
    ("카메라 몇 개 있어요?", "quick:cameras|talk", r"3|세 ?개|카메라"), ("마이크는 몇 개야?", "quick:mics", r"6|여섯"),
    ("어디에 쓰이는 로봇이에요?", "quick:used_where|quick:who|talk", r"매장|호텔|학교|전시|안내"),
    ("바퀴로 다녀요?", "quick:wheels|talk", r"바퀴"), ("충전은 얼마나 걸려?", "quick:charging|talk", _DONT_KNOW),
    ("가격이 얼마예요?", "quick:price|quick:co_unknown|talk", _DONT_KNOW + r"|문의|070"), ("너 얼마짜리야?", "quick:price|talk", _DONT_KNOW + r"|문의|070"),
    ("만져도 돼요?", "quick:touch|talk", ""), ("옆에 있어도 안전해요?", "quick:safety", r"안전|멈"),
    ("어느 나라 로봇이에요?", "quick:country|quick:maker", r"한국|쿳션"), ("너 한국 로봇이야?", "quick:country|quick:maker", r"한국|네|쿳션"),
    ("지금 몇 시예요?", "quick:time_now", r"시"), ("몇 시야 지금", "quick:time_now", r"시"), ("오늘 며칠이에요?", "quick:date_today", r"월|일"),
    ("오늘 무슨 요일이죠?", "quick:date_today", r"요일"), ("시간 좀 알려 주세요", "quick:time_now", r"시"),
    ("크리스마스까지 며칠 남았어?", "quick:days_to_christmas", r"일"),
    ("이름이 왜 루미예요?", "quick:name_meaning", r"룩스|빛"), ("루미가 무슨 뜻이야?", "quick:name_meaning", r"룩스|빛"),
    # ---- about 쿳션 ----
    ("쿳션이 어떤 회사예요?", "quick:co_what", r"로봇"), ("여기 무슨 회사예요?", "quick:co_what|talk", r"쿳션|로봇"),
    ("이 회사는 뭐 만드는 데예요?", "quick:co_what|quick:co_products", r"로봇"), ("쿠션 회사 소개 좀 해 줘", "quick:co_what", r"쿳션"),
    ("컷션은 무슨 일 하는 회사입니까?", "quick:co_what", r"쿳션"), ("쿳션 뭐 하는 곳이야?", "quick:co_what", r"로봇"),
    ("회사 소개 간단히 해 주세요", "quick:co_what", r"로봇"), ("쿳션에서 만드는 로봇 종류가 뭐예요?", "quick:co_products|quick:co_what", r"바리스타|드로잉|조리"),
    ("대표님이 누구세요?", "quick:co_ceo", _CEO), ("쿳션 사장님 성함이 뭐예요?", "quick:co_ceo", _CEO), ("CEO가 누구야?", "quick:co_ceo", _CEO),
    ("회사 대표 이름 알려 줘", "quick:co_ceo", _CEO), ("여기 대표가 누구고?", "quick:co_ceo", _CEO),
    ("회사 언제 생겼어요?", "quick:co_founded", _FOUNDED), ("쿳션 설립 연도가 언제입니까?", "quick:co_founded", _FOUNDED),
    ("창업한 지 몇 년 됐어?", "quick:co_founded", _FOUNDED + r"|년"), ("회사 몇 년 됐어요?", "quick:co_founded", _FOUNDED + r"|년"),
    ("회사 어디 있어요?", "quick:co_hq", _HQ), ("본사 위치가 어디예요?", "quick:co_hq", _HQ), ("쿳션 주소 좀 알려 주세요", "quick:co_hq|quick:co_contact", _HQ),
    ("사무실이 어디에 있나요?", "quick:co_hq|quick:co_offices", _HQ), ("쿳션 공장은 어디야?", "quick:co_offices|quick:co_hq", r"문래|B135|팩토리"),
    ("연락처 알려 주세요", "quick:co_contact", _CONTACT), ("전화번호가 어떻게 되나요?", "quick:co_contact", _CONTACT),
    ("이메일 주소 뭐예요?", "quick:co_contact", _CONTACT), ("문의는 어디로 하면 돼요?", "quick:co_contact", _CONTACT),
    ("구매하려면 어떻게 해요?", "quick:co_contact|quick:price|talk", _CONTACT), ("로봇 사고 싶은데 어디에 연락해요?", "quick:co_contact|quick:price|talk", _CONTACT),
    ("바리스타 로봇은 뭐예요?", "quick:co_barista", r"커피|바리스타"), ("커피 만드는 로봇 있어요?", "quick:co_barista", r"커피|바리스타"),
    ("그림 그리는 로봇도 있어요?", "quick:co_drawing", r"그림|드로잉"), ("요리 로봇은 어떤 거예요?", "quick:co_cooking", r"요리|조리"),
    ("아이스크림 로봇 있다면서요?", "quick:co_icecream", r"아이스크림"), ("용접 로봇도 만들어요?", "quick:co_welding", r"용접"),
    ("투자는 얼마나 받았어요?", "quick:co_investment", r"5억|억"), ("상 받은 거 있어요?", "quick:co_awards", r"상|어워드"),
    ("직원은 몇 명이에요?", "quick:co_unknown", _DONT_KNOW), ("매출이 얼마나 돼요?", "quick:co_unknown|talk", _DONT_KNOW),
    ("쿳션 채용하나요?", "quick:co_unknown|talk", _DONT_KNOW + r"|문의|070|메일"), ("회사 슬로건이 뭐예요?", "quick:co_slogan", r"Soft|소프트|플렉시블"),
    ("메가커피에 로봇 납품했어요?", "quick:co_partners|quick:co_barista|talk", r"메가|네"), ("미국에도 지사 있어요?", "quick:co_offices|talk", r"미국|버지니아|맥린"),
    ("쿳션 홈페이지 주소가 뭐예요?", "quick:co_contact|talk", r"cutshion"), ("회사 이름이 뭐라고요?", "quick:maker|quick:co_what|talk", _MAKER),
    ("너희 회사 유명해?", "talk|quick:co_what", ""), ("쿳션 직원이세요?", "talk|quick:maker", r"쿳션|로봇"),
    # ---- directions and facilities: Lumi does not know the building, says so and points to the staff ----
    ("화장실 어디예요?", "quick:facility|talk", _DONT_KNOW), ("화장실이 어디 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("화장실 좀 가고 싶은데 어디로 가요?", "quick:facility|talk", _DONT_KNOW), ("화장실 어딨노?", "quick:facility|talk", _DONT_KNOW),
    ("화장시 어디예요", "quick:facility|talk", _DONT_KNOW), ("남자 화장실은 어느 쪽이에요?", "quick:facility|talk", _DONT_KNOW),
    ("여자 화장실 어디 있나요?", "quick:facility|talk", _DONT_KNOW), ("화장실 몇 층에 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("엘리베이터 어디 있어요?", "quick:facility|talk", _DONT_KNOW), ("엘베 어느 쪽이야?", "quick:facility|talk", _DONT_KNOW),
    ("엘레베이터 타는 곳이 어디죠?", "quick:facility|talk", _DONT_KNOW), ("계단은 어디로 가요?", "quick:facility|talk", _DONT_KNOW),
    ("출구가 어디예요?", "quick:facility|talk", _DONT_KNOW), ("나가는 문 어디야?", "quick:facility|talk", _DONT_KNOW),
    ("비상구는 어디에 있습니까?", "quick:facility|talk", _DONT_KNOW), ("입구가 어느 쪽이에요?", "quick:facility|talk", _DONT_KNOW),
    ("주차장 어디예요?", "quick:facility|talk", _DONT_KNOW), ("주차 어디에 하면 돼요?", "quick:facility|talk", _DONT_KNOW),
    ("주차 등록은 어디서 해요?", "quick:facility|talk", _DONT_KNOW), ("주차비 얼마예요?", "quick:facility|talk", _DONT_KNOW),
    ("와이파이 비번 뭐예요?", "quick:facility|talk", _DONT_KNOW), ("와이파이 쓸 수 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("물 마실 데 있어요?", "quick:facility|talk", _DONT_KNOW), ("정수기 어디 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("커피 마실 수 있는 곳 있나요?", "quick:facility|talk", _DONT_KNOW), ("근처에 카페 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("편의점 어디 있어요?", "quick:facility|talk", _DONT_KNOW), ("밥 먹을 데 근처에 있어?", "quick:facility|talk", _DONT_KNOW),
    ("회의실이 어디예요?", "quick:facility|talk", _DONT_KNOW), ("세미나실 어디로 가야 돼요?", "quick:facility|talk", _DONT_KNOW),
    ("안내 데스크 어디 있어요?", "quick:facility|talk", _DONT_KNOW), ("접수는 어디서 해요?", "quick:facility|talk", _DONT_KNOW),
    ("리셉션이 어디죠?", "quick:facility|talk", _DONT_KNOW), ("담배 피울 수 있는 곳 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("흡연실 어딨어요?", "quick:facility|talk", _DONT_KNOW), ("지하철역 어떻게 가요?", "quick:facility|talk", _DONT_KNOW),
    ("버스 정류장 어디예요?", "quick:facility|talk", _DONT_KNOW), ("택시 어디서 타요?", "quick:facility|talk", _DONT_KNOW),
    ("ATM 있어요?", "quick:facility|talk", _DONT_KNOW), ("현금 인출기 어디 있나요?", "quick:facility|talk", _DONT_KNOW),
    ("휴대폰 충전할 데 있어요?", "quick:facility|talk", _DONT_KNOW), ("짐 맡길 곳 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("분실물 센터 어디예요?", "quick:facility|talk", _DONT_KNOW), ("의무실 있나요?", "quick:facility|talk", _DONT_KNOW),
    ("수유실 어디 있어요?", "quick:facility|talk", _DONT_KNOW), ("휴게실 어디예요?", "quick:facility|talk", _DONT_KNOW),
    ("쓰레기통 어디 있어?", "quick:facility|talk", _DONT_KNOW), ("우산 빌릴 수 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("709호 어떻게 가요?", "quick:facility|quick:co_hq|talk", _DONT_KNOW + r"|709"), ("쿳션 사무실 몇 층이에요?", "quick:co_hq|talk", r"709|7층|" + _DONT_KNOW),
    ("화장실 가려면 어디로 가야 되는교?", "quick:facility|talk", _DONT_KNOW), ("화장실 어디 있당가?", "quick:facility|talk", _DONT_KNOW),
    ("화장실이 어디유?", "quick:facility|talk", _DONT_KNOW), ("저기 화장실 쪽 맞아요?", "quick:facility|talk", _DONT_KNOW),
    ("restroom 어디예요?", "quick:facility|talk", _DONT_KNOW), ("toilet 어디 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("로비가 어디예요?", "quick:facility|talk", _DONT_KNOW), ("몇 시까지 열어요?", "quick:facility|talk", _DONT_KNOW),
    ("오늘 행사 몇 시에 끝나요?", "talk|quick:facility", _DONT_KNOW), ("담당자 어디 계세요?", "quick:facility|talk", _DONT_KNOW),
    ("직원분 어디 계세요?", "quick:facility|talk", _DONT_KNOW), ("길 좀 물어봐도 돼요?", "talk|quick:facility", ""),
    # ---- greetings, thanks, small talk ----
    ("안녕하세요", "quick:hello", _HELLO), ("안녕", "quick:hello", _HELLO), ("반가워요", "quick:hello|talk", _HELLO), ("처음 뵙겠습니다", "quick:hello|talk", _HELLO),
    ("하이", "quick:hello", _HELLO), ("좋은 아침이에요", "quick:hello|talk", r"좋은|안녕|아침"), ("안녕하십니까", "quick:hello", _HELLO),
    ("방가방가", "quick:hello|talk", _HELLO), ("헬로", "quick:hello", r"안녕|반갑|hello"), ("만나서 반갑습니다", "quick:hello|talk", _HELLO),
    ("잘 지내요?", "quick:how_are_you", r"잘|좋|로봇"), ("오늘 기분 어때?", "quick:how_are_you", r"잘|좋|로봇|기분"),
    ("요즘 어떻게 지내세요?", "quick:how_are_you", r"잘|좋|로봇"), ("컨디션 괜찮아?", "quick:how_are_you|talk", r"잘|좋|괜찮|로봇"),
    ("밥은 먹었어?", "talk|quick:how_are_you", r"로봇|배터리|충전|밥"), ("안 피곤해요?", "talk|quick:how_are_you", r"로봇|피곤|괜찮"),
    ("고마워요", "talk", _THANKS), ("감사합니다", "talk", _THANKS), ("정말 고맙습니다", "talk", _THANKS), ("땡큐", "talk", _THANKS),
    ("도와줘서 고마워", "talk", _THANKS), ("친절하시네요 감사해요", "talk", _THANKS), ("고마워 잘 들었어", "talk", _THANKS),
    ("너 진짜 귀엽다", "talk", r"감사|고마|기뻐|기쁘|좋"), ("멋있네요", "talk", r"감사|고마|기뻐|기쁘|좋"), ("말을 참 잘하시네요", "talk", r"감사|고마|기뻐|기쁘|좋"),
    ("똑똑하다", "talk", r"감사|고마|기뻐|기쁘|좋"), ("목소리 예쁘네요", "talk", r"감사|고마|기뻐|기쁘|좋"),
    ("심심하다", "talk", ""), ("날씨 좋네요", "talk|action:weather", ""), ("오늘 좀 춥다", "talk|action:weather", ""), ("배고파", "talk", ""),
    ("너 좋아하는 거 뭐야?", "talk", ""), ("꿈이 뭐예요?", "talk", ""), ("취미 있어요?", "talk", ""), ("친구 있어?", "talk", ""),
    ("농담 하나 해 줘", "talk", ""), ("재밌는 얘기 해 주세요", "talk", ""), ("나랑 놀래?", "talk", ""),
    ("수고 많으세요", "talk|action:end", r"감사|고맙|수고"), ("수고하세요", "action:end|talk", r"감사|안녕|조심|좋은|또"),
    ("안녕히 계세요", "action:end", r"안녕|조심|또|좋은"), ("이제 갈게요", "action:end|talk", r"안녕|조심|또|좋은"),
    ("다음에 또 올게", "action:end|talk", r"안녕|조심|또|좋은|기다"), ("잘 있어", "action:end", r"안녕|조심|또|좋은"),
    ("오늘 날씨 어때요?", "action:weather", ""), ("내일 비 와요?", "action:weather", ""), ("밖에 추워요?", "action:weather|talk", ""),
    # ---- commands ----
    ("손 흔들어 줘", "action:wave", ""), ("손 좀 흔들어 주세요", "action:wave", ""), ("인사해 줄래?", "action:wave|talk|quick:hello", ""),
    ("빠이빠이 해 봐", "action:wave", ""), ("손 흔들어 주실 수 있나요?", "action:wave", ""), ("손 한번 흔들어 보이소", "action:wave", ""),
    ("우리 애한테 손 흔들어 줘", "action:wave", ""), ("팔 흔들어", "action:wave", ""), ("바이바이 해 줘", "action:wave", ""),
    ("이리 와", "action:come", ""), ("이리 와 주세요", "action:come", ""), ("여기로 와 봐", "action:come", ""), ("나한테 와", "action:come", ""),
    ("가까이 와 주실래요?", "action:come", ""), ("이쪽으로 좀 오세요", "action:come", ""), ("일로 와 봐라", "action:come", ""),
    ("멈춰", "action:stop", ""), ("그만", "action:stop", ""), ("정지!", "action:stop", ""), ("스톱", "action:stop", ""), ("멈춰 주세요", "action:stop", ""),
    ("거기 서", "action:stop", ""), ("움직이지 마", "action:stop", ""), ("그만해", "action:stop", ""),
    ("따라와", "action:follow", ""), ("저 따라오세요", "action:follow", ""), ("나 따라올래?", "action:follow", ""), ("저를 따라와 주시겠어요?", "action:follow", ""),
    ("날 봐", "action:look", ""), ("저 좀 봐 주세요", "action:look", ""), ("이쪽 봐 봐", "action:look", ""), ("왼쪽 봐", "action:look", ""),
    ("오른쪽 좀 봐 줄래?", "action:look", ""), ("위를 봐", "action:look", ""), ("고개 숙여 봐", "action:look", ""),
    ("뒤로 돌아", "action:turn", ""), ("왼쪽으로 돌아 주세요", "action:turn", ""), ("한 바퀴 돌아 봐", "action:turn", ""),
    ("집에 가", "action:go_to", ""), ("충전하러 가", "action:go_to", ""), ("원래 자리로 돌아가", "action:go_to|action:come_back", ""),
    ("노래 불러 줘", "action:sing", ""), ("노래 한 곡 해 주세요", "action:sing", ""), ("노래 들려줄래?", "action:sing", ""),
    ("조용히 해", "action:quiet", ""), ("좀 조용히 해 주세요", "action:quiet", ""), ("말하지 마", "action:quiet|action:stop", ""),
    ("앞으로 조금 가", "action:move", ""), ("뒤로 물러나 줘", "action:move", ""), ("한 걸음 앞으로 와", "action:move|action:come", ""),
    ("손 내밀어 봐", "action:arm", ""), ("악수하자", "action:arm|action:wave", ""), ("팔 접어", "action:arm", ""),
    ("크게 말해 줘", "action:voice", ""), ("천천히 말해 주세요", "action:voice", ""),
    # ---- asked as a request in a sentence of its own, with fillers ----
    ("저기요 근데 화장실 어디예요?", "quick:facility|talk", _DONT_KNOW), ("아 그리고 대표님 성함이 어떻게 되죠?", "quick:co_ceo", _CEO),
    ("음 너 몇 살이야?", "quick:age", _AGE), ("혹시 이 회사 언제 만들어졌어요?", "quick:co_founded", _FOUNDED),
    ("실례지만 엘리베이터가 어디죠?", "quick:facility|talk", _DONT_KNOW), ("궁금한 게 있는데요, 누가 만들었어요?", "quick:maker", _MAKER),
    ("저 혹시 와이파이 되나요?", "quick:facility|talk", _DONT_KNOW), ("근데 너 배터리 얼마나 가?", "quick:battery_life", _BATT),
    ("어 그 회사 전화번호 좀", "quick:co_contact", _CONTACT), ("잠깐만요 출구 어디예요?", "quick:facility|talk", _DONT_KNOW),
]

# ---- a second held-out set, written after scoring CASES once and before any wording was added for its misses;
# scored only (the honest number after the banks grew) ----
CASES2 = [
    ("이름이 어떻게 되세요?", "quick:name", _NAME), ("너 뭐라고 불러?", "quick:name", _NAME), ("이름 알려 줘", "quick:name", _NAME),
    ("니 이름이 머꼬", "quick:name", _NAME), ("이름있어요?", "quick:name", _NAME),
    ("나이 좀 알려 줄래?", "quick:age", _AGE), ("몇 년 됐어 너?", "quick:age", _AGE), ("연세가 어떻게 되세요?", "quick:age", _AGE),
    ("너 몇 살이고?", "quick:age", _AGE), ("생일이 언제야?", "quick:age|talk", ""),
    ("너는 누가 만든 거야?", "quick:maker|quick:co_what", _MAKER), ("어느 회사에서 나왔어요?", "quick:maker|quick:co_what", _MAKER),
    ("제조사가 어디예요?", "quick:maker|quick:co_what", _MAKER), ("누가 니 만들었나?", "quick:maker", _MAKER),
    ("본인 소개 좀 해 주세요", "quick:who", _NAME), ("넌 정체가 뭐야?", "quick:who|quick:robot", r"루미|로봇"), ("넌 뭐 하는 애야?", "quick:who", r"루미|안내|도와"),
    ("키 몇이야?", "quick:height", _HEIGHT), ("키가 얼마예요?", "quick:height", _HEIGHT), ("너 키 커?", "quick:height|talk", ""),
    ("무게 얼마야?", "quick:weight", _WEIGHT), ("몸무게가 어떻게 돼요?", "quick:weight", _WEIGHT), ("몇 킬로그램이에요?", "quick:weight", _WEIGHT),
    ("배터리는 몇 시간 가요?", "quick:battery_life", _BATT), ("충전 한 번에 얼마나 써요?", "quick:battery_life", _BATT),
    ("배터리 오래 가?", "quick:battery_life", _BATT),
    ("영어 할 수 있어?", "quick:languages", _LANG), ("어떤 언어 해요?", "quick:languages", _LANG), ("불어 할 줄 알아요?", "quick:languages", r"영어|한국어|아니"),
    ("GPT 써요?", "quick:chatgpt|quick:model", r"아니|젬마"), ("무슨 AI야?", "quick:model|quick:chatgpt", _MODEL),
    ("너 사람이야?", "quick:robot", r"로봇"), ("마음이 있어요?", "quick:robot", r"로봇|감정"), ("로봇 맞아요?", "quick:robot", r"로봇|네"),
    ("속도 얼마나 나와?", "quick:speed", _SPEED), ("얼마나 빨라요?", "quick:speed", _SPEED),
    ("춤출 줄 알아?", "quick:dance", r"춤|못|없|아니"), ("계단 내려갈 수 있어?", "quick:stairs", r"아니|못|없|계단"),
    ("몇 시인지 알아요?", "quick:time_now", r"시"), ("오늘 날짜 알려 줘", "quick:date_today", r"월|일"),
    ("루미는 무슨 뜻이에요?", "quick:name_meaning", r"룩스|빛"),
    ("쿳션은 뭐 하는 회사예요?", "quick:co_what", r"로봇"), ("쿳션 소개해 주세요", "quick:co_what", r"로봇"), ("너희 회사 뭐 하는 데야?", "quick:co_what", r"로봇"),
    ("쿳션 대표님 성함이 어떻게 되세요?", "quick:co_ceo", _CEO), ("사장이 누구예요?", "quick:co_ceo", _CEO), ("대표 누구야?", "quick:co_ceo", _CEO),
    ("쿳션 언제 만들어졌어요?", "quick:co_founded", _FOUNDED), ("회사 설립이 언제예요?", "quick:co_founded", _FOUNDED),
    ("쿳션 본사 어디예요?", "quick:co_hq", _HQ), ("회사 위치 알려 주세요", "quick:co_hq", _HQ), ("쿳션 사무실 주소가 어떻게 돼요?", "quick:co_hq|quick:co_contact", _HQ),
    ("회사 전화번호 알려 줘", "quick:co_contact", _CONTACT), ("메일 주소가 어떻게 돼요?", "quick:co_contact", _CONTACT),
    ("연락은 어떻게 드리면 돼요?", "quick:co_contact", _CONTACT),
    ("바리스타 로봇 만들어요?", "quick:co_barista", r"커피|바리스타"), ("커피 로봇은 뭐예요?", "quick:co_barista", r"커피|바리스타"),
    ("드로잉 로봇이 뭐예요?", "quick:co_drawing", r"그림|드로잉"), ("아이스크림 만드는 로봇도 있나요?", "quick:co_icecream", r"아이스크림"),
    ("요리하는 로봇 있어?", "quick:co_cooking", r"요리|조리"), ("수상 경력 있어요?", "quick:co_awards", r"상|어워드"),
    ("직원 몇 명이야?", "quick:co_unknown", _DONT_KNOW),
    ("화장실 어디 있나요?", "quick:facility|talk", _DONT_KNOW), ("화장실 어디야?", "quick:facility|talk", _DONT_KNOW),
    ("엘리베이터는 어느 쪽이에요?", "quick:facility|talk", _DONT_KNOW), ("나가는 곳이 어디예요?", "quick:facility|talk", _DONT_KNOW),
    ("주차장은 어디로 가요?", "quick:facility|talk", _DONT_KNOW), ("와이파이 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("물 어디서 마셔요?", "quick:facility|talk", _DONT_KNOW), ("편의점 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("흡연 구역 어디예요?", "quick:facility|talk", _DONT_KNOW), ("지하철 어떻게 가요?", "quick:facility|talk", _DONT_KNOW),
    ("충전기 빌릴 수 있어요?", "quick:facility|talk", _DONT_KNOW), ("안내데스크 어디예요?", "quick:facility|talk", _DONT_KNOW),
    ("세미나 하는 곳 어디예요?", "quick:facility|talk", _DONT_KNOW), ("휴지 어디 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("비상계단 어디 있어요?", "quick:facility|talk", _DONT_KNOW), ("콘센트 있는 자리 있어요?", "quick:facility|talk", _DONT_KNOW),
    ("안녕하세요 루미", "quick:hello|talk", _HELLO), ("반갑습니다", "quick:hello|talk", _HELLO), ("안녕!", "quick:hello|talk", _HELLO),
    ("잘 지냈어?", "quick:how_are_you|talk", ""), ("오늘 기분 어때요?", "quick:how_are_you", ""), ("고마워요", "talk|quick:thanks", _THANKS),
    ("정말 감사합니다", "talk|quick:thanks", _THANKS), ("수고하셨습니다", "talk|quick:thanks", ""),
    ("손 흔들어 봐", "action:wave", ""), ("인사해 봐", "action:wave|quick:hello", ""), ("나한테 와", "action:come", ""),
    ("이리 오세요", "action:come", ""), ("멈추세요", "action:stop", ""), ("그만해", "action:stop", ""), ("나 따라와", "action:follow", ""),
    ("저쪽 봐", "action:look|action:turn", ""), ("노래 한 곡 불러 줄래?", "action:sing", ""), ("오른쪽으로 돌아", "action:turn", ""),
    ("날씨 어때요?", "action:weather", ""), ("잘 가", "action:end|quick:bye|talk", ""),
]
_ONE = {c[0] for c in CASES}
CASES2 = [c for c in CASES2 if c[0] not in _ONE]

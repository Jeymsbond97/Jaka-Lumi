"""Korean lobby talk (2026-12-11): what guests ask after calling Lumi, generated from parts so every speech level is
there (반말, 해요체, 하십시오체, 경상 / 전라 / 충청, run-together words and whisper's slips). Facts only from the banks
already here (assistant/bank_words/company.py, knowledge/lumi_about_en.md); the building is not Lumi's to know:
"facility" says so formally and points to the staff (brain.SYSTEM's rule, answered at once instead of by the LLM),
unless the venue's sheet data/facility.json (git-ignored) has the place asked about.
"""
import json
import re
from pathlib import Path


def _x(heads, tails, pre=("",)):
    return [p + h + t for p in pre for h in heads for t in tails]


# ---- the building: restrooms, lifts, exits, parking, Wi-Fi, food ... (no map marker has a Korean name: lumi.route
# would take "화장실로 데려가 줘" to a marker first if one had) ----
PLACE = ["화장실", "화장실은", "화장실이", "남자 화장실", "여자 화장실", "장애인 화장실", "화장시", "하장실", "엘리베이터", "엘레베이터",
         "엘베", "승강기", "에스컬레이터", "계단", "비상계단", "비상구", "출구", "나가는 문", "나가는 곳", "입구", "정문", "후문",
         "주차장", "지하 주차장", "주차 정산", "주차 등록", "흡연실", "흡연 구역", "담배 피우는 곳", "편의점", "식당", "푸드코트",
         "카페", "커피숍", "정수기", "물 마시는 곳", "자판기", "회의실", "세미나실", "강당", "행사장", "전시장", "부스", "안내 데스크",
         "안내데스크", "인포메이션", "리셉션", "접수처", "등록 데스크", "물품 보관소", "짐 보관소", "분실물 센터", "의무실",
         "수유실", "휴게실", "라운지", "쓰레기통", "분리수거함", "지하철역", "버스 정류장", "택시 타는 곳", "ATM", "현금 인출기",
         "약국", "콘센트", "충전기", "휴지"]
WHERE = ["어디야", "어디예요", "어디에요", "어디 있어", "어디 있어요", "어디에 있어요", "어디에 있습니까", "어디 있나요", "어딨어",
         "어딨어요", "어딨노", "어데 있노", "어디 있당가", "어디 있슈", "어디여", "어디죠", "어디인가요", "어디입니까", "어느 쪽이야",
         "어느 쪽이에요", "어느 쪽입니까", "어떻게 가요", "어떻게 가", "어떻게 가야 돼요", "어디로 가요", "어디로 가면 돼요",
         "몇 층이에요", "몇 층에 있어요", "있어요", "있나요", "있습니까", "근처에 있어요", "가까운 데 있어요", "좀 알려 주세요",
         "위치 알려 줘", "위치가 어떻게 돼요"]
FAC_MORE = ["와이파이 비번 뭐야", "와이파이 비밀번호 뭐예요", "와이파이 비밀번호 알려 주세요", "와이파이 이름이 뭐예요",
            "와이파이 쓸 수 있어요", "와이파이 써도 돼요", "와이파이 연결하려면 어떻게 해요", "여기 와이파이 있어요", "와이파이 있나요",
            "와이파이 비번 좀", "와파 비번 뭐야", "인터넷 쓸 수 있는 곳 있어요", "주차비 얼마예요", "주차 몇 시간 무료예요",
            "주차 어디에 하면 돼요", "주차 등록 어디서 해요", "주차권 어디서 받아요", "근처 맛집 알려 줘", "커피 마실 데 있어요", "물 어디서 마셔요", "물 좀 마실 수 있어요", "담배 어디서 펴요", "담배 피워도 돼요",
            "우산 빌릴 수 있어요", "충전기 빌릴 수 있어요", "휴대폰 충전할 데 있어요", "핸드폰 충전 어디서 해요", "짐 맡길 수 있어요",
            "가방 어디에 둬요", "화장실 가고 싶어요", "화장실 급해요", "화장실 좀 가려는데요", "지하철 어떻게 가요", "역까지 어떻게 가요",
            "택시 어디서 타요", "택시 불러 줄 수 있어요", "현금 뽑을 데 있어요", "길 잃었어요 출구가 어디죠", "여기 몇 층이에요",
            "행사장 어디로 들어가요", "등록은 어디서 해요", "접수 어디서 해요", "명찰 어디서 받아요", "기념품 어디서 받아요",
            "세미나 어디서 해요", "발표 어디서 해요", "아픈데 의무실 있어요", "약 살 데 있어요", "아기 기저귀 갈 데 있어요"]
FAC_EN = ["where is the restroom", "where's the bathroom", "where is the toilet", "where are the toilets", "where is the elevator",
          "where's the lift", "where is the parking lot", "where can i park", "what's the wifi password", "is there wifi here",
          "where can i get water", "where is the smoking area", "is there a cafe nearby", "where can i eat", "where is the reception",
          "where is the information desk", "where is the subway station", "where can i get a taxi", "is there an atm",
          "where can i charge my phone", "where is the meeting room", "where is the seminar room", "where can i leave my bag"]
FAC_ANS = {"en": ["I'm sorry, I don't have directions for this building yet. Could you ask a staff member nearby?",
                  "I'm sorry, I don't know this building yet. A staff member nearby will be glad to help you."],
           "ko": ["죄송합니다. 건물 안내는 제가 아직 알지 못합니다. 가까운 직원분께 여쭤봐 주시겠습니까?",
                  "죄송합니다. 이 건물의 시설 안내는 아직 제가 드리기 어렵습니다. 가까운 직원분께 문의해 주십시오."]}
# ^ the fallback; the owner's facility sheet answers the places it lists (facility_answer, below)
FACILITY_SHEET = Path(__file__).resolve().parents[2] / "data" / "facility.json"
# ^ git-ignored, filled per venue: {"places": [{"names": ["화장실", "restroom", "toilet"],
#   "ko": "화장실은 로비 오른쪽 복도 끝에 있습니다.", "en": "The restrooms are at the end of the hallway on the right."}]}
_sheet = {"mtime": None, "places": []}


def _places():
    """The sheet's places, read again when the file changes; none (the apology) without it or when it is broken."""
    try:
        mtime = FACILITY_SHEET.stat().st_mtime
    except OSError:
        return []
    if mtime != _sheet["mtime"]:
        try:
            places = json.loads(FACILITY_SHEET.read_text(encoding="utf-8")).get("places") or []
        except (OSError, ValueError, AttributeError):
            places = []
        _sheet.update(mtime=mtime, places=[p for p in places if isinstance(p, dict) and p.get("names")])
    return _sheet["places"]


def facility_answer(text, lang):
    """The sheet's line for the place asked about ("화장실 어디예요?" -> its "화장실" entry), or None (the apology)."""
    flat = re.sub(r"\s+", "", (text or "").lower())
    for place in _places():
        if any(re.sub(r"\s+", "", str(n).lower()) in flat for n in place["names"] if str(n).strip()):
            line = place.get("ko" if lang == "ko" else "en") or place.get("en" if lang == "ko" else "ko")
            if line:
                return line
    return None


QUICK_KINDS = {
    "facility": (_x(PLACE, [" " + w for w in WHERE]) + _x([p.replace(" ", "") for p in PLACE[:12]], WHERE[:12]) +
                 FAC_MORE + _x(FAC_MORE[:20], ["?", "요", " 좀"]) + FAC_EN, FAC_ANS),
}

# ---- more wordings for kinds that exist (their answers are the banks' own) ----
_LANGS = ["불어", "프랑스어", "스페인어", "독일어", "베트남어", "러시아어", "태국어", "아랍어", "이탈리아어", "중국어", "일본어", "광둥어"]
_ABLE = [" 할 줄 알아", " 할 줄 알아요", " 할 수 있어", " 할 수 있어요", " 돼", " 돼요", " 가능해요", " 하세요", " 합니까", " 할 줄 아나",
         " 하나", " 할 줄 아니", " 할 줄 아십니까", "도 해요", "도 할 줄 알아요", "로 말할 수 있어요", "로 대답해 줄 수 있어"]
_ROB = {"co_barista": ["바리스타 로봇", "커피 로봇", "커피 만드는 로봇", "커피 내리는 로봇"],
        "co_icecream": ["아이스크림 로봇", "아이스크림 만드는 로봇", "아이스크림 주는 로봇"],
        "co_drawing": ["드로잉 로봇", "그림 로봇", "그림 그리는 로봇", "초상화 그리는 로봇"],
        "co_cooking": ["요리 로봇", "요리하는 로봇", "조리 로봇", "음식 만드는 로봇"],
        "co_welding": ["용접 로봇", "용접하는 로봇"]}
_ROB_ASK = ["도 있어요", "도 있어", " 있어요", " 있나요", "도 있나요", " 있습니까", "도 만들어요", " 만들어요", "도 만드나요", " 만드세요",
            " 있다면서요", " 있다던데", " 있다며", "도 해요", "은 뭐야", "는 뭐예요", " 어떤 거예요", " 소개해 줘", "도 있노", " 있당가",
            "도 있슈"]
QUICK = {
    "languages": _x(_LANGS, _ABLE) + _x(["다른 나라 말", "외국어", "다른 언어"], _ABLE),
    "co_ceo": _x(["쿳션 CEO", "씨이오", "시이오", "대표", "대표님", "사장", "사장님", "회장님", "여기 대표", "여기 사장", "회사 대표", "회사 사장님"],
                 ["가 누구야", "가 누구예요", "가 누구고", "가 누구노", "는 누구야", "는 누구세요", "가 누구입니까", " 누구야", " 누구예요",
                  " 누구임", " 누구여", " 이름이 뭐야", " 이름이 뭐예요", " 성함이 어떻게 되세요", " 누군지 알아", " 누군지 알려 줘",
                  " 누구지", "가 누구시죠"]),
    "co_awards": _x(["상 받은 거", "수상 경력", "수상 내역", "받은 상", "수상한 거", "상 탄 거"],
                    [" 있어요", " 있어", " 있나요", " 있습니까", " 뭐예요", " 알려 줘", " 있노", " 있당가"], ["", "쿳션 ", "회사 "]),
    "maker": _x(["누가 너 맨들었", "누가 니 만들었", "누가 너 만들었", "어느 회사에서 나왔", "어디서 나왔", "어디서 맨들었", "누가 맹글었"],
                ["노", "나", "어", "어요", "습니까", "니", "냐", "소", "어유"]),
    "name": _x(["니 이름", "너 이름", "이름", "이름이", "니 이름이"], [" 머꼬", " 뭐꼬", " 뭐고", " 머고", " 뭐라꼬", " 머야", " 뭐임", " 뭐여"]),
    "robot": _x(["로봇", "진짜 로봇", "기계"], [" 맞아", " 맞아요", " 맞나", " 맞습니까", " 맞지", " 맞죠", "이 맞아요"], ["", "너 ", "루미 "]) +
             _x(["기분이라는 게", "감정이라는 게", "마음이라는 게", "느낌이라는 게"], [" 있어", " 있어요", " 있나요", " 있니", " 있습니까"]),
    "height": _x(["키 크네", "키 엄청 크네", "키가 크네요", "키 큰데"], [" 몇이야", " 몇이에요", " 몇 센티야", " 얼마나 돼요", " 몇이고"]),
}
for _k, _r in _ROB.items():
    QUICK[_k] = _x(_r, _ROB_ASK) + _x(_r, _ROB_ASK[:8], ["쿳션 ", "쿳션에 "])
QUICK["co_contact"] = _x(["회사 전화번호", "그 회사 전화번호", "쿳션 전화번호", "회사 연락처", "쿳션 이메일", "회사 메일"],
                         [" 좀", " 좀 알려 줘", " 알려 줘요", " 뭐야", " 어떻게 돼요", " 있어요", "는요", "요"], ["", "어 ", "그 "])

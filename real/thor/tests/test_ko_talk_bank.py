"""Self-check of the Korean lobby wordings (assistant/bank_words/ko_talk.py): building questions get the facility
answer (Lumi doesn't know the building, the staff does), and the company / Lumi kinds the held-out set missed get
theirs, in words that are not in the bank. Needs the embedding server; nothing moves: python tests/test_ko_talk_bank.py"""
import re

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from assistant import quick_answers as qa

KIND = {   # none of these is a bank wording (checked below)
    "실례지만 화장실이 어디쯤 있을까요?": "facility", "엘리베이터 타려면 어디로 가야 돼?": "facility",
    "주차는 어디다 하면 되나요?": "facility", "여기 와이파이 비번 아세요?": "facility", "흡연 장소 어디쯤이에요?": "facility",
    "비상구 어디로 나가요?": "facility", "근처에 편의점 있을까요?": "facility", "Where is the nearest restroom?": "facility",
    "쿳션 CEO 이름이 뭔가요?": "co_ceo", "스페인어로도 대화 가능해요?": "languages", "커피 내려 주는 로봇도 만드시나요?": "co_barista",
    "쿳션에서 상 받은 적 있으세요?": "co_awards", "너 진짜 로봇 맞냐?": "robot",
}
NOT_FACILITY = ["화장실 청소는 누가 해요?", "엘리베이터 탈 수 있어?", "비상 정지 버튼 어디 있어요?", "인터넷 써요?", "이리 와 봐",
                "밥은 먹었어?", "점심 뭐 먹었어요?", "커피 좋아해?", "배고프다"]


def flat(t):
    return re.sub(r"[\s?!.,~]+", "", t).lower()


bank = {flat(t) for texts, _ in qa.KINDS.values() for t in texts}
for words, kind in KIND.items():
    assert flat(words) not in bank, words
    assert qa.kind_of(words) == kind, (words, qa.kind_of(words), kind)
for words in NOT_FACILITY:
    assert qa.kind_of(words) != "facility", words
import json
import tempfile
from pathlib import Path
from assistant.bank_words import ko_talk

real_sheet = ko_talk.FACILITY_SHEET
try:
    ko_talk.FACILITY_SHEET = Path(tempfile.mkdtemp()) / "facility.json"           # no sheet: the formal apology
    for _ in range(4):
        ko = qa.answer("화장실 어디 있어요?", "ko")
        assert ko in ko_talk.FAC_ANS["ko"] and re.search(r"직원", ko) and re.search(r"(?:니다|니까|십시오)[.?]$", ko), ko
        assert not re.search(r"(?:해요|몰라요|주세요)", ko), ko                  # 하십시오체, never 해요체
    ko_talk.FACILITY_SHEET.write_text(json.dumps({"places": [
        {"names": ["화장실", "restroom", "toilet"], "ko": "화장실은 로비 오른쪽 복도 끝에 있습니다.",
         "en": "The restrooms are at the end of the hallway on the right."}]}, ensure_ascii=False), encoding="utf-8")
    assert qa.answer("화장실 어디 있어요?", "ko") == "화장실은 로비 오른쪽 복도 끝에 있습니다."
    assert qa.answer("where is the restroom?", "en") == "The restrooms are at the end of the hallway on the right."
    assert qa.answer("엘리베이터 어디 있어요?", "ko") in ko_talk.FAC_ANS["ko"]          # not on the sheet: the apology
    ko_talk.FACILITY_SHEET.write_text("{broken", encoding="utf-8")
    assert qa.answer("화장실 어디 있어요?", "ko") in ko_talk.FAC_ANS["ko"]            # a broken sheet: the apology
finally:
    ko_talk.FACILITY_SHEET = real_sheet
print(f"ko talk bank ok ({len(KIND)} kinds, {len(NOT_FACILITY)} not the building)")

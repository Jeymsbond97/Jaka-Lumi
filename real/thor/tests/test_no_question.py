"""No greeting ends on a question (owner, 2026-12-17): every welcome, hello, wave reply, room word and goodbye ends
with a plain offer or wish ("궁금하신 점이 있으시면 편하게 물어봐 주십시오."), and the offer still opens the reply
window (asks) with talk on.

    PYTHONPATH=$PWD .venv/bin/python -m pytest -q tests/test_no_question.py"""
import re

from tasks import door_lines, greetings as g, wave_lines

QUESTION = re.compile(r"[?？]\s*$|(?:니까|까요)\W*$")


def test_composed_banks():
    for kind in g.KINDS + g.EVENT_KINDS:
        for talk in ((True,) if "bye" in kind else (True, False)):
            for en, ko in g.lines(kind, talk):
                assert not QUESTION.search(ko), (kind, ko)   # a short question before the offer is fine
                assert "손님" not in ko and "고객님" not in ko and "guest" not in en.lower(), (kind, ko)   # 2026-12-17
                if talk and "bye" not in kind:
                    assert g.asks(ko) and door_lines.asks(ko), (kind, ko)   # the window opens after it


def test_other_greetings():
    other = list(door_lines.NEUTRAL_WELCOME) + [l for v in door_lines.STAFF_LINES.values() for l in v] + \
        list(wave_lines.GREET) + list(wave_lines.ROOM) + list(wave_lines.BYE) + list(wave_lines.ROAM)
    for en, ko in other:
        assert not QUESTION.search(ko) and "손님" not in ko, ko


def test_plain_offers_invite():
    for ko in ("궁금하신 점이 있으시면 편하게 물어봐 주십시오.", "필요하신 것이 있으시면 언제든 말씀해 주십시오.",
               "찾으시는 것이 있으시면 제가 도와드리겠습니다.", "언제든 불러 주십시오."):
        assert g.asks(ko) and door_lines.asks(ko), ko
    assert not g.asks("편안한 시간 보내십시오.")

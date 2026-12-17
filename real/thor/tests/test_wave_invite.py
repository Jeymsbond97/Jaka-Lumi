"""The greeting's invite window and its quiet lines (tasks/wave_greet.py, owner review 2026-12-11): a door, room or
wave greeting line that asks for an answer (a question, "불러 주십시오") opens a window of INVITE_S after the line ends
for the talk to take the guest's answer without a wake word (GET /greet/invite, the talk runs in another process);
with talk off (only Welcome) no line promises help or asks anything, and no window opens. Fakes only, nothing moves.

    PYTHONPATH=$PWD:$PWD/tests .venv/bin/python -m pytest -q tests/test_wave_invite.py"""
import sys
import tempfile
import threading
import time
from pathlib import Path

from tasks import door_lines, wave_greet as g, wave_lines

ASK = ("How may I help you?", "무엇을 도와드릴까요?")
CALL = ("If you need help, just say 'Lumi'.", "도움이 필요하시면 '루미야' 하고 불러 주십시오.")
PLAIN = ("Have a good day.", "좋은 하루 보내십시오.")


class Mouth:
    said = []
    gate = threading.Event()

    @staticmethod
    def say(text, **k):
        Mouth.said.append(text)
        Mouth.gate.wait(5)


def setup_module():
    import audio
    sys.modules["audio.mouth"], audio.mouth = Mouth, Mouth
    g.INVITE_PATH = Path(tempfile.mkdtemp()) / "invite.json"


def _say(lines, talk=True, bearing=-20.0):
    Mouth.said.clear()
    Mouth.gate.clear()
    g._talk = lambda: talk
    assert g._say(lines, 1, True, bearing)
    open_now = g.invite()
    Mouth.gate.set()
    while g._talking():
        time.sleep(0.01)
    return open_now


def test_asking_line_opens_the_window():
    g.INVITE_PATH.unlink(missing_ok=True)
    during = _say([ASK])
    assert during["bearing_deg"] == -20.0 and during["until"] > time.time()   # open while it is said already
    assert during["from"] >= during["until"] - 0.01, during   # but no answer counts while it plays (live, 2026-12-17)
    after = g.invite()
    assert abs(after["until"] - (g._spoke["end"] + g.INVITE_S)) < 0.05, after  # INVITE_S after the line ended
    assert abs(after["from"] - (g._spoke["end"] + g.INVITE_TAIL_S)) < 0.05, after   # from its end and a short tail
    assert g.invite(after["until"] + 0.1) == {"until": 0.0, "bearing_deg": None, "line": ""}
    g.INVITE_PATH.unlink()
    _say([CALL], bearing=12.0)
    assert g.invite()["bearing_deg"] == 12.0


def test_plain_line_or_no_guest_opens_nothing():
    g.INVITE_PATH.unlink(missing_ok=True)
    _say([PLAIN])
    _say([ASK], bearing=None)
    assert g.invite() == {"until": 0.0, "bearing_deg": None, "line": ""}


def test_talk_off_says_nothing_that_asks():
    g.INVITE_PATH.unlink(missing_ok=True)
    for _ in range(20):
        _say([ASK, CALL, PLAIN], talk=False)
        assert Mouth.said == [PLAIN[1]], Mouth.said
    assert g.invite() == {"until": 0.0, "bearing_deg": None, "line": ""}
    for _ in range(30):
        assert not door_lines.promises(wave_lines.room_line(talk=False)[1])
        assert not door_lines.promises(door_lines.welcome(1, talk=False)[1])


def test_endpoint():
    from api import server
    g.INVITE_PATH.unlink(missing_ok=True)
    assert server.greet_invite() == {"until": 0.0, "bearing_deg": None, "line": ""}
    _say([ASK], bearing=-5.0)
    assert server.greet_invite()["bearing_deg"] == -5.0

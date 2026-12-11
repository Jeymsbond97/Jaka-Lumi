"""lumi.py while the API runs the flower hand-over (manipulation/flower.py): no arm, base, waist, lift or wave action
starts (a spoken reason instead), and a voice stop reaches the API's skill (POST /skills/stop). Fake API answers;
nothing reaches the robot. Run: .venv/bin/python -m pytest tests/test_flower_assistant.py -q"""
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from assistant import lumi                          # noqa: E402
from assistant import flower_voice as fv            # noqa: E402


@pytest.fixture
def api(monkeypatch):
    calls, st = [], {"skill": "flower", "status": "running"}

    def fake(path, body=None, timeout=3.0):
        calls.append((path, body))
        return dict(st) if path == "/skills/state" else {"ok": True}
    monkeypatch.setattr(lumi, "_api", fake)
    monkeypatch.setattr(lumi, "_api_offline", lambda: False, raising=False)
    monkeypatch.setattr(lumi, "safe", lambda fn, *a, **k: fn(*a, **k) if fn is getattr(lumi, "flower_stop", 0) else None)
    seen = getattr(lumi, "_flower_seen", {})
    seen["at"] = -1e9
    yield calls, st
    seen["at"] = -1e9


def me():
    said = []
    return types.SimpleNamespace(said=said, fetch_say=lambda en, ko: said.append(en), keep_listening=lambda: None,
                                 base_off=lambda *a, **k: False, mission_running=lambda: False, reached_at=0.0,
                                 modes=types.SimpleNamespace(wave=True, patrol=True)), said


@pytest.mark.parametrize("action", ["wave", "arm", "pick", "fetch", "go_to", "turn", "waist", "lift", "give"])
def test_no_body_action_while_the_flower_runs(api, action):
    s, said = me()
    assert lumi.Lumi.act(s, action, "left") == "refused"
    assert said == [lumi.FLOWER_BUSY_SAY[0]]


def test_wave_and_waist_rest_refused(api):
    s, said = me()
    assert lumi.Lumi.wave(s) is False and said == [lumi.FLOWER_BUSY_SAY[0]]
    assert lumi.waist_home("test") is False and lumi.waist_home_rest("test") is False
    assert lumi.Lumi.turn_body_to(s, 40.0) == 40.0          # nothing turned


def test_voice_stop_reaches_the_skill(api):
    calls, st = api
    s, said = me()
    lumi.Lumi.act(s, "stop", "")
    assert ("/skills/stop", {}) in calls


PAUSE_WORDS = ["잠깐", "잠깐만요", "잠시만요", "잠깐만 기다려"]


def idle_lumi(word, said, stopped):
    """A Lumi idle (no talk) that hears word once."""
    import time as _t
    s = types.SimpleNamespace(markers=["home"], lang="ko", mic=types.SimpleNamespace(
        next=lambda t: types.SimpleNamespace(seconds=0.8, mono=b"", during_speech=False, t_start=_t.time())),
        traveling=lambda: False, fetch_status=lambda: "idle", stop_all=lambda text="": stopped.append(word),
        fetch_say=lambda en, ko: said.append(ko), keep_listening=lambda: None, followup_until=0.0)
    s.stop_word = lambda text: lumi.Lumi.stop_word(s, text)
    s.moving_now = lambda: lumi.Lumi.moving_now(s)
    s.flower_paused_by = lambda text: lumi.Lumi.flower_paused_by(s, text)
    s.flower_pause = lambda text: lumi.Lumi.flower_pause(s, text)
    return s


@pytest.mark.parametrize("word", ["멈춰", "그만", "스톱", "정지", "stop", "그만그만", "멈춰 봐", "잠깐 멈춰"] + PAUSE_WORDS)
def test_stop_word_without_name_stops_the_flower(api, monkeypatch, word):
    """Idle (no talk): anyone's stop word stops the rose hand-over at once, no wake word, no model. A pause word
    ("잠깐", "잠시만요") pauses it instead and Lumi asks whether to go on; 멈춰 / 그만 / 스톱 / stop / 정지 stay a full STOP."""
    calls, st = api
    import time as _t
    monkeypatch.setattr(lumi.ears, "transcribe", lambda mono: word)
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a model asked")))
    said, stopped = [], []
    s = idle_lumi(word, said, stopped)
    monkeypatch.setattr(lumi, "safe", lambda fn, *a, default=None, **k: default if fn is lumi.agv.status else fn(*a, **k))
    t0 = _t.perf_counter()
    assert lumi.Lumi.check_wake(s) is True
    assert _t.perf_counter() - t0 < 0.5
    paused = [p for p, _ in calls if p == "/skills/flower/pause"]
    if word in PAUSE_WORDS:
        assert stopped == [] and paused and said == [fv.ASK["resume"][1]] and s.followup_until > _t.time(), (calls, said)
    else:
        assert stopped == [word] and not paused


@pytest.mark.parametrize("answer", [None, {"ok": False, "paused": False}])
def test_pause_word_stops_when_the_skill_cannot_pause(api, monkeypatch, answer):
    """The pause call fails (no answer, or ok false): a full STOP, never moving on after a pause word."""
    calls, st = api
    monkeypatch.setattr(lumi.ears, "transcribe", lambda mono: "잠깐만요")
    monkeypatch.setattr(lumi, "_api", lambda path, body=None, timeout=3.0: calls.append((path, body)) or (
        dict(st) if path == "/skills/state" else answer))
    monkeypatch.setattr(lumi, "safe", lambda fn, *a, default=None, **k: default if fn is lumi.agv.status else fn(*a, **k))
    said, stopped = [], []
    s = idle_lumi("잠깐만요", said, stopped)
    assert lumi.Lumi.check_wake(s) is True
    assert ("/skills/flower/pause", {}) in calls and stopped == ["잠깐만요"] and said == []


def test_flower_talk_without_name_is_no_stop(api, monkeypatch):
    calls, st = api
    s = types.SimpleNamespace(markers=["home"])
    for words in ("꽃 예쁘다", "장미 좀 줘 봐", "다시 줘 봐", "계속 해"):
        assert not lumi.Lumi.stop_word(s, words), words


def test_actions_go_on_when_no_flower(api):
    calls, st = api
    st["status"] = "done"
    assert lumi.flower_running() is False



def test_no_answer_counts_as_running(monkeypatch):
    monkeypatch.setattr(lumi, "_api", lambda path, body=None, timeout=3.0: None)   # the API down or slow
    monkeypatch.setattr(lumi, "_api_offline", lambda: False, raising=False)
    getattr(lumi, "_flower_seen", {})["at"] = -1e9
    assert lumi.flower_running() is True
    getattr(lumi, "_flower_seen", {})["at"] = -1e9


@pytest.mark.parametrize("call", [
    lambda L, s: L.move_by(s, "move", "forward 1"),
    lambda L, s: L.start_trip(s, "home"),
    lambda L, s: L.fetch_start(s, {"object": "cup"}),
    lambda L, s: L.arm_pose(s, "fold"),
])
def test_drives_and_arm_poses_refused(api, call):
    s, said = me()
    call(lumi.Lumi, s)
    assert said == [lumi.FLOWER_BUSY_SAY[0]]


def test_quick_command_refused(api, monkeypatch):
    s, said = me()
    monkeypatch.setattr(lumi.brain_mod, "intent", lambda text, markers: ("wave", ""))
    s.markers = []
    assert lumi.Lumi.quick_command(s, "wave") is True and said == [lumi.FLOWER_BUSY_SAY[0]]

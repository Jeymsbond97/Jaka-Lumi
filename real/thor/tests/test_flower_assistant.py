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

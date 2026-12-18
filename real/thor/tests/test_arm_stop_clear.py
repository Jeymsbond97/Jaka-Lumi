import json

from tasks import wave_greet as wg


def _setup(tmp_path, monkeypatch, text, near=False):
    stop = tmp_path / "stop"
    stop.write_text(text)
    modes = tmp_path / "modes.json"
    modes.write_text(json.dumps({"welcome": True}))
    monkeypatch.setattr(wg, "ARM_STOP_PATH", stop)
    monkeypatch.setattr(wg, "MODES_PATH", modes)
    monkeypatch.setattr(wg, "_someone_within", lambda m: near)
    monkeypatch.setattr(wg, "log", lambda *a, **k: None)
    wg._near["at"] = 0.0
    return stop


def test_too_close_stop_clears_after_quiet(tmp_path, monkeypatch):
    stop = _setup(tmp_path, monkeypatch, "1000.0 close")
    assert not wg._close_stop_over(now=1005.0) and stop.exists()
    assert wg._close_stop_over(now=1011.0) and not stop.exists()


def test_someone_near_keeps_it(tmp_path, monkeypatch):
    stop = _setup(tmp_path, monkeypatch, "1000.0 close", near=True)
    assert not wg._close_stop_over(now=1020.0) and stop.exists()


def test_a_real_stop_needs_the_switches(tmp_path, monkeypatch):
    stop = _setup(tmp_path, monkeypatch, "1000.0")
    assert not wg._close_stop_over(now=5000.0) and stop.exists()

"""Self-check of the WAVE button's hello: the lines (tasks/hello_lines.py: count, no duplicates, to 손님,
never 고객님 (owner, 2026-12-11), 2-3 polite formal sentences, no time of day, no repeat of the last RECENT) and POST /arm/wave saying one of them while the
hand swings, whatever the modes. Fakes only, nothing moves: python tests/test_wave_hello.py"""
import random
import re
import sys
import tempfile
import threading
import time
from pathlib import Path

from tests import no_robot                           # noqa: F401  any connection to the robot fails the test

from api import server
from manipulation import wave
from tasks import hello_lines as h
from tests.test_wave_bye import CASUAL_END, POLITE_END, TIME_WORDS, sentences


def test_lines():
    assert len(h.HELLO) >= 40, len(h.HELLO)
    assert len({ko for _, ko in h.HELLO}) == len(h.HELLO)
    for en, ko in h.HELLO:
        assert en == "" and ("손님" in ko and "고객님" not in ko), ko
        assert ko.startswith(("어서 오세요, 손님", "어서 오십시오, 손님")) \
            and "어서 오" in ko, ko                                      # a first guest's welcome (owner, 2026-12-11)
        s = sentences(ko)
        assert 2 <= len(s) <= 3, ko
        for t in s:
            assert POLITE_END.search(t) and not (CASUAL_END.search(t) and not t.endswith("니다")), (ko, t)
        assert "당신" not in ko and not any(w in ko for w in TIME_WORDS), ko


def test_no_recent_repeat():
    h._recent.clear()
    rng = random.Random(2)
    said = [h.line(rng) for _ in range(500)]
    for i in range(len(said)):
        assert said[i] not in said[max(0, i - h.RECENT):i], i


def test_endpoint():
    """All modes off: /arm/wave still says a hello, and swings while it is said."""
    server.MODES_FILE = Path(tempfile.mkdtemp()) / "lumi_modes.json"
    server.running_now = lambda: None
    server._bg = lambda fn: threading.Thread(target=fn, daemon=True).start()
    said, speaking, gate = [], threading.Event(), threading.Event()

    class Mouth:
        @staticmethod
        def say(text, **k):
            said.append(text)
            speaking.set()
            gate.wait(10)

    import audio
    sys.modules["audio.mouth"], audio.mouth = Mouth, Mouth
    real_wave = wave.wave

    def fake_wave(on_start=None, on_up=None, until=None):
        on_up()
        assert speaking.wait(5) and until() is True
        gate.set()
        t0 = time.time()
        while until() and time.time() - t0 < 5:
            time.sleep(0.01)
        assert until() is False
    try:
        wave.wave = fake_wave
        assert server.arm_wave() == {"ok": True}
        assert len(said) == 1 and said[0] in {ko for _, ko in h.HELLO}, said
    finally:
        wave.wave = real_wave


if __name__ == "__main__":
    test_lines()
    test_no_recent_repeat()
    test_endpoint()
    print("wave hello: ok")

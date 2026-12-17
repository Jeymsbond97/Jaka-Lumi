"""Self-check of the WAVE button's hello: the lines (tasks/hello_lines.py: count, no duplicates, to 손님,
never 고객님 (owner, 2026-12-11), composed 3-4 formal sentences (2026-12-15), no time of day, no recent repeat) and POST /arm/wave saying one of them while the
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
from tasks import greetings as _greetings  # noqa: E402

_greetings.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)
from tests.test_wave_bye import CASUAL_END, POLITE_END, TIME_WORDS, sentences


def test_lines():
    """Composed (tasks/greetings.py "wave", owner 2026-12-15): a hello to 손님, a welcome or thanks, who Lumi is, an
    offer that opens the reply window; 3-4 formal sentences, thousands of lines; a group gets its own shared line."""
    from tasks import greetings
    assert len(h.HELLO) >= 1000, len(h.HELLO)
    assert len({ko for _, ko in h.HELLO}) == len(h.HELLO)
    for en, ko in h.HELLO:
        assert en and "손님" not in ko and "고객님" not in ko and "루미" in ko, ko
        assert greetings.asks(ko) and not re.search(r"어서 (?:들어)?오|환영", ko), ko   # in the room: no door welcome
        s = sentences(ko)
        assert 3 <= len(s) <= 4, ko
        for t in s[1:]:                                   # after the 해요체 greeting (2026-12-17)
            assert POLITE_END.search(t) and not (CASUAL_END.search(t) and not t.endswith("니다")), (ko, t)
        assert "당신" not in ko and not any(w in ko for w in TIME_WORDS), ko
    assert h.kind(0) == h.kind(1) == "wave" and h.kind(2) == "group_room_2" and h.kind(7) == "group_room_4"
    assert "여러분" in h.line(people=5)[1] and "두 분" in h.line(people=2)[1]


def test_no_recent_repeat():
    from tasks import greetings
    rng = random.Random(2)
    said = [h.line(rng) for _ in range(500)]
    for i in range(len(said)):
        assert said[i] not in said[max(0, i - greetings.RECENT):i], i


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
        server.wave_greet.people_near = lambda m=4.0: 1                # one guest in view (no camera in the test)
        opened, real_open = [], server.wave_greet._invite_open
        server.wave_greet._invite_open = lambda until, bearing, line="", opens=None: opened.append((until, bearing, line, opens))
        assert server.arm_wave() == {"ok": True}
        assert len(said) == 1 and said[0] in {ko for _, ko in h.HELLO}, said
        # its offer opens the reply window to anyone in front, again when the line ends (owner, 2026-12-15)
        assert len(opened) == 2 and all(b is None and l == said[0] for _, b, l, _ in opened), opened
        assert abs(opened[1][0] - time.time() - server.wave_greet.INVITE_S) < 1.0, opened
        # nothing counts while the line plays: only from its end + INVITE_TAIL_S (live, 2026-12-17)
        assert opened[0][3] == opened[0][0] and \
            abs(opened[1][3] - time.time() - server.wave_greet.INVITE_TAIL_S) < 1.0, opened
    finally:
        wave.wave = real_wave
        if "real_open" in locals():
            server.wave_greet._invite_open = real_open


if __name__ == "__main__":
    test_lines()
    test_no_recent_repeat()
    test_endpoint()
    print("wave hello: ok")

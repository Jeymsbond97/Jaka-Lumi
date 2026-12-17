"""Self-check of the goodbye wave: the lines (tasks/bye_lines.py: count, no duplicates, to 손님,
never 고객님 (owner, 2026-12-11), composed 3-4 formal sentences (2026-12-15), no recent repeat), the longer wave while Lumi speaks (manipulation/wave.py `until`) and
POST /arm/wave_bye (api/server.py). Fakes only, nothing moves: python tests/test_wave_bye.py"""
import random
import re
import tempfile
import threading
import time
from pathlib import Path

from tests import no_robot                           # noqa: F401  any connection to the robot fails the test
from fastapi import HTTPException

from api import server
from manipulation import wave
from robot import motion
from tasks import bye_lines as b
from tasks import greetings as _greetings  # noqa: E402

_greetings.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)

POLITE_END = re.compile(r"(?:니다|니까|시오|님)$")   # 합쇼체, or ending on the address (손님)
CASUAL_END = re.compile(r"(?:야|해|어|아|지|냐|니|자|라|다|요)$")   # 반말, 해라체 ("좋다", "가자"), 해요체 too
TIME_WORDS = ("아침", "오전", "점심", "오후", "저녁", "밤")


def sentences(ko):
    return [t.strip(" '\"~,") for t in re.split(r"[.!?]+", ko) if t.strip(" '\"~,")]


def test_lines():
    """Composed (tasks/greetings.py "bye", owner 2026-12-15): a warm farewell, thanks, a wish, to 손님 once; a group of
    two or more in view one shared line by their number; no offer of a chat."""
    from tasks import greetings
    assert len(b.BYE) >= 1200, len(b.BYE)
    assert len({ko for _, ko in b.BYE}) == len(b.BYE)                     # no Korean line twice
    assert all(en and re.search(r"[가-힣]", ko) for en, ko in b.BYE)       # (EN, KO)
    assert sum("쿳션" in ko for _, ko in b.BYE) >= 50
    for _, ko in b.BYE:
        assert "손님" not in ko and "고객님" not in ko and "찾아 주" not in ko, ko
        assert not greetings.OFFERS.search(ko) and "?" not in ko, ko
        s = sentences(ko)
        assert 3 <= len(s) <= 4, ko
        for t in s[1:]:                                   # after the 해요체 goodbye word (2026-12-17)
            assert POLITE_END.search(t) and not (CASUAL_END.search(t) and not t.endswith("니다")), (ko, t)
        assert "당신" not in ko and not any(w in ko for w in TIME_WORDS), ko
    assert "세 분" in b.line(people=3)[1] and "손님" not in b.line(people=0)[1]


def test_no_recent_repeat():
    from tasks import greetings
    rng = random.Random(1)
    said = [b.line(rng) for _ in range(500)]
    for i in range(len(said)):
        assert said[i] not in said[max(0, i - greetings.RECENT):i], i


def test_wave_until():
    """`until`: after SWINGS, one more swing (the same checked pair) while it says so, at most MAX_SWINGS."""
    real = (wave.plan, motion.move_path, motion._stopped)
    top, swing = [0.0] * 6, [1.0] * 6
    moves = []
    wave.plan = lambda: ([], [swing, top] * wave.SWINGS)
    motion.move_path = lambda path, queued=False: moves.append([t for t, _ in path])
    motion._stopped = threading.Event()
    try:
        wave.wave()                                                   # unchanged without until
        assert moves == [[swing, top] * wave.SWINGS]
        moves.clear()
        left = [2]
        wave.wave(until=lambda: (left.__setitem__(0, left[0] - 1), left[0] >= 0)[1])
        assert moves == [[swing, top] * wave.SWINGS, [swing, top], [swing, top]], moves
        moves.clear()
        wave.wave(until=lambda: True)                                 # speech that never ends: capped
        assert sum(len(m) for m in moves) == 2 * wave.MAX_SWINGS and wave.MAX_SWINGS > wave.SWINGS
    finally:
        wave.plan, motion.move_path, motion._stopped = real


def test_endpoint():
    """POST /arm/wave_bye: the checked wave, a bye line said in the background from on_up (whatever the modes) while
    the swings go on until it ends; answers like /arm/wave."""
    server.MODES_FILE = Path(tempfile.mkdtemp()) / "lumi_modes.json"   # all modes off: still says goodbye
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
    real_mouth = getattr(audio, "mouth", None)
    import sys
    sys.modules["audio.mouth"], audio.mouth = Mouth, Mouth
    calls, real_wave = [], wave.wave

    def fake_wave(on_start=None, on_up=None, until=None):
        assert server._waving.is_set() and on_start is None
        on_up()                                                       # returns at once: the speech runs beside
        assert speaking.wait(5) and until() is True                   # still speaking: keep swinging
        calls.append("swing")
        gate.set()
        t0 = time.time()
        while until() and time.time() - t0 < 5:
            time.sleep(0.01)
        assert until() is False                                       # the words ended: the swings stop
    try:
        wave.wave = fake_wave
        server.wave_greet.people_near = lambda m=4.0: 1                # one guest in view (no camera in the test)
        assert server.arm_wave_bye() == {"ok": True}
        assert calls == ["swing"] and len(said) == 1 and said[0] in {ko for _, ko in b.BYE}, said
        assert not server._waving.is_set()
        for err, code in ((wave.WaveError(*wave.HOLDING), 409), (motion.MotionError("stopped"), 409)):
            def refuse(**k):
                raise err
            wave.wave = refuse
            try:
                server.arm_wave_bye()
                raise AssertionError("not refused")
            except HTTPException as e:
                assert e.status_code == code and e.detail == (err.args[0] if isinstance(err, wave.WaveError)
                                                              else str(err)), e.detail
            assert not server._waving.is_set()
        server.running_now = lambda: "task"                           # busy: 409 before anything moves
        wave.wave = lambda **k: calls.append("moved")
        try:
            server.arm_wave_bye()
            raise AssertionError("not refused")
        except HTTPException as e:
            assert e.status_code == 409 and e.detail == server.BUSY_MSG
        assert calls == ["swing"]
    finally:
        wave.wave = real_wave
        if real_mouth is not None:
            sys.modules["audio.mouth"], audio.mouth = real_mouth, real_mouth
        else:
            sys.modules.pop("audio.mouth", None)
            del audio.mouth


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("wave bye ok")

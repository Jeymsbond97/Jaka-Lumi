"""Self-check of Lumi's language (assistant/lumi.py): Korean by default, English for a talk in English, Korean again
once that talk is over or the person has left (owner, 2026-12-11). No robot: python tests/test_lumi_lang.py"""
import re
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from assistant import lumi                          # noqa: E402
from assistant import brain as brain_mod            # noqa: E402

said = []
lumi.mouth = types.SimpleNamespace(say=lambda text, **k: said.append(text))
lumi.log = lambda *a: None


def fresh():
    L = lumi.Lumi.__new__(lumi.Lumi)
    L.lang, L.current, L.voice_until, L.closing_pending = lumi.DEFAULT_LANG, None, 0.0, None
    L.vision = types.SimpleNamespace(know=lambda t: (types.SimpleNamespace(talking=False), None), present=lambda t: True)
    L.brain = types.SimpleNamespace(reset=lambda: None, farewell=lambda text, lang: "")
    L.turn_head = lambda *a, **k: None
    L.waist_rest = lambda *a, **k: None
    L.traveling = lambda: False
    L.look_held = lambda: False
    L.own_echo = lambda text, s: False
    said.clear()
    return L


def person(i, angle=0.0):
    return types.SimpleNamespace(id=i, distance=1.5, angle=angle, greeted=False)


def hear(L, text, lang):
    lumi.ears.listen, lumi.ears.understood = (lambda **k: text), (lambda **k: True)
    lumi.ears.last_stt.update(language={"en": "english", "ko": "korean"}[lang], text=text)   # as whisper names it
    return L.hear(5)


real_listen, real_understood = lumi.ears.listen, lumi.ears.understood


def test_korean_by_default():
    assert lumi.DEFAULT_LANG == "ko" and re.search(r"[가-힣]", lumi.GREETING) and not re.search(r"[가-힣]", lumi.GREETING_EN)
    mouth_src = (Path(lumi.__file__).resolve().parent.parent / "audio" / "mouth.py").read_text()
    assert f'"{lumi.GREETING}"' in mouth_src and f'"{lumi.GREETING_EN}"' in mouth_src   # cached: plays at once
    L = fresh()
    L.greet(person(1))
    assert said == [lumi.GREETING] and L.lang == "ko", said


def test_english_then_back():
    L = fresh()
    L.greet(a := person(1))
    assert hear(L, "Where is the meeting room?", "en") == ("Where is the meeting room?", True) and L.lang == "en"
    said.clear()
    L.greet(person(2, 30.0))                        # someone else waves during the English talk: English
    assert said == [lumi.GREETING_EN] and L.lang == "en", said
    brain_mod.FORCED_LANG["lang"] = "en"
    L.current = a
    L.end_conversation(None, quiet=True)            # the talk is over: Korean again
    assert L.lang == "ko" and "lang" not in brain_mod.FORCED_LANG
    said.clear()
    L.lang, L.current = "en", None                  # an English talk that ended without end_conversation: someone new
    L.greet(person(3))                              # is greeted in Korean all the same
    assert said == [lumi.GREETING] and L.lang == "ko", said
    assert hear(L, "회의실이 어디예요?", "ko")[0] and L.lang == "ko"
    assert hear(L, "And the toilet?", "en")[0] and L.lang == "en"
    assert hear(L, "화장실은요?", "ko")[0] and L.lang == "ko"   # whatever they speak now


def test_wave_greet_follows_the_talk():
    """The wave greeting (tasks/wave_greet.py) greets in Korean unless the talk is in English (start(lang=...))."""
    from tasks import wave_greet
    assert wave_greet._lang() == 1 and wave_greet._st["lang"] == 1
    src = Path(lumi.__file__).read_text()
    assert 'lang=lambda: 0 if self.lang == "en" else 1' in src
    assert "random.randrange(2)" not in Path(wave_greet.__file__).read_text()


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn()
    finally:
        lumi.ears.listen, lumi.ears.understood = real_listen, real_understood
    print("lumi language: ok")

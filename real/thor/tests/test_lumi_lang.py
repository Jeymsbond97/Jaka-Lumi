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
lumi.mouth = types.SimpleNamespace(say=lambda text, **k: said.append(text), own_voice=lambda u: False,
                                   lang_of=lumi.mouth.lang_of)
lumi.log = lambda *a: None
lumi.on_charger = lambda: False                     # no robot asked where it stands


def fresh():
    L = lumi.Lumi.__new__(lumi.Lumi)
    L.lang, L.current, L.voice_until, L.closing_pending = lumi.DEFAULT_LANG, None, 0.0, None
    L.vision = types.SimpleNamespace(know=lambda t: (types.SimpleNamespace(talking=False), None), present=lambda t: True)
    L.brain = types.SimpleNamespace(reset=lambda: None, farewell=lambda text, lang: "")
    L.turn_head = lambda *a, **k: None
    L.waist_rest = lambda *a, **k: None
    L.traveling = lambda: False
    L.look_held = lambda: False
    L.own_echo = lambda text, s=0: False
    L.markers = []
    said.clear()
    return L


def person(i, angle=0.0):
    return types.SimpleNamespace(id=i, distance=1.5, angle=angle, greeted=False)


def hear(L, text, lang):
    lumi.ears.listen, lumi.ears.understood = (lambda **k: text), (lambda **k: True)
    lumi.ears.last_stt.clear()
    lumi.ears.last_stt.update(language={"en": "english", "ko": "korean"}[lang], text=text, logprob=-0.2)   # as whisper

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


def stt(text, lang="en", logprob=-0.2, prob=None):
    lumi.ears.last_stt.clear()
    lumi.ears.last_stt.update(language={"en": "english", "ko": "korean"}[lang], text=text, logprob=logprob,
                              lang_prob=prob)


def test_fillers_get_no_reply():
    """Noise heard as "Wow.", "Okay.", "This evening." in a talk: no answer, no "say it again" (owner, 2026-12-11)."""
    L = fresh()
    L.brain.history = [("hi", "안녕하세요, 루미입니다.")]
    for text in ("Wow.", "Okay.", "Oh.", "Uh.", "Yeah.", "This evening.", "Okay, okay.", "와.", "음."):
        stt(text)
        assert L.not_to_me(text), text
    stt("Nice one.", logprob=-1.4)                              # two words whisper was not sure of
    assert L.not_to_me("Nice one.") == "short and unclear"
    for text in ("Lumi.", "Stop!", "Where is the meeting room?", "회의실이 어디예요?", "Nice one."):
        stt(text, "ko" if re.search(r"[가-힣]", text) else "en")
        assert L.not_to_me(text) is None, text                  # a call, a stop, a real question: answered
    L.brain.history = [("hi", "무엇을 도와드릴까요?")]
    stt("Yes.")
    assert L.not_to_me("Yes.") is None                          # the answer to Lumi's own question
    L.brain.history = [("hi", "안녕하세요, 루미입니다.")]
    answered = []                                               # in the listening turn: nothing reaches answer()
    L.pending_text, L.warm_llm, L.interrupted = None, lambda: None, lambda: False
    L.follow_filter, L.who_spoke, L.answer, L.mission_hold = (lambda t, u: False), (lambda u, t: None), \
        answered.append, None
    for text, want in (("Wow.", []), ("Okay.", []), ("Where is the meeting room?", []),   # no name: a guest's words
                       ("Lumi, where is the meeting room?", ["where is the meeting room?"])):      # (owner, 2026-12-11)
        answered.clear()
        lumi.ears.listen = lambda **k: (text, None)
        stt(text)
        L.talk_turn()
        assert answered == want and said == [], (text, answered, said)


def test_english_only_on_a_sentence():
    """Korean stays for a filler or a bare name in English; a real English sentence switches the talk."""
    L = fresh()
    for text in ("Wow.", "Okay.", "Yeah.", "This evening.", "Come.", "No.", "Lumi.", "yes", "ok", "mm", "hm", "uh",
                 "oh", "What's that?", "Go home.", "Thank you."):
        stt(text, prob=0.95)
        assert L.heard_lang(text) == "ko", text
    stt("I want to see the meeting room.", prob=0.3)            # whisper unsure it is English at all
    assert L.heard_lang("I want to see the meeting room.") == "ko"
    for text in ("I want to see the meeting room.", "Where is the toilet?"):
        L.lang = "ko"
        stt(text, prob=0.9)
        assert L.heard_lang(text) == "en", text
    L.lang = "en"                                               # in an English talk a short answer stays English,
    stt("Yes.")                                                 # Korean switches back at once
    assert L.heard_lang("Yes.") == "en"
    stt("네.", "ko")
    assert L.heard_lang("네.") == "ko"
    src = Path(lumi.__file__).read_text()                       # the call ("Lumi.") keeps the talk's language
    assert "lang = self.heard_lang(rest) if rest else self.lang" in src


def test_goodbye_heard_in_the_talks_language():
    """A goodbye heard is answered in the talk's language: a lone "Bye." gets a Korean goodbye unless the talk is in
    English (live, 2026-12-17: "Bye." got an English goodbye)."""
    L = fresh()
    stt("Bye.", prob=0.95)
    assert L.bye_lang("Bye.") == 1
    stt("안녕히 계세요.", "ko")
    assert L.bye_lang("안녕히 계세요.") == 1
    L.lang = "en"
    stt("Bye.")
    assert L.bye_lang("Bye.") == 0
    assert "wave_greet.heard_bye(self.bye_lang(text))" in Path(lumi.__file__).read_text()


def test_fallbacks_in_korean():
    src = Path(lumi.__file__).read_text()
    assert 'mouth.say("I\'m right here.")' not in src and 'mouth.say("Sorry, I can\'t get closer' not in src
    brain_mod.FORCED_LANG["lang"] = "ko"
    real_chat, brain_mod._chat = brain_mod._chat, lambda *a, **k: "not json"
    real_search, brain_mod.knowledge.search = brain_mod.knowledge.search, lambda *a, **k: []
    real_ex, brain_mod._examples = brain_mod._examples, lambda *a, **k: ""
    try:
        out = brain_mod.Brain().respond("hello there", ["home"])
        assert re.search(r"[가-힣]", out["say"]), out
    finally:
        brain_mod._chat = real_chat
        brain_mod.knowledge.search, brain_mod._examples = real_search, real_ex
        brain_mod.FORCED_LANG.pop("lang", None)


def test_wave_greet_follows_the_talk():
    """The wave greeting (tasks/wave_greet.py) greets in Korean unless the talk is in English (start(lang=...))."""
    from tasks import wave_greet
    assert wave_greet._lang() == 1 and wave_greet._st["lang"] == 1
    src = Path(lumi.__file__).read_text()
    assert 'lang=lambda: 0 if self.lang == "en" else 1' in src
    assert 'door_home=lambda: (welcome_on() or _switch("greeter")) and on_charger() and' in src   # the door also with
    # Wave + Greeter, only docked: DOOR is measured from the charger (owner, 2026-12-11)
    assert "random.randrange(2)" not in Path(wave_greet.__file__).read_text()


if __name__ == "__main__":
    try:
        for name, fn in list(globals().items()):
            if name.startswith("test_"):
                fn()
    finally:
        lumi.ears.listen, lumi.ears.understood = real_listen, real_understood
    print("lumi language: ok")

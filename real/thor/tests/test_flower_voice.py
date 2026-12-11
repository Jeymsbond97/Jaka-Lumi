"""Self-check of the flower voice commands (assistant/flower_voice.py, lumi.Lumi.flower_voice): generated held-out
phrasings per intent (tests/flower_voice_cases.py), guests' flower talk that must do nothing, STOP without any model,
and an unsure LLM reading that is asked, never done. Nothing moves: python tests/test_flower_voice.py"""
import collections
import json
import time
import types

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from assistant import flower_voice as fv
from assistant import lumi
from assistant import wake_gate
from tests import flower_voice_cases as fc

RUNNING_FOR = {"release": "offering", "put_back": "offering", "repick": "looking", "continue": "looking", "stop": "offering",
               "pause": "offering"}


def score(cases):
    """{intent: (right, wrong, missed, total)} with layers 1 and 2 (no model)."""
    out = collections.defaultdict(lambda: [0, 0, 0, 0])
    wrong = []
    for words, want in cases:
        phase = RUNNING_FOR.get(want)
        got = fv.read(words, running=phase is not None, phase=phase or "", llm=False).intent
        row = out[want or "none"]
        row[3] += 1
        if got == want:
            row[0] += 1
        elif got is None:
            row[2] += 1
        else:
            row[1] += 1
            wrong.append((words, want, got))
    return {k: tuple(v) for k, v in out.items()}, wrong


def main():
    report = {}
    for name, cases, floor in (("tuned", fc.cases(), {"start": 0.99}), ("held", fc.cases2(), {"start": 0.85})):
        got, wrong = score(cases)
        report[name] = got
        assert not wrong, (name, wrong[:10])                       # a wrong intent is never acted on
        for intent, (right, _, missed, total) in got.items():
            assert total >= (10 if intent == "none" else 30), (name, intent, total)
            assert right / total >= floor.get(intent, 0.98), (name, intent, right, total)
    assert sum(t for *_, t in report["tuned"].values()) >= 2000    # thousands of generated phrasings

    # guests talking about the flower without the name: the wake gate ignores them (no command, no reply)
    for words in fc.NEGATIVE_NO_CALL:
        assert wake_gate.decide(words).kind == "ignore", words
    # Korean talk that is not about the flower: no flower command, also while the skill runs
    for words in ("투자는 얼마나 받았어요?", "고마워 잘 들었어", "원래 자리로 돌아가", "계속 얘기해 주세요", "저거 좀 세게 떼주세요.",
                  "그것만 계속", "다시 말해 줘", "화장실 어디예요?", "손 흔들어 줘", "이리 와"):
        assert fv.read(words, running=False, llm=False).intent is None, words
    for words in ("투자는 얼마나 받았어요?", "고마워 잘 들었어", "원래 자리로 돌아가", "화장실 어디예요?", "손 흔들어 줘"):
        assert fv.read(words, running=True, phase="offering", llm=False).intent is None, words

    # STOP: layer 1, never a model, at once
    def boom(*a):
        raise AssertionError("the LLM was asked for a stop word")
    for words in fc.STOP + ["루미야 멈춰", "어 그만", "잠깐 멈춰", "STOP", "그만그만"]:
        t0 = time.perf_counter()
        r = fv.read(words, running=True, phase="picking", ask=boom)
        assert r.intent == "stop" and r.how == "stop" and time.perf_counter() - t0 < 0.01, (words, r)
    for words in fc.PAUSE + ["루미야 잠깐만요!", "어 잠시만"]:                   # a pause: layer 1 too, not a full stop
        t0 = time.perf_counter()
        r = fv.read(words, running=True, phase="picking", ask=boom)
        assert r.intent == "pause" and r.how == "pause" and time.perf_counter() - t0 < 0.01, (words, r)
        assert not fv.is_stop(words) and fv.read(words, llm=False).intent is None, words   # no rose running: nothing
    assert fv.llm_read("멈춰", ask=lambda *a: ("stop", 0.99)) == (None, 0.99)   # the model never gives STOP

    # the model's reading: only for words about the flower; under CONFIDENT asked, never done
    assert fv.read("오늘 날씨 어때요", ask=boom).intent is None
    asked = []
    r = fv.read("저 예쁜 거 하나 얻어 갈 수 있나 꽃", ask=lambda t, run, ph: asked.append(t) or ("start", 0.6))
    assert asked and r == fv.Reading("start", "llm", 0.6)
    lumi_check(report)
    print("flower voice ok:", json.dumps({k: {i: f"{v[0]}/{v[3]}" for i, v in sorted(r.items())} for k, r in report.items()},
                                         ensure_ascii=False))


def lumi_check(report):
    """Lumi.flower_voice: STOP while the rose runs stops at once without the brain; a guess is asked, then done on a yes."""
    calls, said = [], []
    real = lumi._api, lumi.flower_running, fv._ask_llm
    state = {"skill": "flower", "status": "running", "flower": {"phase": "picking"}}
    lumi._api = lambda path, body=None, timeout=3.0: calls.append((path, body)) or (state if path == "/skills/state" else {"ok": True})
    L = lumi.Lumi.__new__(lumi.Lumi)
    L.lang, L.markers, L.followup_until = "ko", ["home"], 0.0
    L.brain = types.SimpleNamespace(history=[])
    L.fetch_say = lambda en, ko: said.append(ko)
    L.keep_listening = lambda: None
    L.stop_all = lambda text="": calls.append(("STOP", text))
    try:
        lumi.flower_running = lambda: True
        fv._ask_llm = lambda *a: (_ for _ in ()).throw(AssertionError("LLM asked for a stop"))
        t0 = time.perf_counter()
        assert L.flower_voice("멈춰!") and ("STOP", "멈춰!") in calls
        assert time.perf_counter() - t0 < 0.05
        lumi.flower_running = lambda: False                        # not running: "꽃 주세요" starts it
        calls.clear()
        assert L.flower_voice("꽃 한 송이 주세요")
        assert ("/skills/flower", {"method": "planned", "lang": "ko"}) in calls and said[-1] == fv.SAY["start"][1]
        calls.clear()
        fv._ask_llm = lambda *a: ("start", 0.55)                   # an unsure reading: asked, nothing started
        assert L.flower_voice("저 꽃 비슷한 거 하나 얻을 수 있으려나")
        assert said[-1] == fv.ASK["start"][1] and not [c for c in calls if c[0] == "/skills/flower"]
        assert L.followup_until > time.time()                      # "네" next needs no name
        assert L.flower_voice("네") and ("/skills/flower", {"method": "planned", "lang": "ko"}) in calls
        calls.clear()
        fv._ask_llm = lambda *a: ("put_back", 0.5)
        L.flower_voice("꽃 그거 저기 어떻게 좀")
        assert L.flower_voice("아니요") and said[-1] == fv.SAY["no"][1] and not [c for c in calls if c[0] != "/skills/state"]
        L.brain.history.clear()
        assert not L.flower_voice("오늘 날씨 어때요?")             # not about the flower: the talk goes on as before
        assert not [c for c in calls if c[0] != "/skills/state"]
        refused_check(L, said)
    finally:
        lumi._api, lumi.flower_running, fv._ask_llm = real


NOT_HOLDING = {"ok": False, "reason": "지금은 장미를 들고 있지 않습니다.", "reason_en": "I'm not holding the rose right now."}


def refused_check(L, said):
    """The API says no (ok false): Lumi says its reason (formal Korean, reason_en in English); no answer: "cannot"."""
    lumi.flower_running = lambda: True
    for answer, want in ((NOT_HOLDING, NOT_HOLDING["reason"]), (None, fv.SAY["cannot"][1]),
                         ({"ok": False}, fv.SAY["cannot"][1])):
        lumi._api = lambda path, body=None, timeout=3.0, a=answer: \
            {"skill": "flower", "status": "running", "flower": {"phase": "looking"}} if path == "/skills/state" else a
        for words in ("장미 테이블에 다시 내려놔", "떨어졌어 다시 집어 줘", "이제 놔 주세요"):
            said.clear()
            assert L.flower_voice(words) and said == [want], (words, answer, said)
    en = []
    L.lang, L.fetch_say = "en", lambda e, k: en.append(e)
    lumi._api = lambda path, body=None, timeout=3.0: \
        {"skill": "flower", "status": "running", "flower": {"phase": "looking"}} if path == "/skills/state" else NOT_HOLDING
    assert L.flower_voice("put the rose back") and en == [NOT_HOLDING["reason_en"]], en
    one_voice_check(L)
    decline_check(L)
    pause_check(L)
    again_check(L)
    for words in ("장미 나 하나만", "꽃 하나 얻을 수 있을까요", "장미 하나 가져가도 돼요?", "꽃 하나 쏴줘", "플라워 플리즈",
                  "루미야 장미 하나만요", "꽃 받아도 돼요?"):                  # review, 2026-12-11: layers 1-2, no model
        assert fv.read(words, ask=lambda *a: (_ for _ in ()).throw(AssertionError(words))).intent == "start", words
    for words in ("장미 받아도 좋겠다", "꽃 예쁘다", "장미 주지 마"):
        assert fv.read(words, llm=False).intent is None, words


def again_check(L):
    """The skill asked "다시 드릴까요?" (phase put_down: the guest put the rose down): "네" / "주세요" picks it again, no
    name needed; the same words at another phase do not, and a no does nothing."""
    calls, said = [], []
    L.lang, L.fetch_say = "ko", (lambda e, k: said.append(k))
    L.fetch_status, L.mission_running, L.reached_at, L.markers = (lambda: None), (lambda: False), 0.0, ["home"]
    L.brain.history.clear()
    lumi.flower_running = lambda: True
    for phase, words, want in (("put_down", "네", True), ("put_down", "주세요", True), ("put_down", "네, 다시 주세요", True),
                               ("put_down", "아니요", False), ("put_down", "괜찮아요", False), ("looking", "네", False)):
        lumi._api = lambda path, body=None, timeout=3.0, ph=phase: calls.append(path) or (
            {"skill": "flower", "status": "running", "flower": {"phase": ph}} if path == "/skills/state" else {"ok": True})
        calls.clear()
        said.clear()
        L.flower_voice(words)
        assert ("/skills/flower/repick" in calls) == want, (phase, words, calls)
        assert (said == [fv.SAY["repick"][1]]) == want, (phase, words, said)
        assert L.no_call_needed(words) == want, (phase, words)


def pause_check(L):
    """Pause words: a pause, Lumi asks to go on, and "네" or "계속" resumes. No pause from the API (or PAUSE_READY off): a
    full stop. 멈춰 / 그만 / 스톱 / stop / 정지 stay a full STOP."""
    calls, said = [], []
    L.lang, L.fetch_say, L.stop_all = "ko", (lambda e, k: said.append(k)), (lambda text="": calls.append("STOP"))
    L.brain.history.clear()
    answer = {"ok": True}
    lumi._api = lambda path, body=None, timeout=3.0: calls.append(path) or (
        {"skill": "flower", "status": "running", "flower": {"phase": "picking"}} if path == "/skills/state" else answer)
    lumi.flower_running = lambda: True
    assert fv.PAUSE_READY
    fv.PAUSE_READY = False
    try:
        for words in ("잠깐", "잠시만요", "잠깐만 기다려"):
            calls.clear()
            assert L.flower_voice(words) and calls == ["STOP"], (words, calls)   # no pause: STOP
    finally:
        fv.PAUSE_READY = True
    for words, then in (("잠깐", "네"), ("잠시만요", "계속"), ("잠깐만 기다려", "계속해 주세요")):
        calls.clear()
        said.clear()
        assert L.flower_voice(words) and "/skills/flower/pause" in calls and "STOP" not in calls, (words, calls)
        assert said == [fv.ASK["resume"][1]] and L.followup_until > time.time()
        assert L.flower_voice(then) and "/skills/flower/resume" in calls, (then, calls)
        assert said[-1] == fv.SAY["continue"][1]
    for words in ("멈춰", "그만", "스톱", "stop", "정지"):
        calls.clear()
        assert L.flower_voice(words) and calls == ["STOP"], words
    for answer in (None, {"ok": False, "paused": False}):                 # the API can't pause: a full stop
        calls.clear()
        assert L.flower_voice("잠깐만요") and "/skills/flower/pause" in calls and calls[-1] == "STOP", (answer, calls)


def decline_check(L):
    """The rose held out, a guest declines ("괜찮아요", "괜찮아요 감사합니다", "나중에 받을게요"): put back, not a thank-you
    release; with nothing held out the same words are no command."""
    calls = []
    for words in ("괜찮아요", "됐어요", "나중에 받을게요", "안 받을게요", "아니요, 괜찮습니다", "괜찮아요 감사합니다"):
        assert fv.read(words, running=True, phase="offering", llm=False).intent == "put_back", words
        assert fv.read(words, running=True, phase="looking", llm=False).intent in (None, "put_back"), words
        assert fv.read(words, llm=False).intent is None, words
        calls.clear()
        lumi._api = lambda path, body=None, timeout=3.0: calls.append(path) or (
            {"skill": "flower", "status": "running", "flower": {"phase": "waiting_thanks"}} if path == "/skills/state"
            else {"ok": True})
        assert L.flower_voice(words) and "/skills/flower/put_back" in calls and "/skills/flower/heard" not in calls, \
            (words, calls)
    for words in ("이제 됐어요 놔 주세요", "받았어요"):
        assert fv.read(words, running=True, phase="offering", llm=False).intent == "release", words
    # without the name: a decline is the answer to the offer while the rose is held out (offering / waiting_thanks),
    # like a thank-you; at any other phase, or with nothing running, it is a guest's words (ignored)
    L.fetch_status, L.mission_running, L.reached_at, L.markers = (lambda: None), (lambda: False), 0.0, ["home"]
    for phase, running, want in (("offering", True, True), ("waiting_thanks", True, True), ("looking", True, False),
                                 ("put_down", True, False), ("no_person", True, False), ("offering", False, False)):
        lumi.flower_running = lambda r=running: r
        lumi._api = lambda path, body=None, timeout=3.0, ph=phase: \
            {"skill": "flower", "status": "running", "flower": {"phase": ph}} if path == "/skills/state" else {"ok": True}
        for words in ("괜찮아요", "나중에 받을게요", "안 받을게요"):
            assert L.no_call_needed(words) == want, (phase, running, words)
    lumi.flower_running = lambda: True


def one_voice_check(L):
    """Done by the skill: one voice per action. Put back and release: the skill's own line only (Lumi silent); a
    voice repick the skill does in silence: Lumi's line. A stop while the rose runs: the skill's stop line only."""
    said = []
    L.lang, L.fetch_say = "ko", lambda e, k: said.append(k)
    for phase, words, want in (("offering", "장미 테이블에 다시 내려놔", []), ("offering", "이제 놔 주세요", []),
                               ("looking", "떨어졌어 다시 집어 줘", [fv.SAY["repick"][1]])):
        lumi._api = lambda path, body=None, timeout=3.0, ph=phase: \
            {"skill": "flower", "status": "running", "flower": {"phase": ph}} if path == "/skills/state" else {"ok": True}
        said.clear()
        assert L.flower_voice(words) and said == want, (words, said)
    import threading
    S = types.SimpleNamespace(chain_stop=threading.Event(), mission_left=lambda: None, markers=["home"], brain=None,
                              act=lambda *a: None, patrol=None, fetch_say=lambda e, k: said.append(k),
                              keep_listening=lambda: None)
    from tasks import fetch
    real_stop = fetch.stop
    fetch.stop = lambda *a, **k: None                       # nothing sent toward the robot
    try:
        for running, want in ((True, []), (False, ["네, 멈췄어요."])):
            lumi._flower_seen.update(at=time.time(), running=running)
            said.clear()
            lumi.Lumi.stop_all(S, "멈춰")
            assert said == want, (running, said)
    finally:
        fetch.stop = real_stop
        lumi._flower_seen.update(at=-1e9, running=False)


if __name__ == "__main__":
    main()

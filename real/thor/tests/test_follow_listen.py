"""Self-check of who Lumi listens to while following (only the followed person; anyone's stop word stops the base),
no robot, no audio: python tests/test_follow_listen.py"""
import threading
import time

import no_robot                                # noqa: F401  any connection to the robot fails the test
from assistant import lumi
from tasks import fetch, follow

done, heard = [], []
fetch.stop = lambda: None                      # the real one cancels the arm and the base, writes the live task file
fetch._waist_turn = lambda: 0.0                # the waist at the front (the real one asks the body API)
follow.running = lambda: run["on"]
follow.followed_angle = lambda: run["angle"]
follow.stop = lambda: done.append("follow stop")
lumi.doa.load_calib = lambda: {"fitted": True}
lumi.doa.estimate = lambda mics, cal, ref=None: (mics, 0.5, None)      # the fake mics carry the voice angle (head frame)
lumi.mouth.say = lambda text, **k: done.append(("say", text))
lumi.mouth.recent_speech = lambda s=30.0: ""
lumi.ears.understood = lambda *a: True
run = {"on": True, "angle": 20.0}


class U:                                       # one utterance from the head array
    def __init__(self, deg):
        self.mics, self.seconds, self.source, self.during_speech = deg, 1.2, "array", False


class Track:
    def __init__(self, tid, angle):
        self.id, self.angle, self.person, self.greeted = tid, angle, None, False


class Vision:                                  # someone at -60 deg besides the followed person
    def __init__(self):
        self.stranger = Track(31, -60.0)

    def only_person(self):
        return None

    def near_angle(self, a, max_diff=25.0):
        return self.stranger if abs(a + 60.0) <= max_diff else None

    def present(self, t):
        return True

    def seen(self, max_m=None):
        return [(self.stranger.angle, 1.0)]

    def head_person(self, angle, since):
        return None

    def to_greet(self):
        return None


def fresh(said, deg, yaw=10.0):
    L = lumi.Lumi.__new__(lumi.Lumi)
    L.markers, L.lang, L.current, L.mission_hold, L.asked_go_on = ["home"], "en", None, None, False
    L.pending_text, L.closing_pending, L.voice_until, L.vision = None, None, time.time() + 15, Vision()
    L.patrol, L.chain_stop, L.sorry_at = None, threading.Event(), 0.0
    L.warm_llm = lambda: None
    L.det_yaw = lambda: yaw
    L.turn_head = lambda *a, **k: done.append(("head", a))
    L.answer = lambda text: heard.append(text)
    L.fetch_say = lambda en, ko: done.append(("say", en))
    L.keep_listening = lambda: None
    L.act = lambda action, target: done.append(("act", action))
    lumi.ears.listen = lambda **k: (said, U(deg))
    done.clear()
    heard.clear()
    return L


# the followed person (at +20 deg, head yaw +10, voice +10 in the head frame) asks while walking: answered, following on
for q in ("What's the weather like today?", "How far am I from you?", "Can you see me?", "오늘 날씨 어때?"):
    L = fresh(q, 10.0)
    assert L.talk_turn() and heard == [q] and "follow stop" not in done, (q, heard, done)
    assert not any(d[0] == "head" for d in done if isinstance(d, tuple)), done
# a little off (the sound direction is not exact) is still them; far off is not
L = fresh("How far am I from you?", 35.0)                 # 25 deg off
assert L.talk_turn() and heard, heard
# a stranger at -60 deg asks / commands: not acted on, one short line, the head not turned, no new current
for i, q in enumerate(("What time is it?", "Lumi, come to me", "Follow me", "Hi Lumi")):
    L = fresh(q, -70.0)
    L.sorry_at = 0.0 if i == 0 else time.time()
    assert L.talk_turn() and heard == [] and "follow stop" not in done, (q, heard, done)
    assert L.current is None and not any(d[0] == "head" for d in done if isinstance(d, tuple)), done
    says = [d for d in done if isinstance(d, tuple) and d[0] == "say"]
    assert says == ([("say", "Sorry, I'm following someone right now.")] if i == 0 else []), (q, says)
L = fresh("지금 몇 시야?", -70.0)
assert L.talk_turn() and done == [("say", "지금은 다른 분을 따라가는 중이에요.")], done
# unsure (not calibrated, or the followed person not seen): only the followed person's words count, so dropped
lumi.doa.load_calib = lambda: {"fitted": False}
L = fresh("How far am I from you?", 10.0)
assert L.talk_turn() and heard == [], heard
lumi.doa.load_calib = lambda: {"fitted": True}
run["angle"] = None
L = fresh("How far am I from you?", 10.0)
assert L.talk_turn() and heard == [], heard
run["angle"] = 20.0
# the followed person says stop: it goes to answer(), whose follow_stop ends following
L = fresh("stop", 10.0)
assert L.talk_turn() and heard == ["stop"], heard
assert L.follow_stop("stop") and "follow stop" in done, done
# a stranger says stop: the base stops (safety), following ends
for word in ("stop", "Stop it!", "멈춰", "wait"):
    L = fresh(word, -70.0)
    assert L.talk_turn() and "follow stop" in done and ("act", "stop") in done and heard == [], (word, done)
# the clip mic (no direction): the followed person's when "follow me" came through it, else unsure (dropped)
for by_clip in (True, False):
    L = fresh("How far am I from you?", -70.0)
    L.follow_by_clip = by_clip
    lumi.ears.listen = lambda **k: ("How far am I from you?", type("Clip", (), {"source": "clip", "mics": None,
                                                                              "seconds": 1.2, "during_speech": False})())
    assert L.talk_turn() and heard == (["How far am I from you?"] if by_clip else []), (by_clip, heard)
# not following: anyone who calls Lumi by name is heard and looked at (without the name: ignored, owner 2026-12-11)
run["on"] = False
L = fresh("Lumi, what time is it?", -70.0)
assert L.talk_turn() and heard == ["what time is it?"] and L.current is L.vision.stranger, (heard, L.current)
# "look at me" / "이쪽 봐": the cameras first: the person seen (-60), whatever the voice says
lumi.head.turn = lambda yaw, pitch=None, **k: done.append(("head turn", round(yaw)))
lumi.LOOK_ME_SETTLE_S = 0.0


def looked(L, want):
    end = time.time() + 2.0                               # act() turns the head in a thread
    while [d for d in done if d[0] == "head turn"] != want and time.time() < end:
        time.sleep(0.01)
    return [d for d in done if d[0] == "head turn"] == want


for deg, want in ((40.0, [-60]), (-70.0, [-60])):
    L = fresh("루미야, 이쪽 봐 줘", deg)
    L.answer = lambda text: lumi.Lumi.act(L, "look", "me")
    L.base_off, L.mission_running = (lambda *a, **k: False), (lambda: False)
    assert L.talk_turn() and looked(L, [("head turn", w) for w in want]), (deg, done)
lumi.doa.load_calib = lambda: {"fitted": False}           # no sound direction: the person seen
L = fresh("Lumi, look at me", 10.0)
L.answer = lambda text: lumi.Lumi.act(L, "look", "me")
L.base_off, L.mission_running = (lambda *a, **k: False), (lambda: False)
assert L.talk_turn() and looked(L, [("head turn", -60)]), done
lumi.doa.load_calib = lambda: {"fitted": True}
print("follow listen ok")

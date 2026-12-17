"""The door greeting's invite window (GET /greet/invite: until, bearing_deg): words without the name are taken until
`until`, from within INVITE_DEG of the bearing when the voice's direction is known; Lumi's formal invitations
("말씀해 주십시오.") open the follow-up. Fake API; nothing reaches the robot: python tests/test_greet_invite.py"""
import time
import types

import no_robot                                     # noqa: F401
from assistant import lumi, wake_gate

real = lumi._api
L = lumi.Lumi.__new__(lumi.Lumi)
L.followup_until = 0.0
now = time.time()
u = types.SimpleNamespace(t_start=now)
try:
    for invite, voice, want in (
            (None, None, "ignore"),                                         # no invite: a guest's words
            ({"until": now + 5, "bearing_deg": 30.0}, None, "followup"),     # direction not known: taken
            ({"until": now + 5, "bearing_deg": 30.0}, 50.0, "followup"),     # 20 deg off: the invited person
            ({"until": now + 5, "bearing_deg": 30.0}, -40.0, "ignore"),      # 70 deg off: someone else
            ({"until": now - 1, "bearing_deg": 30.0}, 30.0, "ignore"),       # the window is over
            ({"until": now + 5, "bearing_deg": None}, 120.0, "followup")):  # no bearing: anyone
        lumi._api = lambda path, body=None, timeout=3.0, i=invite: i if path == "/greet/invite" else None
        L.voice_bearing = lambda u, v=voice: v
        assert L.to_me("화장실 어디예요?", u).kind == want, (invite, voice)
    # taken: the greeting's line goes into the talk once, as Lumi's own words (owner, 2026-12-15)
    L.brain = types.SimpleNamespace(history=[])
    line = "손님, 안녕하십니까. 저는 쿳션의 안내 로봇 루미입니다. 도와드릴 일이 있으십니까?"
    lumi._api = lambda path, body=None, timeout=3.0: {"until": now + 5, "bearing_deg": None, "line": line}
    assert L.to_me("화장실 어디예요?", u).kind == "followup" and L.to_me("네.", u).kind == "followup"
    assert L.brain.history == [(lumi.GREETED, "ACTION: none -\n" + line)], L.brain.history
    assert L.invite_open()
    lumi._api = lambda path, body=None, timeout=3.0: {"until": 0.0, "bearing_deg": None, "line": ""}
    assert not L.invite_open()
    # Lumi's own line heard back (live, 2026-12-17): begun before the line ended + its tail, or the words of its line
    L.brain = types.SimpleNamespace(history=[])
    lumi._api = lambda path, body=None, timeout=3.0: {"until": now + 5, "bearing_deg": None, "line": line,
                                                       "from": now + 1}
    assert L.to_me("화장실 어디예요?", u).kind == "ignore" and not L.invite_open()   # still playing
    assert L.to_me("화장실 어디예요?", types.SimpleNamespace(t_start=now + 2)).kind == "followup"
    for own in ("안내 로봇 루미입니다. 도와드릴 일이 있으십니까?", "쿳션의 안내 로봇 루미입니다", "도와드릴 일이 있으십니까"):
        assert L.to_me(own, types.SimpleNamespace(t_start=now + 2)).kind == "ignore", own
    for answer in ("네, 회의실이 어디에 있는지 알려 주세요.", "화장실 어디예요?", "네."):
        assert not lumi.heard_own_line(answer, line), answer
    assert lumi.heard_own_line("안내 로봇 루미입니다. 도움이 필요하시면 말씀해 주십시오.",
                               "반갑습니다, 손님. 쿳션 입주식에 오신 것을 환영합니다. 저는 이곳의 안내 로봇 루미입니다. "
                               "도움이 필요하시면 말씀해 주십시오.")   # the live case, 13:39:13
    lumi._api = lambda *a, **k: (_ for _ in ()).throw(AssertionError("asked the API for a call by name"))
    assert L.to_me("루미야, 화장실 어디예요?", u).kind == "wake"
finally:
    lumi._api = real
for said in ("무엇을 도와드릴까요? 말씀해 주십시오.", "필요하시면 저를 불러 주십시오.", "궁금하신 점을 말씀해 주십시오"):
    assert wake_gate.asks(said), said
assert not wake_gate.asks("쿳션은 2022년에 설립되었습니다.")
print("greet invite ok")

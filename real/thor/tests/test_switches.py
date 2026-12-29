"""Self-check of the dashboard switches and the arm's state: with Greeter only Lumi works in place (head, lift, arm,
gripper, wave) and refuses the base and the waist with one line; Patrol on allows them; "stop" works either way; an
arm action with the arm switched off asks to enable it, nothing else asks. Fake state, no robot:
python tests/test_switches.py"""
import types

import no_robot                                     # noqa: F401  any connection to the robot fails the test
from assistant import lumi
from tasks import fetch, follow

M = ["home", "p3", "p8"]
moved, said = [], []


def forbid(*a, **k):
    raise AssertionError("a test reached the robot")


for mod in (lumi.agv, lumi.head, lumi.arm, lumi.gripper, lumi.motion, lumi.skills):   # nothing may reach the robot
    for name in dir(mod):
        if not name.startswith("_") and callable(getattr(mod, name)) and not isinstance(getattr(mod, name), type):
            setattr(mod, name, forbid)
lumi.wave_mod.wave = forbid
lumi.log = fetch.log = lambda *a: None
lumi.mouth = types.SimpleNamespace(say=lambda text, **k: said.append(text))
arm_state = {"power": 1, "enable": 1}
lumi.arm.cmd = lambda name, **a: dict(arm_state) if name == "get_robot_state" else forbid()

L = lumi.Lumi.__new__(lumi.Lumi)
L._yaw, L._yaw_time = 0.0, float("inf")                 # the head at the front (det_yaw reads no body)
L.lang, L.markers, L.current, L.patrol, L.vision, L.voice_angle = "en", M, None, None, None, 0.0
L.turn_head = lambda *a, **k: moved.append("head")
L.brain = types.SimpleNamespace(history=[])
L.keep_listening = lambda: None
L.mission_running = lambda: False
L.fetch_status = lambda: None
L.skill_busy = lambda: False
FAKED = ("start_trip", "move_by", "come_to", "follow_me", "fetch_request", "object_task", "arm_pose", "lift", "look",
         "come_back", "receive_from_hand")
for name in FAKED:
    setattr(L, name, lambda *a, _n=name, **k: moved.append(_n) or _n not in ("look", "lift"))   # look / lift: a LIMIT_SAY key
L.wave = lambda *a, **k: None                          # quick_command starts it in a thread

BASE = {"go to p3": "go_to", "p3로 가": "go_to", "follow me": "follow", "따라와": "follow", "come here": "come",
        "이리 와": "come", "move forward 1 meter": "move", "1미터 앞으로 가": "move", "turn left": "turn",
        "come back": "come_back"}
IN_PLACE = {"look left": "look", "고개 들어": "look", "look behind you": "look", "lift up": "lift", "키 좀 낮춰": "lift",
            "pick up the cup": "pick", "open your hand": "arm", "reach out your hand": "arm", "wave": "wave",
            "bring me the cup": "fetch"}
for text, action in {**BASE, **IN_PLACE}.items():
    got = lumi.brain_mod.intent(text, M)
    assert got and got[0] == action, (text, got)
DOES = {"go_to": "start_trip", "follow": "follow_me", "come": "come_to", "move": "move_by", "turn": "move_by",
        "arm": "arm_pose", "pick": "object_task", "fetch": "fetch_request", "come_back": "come_back",
        "look": "look", "lift": "lift"}

# ---------- Greeter only: the base refused aloud (no "Okay" first), everything in place done ----------
L.modes = types.SimpleNamespace(greeter=True, patrol=False, wave=True)
for text in BASE:
    moved.clear()
    said.clear()
    assert L.quick_command(text) and moved == [] and said == [lumi.BASE_OFF_SAY[0]], (text, moved, said)
L.lang = "ko"
said.clear()
assert L.quick_command("p3로 가") and said == [lumi.BASE_OFF_SAY[1]]
L.lang = "en"
for text, action in IN_PLACE.items():
    moved.clear()
    said.clear()
    L.quick_command(text)
    assert lumi.BASE_OFF_SAY[0] not in said, (text, said)
    assert action == "wave" or moved == [DOES[action]], (text, moved)
for action, target in (("go_to", "p3"), ("follow", ""), ("move", "forward 1"), ("turn", "left 90"), ("come", "")):
    moved.clear()
    L.act(action, target)                              # the LLM's action: answer() has said the line
    assert moved == [] and L.base_off(action, target, say=False), action
for action, target in (("look", "left"), ("lift", "up"), ("arm", "reach")):
    moved.clear()
    L.act(action, target)
    assert moved == [DOES[action]], (action, moved)
said.clear()
assert L.mission_request("go to p3, wait 10 seconds and come back") and said == [lumi.BASE_OFF_SAY[0]]
said.clear()
L.heard = "그럼 가 보세요"
L.go_offered("p3")
assert said == [lumi.BASE_OFF_SAY[0]]

# a fetch from or to a place drives: refused; one here runs in place (fetch.stay_put)
started = []
real_start = fetch.start
fetch.start = lambda task, say=None: started.append((task, fetch.stay_put))
lumi.agv.pose = lambda: (1.0, 2.0, 0.0)
said.clear()
L.fetch_start({"object": "cup", "source": {"marker": "p3"}, "dest": "here", "finish": "hold"})
assert started == [] and said == [lumi.BASE_OFF_SAY[0]]
L.fetch_start({"object": "cup", "source": "here", "dest": "here", "finish": "hold"})
assert started and started[-1][1] is True                # in place: head and lift only

# fetch.stay_put: no base, no waist; the search is the head and the lift
fetch.stay_put = True
fetch.head.status = lambda: [50.0, 30.0, 0.0, 0.0]       # the waist turned 30 deg (jogged before)
fetch._waist_turn = lambda: 30.0
fetch.head.moveto = forbid
fetch.agv.turn_by = fetch.agv.go_point = fetch.agv.go = fetch.agv.request = forbid
assert fetch._waist_to(0.0) is False and fetch._turn(90.0) is False
for fn, args in ((fetch._waist_front, ()), (fetch._straight, (0.5,)), (fetch._approach, ({"x": 0, "y": 900}, 0.0, set())),
                 (fetch._drive_to, ({"marker": "p3"}, None))):
    try:
        fn(*args)
        raise AssertionError(f"{fn.__name__} moved with Patrol off")
    except fetch.FetchError as e:
        assert e.args == fetch.NEED_PATROL, (fn.__name__, e.args)
fetch.stay_put = False
fetch.start = real_start

# ---------- the arm switched off: arm actions ask to enable it, the rest runs ----------
arm_state.update(enable=0)
for text in ("pick up the cup", "reach out your hand", "wave", "bring me the cup"):
    moved.clear()
    said.clear()
    assert L.quick_command(text) and moved == [] and said == [lumi.ARM_OFF_SAY[0]], (text, moved, said)
for text in ("look left", "lift up", "open your hand"):        # the gripper alone does not ask
    moved.clear()
    said.clear()
    L.quick_command(text)
    assert lumi.ARM_OFF_SAY[0] not in said and moved, (text, said)
said.clear()
L.lang = "ko"
lumi.Lumi.receive_from_hand(L, "cup")
assert said == [lumi.ARM_OFF_SAY[1]]
L.lang = "en"
assert lumi.wave_mod.OFF == fetch.arm_route.OFF == lumi.ARM_OFF_SAY

# follow: an enabled arm never refuses; a disabled one follows where it is; powered off (joints 0) asks
follow.fetch._charging = lambda: False
at_look = [True]
follow.fetch._at_pose = lambda name: at_look[0]
follow.fetch._look = lambda: "look"
follow.motion._ready = lambda: None if arm_state["enable"] else (_ for _ in ()).throw(follow.motion.MotionError("off"))
arm_state.update(enable=1)
assert follow.ready() is None
at_look[0] = False
assert follow.ready() is None                            # enabled: it may go to look
arm_state.update(enable=0)
real_joints, follow.fetch.skills._joints = follow.fetch.skills._joints, lambda: [5.0] * 6
assert follow.ready() is None                            # off and not at look: follows, the arm stays
follow.fetch.skills._joints = lambda: [0.0] * 6
assert follow.ready() == follow.fetch.ARM_UNSEEN         # powered off: where the arm is is not known
follow.fetch.skills._joints = real_joints
at_look[0] = True
assert follow.ready() is None                            # off but already at look: follows

# ---------- stop works either way ----------
stopped = []
real_follow_stop, real_fetch_stop = follow.stop, fetch.stop
follow.stop = lambda: stopped.append("follow")
fetch.stop = lambda: stopped.append("fetch")
lumi.agv.cancel = lambda: stopped.append("base")
lumi.skills.cancel = lambda: stopped.append("skill")
lumi.motion.stop = lambda: stopped.append("arm")
said.clear()
L.stop_all()
assert stopped == ["fetch", "follow", "base", "skill", "arm"] and said == ["Okay, I stopped."], (stopped, said)
assert lumi.stop_order("stop", M) and lumi.stop_order("멈춰", M)

# ---------- Patrol on: the base moves too ----------
arm_state.update(enable=1)
L.modes.patrol = True
for text, action in {**BASE, **IN_PLACE}.items():
    moved.clear()
    said.clear()
    L.quick_command(text)
    assert lumi.BASE_OFF_SAY[0] not in said, (text, said)
    assert action == "wave" or moved == [DOES[action]], (text, moved)
moved.clear()
L.act("go_to", "p3")
assert moved == ["start_trip"]
follow.stop, fetch.stop = real_follow_stop, real_fetch_stop

# ---------- "reach out to me": at once the way the waist faces, wherever the person is (owner, 2026-11-04) ----------
reached, looked = [], []
real_reach, real_bearing = fetch.reach, fetch.give_bearing
fetch.reach = lambda angle=0.0, say=None, look=None: reached.append(angle) or looked.append(look)
fetch.give_bearing = lambda: 0.0
L.fetch_finish = lambda how, **k: moved.append(how)
L.skill_thread, L.voice_trusted = None, False
person = types.SimpleNamespace(angle=35.0, distance=1.0, id=8)
L.vision = types.SimpleNamespace(present=lambda t: True, near_angle=lambda a, d=25: None, only_person=lambda: person,
                                  visible=lambda t: True, only_seen=lambda: person)
L.turn_head = lambda yaw=None, pitch=None, force=False: moved.append(("head", yaw))
came = []
L.come_to = lambda t: came.append(t.id)
for patrol, angle, dist in ((False, 35.0, 1.0), (True, -40.0, 1.0), (True, 0.0, 25.9), (False, 0.0, 3.0)):
    L.modes.patrol, person.angle, person.distance = patrol, angle, dist   # (25.9 m: a crowd, 2026-11-04)
    reached.clear(), said.clear(), moved.clear(), came.clear()
    assert L.reach_out(False) and reached == [0.0] and not moved and not came and not said, (patrol, angle, reached, moved, said)
L.vision = None                                          # nobody seen at all: the same
reached.clear()
assert L.reach_out(False) and reached == [0.0]
L.modes.patrol, person.distance, person.angle = True, 1.0, 35.0
L.vision = types.SimpleNamespace(present=lambda t: True, near_angle=lambda a, d=25: None, only_person=lambda: person,
                                  visible=lambda t: True, only_seen=lambda: person)
moved.clear(), reached.clear(), said.clear()
L.fetch_status = lambda: "holding"
real_check, fetch.check_hand = fetch.check_hand, lambda: True     # the hand checked: something is in it
assert lumi.Lumi.arm_pose(L, "reach") is None and moved == ["give"] and not reached   # holding: hand it over
assert lumi.Lumi.arm_pose(L, "open") is None and said == [lumi.brain_mod.REFUSE_OPEN[0]]   # never dropped
fetch.check_hand = lambda: False                         # a stale "holding", the hand empty: it opens
real_open, lumi.gripper.open_ = lumi.gripper.open_, lambda: moved.append("open") or {}
said.clear(), moved.clear()
assert lumi.Lumi.arm_pose(L, "open") and moved == ["open"] and not said, (moved, said)
lumi.gripper.open_, fetch.check_hand = real_open, real_check
L.fetch_status = lambda: None
fetch.reach, fetch.give_bearing = real_reach, real_bearing

# ---------- the waist back to the front (waist_home): in place, Greeter only too; never with the arm out or a task ----
real = {n: getattr(fetch, n) for n in ("_waist_turn", "state", "_at_pose", "_waist_to")}
real_rest, lumi.arm_route.rest_pose = lumi.arm_route.rest_pose, lambda holding=False: "look" if holding else "rest"
calls = []
fetch._waist_to = lambda rel, in_place=False: calls.append((rel, in_place)) or True
fetch.state = lambda: {"status": "idle"}
fetch._at_pose = lambda name: True
fetch._waist_turn = lambda: 0.4                          # at the front already: nothing moves
assert lumi.waist_home("test") and calls == []
fetch._waist_turn = lambda: 35.0                         # turned for a person
fetch.state = lambda: {"status": "running"}              # a task turns the waist itself
assert lumi.waist_home("test") is False and calls == []
fetch.state = lambda: {"status": "done"}
fetch._at_pose = lambda name: False                      # the hand held out (a reach): it stays turned
assert lumi.waist_home("test") is False and calls == []
fetch._at_pose = lambda name: True
assert lumi.waist_home("test") and calls == [(0.0, True)]   # in place: also with Patrol off (stay_put)
calls.clear()
fetch._at_pose = lambda name: name == "look"             # in look on the charger (not rest): it turns too
assert lumi.waist_home("test") and calls == [(0.0, True)], calls
fetch._waist_to = lambda rel, in_place=False: False      # the arm's sweep is not clear
assert lumi.waist_home("test") is False
# a drive or turn (fold), the wave greeting off: the empty arm goes to look first wherever it is (fetch.drive_arm),
# also with the waist at the front already
went = []
real_plan, real_move, real_lower = lumi.arm_route.plan, lumi.arm_route.move, lumi.wave_greet.lower
lumi.arm_route.plan, lumi.wave_greet.lower = (lambda target, holding=False: [target]), (lambda **k: None)
lumi.arm_route.move = lambda seq, speed=None, holding=False: went.append(seq[-1])
fetch._waist_turn, fetch._at_pose, fetch.state = (lambda: 0.4), (lambda name: name == "rest"), (lambda: {"status": "idle"})
assert lumi.waist_home("drive", fold=True) and went == ["look"], went
went.clear()
fetch.state = lambda: {"status": "idle", "holding": True}   # a cup: look (drive_ready), never rest
real_ready, fetch.drive_ready = fetch.drive_ready, lambda: went.append("drive_ready")
assert lumi.waist_home("drive", fold=True) and went == ["drive_ready"], went
fetch.drive_ready = real_ready
lumi.arm_route.plan, lumi.arm_route.move, lumi.wave_greet.lower = real_plan, real_move, real_lower
for n, f in real.items():
    setattr(fetch, n, f)
lumi.arm_route.rest_pose = real_rest

# ---------- every drive and base turn starts with the waist at the front ----------
order = []
real_home = lumi.waist_home
lumi.waist_home = lambda why, fold=False: order.append("waist") or True
lumi.agv.status = lambda: {"move_status": "idle", "power_percent": 90}
lumi.agv.go = lambda m: order.append(("go", m)) or (True, "OK")
lumi.agv.go_point = lambda x, y, th: order.append(("go", (x, y, th))) or (True, "OK")
lumi.agv.turn_by = lambda a: order.append(("turn", round(lumi.math.degrees(a)))) or (True, "OK")
P = lumi.Patrol(["p3"], once=True)
P.tick(force=True)
assert order == ["waist", ("go", "p3")] and P.moving, order
lumi.agv.status = lambda: {"move_status": "idle", "power_percent": 2}    # low battery: home, the waist first
order.clear()
P = lumi.Patrol(["p3"])
P.tick(force=True)
assert order == ["waist", ("go", "home")] and P.mode == "going_home", order
# with Wave on every drive (a loop or a plain trip) stops for someone new passing (owner, 2026-11-16); a dock leg not
lumi.agv.status = lambda: {"move_status": "running", "power_percent": 90}
real_on, real_due, real_waver = lumi.wave_greet_on, lumi.wave_greet.passer_due, lumi.wave_greet._waver
real_only, lumi.wave_only = lumi.wave_only, (lambda: True)   # Wave alone: stops for people passing
lumi.wave_greet_on, lumi.wave_greet.passer_due, lumi.wave_greet._waver = (lambda: True), (lambda: True), \
    (lambda: False)
for route, passers, stops in ((["p1", "p2"], True, True), (["p3"], False, True), ([(1.0, 2.0, 0.0)], False, True),
                              (["home"], False, False)):
    P = lumi.Patrol(route, passers=passers)
    P.dock_leg = route == ["home"]
    P.moving, P.hand_up, P.passer_wave = True, True, (lambda: None)
    P.pause = lambda: order.append("pause")
    order.clear()
    P.tick(force=True)
    assert (order == ["pause"]) == stops, (route, order)
lumi.wave_greet_on, lumi.wave_greet.passer_due, lumi.wave_greet._waver = real_on, real_due, real_waver
lumi.wave_only = real_only
lumi.agv.status = lambda: {"move_status": "idle", "power_percent": 90}
L.modes.patrol = True
real_turned, lumi.waist_turned = lumi.waist_turned, lambda: 30.0   # turned 30 left for someone
order.clear()
L.look_toward(150.0)                                     # a voice behind: the base turns to it from the base's front
assert order == ["waist", ("turn", 180)], order
lumi.waist_home = lambda why, fold=False: order.append("waist") or False   # it can't come back: no drive, no turn, said why
order.clear()
P = lumi.Patrol(["p3"], once=True)
P.tick(force=True)
assert order == ["waist"] and P.stuck == "p3" and P.stuck_why == lumi.WAIST_BACK_SAY and P.mode == "done"
order.clear()
L.look_toward(150.0)
assert order == ["waist"], order
lumi.waist_home, lumi.waist_turned = real_home, real_turned
for name in ("status", "go", "go_point", "turn_by"):
    setattr(lumi.agv, name, forbid)
# a modes file from before "Come when called" was dropped still loads; its "drive" key is ignored
import json, tempfile, os
with tempfile.TemporaryDirectory() as tmp:
    lumi.MODES_FILE = os.path.join(tmp, "lumi_modes.json")
    json.dump({"greeter": True, "patrol": True, "wave": False, "drive": False}, open(lumi.MODES_FILE, "w"))
    m = lumi.Modes(types.SimpleNamespace(patrol=None, no_arm=False))
    assert (m.greeter, m.patrol, m.wave) == (True, True, False) and not hasattr(m, "drive"), vars(m)

# ---------- on the charger with nothing to do: the arm slowly from rest or look up to wave_start (owner, 2026-11-16:
# at home the hand rests up, with or without Welcome), the waist to its rest toward the door (home_waist, with or
# without Welcome, owner 2026-12-17); off
# it, with a drive running, a task, a cup or the hand out: nothing moves ----------
turned, arm_at = [], {"now": "rest"}
real_waist_to, real_at_pose, real_state = fetch._waist_to, fetch._at_pose, fetch.state
real_plan, real_move, real_rest = lumi.arm_route.plan, lumi.arm_route.move, lumi.arm_route.rest_pose
real_where, lumi.arm_route.where = lumi.arm_route.where, (lambda now=None: arm_at["now"])
fetch._waist_to = lambda rel, in_place=False, look=None, vel=None, **k: turned.append(("waist", rel)) or True
real_waist_now, real_head_turn = lumi.wave_greet.waist_now, lumi.head.turn
lumi.wave_greet.waist_now = lambda: lumi.home_waist()   # never the body API
lumi.head.turn = lambda *a, **k: None
fetch._at_pose = lambda name: name == arm_at["now"]
lumi.arm_route.rest_pose = lambda holding=False: "rest"
lumi.arm_route.plan = lambda target, holding=False: [target]
lumi.arm_route.move = lambda seq, speed=None, holding=False: turned.append(("arm", seq[-1], speed)) or arm_at.update(now=seq[-1])
fetch.state = lambda: {"status": "idle"}
real_greet_on = lumi.wave_greet._on
for greet_on in (True, False):       # the hand goes up at home only with the wave greeting on; off, the arm stays and
    lumi.wave_greet._on = lambda greet_on=greet_on: greet_on                 # only the waist turns (owner, 2026-11-19)
    for st, at, want in (({"charge_state": True, "move_status": "succeeded"}, "rest",
                          [("arm", "wave_start", lumi.HOME_ARM_SPEED), ("waist", lumi.home_waist())]),
                         ({"charge_state": True, "move_status": "idle"}, "look",
                          [("arm", "wave_start", lumi.HOME_ARM_SPEED), ("waist", lumi.home_waist())]),
                         ({"charge_state": True, "move_status": "running"}, "rest", []),      # leaving the charger
                         ({"charge_state": False, "move_status": "idle"}, "rest", []),       # not at home
                         ({"charge_state": True, "move_status": "idle"}, "give", [])):       # the hand held out
        want = want if greet_on else [w for w in want if w[0] == "waist"]
        lumi.agv.status, arm_at["now"], turned[:] = (lambda st=st: st), at, []
        assert lumi.waist_home_rest("test") == bool(want) and turned == want, (greet_on, st, at, turned)
lumi.wave_greet._on = real_greet_on
lumi.agv.status = lambda: {"charge_state": True, "move_status": "idle"}
for task in ({"status": "running"}, {"status": "idle", "holding": True}):   # a task, a cup in the hand
    fetch.state, arm_at["now"], turned[:] = (lambda t=task: t), "rest", []
    assert not lumi.waist_home_rest("test") and turned == [], task
fetch._waist_to, fetch._at_pose, fetch.state = real_waist_to, real_at_pose, real_state
lumi.wave_greet.waist_now, lumi.head.turn = real_waist_now, real_head_turn
lumi.arm_route.plan, lumi.arm_route.move, lumi.arm_route.rest_pose = real_plan, real_move, real_rest
lumi.arm_route.where = real_where

# ---------- on the charger the body stays turned to its rest: someone speaking or calling turns the head only ------
moves = []
real_on, real_turned, real_home2 = lumi.on_charger, lumi.waist_turned, lumi.waist_home
lumi.on_charger, lumi.waist_turned = (lambda: True), (lambda: 86.0)
lumi.waist_home = lambda why, fold=False: moves.append(("waist", why)) or True
L.turn_head = lambda yaw=None, pitch=None, force=False: moves.append(("head", yaw))
lumi.Lumi.face(L, types.SimpleNamespace(angle=-30.0))
lumi.Lumi.look_toward(L, 170.0)                          # a voice behind: no base turn, the head as far as it goes
assert moves == [("head", lumi.HEAD_SIGN * -30.0), ("head", lumi.HEAD_SIGN * lumi.head.YAW_LIMIT)], moves
lumi.on_charger, lumi.waist_turned, lumi.waist_home = real_on, real_turned, real_home2

# ---------- on the charger, nobody talking: the head on the nearest passer-by, left and right, not too often ----------
moves = []
real_on, real_busy = lumi.on_charger, lumi.wave_greet.busy
lumi.on_charger, lumi.wave_greet.busy = (lambda: True), (lambda: False)
L.turn_head = lambda yaw=None, pitch=None, force=False: moves.append(yaw)
L.look_held, L.det_yaw = (lambda: False), (lambda: 0.0)
L.vision = types.SimpleNamespace(seen=lambda m: [(40.0, 3.5), (-25.0, 1.8)])
L.passer_at = 0.0
L.watch_passers()
assert moves == [lumi.HEAD_SIGN * -25.0], moves          # the nearest one
L.watch_passers()
assert len(moves) == 1                                   # not again within PASSER_EVERY_S
L.passer_at, L.det_yaw = 0.0, (lambda: lumi.HEAD_SIGN * -25.0)
L.watch_passers()
assert len(moves) == 1                                   # looking at them already
L.passer_at, lumi.on_charger = 0.0, (lambda: False)
L.watch_passers()
assert len(moves) == 1                                   # off the charger: never
lumi.on_charger, lumi.wave_greet.busy = real_on, real_busy

# ---------- "look left" turns the head there at once: no turn to the speaker first (one body move at a time) ----------
moves = []
L.vision, L.markers, L.current = types.SimpleNamespace(only_person=lambda: None, present=lambda t: False), ["p1"], None
L._who_spoke = lambda u, text: moves.append("who")
L.turn_head = lambda yaw=None, pitch=None, force=False: moves.append(yaw)
for text in ("Lumi, look at the right side.", "Look at the left side.", "왼쪽 봐", "look up"):
    lumi.Lumi.who_spoke(L, object(), text)
assert moves == [], moves
lumi.Lumi.who_spoke(L, object(), "look at me")           # "look at me" needs the voice: as before
assert moves == ["who"], moves

print(f"switches ok: {len(BASE)} base phrases refused with Greeter only, {len(IN_PLACE)} in place done; "
      "arm off asks; Patrol allows all; stop always")

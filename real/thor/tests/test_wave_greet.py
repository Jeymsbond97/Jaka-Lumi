"""Self-check of the wave greeting (tasks/wave_greet.py) with a fake arm, head, waist and speech, no robot, and of the
waving detector (vision/waving.py) on the recordings of vision/wave_record.py when they are here (tests/data/waves,
local only: people in the pictures): python tests/test_wave_greet.py"""
import json
import math
import re
from pathlib import Path
import time

import no_robot                                     # noqa: F401  any connection to the robot fails the test
import tempfile
from manipulation import arm_route, wave
from robot import head, motion
from tasks import fetch, wave_greet as g
# these checks were written in the old office (2026-12-17): its door, whatever door tasks/wave_greet.py holds now
g.DOOR, g.DOOR_AIM, g.DOOR_REST_DEG = ((3.10, 1.72), (2.80, -0.18)), (2.61, 0.94), -60.8
g.DOOR_PITCH_DEG, g.WAIST_LEFT_DEG = None, 120.0
from tasks import greetings

greetings.EVENT_FORCE = False   # the everyday banks (the 입주식 event: tests/test_event.py)
from vision import waving

g.KEEP_ALIVE = True                                 # keep alive is checked as built; off is checked where it is due

done = []                                           # what the robot did, in order
arm = {"at": "look"}
waver = {"w": None}                                 # (bearing, distance, look, face) of the person waving now
A, B = [1.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 1.0]   # clothes signatures (vision/reid.py) of two people


def is_intro(line):
    """`line` is an introduction (wave_lines.intro_line): an INTRO line, with "안녕하세요." / "Hello." put first
    when it has none (c6ef6c9)."""
    lines = sum(g.wave_lines.INTRO, ())
    return line in lines or any(line == f"{h} {l}" for h in ("안녕하세요.", "Hello.") for l in lines)


def W(bearing, look=A):
    return (bearing, 2.0, look, None)
plan_error = {"e": None}
POSES = {"look": [0.0] * 6, "wave_out": [1.0] * 6, "wave_start": [2.0] * 6, "wave": [3.0] * 6}


def plan():
    if plan_error["e"]:
        raise plan_error["e"]
    return ([("wave_out", POSES["wave_out"]), ("wave_start", POSES["wave_start"])] if arm["at"] == "look" else [],
            [])


def move_path(moves, wait=True, queued=False):
    if moves[-1][0] == POSES["wave_start"] and len(moves) == 2 and queued:
        done.append("swing")
    else:
        done.append(f"up {moves[-1][1]}")
        arm["at"] = "wave_start"


def route_move(seq, speed=None, holding=False):
    done.append(f"down {speed}")
    arm["at"] = "look"


wave.plan = plan
motion.poses = lambda: dict(POSES)
motion.move_path = move_path
arm_route.where = lambda now=None: arm["at"]
arm_route.plan = lambda target, holding=False, leaf=False, now=None: [("wave_out", None), ("look", None)]
arm_route.move = route_move
head.status = lambda: [0.0, 0.0, 0.0, 10.0]
head.moveto = lambda pos, **k: done.append(f"head {pos[2]:+.0f}" + (" rest" if pos[3] == head.HEAD_REST_PITCH else "")
                                           + (" timeout" if k.get("timeout") != g.HEAD_TIMEOUT_S else ""))
fetch._waist_turn = lambda: 0.0
fetch._waist_to = lambda rel, in_place=False, look=None, **k: done.append(f"waist {rel:+.0f} look {look}") or True
g._head_yaw = lambda: 0.0
g._too_close = lambda: False
g._waver = lambda: waver["w"]
said = []
real_say, g._say = g._say, (lambda lines, lang, always=False, bearing=None: said.append(lines[0][lang]))
switch = {"on": True, "free": True}
g._on, g._free = (lambda: switch["on"]), (lambda: switch["free"])
g._off = lambda: switch.update(on=False)
g._bg = lambda fn, *args: fn(*args)                # the background parts run at once here
queue = {"n": 0}                                    # moves the fake controller has queued
g.arm.cmd = lambda name, **k: {"queue": queue["n"]} if name == "get_motion_state" else {}
motion._wait = lambda *a, **k: done.append("settle")
_tmp = Path(tempfile.mkdtemp())                     # never the robot's own arm stop and switches (/dev/shm)
g.ARM_STOP_PATH, g.MODES_PATH = _tmp / "arm_stop", _tmp / "modes.json"
g.INVITE_PATH = _tmp / "invite.json"
g._roam_ok = lambda now: False                      # the gentle word to someone looking around: tests/test_roam.py


def run(t0, t1, dt=0.5):
    t = t0
    while t <= t1:
        g._tick(t)
        t += dt


def fresh():
    done.clear()
    said.clear()
    g._door_events.clear()
    g._door_said.update({"in": 0.0, "out": 0.0})
    g._spoke["end"] = 0.0
    arm["at"] = "look"
    g._st.update(up=False, last_wave=0.0, next_joke=0.0, free_at=0.0, refused_until=0.0, waist_out=False, follow_at=0.0, swing_at=0.0, swing_end=0.0, engaged=0.0)
    g._met.known.clear()
    g.INVITE_PATH.unlink(missing_ok=True)           # no reply window left open by a case before
    switch.update(on=True, free=True)
    plan_error["e"] = None


# someone waves 30 deg on the left at 2 m: head to them, a greeting, arm up at the route speed, GREET_SWINGS swings, waist to them
fresh()
waver["w"] = W(30.0)
run(100.0, 100.0)
assert done == ["head +30", "up route"] + ["swing"] * g.GREET_SWINGS + ["waist +30 look 30.0"], done
assert len(said) == 1 and is_intro(said[0]), said        # someone new: Lumi introduces itself
assert g.busy()

# they keep waving: swings, and a joke after GENTLE_AFTER_S, then not again before GENTLE_EVERY_S
done.clear()
said.clear()
run(100.5, 100.0 + g.GENTLE_AFTER_S + 1)
assert done.count("swing") >= g.GENTLE_AFTER_S / g.SWING_S - 1 and "up route" not in done, done  # one per SWING_S
assert len(said) == 1 and said[0] in sum(g.wave_lines.GENTLE, ()), said

# they move to the other side while waving: the waist turns to them again between swings, not more often than
# FOLLOW_EVERY_S
done.clear()
waver["w"] = W(-40.0)
g._st["follow_at"] = 0.0                            # (the fake waver stays at +30 after each turn: turned again so far)
run(111.5, 111.5 + g.FOLLOW_EVERY_S - 0.5)
# (swings end first; the waist turns WAIST_MAX_DEG at most, the head the rest)
assert done[:2] == ["settle", "waist -30 look -40.0"] and done.count("waist -30 look -40.0") == 1, done
waver["w"] = W(30.0)

# never more than one swing queued ahead, even if the controller's queue always read empty
g._st["swing_end"], g._st["swing_at"] = 0.0, 0.0
done.clear()
for _ in range(10):
    g._swing_on(1000.0)
assert done.count("swing") == 1, done
g._st["swing_end"] -= g.SWING_S                     # it ended: the next is sent
g._swing_on(1000.0)
assert done.count("swing") == 2, done
g._st["swing_end"] = 0.0

# they stop (unseen longer than WAVE_GAP_S): the hand stays up, no swings; waving again within NEW_WAVE_S: swings
# again, no new greeting (the same episode)
waver["w"] = None
done.clear()
run(114.0 + g.WAVE_GAP_S + 0.5, 114.0 + g.NEW_WAVE_S - 0.5)
assert done == [], done
waver["w"] = W(30.0)
said.clear()
run(114.0 + g.NEW_WAVE_S, 114.0 + g.NEW_WAVE_S + 0.5)
assert done.count("swing") == 1 and all(x in sum(g.wave_lines.GENTLE, ()) for x in said), (done, said)   # no hello

# nobody waves for HOLD_S: the waist to the front, the hand stays up (held); not before
waver["w"] = None
done.clear()
T = 114.0 + g.NEW_WAVE_S + 0.5
run(T + 0.5, T + g.HOLD_S - 1)
assert "waist +0 look None" not in done, done
done.clear()
run(T + g.HOLD_S + 0.5, T + g.HOLD_S + 0.5)
assert done == ["waist +0 look None"], done
assert not g.busy() and arm["at"] == "wave_start" and g._st["up"] and g._st["held"]

# the waist's way back is blocked: the hand stays up there, held
fresh()
waver["w"] = W(30.0)
run(150.0, 150.0)
waver["w"] = None
blocked = {"n": 1}
fetch._waist_to = lambda rel, in_place=False, look=None, **k: done.append(f"waist {rel:+.0f}") or (
    blocked.update(n=blocked["n"] - 1) or False if blocked["n"] > 0 else True)
done.clear()
run(150.5 + g.HOLD_S, 150.5 + g.HOLD_S + g.REFUSED_S * 2.5)
assert done == ["waist +0"] and g._st["held"] and g._st["waist_out"], done
fetch._waist_to = lambda rel, in_place=False, look=None, **k: done.append(f"waist {rel:+.0f} look {look}") or True

# beside a wall the waist turn (cut to WAIST_MAX_DEG) is blocked: it turns as far as its sweep is clear, the head on
# the person; the same cut turn is not tried twice
fresh()
waver["w"] = W(-66.0)
fetch._waist_to = lambda rel, in_place=False, look=None, **k: done.append(f"waist {rel:+.0f} look {look}") or abs(rel) < 20
run(160.0, 160.0)
assert done[-2:] == ["waist -30 look -66.0", "waist -16 look -66.0"], done
fetch._waist_to = lambda rel, in_place=False, look=None, **k: done.append(f"waist {rel:+.0f} look {look}") or True

# a wave nearly in front: only the head turns, the waist stays
fresh()
waver["w"] = W(5.0)
run(200.0, 200.0)
assert done == ["up route"] + ["swing"] * g.GREET_SWINGS, done                     # the head looks there already (within HEAD_MIN_DEG)

# the switch is turned off with the hand up: the waist and head to rest, the arm stays where it is (owner, 2026-11-19)
switch["on"] = False
done.clear()
run(200.5, 200.5)
assert done[:2] == ["waist +0 look None", "head +0 rest"] and not any(d.startswith("down") for d in done), done

# the arm stops (STOP, a person too close) during a swing: nothing moves after it until Wave and Welcome are both
# switched off; the switches stay on, the door's words go on (owner review, 2026-12-11)
g.MODES_PATH.write_text('{"wave_greet": true, "welcome": true}')
fresh()
waver["w"] = W(0.0)
run(300.0, 300.0)


def stopped(*a, **k):
    raise motion.MotionError("stopped")


motion.move_path = stopped
run(300.5, 300.5)
assert switch["on"] and g._arm_stopped() and not g.busy() and said[-1] == g.wave_lines.STOPPED[0][1], said
motion.move_path = move_path
done.clear()
run(301.0, 310.0)
assert done == [], done
assert not g.raise_for_drive() and not g.answer_waver() and not g.passer_wave() and done == [], done
g._home = lambda: True                              # the door's words go on
g._door_note("in", 311.0, -20.0, 2.5)
run(311.5, 313.0)
g._door_events.clear()
assert said[-1] in {ko for _, ko in g.door_lines.SINGLE_WELCOME + g.door_lines.SINGLE_WELCOME_QUIET +
                    [l for v in g.door_lines.TIMED_WELCOME.values() for l in v]} and done == [], (said, done)
g._home = lambda: False
g.MODES_PATH.write_text('{"wave_greet": false, "welcome": false}')   # both switched off: the stop is forgotten
assert not g._arm_stopped() and not g.ARM_STOP_PATH.exists()
g.MODES_PATH.write_text('{"wave_greet": true, "welcome": true}')

# the same, switched off the usual way: step runs with the switch off and forgets the stop there; switched on again,
# someone waving is answered (live, 2026-12-17: the stop was only looked at while on, no wave answered for good)
g.ARM_STOP_PATH.write_text("1.0")
fresh()
switch["on"] = False
g.MODES_PATH.write_text('{"wave_greet": false, "welcome": false}')
run(320.0, 320.5)
assert not g.ARM_STOP_PATH.exists()
g.MODES_PATH.write_text('{"wave_greet": true, "welcome": true}')
switch["on"] = True
waver["w"] = W(30.0)
run(321.0, 321.0)
assert "up route" in done and "swing" in done, done
waver["w"] = W(0.0)                                 # (as the stop above left it, for the case below)

# the arm refused (off, busy, something held): nothing moves, tried again after REFUSED_S only
fresh()
plan_error["e"] = wave.WaveError(*wave.OFF)
run(400.0, 400.0 + g.REFUSED_S - 1)
assert done == [] and switch["on"], done
plan_error["e"] = None
run(400.0 + g.REFUSED_S + 0.5, 400.0 + g.REFUSED_S + 0.5)
assert "up route" in done, done

# the assistant or a task has the robot: nothing moves
fresh()
switch["free"] = False
run(500.0, 505.0)
assert done == [] and not g.busy(), done

# a drive starts (lumi.waist_home) with the hand up mid-swing: the swings end, then the arm down before the drive
fresh()
waver["w"] = W(0.0)
run(550.0, 550.0)
g._st["swing_end"] = 1e12                           # a swing still queued
switch["free"] = False
run(550.5, 550.5)                                   # the drive took the robot: the wave greeting lets go
done.clear()
g._rest = lambda: 86.0                              # on the charger the waist rests turned; a drive still wants the front
g.lower()
assert done == ["settle", "waist +0 look None", "down normal", "head +0 rest"] and arm["at"] == "look", done
arm["at"] = "wave_start"                            # nobody waves any more on the charger: down to the waist's rest there
done.clear()
g._down()
assert done[:2] == ["waist +86 look None", "down normal"], done
g._rest = lambda: 0.0
done.clear()
g.lower()                                           # the hand is down: nothing moves
assert done == [], done

# Welcome (owner, 2026-11-16): switched on, the hand goes up to wave_start at once and stays, no swings yet, no words;
# someone right by the arm: later. At home (_home) a new person 0.8..6 m: the head to them and IDLE_SWINGS swings, each
# person once. Keep alive (_idle: Welcome, on the charger, nobody talked for KEEP_QUIET_S): KEEP_QUIET_S after the last
# wave at people, IDLE_SWINGS swings every IDLE_WAVE_EVERY_S toward the nearest person at any distance, else the front.
fresh()
waver["w"] = None
g._welcome, g._home, g._idle, g._rest_arm = (lambda: True), (lambda: False), (lambda: False), (lambda: "look")
g._someone_within = lambda m: True
run(690.0, 690.0)
assert done == [], done
g._someone_within = lambda m: False
run(691.0, 691.0)
assert done == ["up route"] and g._st["up"] and g._st["held"] and said == [], (done, said)
run(691.5, 700.0)
assert done == ["up route"], done                       # held up, still: nobody new, keep alive not allowed
g._home = lambda: True
person, marked = {"p": (25.0, 3.0, None, None)}, []
real_new, real_mark, real_room = g._new_passer, g._mark_passed, g._room_person
g._room_person = lambda now=None: person["p"]      # someone in the room comes toward Lumi: a hello from the room bank
g._mark_passed = lambda now=None: marked.append(1) or person.update(p=None)   # (never the door's), with the swings
done.clear()
run(701.0, 702.0)
assert done[0] == "head +25" and done.count("swing") == g.IDLE_SWINGS and marked == [1], done
assert len(said) == 1 and said[0] in [ko for _, ko in g.wave_lines.ROOM], said
said.clear()
done.clear()
run(702.5, 710.0)
assert "swing" not in done, done                        # the same person: not again
g._idle = lambda: True
nearest = {"b": None}
real_any, g._nearest_any = g._nearest_any, (lambda now=None: nearest["b"])
run(710.5, 701.0 + g.KEEP_QUIET_S - 1)
assert "swing" not in done, done                        # not before KEEP_QUIET_S after the last wave at people
run(701.0 + g.KEEP_QUIET_S + 0.5, 701.0 + g.KEEP_QUIET_S + 1.5)
assert done.count("swing") == g.IDLE_SWINGS, done       # nobody seen: to the front
done.clear()
t = 701.0 + g.KEEP_QUIET_S + 2
nearest["b"] = -40.0                                    # someone far away on the right
run(t, t + g.IDLE_WAVE_EVERY_S - 3)
assert done == [], done                                 # not before IDLE_WAVE_EVERY_S
run(t + g.IDLE_WAVE_EVERY_S, t + g.IDLE_WAVE_EVERY_S + 1)
assert done[0] == "head -40" and done.count("swing") == g.IDLE_SWINGS, done
done.clear()
talk = {"on": True}                                     # someone talks to Lumi: no swings, the hand stays up, still
g._idle = lambda: not talk["on"]
g._home = lambda: not talk["on"]
run(1000.0, 1100.0)
assert done == [] and g._st["up"], done
g.lower()                                               # a drive: down to the front first
assert "down normal" in done and not g._st["up"] and not g._st["held"], done
done.clear()
g._welcome = lambda: False                              # Welcome off: nothing goes up by itself on the charger
g._idle = g._home = lambda: True
run(1200.0, 1300.0)
assert done == [], done
g._welcome, g._home, g._idle, g._rest_arm = (lambda: False), (lambda: False), (lambda: False), g.arm_route.rest_pose
g._new_passer, g._mark_passed, g._nearest_any, g._room_person = real_new, real_mark, real_any, real_room

# who is greeted in the room (owner, 2026-12-11): only someone facing Lumi (nose, eyes, the shoulders seen from the
# front) FACING_LOOKS looks in a row, and not walking away; never a back, never twice while in view
import numpy as np                                  # noqa: E402
front, back = np.zeros((17, 3)), np.zeros((17, 3))
for name, xy in (("nose", (640, 200)), ("left_eye", (650, 190)), ("right_eye", (630, 190)),
                 ("left_shoulder", (700, 320)), ("right_shoulder", (580, 320))):
    front[g.pose.K[name]] = (*xy, 1.0)
for name, xy in (("left_shoulder", (580, 320)), ("right_shoulder", (700, 320))):   # seen from behind: no face, the
    back[g.pose.K[name]] = (*xy, 1.0)                                               # shoulders the other way round
assert g._facing(front) and not g._facing(back)

# where someone stands with only part of them in view (owner, 2026-12-11: never miss anyone at the door): between the
# shoulders when both are seen, else the upper half of their box, the depth's nearest third there, else their height
INTR = {"fx": 600.0, "fy": 600.0, "cx": 640.0, "cy": 360.0, "height": 720}
half = np.zeros((17, 3))
half[g.pose.K["left_shoulder"]] = (700, 320, 1.0)                    # one shoulder: the other behind the door's frame
depth = np.full((720, 1280), 6000, np.uint16)                        # the room behind them at 6 m ...
depth[100:700, 600:760] = 3000                                       # ... they at 3 m
at, d = g._anchor({"kp": half, "box": (600, 100, 760, 700)}, depth, INTR)
assert at == (680.0, 250.0) and abs(d - 3.0) < 0.01, (at, d)
at, d = g._anchor({"kp": half, "box": (600, 100, 760, 700)}, None, INTR)   # no depth: from their height
assert abs(d - 600 * g.PERSON_H_M / 600) < 0.01, d
assert g._anchor({"kp": half, "box": (600, 0, 760, 700)}, None, INTR) is None   # cut at the frame's top: no telling
at, d = g._anchor({"kp": front, "box": (560, 150, 720, 700)}, depth, INTR)      # both shoulders: as before
assert at == (640.0, 320.0) and abs(d - 3.0) < 0.01, (at, d)
lag = np.full((720, 1280), 6000, np.uint16)                          # walking across the view: the depth comes a
lag[150:700, 660:760] = 3000                                         # moment late, they are still on the right of
at, d = g._anchor({"kp": front, "box": (560, 150, 720, 700)}, lag, INTR)        # their box, the room behind is
assert at == (640.0, 320.0) and abs(d - 3.0) < 0.01, (at, d)                    # between their shoulders: 3 m, not 6
far = np.full((720, 1280), 3000, np.uint16)                          # someone in front of a near wall: their own
far[150:700, 560:720] = 3300                                         # depth, not the wall's
at, d = g._anchor({"kp": front, "box": (560, 150, 720, 700)}, far, INTR)
assert abs(d - 3.3) < 0.01, d
# a box cut by the frame's side: its spot is unsure (the depth reads the room behind), the door watch leaves it out
assert g._cut((0, 100, 200, 700), INTR) and g._cut((1100, 100, 1280, 700), INTR) and not g._cut((600, 100, 760, 700), INTR)
assert g.door_spots([(1.0, 2.0, (0.0, 2.0), True), (2.0, 3.0, (0.1, 3.0), False), (3.0, 3.0, (0.2, 3.0))]) == \
    [(2.0, 3.0, (0.1, 3.0)), (3.0, 3.0, (0.2, 3.0))]
# one person counted once when their depth jumps (two tracks, the same direction, 4 m apart on the floor); two in
# single file (the same direction, close on the floor) are two
g._door_events.clear()
g._door_note("in", 100.0, 20.0, 4.4, (-1.5, 4.1), "torso")
g._door_note("in", 100.2, 21.0, 9.4, (-3.4, 8.8), "torso")
g._door_note("in", 100.3, 22.0, 7.5, (-2.8, 6.9), "head")
assert len(g._door_events) == 1, g._door_events
g._door_note("in", 101.0, 20.0, 4.0, (-1.4, 3.8), "torso")
assert len(g._door_events) == 2, g._door_events
g._door_events.clear()


def room_walk(path, faces, t0, cam="head"):
    """Someone at `path` [(right, ahead) m] facing or not at each look: whether they count as coming, per look."""
    g._room_tracks[cam] = []
    return [g._room_look(cam, [(spot, math.hypot(*spot), f)], t0 + i * 0.2)[0] for i, (spot, f) in
            enumerate(zip(path, faces))]


toward = [(0.5, 4.0), (0.5, 3.6), (0.4, 3.2), (0.4, 2.8), (0.3, 2.4)]
assert room_walk(toward, [True] * 5, 100.0) == [False, True, True, True, True]          # comes toward Lumi
assert not any(room_walk(toward, [False] * 5, 110.0))                                    # walks backward / back turned
assert not any(room_walk(toward[::-1], [False] * 5, 120.0))                              # walks away, back turned
assert room_walk(toward[::-1], [True] * 5, 130.0)[-1] is False                           # walks away facing (looking
across = [(-2.0, 3.0), (-1.4, 3.0), (-0.8, 3.0), (-0.2, 3.0), (0.4, 3.0), (1.0, 3.0)]   # back): no
assert not any(room_walk(across, [False] * 6, 140.0))                                    # walks past, in profile
g._seen["head"].update(t=200.0, people=[(10.0, 2.5, A, None, False, True), (-5.0, 2.0, B, None, False, False)])
g._seen["torso"].update(t=0.0, people=[])
g._passed.known = []
assert g._room_person(200.0)[0] == 10.0             # the one coming, not the nearer one walking away
g._mark_passed(200.0)
assert g._room_person(200.1) is None                # greeted once while in view
g._seen["head"].update(t=0.0, people=[])
g._passed.known = []

# the door (owner, 2026-12-09): where people stand, who is behind the glass, who came in
real_door, g.DOOR = g.DOOR, ((0.84, 3.63), (1.94, 1.61))
x, y = g._floor(0.0, 3.0, 0.0, 0.0)
assert abs(x) < 1e-6 and abs(y - 3.0) < 1e-6, (x, y)                    # straight ahead
x, y = g._floor(-45.0, 2.0, 0.0, 0.0)
assert abs(x - 2.0) < 1e-6 and abs(y - 2.0) < 1e-6, (x, y)              # on the right
x, y = g._floor(0.0, 3.0, 0.0, -90.0)
assert abs(x - 3.0) < 1e-6 and abs(y) < 1e-6, (x, y)                    # the waist turned right
x, y = g._floor(20.0, 3.0, 20.0, 0.0)
assert abs(math.degrees(math.atan2(-x, y)) - 20.0) < 1e-6, (x, y)       # the head turned to them
MID = (1.39, 2.62)                                                      # the middle of the door


NORMAL = (-0.878, -0.478)                                               # across the door, toward Lumi


def door_spot(inside):
    """A floor spot `inside` m on Lumi's side of the door's middle."""
    return (MID[0] + inside * NORMAL[0], MID[1] + inside * NORMAL[1])


assert abs(g._door_side(door_spot(1.0))[0] - 1.0) < 0.05 and abs(g._door_side(door_spot(-1.0))[0] + 1.0) < 0.05
assert g._behind_door(door_spot(-1.5)) and not g._behind_door(door_spot(0.5))
assert not g._behind_door((-1.5, 4.5))                                  # far left of the hinge: in the room


def walk(path, t0, cam="head", dt=0.2, reset=True):
    """Someone seen at each spot of `path` (m inside the door's middle, or floor spots), a look every `dt`; the
    camera's tracks forgotten first unless not `reset`."""
    if reset:
        g._door_tracks[cam], g._door_lost[cam] = [], []
    for i, p in enumerate(path):
        spot = door_spot(p) if isinstance(p, (int, float)) else p
        g._door_look(cam, [(0.0, math.hypot(*spot), spot)], t0 + i * dt)
    return t0 + len(path) * dt


def came_in(now):
    """Someone came in and is welcomed now (once all of a group are in)."""
    return bool(g._door_take("in", now + g.DOOR_GATHER_MAX_S))


def arrive(kind, t, bearing, d):
    """Someone came in ("in") or left ("out") at `t`, a new group: the full welcome / goodbye is due."""
    g._door_said.update({"in": 0.0, "out": 0.0})
    g._door_note(kind, t, bearing, d)


g._door_events.clear()
t = walk([-1.0, -0.6, -0.2, 0.2, 0.6, 1.0, 1.3], 5000.0)               # from behind the glass into the room
assert came_in(t)
assert not came_in(t)                                                   # one hello for one arrival
t = walk([0.3, 0.6, 1.0, 1.4], 5100.0)                                  # first seen in the doorway (the door hid them)
assert came_in(t)
t = walk([2.0, 1.5, 1.0, 0.5, 0.2, 0.6, 1.0, 1.4], 5200.0)              # from the room to the door and back: not in
assert not came_in(t)
t = walk([-1.0, -1.0, -0.9, -1.1, -1.0], 5300.0)                        # walking past outside
assert not came_in(t)
t = walk([(-0.2, 2.0), (0.2, 2.0), (0.6, 2.0), (1.0, 2.0)], 5400.0)     # walking past inside
assert not came_in(t)
t = walk([0.0] * 30 + [0.4, 0.4, 0.4, 0.4] * 6 + [1.0, 1.2], 5500.0)    # stood in the doorway, then in: still in
assert came_in(t)
t = walk([0.2, 0.0] + [0.7] * 60 + [1.0, 1.3], 5600.0)                  # left the doorway DOOR_ENTER_S ago, never
assert not came_in(t)                                                   # seen outside: late
t = walk([-0.5, -0.5, 0.0] + [0.7] * 30 + [1.0, 1.3], 5650.0)          # seen outside, then waited inside: came in
assert came_in(t)
t = walk([-0.5, 0.0, 0.5, 1.0, 1.3], 5700.0)                            # two cameras, one person: one hello
t = walk([-0.5, 0.0, 0.5, 1.0, 1.3], 5700.2, cam="torso")
assert came_in(t) and not came_in(t)
t = walk([-0.5, 0.0, 0.5, 1.0, 1.3], 5800.0)
assert not came_in(t + g.DOOR_FRESH_S + 1)                              # nobody could say hello in time: dropped
g.DOOR = None
t = walk([-1.0, -0.2, 0.6, 1.0, 1.3], 5900.0)                           # no door: nobody comes in
assert not came_in(t) and not g._behind_door(door_spot(-1.5))
g.DOOR = ((0.84, 3.63), (1.94, 1.61))
# never miss anyone coming in (owner, 2026-12-11): a fast walker seen 2 times a second (1 m between looks); someone
# who walks along the glass from the side and in; someone the frosted band hides for a moment who shows up inside
t = walk([-1.6, -0.6, 0.4, 1.4], 5950.0, dt=0.45)
assert came_in(t)
ALONG = (0.478, -0.878)                                                 # along the door, from its first end
side = [(MID[0] + a * ALONG[0] - 0.6 * NORMAL[0], MID[1] + a * ALONG[1] - 0.6 * NORMAL[1]) for a in (2.0, 1.5, 1.0, 0.5)]
t = walk(side + [-0.2, 0.4, 1.0, 1.4], 5960.0)
assert came_in(t)
t = walk([-0.8, -0.5], 5970.0)
g._door_look("head", [], t + g.DOOR_TRACK_S)                            # lost at the band ...
t = walk([0.6, 1.0, 1.4], t + g.DOOR_TRACK_S + 0.1, reset=False)        # ... found again inside: they came in
assert came_in(t)
t = walk([1.5, 1.0, 0.6], 5980.0)                                       # someone inside lost near the door, found
g._door_look("head", [], t + g.DOOR_TRACK_S)                            # again in the doorway, back in: not a
t = walk([0.3, 0.8, 1.3], t + g.DOOR_TRACK_S + 0.1, reset=False)        # newcomer
assert not came_in(t)
g._door_tracks["head"] = []                                             # two side by side, 0.5 m apart: two tracks,
ALONG_SPOT = (0.5 * ALONG[0], 0.5 * ALONG[1])                           # both come in
for i, p in enumerate([-1.0, -0.6, -0.2, 0.2, 0.6, 1.0, 1.4]):
    a, b = door_spot(p), door_spot(p)
    g._door_look("head", [(0.0, 3.0, a), (0.0, 3.0, (b[0] + ALONG_SPOT[0], b[1] + ALONG_SPOT[1]))], 5990.0 + i * 0.3)
assert len(g._door_tracks["head"]) == 2 and all(k["in"] for k in g._door_tracks["head"]), g._door_tracks["head"]
assert came_in(5992.5)
t = walk([1.5, 1.0, 0.6, -0.5, 0.6] + [0.7] * 30 + [1.0, 1.3], 5995.0)  # someone inside whose depth once read 0.5 m
assert came_in(t)                                                       # behind the door: that counted as a leave
# (always did), so walking in from the door again is a hello (owner, 2026-12-17: from the door line, nearer, is in)
g._door_events.clear()
g._door_note("in", 5999.0, 10.0, 3.0, door_spot(1.0), "head", {"t": 5998.0})   # the camera lost someone and found
g._door_note("in", 5999.5, 40.0, 3.0, door_spot(1.2), "head", {"t": 5999.5, "born": 5998.5})   # them again: one
assert len(g._door_events) == 1, g._door_events                         # newcomer, not two
g._door_note("in", 5999.6, 40.0, 3.0, door_spot(1.4), "head", {"t": 5999.6, "born": 5997.0})   # two at once: two
assert len(g._door_events) == 2, g._door_events
g._door_events.clear()
one = {"t": 6000.0, "born": 5998.0, "id": -1}                           # one person a camera followed as two
two = {"t": 6000.4, "born": 5998.2, "id": -2}                           # tracks at once, never in one look (the depth
g._door_note("in", 6000.0, 10.0, 3.0, door_spot(1.0), "head", one)      # over someone walking across the view read
g._door_note("in", 6000.4, 30.0, 5.0, (-1.0, 5.0), "head", two)         # the room behind them, replays 2026-12-14):
assert len(g._door_events) == 1, g._door_events                         # one newcomer
g._door_note("in", 6000.5, 30.0, 3.0, door_spot(1.2), "head", {"t": 6000.5, "born": 5998.3, "id": -3, "with": {-1}})
assert len(g._door_events) == 2, g._door_events                         # seen in one look with the first: two people
g._door_note("in", 6000.6, 12.0, 3.0, door_spot(1.0), "torso", {"t": 6000.6, "born": 5998.0, "id": -4})
assert len(g._door_events) == 2, g._door_events                         # the other camera saw the first: its twin
g._door_note("in", 6001.0, -30.0, 6.0, (3.0, 5.0), "torso", {"t": 6001.0, "born": 5998.5, "id": -5})
assert len(g._door_events) == 2, g._door_events                         # ... and its second track of the same person
g._door_note("in", 6001.0 + g.DOOR_ALONE_S + 0.1, 10.0, 3.0, door_spot(1.0), "head", {"t": 6004.2, "born": 5998.6,
                                                                                         "id": -6})
assert len(g._door_events) == 3, g._door_events                         # later: someone else
g._door_events.clear()
g._door_tracks["head"] = []                                             # people in one look are told apart
g._door_look("head", [(0.0, 3.0, door_spot(-1.0)), (0.0, 3.0, door_spot(1.5))], 6100.0)
k1, k2 = g._door_tracks["head"]
assert k1["id"] in k2["with"] and k2["id"] in k1["with"], (k1, k2)
g._door_tracks["head"] = []


# who leaves through the door (owner, 2026-12-09; 2026-12-11: only who crosses the door line, never who walks about
# inside): from DOOR_IN_M inside to DOOR_CROSS_M outside within the door, or lost on the line
def left(now):
    return bool(g._door_take("out", now + g.DOOR_GATHER_MAX_S))


g._door_events.clear()
t = walk([2.0, 1.5, 1.0, 0.5, 0.0, -0.5, -1.0], 7000.0)                 # from the room out through the door
assert left(t) and not came_in(t)
assert not left(t)                                                      # one goodbye for one leave
t = walk([1.5, 1.0, 0.5] + [0.4] * 30 + [0.2, 0.0, -0.4], 7100.0)       # stood in the doorway, then out: still a leave
assert left(t)
t = walk([2.0, 1.5, 1.0, 0.5, 0.2, 0.6, 1.0, 1.4], 7200.0)              # to the door and back into the room
assert not left(t)
g._door_tracks["head"], g._door_lost["head"] = [], []                   # on the door line, their depth jumps (two
for i, p in enumerate([2.0, 1.5, 1.0, 0.5, 0.2]):                       # tracks): the old one lost there while the
    g._door_look("head", [(0.0, 3.0, door_spot(p))], 7250.0 + i * 0.2)  # new one goes on is not a leave
for i in range(12):
    g._door_look("head", [(0.0, 3.0, (door_spot(0.2)[0] - 1.1, door_spot(0.2)[1]))], 7251.0 + i * 0.2)
assert not left(7254.0)
t = walk([1.5, 1.0, 0.5] + [0.4, 0.3, 0.5, 0.4] * 10, 7300.0)           # to the door, standing there inside
assert not left(t)
t = walk([(-0.2, 2.0), (0.2, 2.0), (0.6, 2.0), (1.0, 2.0)], 7400.0)     # walking past inside
assert not left(t)
t = walk([-1.0, -1.0, -0.9, -1.1, -1.0, 0.0, -0.1, 0.1, -1.0], 7500.0)  # walking past outside, along the glass too
assert not left(t)
t = walk([2.0, 1.5, 1.0, 0.6, 0.3, 0.0], 7600.0)                        # out, and the camera loses them on the line
assert not left(t)                                                      # (the door hides them): a leave once the
g._door_look("head", [], t + g.DOOR_TRACK_S)                            # track ends
assert left(t + g.DOOR_TRACK_S)
t = walk([2.0, 1.5, 1.0, 0.6, 0.3], 7650.0)                             # lost inside, near the door (the frame's
g._door_look("head", [], t + g.DOOR_TRACK_S)                            # edge, the head turning away): no goodbye
assert not left(t + g.DOOR_TRACK_S)
for i, path in enumerate(([2.0, 1.0, 0.3, 0.1, 0.0, 0.1, 0.3, 1.0, 2.0] * 3,                # back and forth inside, to
                          [1.0, 0.2, 0.05, -0.1, 0.1, 0.2, 0.0, -0.15, 0.2, 0.6, 1.0],     # the glass, the depth
                          [(-1.5, 2.0), (-0.9, 2.0), (-0.3, 2.0), (0.3, 2.0), (0.9, 1.8)],   # unsteady there; across
                          [2.0, 1.5, 1.0, 1.5, 2.0, 1.5, 1.0, 0.5, 1.0])):                 # the room: never a leave
    t = walk(path, 7660.0 + 20 * i)
    g._door_look("head", [], t + g.DOOR_TRACK_S)
    assert not left(t + g.DOOR_TRACK_S), path
t = walk([1.5, 1.0, 0.5] + [0.4] * 30, 7700.0)                          # lost after standing in the doorway longer
g._door_look("head", [], t + g.DOOR_TRACK_S)                            # than DOOR_LEAVE_S (someone stepped in front
assert not left(t + g.DOOR_TRACK_S)                                     # of them): no leave
t = walk([2.0, 1.5, 1.0], 7800.0)                                       # lost in the room: no leave
g._door_look("head", [], t + g.DOOR_TRACK_S)
assert not left(t + g.DOOR_TRACK_S)
g._door_tracks["head"] = []                                             # two leave together, 1 m apart: a goodbye
for i, p in enumerate([2.0, 1.5, 1.0, 0.5, 0.0, -0.5, -1.0, -1.5, -2.0]):
    g._door_look("head", [(0.0, 3.0, door_spot(p)), (0.0, 3.0, door_spot(p + 1.0))], 7900.0 + i * 0.2)
out = g._door_take("out", 7903.0)                                       # (owner, 2026-12-11: each one counted)
assert [e["t"] for e in out] == [7900.0 + 5 * 0.2, 7900.0 + 7 * 0.2] and not left(7903.0), out
t = walk([2.0, 1.5, 1.0, 0.5, 0.0, -0.5], 8000.0)                       # two cameras, one person: one goodbye
t = walk([2.0, 1.5, 1.0, 0.5, 0.0, -0.5], 8000.2, cam="torso")
assert left(t) and not left(t)
t = walk([-1.0, -0.5, 0.0, 0.5, 1.0, 1.3, 1.0, 0.5, 0.0, -0.5], 8100.0)  # in, round and out again: a hello, a goodbye
assert came_in(t) and left(t)
t = walk([-0.3, 0.1, -0.1, 0.2, 0.0, 0.4, 0.2, 0.6, 1.0, 0.8, 1.1, 0.7, 1.3], 8200.0)   # coming in, the depth
assert came_in(t) and not left(t)                                       # unsteady at the line and inside: no leave
t = walk([1.5, 1.0, 0.5, 0.0, -0.5, 0.0, 0.5, 1.0, 1.4], 8300.0)        # out and back in: a goodbye, then a hello
assert left(t) and came_in(t)
t = walk([2.0, 1.5, 1.0, 0.5, 0.0, -0.5], 8400.0)
assert not left(t + g.DOOR_BYE_FRESH_S + 1)                             # nobody could say goodbye in time: dropped
g.DOOR = None
t = walk([2.0, 1.0, 0.0, -1.0], 8500.0)                                 # no door: nobody leaves
assert not left(t)
g.DOOR = ((0.84, 3.63), (1.94, 1.61))
g._door_events.clear()

# Welcome, the hand held: someone comes in: a hello (with talk off too) and IDLE_SWINGS swings to them; with someone
# by the arm only the hello
dl = g.door_lines
ONE = dl.SINGLE_WELCOME + [line for lines in dl.TIMED_WELCOME.values() for line in lines]
WELCOMES_KO, WELCOMES_EN = {ko for _, ko in ONE}, {en for en, _ in ONE}
fresh()
arm["at"] = "wave_start"
g._st.update(up=True, held=True, held_at=0.0, last_wave=0.0, people_wave=0.0, idle_at=0.0, owed=0)
real_home, g._home = g._home, (lambda: True)
real_idle2, g._idle = g._idle, (lambda: False)
real_new2, g._new_passer = g._new_passer, (lambda now=None: None)
real_mark2, g._mark_passed = g._mark_passed, (lambda now=None: None)
g._someone_within = lambda m: False
arrive("in", 6000.0, -20.0, 2.5)
run(6000.5, 6002.0)
assert said and said[0] in WELCOMES_KO, said    # Korean, from the door bank (owner,
assert done[0] == "head -20" and done.count("swing") == g.IDLE_SWINGS, done   # 2026-12-11: no random language)
done.clear()
said.clear()
run(6002.5, 6010.0)
assert done == [] and said == [], (done, said)                          # once
real_lang, g._lang = g._lang, (lambda: 0)                               # the talk before was in English: English
arrive("in", 6011.0, -20.0, 2.5)
run(6011.5, 6013.0)
assert len(said) == 1 and said[0] in WELCOMES_EN, said
g._lang = real_lang
done.clear()
said.clear()
g._someone_within = lambda m: True
arrive("in", 6020.0, -20.0, 2.5)
run(6020.5, 6022.0)
assert len(said) == 1 and "swing" not in done, (said, done)
g._someone_within = lambda m: False
g._home = lambda: False                                                 # in a talk, or Welcome off: nothing
arrive("in", 6030.0, -20.0, 2.5)
done.clear()
said.clear()
run(6030.5, 6032.0)
assert done == [] and said == [], (done, said)
g._door_home = lambda: True                         # Wave + Greeter docked on the charger, Welcome off: the same hello
arrive("in", 6033.0, -20.0, 2.5)          # from the door bank, with the swings (owner,
run(6033.5, 6035.0)                                                     # 2026-12-11)
assert len(said) == 1 and said[0] in WELCOMES_KO, said
assert done[0] == "head -20" and done.count("swing") == g.IDLE_SWINGS, done
g._door_home = lambda: False                        # off the charger (DOOR is measured from it), or in a talk: nothing
arrive("in", 6036.0, -20.0, 2.5)
done.clear()
said.clear()
run(6036.5, 6038.0)
assert done == [] and said == [], (done, said)
g._door_home = None
g._door_events.clear()                 # that one is not greeted later either

# count each one and greet a group as a host (owner, 2026-12-11): three come in within a second, seen by both cameras
# (the torso camera sees two of them): ONE shared line for the three ("세 분"); one round of swings
g._home = lambda: True
done.clear()
said.clear()
g._door_said.update({"in": 0.0, "out": 0.0})
for i, (cam, along) in enumerate((("head", 0.0), ("torso", 0.1), ("head", 0.6), ("torso", 0.7), ("head", 1.2))):
    spot = (MID[0] + along * ALONG[0], MID[1] + along * ALONG[1])
    g._door_note("in", 6040.0 + 0.3 * i, -20.0 - i, 2.5, spot, cam)
assert len([e for e in g._door_events if not e["said"]]) == 3, g._door_events
run(6040.5, 6043.0)
assert len(said) == 1 and said[0] in [ko for _, ko in dl.GROUP_WELCOME[3]], said
assert done[0] == "head -20" and done.count("swing") == g.IDLE_SWINGS, done
# one more comes in while Lumi still speaks, within DOOR_JOIN_S of the group's last: nothing cuts the sentence; after
# it, their own whole welcome (owner, 2026-12-17: never a short fragment)
done.clear()
said.clear()
g._speaking.acquire()                                                   # a sentence is being said
g._door_note("in", 6045.0, -15.0, 2.5)
run(6045.5, 6060.0)
assert said == [], said
g._speaking.release()
g._spoke["end"] = 6060.0
run(6060.5, 6062.0)
assert len(said) == 1 and said[0] in WELCOMES_KO, said
# a late joiner more than DOOR_JOIN_S after the group is a new guest of their own (owner review, 2026-12-11)
said.clear()
g._door_note("in", 6045.0 + g.DOOR_JOIN_S + 1.0, -15.0, 2.5)
run(6045.0 + g.DOOR_JOIN_S + 1.5, 6045.0 + g.DOOR_JOIN_S + 3.0)
assert len(said) == 1 and said[0] in WELCOMES_KO, said
# two come in within DOOR_UNSURE_S, one seen by each camera far apart (not one person): the count is unsure, nobody is
# addressed or counted
said.clear()
g._door_said.update({"in": 0.0, "out": 0.0})
g._door_note("in", 6070.0, -20.0, 2.5, MID, "head")
g._door_note("in", 6071.0, 25.0, 4.0, (MID[0] - 2.0, MID[1] + 1.0), "torso")
assert len([e for e in g._door_events if not e["said"]]) == 2
run(6071.5, 6074.0)
assert len(said) == 1 and said[0] in [ko for _, ko in dl.NEUTRAL_WELCOME], said
assert not re.search(r"두 분|세 분|여러분|손님,|, 손님", said[0]), said
# someone comes in long after: the whole welcome again; someone waits past DOOR_FRESH_S after a sentence: late
said.clear()
g._door_said.update({"in": 0.0, "out": 0.0})
g._door_note("in", 6100.0, -15.0, 2.5)
run(6100.5, 6102.0)
assert len(said) == 1 and said[0] in WELCOMES_KO, said
said.clear()
g._door_note("in", 6110.0, -15.0, 2.5)
g._spoke["end"] = 6111.0
g._speaking.acquire()
run(6110.5, 6111.0)
g._speaking.release()
run(6111.0 + g.DOOR_FRESH_S + 0.5, 6111.0 + g.DOOR_FRESH_S + 1.0)
assert said == [], said
g._spoke["end"] = 0.0
g._door_events.clear()
g._st["held_at"] = 0.0                              # (the times below start again from 6040)
done.clear()
said.clear()

# Welcome, the hand held: someone leaves through the door: a goodbye at once (with talk off too) and IDLE_SWINGS swings
# to them; with someone by the arm only the goodbye; one goodbye per DOOR_BYE_SAME_S; none late, in a talk or with
# Welcome off (owner, 2026-12-09)
DOOR_BYES = [ko for _, ko in g.door_lines.SINGLE_BYE]   # the door's goodbyes (tasks/door_lines.py)
BYES = sum(g.wave_lines.BYE, ())
assert len(g.wave_lines.BYE) >= 10 and all(len(b) == 2 and all(b) for b in g.wave_lines.BYE)
g._home = lambda: True
g._bye_said["t"] = 0.0
arrive("out", 6040.0, -25.0, 3.0)
run(6040.5, 6042.0)
assert len(said) == 1 and said[0] in DOOR_BYES, said   # Korean by default, 2-3 formal sentences (owner, 2026-12-11)
assert done[0] == "head -25" and done.count("swing") == g.IDLE_SWINGS, done
done.clear()
said.clear()
run(6042.5, 6050.0)
assert done == [] and said == [], (done, said)                          # once
g._someone_within = lambda m: True
arrive("out", 6060.0, -25.0, 3.0)
run(6060.5, 6062.0)
assert len(said) == 1 and "swing" not in done, (said, done)
g._someone_within = lambda m: False
g._door_note("out", 6063.0, -25.0, 3.0)                                 # the next one right behind: their own
run(6063.5, 6065.0)                                                     # whole goodbye (owner, 2026-12-17)
assert len(said) == 2 and said[1] in DOOR_BYES, (said, done)
arrive("out", 6080.0, -25.0, 3.0)          # nobody could say it in time: nothing
done.clear()
said.clear()
run(6080.5 + g.DOOR_BYE_FRESH_S, 6090.0)
assert done == [] and said == [], (done, said)
# a goodbye someone says (assistant/lumi.py check_wake -> heard_bye) is answered in their language, only with someone in
# view; then they walk out: no second goodbye, no swings; and none by voice right after the door's
real_any2, g._nearest_any = g._nearest_any, (lambda now=None: 10.0)
assert g.heard_bye(1, 6100.0) and said[0] in {ko for _, ko in g.wave_lines.BYE} and len(said) == 1, said
arrive("out", 6102.0, -25.0, 3.0)
run(6102.5, 6104.0)
assert len(said) == 1 and done == [], (said, done)
arrive("out", 6120.0, -25.0, 3.0)
run(6120.5, 6122.0)
assert len(said) == 2 and done.count("swing") == g.IDLE_SWINGS, (said, done)
assert not g.heard_bye(0, 6123.0) and len(said) == 2, said
assert g.heard_bye(0, 6120.5 + g.DOOR_BYE_SAME_S + 0.1) and said[2] in {en for en, _ in g.wave_lines.BYE}, said
g._nearest_any = lambda now=None: None                                  # nobody in view: not answered
assert not g.heard_bye(0, 6200.0) and len(said) == 3, said
g._nearest_any = lambda now=None: 10.0
g._home = lambda: False                                                 # in a talk, or Welcome off: nothing
assert not g.heard_bye(0, 6200.0) and len(said) == 3, said
arrive("out", 6210.0, -25.0, 3.0)
done.clear()
said.clear()
run(6210.5, 6212.0)
assert done == [] and said == [], (done, said)
g._door_home = lambda: True                         # Wave + Greeter docked: the door's goodbye with the swings
g._bye_said["t"] = 0.0
arrive("out", 6220.0, -25.0, 3.0)
run(6220.5, 6222.0)
assert len(said) == 1 and said[0] in DOOR_BYES and done.count("swing") == g.IDLE_SWINGS, (said, done)
assert not g.heard_bye(0, 6300.0)                   # a goodbye heard still needs _home (Welcome)
g._door_home = None
done.clear()
said.clear()
g._nearest_any = real_any2
# a group leaves together (owner, 2026-12-11): ONE shared goodbye ("세 분"), one round of swings
g._bye_said.update(t=0.0, heard=0.0)
g._door_said.update({"in": 0.0, "out": 0.0})
g._home = lambda: True
for i in range(3):
    g._door_note("out", 6230.0 + 0.4 * i, -25.0, 3.0, cam="head")
run(6230.5, 6233.0)
assert len(said) == 1 and said[0] in [ko for _, ko in dl.GROUP_BYE[3]], said
assert done.count("swing") == g.IDLE_SWINGS, done
done.clear()
said.clear()
g._home = lambda: False

# the door's words whatever the arm does (owner review, 2026-12-11): a skill has the robot (the hand not free): the
# welcome all the same, without swings; someone still in view is welcomed after DOOR_FRESH_S, someone gone is not
g._home = lambda: True
fresh()
switch["free"] = False
arrive("in", 6240.0, -20.0, 2.5)
run(6240.5, 6242.0)
assert len(said) == 1 and said[0] in WELCOMES_KO and "swing" not in done, (said, done)
switch["free"] = True
said.clear()
k = {"t": 6250.0}
g._door_said.update({"in": 0.0, "out": 0.0})
g._door_note("in", 6250.0, -20.0, 2.5, track=k)
g._speaking.acquire()                                                   # a sentence is being said
run(6250.5, 6252.0)
g._speaking.release()
g._spoke["end"] = 6252.0
k["t"] = 6262.0                                                         # still followed by the camera
run(6262.0, 6263.0)
assert len(said) == 1 and said[0] in WELCOMES_KO, said
said.clear()
g._door_said.update({"in": 0.0, "out": 0.0})
g._door_note("in", 6270.0, -20.0, 2.5, track={"t": 6270.0})             # out of view since
g._speaking.acquire()
run(6270.5, 6271.0)
g._speaking.release()
g._spoke["end"] = 6271.0
run(6271.0 + g.DOOR_FRESH_S + 0.5, 6271.0 + g.DOOR_FRESH_S + 1.0)
assert said == [], said
# in Lumi's own conversation: "어서 오십시오" between its sentences, no goodbye; during a flower run a log line only
g._home = g._door_home = lambda: False
real_chat, real_task = g._chat, g._task_running
g._chat, g._task_running = (lambda: True), (lambda: False)
arrive("in", 6280.0, -20.0, 2.5)
g._door_note("out", 6280.2, -30.0, 3.0)
run(6280.5, 6283.0)
assert said == [g.door_lines.CHAT_WELCOME[0][1]] and done == [], (said, done)
said.clear()
g._task_running = lambda: True
arrive("in", 6285.0, -20.0, 2.5)
run(6285.5, 6288.0)
assert said == [] and not [e for e in g._door_events if not e["said"]], (said, g._door_events)
g._chat, g._task_running, g._door_home = real_chat, real_task, None
g._home = lambda: False
g._spoke["end"] = 0.0
done.clear()
said.clear()
# the staff (owner, 2026-12-11): someone back within STAFF_BACK_S of going out, or crossing the door the third time
# today, hears a staff line only, never the introduction or the visit's thanks; a guest in other clothes is a guest;
# the memory (numbers in RAM only) is new each day
g._home = lambda: True
fresh()
g._door_memory.day, g._door_memory.people = None, []
staff_ko = {c: {ko for _, ko in dl.STAFF[c]} for c in dl.STAFF}
k1 = {"t": 0.0, "look": A, "face": None}
g._door_note("in", 6300.0, -20.0, 2.5, track=k1)
run(6300.5, 6302.0)
assert len(said) == 1 and said[0] in WELCOMES_KO, said                  # the first time: a guest
said.clear()
g._door_note("out", 6320.0, -20.0, 2.5, track=k1)
run(6320.5, 6321.0)
assert len(said) == 1 and not any(said[0] in v for v in staff_ko.values()), said   # out once: a guest's goodbye
said.clear()
g._door_note("in", 6340.0, -20.0, 2.5, track=k1)
run(6340.5, 6342.0)
assert len(said) == 1 and said[0] in staff_ko["back"], said              # back after going out: "다녀오셨습니까?"
assert not any(w in said[0] for w in dl.STAFF_NEVER), said
said.clear()
g._door_note("out", 6360.0, -20.0, 2.5, track=k1)                        # the fourth crossing: a staff goodbye
run(6360.5, 6361.0)
assert len(said) == 1 and said[0] in staff_ko["out"] | staff_ko["done"], said
said.clear()
g._door_note("in", 6380.0, -20.0, 2.5, track={"t": 0.0, "look": B, "face": None})   # someone else: a guest
run(6380.5, 6382.0)
assert len(said) == 1 and said[0] in WELCOMES_KO, said
said.clear()
assert g._door_memory.find(A, None, 6390.0) is not None
assert g._door_memory.find(A, None, 6390.0 + 86400.0) is None and g._door_memory.people == []   # a new day
fresh()
g._home = lambda: False

# someone waves: Welcome at home greets them aloud, with only Welcome on too (talk off), the first time and when they
# wave again; no jokes without talk; with only Wave on (not Welcome at home) not a word (owner, 2026-12-09)
from audio import mouth                             # noqa: E402  the real _say, a fake voice
real_mouth, mouth.say = mouth.say, (lambda text, **k: said.append(text))
real_talk, g._talk, g._say = g._talk, (lambda: False), real_say
for home in (True, False):
    fresh()
    g._st.update(held=False, owed=0, bye=None)
    g._home = lambda: home
    waver["w"] = W(30.0)
    run(6300.0, 6300.0 + g.GENTLE_AFTER_S + 1)        # greeted with the arm going up; they wave on: no joke
    assert done[:2] == ["head +30", "up route"], done
    assert (len(said) == 1 and is_intro(said[0])) if home else said == [], (home, said)
    waver["w"] = None
    run(6312.0, 6312.0 + g.NEW_WAVE_S)
    waver["w"] = W(30.0)                            # the hand still up, they wave anew: a hello again
    run(6318.0, 6318.5)
    assert (len(said) == 2 and said[1] in sum(g.wave_lines.GREET, ())) if home else said == [], (home, said)
g._home = lambda: True                              # the door's lines with talk off too (always)
g._bye_said["t"] = 0.0
said.clear()
g._bye(0, 6400.0)                                   # English asked: English
assert len(said) == 1 and said[0] in [en for en, _ in dl.SINGLE_BYE], said
mouth.say, g._talk = real_mouth, real_talk
g._say = lambda lines, lang, always=False, bearing=None: said.append(lines[0][lang])
waver["w"] = None
fresh()
arm["at"] = "wave_start"
g._st.update(up=True, held=True, held_at=0.0, last_wave=0.0, owed=0)
g._home, g._idle, g._new_passer, g._mark_passed = real_home, real_idle2, real_new2, real_mark2
g._door_events.clear()
g._door_events.clear()
g._bye_said["t"] = 0.0
arm["at"] = "look"
done.clear()
said.clear()

# people behind the door's glass are not waved at as someone new in the room
g._seen["head"].update(t=time.time(), people=[(-20.0, 4.5, A, None, True), (10.0, 3.0, B, None, False)])
assert [p[0] for p in g._in_range(time.time())] == [10.0]
g._seen["head"].update(t=0.0, people=[])
g.DOOR = real_door

# keep alive on the way (Wave on, lumi.Patrol): due KEEP_QUIET_S after the last swing of any kind, not with someone by
# the arm; IDLE_SWINGS swings toward the nearest person at any distance, else the front, only with the hand up
g._st["any_wave"] = 2000.0
assert not g.keep_alive_due(2000.0 + g.KEEP_QUIET_S - 1)
assert g.keep_alive_due(2000.0 + g.KEEP_QUIET_S)
g._someone_within = lambda m: True
assert not g.keep_alive_due(2000.0 + g.KEEP_QUIET_S)
g._someone_within = lambda m: False
g.note_quiet_start(3000.0)
assert not g.keep_alive_due(3000.0 + 1) and g.keep_alive_due(3000.0 + g.KEEP_QUIET_S)
g.KEEP_ALIVE = False                                    # switched off (owner, 2026-12-09): never due
assert not g.keep_alive_due(3000.0 + g.KEEP_QUIET_S)
g.KEEP_ALIVE = True
real_any, g._nearest_any = g._nearest_any, (lambda now=None: 15.0)
arm["at"] = "look"
done.clear()
assert not g.keep_alive_wave() and done == []          # the hand is not up
arm["at"] = "wave_start"
assert g.keep_alive_wave() and done.count("swing") == g.IDLE_SWINGS, done
time.sleep(0.2)
assert "head +15" in done and done[-1] == "head +0" and g._st["any_wave"] > 3000.0, done
g._nearest_any = real_any
arm["at"] = "look"
done.clear()

# Lumi introduces itself once per person: the same person waving again (after NEW_WAVE_S) gets a hello, someone
# else an introduction, and the first person too once they were out of view for GONE_S
fresh()
waver["w"] = W(0.0)
run(600.0, 600.0)
waver["w"] = None
run(600.5, 600.0 + g.NEW_WAVE_S + 1)
waver["w"] = W(0.0)
run(607.0, 607.0)
waver["w"] = None
run(607.5, 607.0 + g.NEW_WAVE_S + 1)
waver["w"] = W(0.0, B)
run(614.0, 614.0)
assert [is_intro(l) for l in said] == [True, False, True], said
assert said[1] in sum(g.wave_lines.GREET, ()), said
for k in g._met.known:
    k.last_seen -= g.GONE_S + 1                     # both left the view
waver["w"] = None
run(614.5, 614.0 + g.NEW_WAVE_S + 1)
waver["w"] = W(0.0)
run(621.0, 621.0)
assert is_intro(said[-1]), said

# a drive's wave for people passing (Wave on): only with the hand up, a new person PASSER_MIN_M..PASSER_M away,
# nobody by the arm; each person once (_mark_passed after the swings, owner 2026-11-16)
near = {"m": None}
marked = []
waver["w"] = None
g._someone_within = lambda m: near["m"] is not None and near["m"] < m
real_new, g._new_passer = g._new_passer, lambda now=None: (20.0, near["m"], None, None) \
    if near["m"] is not None and g.PASSER_MIN_M <= near["m"] <= g.PASSER_M else None
real_mark, g._mark_passed = g._mark_passed, lambda now=None: marked.append(1)
assert (g.PASSER_MIN_M, g.PASSER_M, g.IDLE_CLEAR_M) == (0.8, 6.0, 0.8)
saved, arm["at"] = arm["at"], "wave_start"
done.clear()
assert not g.passer_wave() and not done              # nobody there
assert not g.passer_due()
near["m"] = 0.5
assert not g.passer_wave() and not done and not g.passer_due()   # someone right by the arm: no stop, no wave
near["m"] = 0.75
assert not g.passer_due()                            # within IDLE_CLEAR_M 0.8: no stop
near["m"] = 0.9
assert g.passer_due()                                # just over 0.8 m: a stop and a wave
near["m"] = g.PASSER_M + 0.5
assert not g.passer_due()                            # too far
near["m"] = 2.0
assert g.passer_wave() and done.count("swing") == g.IDLE_SWINGS and marked == [1]   # remembered as waved at
time.sleep(0.2)                                      # the head turns in the background
assert "head +20" in done and done[-1] == "head +0"  # to them, then ahead again for the drive
arm["at"], near["m"] = "look", 2.0
assert not g.passer_wave()                           # the hand is not up
arm["at"] = saved
done.clear()
g._mark_passed = real_mark
g._new_passer = real_new                             # the module's own again

# each person once: someone waved at is not new again while in view, and new again after GONE_S out of view
import numpy as np                                   # noqa: E402
from vision import reid                              # noqa: E402
img = np.zeros((200, 200, 3), np.uint8)
img[:, :100] = (200, 30, 30)
img[:, 100:] = (30, 200, 30)
red, green = reid.look(img, (0, 0, 100, 200)), reid.look(img, (100, 0, 200, 200))
g._passed.known = []
now = 1000.0
g._seen["head"].update(t=now, people=[(10.0, 2.0, red, None), (-30.0, 7.5, green, None)])
g._seen["torso"].update(t=0.0, people=[])
p = g._new_passer(now)
assert p is not None and p[1] == 2.0, p              # the one at 7.5 m is too far
g._mark_passed(now)
assert g._new_passer(now + 0.1) is None              # waved at: not new again
g._seen["head"].update(t=now + 3, people=[(5.0, 3.0, red, None), (0.0, 4.0, green, None)])
p = g._new_passer(now + 3)
assert p is not None and p[1] == 4.0, p              # the other one came near: new
g._mark_passed(now + 3)
g._seen["head"].update(t=now + 3 + g.GONE_S + 1, people=[(5.0, 3.0, red, None)])
assert g._new_passer(now + 3 + g.GONE_S + 1) is None       # back after GONE_S: still known (ROOM_GONE_S, 30 min)
g._seen["head"].update(t=now + 3 + g.ROOM_GONE_S + 1, people=[(5.0, 3.0, red, None)])
assert g._new_passer(now + 3 + g.ROOM_GONE_S + 1) is not None   # gone longer than ROOM_GONE_S: waved at again
g._seen["head"].update(t=0.0, people=[])
g._passed.known = []

# the hand held up, someone waves for a moment and stops: GREET_SWINGS swings all the same, then no more
fresh()
arm["at"] = "wave_start"
g._st.update(up=True, held=True, idle_at=1e9)
waver["w"] = W(10.0)
run(400.0, 400.0)
waver["w"] = None
run(400.5, 420.0)
assert done.count("swing") == g.GREET_SWINGS and g._st["owed"] == 0, done
arm["at"] = "look"
done.clear()

# on the charger with Welcome, the waving over: after HOLD_S the waist back to the front, the hand held; keep alive
# swings once KEEP_QUIET_S passed since that wave
fresh()
arm["at"] = "wave_start"
g._st.update(up=True, held=False, last_wave=600.0, people_wave=0.0, idle_at=0.0)
real_idle, g._idle = g._idle, (lambda: True)
real_any, g._nearest_any = g._nearest_any, (lambda now=None: None)   # never the live camera files
run(600.0 + g.HOLD_S + 0.5, 600.0 + g.HOLD_S + 2.0)
assert done == ["waist +0 look None"] and g._st["held"], done
g.KEEP_ALIVE = False                                    # switched off: the hand stays up, no swings for nobody
run(600.0 + g.KEEP_QUIET_S + 0.5, 600.0 + g.KEEP_QUIET_S + 2.0)
assert done == ["waist +0 look None"], done
g.KEEP_ALIVE = True
run(600.0 + g.KEEP_QUIET_S + 2.5, 600.0 + g.KEEP_QUIET_S + 4.0)
assert done[1:] == ["swing"] * g.IDLE_SWINGS, done
g._idle, g._nearest_any = real_idle, real_any
arm["at"] = "look"
done.clear()

# the base or the arm controller does not answer for a moment: tried again, the switch stays on; a stop switches it off
g.LINK_RETRY_S = 0.0
real_step = g.step
def no_answer(now):
    raise ConnectionRefusedError(111, "Connection refused")
g.step = no_answer
switch["on"] = True
g._tick(500.0)
assert switch["on"], switch
def stopped_step(now):
    raise g.motion.MotionError("stopped")
g.step = stopped_step
g._tick(501.0)
assert switch["on"] and g._arm_stopped(), switch
g.ARM_STOP_PATH.unlink()
g.step = real_step
switch["on"] = True
said.clear()
done.clear()

# the head rests toward the door on the charger (owner, 2026-12-11): its yaw at the door's middle (+ left), its pitch at
# the faces there; after a hello at the door it goes straight back there once the hello and its swings end (owner,
# 2026-12-11: never linger on them, they pass Lumi's side or go behind it); after a waver, with the waist; switched off, with the waist. DOOR None or off the charger: as before
real_door0, real_rest_deg0, real_aim0 = g.DOOR, g.DOOR_REST_DEG, g.DOOR_AIM   # these checks on the 2026-12-09 door
g.DOOR, g.DOOR_REST_DEG, g.DOOR_AIM = ((0.84, 3.63), (1.94, 1.61)), -27.9, None   # and a rest toward its middle (the
# charger's old place); the real one below
assert g.door_head() == (-27.9, 4.2), g.door_head()
assert g.door_head(10.0) == (-37.9, 4.2)            # the waist 10 deg left: the head that much more to the right
assert g.rest_head(False) == (0.0, head.HEAD_REST_PITCH) and g.rest_head(True) == (-27.9, 4.2)
assert g.rest_head() == (0.0, head.HEAD_REST_PITCH)  # start() not told the charger: as before
real_door, real_dock = g.DOOR, g._at_dock
g.DOOR = None
assert g.door_head() is None and g.rest_head(True) == (0.0, head.HEAD_REST_PITCH)
g.DOOR = real_door
g._at_dock = lambda: True
real_home3, real_new3, real_mark3, real_idle3 = g._home, g._new_passer, g._mark_passed, g._idle
g._home, g._new_passer, g._mark_passed, g._idle = (lambda: True), (lambda now=None: None), (lambda now=None: None), \
    (lambda: False)
g._someone_within = lambda m: False


def held_at_home():
    fresh()
    arm["at"] = "wave_start"
    g._st.update(up=True, held=True, held_at=0.0, last_wave=0.0, people_wave=0.0, idle_at=0.0, owed=0, bye=None,
                 head_out=0.0)


held_at_home()
arrive("in", 9000.0, -20.0, 2.5)
run(9000.5, 9002.0)
assert done == ["head -20"] + ["swing"] * g.IDLE_SWINGS + ["head -28"] and len(said) == 1, (done, said)
done.clear()                                        # back to the door at once (pitch 4.2, not the rest's -5) ...
for c in g.CAMERAS:                                 # ... though they are still in view, and not again
    g._seen[c].update(t=9010.0, people=[(-20.0, 2.0, A, None, False)])
run(9002.5, 9000.5 + g.HOLD_S + 5.0)
assert done == [], done
for c in g.CAMERAS:
    g._seen[c].update(t=0.0, people=[])
held_at_home()                                      # a welcome that asked them something: the head stays on them
g._spoke["asked"] = True                            # ASK_HOLD_S, then back (owner review, 2026-12-11)
arrive("in", 9050.0, -20.0, 2.5)
for c in g.CAMERAS:
    g._seen[c].update(t=9060.0, people=[(-20.0, 2.0, A, None, False)])
run(9050.5, 9051.0)
assert done == ["head -20"] + ["swing"] * g.IDLE_SWINGS, done
run(9051.5, 9051.0 + g.ASK_HOLD_S - 0.5)
assert "head -28" not in done, done
run(9051.0 + g.ASK_HOLD_S + 0.5, 9051.0 + g.ASK_HOLD_S + 1.0)
assert done[-1] == "head -28" and done.count("head -28") == 1, done
held_at_home()                                      # ... sooner when nobody is in view any more
g._spoke["asked"] = True
for c in g.CAMERAS:
    g._seen[c].update(t=9081.0, people=[])
arrive("in", 9070.0, -20.0, 2.5)
run(9070.5, 9071.0)
run(9071.0 + g.HEAD_BACK_GONE_S + 0.5, 9071.0 + g.HEAD_BACK_GONE_S + 1.0)
assert done[-1] == "head -28", done
g._spoke["asked"] = False
for c in g.CAMERAS:
    g._seen[c].update(t=0.0, people=[])
held_at_home()                                      # a goodbye: back at once too
arrive("out", 9100.0, -35.0, 2.5)
run(9100.5, 9101.0)
assert done == ["head -35"] + ["swing"] * g.IDLE_SWINGS + ["head -28"], done
# someone greeted in the room is not greeted again for ROOM_GONE_S (30 min) after they leave the view (owner,
# 2026-12-11; was 10 s), whatever reid.FORGET_S is
g._passed.known.clear()
g._passed.add(A, None, 9110.0)
assert g._passed.recall(A, None, 9110.0 + 1200.0) is not None and g._passed.recall(B, None, 9110.0 + 1200.0) is None
assert g._passed.recall(A, None, 9110.0 + 1200.0 + g.ROOM_GONE_S + 1.0) is None and g.ROOM_GONE_S == 1800.0
g._passed.known.clear()
# a passer-by at Lumi's side (in profile, close, walking past): no greeting at all, the head stays on the door
held_at_home()
side_walk = [(-1.0 + 0.4 * i, 0.6) for i in range(6)]            # right in front of the base, across
assert not any(room_walk(side_walk, [False] * 6, 9150.0))
t = walk(side_walk, 9150.0)
assert not came_in(t) and not left(t) and done == [] and said == [], (done, said)

fresh()                                             # a waver at home: after HOLD_S the waist to its rest, the head to
waver["w"] = W(30.0)                                # the door
run(9200.0, 9200.0)
waver["w"] = None
done.clear()
run(9200.5 + g.HOLD_S, 9200.5 + g.HOLD_S)
assert done == ["waist +0 look None", "head -28"], done
switch["on"] = False                                # switched off: the waist and the head to rest, the door's
done.clear()
g._st["up"] = True
run(9300.0, 9300.0)
assert done[:2] == ["waist +0 look None", "head -28"], done
switch["on"] = True
g.lower(0.0)                                        # a drive follows: the head ahead, not to the door
assert "head -28" not in done[2:], done

# with Welcome on the charger the waist rests toward the door too (start's rest: door_waist, within WAIST_MAX_DEG), so
# the torso camera faces it; the head then aims from there. After a waver, back there after HOLD_S; a refused rest
# turn (the arm's sweep, fetch._waist_to) leaves the head to aim at the door alone
assert g.door_waist() == -27.9
waist = {"at": 0.0, "refuse": False}
real_wto, real_wturn, real_rest = fetch._waist_to, fetch._waist_turn, g._rest


def waist_to(rel, in_place=False, look=None, **k):
    done.append(f"waist {rel:+.0f} look {look}")
    if waist["refuse"]:
        return False
    waist["at"] = rel
    return True


fetch._waist_to, fetch._waist_turn, g._rest = waist_to, (lambda: waist["at"]), g.door_waist
fresh()
waver["w"] = W(30.0)
run(9500.0, 9500.0)
assert "waist +30 look 30.0" in done and waist["at"] == 30.0, done   # faced them, within WAIST_MAX_DEG
waver["w"] = None
done.clear()
run(9500.5 + g.HOLD_S, 9500.5 + g.HOLD_S)
assert done == ["waist -28 look None", "head +0"] and waist["at"] == -27.9, done   # waist and head on the door
held_at_home()                                      # someone comes in: the head to them, then back at once
arrive("in", 9600.0, -20.0, 2.5)
run(9600.5, 9600.5)
assert done[0] == "head -20" and done[-1] == "head +0", done   # the waist rests there already: the head only
done.clear()
run(9601.0, 9600.5 + g.HOLD_S + 1.0)
assert done == [], done
fresh()                                             # the rest turn refused: the head aims at the door from where the
waver["w"] = W(30.0)                                # waist stands
run(9700.0, 9700.0)
waver["w"], waist["refuse"] = None, True
done.clear()
run(9700.5 + g.HOLD_S, 9700.5 + g.HOLD_S)
assert done == ["waist -28 look None", "head -30"] and g._st["waist_out"], done   # waist at +2.1: -27.9 - 2.1
waist.update(at=0.0, refuse=False)
fetch._waist_to, fetch._waist_turn, g._rest = real_wto, real_wturn, real_rest

# Lumi talks while it waves (owner, 2026-12-11): the sentence starts (in the background) before the first swing ends,
# and the swings go on while it is still said, TALK_SWINGS_MAX at most; for someone who waves, for the door's hello
import threading                                    # noqa: E402
from audio import mouth                             # noqa: E402
speech, spoke, locked = threading.Event(), [], []
real_mouth3, real_bg3, real_mp3 = mouth.say, g._bg, motion.move_path
mouth.say = lambda text, **k: spoke.append(text) or speech.wait(10)
g._bg = lambda fn, *a: threading.Thread(target=fn, args=a, daemon=True).start()
g._say = real_say


def talking_swing(moves, wait=True, queued=False):
    if len(moves) == 2 and queued:                  # a swing
        locked.append(g._speaking.locked())
        if len(locked) == ends["at"]:               # the sentence ends during this swing
            speech.set()
            while g._speaking.locked():
                time.sleep(0.01)
    move_path(moves, wait, queued)


motion.move_path = talking_swing
for case in ("door", "waver"):
    speech.clear()
    spoke.clear()
    locked.clear()
    if case == "door":
        ends = {"at": g.IDLE_SWINGS + 2}
        held_at_home()
        arrive("in", 9900.0, -20.0, 2.5)
        g._tick(9900.5)
    else:
        ends = {"at": g.GREET_SWINGS + 3}
        fresh()
        waver["w"] = W(30.0)
        g._tick(9950.0)
        waver["w"] = None
    assert len(spoke) == 1 and locked[0], (case, spoke, locked)        # talking when the first swing starts
    assert len(locked) == ends["at"] and all(locked[:-1]), (case, locked)   # swinging on while it is said, no more
speech.clear()
locked.clear()
ends = {"at": 999}                                  # a sentence that never ends: TALK_SWINGS_MAX swings at most
held_at_home()
arrive("in", 9990.0, -20.0, 2.5)
g._tick(9990.5)
assert len(locked) == g.TALK_SWINGS_MAX, locked
speech.set()
while g._speaking.locked():
    time.sleep(0.01)
speech.clear()                                      # a sentence the voice takes long over (estimated from its
locked.clear()                                      # syllables): the swings last as long, never ending before it
real_rate, g.door_lines.SYLLABLES_PER_S = g.door_lines.SYLLABLES_PER_S, 1.0
held_at_home()
arrive("in", 9995.0, -20.0, 2.5)
g._tick(9995.5)
est = g.door_lines.speech_s(spoke[-1]) + g.SYNTH_S
assert g.TALK_SWINGS_MAX < len(locked) <= math.ceil(est / g.SWING_S) + 1 and est > g.TALK_SWINGS_MAX * g.SWING_S, \
    (len(locked), est)
g.door_lines.SYLLABLES_PER_S = real_rate
speech.set()
while g._speaking.locked():
    time.sleep(0.01)
mouth.say, g._bg, motion.move_path = real_mouth3, real_bg3, real_mp3
g._say = lambda lines, lang, always=False, bearing=None: said.append(lines[0][lang])

g.DOOR = None                                       # no door: the head stays on them, as before
held_at_home()
arrive("in", 9400.0, -20.0, 2.5)
run(9400.5, 9400.5 + g.HOLD_S + 2.0)
assert done[0] == "head -20" and not any(d.startswith("head") for d in done[1:]), done
g.DOOR, g._at_dock = real_door, real_dock
g._home, g._new_passer, g._mark_passed, g._idle = real_home3, real_new3, real_mark3, real_idle3
g._door_events.clear()
arm["at"] = "look"
fresh()
g._st.update(up=False, held=False, head_out=0.0)
g.DOOR, g.DOOR_REST_DEG, g.DOOR_AIM = real_door0, real_rest_deg0, real_aim0

# the charger moved (2026-12-17): the waist rests where the owner turned it, toward the door (DOOR_REST_DEG), the head
# the rest of the way to its middle. That rest is the right-hand limit of every turn to people there; to the left the
# waist turns as far as they need (WAIST_LEFT_DEG); off the charger within WAIST_MAX_DEG of the front as before. After
# a waver it goes straight back (HOME_HOLD_S, not HOLD_S)
assert g.door_waist() == g.DOOR_REST_DEG == -60.8 and abs(g.door_bearing() - g.DOOR_REST_DEG) < 12.0
assert g.door_head(g.DOOR_REST_DEG) == (-9.4, 4.5), g.door_head(g.DOOR_REST_DEG)
real_rest4, real_wto4, real_wturn4 = g._rest, fetch._waist_to, fetch._waist_turn
waist = {"at": -60.8}


def waist_to4(rel, in_place=False, look=None, **k):
    done.append(f"waist {rel:+.1f} look {look}")
    waist["at"] = rel
    return True


fetch._waist_to, fetch._waist_turn, g._rest = waist_to4, (lambda: waist["at"]), g.door_waist
assert g._waist_span() == (-60.8, g.WAIST_LEFT_DEG) and g._hold_s() == g.HOME_HOLD_S < g.HOLD_S
for start, bearing, want in ((-60.8, -30.0, ["head -30"]),             # right of the rest: the head only
                             (-40.0, -45.0, ["waist -60.8 look -45.0"]),   # back to the rest at most, the head on
                             (-60.8, 50.0, ["waist -10.8 look 50.0"]),     # left: as far as they need
                             (100.0, 60.0, ["waist +120.0 look 60.0"])):   # up to WAIST_LEFT_DEG
    done.clear()
    waist["at"] = start
    g._face(bearing)
    assert done == want, (start, bearing, done)
    assert g._waist_span()[0] <= waist["at"] <= g._waist_span()[1]
g._rest = lambda: 0.0                                # off the charger: the front, +-WAIST_MAX_DEG, HOLD_S
assert g._waist_span() == (-g.WAIST_MAX_DEG, g.WAIST_MAX_DEG) and g._hold_s() == g.HOLD_S
waist["at"] = 0.0
done.clear()
g._face(-50.0)
assert done == ["waist -30.0 look -50.0"], done
g._rest = g.door_waist                               # a waver at home: straight back to the door rest after HOME_HOLD_S
real_dock4, g._at_dock = g._at_dock, (lambda: True)
fresh()
waist["at"] = -60.8
waver["w"] = W(40.0)
run(9800.0, 9800.0)
assert "waist -20.8 look 40.0" in done and waist["at"] == -20.8, done
waver["w"] = None
done.clear()
run(9800.5, 9800.0 + g.HOME_HOLD_S - 0.5)
assert not any(d.startswith("waist") for d in done), done   # not before HOME_HOLD_S
run(9800.0 + g.HOME_HOLD_S + 0.5, 9800.0 + g.HOME_HOLD_S + 0.5)
moved = [d for d in done if d != "swing"]           # (the swings go on WAVE_GAP_S after the last wave)
assert moved[0] == "waist -60.8 look None" and waist["at"] == -60.8 and done[-1] == "head -9", done

# someone waving from the side at home goes on waving (live, 2026-12-17): the body stays on them past HOME_HOLD_S,
# also while the cameras need a moment after the turn (a slow turn: it took 2.5 s), with a different line each time;
# when they stop it goes back to the door rest HOME_HOLD_S later
fresh()
waist["at"] = -60.8
said_fake = g._say
g._say = lambda lines, lang, always=False, bearing=None: said.append(g._pick(lines)[lang]) or True


def slow_waist_to(rel, in_place=False, look=None, **k):
    time.sleep(2.5)
    return waist_to4(rel, in_place, look)


fetch._waist_to = slow_waist_to
waver["w"] = W(40.0)
run(9900.0, 9900.0)                                 # the greeting and the turn (2.5 s)
assert "waist -20.8 look 40.0" in done, done
fetch._waist_to = waist_to4
waver["w"] = None                                   # the cameras see no wave yet after the turn
run(9900.0 + 2.5 + 0.5, 9900.0 + 2.5 + g.HOME_HOLD_S - 0.5)
assert "waist -60.8 look None" not in done, done
t = 9904.5
while t < 9940.0:                                   # waving on in front of it now, seen with gaps under HOME_HOLD_S
    waver["w"] = W(5.0) if t % 1.5 < 0.5 else None
    g._tick(t)
    t += 0.5
assert "waist -60.8 look None" not in done and waist["at"] == -20.8, done   # still turned to them
assert len(said) >= 3 and all(a != b for a, b in zip(said, said[1:])), said  # replies, never the same twice running
last = max(x for x in [9904.5 + 0.5 * i for i in range(80)] if x < 9940.0 and x % 1.5 < 0.5)
waver["w"] = None
run(9940.0, last + g.HOME_HOLD_S)
assert "waist -60.8 look None" not in done, done   # not before HOME_HOLD_S after the last wave
run(last + g.HOME_HOLD_S + 0.5, last + g.HOME_HOLD_S + 0.5)
assert "waist -60.8 look None" in done and waist["at"] == -60.8, done
for _ in range(50):                                 # the line picker: never the same line twice in a row
    a, b = g._pick(g.wave_lines.GENTLE_A), g._pick(g.wave_lines.GENTLE_A)
    assert a != b
g._say = said_fake
fetch._waist_to, fetch._waist_turn, g._rest, g._at_dock = real_wto4, real_wturn4, real_rest4, real_dock4
fresh()
g._st.update(up=False, held=False, head_out=0.0)

# a hand at the head (scratching, a phone at the ear) is not a raised hand; the same hand held out to the side is
import numpy as np                                  # noqa: E402
import cv2                                          # noqa: E402
kp = np.zeros((17, 3))
for name, xy in (("nose", (640, 200)), ("left_eye", (650, 190)), ("right_eye", (630, 190)), ("left_shoulder", (700, 320)),
                 ("right_shoulder", (580, 320)), ("right_elbow", (560, 260)), ("right_wrist", (600, 210))):
    kp[g.pose.K[name]] = (*xy, 1.0)
assert waving._hand(kp) is None                     # palm at (620, 185): beside the eye
kp[g.pose.K["right_wrist"]] = (480, 200, 1.0)
kp[g.pose.K["right_elbow"]] = (520, 280, 1.0)
assert waving._hand(kp) is not None                 # palm at (460, 160): out to the side

# false wavers (live, 2026-12-17: Lumi greeted and swung at nobody every 10-20 s with Welcome on): the pose net's
# "person" on the leaflet rack by the door (shoulders 2-9 px apart at 4.7 m) whose hand box only had the camera's
# noise (+-0.1 px a frame) was "waving", since the swing threshold shrank with the shoulders; and one short blip of
# flips started a wave. Now: never a waver that narrow, never noise, and only a wave that goes on (SUSTAIN_S)
def _frames(shifts, seed=7):
    """Grey half-size frames of a smooth random texture, each moved sideways by `shifts` px from the first."""
    rng = np.random.default_rng(seed)
    tex = cv2.GaussianBlur(rng.integers(0, 255, (360, 640)).astype(np.float32), (0, 0), 3)
    tex = cv2.normalize(tex, None, 0, 255, cv2.NORM_MINMAX)
    return [cv2.warpAffine(tex, np.float32([[1, 0, dx], [0, 1, 0]]), (640, 360),
                           borderMode=cv2.BORDER_REFLECT).astype(np.uint8) for dx in shifts]


def _person(shoulder_px):
    """A person with the right hand raised out to the side, the shoulders `shoulder_px` apart (full size)."""
    kp = np.zeros((17, 3))
    for name, xy in (("nose", (640, 200)), ("left_eye", (650, 190)), ("right_eye", (630, 190)),
                     ("left_shoulder", (640 + shoulder_px / 2, 320)), ("right_shoulder", (640 - shoulder_px / 2, 320)),
                     ("right_elbow", (520, 280)), ("right_wrist", (480, 200))):
        kp[g.pose.K[name]] = (*xy, 1.0)
    return {"box": (440, 150, 760, 700), "score": 0.45, "kp": kp}


def _waving(shoulder_px, shifts, fps=10.0):
    """Per frame: the person counts as waving (waving.Watcher) in frames moved by `shifts`."""
    w = waving.Watcher()
    return [any(v for _, v in w.update(i / fps, f, [_person(shoulder_px)])) for i, f in enumerate(_frames(shifts))]


jitter = [0.12 * (-1) ** i for i in range(40)]                   # the rack: 0.12 px of noise back and forth, 4 s
assert not any(_waving(6, jitter)), "a 6 px wide 'person' with noise only is no waver"
assert not any(_waving(120, jitter)), "noise is no wave, however near"
blip = [2.0 * (-1) ** i for i in range(4)] + [0.0] * 30        # 0.4 s of swings, then still
assert not any(_waving(120, blip)), "a blip is no wave"
wave_on = [3.0 * (-1) ** i for i in range(30)]                  # a real wave: 3 px back and forth for 3 s
r = _waving(120, wave_on)
first = r.index(True) if True in r else None                    # found once it went on SUSTAIN_S, then all along
assert first is not None and waving.SUSTAIN_S * 10 <= first <= (waving.SUSTAIN_S + 0.5) * 10 and all(r[first:]), r
real_person = _person                                           # someone right by the camera, the raised hand
_person = lambda px: {**real_person(px), "kp": real_person(px)["kp"] - [0, 190, 0]}   # above the frame (live,
assert not any(_waving(120, wave_on)), "a palm out of the frame is no wave"           # 2026-12-17): their body moves
_person = real_person

# the detector on the recordings: every wave found, nothing else ever counts as waving
DATA = Path(__file__).parent / "data" / "waves"
if DATA.exists():
    for f in sorted(p for p in DATA.iterdir() if p.is_dir()):
        r = waving.run_recording(f)
        seen = [any(w) for _, w in r]
        if f.name.startswith("no_"):
            assert not any(seen), f.name
        else:
            first = next(t - r[0][0] for (t, _), s in zip(r, seen) if s)
            assert first < 2.0, (f.name, first)                # found within 2 s
            if f.name != "pause_2m":                           # (it stops waving half way)
                assert sum(seen) > 0.75 * len(seen), (f.name, sum(seen), len(seen))
    for name in ("right_3m", "left_3m"):                       # the same waves shrunk to 10 m: still found
        w, n, hit, k = waving.Watcher(), 0, 0, 3 / 10
        for line in open(DATA / f"{name}.jsonl"):
            d = json.loads(line)
            gray = cv2.imread(str(DATA / name / f"{d['n']:04d}.jpg"), cv2.IMREAD_GRAYSCALE)
            far = np.full_like(gray, 128)
            small = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            far[:small.shape[0], :small.shape[1]] = small
            n += 1
            hit += any(v for _, v in w.update(d["t"], far, [{**p, "kp": np.array(p["kp"]) * [k, k, 1]}
                                                            for p in d["people"]]))
        assert hit > 0.75 * n, (name, hit, n)
    r = waving.run_recording(DATA / "pause_2m")                # stopped at ~6 s: no longer waving 2.5 s later
    assert not any(any(w) for t, w in r if t - r[0][0] > 8.5)
else:
    print("(no recordings here: detector not checked)")

# every greeting says in the log what was said, or why nothing was (owner, 2026-12-11: waves with no words)
logs, real_log, real_talk, real_msay, fake_say = [], g.log, g._talk, mouth.say, g._say
g.log, mouth.say = (lambda *a: logs.append(" ".join(map(str, a)))), (lambda *a, **k: None)
g._talk, g._say = (lambda: False), real_say
assert g._say(g.wave_lines.ROOM, 1, True) and logs[-1][len("said: '"):-1] in [ko for _, ko in g.wave_lines.ROOM], logs
assert not g._say(g.wave_lines.LONG, 1) and logs[-1].startswith("skipped: ") and "talk is off" in logs[-1], logs
g._speaking.acquire()
assert not g._say(g.wave_lines.ROOM, 1, True) and "still saying" in logs[-1], logs
g._speaking.release()
g.log, g._talk, mouth.say, g._say = real_log, real_talk, real_msay, fake_say

# wave episodes (owner, 2026-12-17): a start greets ("안녕하세요..."); waving on gets no second hello but a gentle word
# now and then (GENTLE_EVERY_S, never the same twice running) and swings back to back; a stop (unseen longer than
# WAVE_GAP_S) stops the swings; waving again after NEW_WAVE_S is a new episode and greets again
real_home5, real_talk5, real_rest5, fake_say5 = g._home, g._talk, g._rest, g._say
g._home, g._talk, g._rest = (lambda: True), (lambda: True), (lambda: 0.0)
g._say = lambda lines, lang, always=False, bearing=None: said.append(g._pick(lines)[lang]) or True
fresh()
arm["at"] = "wave_start"
g._st.update(up=True, held=True, owed=0)
greets = {ko for _, ko in g.wave_lines.INTRO + g.wave_lines.GREET}
gentle = {ko for _, ko in g.wave_lines.GENTLE}
waver["w"] = W(5.0)
run(7000.0, 7000.0)                                 # 1. a start: a hello
assert len(said) == 1 and said[0].startswith("안녕하세요") and not said[0].endswith("?"), said
t, sent = 7000.5, []
while t <= 7030.0:                                  # 2. waving on for 30 s, seen with short gaps
    waver["w"] = W(5.0) if t % 1.0 < 0.5 else None
    done.clear()
    g._tick(t)
    sent += [t] * done.count("swing")
    t += 0.5
assert len(sent) >= 30.0 / g.SWING_S - 1 and max(b - a for a, b in zip(sent, sent[1:])) <= g.SWING_S, sent  # no break
words = said[1:]
assert not set(words) & greets and set(words) <= gentle, words                 # no second hello: gentle words
assert 30.0 / g.GENTLE_EVERY_S - 1 <= len(words) <= 30.0 / 6.0 and all(a != b for a, b in zip(words, words[1:])), words
waver["w"] = None                                   # 3. they stop: no swing after WAVE_GAP_S
done.clear()
run(7030.0 + g.WAVE_GAP_S + 0.5, 7030.0 + g.NEW_WAVE_S - 0.5)
assert "swing" not in done and len(said) == 1 + len(words), (done, said)
waver["w"] = W(5.0)                                 # 4. waving again after NEW_WAVE_S: a hello again, swings again
done.clear()
run(7030.0 + g.NEW_WAVE_S + 0.5, 7030.0 + g.NEW_WAVE_S + 1.5)
assert (said[-1] in greets or is_intro(said[-1])) and said[-1].startswith("안녕하세요") and len(said) == 2 + len(words), said
assert "swing" in done, done
waver["w"] = None
g._home, g._talk, g._rest, g._say = real_home5, real_talk5, real_rest5, fake_say5

print("wave greeting: ok")

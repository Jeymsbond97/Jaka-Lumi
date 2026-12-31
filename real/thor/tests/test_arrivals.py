"""Self-check of the staff's morning greeting at the door (tasks/wave_greet.py _arrival_voice): each person once, one line
for several, nothing outside the hours, the usual welcome then. No robot, no sound: python tests/test_arrivals.py"""
import datetime
import time

import no_robot                                     # noqa: F401  any connection to the robot fails the test

from tasks import morning, wave_greet as g

T = datetime.datetime
s = dict(morning.DEFAULT)
assert morning.arriving(T(2026, 12, 29, 8, 30), s) and morning.arriving(T(2026, 12, 29, 9, 29, 59), s)
assert not morning.arriving(T(2026, 12, 29, 8, 29, 59), s) and not morning.arriving(T(2026, 12, 29, 9, 30), s)
assert not morning.arriving(T(2027, 1, 2, 9, 0), s) and not morning.arriving(T(2026, 12, 29, 9, 0), {**s, "arrive_on": False})
A = morning.ARRIVE
assert morning.arrive_lines(T(2026, 12, 28, 9), 1) is A["monday"] and morning.arrive_lines(T(2027, 1, 1, 9), 1) is A["friday"]
assert morning.arrive_lines(T(2026, 12, 29, 9), 1) is A["day"] and morning.arrive_lines(T(2026, 12, 28, 9), 2) is A["group"]
every = [ko for v in A.values() for _, ko in v]
assert not any("루미" in x or "어제" in x for x in every) and not any("쉬셨" in x for x in every)

# the door as the head camera has it: its middle is a door, someone 1 m on Lumi's side is in, the shelf beside it is not
assert abs(g._door_side((1.2, 2.31))[0]) < 0.05 and g._door_side((1.2, 1.2))[0] > g.DOOR_IN_M

said = []
g._say = lambda lines, lang, always=False, bearing=None: said.append((lines, lang, always))
g.log = lambda *a: None
g._on = lambda: False                               # every switch off
g._arrive = g._arrive_here = lambda: True
hours = {"on": True}
g.morning.arriving = lambda now, s: hours["on"]
t = [time.time()]


waves = []
real_swings, g._bg = g._arrival_swings, lambda fn, *a: fn(*a)
g._arrival_swings = lambda bearing, now: waves.append(bearing)


def person(*look, face=None):
    return {"look": look, "face": face}


FACE_A, FACE_B = [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]
g.reid.same = lambda a, b: 1.0 if a == b else 0.0   # the same clothes or not
g.reid.blend = lambda a, b: b
g.reid.blend_face = lambda a, b: b if b is not None else a


def cross(kind, *people):
    said.clear()
    g._door_events.clear()
    g._arriving_now["t"] = 0.0
    t[0] += 60.0
    for p in people:
        g._door_events.append({"kind": kind, "t": t[0], "bearing": -20.0, "d": 2.0, "spot": None, "cam": "head",
                               "said": False, "twin": False, "track": {**p, "t": t[0]}})
    g._door_voice(t[0] + 1.0)
    return [x[0] for x in said]


day = morning.arrive_lines(datetime.datetime.fromtimestamp(t[0]), 1)
a, b = person("black", face=FACE_A), person("black", face=FACE_B)
assert cross("in", a) == [day] and said[0][1:] == (1, True)          # Korean, with the switches off
assert cross("in", b) == [day]                                       # like clothes, another face
assert cross("out", a) == [] and cross("in", a) == []                # back again: nothing
assert cross("in", person("grey")) == [day] and cross("in", person("grey")) == [day]   # clothes alone, nobody left
assert cross("out", person("grey")) == [] and cross("in", person("grey")) == [day]     # like clothes are not the same person
assert cross("in", person("red"), person("blue")) == [A["group"]]
assert cross("in", person("red", face=[-1.0, -1.0, 0.0]), a) == [day]      # one new, one known: the new one
assert cross("in", person(None) | {"look": None}) == [day]           # nobody to compare: greeted
assert cross("out", a) == [] and cross("in", person("black", face=[0.35, 0.0, 0.9367])) == [day]   # a face only somewhat alike
n = len(waves)
assert n == 9 and set(waves) == {-20.0}                              # one wave with every hello, none without
hours["on"] = False
assert cross("in", person("green")) == []                            # outside the hours, switches off
hours["on"] = True
g._arrive = lambda: False
assert cross("in", person("white")) == []                            # driving, off the charger, a task
assert len(waves) == n
hours["on"], welcomed = False, []
g._door_ok, g._door_welcome, g._mark_passed = lambda: True, lambda ins, now: welcomed.append(len(ins)), lambda: None
cross("in", person("pink"))
assert welcomed == [1]                                               # as before with Welcome on

# ---------- the wave itself ----------
did, near, arm_at, stops = [], [False], ["wave_start"], []
g._on, g._talking = (lambda: False), (lambda: False)
g._too_close, g._someone_within = (lambda: False), (lambda m: near[0])
g._head_to, g._head_home = (lambda b: did.append(("head", b))), (lambda: did.append("door"))
g.arm_route.where, g.motion.stop = (lambda: arm_at[0]), (lambda: stops.append(1))
free = [True]
g.ARRIVAL_WAIT_S = 0.5
g._arrive = lambda: free[0]
g._swing = lambda: did.append("swing")


def swings(now=1.7e9):
    did.clear()
    real_swings(-20.0, now)
    assert not g._busy.is_set() and (not did or did[-1] == "door")   # the head back to the door, the arm given back
    return did.count("swing")


assert swings() == g.GREET_SWINGS and did[0] == ("head", -20.0)
free[0] = False
assert swings() == 0                                                 # not at home on the charger, or busy
free[0], near[0] = True, True
assert swings() == 0                                                 # someone by the arm
past = time.time() + 0.3                                             # passing close by: the hand waits, then waves in full
g._someone_within = lambda m: time.time() < past
g._too_close = lambda: time.time() < past                            # really close while it only waits: no STOP
assert swings() == g.GREET_SWINGS and not stops
g._someone_within, g._too_close = (lambda m: near[0]), (lambda: False)
near[0], arm_at[0] = False, "look"
assert swings() == 0                                                 # the hand not up
arm_at[0] = "wave_start"


def leaves():
    did.append("swing")
    free[0] = False


g._swing = leaves
assert swings() == 1                                                 # leaves home in between: no further swing
free[0] = True


def broken():
    raise g.motion.MotionError("stopped")


g._swing, g._st["close_stop"] = broken, time.time()
swings()
g._swing = lambda: did.append("swing")
assert swings() == g.GREET_SWINGS                                    # stopped for someone close: the next one is waved at
g._swing, g._st["close_stop"] = broken, 0.0
swings()
g._swing = lambda: did.append("swing")
assert swings() == 0 and swings(1.7e9 + 86400) == g.GREET_SWINGS     # STOP: words only that day
print("arrivals: ok")

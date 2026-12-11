"""manipulation/flower.py without the robot: the grasp choice with the offline kinematics (fingers across the stalk,
the offer head up, nothing under the table), the words (thank you in English and Korean only while offering, the
spoken command), and whole runs of FlowerSkill with a stand-in arm, gripper, cameras, body and voice: a drop while
lifting, the rose put back on the table, nobody there, a Korean thank you, no release without one, STOP mid-way.
Run: .venv/bin/python -m pytest tests/test_flower_skill.py -q"""
import json
import math
import re
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from manipulation import flower, skills             # noqa: E402
from robot import kinematics, motion                # noqa: E402
from vision import calib                            # noqa: E402
from vision import flower as vision_flower           # noqa: E402  its LOOK_JOINTS suit the wrist calibration

TABLE = -324.0
PLANE = (np.array([125.0, 350.0, TABLE]), np.array([0.0, 0.0, 1.0]))
HOME = motion.poses()[skills.home()]
TMP = Path(tempfile.mkdtemp())


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    flower.TABLE_FILE = TMP / "flower_table.json"
    flower.TABLE_FILE.write_text(json.dumps({"point": PLANE[0].tolist(), "normal": PLANE[1].tolist()}))
    if not flower.WRIST_CALIB.exists():          # the calibration of 2026-12-09 (PLAN.md), for a copy without it
        cal = TMP / "wrist.json"
        X = [[0.6988, 0.6800, 0.2219, -42.99], [-0.7152, 0.6676, 0.2068, -45.82], [-0.0075, -0.3033, 0.9529, 58.76],
             [0, 0, 0, 1]]
        cal.write_text(json.dumps({"K": [[939, 0, 678], [0, 939, 377], [0, 0, 1]], "T_flange_cam": X,
                                   "size": [1280, 720]}))
        monkeypatch.setattr(flower, "WRIST_CALIB", cal)
    monkeypatch.setattr(flower, "FIRST_TEST", False, raising=False)   # its own tests below
    monkeypatch.setattr(flower, "SETTLE_S", 0.0)
    monkeypatch.setattr(flower, "GRIP_SETTLE_S", 0.0, raising=False)
    monkeypatch.setattr(flower, "LOOK_EVERY_S", 0.0)
    monkeypatch.setattr(flower, "HEAR_S", 0.0)
    monkeypatch.setattr(flower, "PERSON_EVERY_S", 0.0)
    monkeypatch.setattr(flower, "look_poses", lambda plane, start: [])    # the torso camera sees it in these runs
    monkeypatch.setattr(flower.Robot, "read_body", lambda self: list(flower.BODY_REST))   # no body controller here
    monkeypatch.setattr(flower, "body_state", list(flower.BODY_REST))
    skills._cancel.clear()
    yield
    skills._cancel.clear()


def rose(free, head):
    return flower.Rose(np.array([*free, TABLE + 2.0]), np.array([*head, TABLE + 2.0]))


_plans = {}
_real_choose = flower.choose_grasp


def cached_choose(r, plane=None, start=None, max_along=None):
    """choose_grasp once per rose and start (it takes seconds with the offline kinematics)."""
    key = (tuple(np.round(r.free[:2])), tuple(np.round(r.head[:2])), tuple(np.round(start if start is not None else HOME)),
           max_along)
    if key not in _plans:
        _plans[key] = _real_choose(r, plane, start, max_along=max_along)
    p = _plans[key]
    if isinstance(p, flower.GraspPlan):       # the skill corrects a plan in place: hand out a copy
        import copy
        return copy.deepcopy(p)
    return p


NEAR = rose((40.0, 340.0), (480.0, 340.0))           # free end left, head to the right, in the near zone


# ---------- the grasp choice ----------
def test_near_rose_grasp_and_offer_head_up():
    p = cached_choose(NEAR, PLANE, HOME)
    assert isinstance(p, flower.GraspPlan)
    assert flower.GRIP_MM[0] <= p.along <= flower.GRIP_MM[1]
    R = calib.rpy_matrix(*p.pose("grasp")[3:])
    assert abs((R @ flower.Z_F)[2] + 1.0) < 1e-6 or p.lean       # fingers straight down (or leaned when needed)
    assert abs(float((R @ flower.J_F) @ NEAR.direction)) < 1e-6   # the jaws close across the stalk
    tips = flower.tips_of(p.pose("grasp"))
    assert TABLE + flower.TIP_CLEAR_MM - 0.01 <= tips[2] <= TABLE + flower.TIP_CLEAR_MM + 3.0   # never into the table
    assert np.linalg.norm(tips[:2] - NEAR.at(p.along)) < 1e-6
    Ro = calib.rpy_matrix(*p.offer[0][3:])
    assert (Ro @ p.held.hf)[2] > 0.99                            # held head up
    _, head, top = p.held.points(Ro, np.array(p.offer[0][:3]))
    free, _, _ = p.held.points(Ro, np.array(p.offer[0][:3]))
    assert top[2] > head[2] > free[2] > TABLE + flower.TAIL_CLEAR_MM
    for name in ("align", "hover", "grasp", "lift", "raise"):
        motion.check(p.joints[name])                              # inside the joint limits
    rows = skills.ik_chain(p.way[1:], p.joints["align"])
    assert not rows[-1][3]


def test_both_directions_and_other_turns():
    for r in (rose((480.0, 340.0), (40.0, 340.0)), rose((120.0, 290.0), (120.0, 730.0)),
              rose((200.0, 300.0), (-111.0, 611.0))):
        p = cached_choose(r, PLANE, HOME)
        assert isinstance(p, flower.GraspPlan), r
        Ro = calib.rpy_matrix(*p.offer[0][3:])
        assert (Ro @ p.held.hf)[2] > 0.99
        assert abs(float((calib.rpy_matrix(*p.pose("grasp")[3:]) @ flower.J_F) @ r.direction)) < 1e-6


def test_far_rose_cannot_be_picked():
    assert flower.choose_grasp(rose((100.0, 950.0), (100.0, 1390.0)), PLANE, HOME) is None


def test_regrasp_when_no_offer(monkeypatch):
    real = flower._offer
    far = rose((150.0, 320.0), (150.0, 760.0))

    def offer(held, j_from, plane, why=None):            # the rose as it lies now can't be held out upright
        tips = flower.tips_of(kinematics.pose(j_from))
        if abs(tips[0] - 150.0) < 1.0:
            return None
        return real(held, j_from, plane, why)
    monkeypatch.setattr(flower, "_offer", offer)
    monkeypatch.setattr(flower, "REGRASP_S", 120.0)
    p = flower.choose_grasp(far, PLANE, HOME)
    assert isinstance(p, flower.Regrasp)
    (x0, x1), (y0, y1) = flower.ZONE
    assert x0 <= p.place[0] <= x1 and y0 <= p.place[1] <= y1
    laid = flower._laid(p.pick, p.place, p.u)
    assert flower._on_table(laid)
    assert flower.tips_of(dict(p.way)["down"])[2] >= TABLE + flower.TIP_CLEAR_MM


def test_plane_and_table_z():
    pt, n = flower.plane_from([[0, 300, -320.0], [200, 300, -320.0], [0, 500, -312.8]])
    assert n[2] > 0
    assert abs(flower.table_z(100, 400, (pt, n)) - (-316.4)) < 0.01


def test_as_rose_needs_the_head_side():
    est = {"free_end": [0, 300, -322], "head_end": [0, 740, -322], "oriented": True, "confidence": 0.9}
    assert flower.as_rose(est).length == pytest.approx(440.0)
    assert flower.as_rose({**est, "oriented": False}) is None


# ---------- the words ----------
@pytest.mark.parametrize("text", ["Thank you!", "thanks Lumi", "Oh, thank you so much", "고마워요", "감사합니다",
                                  "고맙습니다 루미야", "땡큐"])
def test_thanks(text):
    assert flower.is_thanks(text)


@pytest.mark.parametrize("text", ["no thanks", "No, thank you.", "hello", "괜찮아요 감사합니다", "rahmat", "спасибо",
                                  "thanks for watching", ""])
def test_not_thanks(text):
    assert not flower.is_thanks(text)


@pytest.mark.parametrize("text", ["give me the flower", "Lumi, give me the rose please", "can I have the flower?",
                                  "hand me a rose", "꽃 줘", "장미 주세요", "꽃 좀 주세요", "루미야 꽃 줄래?"])
def test_order(text):
    assert flower.is_order(text)


@pytest.mark.parametrize("text", ["don't give me the flower", "what a nice flower", "꽃 주지 마", "the rose is red",
                                  "give me the cup"])
def test_not_order(text):
    assert not flower.is_order(text)


def test_heard_only_while_offering():
    flower._running.set()
    try:
        flower.state["phase"] = "picking"
        assert not flower.heard("thank you")             # a plain thanks elsewhere: small talk, nothing opens
        flower.state["phase"] = "waiting_thanks"
        assert not flower.heard("hello")
        assert flower.heard("감사합니다")
        assert flower.wait_heard(0.1) == "감사합니다"
    finally:
        flower._running.clear()
        flower.state["phase"] = "looking"
    assert not flower.heard("thank you")


# ---------- whole runs with stand-ins ----------
class World:
    """The table, the rose and the person."""

    def __init__(self, r, people=None, drop_on_lift=0, fall_on_release=0, put_back=None, miss_stalk_mm=0.0):
        self.rose, self.held = r, False
        self.people = list(people or [])                 # person() answers in turn; the last one stays
        self.drop_on_lift, self.fall_on_release = drop_on_lift, fall_on_release
        self.put_back = put_back                         # a rose laid on the table again after the first given ...
        self.put_back_in = 2                             # ... seen at this many looks after it (not at the check)
        self.miss = miss_stalk_mm
        self.given = 0
        self.torso_sees, self.look_joints, self.no_depth = True, None, False
        self.unsure = False                              # in_hand() can't tell
        self.stalk_shift = None                          # mm the wrist camera's stalk line moves at each look
        self.stalk_reads = 0
        self.drop_at_offer = 0                           # slips out on the way up to the offer
        self.on_close = None                             # called at every close (a test's hook)
        self.grip_max_mm = None                          # the stalk is held only with the tips at most this high
        self.unoriented = False                          # the wrist sees the stalk only, not which end is the head
        self.head_torso = False                          # the torso picture shows the head
        self.head_wrist_mm = None                        # the wrist picture shows it with the flange this near it
        self.tilted_below_mm = None                      # held, but in_hand() says no below this tip height
        self.tips_z = 0.0
        self.wrist_sees = True                           # the wrist camera finds the rose
        self.moved_at = None                             # (n, rose): the person moves it at the n-th torso look
        self.moved_after_waits = None                    # (n, rose): ... at the n-th wrist picture while waiting
        self.leaf_mm = None                              # leaves start this far from the free end
        self.head_up = None                              # the torso camera sees the held head up at the offer
        self.swapped = False                             # the cameras' estimates have the ends swapped
        self.grip = None                                 # (flange R, tips, unit to the true head, mm to its middle)
        self.gap_err = None                              # mm the real finger gap's centre lies along the jaw axis from
                                                         # TIP (the wrist camera sees it); None: the camera sees no gap
        self.wrist_shift = None                          # mm (x, y) the wrist camera's estimate is off (a biased look)


class FakeRobot:
    def __init__(self, world, heard=(), stop_after=None):
        world.robot = self
        self.w, self.j = world, list(HOME)
        self.heard = list(heard)
        self.stop_after = stop_after                     # (kind, n): STOP at the n-th call of that kind
        self.calls, self.said, self.opens_offering = [], [], 0
        self.counts = {}
        self.gripper = None                              # unknown until the first open
        self.open_at = []                                # (phase, tips z) at every open
        self.close_z = []                                # tips over the table at every close
        self.joint_moves = []                            # (rose in the hand, holding) of every joint move
        self.saved = []                                  # tags of the wrist pictures kept

    def _count(self, kind):
        self.counts[kind] = self.counts.get(kind, 0) + 1
        if self.stop_after and self.stop_after[0] == kind and self.counts[kind] == self.stop_after[1]:
            skills._cancel.set()                         # STOP pressed (skills.cancel without the controller)
        skills._go_on()

    def joints(self):
        return list(self.j)

    def tcp(self):
        return kinematics.pose(self.j)

    def confirm(self, way, ja):
        return True

    def move_joints(self, j, speed=None, holding=False):
        self._count("move")
        self.joint_moves.append((bool(self.w.held), holding))
        motion.check(j)
        self.j = motion.nearest(list(j), self.j)
        self.calls.append(("joints", self.tcp()))
        self.w.tips_z = float(flower.tips_of(self.tcp())[2])
        if self.w.held and self.w.drop_at_offer and flower.state["phase"] == "turning":
            self.w.drop_at_offer -= 1
            self.w.held = False
            self.w.rose = self.w.picked                  # it lies on the table again

    def move_line(self, pose, mm_s=None):
        self._count("move")
        j = kinematics.ik(pose, self.j)
        assert j is not None, f"no IK for a straight move to {pose}"
        self.j = motion.nearest(j, self.j)
        t = flower.tips_of(pose)
        assert t[2] >= flower.table_z(t[0], t[1], PLANE) + getattr(flower, "TIP_FLOOR_MM", 1.0) - 0.01, \
            "the fingers below the taught table plane"
        self.calls.append(("line", pose, mm_s))
        self.w.tips_z = float(t[2])
        if self.w.held and self.w.drop_on_lift and t[2] < TABLE + 100:
            self.w.drop_on_lift -= 1                     # slips out while lifting: it lies where it was
            self.w.held = False
            self.w.rose = self.w.picked

    def home(self):
        self._count("move")
        self.j = list(HOME)
        self.calls.append(("home",))

    def begin(self):
        self.calls.append(("begin",))

    def close(self):
        self._count("close")
        assert self.gripper == "open", "closing without opening first (down onto the stalk with closed fingers)"
        self.gripper = "closed"
        self.close_z.append(round(float(flower.tips_of(self.tcp())[2]) - TABLE, 2))
        self.close_xy = getattr(self, "close_xy", []) + [flower.tips_of(self.tcp())[:2]]
        if self.w.on_close:
            self.w.on_close()
        t = flower.tips_of(self.tcp())
        if self.w.gap_err:                               # the stalk ends up at the real gap's centre
            t = t + self.w.gap_err * (flower._frame_of(self.tcp())[0] @ flower.J_F)
        r = self.w.rose
        if r is not None and t[2] < TABLE + 10:
            v = t[:2] - r.free[:2]
            d = abs(float(r.direction[0] * v[1] - r.direction[1] * v[0]))
            deep = self.w.grip_max_mm is None or t[2] - TABLE <= self.w.grip_max_mm + 1e-6
            if d < 4.5 - self.w.miss and deep:
                self.w.held, self.w.picked, self.w.rose = True, r, None
                R = flower._frame_of(self.tcp())[0]
                along = float((t[:2] - r.free[:2]) @ r.direction[:2])
                self.w.grip = (R.T @ r.direction, r.length - along + flower.HEAD_MM / 2)
        self.calls.append(("close",))

    def open(self):
        self._count("open")
        self.gripper = "open"
        self.open_at.append((flower.state["phase"], float(flower.tips_of(self.tcp())[2])))
        self.calls.append(("open", flower.state["phase"]))
        if flower.state["phase"] in ("offering", "waiting_thanks", "no_person"):
            self.opens_offering += 1
        if self.w.held:
            self.w.held = False
            if flower.state["phase"] == "releasing":
                if self.w.fall_on_release:
                    self.w.fall_on_release -= 1
                    self.w.rose = rose((60.0, 330.0), (500.0, 330.0))   # it fell on the table
                else:
                    self.w.given += 1
            else:
                self.w.rose = self.w.picked                # let go at the table: it lies there

    def wrist_image(self, focus):
        return focus

    def save_look(self, img, tag):
        self.saved.append(tag)
        m = self.w.moved_after_waits
        if m and tag == "wait" and self.saved.count("wait") == m[0]:
            self.w.rose, self.moved_call = m[1], len(self.calls)

    def torso(self):
        self.counts["torso"] = self.counts.get("torso", 0) + 1
        if self.w.moved_at and self.counts["torso"] == self.w.moved_at[0]:
            self.w.rose = self.w.moved_at[1]
        if self.stop_after == ("torso", self.counts["torso"]):
            skills._cancel.set()
        if self.counts["torso"] > TORSO_LOOKS_MAX:
            skills._cancel.set()                         # a skill that keeps looking: STOP, the test fails, no hang
        if self.w.given and self.w.put_back is not None:
            self.w.put_back_in -= 1
            if self.w.put_back_in <= 0:
                self.w.rose, self.w.put_back = self.w.put_back, None
        self.empty = getattr(self, "empty", 0) + 1 if self.w.rose is None and not self.w.held else 0
        if self.empty >= 3:
            skills._cancel.set()                         # nothing on the table for a while: STOP
        return "torso", (None if self.w.no_depth else "depth")

    def turn_to(self, bearing):
        self._count("turn")
        self.turn_tips = flower.tips_of(self.tcp())
        self.calls.append(("turn", bearing))

    def front(self):
        self._count("front")                             # STOP honoured
        self.calls.append(("front",))

    def say(self, line):
        self.said.append(line)
        self.said_calls = getattr(self, "said_calls", []) + [(line, len(self.calls))]

    def hear(self, wait_s):
        self._count("hear")
        got = flower.wait_heard(0.0)                     # as Robot.hear: what the assistant passed on first
        if got:
            return got
        if not self.heard:
            skills._cancel.set()                         # nothing more to say: STOP
            return None
        return self.heard.pop(0)


class FakeEyes:
    def __init__(self, world):
        self.w = world

    def rose_torso(self, frame, depth, plane):
        r = self.w.rose if self.w.torso_sees else None
        return flower.Rose(r.head.copy(), r.free.copy()) if r is not None and self.w.swapped else r

    def robot_pose(self):
        return self.w.robot.tcp()

    def head_side(self, frame, depth, head_at, other_at):
        if not self.w.held or self.w.grip is None:
            return None
        R, f = flower._frame_of(self.robot_pose())
        hf, dist = self.w.grip
        true = flower.tips_of(self.robot_pose()) + R @ hf * dist
        self.w.head_z = float(true[2] - flower.tips_of(self.robot_pose())[2])
        if np.linalg.norm(true - head_at) < 60.0:
            return "head"
        return "other" if np.linalg.norm(true - other_at) < 60.0 else None

    def rose_wrist(self, img, pose, plane):
        r = self.w.rose if self.w.wrist_sees else None
        if r is not None and self.w.wrist_shift is not None:
            sh = np.array([*self.w.wrist_shift, 0.0])
            r = flower.Rose(r.free + sh, r.head + sh)
        if r is None or not self.w.unoriented:
            return r
        a, b = r.at(260.0), r.at(60.0)                    # seen without the head; the guess points the wrong way
        return {"free_end": [*a, TABLE + 2], "head_end": [*(a + (a - b)), TABLE + 2], "oriented": False,
                "visible": ([*a, TABLE + 2], [*b, TABLE + 2])}

    def _head(self):
        r = self.w.rose
        return None if r is None else r.head[:2] + r.direction[:2] * 35.0

    def heads_torso(self, frame, depth, plane):
        return [self._head()] if self.w.head_torso and self._head() is not None else []

    def heads_wrist(self, img, pose, plane):
        h = self._head()
        if h is None or self.w.head_wrist_mm is None:
            return []
        return [h] if np.linalg.norm(np.array(pose[:2]) - h) <= self.w.head_wrist_mm else []

    def stalk_wrist(self, img, pose, plane, hint=None):
        r = self.w.rose
        if r is None:
            return None
        p = np.array([*r.at(100.0), TABLE + 2])
        if self.w.stalk_shift:                           # a wrist camera that does not agree with itself
            n = np.array([-r.direction[1], r.direction[0], 0.0])
            p = p + n * self.w.stalk_shift * self.w.stalk_reads
            self.w.stalk_reads += 1
        return {"point": p, "direction": r.direction}

    def in_hand(self, img, stage="lift"):
        if self.w.held and self.w.tilted_below_mm and self.w.tips_z - TABLE < self.w.tilted_below_mm:
            return False                                 # the other end still drags: the stalk tilts out of view
        return None if self.w.unsure else self.w.held

    def finger_gap(self, img, pose, tips_z):
        if self.w.gap_err is None:
            return None
        t = flower.tips_of(pose)
        return {"centre": t + self.w.gap_err * (flower._frame_of(pose)[0] @ flower.J_F), "width": 14.0}

    def head_up(self, frame, depth, centre):
        return self.w.head_up if self.w.held else False

    def leaf_near(self, img, pose, plane, point, head_dir):
        r = self.w.rose
        if r is None or self.w.leaf_mm is None:
            return None
        s = self.w.leaf_mm - float((np.asarray(point, float)[:2] - r.free[:2]) @ r.direction[:2])
        return s if abs(s) < flower.LEAF_CLEAR_MM else None

    def look_joints(self):
        return self.w.look_joints

    def person(self):
        if not self.w.people:
            return None
        p = self.w.people.pop(0) if len(self.w.people) > 1 else self.w.people[0]
        return None if p is None else (p, p)


TORSO_LOOKS_MAX = 300                              # no test looks this often


def run_skill(world, heard=(), stop_after=None, method="planned"):
    robot = FakeRobot(world, heard, stop_after)
    skill = flower.FlowerSkill(method, robot=robot, eyes=FakeEyes(world))
    out = skill.run()
    return out, robot


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(flower, "choose_grasp", cached_choose)


def test_run_drop_korean_thanks_put_back_stop(fast):
    phases = []
    real = flower.FlowerSkill._phase
    flower.FlowerSkill._phase = lambda self, p: (phases.append(p), real(self, p))
    try:
        w = World(NEAR, people=[20.0], drop_on_lift=1, put_back=rose((80.0, 300.0), (80.0, 740.0)))
        out, robot = run_skill(w, heard=["hello", "what a nice rose", "감사합니다", "네", "lovely", "is it real?"])
    finally:
        flower.FlowerSkill._phase = real
    assert out["stopped"] and flower.state["stopped"]
    assert w.given == 1 and out["given"] == 1
    assert out["drops"] == 1                              # slipped once while lifting, picked again
    assert out["picks"] == 2                              # the first rose, then the one put back on the table
    assert robot.opens_offering == 0                      # opened only after the thank you (phase releasing)
    assert ("turn", 20.0) in robot.calls
    assert flower.OFFER in robot.said and flower.WELCOME in robot.said
    for p in ("looking", "picking", "repicking", "turning", "offering", "waiting_thanks", "releasing"):
        assert p in phases, p
    assert w.held                                          # STOP while offering the second time: still holding it


def test_no_release_without_thanks(fast):
    w = World(NEAR, people=[0.0])
    out, robot = run_skill(w, heard=["hello", "nice", "no thanks", "rahmat", "thanks for watching"])
    assert out["given"] == 0 and w.held
    assert not any(c[0] == "open" and c[1] in ("offering", "waiting_thanks", "releasing", "no_person")
                   for c in robot.calls)


def test_nobody_there_then_someone(fast):
    phases = []
    real = flower.FlowerSkill._phase
    flower.FlowerSkill._phase = lambda self, p: (phases.append(p), real(self, p))
    try:
        w = World(NEAR, people=[None, None, -35.0])
        out, robot = run_skill(w, heard=[None, None, "thank you"])
    finally:
        flower.FlowerSkill._phase = real
    assert "no_person" in phases
    assert ("turn", -35.0) in robot.calls                 # turned once someone came
    assert out["given"] == 1


def test_fell_on_release_is_picked_again(fast):
    w = World(NEAR, people=[10.0], fall_on_release=1)
    out, robot = run_skill(w, heard=["thank you", "네", "thank you"])
    assert flower.FELL not in robot.said and flower.PUT_DOWN_ASK in robot.said   # given: the guest put it down
    assert out["given"] == 2 and out["picks"] == 2


def test_stop_mid_pick(fast):
    w = World(NEAR, people=[0.0])
    out, robot = run_skill(w, stop_after=("close", 1))
    assert out["stopped"] and out["given"] == 0
    assert robot.calls[-1][0] == "line"                   # STOP came at the close: nothing moved after the way down
    assert flower.tips_of(robot.calls[-1][1])[2] < TABLE + 5


def test_missed_three_times_stops_with_a_reason(fast):
    w = World(NEAR, people=[0.0], miss_stalk_mm=10.0)    # the fingers never get it
    robot = FakeRobot(w)
    with pytest.raises(skills.SkillError, match=flower.TOO_MANY_FAILS):
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert flower.state["drops"] == 3 and flower.state["picks"] == 0
    assert robot.calls[-1] == ("home",) and robot.gripper == "open"   # the next GO is not refused (NOT_HOME)


def test_refusals_before_moving(monkeypatch):
    flower.TABLE_FILE.unlink()
    with pytest.raises(skills.SkillError, match="table"):
        run_skill(World(NEAR))
    flower.TABLE_FILE.write_text(json.dumps({"point": PLANE[0].tolist(), "normal": PLANE[1].tolist()}))
    monkeypatch.setitem(sys.modules, "rl.flower.runner", None)    # the learned policy not there
    with pytest.raises(skills.SkillError, match=flower.NO_RL):
        run_skill(World(NEAR), method="rl")
    with pytest.raises(skills.SkillError):
        flower.FlowerSkill("magic")


def test_state_shape():
    assert set(flower.state) == {"phase", "given", "picks", "drops", "method", "stopped", "paused"}


def test_rl_method_uses_the_policy_grasp(fast, monkeypatch):
    import types
    planned = cached_choose(NEAR, PLANE, HOME)
    seen = {}

    class FlowerPolicy:
        def act(self, obs):
            seen.update(obs)
            return {"pose": planned.pose("grasp"), "close": True, "steps": []}
    monkeypatch.setitem(sys.modules, "rl.flower.runner", types.SimpleNamespace(FlowerPolicy=FlowerPolicy))
    w = World(NEAR, people=[5.0])
    out, robot = run_skill(w, heard=["thank you"], method="rl")
    assert out["given"] == 1 and flower.state["method"] == "rl"
    assert seen["rose_free"][:2] == [40.0, 340.0] and len(seen["joints"]) == 6 and len(seen["table"]) == 2

    class NoGrasp:
        def act(self, obs):
            return {"pose": None, "reason": "target out of reach"}
    monkeypatch.setitem(sys.modules, "rl.flower.runner", types.SimpleNamespace(FlowerPolicy=NoGrasp))
    with pytest.raises(skills.SkillError, match=flower.NO_RL_GRASP):
        run_skill(World(NEAR, people=[5.0]), method="rl")


def test_wrist_camera_finds_it_near(fast):
    w = World(NEAR, people=[0.0])
    w.torso_sees = False                                  # too near for the torso camera
    w.look_joints = list(vision_flower.LOOK_JOINTS)       # for the robot's wrist calibration (data/wrist_cam_calib.json)
    out, robot = run_skill(w, heard=["thank you"], stop_after=("torso", 30))    # a look that does not pass: no hang
    assert out["given"] == 1
    look = flower.tips_of(kinematics.pose(w.look_joints))
    assert any(c[0] == "joints" and np.linalg.norm(flower.tips_of(c[1]) - look) < 1.0 for c in robot.calls)


def test_no_torso_depth_is_not_seen(fast):
    w = World(NEAR, people=[0.0])
    w.no_depth = True                                     # colour alone could take the floor for the table
    out, robot = run_skill(w, stop_after=("torso", 4))
    assert out["picks"] == 0 and not any(c[0] == "close" for c in robot.calls)


def test_reasons_are_fixed_sentences():
    assert len(set(flower.REASONS)) == len(flower.REASONS)
    assert all(r.endswith((".", "?")) and "{" not in r for r in flower.REASONS)


def test_never_offers_when_not_sure_it_holds(fast):
    w = World(NEAR, people=[0.0])
    w.unsure = True
    robot = FakeRobot(w, ["thank you"])
    with pytest.raises(skills.SkillError, match=flower.TOO_MANY_FAILS):    # 3 times "can't tell": stops
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.opens_offering == 0 and w.given == 0
    kinds = [c[0] for c in robot.calls]
    closes = [i for i, k in enumerate(kinds) if k == "close"]
    assert len(closes) == 3 and all("open" in kinds[i:] for i in closes)  # put down again after every close
    assert all(z >= TABLE + flower.TIP_CLEAR_MM + flower.UNSURE_DROP_MM - 0.5 for _, z in robot.open_at)
    assert flower.OFFER not in robot.said and flower.state["drops"] == 0


def test_no_close_when_the_stalk_stays_off(fast):
    w = World(NEAR, people=[0.0])
    w.stalk_shift = 4.0                                   # every look 4 mm further across: the gate never passes
    out, robot = run_skill(w, stop_after=("move", 40))
    assert not any(c[0] == "close" for c in robot.calls)



# ---------- the safety review of 2026-12-10 ----------
def test_drop_at_the_offer_opens_before_the_next_pick(fast):
    w = World(NEAR, people=[0.0])
    w.drop_at_offer = 1
    out, robot = run_skill(w, heard=["thank you"])        # the fake refuses a close without an open first
    assert out["drops"] == 1 and out["given"] == 1 and out["picks"] == 2


def test_waist_turns_first_then_the_arm_reaches_out(fast):
    w = World(NEAR, people=[20.0])
    out, robot = run_skill(w, heard=["thank you"])
    k = robot.calls.index(("turn", 20.0))
    assert robot.calls[k + 1][0] == "joints"              # the reach out comes after the turn


def _fake_fetch(monkeypatch, turn=0.0):
    import threading
    import types
    f = types.ModuleType("tasks.fetch")
    f._stop = threading.Event()
    f.at = [turn]
    f.steps = []

    class Stopped(Exception):
        pass
    f.Stopped = Stopped
    f._waist_turn = lambda: f.at[0]

    def waist_to(rel, in_place=False, look=None):
        f.steps.append(rel)
        f.at[0] = rel
        return True
    f._waist_to = waist_to
    f.head_ahead = lambda: None
    import tasks
    monkeypatch.setitem(sys.modules, "tasks.fetch", f)
    monkeypatch.setattr(tasks, "fetch", f, raising=False)
    return f


def test_turn_never_clears_stop_and_turns_in_small_steps(monkeypatch):
    f = _fake_fetch(monkeypatch)
    robot = flower.Robot()
    robot.turn_to(25.0)
    assert f.steps == [10.0, 20.0, 25.0]                  # WAIST_STEP_DEG steps
    robot.front()
    assert f.steps[-1] == 0.0 and all(abs(a - b) <= 10.0 for a, b in zip(f.steps, f.steps[1:]))
    f.steps.clear()
    f._stop.set()                                         # POST /stop (the body's flag)
    with pytest.raises(f.Stopped):
        robot.turn_to(25.0)
    assert f._stop.is_set() and f.steps == []             # never cleared, nothing turned
    f._stop.clear()
    skills._cancel.set()                                  # the skill's STOP
    with pytest.raises(skills.SkillError):
        robot.turn_to(25.0)
    with pytest.raises(skills.SkillError):
        robot.front()
    assert f.steps == []


def test_a_body_stop_ends_the_run_as_stop(fast):
    class Stopped(Exception):
        pass
    w = World(NEAR, people=[20.0])
    robot = FakeRobot(w, ["thank you"])

    def turn(bearing):
        raise Stopped()                                   # tasks/fetch.py's Stopped from the waist
    robot.turn_to = turn
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert out["stopped"] and flower.state["stopped"]


def test_home_is_slow_and_the_slider_is_capped(monkeypatch):
    from manipulation import arm_route
    got = {}

    def move(seq, speed=None, holding=False):
        got.update(speed=speed, deg_s=motion.joint_deg_s(speed or arm_route.SPEED))
    monkeypatch.setattr(arm_route, "plan", lambda target, holding=False, leaf=False, now=None: [("look", list(HOME))])
    monkeypatch.setattr(arm_route, "move", move)
    monkeypatch.setattr(motion, "joints", lambda: list(HOME))
    monkeypatch.setattr(motion, "_speed", 150.0)          # the app's slider at its top
    flower.Robot().home()
    assert got["speed"] == flower.JOINT_SPEED
    assert got["deg_s"] <= motion.JOINT_SPEED[flower.JOINT_SPEED]     # not the route's 60 deg/s, the slider capped
    moved = {}
    monkeypatch.setattr(motion, "move_joints", lambda j, speed: moved.update(deg_s=motion.joint_deg_s(speed)))
    monkeypatch.setattr(motion, "joints", lambda: list(HOME))
    flower.Robot().move_joints(HOME)
    assert moved["deg_s"] <= motion.JOINT_SPEED[flower.JOINT_SPEED]


def test_regrasp_lays_down_with_the_picks_lean():
    r = rose((40.0, 340.0), (480.0, 340.0))
    pick = next(flower.candidates(r, PLANE, HOME, offer=False, leans=(30.0,)))
    u2 = np.array([0.0, 1.0, 0.0])
    level = flower.hand_down(u2, pick.lean)
    flat = flower.hand_down(u2)
    above = lambda R: flower.pose_for([100.0, 350.0, TABLE + 80.0], R)
    down = lambda R: flower.pose_for([100.0, 350.0, TABLE + 6.0], R)
    assert flower.held_line_ok(pick.held, above(level), down(level), PLANE)
    assert not flower.held_line_ok(pick.held, above(flat), down(flat), PLANE)   # the old way: one end in the table


def test_refuses_away_from_home_before_opening_when_holding(fast, monkeypatch):
    monkeypatch.setattr(flower, "_holding", lambda: True)
    w = World(NEAR)
    robot = FakeRobot(w)
    robot.j = list(motion.poses()["ready"]) if "ready" in motion.poses() else [v + 20.0 for v in HOME]
    with pytest.raises(skills.SkillError, match=flower.NOT_HOME):
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert not any(c[0] in ("open", "home", "joints", "line") for c in robot.calls)
    assert robot.said == [flower.HOLDING_SAID]


def test_away_from_home_it_goes_home_first_with_one_press(fast, monkeypatch):
    monkeypatch.setattr(flower, "_holding", lambda: False)
    from tasks import wave_greet
    lowered = []
    monkeypatch.setattr(wave_greet, "lower", lambda *a, **k: lowered.append(True))
    w = World(NEAR, people=[0.0])
    robot = FakeRobot(w, ["thank you"])
    robot.j = motion.nearest(list(motion.poses()["wave_start"]), HOME)   # the hand up for the greeting
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert out["given"] == 1 and lowered == [True]
    assert robot.said[0] == flower.OFFER                 # getting ready is silent (owner, 2026-12-11)
    k = robot.calls.index(("home",))
    assert not any(c[0] == "open" for c in robot.calls[:k])            # homed before the first open


def test_no_checked_way_home_is_refused_aloud(fast, monkeypatch):
    monkeypatch.setattr(flower, "_holding", lambda: False)
    from manipulation import arm_route
    w = World(NEAR)
    robot = FakeRobot(w)
    robot.j = [v + 20.0 for v in HOME]

    def refuse():
        raise arm_route.RouteError(*arm_route.BLOCKED)
    robot.home = refuse
    with pytest.raises(skills.SkillError, match=flower.NOT_HOME):
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.said == [flower.NOT_HOME_SAID]
    assert not any(c[0] == "open" for c in robot.calls)


def test_an_old_thank_you_does_not_let_go(fast):
    w = World(NEAR, people=[0.0])
    w.on_close = lambda: flower._heard.put("thank you")  # said while it was still picking
    out, robot = run_skill(w, heard=[None, None])
    assert out["given"] == 0 and robot.opens_offering == 0 and w.held


def test_offer_timeout_puts_it_back(fast, monkeypatch):
    monkeypatch.setattr(flower, "OFFER_TIMEOUT_S", 0.0)
    w = World(NEAR, people=[0.0])
    out, robot = run_skill(w, stop_after=("close", 2))  # STOP at the next pick of the rose put back
    assert flower.PUT_BACK in robot.said and out["given"] == 0
    assert robot.opens_offering == 0
    backs = [z for ph, z in robot.open_at if ph == "putting_back"]
    assert backs and min(backs) >= TABLE + flower.TIP_CLEAR_MM + flower.UNSURE_DROP_MM - 0.5


def test_first_test_mode(fast, monkeypatch):
    monkeypatch.setattr(flower, "FIRST_TEST", True)
    monkeypatch.setattr(flower, "HOVER_FILE", TMP / "hover_ok.json")
    flower.HOVER_FILE.unlink(missing_ok=True)
    with pytest.raises(skills.SkillError, match=flower.NO_TOUCHES):          # the table file has no touches
        run_skill(World(NEAR))
    tri = [[0.0, 260.0, TABLE], [300.0, 260.0, TABLE], [150.0, 440.0, TABLE]]
    flower.TABLE_FILE.write_text(json.dumps({"point": PLANE[0].tolist(), "normal": PLANE[1].tolist(), "touches": tri}))
    with pytest.raises(skills.SkillError, match=flower.NO_HOVER):
        run_skill(World(NEAR))
    flower.HOVER_FILE.write_text(json.dumps({**flower.hover_key(), "stalk_axis_deg": flower.STALK_AXIS_DEG + 5}))
    with pytest.raises(skills.SkillError, match=flower.NO_HOVER):             # checked with another jaw axis
        run_skill(World(NEAR))
    flower.HOVER_FILE.write_text(json.dumps(flower.hover_key()))
    flower.FlowerSkill("planned", robot=FakeRobot(World(NEAR)), eyes=FakeEyes(World(NEAR)))._ready()   # passes
    flower.TABLE_FILE.write_text(json.dumps({"point": [125.0, 350.0, TABLE + 1], "normal": [0, 0, 1], "touches": tri}))
    with pytest.raises(skills.SkillError, match=flower.NO_HOVER):             # the table taught again since
        run_skill(World(NEAR))
    p = _real_choose(NEAR, PLANE, HOME, first_test=True)
    out = flower.outside_mm(p.point[:2], np.array(tri)[:, :2])
    assert p.lean == 0.0 and out <= flower.AREA_REACH_MM and p.clear == pytest.approx(min(flower.AREA_CLEAR_MAX_MM, out * flower.AREA_CLEAR_PER_MM))
    off = rose((-40.0, 500.0), (400.0, 520.0))                               # the whole grasp part outside it
    assert _real_choose(off, PLANE, HOME, first_test=True) is None


def test_stop_ends_the_grasp_search():
    skills._cancel.set()
    with pytest.raises(skills.SkillError):
        _real_choose(NEAR, PLANE, HOME)



# ---------- the verify pass of 2026-12-10 ----------
def test_follow_turn_pulls_the_arm_in_first(fast):
    w = World(NEAR, people=[None, None, -35.0])          # nobody at the offer, then someone comes
    out, robot = run_skill(w, heard=[None, None, "thank you"])
    assert ("turn", -35.0) in robot.calls and out["given"] == 1
    assert robot.turn_tips[1] < 400.0                     # at "raise" over the stalk (y 340), not out at the offer


def test_first_test_never_turns_while_the_arm_is_out(fast, monkeypatch):
    monkeypatch.setattr(flower, "FIRST_TEST", True)
    monkeypatch.setattr(flower, "HOVER_FILE", TMP / "hover_ok2.json")
    tri = [[0.0, 260.0, TABLE], [300.0, 260.0, TABLE], [150.0, 440.0, TABLE]]
    flower.TABLE_FILE.write_text(json.dumps({"point": PLANE[0].tolist(), "normal": PLANE[1].tolist(), "touches": tri}))
    flower.HOVER_FILE.write_text(json.dumps(flower.hover_key()))
    w = World(NEAR, people=[None, None, -35.0])
    out, robot = run_skill(w, heard=[None, None, "thank you"])
    assert out["given"] == 1 and not any(c[0] == "turn" for c in robot.calls)



# ---------- the first live test (2026-12-10): the stalk held only partly ----------
def test_a_grasp_that_does_not_hold_goes_deeper_then_resets_after_the_hand_over(fast):
    w = World(NEAR, people=[0.0], put_back=NEAR)          # the same rose laid back the same way
    w.grip_max_mm = -0.3                                  # held only with the tips a little into the taught plane
    out, robot = run_skill(w, heard=["thank you", "네", "thank you"])
    assert robot.close_z[:4] == [0.0, -0.5, 0.0, -0.5]    # deeper after the miss, back to 0.0 after the hand-over
    assert out["given"] >= 1 and out["drops"] >= 2


def test_never_below_the_floor(fast):
    w = World(NEAR, people=[0.0])
    w.grip_max_mm = -2.0                                  # never holds
    robot = FakeRobot(w)
    with pytest.raises(skills.SkillError, match=flower.TOO_MANY_FAILS):
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.close_z == [0.0, -0.5, -1.0]             # 0.5 mm deeper at each miss to the floor, three stop it
    assert all(z >= TABLE + flower.TIP_CLEAR_MM + flower.UNSURE_DROP_MM - 0.5
               for ph, z in robot.open_at if ph != "looking")   # it lets go above the table, not pressing on it


def test_a_moved_rose_starts_at_the_normal_depth(fast):
    w = World(NEAR, people=[0.0])
    w.grip_max_mm = -0.3
    w.wrist_sees = False                                 # both estimates from the torso camera
    moved = rose((40.0, 390.0), (480.0, 390.0))          # pushed 50 mm by the miss

    def push():
        if w.on_close:
            w.on_close = None
            w.rose = moved
    w.on_close = push
    out, robot = run_skill(w, heard=["thank you"])
    assert robot.close_z[:3] == [0.0, 0.0, -0.5]          # a new lie: not deeper at once


def test_grasp_prefers_the_centre_of_mass():
    r = NEAR
    assert flower.com_along(r) > flower.grip_hi(r)        # the head is heavy: the mass sits past the grippable part
    assert flower._alongs(r)[0] == pytest.approx(flower.grip_hi(r) // flower.GRIP_STEP_MM * flower.GRIP_STEP_MM, abs=20)
    assert flower.com_penalty(r, flower.grip_hi(r)) < flower.com_penalty(r, 100.0)
    r2 = rose((-60.0, 300.0), (380.0, 300.0))            # every point up to 160 mm reaches, equally well
    p = _real_choose(r2, PLANE, HOME)
    assert p.along >= flower.GRIP_BAND_MM[0]              # in the band (equal inside it), not a last resort below


def test_joint_moves_with_the_rose_are_slow(fast, monkeypatch):
    w = World(NEAR, people=[20.0])
    out, robot = run_skill(w, heard=["thank you"])
    assert any(h for h, _ in robot.joint_moves)
    assert all(slow for held, slow in robot.joint_moves if held)
    skills._cancel.clear()                                # the run ended on STOP
    moved = {}
    monkeypatch.setattr(motion, "_speed", 114.0)
    monkeypatch.setattr(motion, "move_joints", lambda j, speed: moved.update(deg_s=motion.joint_deg_s(speed)))
    monkeypatch.setattr(motion, "joints", lambda: list(HOME))
    flower.Robot().move_joints(HOME, holding=True)
    assert moved["deg_s"] <= motion.JOINT_SPEED[flower.JOINT_SPEED] * flower.HOLD_PERCENT / 100 + 1e-6



# ---------- the second live run (2026-12-10 11:38) ----------
def test_home_from_the_wrist_look_takes_the_way_back():
    stuck = [123.1, -72.9, -53.2, -254.0, 110.0, -185.3]   # vision/flower.py's look, where arm_route refused
    way = flower.home_way(stuck, PLANE)
    home = motion.nearest(HOME, stuck)
    assert len(way) == 2 and np.allclose(way[0][3:], stuck[3:]) and np.allclose(way[0][:3], home[:3])
    assert np.allclose(way[-1], home)


def test_robot_home_falls_back_when_arm_route_refuses(monkeypatch):
    from manipulation import arm_route
    stuck = [123.1, -72.9, -53.2, -254.0, 110.0, -185.3]

    def refuse(*a, **k):
        raise arm_route.RouteError(*arm_route.BLOCKED)
    sent = []
    monkeypatch.setattr(arm_route, "plan", refuse)
    monkeypatch.setattr(skills, "_joints", lambda: list(stuck))
    monkeypatch.setattr(motion, "joints", lambda: list(stuck))
    monkeypatch.setattr(motion, "move_joints", lambda j, speed="slow", wait=True: sent.append((list(j), speed)))
    flower.Robot().home()
    assert len(sent) == 2 and all(sp == flower.JOINT_SPEED for _, sp in sent)
    assert np.allclose(sent[-1][0], motion.nearest(HOME, stuck))


def test_a_tilted_stalk_is_not_a_miss(fast):
    w = World(NEAR, people=[0.0])
    w.tilted_below_mm = 60.0                             # looks empty at 40 mm, held at 120 mm
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and out["drops"] == 0 and robot.close_z == [flower.TIP_CLEAR_MM]


def test_grasp_near_the_head_side_first():
    r = rose((255.0, 283.0), (-183.0, 243.0))             # the rose of the second live run (grasped at 140 then)
    p = _real_choose(r, PLANE, HOME)
    assert flower.GRIP_BAND_MM[0] <= p.along <= flower.GRIP_BAND_MM[1]


def test_a_rose_off_the_table_is_not_picked(fast):
    w = World(rose((116.0, 829.0), (365.0, 466.0)), people=[0.0])   # the orchid seen by the torso camera
    out, robot = run_skill(w, stop_after=("torso", 3))
    assert not any(c[0] == "close" for c in robot.calls) and flower.CLOSER not in robot.said



# ---------- the third live run (2026-12-10 11:56): the controller drops its connection ----------
class Arm:
    """A stand-in controller whose connection drops at chosen calls."""

    def __init__(self, monkeypatch, j, drops=0, moved_to=None):
        self.j, self.drops, self.moved_to, self.sent, self.stops = list(j), drops, moved_to, [], 0
        monkeypatch.setattr(flower, "READ_BACKOFF_S", 0.0)
        monkeypatch.setattr(motion, "joints", self.joints)
        monkeypatch.setattr(motion, "move_joints", self.move)
        monkeypatch.setattr(motion, "stop", self.stop)
        monkeypatch.setattr(flower.time, "sleep", lambda s: None)

    def joints(self):
        return list(self.j)

    def move(self, j, speed="slow", wait=True):
        self.sent.append(list(j))
        if self.drops:
            self.drops -= 1
            if self.moved_to is not None:
                self.j = list(self.moved_to)
            raise ConnectionError("arm controller closed the connection (get_program_state)")
        self.j = list(j)
        return list(j)

    def stop(self):
        self.stops += 1


def test_reads_are_asked_again(monkeypatch):
    calls = {"n": 0}

    def joints():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("arm controller closed the connection (get_data)")
        return list(HOME)
    monkeypatch.setattr(flower, "READ_BACKOFF_S", 0.0)
    monkeypatch.setattr(motion, "joints", joints)
    assert flower.Robot().joints() == list(HOME) and calls["n"] == 3


def test_a_dropped_move_goes_on_only_from_its_checked_way(monkeypatch):
    target = [v + 10.0 for v in HOME]
    arm = Arm(monkeypatch, HOME, drops=1)                 # dropped before anything moved: still at the start
    flower.Robot().move_joints(target)
    assert arm.sent == [target, target] and arm.j == target
    half = [h + 5.0 for h in HOME]
    arm = Arm(monkeypatch, HOME, drops=1, moved_to=half)  # dropped half way: the rest of the same move
    flower.Robot().move_joints(target)
    assert len(arm.sent) == 2 and arm.j == target
    arm = Arm(monkeypatch, HOME, drops=1, moved_to=target)   # dropped, but it got there: nothing sent again
    flower.Robot().move_joints(target)
    assert len(arm.sent) == 1
    off = [h + (8.0 if k == 0 else 0.0) for k, h in enumerate(HOME)]
    arm = Arm(monkeypatch, HOME, drops=1, moved_to=off)   # somewhere off its way: stopped, never re-sent
    with pytest.raises(skills.SkillError, match=flower.NO_CONTROLLER):
        flower.Robot().move_joints(target)
    assert len(arm.sent) == 1 and arm.stops >= 1


def test_no_resend_after_stop(monkeypatch):
    arm = Arm(monkeypatch, HOME, drops=1)
    real = arm.move

    def move(j, speed="slow", wait=True):
        skills._cancel.set()                              # STOP pressed while it was sending
        return real(j, speed, wait)
    monkeypatch.setattr(motion, "move_joints", move)
    with pytest.raises(ConnectionError):
        flower.Robot().move_joints([v + 10.0 for v in HOME])
    assert len(arm.sent) == 1



def test_wrist_look_pictures_are_kept(fast, monkeypatch, tmp_path):
    w = World(NEAR, people=[0.0])
    w.torso_sees = False
    w.look_joints = list(vision_flower.LOOK_JOINTS)
    out, robot = run_skill(w, heard=["thank you"])
    assert "look" in robot.saved and "stalk" in robot.saved
    monkeypatch.setattr(flower, "LOOKS_DIR", tmp_path / "flower_looks")
    flower.Robot().save_look(np.zeros((8, 8, 3), np.uint8), "look")
    files = list((tmp_path / "flower_looks").glob("*_look.jpg"))
    assert len(files) == 1 and files[0].name[:8].isdigit()



def _unoriented_world():
    w = World(NEAR, people=[0.0])
    w.torso_sees, w.unoriented = False, True
    w.look_joints = list(vision_flower.LOOK_JOINTS)
    return w


def test_head_side_from_the_torso_picture_without_moving(fast):
    w = _unoriented_world()
    w.head_torso = True
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and "end" not in robot.saved


def test_head_side_from_wrist_looks_along_the_stalk(fast):
    w = _unoriented_world()
    w.head_wrist_mm = 250.0
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and robot.saved.count("end") in (1, 2)


def test_no_head_anywhere_asks_to_turn_the_rose(fast):
    w = _unoriented_world()
    out, robot = run_skill(w, stop_after=("torso", 4))
    assert flower.TURN_ROSE in robot.said and not any(c[0] == "close" for c in robot.calls)


def test_rose_from_the_head_side():
    side = flower.head_side((300.0, 340.0), (100.0, 340.0), [np.array([515.0, 340.0])])
    assert side[0] == 0
    r = flower.rose_from((300.0, 340.0), (100.0, 340.0), side, TABLE + 2)
    assert np.allclose(r.head[:2], [480.0, 340.0]) and np.allclose(r.free[:2], [40.0, 340.0])
    assert flower.head_side((300.0, 340.0), (100.0, 340.0), [np.array([515.0, 340.0]), np.array([-120.0, 340.0])]) is None


# ---------- the fourth live run (2026-12-10 12:13): in_hand() said no on a held stalk ----------
def test_in_hand_no_alone_is_not_a_drop(fast):
    w = World(NEAR, people=[0.0])
    w.tilted_below_mm = 300.0                            # in_hand() says no at 40 mm, 120 mm and "raise"; yes held out
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and out["drops"] == 0
    assert any(c[0] == "turn" for c in robot.calls) and flower.OFFER in robot.said
    for tag in ("grip_lift_false", "grip_120mm_false", "grip_raise_false", "grip_offer_true", "grip_table_bare"):
        assert tag in robot.saved, tag


def test_in_hand_no_at_the_offer_puts_it_back(fast):
    w = World(NEAR, people=[0.0])
    w.tilted_below_mm = 1e4                              # in_hand() never says yes; the table there is out of view
    robot = FakeRobot(w, ["thank you"])
    with pytest.raises(skills.SkillError, match=flower.TOO_MANY_FAILS):
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert flower.state["drops"] == 0 and robot.opens_offering == 0 and flower.OFFER not in robot.said
    assert all(z >= TABLE + flower.TIP_CLEAR_MM + flower.UNSURE_DROP_MM - 0.5 for _, z in robot.open_at)
    assert robot.saved.count("grip_offer_false") == 3 * flower.IN_HAND_READS


def test_a_stalk_on_the_table_is_a_drop(fast):
    w = World(NEAR, people=[0.0])
    w.drop_at_offer = 1                                  # in_hand() says no and the stalk lies at the grasp spot
    out, robot = run_skill(w, heard=["thank you"])
    assert out["drops"] == 1 and "grip_table_lying" in robot.saved


def _between(robot, kind_a, kind_b):
    """The calls after the first `kind_a` up to the next `kind_b`."""
    kinds = [c[0] for c in robot.calls]
    a = kinds.index(kind_a)
    return robot.calls[a:a + 1 + kinds[a + 1:].index(kind_b)]


def test_after_a_miss_it_looks_again_from_where_the_arm_is(fast):
    w = World(NEAR, people=[0.0], drop_on_lift=1)
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and out["drops"] == 1
    assert ("home",) not in _between(robot, "close", "close")     # no trip home between the miss and the next try
    assert "near" in robot.saved


def test_not_seen_near_the_grasp_spot_then_the_full_look(fast):
    w = World(NEAR, people=[0.0], drop_on_lift=1)
    w.wrist_sees = False                                 # only the torso camera finds it
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1
    assert ("home",) in _between(robot, "close", "close") and "near" in robot.saved


REAL_TABLE = {"point": [39.63, 289.68, -324.34], "normal": [-0.00333, -0.01291, 0.99991],   # taught 2026-12-10 10:45
              "touches": [[-159.7, 210.32, -326.03], [8.97, 392.62, -323.12], [269.6, 266.11, -323.88]]}
LIVE_4 = [((284.0, 342.0), (-153.0, 296.0)), ((274.0, 363.0), (-142.0, 221.0)), ((273.0, 370.0), (-133.0, 201.0))]


@pytest.mark.parametrize("free,head", LIVE_4)
def test_the_live_roses_are_gripped_near_the_head(monkeypatch, free, head):
    flower.TABLE_FILE.write_text(json.dumps(REAL_TABLE))
    monkeypatch.setattr(flower, "FIRST_TEST", True)
    plane = flower.table_plane()
    r = flower.Rose(np.array([*free, -322.0]), np.array([*head, -322.0]))
    p = _real_choose(r, plane, HOME)
    assert isinstance(p, flower.GraspPlan) and flower.GRIP_BAND_MM[0] <= p.along <= flower.GRIP_BAND_MM[1]
    assert flower.in_triangle(p.point, flower.table_touches())
    z = p.point[2]
    assert flower.tips_of(p.pose("raise"))[2] - z >= flower.LIFT_MM
    held = p.held                                         # the turn up to the offer keeps the rose over the table
    assert flower.path_margin(p.joints["raise"], p.offer[1], plane, held, empty_sag=False) is not None


def test_why_a_grasp_fails_is_logged(monkeypatch):
    flower.TABLE_FILE.write_text(json.dumps(REAL_TABLE))
    monkeypatch.setattr(flower, "RAISE_MM", ())           # as in the live run: only the full raise height
    monkeypatch.setattr(flower, "RAISE_HIGHER_MM", (), raising=False)
    monkeypatch.setattr(flower, "GRIP_BAND_MM", (200.0, 280.0))   # the band of the live run
    monkeypatch.setattr(flower, "GRIP_MM", (20.0, 280.0))
    lines = []
    monkeypatch.setattr(flower, "log", lambda *a: lines.append(" ".join(map(str, a))))
    free, head = LIVE_4[0]
    r = flower.Rose(np.array([*free, -322.0]), np.array([*head, -322.0]))
    _real_choose(r, flower.table_plane(), HOME, first_test=True)
    for along in (200, 220, 240, 260, 280):
        line = next(x for x in lines if x.startswith(f"  {along} mm: "))
        assert "raise" in line and ("J5" in line or "no IK" in line), line


# ---------- the fifth live run (2026-12-10 12:53): every grasp outside the touched triangle ----------
LIVE_5 = [((-102.0, 395.0), (327.0, 492.0)), ((258.0, 435.0), (-175.0, 358.0)), ((280.0, 423.0), (-151.0, 336.0)),
          ((316.0, 528.0), (-70.0, 316.0)), ((358.0, 451.0), (-64.0, 327.0))]


def test_outside_the_triangle_in_mm():
    tri = np.array(REAL_TABLE["touches"])[:, :2]
    assert flower.outside_mm((40.0, 290.0), tri) == 0.0
    assert flower.outside_mm((8.97, 492.62), tri) == pytest.approx(100.0, abs=0.5)    # 100 mm past the top vertex
    assert flower.area_clear((8.97, 492.62), tri)[1] == pytest.approx(100.0 * flower.AREA_CLEAR_PER_MM, abs=0.01)
    assert flower.area_clear((8.97, 592.62), tri) == (None, None)                    # 200 mm out: too far
    assert flower.area_clear((0.0, 600.0), [(-50, 500), (50, 500), (0, 590)])[1] == pytest.approx(
        10.0 * flower.AREA_CLEAR_PER_MM, abs=0.01)


def test_a_rose_beyond_the_touches_is_picked_a_little_higher(monkeypatch):
    flower.TABLE_FILE.write_text(json.dumps(REAL_TABLE))
    monkeypatch.setattr(flower, "FIRST_TEST", True)
    plane, tri = flower.table_plane(), flower.table_touches()
    free, head = LIVE_5[4]                               # the rose no grasp reached at 12:55
    p = _real_choose(flower.Rose(np.array([*free, -322.0]), np.array([*head, -322.0])), plane, HOME)
    assert isinstance(p, flower.GraspPlan) and p.lean == 0.0
    out = flower.outside_mm(p.point[:2], tri)
    assert 0.0 < out <= flower.AREA_REACH_MM and p.clear == pytest.approx(min(flower.AREA_CLEAR_MAX_MM, out * flower.AREA_CLEAR_PER_MM))
    t = flower.tips_of(p.pose("grasp"))
    assert t[2] - flower.table_z(t[0], t[1], plane) == pytest.approx(flower.TIP_CLEAR_MM + p.clear, abs=0.01)


# ---------- owner, 2026-12-10 13:00: one equal band 140-280 mm ----------
def test_140_to_280_is_one_band(monkeypatch):
    flower.TABLE_FILE.write_text(json.dumps(REAL_TABLE))
    monkeypatch.setattr(flower, "RAISE_MM", ())           # the 12:13 planner: 200-280 mm reach no upright offer
    monkeypatch.setattr(flower, "RAISE_HIGHER_MM", (), raising=False)
    lines = []
    monkeypatch.setattr(flower, "log", lambda *a: lines.append(" ".join(map(str, a))))
    free, head = LIVE_4[1]
    p = _real_choose(flower.Rose(np.array([*free, -322.0]), np.array([*head, -322.0])), flower.table_plane(), HOME,
                     first_test=True)
    assert 140.0 <= p.along < 200.0
    assert not any("nearer the free end" in x or "last resort" in x for x in lines), lines


@pytest.mark.parametrize("along", [140.0, 160.0])
def test_a_grasp_far_from_the_head_still_turns_it_head_up(fast, monkeypatch, along):
    r = rose((-60.0, 300.0), (380.0, 300.0))             # the head ~300 mm past the hand
    p = flower._candidate(r, along, r.direction, 0.0, PLANE, HOME)
    assert p is not None and p.offer is not None
    Ro = calib.rpy_matrix(*p.offer[0][3:])
    assert (Ro @ p.held.hf)[2] > 0.99                     # head up at the offer
    free, head, top = p.held.points(Ro, np.array(p.offer[0][:3]))
    assert top[2] > head[2] > free[2] > TABLE + flower.TAIL_CLEAR_MM
    assert flower.path_margin(p.joints["raise"], p.offer[1], PLANE, p.held, empty_sag=False) is not None
    import copy
    monkeypatch.setattr(flower, "choose_grasp", lambda *a, **k: copy.deepcopy(p))
    w = World(r, people=[0.0])
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and flower.OFFER in robot.said and robot.close_z == [flower.TIP_CLEAR_MM]


def test_the_ask_says_which_way_to_move_the_rose(monkeypatch):
    tri = REAL_TABLE["touches"]
    for free, head in LIVE_5[:4]:                        # out of reach further out than the touches
        r = flower.Rose(np.array([*free, -322.0]), np.array([*head, -322.0]))
        assert flower.move_hint(r, tri) == flower.CLOSER
    assert flower.move_hint(rose((-460.0, 290.0), (-20.0, 290.0)), tri) == flower.YOUR_LEFT     # far to Lumi's left
    assert flower.move_hint(rose((300.0, 290.0), (740.0, 290.0)), tri) == flower.YOUR_RIGHT
    assert flower.move_hint(rose((-150.0, 120.0), (290.0, 120.0)), tri) == flower.AWAY
    for line in (flower.CLOSER, flower.AWAY, flower.YOUR_LEFT, flower.YOUR_RIGHT):
        assert len(line) == 2 and line[0] and line[1]


FAR = rose((-100.0, 700.0), (340.0, 700.0))              # no grasp reaches it


def test_no_plan_again_until_the_rose_is_moved(fast, monkeypatch):
    plans = []
    monkeypatch.setattr(flower, "choose_grasp", lambda r, plane=None, start=None: (plans.append(r), cached_choose(r, plane, start))[1])
    w = World(FAR, people=[0.0])
    w.wrist_sees = False
    w.moved_at = (5, NEAR)                               # the person moves it after a while
    out, robot = run_skill(w, heard=["thank you"])
    assert robot.said.count(flower.CLOSER) == 1 and out["given"] == 1
    assert len([r for r in plans if r.free[1] > 600]) <= 2   # planned once (and once from home), not at every look


def test_waits_at_the_look_pose_while_the_rose_lies_out_of_reach(fast):
    w = World(FAR, people=[0.0])
    w.torso_sees = False                                 # seen from the wrist look only (as at 12:53)
    w.look_joints = list(vision_flower.LOOK_JOINTS)
    w.moved_after_waits = (3, NEAR)
    robot = FakeRobot(w, ["thank you"], stop_after=("move", 60))     # a trip at every look would go on: STOP
    flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    asked = [k for line, k in robot.said_calls if line == flower.CLOSER]
    assert len(asked) == 1 and w.given == 1
    between = robot.calls[asked[0]:robot.moved_call]
    assert robot.saved.count("wait") >= 3
    assert not any(c[0] in ("home", "joints", "line") for c in between)    # no trip home and back while it waits


# ---------- the sixth live run (2026-12-10 13:43): grasps at 280 mm missed by the leaves ----------
def test_no_grasp_near_the_leaves(fast):
    w = World(NEAR, people=[0.0])
    w.leaf_mm = 200.0                                    # leaves already 200 mm from the free end
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and robot.close_z == [flower.TIP_CLEAR_MM]  # one close ...
    along = float((robot.close_xy[0] - NEAR.free[:2]) @ NEAR.direction[:2])
    assert along <= 200.0 - flower.LEAF_CLEAR_MM + 1.0   # ... clear of the leaves
    assert flower.GRIP_BAND_MM[1] <= 240.0 and flower.GRIP_MM[1] <= 240.0


def test_leaf_seen_in_the_real_frame(monkeypatch):
    path = Path(__file__).resolve().parent / "data" / "flower_leaf_134820.jpg"   # git-ignored: logs/flower_looks/
    cal = flower.ROOT / "data" / "wrist_cam_calib_1209.json"     # the calibration the skill used at 13:48 (local)
    if not path.exists() or not cal.exists():
        pytest.skip("no tests/data/flower_leaf_134820.jpg or data/wrist_cam_calib_1209.json on this copy")
    monkeypatch.setattr(flower, "WRIST_CALIB", cal)
    import cv2
    plane = (np.array(REAL_TABLE["point"]), np.array(REAL_TABLE["normal"]))
    r = flower.Rose(np.array([382.0, 279.0, -322.0]), np.array([-57.0, 249.0, -322.0]))
    g = np.array([103.0, 260.0])                         # the grasp 280 mm from the free end that missed at 13:48
    _, way = flower._grasp_way(g, r.direction, 0.0, plane)
    img = cv2.imread(str(path))
    s = flower.leaf_near(img, way[0][1], plane, g, r.direction[:2])
    assert s is not None and 40.0 <= s <= 65.0
    assert flower.leaf_near(img, way[0][1], plane, g - 80.0 * r.direction[:2], r.direction[:2]) is None


def test_a_miss_opens_up_there_and_looks_from_there(fast):
    w = World(NEAR, people=[0.0], drop_on_lift=1)        # the stalk stays on the table
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and flower.state["drops"] == 1
    up = TABLE + flower.TIP_CLEAR_MM + flower.LIFT2_MM
    assert any(ph == "picking" and abs(z - up) < 1.0 for ph, z in robot.open_at)    # opened at 120 mm, not down
    assert robot.saved[robot.saved.index("grip_table_lying") + 1] == "near"           # then a look from there


def test_both_estimates_are_logged(fast, monkeypatch):
    lines = []
    real = flower.log
    monkeypatch.setattr(flower, "log", lambda *a: (lines.append(" ".join(map(str, a))), real(*a)))
    w = World(NEAR, people=[0.0], drop_on_lift=1)
    run_skill(w, heard=["thank you"])
    assert any(x.startswith("against the last estimate (the torso camera)") and "straight down" in x for x in lines), \
        [x for x in lines if "estimate" in x or "seen by" in x]


# ---------- the owner's runs 13:20-13:48: in_hand() said no on every held frame ----------
def test_the_torso_camera_sees_the_head_held_up(fast):
    w = World(NEAR, people=[0.0])
    w.tilted_below_mm = 1e4                              # in_hand() never says yes
    w.head_up = True                                     # the red head up above the hand at the offer
    out, robot = run_skill(w, heard=["감사합니다"])
    assert out["given"] == 1 and flower.state["drops"] == 0 and flower.PUT_BACK not in robot.said


def test_the_depth_stays_after_the_straight_down_correction(fast):
    w = World(NEAR, people=[0.0])
    w.grip_max_mm = -0.3                                 # the first grasp at 0.0 slips
    w.wrist_shift = (60.0, 0.0)                          # the straight-down look puts it 60 mm along from the torso's
    out, robot = run_skill(w, heard=["thank you"])
    assert robot.close_z[:2] == [0.0, -0.5]              # deeper on the same lie, not reset by the other look


def test_an_empty_hand_at_the_offer_opens_there(fast, monkeypatch):
    w = World(NEAR, people=[0.0])
    w.tilted_below_mm = 1e4                              # in_hand() never says yes
    w.head_up = True                                     # the torso camera sees a held head
    w.drop_at_offer = 1                                  # slips out on the way up: no head up there, the hand empty
    seen = FakeEyes.stalk_wrist
    monkeypatch.setattr(FakeEyes, "stalk_wrist", lambda self, *a, **k: None if flower.state["phase"] == "turning"
                        else seen(self, *a, **k))        # from the offer the table is out of view
    out, robot = run_skill(w, heard=["thank you"])
    assert out["drops"] == 1 and out["given"] == 1
    assert not any(ph == "putting_back" for ph, _ in robot.open_at)   # opened up there, not carried down closed


# ---------- owner, 2026-12-10 14:00: leaned grasps prepared, behind their own gate ----------
def test_leaned_grasps_only_with_lean_ok_and_their_hover(monkeypatch):
    flower.TABLE_FILE.write_text(json.dumps(REAL_TABLE))
    monkeypatch.setattr(flower, "FIRST_TEST", True)
    monkeypatch.setattr(flower, "LEAN_HOVER_FILE", TMP / "hover_lean_ok.json")
    flower.LEAN_HOVER_FILE.unlink(missing_ok=True)
    plane = flower.table_plane()
    free, head = LIVE_5[3]                               # straight down reaches no grasp of it (12:54)
    r = flower.Rose(np.array([*free, -322.0]), np.array([*head, -322.0]))
    monkeypatch.setattr(flower, "LEAN_OK", False)
    flower.LEAN_HOVER_FILE.write_text(json.dumps({"30": flower.hover_key(), "15": flower.hover_key()}))
    assert flower.first_test_leans() == (0.0,)
    assert flower.choose_grasp(r, plane, HOME) is None   # the hover passed, but LEAN_OK is off
    monkeypatch.setattr(flower, "LEAN_OK", True)
    flower.LEAN_HOVER_FILE.write_text(json.dumps({"15": flower.hover_key()}))
    assert flower.first_test_leans() == (0.0, 15.0)
    assert flower.choose_grasp(r, plane, HOME) is None   # 15 deg does not reach it, 30 was never hovered
    flower.LEAN_HOVER_FILE.write_text(json.dumps({"30": {**flower.hover_key(), "wrist": "older"}}))
    assert flower.first_test_leans() == (0.0,)           # hovered with another wrist calibration: again
    flower.LEAN_HOVER_FILE.write_text(json.dumps({"30": flower.hover_key()}))
    p = flower.choose_grasp(r, plane, HOME)
    assert isinstance(p, flower.GraspPlan) and abs(p.lean) == 30.0


def test_a_leaned_hover_is_kept_by_its_lean(monkeypatch):
    monkeypatch.setattr(flower, "LEAN_HOVER_FILE", TMP / "hover_lean_ok2.json")
    monkeypatch.setattr(flower, "HOVER_FILE", TMP / "hover_ok3.json")
    flower.LEAN_HOVER_FILE.unlink(missing_ok=True)
    flower.HOVER_FILE.write_text(json.dumps(flower.hover_key()))
    flower._keep_hover(30.0, True, 1.2)
    flower._keep_hover(15.0, True, 0.8)
    assert flower.lean_hover_ok(30.0) and flower.lean_hover_ok(-15.0) and flower.hover_ok()
    flower._keep_hover(15.0, False, 4.0)                 # the owner said no: that lean only
    assert flower.lean_hover_ok(30.0) and not flower.lean_hover_ok(15.0) and flower.hover_ok()


# ---------- owner, 2026-12-10 14:00: a wider table teach, 4-5 touches near the edges ----------
EDGE_5 = [[-250.0, 200.0, -326.0], [-150.0, 480.0, -324.5], [100.0, 560.0, -323.0], [330.0, 430.0, -323.4],
          [300.0, 190.0, -324.6]]


def _teach(monkeypatch, pts):
    it = iter(pts)
    monkeypatch.setattr("builtins.input", lambda *a: "")
    monkeypatch.setattr(flower.motion, "tcp", lambda: [0.0, 0.0, 0.0, 180.0, 0.0, 0.0])
    monkeypatch.setattr(flower, "tips_of", lambda pose: np.array(next(it), float))
    flower.teach_table(len(pts))


def test_the_table_from_five_touches(monkeypatch):
    _teach(monkeypatch, EDGE_5)
    point, normal = flower.table_plane()
    assert max(abs(float((np.array(p) - point) @ normal)) for p in EDGE_5) < 1.0     # least squares through all 5
    area = flower.table_touches()
    assert len(area) == 5
    assert flower.in_area((100.0, 520.0), area)          # past the old triangle's top vertex (y 393)
    assert flower.outside_mm((100.0, 600.0), area) == pytest.approx(
        flower.outside_mm((100.0, 600.0), area[[1, 2, 3]]), abs=30.0) and flower.outside_mm((100.0, 600.0), area) > 0
    assert flower.outside_mm((0.0, 300.0), area) == 0.0


def test_a_touch_off_the_others_plane_is_refused(monkeypatch):
    pts = [list(p) for p in EDGE_5]
    pts[2][2] += 6.0                                     # the tips not on the table there
    flower.TABLE_FILE.unlink(missing_ok=True)
    with pytest.raises(SystemExit, match="touch 3"):
        _teach(monkeypatch, pts)
    assert not flower.TABLE_FILE.exists()


def test_the_hull_of_the_touches():
    h = flower.hull([(0, 0), (10, 0), (10, 10), (0, 10), (5, 5)])          # the inner touch is no corner
    assert len(h) == 4 and flower.in_area((5, 9), h) and not flower.in_area((5, 11), h)
    assert flower.outside_mm((5, 13), h) == pytest.approx(3.0)


# ---------- 2026-12-10 15:01: the stalk 5 mm off the finger gap's centre at the hover, the camera said 0.27 ----------
def test_the_hand_centres_the_finger_gap_on_the_stalk(fast):
    w = World(NEAR, people=[0.0])
    w.gap_err = 5.5                                      # the real gap 5.5 mm along the jaw axis: closing there misses
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and out["drops"] == 0 and "gap" in robot.saved
    assert len([c for c in robot.calls if c[0] == "close"]) == 1


def test_a_stalk_far_outside_the_gap_is_looked_at_again(fast):
    w = World(NEAR, people=[0.0])
    w.gap_err = 9.0                                      # the stalk would not be between the fingers at all
    out, robot = run_skill(w, stop_after=("move", 24))
    assert not any(c[0] == "close" for c in robot.calls)


# ---------- the eighth live run (2026-12-10 15:25): offered head-down ----------
def test_the_head_side_rule_is_logged(fast, monkeypatch):
    lines = []
    monkeypatch.setattr(flower, "log", lambda *a: lines.append(" ".join(map(str, a))))
    est = {"free_end": [*NEAR.free[:2], TABLE + 2], "head_end": [*NEAR.head[:2], TABLE + 2], "oriented": True,
           "head_seen": False, "notes": ["head side from the leaves", "free end not seen"]}
    assert flower.head_rule(est) == "head side from the leaves"
    assert flower.head_rule({**est, "head_seen": True, "notes": []}) == "the head seen"
    w = World(NEAR, people=[0.0])
    w.torso_sees = False                                 # the wrist camera's look
    w.look_joints = list(vision_flower.LOOK_JOINTS)
    monkeypatch.setattr(FakeEyes, "rose_wrist", lambda self, img, pose, plane: est if self.w.rose is not None else None)
    run_skill(w, heard=["thank you"], stop_after=("torso", 30))
    assert any("seen by the wrist camera" in x and "head side: head side from the leaves" in x for x in lines), lines



def test_given_counts_when_stop_comes_during_the_look_after(fast, monkeypatch):
    seen = FakeRobot.torso

    def torso(self):                                     # STOP pressed during the look after the release (15:27)
        out = seen(self)
        if flower.WELCOME in self.said:
            skills._cancel.set()
            skills._go_on()
        return out
    monkeypatch.setattr(FakeRobot, "torso", torso)
    w = World(NEAR, people=[0.0])
    out, robot = run_skill(w, heard=["감사합니다."])
    assert out["given"] == 1 and flower.WELCOME in robot.said


def test_ends_swapped_are_offered_the_other_way_up(fast):
    w = World(NEAR, people=[0.0])
    w.swapped = True                                     # 15:25: the head side guessed the wrong way round
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and flower.OFFER in robot.said
    assert w.head_z > 100.0                              # at the offer the head stands above the hand


def test_never_offered_head_down(fast, monkeypatch):
    w = World(NEAR, people=[0.0])
    calls = []

    def side(self, frame, depth, head_at, other_at):     # fine at "raise", below the hand at the offer
        calls.append(1)
        return "head" if len(calls) % 2 else "other"
    monkeypatch.setattr(FakeEyes, "head_side", side)
    out, robot = run_skill(w, stop_after=("torso", 8))
    assert flower.OFFER not in robot.said and out["given"] == 0
    assert any(ph == "putting_back" for ph, _ in robot.open_at)


# ---------- owner, 2026-12-10 ninth run: the wrist camera above the jaws at the offer ----------
def test_the_wrist_camera_is_up_at_the_offer():
    for r in (NEAR, flower.Rose(NEAR.head.copy(), NEAR.free.copy())):     # either way round on the table
        p = _real_choose(r, PLANE, HOME)
        assert isinstance(p, flower.GraspPlan) and p.cam_up is not None and p.cam_up > 0.0
        X = flower._wrist_calib()[1]
        R, f = flower._frame_of(p.offer[0])
        cam = f + R @ X[:3, 3]
        assert cam[2] > flower.tips_of(p.offer[0])[2]       # above the jaws, not hanging below them
        motion.check(p.offer[1])                            # J6 and the other joints within their limits


def test_camera_down_only_when_up_does_not_reach():
    up = flower.GraspPlan(200.0, np.zeros(3), np.array([1.0, 0, 0]), 0.0, 1, [], {}, None, score=1.0, cam_up=60.0)
    down = flower.GraspPlan(200.0, np.zeros(3), np.array([-1.0, 0, 0]), 0.0, 1, [], {}, None, score=9.0, cam_up=-60.0)
    assert flower._best(iter([down, up])) is up and flower._best(iter([down, up]), every=True) is up
    assert flower._best(iter([down])) is down


# ---------- owner, 2026-12-10 evening: FAST, with FAST=False the slow mode of the runs that worked ----------
def flower_with(**consts):
    """manipulation/flower.py run again with module constants set as in its source (e.g. FAST=False)."""
    import importlib.util
    src = Path(flower.__file__).read_text()
    for k, v in consts.items():
        src, n = re.subn(rf"^{k} = .*?(?=\s+#|$)", f"{k} = {v!r}", src, count=1, flags=re.M)
        assert n == 1, k
    spec = importlib.util.spec_from_loader("flower_with", loader=None)
    mod = importlib.util.module_from_spec(spec)
    mod.__file__ = flower.__file__
    sys.modules["flower_with"] = mod
    try:
        exec(compile(src, flower.__file__, "exec"), mod.__dict__)
    finally:
        del sys.modules["flower_with"]
    return mod


def test_fast_false_is_the_slow_mode():
    slow = flower_with(FAST=False)
    assert (slow.JOINT_SPEED, slow.LINE_MM_S, slow.HOLD_MM_S, slow.HOLD_PERCENT) == ("slow", 25.0, 10.0, 50.0)
    assert (slow.APPROACH_MM_S, slow.DESCEND_MM_S, slow.SPEED_CAP_PERCENT) == (25.0, 8.0, 100.0)
    assert slow.KEEP_WRIST_CAM is False
    assert slow.ALIGN_ONE_VIEW is False


def test_fast_is_slow_near_the_table():
    assert flower.FAST and flower.JOINT_SPEED == "route" and flower.LINE_MM_S >= 120.0 and flower.HOLD_MM_S >= 60.0
    assert motion.joint_deg_s(flower.JOINT_SPEED) == motion.JOINT_MAX_DEG_S      # the arm's limit, never over it
    assert flower.LINE_MM_S <= motion.LINEAR_MAX_MM_S and flower.HOLD_PERCENT >= 85.0
    assert flower.APPROACH_MM_S == 25.0 and flower.DESCEND_MM_S == 8.0     # the last approach, the descent, first lift
    assert flower.SPEED_CAP_PERCENT == 100.0
    w = World(NEAR, people=[0.0])
    robot = FakeRobot(w, ["thank you"])
    flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert w.given == 1
    def over(pose):
        t = flower.tips_of(pose)
        return t[2] - flower.table_z(t[0], t[1], PLANE)
    lines = [(c[2], over(c[1])) for c in robot.calls if c[0] == "line"]
    near = [mm_s for mm_s, z in lines if z <= flower.HOVER_MM + 1.0]       # to "hover" and lower
    assert near and max(near) <= flower.APPROACH_MM_S
    assert max(mm_s for mm_s, z in lines) > flower.APPROACH_MM_S         # higher up: faster


class _Cam:
    """vision/wrist_cam.py WristCam without the camera: counts opens, focus changes, frames thrown away, closes."""
    log = []

    def __init__(self, focus="far"):
        self.focus_now, self.cap = focus, object()
        _Cam.log.append(("open", focus))

    def open(self):
        self.cap = object()
        _Cam.log.append(("open", self.focus_now))

    def focus(self, focus):
        if focus != self.focus_now:
            self.focus_now = focus
            _Cam.log.append(("focus", focus))
        return focus

    def _drop(self):
        _Cam.log.append(("drop",))

    def read(self):
        return np.zeros((8, 8, 3), np.uint8)

    def close(self):
        self.cap = None
        _Cam.log.append(("close",))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def test_the_wrist_camera_stays_open_while_fast(monkeypatch):
    from vision import wrist_cam
    monkeypatch.setattr(wrist_cam, "WristCam", _Cam)
    _Cam.log = []
    robot = flower.Robot()
    for f in ("table", "table", "grip", "table"):
        robot.wrist_image(f)
    assert flower.KEEP_WRIST_CAM
    assert _Cam.log == [("open", "table"), ("drop",), ("focus", "grip"), ("focus", "table")]
    robot.close_cameras()
    assert _Cam.log[-1] == ("close",)
    _Cam.log = []
    monkeypatch.setattr(flower, "KEEP_WRIST_CAM", False)              # FAST=False: opened for every picture
    robot.wrist_image("table")
    robot.wrist_image("table")
    assert [e[0] for e in _Cam.log] == ["open", "close", "open", "close"]


def test_the_wrist_camera_is_let_go_at_the_end(fast):
    w = World(NEAR, people=[0.0])
    robot = FakeRobot(w, ["thank you"])
    closed = []
    robot.close_cameras = lambda: closed.append(True)
    flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert closed == [True]


def test_one_align_view_when_the_first_is_within_the_gate(fast, monkeypatch):
    w = World(NEAR, people=[0.0])
    w.gap_err = 0.0                                     # the gap view at "hover" sees the stalk in the gap
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and robot.saved.count("stalk") == 1 and "gap" in robot.saved
    monkeypatch.setattr(flower, "ALIGN_ONE_VIEW", False)                   # FAST=False: the second view as before
    flower.state.update(given=0)
    w = World(NEAR, people=[0.0])
    w.gap_err = 0.0
    out, robot = run_skill(w, heard=["thank you"])
    assert out["given"] == 1 and robot.saved.count("stalk") == 2


def test_one_align_view_needs_the_gap_view_to_agree(fast):
    w = World(NEAR, people=[0.0])
    w.gap_err = 0.0
    w.stalk_shift = flower.ALIGN_GATE_MM + 1.0          # the view over the stalk 4 mm across from the align view
    out, robot = run_skill(w, stop_after=("move", 24))
    assert flower.ALIGN_ONE_VIEW and not any(c[0] == "close" for c in robot.calls)


def test_a_last_resort_grasp_moves_the_rose_slowly(monkeypatch):
    def plan(along):
        return flower.GraspPlan(along, np.zeros(3), np.array([1.0, 0, 0]), 0.0, 1, [], {}, None)
    assert flower.FAST
    assert flower._hold(plan(80.0)) == {"speed": "slow", "holding": 50.0} and flower._hold_mm_s(plan(80.0)) == 10.0
    assert flower._hold(plan(140.0)) == {"holding": True} and flower._hold_mm_s(plan(140.0)) == flower.HOLD_MM_S
    moved = {}
    monkeypatch.setattr(motion, "_speed", 100.0)
    monkeypatch.setattr(motion, "move_joints", lambda j, speed: moved.update(deg_s=motion.joint_deg_s(speed)))
    monkeypatch.setattr(motion, "joints", lambda: list(HOME))
    flower.Robot().move_joints(HOME, **flower._hold(plan(80.0)))
    assert moved["deg_s"] <= motion.JOINT_SPEED["slow"] * 0.5 + 1e-6        # as in the slow mode


# ---------- owner, 2026-12-10 evening (c): roses beyond straight-down reach ----------
TABLE_1455 = [[-128.63, 185.86, -328.93], [316.74, 393.92, -321.67], [86.66, 411.15, -322.61],
              [1.09, 197.1, -328.4], [-79.87, 314.43, -325.75]]     # the five touches of 14:55 (data/flower_table.json)


def test_the_plane_is_trusted_outside_the_touches_only_as_far_as_its_fit():
    s = [3 * flower.plane_sigma_mm(p, TABLE_1455) for p in ((125, 350), (125, 500), (300, 550), (-150, 500))]
    assert s[0] < s[1] < 1.0 and s[2] < 1.0 < s[3]           # inside small, far middle and right fine, far left not
    assert flower.plane_sigma_mm((125, 350), TABLE_1455[:3]) is None   # three touches: no scatter to go by
    p0, n0 = flower.plane_from(TABLE_1455)
    flower.TABLE_FILE.write_text(json.dumps({"point": p0.tolist(), "normal": n0.tolist(), "touches": TABLE_1455}))
    try:
        tri = flower.table_touches()
        assert flower.area_clear((125.0, 500.0), tri)[0] is not None
        assert flower.outside_mm((-180.0, 420.0), tri) < flower.AREA_REACH_MM          # near enough, but the fit
        assert flower.area_clear((-180.0, 420.0), tri) == (None, None)                  # is not sure there
        why = {}
        far_left = rose((-360.0, 420.0), (80.0, 420.0))
        list(flower.candidates(far_left, (p0, n0), HOME, leans=(30.0,), area=tri, band=(180.0, 180.0), why=why))
        assert any("touch the table nearer" in n for n in why[180.0])
    finally:
        flower.TABLE_FILE.write_text(json.dumps({"point": PLANE[0].tolist(), "normal": PLANE[1].tolist()}))


def test_a_far_rose_is_handed_over_leaned(fast, monkeypatch):
    """The far zone end to end in the fakes: LEAN_OK with `hover 30` passed, the five touches of 14:55, a rose
    pointing away whose grasp band lies past straight-down reach: a leaned grasp, the gap view at hover, camera up."""
    p0, n0 = flower.plane_from(TABLE_1455)
    flower.TABLE_FILE.write_text(json.dumps({"point": p0.tolist(), "normal": n0.tolist(), "touches": TABLE_1455}))
    monkeypatch.setattr(flower, "FIRST_TEST", True)
    monkeypatch.setattr(flower, "LEAN_OK", True)
    monkeypatch.setattr(flower, "LEAN_HOVER_FILE", TMP / "hover_lean_ok_far.json")
    monkeypatch.setattr(flower, "HOVER_FILE", TMP / "hover_ok_far.json")
    flower.HOVER_FILE.write_text(json.dumps(flower.hover_key()))
    monkeypatch.setattr(flower, "choose_grasp", _real_choose)
    flower.LEAN_HOVER_FILE.write_text(json.dumps({"30": flower.hover_key()}))
    try:
        far = rose((150.0, 290.0), (150.0, 730.0))            # the grasp band at y 430-530
        w = World(far, people=[0.0])
        w.gap_err = 0.0
        plans = []
        real = flower.FlowerSkill.pick
        monkeypatch.setattr(flower.FlowerSkill, "pick", lambda self, plan: (plans.append(plan), real(self, plan))[1])
        out, robot = run_skill(w, heard=["thank you"])
        assert out["given"] == 1 and plans and abs(plans[0].lean) == 30.0 and plans[0].point[1] > 430.0
        assert plans[0].cam_up > 0 and "gap" in robot.saved
        t = flower.tips_of(plans[0].pose("grasp"))
        corner = t[2] - flower.FINGER_HALF_MM * math.sin(math.radians(30.0))
        assert corner >= flower.table_z(t[0], t[1], (p0, n0)) + flower.TIP_FLOOR_MM - 0.01
    finally:
        flower.TABLE_FILE.write_text(json.dumps({"point": PLANE[0].tolist(), "normal": PLANE[1].tolist()}))


# ---------- the near self-collision (2026-12-10 17:13: the wrist camera nearly hit the torso, STOP) ----------
END_LOOK_1713 = [-215.0, -87.0, 57.0, 39.0, 114.0, -87.0]   # the second look past the stalk's end (offline replay)
NEAR_UP_1713 = [-199.0, -59.0, -96.0, 160.0, 113.0, 67.0]   # the look over the last grasp spot it was going to: STOP


def test_the_move_stopped_at_17_13_is_refused_near_the_body():
    assert flower.path_margin(END_LOOK_1713, NEAR_UP_1713, PLANE) is None
    assert flower.body_path(END_LOOK_1713, NEAR_UP_1713)[0] < flower.BODY_CLEAR_MM
    assert flower.body_clearance(NEAR_UP_1713)[1:] == ("camera", "torso")


def test_the_look_over_the_grasp_spot_keeps_clear_of_the_body():
    got = flower.look_at(np.array([155.0, 241.0]), PLANE, END_LOOK_1713, flower.NEAR_LOOK_HALF_MM)
    assert got is not None
    pose, joints, way = got
    prev = END_LOOK_1713
    for q in way:
        assert flower.body_path(prev, q)[0] >= flower.BODY_CLEAR_MM
        prev = q
    assert np.allclose(way[-1], joints)


def test_the_robot_sends_nothing_that_comes_near_its_body(monkeypatch):
    sent = []
    monkeypatch.setattr(motion, "joints", lambda: list(END_LOOK_1713))
    monkeypatch.setattr(motion, "move_joints", lambda j, speed="slow", wait=True: sent.append(list(j)))
    with pytest.raises(skills.SkillError):
        flower.Robot().move_joints(NEAR_UP_1713)
    assert sent == []


def test_an_arm_near_the_body_after_a_stop_may_only_come_out():
    stop = motion.nearest([154.7, -59.9, -88.9, -212.5, 114.5, 58.1], HOME)   # where the STOP left it
    assert flower.body_clearance(stop)[0] < flower.BODY_CLEAR_MM
    assert flower.path_margin(stop, NEAR_UP_1713, PLANE) is None             # further in
    out = list(stop)
    out[2] += 25.0                                                           # the forearm out, away from the torso
    assert flower.body_clearance(out)[0] > flower.body_clearance(stop)[0]
    assert flower.body_path(stop, out, need=flower.body_need(stop))[0] >= flower.body_need(stop)


def test_the_waist_does_not_turn_with_the_hand_low_over_the_table():
    p = cached_choose(NEAR, PLANE, HOME)
    assert flower.waist_turn_check(p.joints["raise"], 0.0, 30.0, PLANE) is None
    assert "table" in flower.waist_turn_check(p.joints["grasp"], 0.0, 30.0, PLANE)


# ---------- owner, 2026-12-10 17:13: after a drop the arm went down to the old grasp spot closed ----------
ELSEWHERE = rose((60.0, 300.0), (500.0, 330.0))           # where the dropped rose lands


def _drop_lands_elsewhere(w, monkeypatch, hide=False):
    w.tilted_below_mm = 1e4                              # in_hand() never says yes
    w.drop_at_offer = 1
    seen = FakeEyes.stalk_wrist
    monkeypatch.setattr(FakeEyes, "stalk_wrist", lambda self, *a, **k: None if flower.state["phase"] == "turning"
                        else seen(self, *a, **k))        # from the offer the table is out of view
    monkeypatch.setattr(FakeEyes, "head_up", lambda self, frame, depth, centre: True if self.w.held else None)
                                                         # after the drop the torso camera can't tell up there
    move = FakeRobot.move_joints

    def moved(self, *a, **k):
        before = self.w.drop_at_offer
        move(self, *a, **k)
        if before and not self.w.drop_at_offer:
            self.w.rose = self.w.picked = ELSEWHERE
            self.w.torso_sees = not hide
    monkeypatch.setattr(FakeRobot, "move_joints", moved)


def test_a_rose_dropped_elsewhere_is_picked_where_it_lies(fast, monkeypatch):
    w = World(NEAR, people=[0.0])
    _drop_lands_elsewhere(w, monkeypatch)
    out, robot = run_skill(w, heard=["thank you"])
    assert out["drops"] == 1 and out["given"] == 1 and out["picks"] == 2
    assert not any(ph == "putting_back" for ph, _ in robot.open_at)   # opened high, not carried down closed
    ups = [z for ph, z in robot.open_at if ph == "turning"]
    assert ups and min(ups) > TABLE + 100.0              # the open after the drop: up over the table


def test_a_rose_not_seen_lying_is_still_put_back(fast, monkeypatch):
    w = World(NEAR, people=[0.0])
    _drop_lands_elsewhere(w, monkeypatch, hide=True)     # not seen lying: it might still be in the hand
    out, robot = run_skill(w, stop_after=("close", 2))
    assert any(ph == "putting_back" for ph, _ in robot.open_at)


# ---------- owner, 2026-12-10 17:45: the offer point toward the person, OFFER_TIPS only the fallback ----------
def _person_seen(monkeypatch, detail):
    def person(self):
        self.last_person = detail
        return (0.0, 0.0) if detail is not None else None
    monkeypatch.setattr(FakeEyes, "person", person)


def test_the_offer_is_held_toward_the_person(fast, monkeypatch):
    lines = []
    monkeypatch.setattr(flower, "log", lambda m: lines.append(m))
    chest = [-300.0, 1100.0, 300.0]                       # 1.14 m away, a little to the left, chest high
    _person_seen(monkeypatch, {"position_mm": chest[:2] + [0.0], "chest_mm": chest})
    out, robot = run_skill(World(NEAR, people=[0.0]), heard=["thank you"])
    assert out["given"] == 1
    said = [m for m in lines if m.startswith("offer: held at")]
    assert said and "below the chest" in said[0]
    x, y, z = (float(v) for v in re.match(r"offer: held at \((-?\d+), (-?\d+), (-?\d+)\)", said[0]).groups())
    tips = flower.person_offer_tips({"chest_mm": chest})
    assert any(np.allclose((x, y, z), t, atol=1.0) for t, _ in tips)    # one of the points toward them
    assert x < 0 and z > max(t[2] for t in flower.OFFER_TIPS) - 1.0      # to the left, chest high
    assert any(abs(flower.tips_of(call[1])[2] - z) < 1.0 for call in robot.calls if call[0] == "joints")


def test_the_offer_falls_back_to_the_fixed_points(fast, monkeypatch):
    lines = []
    monkeypatch.setattr(flower, "log", lambda m: lines.append(m))
    _person_seen(monkeypatch, {"position_mm": None, "chest_mm": None})
    out, robot = run_skill(World(NEAR, people=[0.0]), heard=["thank you"])
    assert out["given"] == 1 and any(m.startswith("offer: the fixed offer point") for m in lines)


def test_offer_points_stay_within_reach_and_height():
    far = flower.person_offer_tips({"chest_mm": [2500.0, 300.0, 900.0]})
    for (x, y, z), _ in far:
        assert flower.OFFER_REACH_MM[0] - 1 <= math.hypot(x, y) <= flower.OFFER_REACH_MM[1] + 1
        assert abs(math.degrees(math.atan2(-x, y))) <= flower.OFFER_SIDE_DEG + 1e-6
        assert flower.OFFER_Z_MM[0] <= z <= flower.OFFER_Z_MM[1]
    c, _ = flower._waist_frame()
    a = math.radians(30.0)                               # a person the waist then turns 30 deg to
    p = c[:2] + np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]) @ (np.array([0.0, 1100.0]) - c[:2])
    (x, y, _), _ = flower.person_offer_tips({"chest_mm": [*p, 300.0]}, turned=30.0)[0]
    assert abs(math.degrees(math.atan2(-x, y))) < 1.0    # straight ahead after the turn


# ---------- owner, 2026-12-11 13:06: the controller dropped during a descent and the arm hung over the stalk ----------
def test_a_dropped_straight_move_is_finished(monkeypatch):
    target = list(kinematics.pose(HOME))
    target[2] -= 30.0
    now = {"tcp": list(kinematics.pose(HOME)), "sent": 0}

    def move_linear(target, mm_s):
        now["sent"] += 1
        if now["sent"] == 1:
            now["tcp"] = list(target)                    # it got there, but the call's last read dropped
            raise ConnectionError("arm controller closed the connection (get_tcp_pos)")
    monkeypatch.setattr(motion, "move_linear", move_linear)
    monkeypatch.setattr(motion, "tcp", lambda: list(now["tcp"]))
    monkeypatch.setattr(motion, "joints", lambda: kinematics.ik(now["tcp"], HOME))
    monkeypatch.setattr(flower.time, "sleep", lambda s: None)
    flower.Robot().move_line(target, 8.0)                # old code: 'list' object has no attribute 'u'
    assert now["sent"] == 1


def test_a_run_ending_on_a_dropped_controller_lifts_the_hand_and_says_why(fast, monkeypatch):
    w = World(NEAR, people=[0.0])
    line = FakeRobot.move_line

    def drops(self, pose, mm_s=None):
        if mm_s == flower.DESCEND_MM_S and not self.w.held and flower.tips_of(pose)[2] < TABLE + 20:
            line(self, pose, mm_s)                       # down onto the stalk, then the controller is gone
            raise skills.SkillError(flower.NO_CONTROLLER)
        return line(self, pose, mm_s)
    monkeypatch.setattr(FakeRobot, "move_line", drops)
    robot = FakeRobot(w)
    skill = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w))
    with pytest.raises(skills.SkillError):
        skill.run()
    assert robot.said[-1] == flower.ENDED_CONTROLLER
    assert robot.calls[-1][0] == "line" and robot.calls[-1][2] == flower.SAFE_UP_MM_S
    assert abs(flower.tips_of(robot.calls[-1][1])[2] - (TABLE + flower.SAFE_UP_MM)) < 1.0


# ---------- owner, 2026-12-11 13:05: 8 to 9 s from "looking" to the tilted look's picture ----------
def test_one_joint_move_from_home_to_the_tilted_look(fast):
    w = World(NEAR, people=[0.0])
    w.torso_sees = False
    w.look_joints = list(vision_flower.LOOK_JOINTS)
    out, robot = run_skill(w, stop_after=("torso", 2))
    via = flower.tips_of(kinematics.pose(list(HOME[:3]) + list(motion.nearest(w.look_joints, HOME)[3:])))
    look = flower.tips_of(kinematics.pose(w.look_joints))
    moves = [flower.tips_of(c[1]) for c in robot.calls if c[0] == "joints"]
    assert any(np.linalg.norm(m - look) < 1.0 for m in moves)
    assert not any(np.linalg.norm(m - via) < 1.0 for m in moves)         # the old way went through the via pose


class _LensCam(_Cam):
    """_Cam with the real focus values and a lens set without waiting."""

    def __init__(self, focus="far"):
        from vision import wrist_cam
        super().__init__(wrist_cam.focus_value(focus))
        self.cap = self
        self.wrist_cam = wrist_cam

    def set(self, prop, value):
        _Cam.log.append(("lens", value))

    def focus(self, focus):
        return super().focus(self.wrist_cam.focus_value(focus))


def test_the_lens_turns_while_the_arm_moves(monkeypatch):
    from vision import wrist_cam
    monkeypatch.setattr(wrist_cam, "WristCam", _LensCam)
    slept = []
    monkeypatch.setattr(flower.time, "sleep", lambda t: slept.append(t))
    _Cam.log = []
    robot = flower.Robot()
    robot.wrist_image("grip")
    robot.prefocus("table")                              # before the move
    robot._focus_at -= 1.0                               # the move took a second
    robot.wrist_image("table")
    table = wrist_cam.focus_value("table")
    assert _Cam.log[1:] == [("lens", table), ("drop",)]   # no focus wait at the picture: only the old frames dropped
    assert slept == []


# ---------- owner, 2026-12-11: Korean by default, English only after a real English sentence ----------
def test_korean_by_default_even_when_the_app_says_english():
    assert flower.FlowerSkill("planned", "en").robot.lang == "ko"          # the app's "en" is only a hint
    robot = flower.Robot("en")
    flower.FlowerSkill("planned", "en", robot=robot)
    assert robot.lang == "ko"


def test_english_only_after_an_english_sentence():
    assert flower.heard_lang("Okay.", "ko") == "ko"
    assert flower.heard_lang("Thank you.", "ko") == "ko"           # two words: a thank you, but no switch
    assert flower.heard_lang("Oh wow.", "ko") == "ko"
    assert flower.heard_lang("Thank you so much.", "ko") == "en"
    assert flower.heard_lang("감사합니다.", "en") == "ko"
    assert flower.heard_lang("Yes.", "en") == "en"


def test_a_run_switches_to_english_on_an_english_sentence(fast):
    w = World(NEAR, people=[0.0])
    robot = FakeRobot(w, ["Thank you very much."])
    robot.lang = "en"
    flower.FlowerSkill("planned", "en", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.lang == "en"                            # switched by the sentence, not by the app
    w = World(NEAR, people=[0.0])
    robot = FakeRobot(w, ["Thank you."])
    flower.FlowerSkill("planned", "en", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.lang == "ko" and flower.is_thanks("Thank you.") and flower.is_thanks("감사합니다")


def test_the_korean_lines_are_formal():
    lines = [v[1] for k, v in vars(flower).items() if k.isupper() and isinstance(v, tuple) and len(v) == 2
             and all(isinstance(x, str) for x in v) and re.search(r"[가-힣]", v[1])]
    lines += [line[1] for bank in _banks() for line in bank]
    assert lines and not [t for t in lines if re.search(r"(?:요|게요|네요)[.?!]?$", t.strip())]


def test_an_unthanked_rose_is_offered_again_without_end(fast, monkeypatch):
    monkeypatch.setattr(flower, "OFFER_TIMEOUT_S", 0.0)  # nobody thanks: back on the table at once, each time
    w = World(NEAR, people=[0.0])
    out, robot = run_skill(w, heard=[None] * 50, stop_after=("close", 6))
    assert robot.said.count(flower.PUT_BACK) == 5 and out["stopped"] and out["given"] == 0   # only STOP ends it


class _ReachRobot(FakeRobot):
    """The controller has no IK answer for the align pose moved by the align view's correction (2026-12-11 13:58: out
    of reach, the run ended); `times`: it refuses that many straight moves there, then reaches."""

    def __init__(self, world, times=99, ask=True, **kw):
        super().__init__(world, **kw)
        self.first, self.left, self.ask, self.refused = None, times, ask, 0

    def _refuses(self, pose):
        t = flower.tips_of(pose)
        return self.first is not None and self.left > 0 and \
            abs(t[2] - flower.table_z(t[0], t[1], PLANE) - flower.ALIGN_MM) < 5.0 and \
            np.linalg.norm(np.subtract(pose[:2], self.first[:2])) > 3.0

    def reaches(self, pose):
        return not self.ask or not self._refuses(pose)

    def move_joints(self, j, speed=None, holding=False):
        super().move_joints(j, speed, holding)
        if flower.state["phase"] in ("picking", "repicking") and not self.w.held:
            self.first = self.tcp()                      # at the align pose of the plan

    def move_line(self, pose, mm_s=None):
        if self._refuses(pose):
            self.refused += 1
            self.left -= 1
            raise motion.MotionError(f"no IK solution for {[round(v, 1) for v in pose]}: call kine_inverse failed")
        super().move_line(pose, mm_s)


class _OffEyes(FakeEyes):
    """The looks 12 mm off across the stalk (13:56-13:58); the align views see it where it lies."""

    def rose_torso(self, frame, depth, plane):
        r = super().rose_torso(frame, depth, plane)
        return None if r is None else flower.Rose(r.free + [0.0, 12.0, 0.0], r.head + [0.0, 12.0, 0.0])


def _reach_run(monkeypatch, **kw):
    monkeypatch.setattr(flower, "ALIGN_ONE_VIEW", False)
    w = World(NEAR, people=[0.0])
    w.wrist_shift = (0.0, 12.0)
    robot = _ReachRobot(w, heard=["감사합니다"], stop_after=("close", 2), **kw)
    return flower.FlowerSkill("planned", robot=robot, eyes=_OffEyes(w)).run(), robot


def test_a_corrected_align_out_of_reach_is_viewed_lower(fast, monkeypatch):
    out, robot = _reach_run(monkeypatch)
    assert out["given"] == 1 and robot.refused == 0      # not ended: the corrected view from lower down
    assert any(c[0] == "line" and abs(flower.tips_of(c[1])[2] - TABLE - flower.ALIGN_LOWER_MM[0]) < 5.0
               for c in robot.calls)


def test_a_straight_move_out_of_reach_looks_again(fast, monkeypatch):
    out, robot = _reach_run(monkeypatch, times=1, ask=False)   # the controller refuses the move itself, once
    assert robot.refused == 1 and out["given"] == 1      # back up, looked again, picked, given: not ended


def _banks():
    return [v for v in vars(flower).values() if isinstance(v, flower.Bank)]


def _sentences(ko):
    return [x for x in re.split(r"(?<=[.?!])\s+", ko.strip()) if x]


def test_many_warm_lines_for_each_moment():
    sizes = {b.kind: len(b) for b in _banks()}
    assert set(sizes) == {"offer", "welcome", "fell", "remind", "put_back", "put_down", "stop"}
    assert sizes["offer"] >= 100 and sizes["welcome"] >= 100 and sizes["fell"] >= 20
    for bank in _banks():
        lines = list(bank)
        assert len({l[1] for l in lines}) == len(lines) and len({l[0] for l in lines}) == len(lines), bank.kind
        for en, ko in lines:
            assert re.search(r"[가-힣]", ko) and not re.search(r"[가-힣]", en)
            for x in _sentences(ko):                      # 합쇼체 / 해요체, never 반말
                assert re.search(r"(?:니다|니까|시오|요)[.?!]$", x), x
            assert not re.search(r"컷션|커션|당신|오빠|언니|형님|누나|아가씨|여자|남자", ko), ko
            assert "-" not in en + ko and "\u2014" not in en + ko
    before_letting_go = ("offer", "fell", "remind", "put_back")
    for bank in _banks():                                # Lumi's own words must not let go of the rose
        if bank.kind in before_letting_go:
            assert not [l for l in bank if flower.is_thanks(l[0]) or flower.is_thanks(l[1])], bank.kind


def test_a_line_is_not_said_again_soon():
    for bank in _banks():
        said = [bank.pick(hour=14) for _ in range(300)]
        keep = min(flower.RECENT_LINES, len(bank) - 1)
        for i in range(1, len(said)):
            assert said[i] not in said[max(0, i - keep):i], bank.kind
    offers = [flower.OFFER.pick(hour=14) for _ in range(50)]
    for a, b in zip(offers, offers[1:]):                 # nor a sentence of the line before
        assert not set(a.parts) & set(b.parts)


def test_hour_lines_only_at_their_hour():
    morning = {l for l in flower.WELCOME if "아침" in l[1]}
    evening = {l for l in flower.WELCOME if "저녁" in l[1]}
    assert morning and evening
    at_night = {flower.WELCOME.pick(hour=2) for _ in range(400)}
    at_nine = {flower.WELCOME.pick(hour=9) for _ in range(400)}
    assert not at_night & (morning | evening) and at_nine & morning and not at_nine & evening
    timed = re.compile(r"아침|오후|저녁|밤|새벽|morning|afternoon|evening|night")
    for bank in _banks():
        for line, h in bank.lines:
            assert h is not None or not timed.search(line[0] + line[1]), line


class _SpeechRobot(FakeRobot):
    def say(self, line):
        super().say(line)
        self.calls.append(("say", getattr(line, "kind", None), flower.state["phase"]))


def test_speech_only_at_the_offer_after_the_thanks_and_at_stop(fast, monkeypatch):
    monkeypatch.setattr(flower, "_holding", lambda: False)
    w = World(NEAR, people=[0.0])
    robot = _SpeechRobot(w, ["thank you"], stop_after=("close", 2))
    robot.j = motion.nearest(list(motion.poses()["wave_start"]), HOME)   # getting the arm ready first: silent
    monkeypatch.setattr(__import__("tasks.wave_greet", fromlist=["x"]), "lower", lambda *a, **k: None)
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    says = [c for c in robot.calls if c[0] == "say"]
    assert out["given"] == 1 and [k for _, k, _ in says] == ["offer", "welcome", "stop"]
    assert not [c for c in says if c[2] in ("looking", "picking", "repicking", "turning") and c[1] != "stop"]
    k = robot.calls.index(says[1])
    assert any(c[0] == "open" for c in robot.calls[k - 3:k])   # opened first, then the closing line


def test_a_drop_is_said_kindly(fast):
    w = World(NEAR, people=[0.0], drop_on_lift=1)
    out, robot = run_skill(w, heard=["thank you"], stop_after=("close", 3))
    assert flower.FELL in robot.said and out["given"] == 1


class _WaistRobot(FakeRobot):
    """A waist left `off` deg from the front (fetch._waist_to does not turn under 1 deg); front() brings it to 0
    unless `stuck`."""

    def __init__(self, world, off, stuck=False, **kw):
        super().__init__(world, **kw)
        self.waist, self.stuck, self.fronts = off, stuck, 0

    def waist_deg(self):
        return self.waist

    def front(self):
        self.fronts += 1
        if not self.stuck:
            self.waist = 0.0

    def wrist_image(self, focus):
        assert abs(self.waist) <= flower.WAIST_FRONT_DEG, "a wrist look with the waist turned"
        return super().wrist_image(focus)


def test_every_wrist_look_with_the_waist_at_the_front(fast):
    w = World(NEAR, people=[0.0])
    robot = _WaistRobot(w, 0.8, heard=["thank you"], stop_after=("close", 2))
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert out["given"] == 1 and robot.fronts >= 1


def test_a_waist_that_stays_turned_is_refused(fast):
    w = World(NEAR, people=[0.0])
    robot = _WaistRobot(w, 0.8, stuck=True)
    with pytest.raises(skills.SkillError, match=flower.NO_FRONT):
        flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()


def test_the_offer_waits_40_s_with_a_reminder_before():
    assert flower.OFFER_TIMEOUT_S == 40.0 and 28.0 <= flower.REMIND_S <= 30.0 < flower.OFFER_TIMEOUT_S


def test_the_put_back_is_said_as_it_starts(fast, monkeypatch):
    monkeypatch.setattr(flower, "OFFER_TIMEOUT_S", 0.0)
    w = World(NEAR, people=[0.0])
    robot = _SpeechRobot(w, [None] * 20, stop_after=("close", 2))
    flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    k = next(i for i, c in enumerate(robot.calls) if c[0] == "say" and c[1] == "put_back")
    assert robot.calls[k][2] == "putting_back"                 # the rose still in the hand: the motion starts next
    assert any(c[0] in ("joints", "line") for c in robot.calls[k + 1:k + 3])   # the motion goes on at once
    assert len(flower.PUT_BACK) >= 40 and flower.RECENT_LINES >= 15


def test_every_line_is_a_whole_sentence():
    for bank in _banks():
        for en, ko in bank:
            assert re.search(r"(?:다|요|까|시오|세요)[.?!]$", ko), ko
            assert re.search(r"[.?!]$", en), en
            for x in _sentences(ko):
                assert re.search(r"(?:다|요|까|시오|세요)[.?!]$", x), x


import time                                          # noqa: E402
from api import server                               # noqa: E402  the endpoints called as the app does


class _VoiceRobot(FakeRobot):
    """The first time Lumi listens while offering, a voice command comes in through the API's entry `fn`."""

    def __init__(self, world, fn, **kw):
        super().__init__(world, **kw)
        self.fn, self.answers = fn, []

    def hear(self, wait_s):
        if self.fn is not None and flower.state["phase"] in ("offering", "waiting_thanks", "no_person"):
            self.answers.append(self.fn())
            self.fn = None
        return super().hear(wait_s)


def _voice_run(fn, heard=(None,) * 10):
    w = World(NEAR, people=[0.0])
    robot = _VoiceRobot(w, fn, heard=list(heard), stop_after=("close", 2))
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    return out, robot


def test_voice_release_lets_go_without_a_thank_you(fast):
    out, robot = _voice_run(lambda: server.skill_flower_release())
    assert robot.answers == [{"ok": True, "release": True}]
    assert out["given"] == 1 and flower.WELCOME in robot.said


def test_voice_put_back_puts_it_back_now(fast):
    out, robot = _voice_run(lambda: server.skill_flower_put_back())
    assert robot.answers == [{"ok": True}] and out["given"] == 0
    assert flower.PUT_BACK in robot.said                  # the timeout's way, its line said
    assert any(c[0] == "open" and c[1] == "putting_back" for c in robot.calls)


def test_voice_repick_refused_while_held(fast):
    out, robot = _voice_run(lambda: server.skill_flower_repick(), heard=["thank you"])
    a = robot.answers[0]
    assert a["ok"] is False and a["reason"] == flower.STILL_HELD_SAID[1] and out["given"] == 1


def test_voice_commands_refused_when_not_running():
    for fn, said in ((server.skill_flower_release, flower.NOT_RUNNING_SAID),
                     (server.skill_flower_put_back, flower.NOT_RUNNING_SAID),
                     (server.skill_flower_repick, flower.NOT_RUNNING_SAID)):
        a = fn()
        assert a["ok"] is False and a["reason"] == said[1] and re.search(r"[가-힣]+니다\.$", a["reason"])


def test_voice_repick_ends_the_wait_for_a_rose(monkeypatch):
    w = World(NEAR)
    skill = flower.FlowerSkill("planned", robot=FakeRobot(w), eyes=FakeEyes(w))
    monkeypatch.setitem(flower.state, "phase", "no_rose")
    flower._running.set()
    try:
        assert flower.put_back_now()["reason"] == flower.NOT_HOLDING_SAID[1]
        assert flower.release_now()["reason"] == flower.NOT_OFFERING_SAID[1]
        assert flower.repick_now() == {"ok": True}
        t = time.time()
        skill._look_wait(5.0)
        assert time.time() - t < 1.0 and flower._take_command("repick") == "repick"
    finally:
        flower._running.clear()
        flower._set_command(None)


def test_follow_turns_do_not_repeat_the_offer(fast, monkeypatch):
    monkeypatch.setattr(flower, "PERSON_EVERY_S", 0.0)
    monkeypatch.setattr(flower, "REMIND_S", 1e6)
    w = World(NEAR, people=[0.0, 30.0, 0.0, 30.0, 0.0, 30.0])    # the person keeps moving: a follow turn each look
    out, robot = run_skill(w, heard=[None] * 8)
    assert sum(1 for c in robot.calls if c[0] == "turn") >= 3
    assert robot.said.count(flower.OFFER) == 1 and flower.REMIND not in robot.said


def test_the_guest_is_called_by_one_word():
    assert flower.GUEST == "손님"
    every = [l[1] for b in _banks() for l in b] + [v[1] for k, v in vars(flower).items() if k.isupper() and
                                                    isinstance(v, tuple) and len(v) == 2 and isinstance(v[1], str)]
    assert not [t for t in every if "고객님" in t or "{" in t]
    assert any(flower.GUEST in t for t in every)
    assert flower.Line("x.", "{guest}께 드립니다.")[1] == "손님께 드립니다."


def test_no_flirting_no_empty_help_no_word_twice():
    every = [l for b in _banks() for l in b]
    gone = ("미소가 이 장미보다", "아름다운 장미를 소중한 분께", "제 마음도 함께 전해졌으면", "미소와 함께 드리는",
            "도움이 되어 기쁩니다", "예쁘게 아껴")
    assert not [l for l in every if any(g in l[1] for g in gone)]
    for l in every:
        for w in flower.SAY_ONCE:
            assert len(re.findall(w, l[1])) <= 1, l[1]
    assert len(flower.OFFER) >= 100 and len(flower.WELCOME) >= 100


def test_every_put_back_line_says_the_rose_goes_to_the_table():
    for en, ko in flower.PUT_BACK:
        assert "테이블" in ko and "table" in en, ko
        assert not ko.startswith("전혀 서두르지") and ko != "괜찮습니다. 좋은 하루 보내시길 바랍니다."
    assert len(flower.PUT_BACK) >= 40


def test_a_guidance_line_at_most_once_per_10_s(monkeypatch):
    w = World(NEAR)
    robot = FakeRobot(w)
    skill = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w))
    clock = [1000.0]
    monkeypatch.setattr(flower.time, "time", lambda: clock[0])
    for dt in (0.0, 3.0, 3.0, 5.0):                      # at 1000, 1003, 1006, 1011
        clock[0] += dt
        skill._guide(flower.YOUR_LEFT)
        skill._guide(flower.CLOSER)
    assert robot.said.count(flower.YOUR_LEFT) == 2 and robot.said.count(flower.CLOSER) == 2
    assert flower.GUIDE_EVERY_S == 10.0 and "손님 쪽에서 보시기에 왼쪽" in flower.YOUR_LEFT[1]


def test_a_rose_put_down_after_it_was_given_is_asked_about_first(fast):
    w = World(NEAR, people=[10.0], fall_on_release=1)
    out, robot = run_skill(w, heard=["thank you", "lovely", "is it real?"])     # no yes: never picked again
    assert flower.PUT_DOWN_ASK in robot.said and flower.FELL not in robot.said
    assert out["given"] == 1 and out["picks"] == 1


def test_a_yes_to_the_question_comes_through_the_api(monkeypatch):
    monkeypatch.setitem(flower.state, "phase", "put_down")
    flower._running.set()
    try:
        assert server.skill_flower_heard(server.HeardBody(text="네")) ["release"] is True
        assert flower.wait_heard(0.0) == "네"
        assert not flower.heard("아니요") and not flower.heard("is it real?")
        assert flower.repick_now()["ok"] and flower._take_command("repick")   # the talk agent's yes in put_down
    finally:
        flower._running.clear()


import threading                                     # noqa: E402


class _PauseRobot(FakeRobot):
    """Pauses the skill (as POST /skills/flower/pause) at the `at`-th call of `kind`, resumes it 0.3 s later."""

    def __init__(self, w, heard, kind, at=1):
        super().__init__(w, heard)
        self.pause_kind, self.pause_at, self.seen, self.resumed_after = kind, at, 0, []

    def _maybe_pause(self, kind):
        if kind != self.pause_kind:
            return
        self.seen += 1
        if self.seen == self.pause_at:
            assert server.skill_flower_pause()["paused"] is True
            n = len(self.calls)

            def later():
                time.sleep(0.3)
                self.resumed_after.append(len(self.calls) - n)   # nothing moved while paused
                server.skill_flower_resume()
            threading.Thread(target=later, daemon=True).start()

    def move_line(self, pose, mm_s=None):
        self._maybe_pause("move_line")
        return super().move_line(pose, mm_s)

    def hear(self, wait_s):
        self._maybe_pause("hear")
        return super().hear(wait_s)


def test_a_pause_while_offering_holds_and_goes_on(fast):
    w = World(NEAR, people=[0.0])
    robot = _PauseRobot(w, ["thank you"], "hear")
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.resumed_after == [0] and out["given"] == 1 and not flower._paused.is_set()


def test_a_pause_before_the_grasp_looks_again_on_resume(fast):
    w = World(NEAR, people=[0.0])
    robot = _PauseRobot(w, ["thank you"], "move_line")    # the first straight move of the pick, before the close
    out = flower.FlowerSkill("planned", robot=robot, eyes=FakeEyes(w)).run()
    assert robot.resumed_after == [1] and out["given"] == 1   # the move under way ends, no other starts
    assert any("paused before the grasp" in l for l in flower.skills.LOG)


def test_pause_and_resume_refused_when_not_running():
    assert server.skill_flower_pause()["ok"] is False and server.skill_flower_resume()["ok"] is False

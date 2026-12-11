"""Flower hand-over (docs/flower/README.md): Lumi picks the rose off the table by its stalk, turns to the nearest
person, holds it out head-up and lets go when they say thank you (English or Korean). Then it looks again: a rose
put back on the table (or dropped) is picked and offered again. It goes on until STOP.

    python manipulation/flower.py table [n]   # teach the table plane: the closed finger tips on the bare table at
                                              # n places (default 5, at least 3) near its edges, free drive, Enter
                                              # each; the least-squares plane, the grasp area their convex hull
    python manipulation/flower.py plan        # dry run: look (cameras only, the arm does not move), the rose seen,
                                              # the grasp chosen with every waypoint and its joints
    python manipulation/flower.py hover       # the first live check: over the stalk, down to DRY_MM above it,
                                              # nothing closes, back home (are the fingers across the stalk?)
    python manipulation/flower.py hover 15    # the same with the hand leaned 15 (or 30) deg: kept per lean, used
                                              # only with LEAN_OK
    python manipulation/flower.py home        # the empty arm home from wherever it was left (slow, checked)
    python manipulation/flower.py calib       # tip length / wrist camera check by one touch (free drive)
    python manipulation/flower.py run [rl]    # the skill until Ctrl+C (the API's POST /skills/flower runs it)

How a pick is planned (choose_grasp): grasp points every GRIP_STEP_MM along the grippable stalk (GRIP_MM from the
free end, clear of the leaves and the head), the hand turned both ways along the stalk, the fingers straight down
across it (then leaned LEANS about the jaw axis when straight down does not reach). Each candidate must reach, with
the arm's own inverse kinematics (offline, robot/kinematics.py) and the joint limits: the wrist camera's look over
the point, down to the table, close, lift, up high enough for the stalk hanging below the hand, and from there one
checked joint move into an offer pose that holds the stalk upright with the head on top. Scored by the smallest
margin (joint limits, wrist away from J5 = 0, clearance from the head and the table). Nothing reaches: a Regrasp
(pick it where it can be picked, lay it down nearer and turned the best way, look again). Still nothing: Lumi asks
the person to put the rose nearer.

The pick itself (FlowerSkill): hover high over the point, the wrist camera finds the stalk line on the taught table
plane and the grasp is corrected onto it, then straight down (the last part slower) until the closed tips would be
TIP_CLEAR_MM above the table plane (never into it), close, GRIP_SETTLE_S for the full force, lift slowly and look
between the fingers (in_hand: the gripper has no feedback). Missed or dropped: down, open, up, look again, and the next
grasp on the same lie DEEPER_MM lower (not below TIP_FLOOR_MM); MAX_FAILS in a row stop it. Then the stalk upright,
the waist and head turned to the nearest person (nobody: straight ahead, and looked for again while waiting), "here
is a rose", and the hand opens only on a thank you heard while offering.

Every move is checked before it starts (IK, joint limits, J1 / J4 / J6 flips, the head, the table, the rose's
ends); STOP (skills.cancel) ends it at once; FAST=False brings back the slow mode of the first real runs.
"""
import json
import math
import queue
import random
import re
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from manipulation import skills
from robot import gripper
from robot import kinematics
from robot import motion
from vision import calib

ROOT = Path(__file__).resolve().parents[1]
TABLE_FILE = ROOT / "data" / "flower_table.json"      # the taught table plane (`table`), local
WRIST_CALIB = ROOT / "data" / "wrist_cam_calib.json"  # the wrist camera on the flange (vision/wrist_calib.py), local
LOOKS_DIR = ROOT / "logs" / "flower_looks"             # every wrist look picture, time in the name (local, git-ignored)
TABLE_TOUCHES = 5            # `table`: this many touches by default, near the table's edges (owner, 14:00: 3 left the
                             # far roses outside the triangle)
TABLE_FIT_MM = 2.0           # ... each at most this far off their least-squares plane, else touch again
HOVER_FILE = ROOT / "data" / "flower_hover_ok.json"   # `hover` passed with the owner's yes (FIRST_TEST needs it), local
LEAN_HOVER_FILE = ROOT / "data" / "flower_hover_lean_ok.json"   # `hover 15` / `hover 30` passed, by lean, local

# ---------- the hand and the rose (measured by the owner, docs/private/flower/PLAN.md) ----------
TIP_FLANGE_MM = (-0.8, 2.8, 122.0)  # the finger gap's centre at the tips in the flange frame: (1, 1, 122) from two
                             # near-vertical touches of the closed tips (2026-12-09), moved 2.5 mm along the jaw axis
                             # (J_F) to the open gap's centre the wrist camera sees (2026-12-10 15:01 hover, 2.4-2.6 mm)
STALK_AXIS_DEG = 45.0        # a stalk held between the fingers runs this way in the flange's x-y plane (the jaws
                             # close square to it). From the held stalk in logs' wrist_grip.jpg (2026-12-09) through the
                             # wrist camera calibration: 40-45 deg, +-10. Check at the first hover (README "Morning")
ROSE_MM = 510.0              # the whole rose
STALK_G = 10.0               # g, the stalk with its leaves (estimate; the leaves begin at 300 mm)
HEAD_G = 15.0                # g, the head (estimate): the centre of mass lies toward the head, past the grippable part
COM_MM_PER_POINT = 40.0      # grasp choice: one score point less per this many mm from the centre of mass (in the
                             # grippable part): a short lever arm does not twist the stalk out of the fingers
GRIP_MM = (20.0, 240.0)      # grasp this far from the free end: the leaves begin at ~270-300 (the free end seen up to
                             # 20-30 mm off); 2026-12-10 13:43-13:48: every grasp at 280 missed by the leaves
GRIP_BAND_MM = (140.0, 240.0)   # one equal band (owner, 2026-12-10 13:00: the grasps at 140-160 lifted level, only
                             # the upright offer was missing): the best scored grasp in it (reach, J5 and joint margins,
                             # the held rose's clearance on the way up), no preference inside; lower only as a last resort
LEAF_MM = 9.0                # green this wide across the stalk line in the straight-down wrist picture: a leaf (the
                             # stalk 4-6 mm, a leaf 11 mm and more where it starts)
LEAF_CLEAR_MM = 70.0         # no grasp this near a leaf along the stalk (13:48: the leaves 60 mm past the grasp, missed)
LEAF_HALF_MM = 25.0          # the strip across the stalk line looked at for green
LEAF_HSV = ((25, 85), 35, 40)   # green in plain HSV: H range, S and V at least (stalk H ~50, leaves H 27-37; the table,
                             # the paper and its grey squares S under 20)
HEAD_MM = 70.0               # the head: the last part of the rose
STALK_MM = 4.0               # thickness (knots every few cm are thicker)
GRIP_STEP_MM = 20.0          # grasp points this far apart along the stalk
LEANS = (0.0, 15.0, 30.0)    # deg the hand leans about the jaw axis, straightest first (reach past y ~400: PLAN)
FINGER_HALF_MM = 6.0         # half a finger's width along the stalk: a leaned hand brings that corner lower (estimate)

# ---------- heights (mm, over the taught table plane) ----------
TIP_CLEAR_MM = 0.0           # the closed tips this far above the taught table plane at the grasp (owner, 2026-12-10
                             # 13:50: at 0.5 the later grasps did not reach deep enough and slipped; 1.5 held the stalk
                             # only partly at the first live test)
TIP_FLOOR_MM = -1.0          # never lower than this over the taught plane, deeper tries included (owner)
DEEPER_MM = 0.5              # a real miss (the stalk seen still lying): the next try on the same lie this much lower
LIE_MOVED_MM = 15.0          # a stalk seen this far off the rose no grasp reached: it was moved (plan again)
DEPTH_RESET_MM = 40.0        # the depth (and a leaf limit) starts again only when two estimates from the same kind of
                             # look (torso, wrist tilted, wrist straight down) differ this much: the tilted look's
                             # ~130 mm offset to the straight-down one is no new lie
ALIGN_MM = 200.0             # the tips this high over the grasp point while the wrist camera finds the stalk (PLAN 4a)
HOVER_MM = 30.0              # from here the last part down runs at DESCEND_MM_S
LIFT_MM = 40.0               # first lift after closing, slow, then in_hand()
LIFT2_MM = 120.0             # in_hand() not sure / no at LIFT_MM: on up slowly to here and look again (a tilted stalk
                             # with its other end still dragging can look empty between the fingers)
LYING_MM = 10.0              # the wrist camera's stalk line this near the grasp point (or the point under the hand):
                             # the rose lies there. in_hand() said no on held stalks (2026-12-10 12:14, 3 of 3 picks):
                             # with the gripper closed above LIFT_MM it is held unless the stalk is seen lying so
HEAD_ASIDE_MM = 60.0         # a red head this near the stalk's line (across it) ...
HEAD_REACH_MM = 250.0        # ... and at most this far past one end of the stalk seen tells which end is the head
END_LOOK_PAST_MM = 130.0     # the wrist looks along the stalk: centred this far past each end seen (the head's middle
                             # lies ~145 mm past the stalk seen: the lifted last part is lost)
END_LOOK_HALF_MM = 90.0      # ... with this much table around that point in the picture
NEAR_LOOK_HALF_MM = 110.0    # after a miss or a put-back the wrist looks from where the arm is (over the last grasp
                             # spot), then a little higher with this much table around that spot (tips ~250 mm over
                             # it), and only then the full look from home
LYING_Z_MM = 30.0            # a rose the torso camera sees counts as lying on the table with both ends this near it ...
LYING_LENGTH = 0.6           # ... and at least this much of ROSE_MM long seen from above (a held one hangs upright)
TAIL_CLEAR_MM = 40.0         # the stalk's free end (it hangs below the hand once upright) this far above the table
RAISE_HIGHER_MM = (60.0, 120.0)   # "raise" this much higher next when no upright offer is clear from the full height
RAISE_MM = (220.0, 180.0, 140.0)   # tips over the table at "raise" when the full height (along + TAIL_CLEAR_MM + 15 mm,
                             # the stalk could hang straight down there) does not reach: straight down over the grasp
                             # spot near the base, 255 mm and more needs J5 past its limit (2026-12-10 12:13, every
                             # 200-280 mm grasp); the joint move up to the offer still keeps the held rose
                             # TAIL_CLEAR_MM over the table at every point (path_margin)
CARRY_MM = 80.0              # a regrasp carries the rose this high (still lying) to where it lays it down
PLACE_EXTRA_MM = 3.0         # ... and lets go of it this much higher than it was picked
UNSURE_DROP_MM = 10.0        # not sure what is between the fingers: let go this much above the grasp height (the
                             # fingers may be closed on nothing, they must not come down to TIP_CLEAR_MM)
SEEN_AREA = ((-500.0, 550.0), (200.0, 800.0))   # mm (x, y): a rose seen with an end outside this (+ AREA_MARGIN_MM)
                             # is not on the table (2026-12-10: a pink flower in the room seen at y 829); estimate, the
                             # table's far edge is not measured
AREA_MARGIN_MM = 20.0
AREA_REACH_MM = 150.0        # FIRST_TEST: a grasp point at most this far outside the touched table area (the plane
                             # is extrapolated there: 2026-12-10 12:53, the triangle's top vertex at y 393 left every
                             # rose further out unpicked) ...
AREA_CLEAR_PER_MM = 0.5 / 150.0   # ... with the tips this much higher per mm outside it ...
AREA_CLEAR_MAX_MM = 0.5      # ... at most this much (owner, 13:50)
PLANE_SIGMA_MIN_MM = 0.2     # the touches' scatter about their plane counted at least this (the arm's repeatability)
PLANE_3SIGMA_MAX_MM = 1.0    # outside the touched area only where the plane fit puts the table within this (3 sigma):
                             # the far zone needs no leaned touches (their finger corner is one more estimate)
TABLE_AREA = ((-300.0, 350.0), (270.0, 800.0))   # mm (x, y) where a rose may be laid down; estimate: the tips touched
                             # the table at y 300-330 and the torso camera sees it to y 889 (PLAN); confirm with owner

# ---------- the looks ----------
ZONE = ((-50.0, 300.0), (250.0, 450.0))   # the near zone (x, y mm): straight-down picks reach it (PLAN "Reach")
LOOK_TIPS_MM = (300.0, 250.0, 350.0, 200.0)   # the tips this high over the table at the wrist camera's look
LOOK_SHIFTS = tuple((dx, dy) for dy in (0.0, -50.0, -100.0, -150.0, 50.0) for dx in (0.0, -50.0, 50.0, -100.0, 100.0))
                             # mm the look's tips may stand off the middle of the part it looks at (the camera
                             # sits off the flange axis and looks slanted, vision/wrist_calib.py)
LOOK_YAWS = tuple(range(0, 360, 30))      # deg the look's straight-down hand may be turned
LOOK_MARGIN_PX = 10          # the corners of the part looked at at least this far inside the wrist picture
ALIGN_LOWER_MM = (160.0, 120.0)   # the corrected align pose out of reach (13:58: no IK 200 mm over a grasp at y 361,
                             # the arm reaches straight down only to y ~385 there): the align view this high instead
ALIGN_MAX_MM = 25.0          # the wrist camera's stalk line further than this from the planned point: look again
ALIGN_MAX_DEG = 25.0         # ... or turned more than this
ALIGN_GATE_MM = 3.0          # no close unless the stalk line seen from the corrected pose is this near the grasp
                             # point across the fingers (4.5 mm room each side; calibration up to 3.7 mm off)
GAP_FIX_MIN_MM = 0.5         # over the stalk (HOVER_MM up): the stalk further than this from the finger gap's centre in
                             # the same wrist picture: the hand moves across onto it ...
GAP_FIX_MAX_MM = 6.0         # ... unless further than this (the gap is ~14 mm): look again
ALIGN_FIXES = 1              # corrections after the first before looking again
IN_HAND_READS = 3            # in_hand() read this often while it can't tell (None); at the offer also while it says no

# ---------- the offer ----------
OFFER_TIPS = ((0.0, 560.0, 60.0), (60.0, 560.0, 60.0), (-60.0, 540.0, 60.0), (0.0, 500.0, 120.0),
              (80.0, 520.0, 20.0), (0.0, 620.0, 20.0))   # mm, the held point; "give" holds the hand out near (-20, 640, 13)
OFFER_TOWARD = True          # the offer point worked out toward the person the body cameras see; OFFER_TIPS the fallback
OFFER_GAP_MM = 450.0         # the held point this far short of the person's chest (their arm reaches the rest)
OFFER_REACH_MM = (480.0, 640.0)   # the held point's distance from the arm's base (OFFER_TIPS lie 500 to 620 mm out)
OFFER_SIDE_DEG = 45.0        # and at most this far to the side of the arm's front (after the waist turn)
OFFER_BELOW_CHEST_MM = 150.0 # the held point this far below the chest the torso camera measures ...
OFFER_Z_MM = (20.0, 200.0)   # ... within these heights (arm base frame; OFFER_TIPS hold it at 20 to 120)
OFFER_NEAR = ((0.0, 0.0, 0.0), (-40.0, 0.0, 0.0), (0.0, 0.0, -40.0), (-40.0, 0.0, -40.0), (0.0, 10.0, 0.0),
              (-40.0, 10.0, -40.0), (-80.0, 0.0, -80.0), (0.0, 20.0, -40.0), (-80.0, 20.0, -80.0))   # (mm nearer, deg toward the front,
                             # mm higher) tried in turn when the point toward the person does not pass the checks
OFFER_YAWS = (90.0, 60.0, 120.0, 30.0, 150.0, 0.0, 180.0)   # deg the fingers point (90 = ahead, +y), the first preferred
WAIST_MAX_DEG = 30.0         # deg the waist turns to the person at most, the head covers the rest (as wave_greet)
FOLLOW_DEG = 20.0            # deg the person may move off before Lumi turns to them again while offering
PERSON_EVERY_S = 3.0         # s between looks for the person while offering

# ---------- checks ----------
PATH_POINTS = 21             # points checked on every joint move (offline forward kinematics), as arm_route
PATH_SAG_MM = 20.0           # an empty hand's joint move dips at most this much below both ends
ROSE_HEAD_CLEAR_MM = 220.0   # the held rose this far from the head's turning centre (estimate, under the gripper's 245)
GOOD_SCORE = 8.0             # a candidate this good is taken at once (deg / 10 mm of margin)
REGRASP_PICKS = 3            # picks tried for a regrasp ...
REGRASP_S = 30.0             # ... for at most this long

# ---------- speed ----------
FAST = True                  # the speed-ups of 2026-12-10 evening, after every run of the slow mode picked and offered
                             # the rose: normal speed off the table, the wrist camera kept open, no second align view
                             # when the first is within the gate. False: the slow mode of those runs, all at once
JOINT_SPEED = "route" if FAST else "slow"    # motion.JOINT_SPEED: 60 (motion.JOINT_MAX_DEG_S, the Cobo pi limit) /
                             # 20 deg/s at the app's 100 %, empty hand (owner, 2026-12-11: the most that is safe
                             # outside the descent onto the stalk and the first lift; was 50)
LINE_MM_S = 120.0 if FAST else 25.0          # straight moves in the air, empty hand (motion.LINEAR_MAX_MM_S 150; was 60)
APPROACH_MM_S = 25.0         # "align" down to "hover", the last approach to the stalk: slow in both modes
DESCEND_MM_S = 8.0           # the last HOVER_MM down to the stalk and the first lift: slow in both modes
HOLD_MM_S = 60.0 if FAST else 10.0           # straight moves with the rose in the hand (above the first lift; was 30)
ALIGN_ONE_VIEW = FAST        # the first align view already within ALIGN_GATE_MM and ALIGN_ONE_VIEW_DEG: corrected on
ALIGN_ONE_VIEW_DEG = 2.0     # the way down to "hover", no second view (it found 0.0-0.3 mm every time). The stalk line
                             # of the gap view at "hover" is then the second view: within ALIGN_GATE_MM of the grasp point
KEEP_WRIST_CAM = FAST         # the wrist camera open for the whole run (opened and closed for every picture: 3.3 s
                             # each, 8+ pictures a round), its focus changed in place (0.8 s)
GENTLE_BELOW_MM = GRIP_BAND_MM[0]   # FAST: a grasp nearer the free end than this (a last resort, the head's weight far
                             # out: at 80 mm the rose slipped out on the way to the offer, 17:13) moves with the slow
                             # mode's HOLD speeds
HOLD_PERCENT = 85.0 if FAST else 50.0        # joint moves with the rose in the hand (up to head-up, to the offer, back):
                             # this % of JOINT_SPEED and of its acceleration (motion scales both): 51 deg/s (was 70 %
                             # of 50, 35 deg/s; the last-resort grasps keep the slow mode's 50 % of 20)
GRIP_SETTLE_S = 0.5          # s after the close before lifting: the gripper reaches its full force
SPEED_CAP_PERCENT = 100.0    # the app's arm speed slider counts at most this (it may stand at 150 %), in both modes
WAIST_FRONT_DEG = 0.3        # the waist this near the front for every wrist look: the arm sits on the waist, 1 deg off
                             # turns the table zone ~6 mm in the arm frame (fetch._waist_to leaves up to 1 deg)
WAIST_STEP_DEG = 10.0        # the waist turns in steps this big at most, STOP looked at between them

# ---------- first test mode ----------
FIRST_TEST = True            # the first live runs (owner, 2026-12-10): straight-down grasps only (lean 0), the grasp
                             # point inside the area of the table touches (`table`), no regrasp, and the skill
                             # refuses until `hover` was run and the owner said the fingers stood across the stalk
                             # (HOVER_FILE with this STALK_AXIS_DEG). False only after first runs worked
LEAN_OK = False              # FIRST_TEST with leaned grasps too (straight down reaches only y <= ~350-400 mm): each lean
                             # of LEANS only after `hover <lean>` passed for it (LEAN_HOVER_FILE); FIRST_TEST's other
                             # gates stay. Off until the owner has watched the leaned hovers

# ---------- the loop ----------
MAX_FAILS = 3                # misses, drops or "can't tell" in_hand() in a row, then the skill stops (a reason)
OFFER_TIMEOUT_S = 40.0       # (owner, 2026-12-11; was 60) s held out without a thank you: the rose back on the table, then looking again
HOME_NEAR_DEG = 5.0          # the arm must stand this near its home pose at the start (else a held rose could drop)
LOOK_EVERY_S = 3.0           # nothing on the table: look again this often
HEAR_S = 6.0                 # s one listen for "thank you" lasts
REMIND_S = 29.0              # (was 45; before OFFER_TIMEOUT_S) s offering without a thank you before Lumi says how to take it (again)
SETTLE_S = 0.5               # s after the fingers opened before looking between them
GRIP_RETRIES = 3             # a gripper command lost by the controller is sent again
READ_TRIES = 6               # a controller read that drops (it closes the JSON connection now and then) is asked again
READ_BACKOFF_S = 0.5         # ... after this, longer each time (every ask opens a new connection: a reconnect)
MOVE_TRIES = 3               # a move whose call dropped: sent again only from a point on its checked way (at most so often)
ON_WAY_DEG = 2.0             # joints this near the straight joint line start -> target count as on the checked way
ON_WAY_MM = 2.0              # ... the tips this near a straight move's line (and the hand turned at most ON_WAY_DEG)
STILL_S = 5.0                # s to wait for the arm to stand still before judging where a dropped move left it
NEAR_ASK_S = 60.0            # "please move it" said again at most this often while the rose lies where it was
SPEAK_MAX_S = 15.0           # s a line of Lumi's may take before listening starts anyway
WRIST_LOOK_S = 20.0          # nothing seen: the arm goes round the wrist camera's looks at most this often (the
                             # torso camera looks every LOOK_EVERY_S without moving anything)
DRY_MM = 15.0                # `hover`: the tips stop this far above the stalk (the morning check, nothing closes)

# ---------- words (English, Korean) ----------
GUEST = "손님"                # how Lumi calls the guest in its lines ({guest}); owner, 2026-12-11: 손님 rather than 고객님
                             # (pending the final word: switch here only)


class Line(tuple):
    """One spoken line (English, Korean) from a Bank, `kind` the bank's name, `parts` the pieces it was put
    together from."""

    def __new__(cls, en, ko, kind="", parts=()):
        line = super().__new__(cls, (en, ko.replace("{guest}", GUEST)))
        line.kind, line.parts = kind, tuple(parts) or ((en, ko),)
        return line


class Bank:
    """Lines for one moment of the skill, said at random: never one of the last RECENT_LINES again, nor (a line put
    together from two sentences) one sharing a sentence with the last RECENT_PARTS (owner, 2026-12-11: the same few
    lines over and over). An entry (en, ko, (h0, h1)) is said only from h0 to h1 o'clock KST. A Bank equals any Line
    drawn from it, so `OFFER in robot.said` holds for every offer line."""

    def __init__(self, kind, lines=(), firsts=(), seconds=()):
        self.kind, self.recent = kind, []
        self.lines = [(Line(e[0], e[1], kind), e[2] if len(e) > 2 else None) for e in lines]
        for a in firsts:                                # every first sentence with every second, but a word of
            for b in seconds:                           # SAY_ONCE in both: not ("감사합니다. ... 감사합니다.")
                if any(re.search(w, a[1]) and re.search(w, b[1]) for w in SAY_ONCE):
                    continue
                self.lines.append((Line(f"{a[0]} {b[0]}", f"{a[1]} {b[1]}", kind, (a[:2], b[:2])),
                                   b[2] if len(b) > 2 else None))

    def pick(self, hour=None):
        hour = kst_hour() if hour is None else hour
        fit = [line for line, h in self.lines if h is None or h[0] <= hour < h[1]]
        recent = self.recent[-min(RECENT_LINES, len(fit) - 1):] if len(fit) > 1 else []
        used = {part for line in self.recent[-RECENT_PARTS:] for part in line.parts}
        fresh = [line for line in fit if line not in recent]
        line = random.choice([x for x in fresh if not used & set(x.parts)] or fresh or fit)
        self.recent = (self.recent + [line])[-RECENT_LINES:]
        return line

    def __iter__(self):
        return (line for line, _ in self.lines)

    def __len__(self):
        return len(self.lines)

    def __eq__(self, other):
        return other is self or getattr(other, "kind", None) == self.kind

    __hash__ = object.__hash__


SAY_ONCE = (r"감사", r"행복", r"기쁘|기쁩|기뻐|기쁨", r"고맙")   # at most once in a line put together from two
RECENT_LINES = 20            # a bank's line is not said again until this many others were
RECENT_PARTS = 3             # ... nor a sentence of the last this many lines
KST_UTC_H = 9                # Korea time: UTC + 9, for the lines of an hour of the day


def kst_hour():
    return (time.gmtime().tm_hour + KST_UTC_H) % 24


# Lumi speaks during a run only: at the offer, after the thank you (the gripper open first), at a drop, at the
# reminder, at the put-back and at STOP (owner, 2026-12-11); getting ready, looking, the pick and the way back are
# silent (logged). Korean: formal polite (합쇼체), warm, gender-neutral, for an office lobby. No thank-you words in a
# line said before the rose is let go (the mic may hear Lumi, and a heard thank you lets go): only WELCOME and
# STOP_SAID may thank.
OFFER = Bank("offer", lines=[
    ("Here is a rose for you.", "장미 여기 있습니다."),
    ("This rose is for you. Would you take it?", "{guest}을 위해 준비한 장미입니다. 받아 주시겠습니까?"),
    ("Please accept this rose.", "이 장미를 받아 주십시오."),
    ("A rose for a wonderful guest.", "소중한 {guest}께 장미를 드립니다."),
    ("A rose prepared by Cutshion.", "쿳션에서 준비한 장미입니다."),
], firsts=[
    ("This rose was prepared for you.", "{guest}을 위해 준비한 장미입니다."),
    ("A rose for you, our guest today.", "오늘 찾아 주신 {guest}께 장미를 드립니다."),
    ("Here is a rose as a gift.", "장미 한 송이를 선물로 드립니다."),
    ("A rose from Cutshion, given with care.", "쿳션이 마음을 담아 드리는 장미입니다."),
    ("I chose this rose with care.", "정성껏 고른 장미를 드립니다."),
    ("I have a small gift for you.", "작은 선물을 준비했습니다."),
    ("Here is a fragrant rose for you.", "향기로운 장미 한 송이를 드립니다."),
    ("This rose is for you.", "이 장미는 {guest}을 위한 것입니다."),
    ("A rose, with how glad I am to see you.", "반가운 마음을 담아 장미를 드립니다."),
    ("I brought a rose for you.", "{guest}께 드릴 장미를 가져왔습니다."),
    ("I hand you this rose with warm wishes.", "따뜻한 마음을 담아 장미를 전해 드립니다."),
    ("Here is a rose in full bloom.", "활짝 핀 장미를 드립니다."),
], seconds=[
    ("May your day bloom like this rose.", "이 장미처럼 오늘 하루도 활짝 피어나시길 바랍니다."),
    ("May good things fill your day like its fragrance.", "장미 향기처럼 좋은 일만 가득하시길 바랍니다."),
    ("I would be very glad if you took it.", "받아 주시면 정말 기쁘겠습니다."),
    ("I hope it makes your day a little sweeter.", "{guest}의 하루가 더 향기로워지길 바랍니다."),
    ("I wish you good health and happiness.", "늘 건강하고 행복하시길 바랍니다."),
    ("I hope it brings you a little joy.", "작은 기쁨이 되었으면 좋겠습니다."),
    ("May you always have reasons to smile.", "언제나 웃을 일이 가득하시길 바랍니다."),
    ("May your day be calm and pleasant.", "편안하고 좋은 하루 되시길 바랍니다."),
    ("May it brighten your heart too.", "마음까지 환해지시길 바랍니다."),
    ("May every moment be a happy one.", "함께하는 모든 순간이 즐거우시길 바랍니다."),
    ("Please take it by the stalk.", "줄기를 잡아 받아 주십시오."),
    ("May everything you do go well.", "하시는 모든 일이 잘 되시길 바랍니다."),
])
WELCOME = Bank("welcome", firsts=[
    ("Thank you for accepting it.", "받아 주셔서 감사합니다."),
    ("I'm glad you took it.", "받아 주셔서 저도 기쁩니다."),
    ("The pleasure is mine.", "제가 더 기쁩니다."),
    ("It was an honour to give it to you.", "장미를 드릴 수 있어서 영광입니다."),
    ("I'm happy you accepted it so kindly.", "기쁘게 받아 주셔서 행복합니다."),
    ("I'm glad it reached you.", "{guest}께 전해 드릴 수 있어서 기쁩니다."),
    ("I'm glad the rose found a good home.", "좋은 분께 장미가 가서 기쁩니다."),
    ("Thank you for taking it so kindly.", "소중히 받아 주셔서 감사합니다."),
    ("That warms my heart.", "제 마음도 따뜻해집니다."),
    ("I'm glad the rose reached you safely.", "장미가 잘 전해져서 다행입니다."),
], seconds=[
    ("Enjoy your time with the rose.", "장미와 함께 즐거운 시간 보내시길 바랍니다."),
    ("Have a fragrant day.", "오늘 하루도 향기롭게 보내시길 바랍니다."),
    ("May only good things come your way.", "좋은 일만 가득하시길 바랍니다."),
    ("Please come again.", "다음에 또 들러 주십시오."),
    ("I wish you happiness always.", "늘 행복하시길 바랍니다."),
    ("I hope to see you again.", "또 뵙기를 기대하겠습니다."),
    ("May all your work go well.", "하시는 일마다 좋은 결과 있으시길 바랍니다."),
    ("Please enjoy its fragrance.", "장미 향기를 마음껏 즐겨 주십시오."),
    ("Have a wonderful time.", "즐거운 시간 되십시오."),
    ("I wish you health and peace.", "건강하고 평안하시길 바랍니다."),
    ("Thank you for visiting Cutshion.", "쿳션을 찾아 주셔서 감사합니다."),
    ("Have a lovely morning.", "상쾌한 아침 보내십시오.", (5, 12)),
    ("Have a pleasant afternoon.", "편안한 오후 보내십시오.", (12, 18)),
    ("Have a peaceful evening.", "평안한 저녁 보내십시오.", (18, 24)),
])
FELL = Bank("fell", firsts=[
    ("Oops, it fell.", "앗, 떨어졌네요."),
    ("Sorry, the rose slipped.", "죄송합니다. 장미가 미끄러졌습니다."),
    ("Oh, I dropped the rose.", "이런, 장미를 놓쳤습니다."),
    ("Sorry, I let it slip.", "죄송합니다. 놓치고 말았습니다."),
    ("Oops, the rose dropped.", "앗, 장미가 떨어졌습니다."),
], seconds=[
    ("I'll pick it up and bring it to you again.", "다시 집어서 드리겠습니다."),
    ("I'll bring it right back.", "금방 다시 가져다 드리겠습니다."),
    ("Just a moment, please.", "잠시만 기다려 주십시오."),
    ("I'll pick it up once more.", "한 번 더 집겠습니다."),
    ("I'll pick it up again carefully.", "조심스럽게 다시 집겠습니다."),
])
REMIND = Bank("remind", [
    ("Please take it by the stalk.", "줄기를 잡아 주십시오."),
    ("You can take the rose by its stalk.", "장미 줄기를 잡으시면 됩니다."),
    ("Please hold the stalk, and I'll let go.", "줄기를 잡아 주시면 제가 놓아 드리겠습니다."),
    ("The rose is waiting for you.", "장미가 {guest}을 기다리고 있습니다."),
    ("Please take the rose whenever you're ready.", "편하실 때 장미를 받아 주십시오."),
    ("Hold the stalk gently, please.", "줄기를 살며시 잡아 주십시오."),
    ("This rose is yours. Please take it.", "이 장미는 {guest}의 것입니다. 받아 주십시오."),
    ("Take it by the stalk, it's safe there.", "줄기 쪽을 잡으시면 안전합니다."),
    ("I'm holding it out for you.", "{guest}께 장미를 내밀고 있습니다."),
    ("Please reach for the stalk, I'll hold it steady.", "줄기를 잡아 주십시오. 제가 단단히 들고 있겠습니다."),
])
PUT_BACK = Bank("put_back", firsts=[      # said as the put-back starts, the rose still in the hand
    ("That's all right. I'll put the rose back on the table.", "괜찮습니다. 장미는 테이블에 다시 두겠습니다."),
    ("I'll set the rose back on the table for now.", "지금은 장미를 테이블에 다시 놓겠습니다."),
    ("I'll put the rose back in its place on the table.", "장미는 테이블 위 제자리에 두겠습니다."),
    ("I'll lay the rose gently back on the table.", "장미를 테이블에 조심스럽게 내려놓겠습니다."),
    ("All right. I'll take the rose back to the table.", "알겠습니다. 장미를 테이블로 다시 가져가겠습니다."),
], seconds=[                                 # every first sentence says the rose goes back to the table (review)
    ("Just call me whenever you'd like it.", "원하시면 언제든 불러 주십시오."),
    ("Just let me know whenever you'd like it.", "필요하시면 언제든 말씀해 주십시오."),
    ("I'll offer it again whenever you like.", "원하실 때 다시 드리겠습니다."),
    ("It will be waiting right here.", "이곳에서 기다리고 있겠습니다."),
    ("Please come back whenever it suits you.", "편하실 때 다시 찾아 주십시오."),
    ("I hope you have a relaxing time at Cutshion.", "쿳션에서 편안한 시간 보내시길 바랍니다."),
    ("You can call me anytime.", "언제든 다시 불러 주셔도 좋습니다."),
    ("I'll offer it again in a little while.", "조금 뒤에 다시 한번 드려 보겠습니다."),
    ("I hope you have a good day.", "좋은 하루 보내시길 바랍니다."),
])
PUT_DOWN_ASK = Bank("put_down", [        # a rose on the table after one was given: the guest put it down (review)
    ("You put the rose down. Shall I give it to you again?", "장미를 내려놓으셨습니다. 다시 드려도 되겠습니까?"),
    ("I see the rose on the table. Would you like it again?", "장미가 테이블에 있습니다. 다시 받으시겠습니까?"),
    ("The rose is back on the table. Shall I bring it again?", "장미가 다시 테이블에 있습니다. 다시 가져다 드려도 되겠습니까?"),
    ("Would you like the rose again?", "장미를 다시 받으시겠습니까?"),
    ("Shall I hand you the rose again?", "장미를 다시 건네 드려도 되겠습니까?"),
    ("The rose is on the table. Just say yes if you'd like it.", "장미가 테이블에 있습니다. 원하시면 네라고 말씀해 주십시오."),
])
STOP_SAID = Bank("stop", [
    ("I'll stop here.", "여기서 멈추겠습니다."),
    ("Okay, I'm stopping now.", "알겠습니다. 지금 멈추겠습니다."),
    ("Stopping. It was a pleasure.", "멈추겠습니다. 함께해서 즐거웠습니다."),
    ("I'll stop handing out roses now.", "장미 전달을 이제 멈추겠습니다."),
    ("Understood, I'll stop.", "네, 멈추겠습니다."),
    ("Stopping now. Thank you for your time.", "이제 멈추겠습니다. 함께해 주셔서 감사합니다."),
    ("I'll stop. Have a lovely day.", "멈추겠습니다. 오늘도 좋은 하루 보내십시오."),
    ("All right, I'll stop here for now.", "알겠습니다. 이번에는 여기까지 하겠습니다."),
    ("I've stopped. Call me again anytime.", "멈췄습니다. 언제든 다시 불러 주십시오."),
    ("Stopping now. I hope to see you again.", "이제 멈추겠습니다. 다시 뵙기를 바랍니다."),
])
CLOSER = ("Could you move the rose a little closer to me?", "장미를 제 쪽으로 조금 더 가까이 옮겨 주시겠습니까?")
AWAY = ("Could you move the rose a little further from me, toward you?",
        f"장미를 {GUEST} 쪽으로 조금 더 멀리 옮겨 주시겠습니까?")
# the person stands across the table facing Lumi: Lumi's right (+x, the arm's base frame) is their left
YOUR_LEFT = ("Could you move the rose a little to your left, as you see it?",
             f"장미를 {GUEST} 쪽에서 보시기에 왼쪽으로 조금 옮겨 주시겠습니까?")
YOUR_RIGHT = ("Could you move the rose a little to your right, as you see it?",
              f"장미를 {GUEST} 쪽에서 보시기에 오른쪽으로 조금 옮겨 주시겠습니까?")
TURN_ROSE = ("Could you turn the rose a little on the table for me?", "장미를 테이블 위에서 조금 돌려 놓아 주시겠습니까?")
GUIDE_EVERY_S = 10.0         # each of these guidance lines at most this often (review, 2026-12-11)
NO_RL = "The learned flower policy isn't there yet."
NO_TABLE = "I haven't learned where the table is yet."
NO_WRIST = "My wrist camera isn't calibrated."
NO_HEAD = "I can't check my arm right now, so I won't move it."
NO_RL_GRASP = "The learned flower policy found no grasp."
NO_SURE = "I can't tell whether I'm holding the rose, so I stopped."
BAD_METHOD = "Unknown flower method."
NO_GRIPPER = "The gripper does not answer."
NO_FRONT = "I can't turn my waist back to the front safely."
NEAR_BODY = "My arm would come too near my own body, so I stopped."
NO_CONTROLLER = "The arm controller is not answering."   # the same sentence as manipulation/skills.py
NOT_HOME = "Please bring my arm to its home pose first."
NOT_HOME_SAID = ("I can't bring my arm to its start pose safely. Please bring it there first.",
                 "팔을 시작 자세로 안전하게 옮길 수 없습니다. 먼저 팔을 시작 자세로 옮겨 주십시오.")
HOLDING_SAID = ("My gripper is holding something, so I won't move my arm. Please take it out first.",
                "그리퍼에 무언가를 잡고 있어서 팔을 움직이지 않겠습니다. 먼저 빼 주십시오.")
SAFE_UP_MM = 120.0           # a run that ends on a fault with the tips lower than this over the table: up to here first
SAFE_UP_MM_S = 15.0          # ... this slowly (a stalk may still lie between the fingers)
ENDED_CONTROLLER = ("My arm controller stopped answering, so I stopped.", "팔 제어기가 응답하지 않아서 멈췄습니다.")
ENDED_FAULT = ("Something went wrong, so I stopped handing out roses.", "문제가 생겨서 장미 전달을 멈췄습니다.")
TOO_MANY_FAILS = "I missed the rose three times in a row, so I stopped."
NO_TOUCHES = "Please teach me the table again with three touches."
NO_HOVER = "Please run the hover check first."
NO_PUT_BACK = "I can't put the rose back safely, so I stopped."
# every reason the skill itself refuses or ends with (fixed sentences: the app translates them, OVERNIGHT.md
# "Flower reasons"); STOP ends it with status done, stopped true
REASONS = (NOT_HOME, TOO_MANY_FAILS, NO_TOUCHES, NO_HOVER, NO_PUT_BACK, NO_SURE, NO_TABLE, NO_WRIST, NO_HEAD, NO_RL, NO_RL_GRASP, BAD_METHOD, NO_GRIPPER, NO_FRONT, NO_CONTROLLER)

# the language spoken (owner, 2026-12-11, for the whole robot): Korean (formal) by default; English only after a real
# English sentence from the person, EN_SWITCH_WORDS words or more and no filler, as assistant/lumi.py heard_lang
EN_SWITCH_WORDS = 3
FILLER = re.compile(r"\W*(?:(?:okay|ok|oh|uh|um|wow|whoa|yeah|yep|yes|no|nope|hmm|huh|ah|eh|mm|right|alright|well|so|"
                    r"come|go|this evening|네|예|응|어|음|와|오|아|흠)\W*){1,2}", re.I)   # assistant/lumi.py's FILLER


def heard_lang(text, now="ko"):
    """The language to speak after hearing `text` while in `now`: Korean when it is Korean (Hangul), English only
    for an English sentence of EN_SWITCH_WORDS words or more that is no filler; else `now` stays."""
    if re.search(r"[가-힣]", text):
        return "ko"
    if len(re.findall(r"[A-Za-z']+", text)) >= EN_SWITCH_WORDS and not FILLER.fullmatch(text):
        return "en"
    return now


# heard while offering: a thank you, English or Korean only (owner, 2026-12-09); "no thanks" is no thank you
THANKS = re.compile(r"\bthank(?:s| you)\b|\bthanx\b|\bthx\b|고마워|고맙|감사|땡큐", re.I)
NOT_THANKS = re.compile(r"\bno,? thank|\bthanks? for watching\b|\bthank you,? but\b|괜찮아|괜찮습니다|아니(?:요|에요|오)?(?!\S)",
                        re.I)
# the spoken command, English and Korean: "give me the flower", "can I have the rose", "꽃 줘", "장미 주세요"
FLOWER_ORDER = re.compile(
    r"\b(?:give|hand|pass|bring|get)\s+(?:me|us)\s+(?:(?:the|a|that|this|your)\s+)?(?:flower|rose)s?\b|"
    r"\b(?:can|could|may)\s+i\s+(?:have|get)\s+(?:(?:the|a|that|this|your)\s+)?(?:flower|rose)\b|"
    r"^\W*(?:(?:lumi|please)\W+)*(?:the\s+|a\s+)?(?:flower|rose),?\s+please\W*$|"
    r"(?:꽃|장미)\s*(?:을|를|좀|한 ?송이)?\s*(?:좀\s*)?(?:줘|주세요|주실래요|줄래|주십시오|건네|가져다\s*줘|줄\s*수\s*있)", re.I)
NOT_ORDER = re.compile(r"\b(?:don'?t|do not|never|no need)\b|[가-힣]지\s*마|필요\s*없", re.I)

state = {"phase": "looking", "given": 0, "picks": 0, "drops": 0, "method": "planned", "stopped": False}
# shown by /skills/state while the flower runs (docs/private/flower/OVERNIGHT.md: the app reads exactly this)

_heard = queue.Queue()       # words heard by the assistant (lumi.py) while offering, put here through the API


def log(*a):
    skills.log("flower:", *a)


def _file_hash(path):
    import hashlib
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def hover_key():
    """What the hover check was done with: the jaw axis, the taught table and the wrist calibration (their hashes).
    Any of them changed: the check must be done again."""
    return {"stalk_axis_deg": STALK_AXIS_DEG, "table": _file_hash(TABLE_FILE), "wrist": _file_hash(WRIST_CALIB)}


def _key_matches(ok):
    key = hover_key()
    return isinstance(ok, dict) and abs(float(ok.get("stalk_axis_deg", 1e9)) - key["stalk_axis_deg"]) < 0.01 and \
        ok.get("table") == key["table"] and ok.get("wrist") == key["wrist"]


def hover_ok():
    try:
        return _key_matches(json.loads(HOVER_FILE.read_text()))
    except (OSError, ValueError):
        return False


def _lean_name(lean):
    return f"{abs(float(lean)):g}"


def lean_hover_ok(lean):
    """`hover <lean>` passed with the owner's yes for this lean (either side), jaw axis, table and wrist calibration."""
    try:
        return _key_matches(json.loads(LEAN_HOVER_FILE.read_text()).get(_lean_name(lean)))
    except (OSError, ValueError, AttributeError):
        return False


def first_test_leans():
    """The leans FIRST_TEST allows: straight down, and with LEAN_OK each lean of LEANS whose hover check passed."""
    return (0.0,) + tuple(l for l in LEANS if l and LEAN_OK and lean_hover_ok(l))


def _drain_heard():
    """Words heard before now do not count (an old thank you must not let the next rose go)."""
    while not _heard.empty():
        try:
            _heard.get_nowait()
        except queue.Empty:
            break


@contextmanager
def _speed_cap(cap=None):
    """The app's speed slider counts at most `cap` % (default: SPEED_CAP_PERCENT) for the moves inside;
    motion scales speed and acceleration with it and reads the slider again from its file afterwards."""
    cap = cap if cap is not None else SPEED_CAP_PERCENT
    if cap is None or motion.speed_percent() <= cap:
        yield
        return
    motion._speed = float(cap)
    try:
        yield
    finally:
        motion._speed = None


def is_thanks(text):
    """A thank you (English or Korean), not a "no thanks"."""
    return bool(text) and bool(THANKS.search(text)) and not NOT_THANKS.search(text)


def is_order(text):
    """The spoken flower command, English or Korean; not "don't give me the flower"."""
    return bool(text) and bool(FLOWER_ORDER.search(text)) and not NOT_ORDER.search(text)


def offering():
    """The rose is held out now: a thank you lets it go."""
    return state.get("phase") in ("offering", "waiting_thanks", "no_person") and _running.is_set()


def heard(text):
    """Words heard elsewhere (the assistant, POST /skills/flower/heard). Taken only while offering (a plain "thanks"
    anywhere else is small talk, assistant/brain.py). True when it was a thank you that will open the hand."""
    if _running.is_set() and state.get("phase") == "put_down" and wants_again(text):
        _heard.put(text)                                    # the yes to "다시 드릴까요?"
        return True
    if not offering() or not is_thanks(text):
        return False
    _heard.put(text)
    return True


# ---------- voice commands (assistant/flower_voice.py through the API): flags the running skill takes up ----------
HOLDING_PHASES = ("turning", "offering", "waiting_thanks", "no_person")   # the rose in the hand, on its way or out
RELEASE_MARK = "\x00release"  # put in the heard queue: wakes a wait for words at once
NOT_RUNNING_SAID = ("I'm not handing out roses right now.", "지금은 장미를 전달하고 있지 않습니다.")
NOT_OFFERING_SAID = ("I'm not holding the rose out right now.", "지금은 장미를 건네고 있지 않습니다.")
NOT_HOLDING_SAID = ("I'm not holding the rose right now.", "지금은 장미를 들고 있지 않습니다.")
STILL_HELD_SAID = ("I'm still holding the rose. Please take it, or ask me to put it back.",
                   "아직 장미를 들고 있습니다. 받아 주시거나 내려놓으라고 말씀해 주십시오.")
_command = {"name": None}
_command_lock = threading.Lock()


def _set_command(name):
    with _command_lock:
        _command["name"] = name


def _take_command(*names):
    """The command waiting, if it is one of `names` (then taken), else None."""
    with _command_lock:
        name = _command["name"]
        if name in names:
            _command["name"] = None
            return name
    return None


def _answer(ok, said=None, **more):
    out = {"ok": ok, **more}
    if said:
        out["reason"], out["reason_en"] = said[1], said[0]   # formal Korean for Lumi to say, English for the app
    return out


def release_now():
    """POST /skills/flower/release: let go now while offering, as on a thank you."""
    if not _running.is_set():
        return _answer(False, NOT_RUNNING_SAID, release=False)
    if not offering():
        return _answer(False, NOT_OFFERING_SAID, release=False)
    _set_command("release")
    _heard.put(RELEASE_MARK)
    log("voice: let go now")
    return _answer(True, release=True)


def put_back_now():
    """POST /skills/flower/put_back: the rose held back on the table now (the timeout's way, its line said)."""
    if not _running.is_set():
        return _answer(False, NOT_RUNNING_SAID)
    if state.get("phase") == "putting_back":
        return _answer(True)
    if state.get("phase") not in HOLDING_PHASES:
        return _answer(False, NOT_HOLDING_SAID)
    _set_command("put_back")
    _heard.put(RELEASE_MARK)                                 # wakes the wait; taken as the put-back below
    log("voice: put it back now")
    return _answer(True)


def repick_now():
    """POST /skills/flower/repick: look for the rose and pick it again now (as after a drop); not while held."""
    if not _running.is_set():
        return _answer(False, NOT_RUNNING_SAID)
    if state.get("phase") in HOLDING_PHASES + ("putting_back",):
        return _answer(False, STILL_HELD_SAID)
    if state.get("phase") in ("picking", "repicking"):
        return _answer(True)                                # at it already
    _set_command("repick")
    log("voice: pick it again now")
    return _answer(True)


YES_AGAIN = re.compile(r"^\W*(?:(?:루미야?|lumi)\W*)?(?:네|예|응|그래|그래요|좋아|좋아요|좋습니다|부탁\w*|주세요|줘|다시\s*(?:주세요|줘)|"
                       r"yes|yeah|yep|sure|ok|okay|please)(?![가-힣a-z])", re.I)


def wants_again(text):
    """A yes to PUT_DOWN_ASK, or the flower asked for."""
    return bool(text) and (bool(YES_AGAIN.search(text)) or is_order(text)) and not NOT_ORDER.search(text)


def wait_heard(wait_s):
    """The next words put in by heard(), None after `wait_s` or at once on STOP."""
    end = time.time() + wait_s
    while True:
        try:
            return _heard.get(timeout=max(0.0, min(0.2, end - time.time())))
        except queue.Empty:
            if time.time() >= end or skills._cancel.is_set():
                return None


_running = threading.Event()
_paused = threading.Event()             # POST /skills/flower/pause: no new move until /resume (STOP still ends it)
PAUSE_MOVES = ("move_joints", "move_line", "home", "close", "open", "turn_to", "front")   # held before they start


def pause_now():
    """POST /skills/flower/pause ("잠깐", "잠시만"): no new move starts until resume_now(); the move under way ends
    where it was going (a stop mid-move would leave the skill not knowing where the arm is). The offer's timeout
    stands still meanwhile. A pause before the grasp closes looks at the rose again on resume (it may have been
    moved). Lumi's question ("계속할까요?") is the assistant's."""
    if not _running.is_set():
        return _answer(False, NOT_RUNNING_SAID, paused=False)
    _paused.set()
    state["paused"] = True
    log("voice: pause")
    return _answer(True, paused=True)


def resume_now():
    """POST /skills/flower/resume: go on after pause_now()."""
    if not _running.is_set():
        return _answer(False, NOT_RUNNING_SAID, paused=False)
    was = _paused.is_set()
    _paused.clear()
    state["paused"] = False
    if was:
        log("voice: resume")
    return _answer(True, paused=False)


class _Pausable:
    """The skill's robot, each move of PAUSE_MOVES held while paused (FlowerSkill._hold)."""

    def __init__(self, robot, skill):
        object.__setattr__(self, "_robot", robot)
        object.__setattr__(self, "_skill", skill)

    def __getattr__(self, name):
        f = getattr(self._robot, name)
        if name not in PAUSE_MOVES or not callable(f):
            return f

        def held(*a, **k):
            self._skill._hold(relook=True)
            if name == "close":
                self._skill.relook_ok = False               # closed on the stalk: no relook from here on
            return f(*a, **k)
        return held

    def __setattr__(self, name, value):
        setattr(self._robot, name, value)


# ---------- small geometry ----------
TIP = np.array(TIP_FLANGE_MM)
_a = math.radians(STALK_AXIS_DEG)
S_F = np.array([math.cos(_a), math.sin(_a), 0.0])   # a held stalk, flange frame
Z_F = np.array([0.0, 0.0, 1.0])                     # the fingers
J_F = np.cross(Z_F, S_F)                            # the jaws close along this
UP = np.array([0.0, 0.0, 1.0])


def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _basis(a, b):
    """Columns a, b', a x b' with b' the part of b square to a (both units)."""
    a = _unit(a)
    b = _unit(np.asarray(b, float) - (np.asarray(b, float) @ a) * a)
    return np.column_stack([a, b, np.cross(a, b)])


def _rot(axis, deg):
    """Rotation about the unit `axis` by `deg` (Rodrigues)."""
    k = _unit(axis)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    a = math.radians(deg)
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def hand_down(u, lean=0.0):
    """Flange rotation: fingers straight down, a held stalk along the horizontal `u`, the hand leaned `lean` deg
    about the jaw axis (the tips stay level across the stalk)."""
    u = _unit([u[0], u[1], 0.0])
    R = _basis(u, -UP) @ _basis(S_F, Z_F).T
    return _rot(R @ J_F, lean) @ R if lean else R


def hand_upright(hf, yaw):
    """Flange rotation holding the stalk upright: its head end (direction `hf` in the flange frame) up, the fingers
    pointing toward `yaw` deg about the vertical (as near level as the grasp allows)."""
    f = np.array([math.cos(math.radians(yaw)), math.sin(math.radians(yaw)), 0.0])
    return _basis(UP, f) @ _basis(hf, Z_F).T


def pose_for(tips, R):
    """Flange pose [x, y, z, rx, ry, rz] with the closed tips at `tips` and flange rotation R."""
    f = np.asarray(tips, float) - R @ TIP
    return [float(v) for v in f] + skills.rpy_of(R)


def _frame_of(pose):
    return calib.rpy_matrix(*pose[3:]), np.array(pose[:3], float)


def tips_of(pose):
    R, f = _frame_of(pose)
    return f + R @ TIP


def _fk(j):
    return skills._ask("kine_forward", jointPosition=[float(v) for v in j])["cartPosition"]


def _seg_dist(c, a, b):
    ab = b - a
    t = min(1.0, max(0.0, float((c - a) @ ab) / float(ab @ ab))) if ab @ ab else 0.0
    return float(np.linalg.norm(c - (a + t * ab)))


# ---------- the table ----------
def table_plane():
    """(point, unit normal) of the taught table plane (vision/wrist_cam.as_plane's form); SkillError when not taught."""
    try:
        d = json.loads(TABLE_FILE.read_text())
    except (OSError, ValueError):
        raise skills.SkillError(NO_TABLE) from None
    return np.array(d["point"], float), _unit(d["normal"])


def plane_sigma_mm(p, touches=None):
    """1-sigma mm the least-squares table plane through the touches (TABLE_FILE's) may be off at p (x, y): their
    scatter about the plane (at least PLANE_SIGMA_MIN_MM) carried out to p; None with fewer than 4 touches."""
    if touches is None:
        try:
            touches = json.loads(TABLE_FILE.read_text()).get("touches")
        except (OSError, ValueError):
            return None
    t = np.asarray(touches or [], float)
    if len(t) < 4:
        return None
    A = np.c_[t[:, :2], np.ones(len(t))]
    coef = np.linalg.lstsq(A, t[:, 2], rcond=None)[0]
    r = t[:, 2] - A @ coef
    s = max(float(np.sqrt(float(r @ r) / (len(t) - 3))), PLANE_SIGMA_MIN_MM)
    a = np.array([float(p[0]), float(p[1]), 1.0])
    return s * float(np.sqrt(a @ np.linalg.inv(A.T @ A) @ a))


def table_touches():
    """The touched table area: the convex hull (x, y mm, counter-clockwise) of the taught touches (3 or more), None
    when the table file has fewer."""
    try:
        t = json.loads(TABLE_FILE.read_text()).get("touches")
    except (OSError, ValueError):
        return None
    if not t or len(t) < 3:
        return None
    return hull([p[:2] for p in t])


def hull(points):
    """The convex hull of (x, y) points, counter-clockwise (Andrew's monotone chain)."""
    pts = sorted({(float(p[0]), float(p[1])) for p in points})
    if len(pts) < 3:
        return np.array(pts, float)
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return np.array(lower[:-1] + upper[:-1], float)


def in_area(p, area):
    """Whether point p (x, y) lies inside the convex area (its corners in order, e.g. table_touches())."""
    c = np.asarray(area, float)[:, :2]
    sides = [(c[(k + 1) % len(c)][0] - c[k][0]) * (p[1] - c[k][1]) - (c[(k + 1) % len(c)][1] - c[k][1]) * (p[0] - c[k][0])
             for k in range(len(c))]
    return not (min(sides) < 0 < max(sides))


in_triangle = in_area


def outside_mm(p, area):
    """mm point p (x, y) lies outside the convex area (corners in order); 0 inside."""
    if in_area(p, area):
        return 0.0
    p = np.asarray(p, float)[:2]
    c = np.asarray(area, float)[:, :2]
    out = []
    for k in range(len(c)):
        a, b = c[k], c[(k + 1) % len(c)]
        t = min(1.0, max(0.0, float((p - a) @ (b - a)) / max(float((b - a) @ (b - a)), 1e-9)))
        out.append(float(np.linalg.norm(p - (a + t * (b - a)))))
    return min(out)


def area_clear(p, tri):
    """(mm outside the touched table area, extra tip clearance mm) of a grasp point; (None, None) when it lies further out
    than AREA_REACH_MM, outside SEEN_AREA, or (outside the area) where the plane fit is not sure to PLANE_3SIGMA_MAX_MM."""
    (x0, x1), (y0, y1) = SEEN_AREA
    d = outside_mm(p, tri)
    if d > AREA_REACH_MM or not (x0 <= p[0] <= x1 and y0 <= p[1] <= y1):
        return None, None
    s = plane_sigma_mm(p) if d > 0 else None
    if s is not None and 3.0 * s > PLANE_3SIGMA_MAX_MM:
        return None, None
    return d, min(AREA_CLEAR_MAX_MM, d * AREA_CLEAR_PER_MM)


def move_hint(rose, area=None):
    """What to ask when no grasp reaches the rose: the way its grasp band's middle must go to the touched table area's
    centre (else the near zone's), along the larger of x and y: CLOSER (y too big), AWAY, YOUR_LEFT (x too small for
    Lumi: to Lumi's right, the person's left), YOUR_RIGHT."""
    along = min(max(sum(GRIP_BAND_MM) / 2, GRIP_MM[0]), grip_hi(rose))
    m = rose.at(along)
    if area is not None:
        c = np.mean(np.asarray(area, float)[:, :2], axis=0)
    else:
        (x0, x1), (y0, y1) = ZONE
        c = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
    v = c - m[:2]
    if abs(v[0]) > abs(v[1]):
        return YOUR_LEFT if v[0] > 0 else YOUR_RIGHT
    return CLOSER if v[1] < 0 else AWAY


def _look_kind(source):
    """"torso", "tilted" or "straight down": the kind of look an estimate came from (FlowerSkill.seen_from)."""
    return next((k for k in ("straight down", "tilted", "torso") if k in source), source)


def rose_moved(rose, ends):
    """Whether points `ends` (x, y: the ends of a stalk seen) lie off the rose's free end - head end segment by more
    than LIE_MOVED_MM (it was moved, or it is another one)."""
    a, b = rose.free[:2], rose.head[:2]
    ab = b - a
    for p in ends:
        p = np.asarray(p, float)[:2]
        t = min(1.0, max(0.0, float((p - a) @ ab) / max(float(ab @ ab), 1e-9)))
        if np.linalg.norm(p - (a + t * ab)) > LIE_MOVED_MM:
            return True
    return False


def leaf_near(img, pose, plane, point, head_dir, cam=None):
    """mm along `head_dir` (toward the head, x y) from `point` on the table to the nearest leaf toward the free end
    within LEAF_CLEAR_MM either side, in a straight-down wrist picture taken at flange `pose`: where the green across
    the stalk line is wider than LEAF_MM. None when the stalk is clean there (or no picture)."""
    if img is None or getattr(img, "ndim", 0) != 3:
        return None
    import cv2
    cam = cam or _wrist_calib()
    (h0, h1), s_min, v_min = LEAF_HSV
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    green = (hsv[..., 0] >= h0) & (hsv[..., 0] <= h1) & (hsv[..., 1] >= s_min) & (hsv[..., 2] >= v_min)
    H, W = green.shape
    d = _unit([head_dir[0], head_dir[1], 0.0])[:2]
    n = np.array([-d[1], d[0]])
    z = table_z(point[0], point[1], plane)
    across = np.arange(-LEAF_HALF_MM, LEAF_HALF_MM + 0.5, 1.0)
    for s in np.arange(-LEAF_CLEAR_MM + 5.0, LEAF_CLEAR_MM - 4.5, 5.0):   # a leaf just LEAF_CLEAR_MM away is clear
        q = np.asarray(point, float)[:2] + s * d
        px = to_pixel([[*(q + t * n), z] for t in across], pose, cam)
        ok = np.isfinite(px).all(1) & (px[:, 0] >= 0) & (px[:, 0] < W) & (px[:, 1] >= 0) & (px[:, 1] < H)
        if not ok.any():
            continue
        u = px[ok].astype(int)
        if int(green[u[:, 1], u[:, 0]].sum()) > LEAF_MM:
            return float(s)
    return None


def table_z(x, y, plane=None):
    p, n = plane if plane is not None else table_plane()
    return float(p[2] - (n[0] * (x - p[0]) + n[1] * (y - p[1])) / n[2])


def plane_from(points):
    """(point, upward unit normal) of the least-squares plane through three or more points (mm)."""
    p = np.array(points, float)
    c = p.mean(axis=0)
    _, sv, vt = np.linalg.svd(p - c)
    if len(p) < 3 or sv[1] < 1e-3 * max(sv[0], 1e-9):
        raise ValueError("the touches lie on one line")
    n = _unit(vt[2])
    return c, (n if n[2] > 0 else -n)


# ---------- the rose ----------
@dataclass
class Rose:
    """A rose lying on the table: its stalk from the free end to where the head begins (mm, arm base frame)."""
    free: np.ndarray
    head: np.ndarray
    confidence: float = 1.0

    @property
    def length(self):
        return float(np.linalg.norm((self.head - self.free)[:2]))

    @property
    def direction(self):
        """Horizontal unit vector from the free end toward the head."""
        return _unit([*(self.head - self.free)[:2], 0.0])

    def at(self, along):
        """The stalk point `along` mm from the free end (x, y; z left to the table)."""
        return self.free[:2] + along * self.direction[:2]


def _get(est, *names):
    for n in names:
        v = est.get(n) if isinstance(est, dict) else getattr(est, n, None)
        if v is not None:
            return v
    return None


def head_rule(est):
    """Which rule set the head side of an estimate (vision's notes), for the log."""
    if isinstance(est, Rose):
        return "as given"
    notes = [n for n in (_get(est, "notes") or []) if "head" in n]
    if _get(est, "head_seen"):
        notes = ["the head seen"] + [n for n in notes if n != "head side: the head seen"]
    if _get(est, "oriented") is False and not any("guess" in n or "disagree" in n or "not seen" in n for n in notes):
        notes.append("not oriented")
    return "; ".join(notes) or "no rule given"


def est_free(est):
    return _get(est, "free_end", "free_end_mm", "free")


def est_head(est):
    return _get(est, "head_end", "head_end_mm", "head")


def head_side(p0, p1, heads):
    """(1 if the head lies past p1, 0 past p0, head middle) from red heads (x, y) near the stalk line p0 -> p1; None
    when no head or heads past both ends."""
    p0, p1 = np.asarray(p0, float)[:2], np.asarray(p1, float)[:2]
    L = float(np.linalg.norm(p1 - p0))
    d = (p1 - p0) / max(L, 1e-9)
    found = {}
    for c in heads or []:
        c = np.asarray(c, float)[:2]
        v = c - p0
        t, aside = float(v @ d), abs(float(d[0] * v[1] - d[1] * v[0]))
        if aside > HEAD_ASIDE_MM:
            continue
        if L - 30.0 <= t <= L + HEAD_REACH_MM:
            found.setdefault(1, c)
        elif -HEAD_REACH_MM <= t <= 30.0:
            found.setdefault(0, c)
    if len(found) != 1:
        return None
    side, c = next(iter(found.items()))
    return side, c


def rose_from(p0, p1, side_c, z):
    """The Rose of the stalk seen p0 -> p1 with its head as head_side() found it: the head end where the head begins,
    the free end the stalk's length before it."""
    side, c = side_c
    p0, p1 = np.asarray(p0, float)[:2], np.asarray(p1, float)[:2]
    d = (p1 - p0) / max(float(np.linalg.norm(p1 - p0)), 1e-9)
    towards, near = (d, p1) if side == 1 else (-d, p0)
    head_end = near + towards * max(0.0, float((c - near) @ towards) - HEAD_MM / 2)
    free = head_end - towards * (ROSE_MM - HEAD_MM)
    return Rose(np.array([*free, z]), np.array([*head_end, z]))


def as_rose(est):
    """A Rose from vision/flower.py's RoseEstimate (or a dict with the same names); None when it has no stalk ends or
    its head side is only a guess (`oriented` False: the offer could come out head down)."""
    if est is None:
        return None
    if isinstance(est, Rose):
        return est
    if _get(est, "oriented") is False:
        log("a rose seen, but not which end is the head")
        return None
    free = _get(est, "free_end", "free_end_mm", "free")
    head = _get(est, "head_end", "head_end_mm", "head")
    if free is None or head is None:
        return None
    conf = _get(est, "confidence", "conf")
    return Rose(np.array(free, float)[:3] if len(free) >= 3 else np.array([*free, 0.0], float),
                np.array(head, float)[:3] if len(head) >= 3 else np.array([*head, 0.0], float),
                1.0 if conf is None else float(conf))


# ---------- checking a move ----------
def _head_centre():
    from vision import head_cam
    c = head_cam.head_centre()
    if c is None:
        raise skills.SkillError(NO_HEAD)
    return np.asarray(c, float)


@dataclass
class Held:
    """The rose in the hand: where its free end, its head end and its top are in the flange frame."""
    along: float                 # mm from the free end to the grasp point
    hf: np.ndarray               # flange frame unit vector from the grasp toward the head
    length: float = ROSE_MM - HEAD_MM

    def points(self, R, f):
        g = f + R @ TIP
        h = R @ self.hf
        return g - self.along * h, g + (self.length - self.along) * h, g + (self.length - self.along + HEAD_MM) * h

# ---------- the robot's own body (owner, 2026-12-10 17:13: the wrist camera nearly hit the torso) ----------
# The torso (URDF link_2, turns with the waist and carries the arm), the lift column (link_1) and the base below it
# (turn against the arm when the waist turns), the head (link_3, link_4: yaw and pitch on the torso): points sampled
# from the vendor URDF's meshes (sim/lumi_description, the model robot/kinematics.py is fitted to and the RL's
# lumi_robot.xml is built from), placed in the arm base frame with the fitted arm base. Checked against the forearm,
# the wrist links, the gripper, the wrist camera (its calibrated mount, data/wrist_cam_calib.json) and a held rose.
BODY_MESHES = ROOT / "sim" / "lumi_description" / "meshes"
BODY_CLEAR_MM = 50.0         # every arm part at least this far from the body, at every checked point of a move
BODY_BACK_OUT_MM = 5.0       # an arm already nearer than BODY_CLEAR_MM (after a STOP) may come this much nearer
                             # on its way out
BODY_FAR_MM = 150.0          # clearances past this count as this (a move this far from the body is not compared further)
BODY_CELL_MM = 20.0          # the body's mesh points kept one per cube this big (its centre)
ARM_CELL_MM = 15.0           # the arm links' mesh points likewise
BODY_POINTS = 60             # body_path checks a planned joint move at this many points at most (PATH_POINTS: 21) ...
BODY_GUARD_POINTS = 400      # ... and every move just before it is sent at this many at most
WAIST_CHECK_DEG = 2.0        # a waist turn is checked every this many degrees
ROSE_RADIUS_MM = 35.0        # a held rose counts this much thicker (its head)
CAM_SIZE_MM = (94.0, 29.0, 24.0)   # the C920 around its optical centre: along its x (sideways), y, z (out of the lens)
GRIPPER_BOX_MM = (25.0, 25.0, 80.0)   # half width, half depth, length of the gripper body from the flange; then the
                             # fingers to the tips (TIP_FLANGE_MM), 10 x 15 mm each side
HEAD_YAW_MAX_DEG = 60.0      # the head's yaw either way at most (robot/head.py YAW_LIMIT), for the waist check
BODY_REST = (0.0, 0.0, -5.0, 0.0)   # (waist, head yaw, head pitch deg, lift mm) when the body was not read
body_state = list(BODY_REST)        # the body as last read (Robot.read_body); path checks use it
_body_cache = {}


def _stl_points(name, cell):
    """Points of a binary STL mesh (mm, its link frame): vertices and points spread over the larger triangles, one
    per `cell` mm cube."""
    import struct
    b = (BODY_MESHES / f"{name}.STL").read_bytes()
    n = struct.unpack("<I", b[80:84])[0]
    v = np.frombuffer(b[84:84 + 50 * n], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]),
                      count=n)["v"].reshape(-1, 3, 3).astype(float) * 1000.0
    pts = [v.reshape(-1, 3), v.mean(axis=1)]
    big = v[(np.linalg.norm(v[:, 1] - v[:, 0], axis=1) + np.linalg.norm(v[:, 2] - v[:, 0], axis=1)) > cell]
    for s in np.linspace(0.1, 0.9, 9):
        for t in np.linspace(0.1, 0.9 - s, max(1, int(round((0.9 - s) / 0.1)) + 1)):
            pts.append(big[:, 0] + s * (big[:, 1] - big[:, 0]) + t * (big[:, 2] - big[:, 0]))
    k = np.unique(np.floor(np.concatenate(pts) / cell).astype(int), axis=0)
    return (k + 0.5) * cell


def _urdf(xyz_m, rpy):
    A = np.eye(4)
    A[:3, :3], A[:3, 3] = kinematics._rpy(*rpy), np.array(xyz_m, float) * 1000.0
    return A


def _rz(deg):
    a = math.radians(deg)
    A = np.eye(4)
    A[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
    return A


def _body_mesh():
    """The meshes' points (once) and the torso's frame in the arm base frame (fitted base and first joint frame of
    robot/kinematics.py against the URDF's l_a1 origin)."""
    if "mesh" not in _body_cache:
        base, frames, _ = kinematics._load()
        torso = base @ frames[0] @ np.linalg.inv(_urdf((-0.104, 0, 0.069), (3.1416, 1.5708, 0)))
        parts = {n: _stl_points(n, BODY_CELL_MM) for n in ("link_2", "link_1", "base_link", "link_3", "link_4")}
        parts.update({n: _stl_points(n, ARM_CELL_MM) for n in ("link_a3", "link_a4", "link_a5", "link_a6")})
        _body_cache["mesh"] = (torso, parts)
    return _body_cache["mesh"]


def _place(P, T):
    return P @ T[:3, :3].T + T[:3, 3]


def body_points(state=None):
    """{part: points (mm, arm base frame)} of the robot's body for `state` (waist from the front + left, head yaw,
    head pitch deg, lift mm; default body_state). The arm turns with the waist: the column and the base below turn
    the other way about the waist axis; as the URDF's waist sign is not checked against head.status's, a turned
    waist puts them both ways round (the union: never less body than there is)."""
    w, yaw, pitch, lift = [round(float(v), 1) for v in (state or body_state)]
    key = (w, yaw, pitch, lift)
    if key not in _body_cache:
        torso, m = _body_mesh()
        columns = [torso @ _rz(sw) @ np.linalg.inv(_urdf((0, 0, 0.0745), (0, 0, 0))) for sw in {-w, w}]
        bases = [T @ np.linalg.inv(_urdf((0, 0, 0.565 + lift / 1000.0), (0, 0, 0))) for T in columns]
        neck = torso @ _urdf((0, 0, 0.3465), (0, 0, 0)) @ _rz(yaw)
        face = neck @ _urdf((0, 0, 0.052), (0, 1.5708, 0)) @ _rz(-pitch)
        if len(_body_cache) > 64:
            keep = {k: _body_cache[k] for k in ("mesh", "tool") if k in _body_cache}
            _body_cache.clear()
            _body_cache.update(keep)
        _body_cache[key] = {"torso": _place(m["link_2"], torso),
                            "column": np.concatenate([_place(m["link_1"], T) for T in columns]),
                            "base": np.concatenate([_place(m["base_link"], T) for T in bases]),
                            "head": np.concatenate([_place(m["link_3"], neck), _place(m["link_4"], face)])}
    return _body_cache[key]


def _gripper_points():
    gx, gy, gl = GRIPPER_BOX_MM
    body = [[x, y, z] for x in np.linspace(-gx, gx, 3) for y in np.linspace(-gy, gy, 3) for z in np.linspace(0, gl, 5)]
    fingers = [[x, y, z] for x in (-10.0, 10.0) for y in (-15.0, 0.0, 15.0) for z in np.linspace(gl, TIP[2], 4)]
    return np.array(body + fingers, float)


def _camera_points():
    """The wrist camera's box in the flange frame (its calibrated mount), or None without a calibration."""
    try:
        X = _wrist_calib()[1]
    except skills.SkillError:
        return None
    a, b, c = (s / 2 for s in CAM_SIZE_MM)
    box = np.array([[x, y, z] for x in np.linspace(-a, a, 5) for y in (-b, b) for z in (-c, c)], float)
    return _place(box, X)


def arm_points(joints, held=None):
    """{part: (points mm in the arm base frame, extra radius mm)} of the arm from the forearm out, the gripper, the
    wrist camera and a held rose."""
    _, m = _body_mesh()
    ch = kinematics.chain(list(joints))
    out = {n: (_place(m[n], ch[i]), 0.0) for i, n in zip(range(3, 7), ("link_a3", "link_a4", "link_a5", "link_a6"))}
    F = ch[6]
    if "tool" not in _body_cache:
        _body_cache["tool"] = (_gripper_points(), _camera_points())
    grip, cam = _body_cache["tool"]
    out["gripper"] = (_place(grip, F), 0.0)
    if cam is not None:
        out["camera"] = (_place(cam, F), 0.0)
    if held is not None:
        free, _, top = held.points(F[:3, :3], F[:3, 3])
        out["rose"] = (np.array([free + (top - free) * k / 12 for k in range(13)]), ROSE_RADIUS_MM)
    return out


def body_clearance(joints, state=None, held=None, arm=None):
    """(mm, arm part, body part): the arm's nearest approach to the robot's own body at `joints` (BODY_FAR_MM at most;
    `arm`: arm_points(joints, held) when already worked out)."""
    arm = arm_points(joints, held) if arm is None else arm
    every = np.concatenate([A for A, _ in arm.values()])
    grow = BODY_FAR_MM + max(r for _, r in arm.values())
    lo, hi = every.min(axis=0) - grow, every.max(axis=0) + grow
    best = (BODY_FAR_MM, None, None)
    for bn, B in body_points(state).items():
        B = B[np.all((B >= lo) & (B <= hi), axis=1)]        # only the body near the arm at all
        if not len(B):
            continue
        for an, (A, r) in arm.items():
            near = B[np.all((B >= A.min(axis=0) - best[0] - r) & (B <= A.max(axis=0) + best[0] + r), axis=1)]
            if not len(near):
                continue
            d2 = (A * A).sum(axis=1)[:, None] + (near * near).sum(axis=1)[None, :] - 2.0 * A @ near.T
            d = math.sqrt(max(float(d2.min()), 0.0)) - r
            if d < best[0]:
                best = (d, an, bn)
    return best


def body_need(j0, state=None, held=None):
    """The clearance a move from j0 must keep: BODY_CLEAR_MM, or when the arm already stands nearer (after a STOP)
    BODY_BACK_OUT_MM less than it has now, so that it can only come out (not further in)."""
    return min(BODY_CLEAR_MM, body_clearance(j0, state, held)[0] - BODY_BACK_OUT_MM)


def body_path(j0, j1, state=None, held=None, need=BODY_CLEAR_MM, points=None):
    """body_clearance's smallest (mm, arm part, body part) along the joint move j0 -> j1. Checked where it may matter:
    from a point with clearance c the next point lies where no arm point can have moved more than c - `need` (each
    joint's turn times how far the arm's points, and a held rose, lie from its axis there, plus the most they can
    move meanwhile: _axis_reach), so no point of the move is missed and the points lie closer the nearer the body
    is; but at most `points` points (default BODY_POINTS, BODY_GUARD_POINTS for the last check before a move is
    sent), evenly spread where the bound asks for more. It stops at the first point nearer than `need`."""
    j0 = np.array(j0, float)
    j1 = np.array(motion.nearest(list(j1), list(j0)), float)
    d = j1 - j0
    w = np.radians(np.abs(d))                                # rad each joint turns over the whole move
    t, worst = 0.0, None
    while True:
        q = j0 + d * t
        arm = arm_points(q, held)
        c = body_clearance(q, state, held, arm)
        if worst is None or c[0] < worst[0]:
            worst = c
        if t >= 1.0 or c[0] < need:
            return worst
        room = c[0] - need                                  # mm any arm point may move before the next check
        travel = float((_axis_reach(q, arm) + room) @ w)    # mm the furthest point moves over the whole move, at most
        t = min(1.0, t + max(1.0 / (points or BODY_POINTS), room / max(travel, 1e-9)))


def _axis_reach(joints, arm):
    """mm: for each joint, how far the furthest arm point (a held rose's by its radius more) lies from its axis."""
    ch = kinematics.chain(list(joints))
    P = np.concatenate([A for A, _ in arm.values()])
    extra = max(r for _, r in arm.values())
    out = []
    for T in ch[1:7]:
        a, v = T[:3, 2], P - T[:3, 3]
        out.append(float(np.sqrt(((v - np.outer(v @ a, a)) ** 2).sum(axis=1)).max()) + extra)
    return np.array(out)


def _line_joints(p0, p1, here, n=10):
    """[(j0, j1)] joint steps along the straight move p0 -> p1 (positions in n steps, offline IK from `here`), for
    body_path; the steps IK does not reach are left out (the controller refuses those moves itself)."""
    f0, f1 = np.array(p0[:3], float), np.array(p1[:3], float)
    prev, out = list(here), []
    for k in range(1, n + 1):
        rpy = list(p0[3:]) if k < n / 2 else list(p1[3:])
        j = kinematics.ik(list(f0 + (f1 - f0) * k / n) + rpy, prev)
        if j is None:
            continue
        j = motion.nearest(list(j), prev)
        out.append((prev, j))
        prev = j
    return out


def _waist_frame():
    """(point, unit axis) of the waist's turning axis in the arm base frame."""
    torso, _ = _body_mesh()
    return torso[:3, 3], torso[:3, 2]


def waist_turn_check(joints, w0, w1, plane, held=None, state=None, face=None):
    """None when the waist may turn from w0 to w1 deg with the arm at `joints` (checked every WAIST_CHECK_DEG: the arm
    against the column and the base turning under it, and with a `plane` the gripper, the camera and the rose above
    the table, which stays where it is; `face`: the person's angle from the front the head keeps turned to, as
    Robot.turn_to does); else why not."""
    st = list(state or body_state)
    c, ax = _waist_frame()
    n = max(1, int(math.ceil(abs(w1 - w0) / WAIST_CHECK_DEG)))
    for k in range(n + 1):
        w = w0 + (w1 - w0) * k / n
        st[0] = w
        if face is not None:
            st[1] = max(-HEAD_YAW_MAX_DEG, min(HEAD_YAW_MAX_DEG, face - w))
        clear, an, bn = body_clearance(joints, st, held)
        if clear < BODY_CLEAR_MM:
            return f"at {w:+.0f} deg the {an} comes {clear:.0f} mm from my {bn}"
        if plane is None:
            continue
        a = math.radians(w - w0)                            # arm points as the table sees them: turned by w - w0 about
        K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])   # the waist axis (both ways:
        for sgn in (1.0, -1.0):                                                       # the sign is not measured)
            R = np.eye(3) + math.sin(sgn * a) * K + (1 - math.cos(sgn * a)) * K @ K
            for an, (A, r) in arm_points(joints, held).items():
                if an.startswith("link_a3"):
                    continue
                P = (A - c) @ R.T + c
                low = min(float(p[2]) - table_z(p[0], p[1], plane) for p in P) - r
                if low < TAIL_CLEAR_MM:
                    return f"at {w:+.0f} deg the {an} comes {low:.0f} mm over the table"
    return None


def path_margin(j0, j1, plane, held=None, empty_sag=True, body=True):
    """Smallest margin (mm) of the joint move j0 -> j1 at PATH_POINTS points; None when it must not run: the gripper
    (flange to tips) nearer the head than arm_route.HEAD_CLEAR_MM, an arm link nearer than LINK_HEAD_CLEAR_MM, the
    held rose nearer the head than ROSE_HEAD_CLEAR_MM or lower than TAIL_CLEAR_MM over the table, the tips dipping
    PATH_SAG_MM below both ends (`empty_sag`) or below TAIL_CLEAR_MM over the table, any arm part, the camera or the
    rose nearer the robot's own body than BODY_CLEAR_MM (body_path; not with `body` False: then body_margin must
    still pass before the move counts as checked)."""
    from manipulation import arm_route
    centre = _head_centre()
    if arm_route.link_clearance(j0, j1, centre) < arm_route.LINK_HEAD_CLEAR_MM:
        return None
    j0, j1 = np.array(j0, float), np.array(motion.nearest(list(j1), list(j0)), float)
    margins, tips_z, low = [], [], []
    for k in range(PATH_POINTS):
        c = _fk(j0 + (j1 - j0) * k / (PATH_POINTS - 1))
        R, f = _frame_of(c)
        t = f + R @ TIP
        margins.append(_seg_dist(centre, f, t) - arm_route.HEAD_CLEAR_MM)
        tips_z.append(float(t[2]))
        low.append(float(t[2]) - table_z(t[0], t[1], plane))
        if held is not None:
            free, head, top = held.points(R, f)
            margins.append(_seg_dist(centre, free, top) - ROSE_HEAD_CLEAR_MM)
            for p in (free, head, top):
                margins.append(float(p[2]) - table_z(p[0], p[1], plane) - TAIL_CLEAR_MM)
    if empty_sag and min(tips_z) < min(tips_z[0], tips_z[-1]) - PATH_SAG_MM:
        return None
    if min(low) < min(low[0], low[-1], TAIL_CLEAR_MM):
        return None
    if body:
        b = body_margin(j0, j1, held)
        if b is None:
            return None
        margins.append(b)
    m = min(margins)
    return m if m >= 0 else None


def body_margin(j0, j1, held=None):
    """mm the joint move j0 -> j1 keeps beyond the clearance it needs from the robot's own body (body_need,
    body_path), None when it comes nearer."""
    need = body_need(j0, held=held)
    clear = body_path(j0, j1, held=held, need=need)[0]
    return None if clear < need else clear - need


def home_way(here, plane):
    """Checked joint moves [joints, ...] from `here` home (skills.home()) for an empty hand, when arm_route refuses:
    the arm joints J1-J3 home first with the wrist as it is (the reverse of the way out to vision/flower.py's look),
    else straight home, else the wrist first. [] at home; RouteError when no way passes path_margin."""
    from manipulation import arm_route
    home = motion.nearest(motion.poses()[skills.home()], list(here))
    if max(abs(a - b) for a, b in zip(here, home)) <= 1.0:
        return []
    for way in ([list(home[:3]) + list(here[3:]), home], [home], [list(here[:3]) + list(home[3:]), home]):
        prev, ok = list(here), True
        for j in way:
            j = motion.nearest(list(j), prev)
            try:
                motion.check(j)
            except Exception:
                ok = False
                break
            if path_margin(prev, j, plane) is None:
                ok = False
                break
            prev = j
        if ok:
            return [motion.nearest(list(j), list(here)) for j in way]
    raise arm_route.RouteError(*arm_route.BLOCKED)


def _holding():
    """tasks/fetch's word on the gripper: True holding, False empty, None when it can't be read."""
    try:
        from tasks import fetch
        return bool(fetch.state().get("holding"))
    except Exception:
        return None


def _transient(e):
    """A dropped connection or the arm's state lost for a moment: not a refusal, a fault or a stop."""
    t = str(e)
    return isinstance(e, (ConnectionError, OSError)) or "closed the connection" in t or "lost the arm state" in t


def _joints_near(a, b, deg):
    return max(abs(x - y) for x, y in zip(a, motion.nearest(list(b), list(a)))) <= deg


def _on_joint_way(start, target, here):
    """`here` lies on the straight joint line start -> target (within ON_WAY_DEG), between its ends."""
    s0 = np.array(start, float)
    v = np.array(motion.nearest(list(target), list(start)), float) - s0
    h = np.array(motion.nearest(list(here), list(start)), float) - s0
    n = float(v @ v)
    if n < 1e-9:
        return _joints_near(here, start, ON_WAY_DEG)
    s = float(h @ v) / n
    return -0.02 <= s <= 1.02 and float(np.max(np.abs(h - s * v))) <= ON_WAY_DEG


def _turn_deg(p, q):
    R = calib.rpy_matrix(*p[3:]).T @ calib.rpy_matrix(*q[3:])
    return math.degrees(math.acos(max(-1.0, min(1.0, (float(np.trace(R)) - 1) / 2))))


def _poses_near(p, q, mm, deg):
    return float(np.linalg.norm(np.subtract(p[:3], q[:3]))) <= mm and _turn_deg(p, q) <= deg


def _on_line(p0, p1, here):
    """The flange at `here` lies on the straight move p0 -> p1 (within ON_WAY_MM), between its ends, the hand turned
    no more than ON_WAY_DEG from both (the straight moves here keep the hand's turn)."""
    a, b, h = (np.array(x[:3], float) for x in (p0, p1, here))
    v = b - a
    n = float(v @ v)
    s = 0.0 if n < 1e-9 else float((h - a) @ v) / n
    off = float(np.linalg.norm(h - (a + max(0.0, min(1.0, s)) * v)))
    return -0.02 <= s <= 1.02 and off <= ON_WAY_MM and min(_turn_deg(here, p0), _turn_deg(here, p1)) <= ON_WAY_DEG


def joint_margin(joints):
    """deg the joints stay inside motion's limits (with its margin) and |J5| above skills.WRIST_MIN_DEG."""
    lim = min(lim - motion.LIMIT_MARGIN - abs(v) for j in joints for v, lim in zip(j, motion.LIMITS))
    return min(lim, min(abs(j[4]) for j in joints) - skills.WRIST_MIN_DEG)


def _seeds(start):
    taught = motion.poses()
    out = []
    for name in skills.IK_SEEDS:
        if name in taught:
            s = motion.nearest(taught[name], start)
            out += [s, skills.wrist_flip(s)]
    return out or [list(start), skills.wrist_flip(list(start))]


def solutions(pose, start):
    """Joint answers for `pose` from every seed (taught poses and their wrist flips), each within the limits and a
    joint move from `start`; no two alike."""
    out = []
    for s in _seeds(start):
        j = skills._solve(pose, s, start)
        if j is not None and all(max(abs(a - b) for a, b in zip(o, j)) > 1.0 for o in out):
            out.append(j)
    return out


def line_ok(rows):
    return not rows[-1][3] and skills.wrist_ok([r[2] for r in rows])


# ---------- choosing the grasp ----------
@dataclass
class GraspPlan:
    """One way to pick the rose and hold it out: waypoints [(name, flange pose)] align, hover, grasp, lift, raise
    (straight lines after a joint move to align), their joints, and the offer (a joint move from raise)."""
    along: float
    point: np.ndarray
    u: np.ndarray                 # the hand's stalk axis on the table (horizontal unit)
    lean: float
    head_sign: int                # +1: the head lies along +u
    way: list
    joints: dict
    held: Held
    offer: tuple = None           # (flange pose, joints, finger yaw deg)
    score: float = 0.0
    clear: float = 0.0            # mm the tips stay higher than TIP_CLEAR_MM (a grasp outside the touched table area)
    cam_up: float = None          # mm the wrist camera stands above the flange at the offer (None: not worked out)

    def pose(self, name):
        return dict(self.way)[name]


@dataclass
class Regrasp:
    """No pick reaches an upright offer: pick it with `pick` (no offer), lay it down with the grasp point at `place`
    with the hand along `u` (waypoints `way`: above, down, up), let go, look again."""
    pick: GraspPlan
    place: np.ndarray
    u: np.ndarray
    way: list
    joints: dict
    score: float = 0.0


def person_offer_tips(person, turned=0.0):
    """[(held point (x, y, z) mm, why)] toward the person (vision nearest_person: position_mm, chest_mm when the torso
    camera measured it), in the arm base frame after the waist turned `turned` deg (+ left) since they were seen: on
    the line from the arm's base to them, OFFER_GAP_MM short of them within OFFER_REACH_MM and OFFER_SIDE_DEG of the
    front, OFFER_BELOW_CHEST_MM below the chest within OFFER_Z_MM (OFFER_TIPS' height without a chest), then the
    OFFER_NEAR variations. [] when the person's place is not known."""
    chest = _get(person, "chest_mm")
    at = chest if chest is not None else _get(person, "position_mm")
    if at is None:
        return []
    c, _ = _waist_frame()
    a = math.radians(-turned)                               # the person seen before the turn, in the turned frame
    v = np.array(at[:2], float) - c[:2]
    v = c[:2] + np.array([math.cos(a) * v[0] - math.sin(a) * v[1], math.sin(a) * v[0] + math.cos(a) * v[1]])
    dist = float(np.linalg.norm(v))                         # from the arm's base (the origin)
    side = math.degrees(math.atan2(-v[0], v[1]))            # + left of the front (+y), as the bearings
    r = min(max(dist - OFFER_GAP_MM, OFFER_REACH_MM[0]), OFFER_REACH_MM[1])
    z = OFFER_TIPS[0][2] if chest is None else min(max(float(chest[2]) - OFFER_BELOW_CHEST_MM, OFFER_Z_MM[0]),
                                                    OFFER_Z_MM[1])
    out = []
    for dr, da, dz in OFFER_NEAR:
        s = max(-OFFER_SIDE_DEG, min(OFFER_SIDE_DEG, side))
        s = s - math.copysign(min(da, abs(s)), s)           # toward the front
        rr, zz = max(OFFER_REACH_MM[0], r + dr), min(max(z + dz, OFFER_Z_MM[0]), OFFER_Z_MM[1])
        t = (float(-rr * math.sin(math.radians(s))), float(rr * math.cos(math.radians(s))), zz)
        why = (f"toward the person {dist:.0f} mm away {side:+.0f} deg from the front, {rr:.0f} mm out at "
               f"{s:+.0f} deg, " + ("at the default height" if chest is None else
                                    f"{chest[2] - zz:.0f} mm below the chest seen at {chest[2]:.0f}"))
        if all(np.linalg.norm(np.subtract(t, o)) > 1.0 for o, _ in out):
            out.append((t, why))
    return out


def _offer(held, j_from, plane, why=None, tips=OFFER_TIPS):
    """(score, (flange pose, joints, finger yaw)) of the best offer pose reached from `j_from` by one checked joint
    move, the held point at one of `tips` (the first scoring GOOD_SCORE is taken; earlier tips preferred); None when
    there is none (then why it failed appended to `why`)."""
    best = None
    no_ik = rose = way = near = 0
    for k, tip in enumerate(tips):
        for n, yaw in enumerate(OFFER_YAWS):
            R = hand_upright(held.hf, yaw)
            t = np.array(tip, float)          # the stalk hangs `along` below the held point: high enough over the table
            t[2] = max(t[2], table_z(t[0], t[1], plane) + held.along + TAIL_CLEAR_MM + 10.0)
            pose = pose_for(t, R)
            sols = solutions(pose, j_from)
            no_ik += not sols
            for jo in sols:
                m = path_margin(j_from, jo, plane, held, empty_sag=False, body=False)
                if m is None:
                    if why is not None:
                        if path_margin(j_from, jo, plane, empty_sag=False, body=False) is None:
                            way += 1
                        else:
                            rose += 1
                    continue
                if best is not None and min(joint_margin([jo]), m / 10.0) - 2.0 * n - 1.0 * k <= best[0]:
                    continue                                # not better even before the body check (it only lowers)
                b = body_margin(j_from, jo, held)
                if b is None:
                    near += 1
                    continue
                s = min(joint_margin([jo]), min(m, b) / 10.0) - 2.0 * n - 1.0 * k
                if best is None or s > best[0]:
                    best = (s, (pose, jo, yaw))
                if best[0] >= GOOD_SCORE:
                    return best
    if best is None and why is not None:
        why.append(f"no upright offer ({no_ik} offer poses out of reach, {rose} ways too near the table or the head "
                   f"for the held rose, {way} not clear for the arm, {near} too near my own body)")
    return best


def _grasp_way(point, u, lean, plane, clear=0.0, align_mm=None):
    """Waypoints for a grasp at `point` (x, y) with the hand along `u`, leaned `lean`, the tips `clear` mm higher
    (`align_mm`: the align view this high over the grasp point, default ALIGN_MM)."""
    R = hand_down(u, lean)
    z = table_z(point[0], point[1], plane)
    low = TIP_CLEAR_MM + clear + FINGER_HALF_MM * math.sin(math.radians(abs(lean)))   # a leaned finger's lower corner
    p = np.array([point[0], point[1], z])
    return R, [("align", pose_for(p + [0, 0, ALIGN_MM if align_mm is None else align_mm], R)), ("hover", pose_for(p + [0, 0, low + HOVER_MM], R)),
               ("grasp", pose_for(p + [0, 0, low], R)), ("lift", pose_for(p + [0, 0, low + LIFT_MM], R))]


def _candidate(rose, along, u, lean, plane, start, offer=True, why=None, clear=0.0):
    """A GraspPlan for one grasp (the tips `clear` mm higher), or None when some part does not reach or is not safe
    (why: appended to `why`). "raise" goes as high as the hanging stalk needs, else higher (RAISE_HIGHER_MM), else to
    the first of RAISE_MM that reaches."""
    note = why.append if why is not None else (lambda m: None)
    point = rose.at(along)
    R, way = _grasp_way(point, u, lean, plane, clear)
    d = rose.direction
    head_sign = 1 if float(d @ u) > 0 else -1
    held = Held(along, R.T @ d, rose.length)
    lift_z = tips_of(way[-1][1])[2]
    z = table_z(point[0], point[1], plane)
    if offer:
        full = max(lift_z, z + along + TAIL_CLEAR_MM + 15.0)
        last = ["raise", [full] + [full + h for h in RAISE_HIGHER_MM] +
                [z + h for h in RAISE_MM if lift_z <= z + h < full - 1.0]]
    else:
        last = ["carry", [max(lift_z, z + CARRY_MM)]]
    sols = solutions(way[0][1], start)
    if not sols:
        note("no IK for the align pose")
    for ja in sols:
        m = path_margin(start, ja, plane)
        if m is None:
            note("the joint move to the align pose is not clear")
            continue
        for top in last[1]:
            w = way + [(last[0], pose_for([point[0], point[1], top], R))]
            rows = skills.ik_chain(w[1:], ja)
            if not line_ok(rows):
                note(f"{last[0]} {top - z:.0f} mm: " + (f"{rows[-1][0]}: {rows[-1][3]}" if rows[-1][3] else
                                                       f"J5 within {skills.WRIST_MIN_DEG:.0f} deg of 0"))
                continue
            joints = {"align": ja, **{r[0]: r[2] for r in rows}}
            extra = abs(lean) / 5.0 + (com_penalty(rose, along) if along < GRIP_BAND_MM[0] else 0.0)   # straight
            # down better; below the band a short lever too
            score = min(joint_margin(list(joints.values())), m / 10.0)
            plan = GraspPlan(along, np.array([point[0], point[1], z]), u, lean, head_sign, w, joints, held, None,
                             score - extra, clear)
            if not offer:
                return plan
            sub = []
            best = _offer(held, joints["raise"], plane, sub)
            if best:
                plan.offer = best[1]
                plan.cam_up = camera_up_mm(best[1][0])
                plan.score = min(score, best[0]) - extra
                return plan
            note(f"raise {top - z:.0f} mm: " + "; ".join(sub))
    return None


def com_along(rose):
    """mm from the free end to the rose's centre of mass (a uniform stalk of STALK_G, the head HEAD_G past its end)."""
    L = rose.length
    return (STALK_G * L / 2 + HEAD_G * (L + HEAD_MM / 2)) / (STALK_G + HEAD_G)


def grip_hi(rose):
    return min(GRIP_MM[1], rose.length - 20.0)


def com_target(rose):
    """The grippable point nearest the centre of mass (usually the leaf end of the grippable part)."""
    return min(max(com_along(rose), GRIP_MM[0]), grip_hi(rose))


def com_penalty(rose, along):
    return abs(along - com_target(rose)) / COM_MM_PER_POINT


def _alongs(rose):
    hi = grip_hi(rose)
    n = int((hi - GRIP_MM[0]) // GRIP_STEP_MM)
    pts = [GRIP_MM[0] + k * GRIP_STEP_MM for k in range(n + 1)]
    t = com_target(rose)
    return sorted(pts, key=lambda a: abs(a - t))          # nearest the centre of mass first: the shortest lever


def candidates(rose, plane, start, offer=True, leans=LEANS, area=None, band=None, why=None):
    """Every GraspPlan for `rose`, straightest first; with `area` (table_touches(): a convex area) only grasp points at most
    AREA_REACH_MM outside it (and in SEEN_AREA), the tips higher the further out (area_clear), with `band` (lo, hi mm
    from the free end) only points in it. `why` (a dict): the failed checks of each point by mm."""
    d = rose.direction
    for lean in leans:
        for along in _alongs(rose):
            if band is not None and not band[0] <= along <= band[1]:
                continue
            notes = why.setdefault(along, []) if why is not None else None
            clear = 0.0
            if area is not None:
                out, clear = area_clear(rose.at(along), area)
                if out is None:
                    if notes is not None:
                        o = outside_mm(rose.at(along), area)
                        s = plane_sigma_mm(rose.at(along))
                        notes.append(f"{o:.0f} mm outside the touched table area" if o > AREA_REACH_MM else
                                     f"the taught plane is sure there only to {3 * s:.1f} mm: touch the table nearer"
                                     if s is not None and 3 * s > PLANE_3SIGMA_MAX_MM else
                                     "outside the table area the cameras see")
                    continue
            for u in (d, -d):
                skills._go_on()                              # STOP ends a long search too
                for lean_s in ((lean,) if not lean else (lean, -lean)):
                    p = _candidate(rose, along, u, lean_s, plane, start, offer, notes, clear)
                    if p is not None:
                        yield p


def _gentle(plan):
    """FAST and a grasp nearer the free end than GENTLE_BELOW_MM: the rose moves with the slow mode's HOLD speeds."""
    return FAST and plan.along < GENTLE_BELOW_MM


def _hold(plan):
    """move_joints keywords for a joint move with the rose of `plan` in the hand."""
    return {"speed": "slow", "holding": 50.0} if _gentle(plan) else {"holding": True}


def _hold_mm_s(plan):
    """mm/s of a straight move with the rose of `plan` in the hand."""
    return 10.0 if _gentle(plan) else HOLD_MM_S


def _stalk_turn_deg(plan, line):
    """deg between the hand's stalk axis in `plan` and a stalk line (p, d) on the table."""
    u = np.asarray(plan.u, float)[:2]
    u = u / np.linalg.norm(u)
    return math.degrees(math.acos(min(1.0, abs(float(np.asarray(line[1], float)[:2] @ u)))))


def _best(gen, every=False):
    """The best plan of `gen`: one with the wrist camera up at the offer before any other (the hand does not look
    upside-down to the person), then the best scored; the first such scoring GOOD_SCORE unless `every`."""
    def key(p):
        return (p.cam_up is None or p.cam_up > 0.0, p.score)
    best = None
    for p in gen:
        if best is None or key(p) > key(best):
            best = p
        if best.score >= GOOD_SCORE and key(best)[0] and not every:
            break
    return best


def camera_up_mm(offer_pose):
    """mm the wrist camera stands above the flange at `offer_pose` (from the wrist calibration; None without one).
    The grasp's two yaws 180 deg apart hold the same; at the offer one puts the camera above the jaws, the other
    below them."""
    try:
        X = _wrist_calib()[1]
    except skills.SkillError:
        return None
    R = calib.rpy_matrix(*offer_pose[3:])
    return float((R @ X[:3, 3])[2])


def _on_table(rose):
    (x0, x1), (y0, y1) = TABLE_AREA
    tip = rose.head + HEAD_MM * rose.direction
    return all(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (rose.free, rose.head, tip))


def _laid(pick, place, u2):
    """The rose as it lies after `pick` laid it down at `place` (x, y) with the hand along `u2`."""
    d2 = pick.head_sign * _unit([u2[0], u2[1], 0.0])
    p = np.array([place[0], place[1], 0.0])
    return Rose(p - pick.along * d2, p + (pick.held.length - pick.along) * d2)


def _regrasp(rose, plane, start):
    """A Regrasp for a rose no pick can hand over as it lies; None when none works. Places in the near zone and turns
    are tried for the first REGRASP_PICKS picks that reach, the first that works taken, at most REGRASP_S long."""
    t0 = time.time()
    (x0, x1), (y0, y1) = ZONE
    for n, pick in enumerate(candidates(rose, plane, start, offer=False)):
        if n >= REGRASP_PICKS:
            break
        jc = pick.joints["carry"]
        for py in np.linspace(y0 + 30, y1 - 50, 3):
            for px in np.linspace(x0 + 50, x1 - 50, 3):
                for deg in range(0, 360, 30):
                    skills._go_on()
                    if time.time() - t0 > REGRASP_S:
                        return None
                    u2 = np.array([math.cos(math.radians(deg)), math.sin(math.radians(deg)), 0.0])
                    laid = _laid(pick, (px, py), u2)
                    if not _on_table(laid):
                        continue
                    R2 = hand_down(u2, pick.lean)      # as it was picked: the held stalk lies level again
                    z = table_z(px, py, plane)
                    low = TIP_CLEAR_MM + FINGER_HALF_MM * math.sin(math.radians(abs(pick.lean))) + PLACE_EXTRA_MM
                    way = [("above", pose_for([px, py, z + CARRY_MM], R2)),
                           ("down", pose_for([px, py, z + low], R2)),
                           ("up", pose_for([px, py, z + CARRY_MM], R2))]
                    if not held_line_ok(pick.held, way[0][1], way[1][1], plane):
                        continue
                    for jp in solutions(way[0][1], jc):
                        m = path_margin(jc, jp, plane, pick.held, empty_sag=False)
                        if m is None:
                            continue
                        rows = skills.ik_chain(way[1:], jp)
                        if not line_ok(rows):
                            continue
                        after = next(candidates(laid, plane, start, leans=(0.0,)), None)   # one will do
                        if after is None:
                            break
                        return Regrasp(pick, np.array([px, py, z]), u2, way,
                                       {"above": jp, **{r[0]: r[2] for r in rows}},
                                       min(pick.score, after.score, m / 10.0))
    return None


def held_line_ok(held, p0, p1, plane, n=11):
    """Whether the held rose (free end, head end, top) stays above the table all along the straight line p0 -> p1."""
    R, f0 = _frame_of(p0)
    _, f1 = _frame_of(p1)
    for k in range(n):
        f = f0 + (f1 - f0) * k / (n - 1)
        for p in held.points(R, f):
            if float(p[2]) - table_z(p[0], p[1], plane) < -0.5:
                return False
    return True


def choose_grasp(rose, plane=None, start=None, first_test=None, max_along=None, leans=None):
    """The best GraspPlan for the rose lying on the table, a Regrasp when it must be laid down again first, None when
    it can't be picked at all (too far: ask for it nearer). Pure calculation (offline kinematics). `first_test`
    (default FIRST_TEST): lean 0 only, the grasp point inside the touched table area, no regrasp. `max_along`: no grasp
    further from the free end (a leaf seen past it). `leans`: only these (default: LEANS; FIRST_TEST: first_test_leans())."""
    rose = as_rose(rose)
    if rose is None:
        return None
    plane = table_plane() if plane is None else plane
    start = motion.poses()[skills.home()] if start is None else start
    first = FIRST_TEST if first_test is None else first_test
    area = None
    if first:
        area = table_touches()
        if area is None:
            return None
    if leans is None:
        leans = first_test_leans() if first else LEANS
    cap = GRIP_MM[1] if max_along is None else max_along
    first_band = (GRIP_BAND_MM[0], min(GRIP_BAND_MM[1], cap))
    last = (GRIP_MM[0], min(GRIP_BAND_MM[0] - 1.0, cap))
    for band in (first_band, last):                     # the band (every grasp in it scored), then a last resort
        if band[1] < band[0]:
            continue
        why = {}
        for lean in leans:                              # leaned only when straight down reaches nothing
            best = _best(candidates(rose, plane, start, leans=(lean,), area=area, band=band, why=why),
                         every=band is first_band)
            if best is not None:
                if band is last:
                    log(f"last resort: a grasp {best.along:.0f} mm from the free end")
                return best
        if band is first_band:
            log(f"no grasp {band[0]:.0f}-{band[1]:.0f} mm from the free end reaches an upright offer here"
                + (f" within {AREA_REACH_MM:.0f} mm of the touched table area" if area is not None else ""))
            for along in sorted(why):                   # J5 +-118.2 / -118.1 ...: one line each
                notes = (re.sub(r"(J\d) -?(\d+)\.\d+ deg", r"\1 ±\2 deg", n) for n in why[along])
                log(f"  {along:.0f} mm: " + "; ".join(dict.fromkeys(notes)))
    return None if first else _regrasp(rose, plane, start)


# ---------- the wrist camera's look over the near zone ----------
def _wrist_calib():
    try:
        d = json.loads(WRIST_CALIB.read_text())
    except (OSError, ValueError):
        raise skills.SkillError(NO_WRIST) from None
    return np.array(d["K"], float), np.array(d["T_flange_cam"], float), tuple(d.get("size", (1280, 720)))


def to_pixel(points, pose, cam=None):
    """Pixels (Nx2) of base-frame points seen by the wrist camera at flange `pose` (no lens distortion: a check)."""
    K, X, _ = cam or _wrist_calib()
    R, f = _frame_of(pose)
    F = np.eye(4)
    F[:3, :3], F[:3, 3] = R, f
    T = np.linalg.inv(F @ X)
    P = np.asarray(points, float) @ T[:3, :3].T + T[:3, 3]
    uv = P @ K.T
    out = uv[:, :2] / uv[:, 2:3]
    out[P[:, 2] <= 0] = np.nan
    return out


def _parts(n):
    """The near zone cut into n parts along x."""
    (x0, x1), ys = ZONE
    step = (x1 - x0) / n
    return [((x0 + k * step, x0 + (k + 1) * step), ys) for k in range(n)]


def _sees(part, pose, plane, cam):
    (x0, x1), (y0, y1) = part
    corners = np.array([[x, y, table_z(x, y, plane)] for x in (x0, x1) for y in (y0, y1)])
    px = to_pixel(corners, pose, cam)
    w, h = cam[2]
    return not (np.isnan(px).any() or px.min() < LOOK_MARGIN_PX or px[:, 0].max() > w - LOOK_MARGIN_PX or
                px[:, 1].max() > h - LOOK_MARGIN_PX)


def look_at(c, plane, start, half=END_LOOK_HALF_MM):
    """(flange pose, joints, way) of a straight-down wrist look with the table `half` mm around point c (x, y) in the
    picture: `way` the joint moves there from `start` (straight, or through the safe "look" pose when the straight
    move does not pass path_margin), of all the first look pose's arm answers the one whose way stays furthest from
    the robot's body and the head (the largest smallest margin); None when no look pose has one."""
    cam = _wrist_calib()
    part = ((c[0] - half, c[0] + half), (c[1] - half, c[1] + half))
    for up in LOOK_TIPS_MM:
        for dx, dy in LOOK_SHIFTS:
            for yaw in LOOK_YAWS:
                skills._go_on()
                R = hand_down([math.cos(math.radians(yaw)), math.sin(math.radians(yaw))])
                x, y = c[0] + dx, c[1] + dy
                pose = pose_for([x, y, table_z(x, y, plane) + up], R)
                if not _sees(part, pose, plane, cam):
                    continue
                best = _safest_way(start, solutions(pose, start), plane)
                if best is not None:
                    return pose, best[1][-1], best[1]
    return None


def _safest_way(start, targets, plane):
    """(margin, [joints, ...]) of the way from `start` to one of `targets` whose smallest path_margin is largest:
    straight, or through motion's taught "look" pose (a known safe pose, the arm in); None when none passes."""
    vias = [motion.nearest(list(v), list(start)) for k, v in motion.poses().items() if k == "look"]
    best = None
    for j in targets:
        ways = [[j]] + [[v, motion.nearest(list(j), list(v))] for v in vias]
        for way in ways:
            prev, m = list(start), 1e9
            for q in way:
                mq = path_margin(prev, q, plane)
                if mq is None:
                    m = None
                    break
                m, prev = min(m, mq), list(q)
            if m is not None and (best is None or m > best[0]):
                best = (m, way)
    return best


def look_poses(plane, start):
    """[(flange pose, joints)] of the wrist camera's looks that together see the whole near zone (ZONE, LOOK_MARGIN_PX
    inside the picture) on the table, fingers straight down, each reached by a checked joint move from `start`: one
    look when one does, else the zone in 2 or 3 parts. [] when there is none."""
    cam = _wrist_calib()
    for n in (1, 2, 3):
        out = []
        for part in _parts(n):
            (x0, x1), (y0, y1) = part
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            hit = None
            for up in LOOK_TIPS_MM:
                for dx, dy in LOOK_SHIFTS:
                    for yaw in LOOK_YAWS:
                        skills._go_on()
                        R = hand_down([math.cos(math.radians(yaw)), math.sin(math.radians(yaw))])
                        x, y = cx + dx, cy + dy
                        pose = pose_for([x, y, table_z(x, y, plane) + up], R)
                        if not _sees(part, pose, plane, cam):
                            continue
                        for j in solutions(pose, start):
                            if path_margin(start, j, plane) is not None:
                                hit = (pose, j)
                                break
                        if hit:
                            break
                    if hit:
                        break
                if hit:
                    break
            if hit is None:
                break
            out.append(hit)
        else:
            return out
    return []


# ---------- the robot (FlowerSkill talks to it only through this; tests give a stand-in) ----------
class Robot:
    """The real arm, gripper, cameras, body and voice. Every read retries the controller's dropped answers."""

    def __init__(self, lang="en", listen=None):
        self.lang = lang
        self._listen = listen
        self._speaking = threading.Lock()
        self._wrist = None                                  # the open wrist camera (KEEP_WRIST_CAM)
        self._focus_at = 0.0                                # when prefocus last turned its lens

    # the arm
    def _read(self, fn, what):
        """A pure read of the controller, asked again READ_TRIES times when the connection drops."""
        for k in range(READ_TRIES):
            try:
                return fn()
            except (ConnectionError, OSError, motion.MotionError) as e:
                log(f"{what}: {e}; asking again")
                time.sleep(READ_BACKOFF_S * (k + 1))
        raise skills.SkillError(NO_CONTROLLER)

    def joints(self):
        return list(self._read(motion.joints, "joints"))

    def tcp(self):
        return list(self._read(motion.tcp, "tcp"))

    def _still(self):
        """The joints once the arm stands still (two reads alike), STILL_S at most (then stopped)."""
        t0, last = time.time(), self.joints()
        while time.time() - t0 < STILL_S:
            time.sleep(0.3)
            now = self.joints()
            if max(abs(a - b) for a, b in zip(now, last)) < 0.1:
                return now
            last = now
        self._stop_safely()
        return self.joints()

    def _stop_safely(self):
        for k in range(READ_TRIES):
            try:
                return motion.stop()
            except (ConnectionError, OSError, motion.MotionError) as e:
                log(f"stop: {e}; again")
                time.sleep(READ_BACKOFF_S * (k + 1))

    def _move(self, send, at_target, on_way, what):
        """send() a checked move. A dropped connection (or the arm's state lost while it moved) never re-sends blindly:
        the arm is read once it stands still; at the target: done; on the checked way (between start and target):
        the rest of the same move is sent again; anywhere else: stopped, SkillError."""
        for k in range(MOVE_TRIES):
            skills._go_on()
            try:
                return send()
            except (ConnectionError, OSError, motion.MotionError) as e:
                if skills._cancel.is_set() or not _transient(e):
                    raise
                log(f"{what}: the controller dropped ({e}): where is the arm?")
                here = self._still()
                if at_target(here):
                    log(f"{what}: the arm is there")
                    return None
                if not on_way(here):
                    break
                log(f"{what}: on its checked way: the rest of the move again")
        self._stop_safely()
        raise skills.SkillError(NO_CONTROLLER)

    def confirm(self, way, ja):
        return skills.confirm(way, ja)

    def move_joints(self, j, speed=JOINT_SPEED, holding=False):
        """`holding`: the rose in the hand: HOLD_PERCENT (or `holding` %, a number) of the speed and acceleration
        (and never over the cap)."""
        skills._go_on()
        cap = None
        if holding:
            cap = (HOLD_PERCENT if holding is True else float(holding)) * min(motion.speed_percent(),
                                                                              SPEED_CAP_PERCENT) / 100.0
        start = self.joints()
        target = motion.nearest(list(j), start)
        self._body_guard([(start, target)])

        def send():
            with _speed_cap(cap):
                return motion.move_joints(list(j), speed)
        self._move(send, lambda here: _joints_near(here, target, 0.5), lambda here: _on_joint_way(start, target, here),
                   "joint move")

    def move_line(self, pose, mm_s=LINE_MM_S):
        skills._go_on()
        p0 = self.tcp()
        self._body_guard(_line_joints(p0, pose, self.joints()))
        self._move(lambda: motion.move_linear(target=list(pose), mm_s=mm_s),   # mm_s as given: the slider does not
                   lambda here: _poses_near(self.tcp(), pose, 0.5, 0.5),         # scale it
                   lambda here: _on_line(p0, pose, self.tcp()), "straight move")

    def reaches(self, pose):
        """The controller's IK has an answer for `pose` from the joints now (motion.move_linear asks the same before
        a straight move); True when it can't be asked (the move itself asks again)."""
        try:
            now = self.joints()
            for _ in range(3):                               # it now and then answers "0" without the joints
                r = motion.arm.cmd("kine_inverse", jointPosition=now, cartPosition=list(pose))
                if "jointPosition" in r or r.get("errorCode") not in ("0", None):
                    return "jointPosition" in r
                time.sleep(0.2)
        except Exception as e:
            log(f"the controller's IK not asked: {e!r}")
        return True

    def home(self):
        """Home along arm_route's checked graph at JOINT_SPEED (its own default is the 60 deg/s route speed); where
        arm_route refuses (nothing was sent: e.g. from the tilted wrist look, "the gripper dips"), home_way's checked
        joint moves (the way out to the look, backwards)."""
        skills._go_on()
        from manipulation import arm_route
        for k in range(MOVE_TRIES):
            try:
                seq = arm_route.plan(skills.home(), leaf=True)
                hops = [j for _, j in seq]
                self._body_guard(list(zip([self.joints()] + hops[:-1], hops)), arm_route.RouteError)
                if seq:
                    log(f"arm route to {skills.home()}: {' -> '.join(n for n, _ in seq)}, checked (body too)")
                with _speed_cap():
                    arm_route.move(seq, JOINT_SPEED)
                return
            except arm_route.RouteError as e:
                log(f"arm_route refuses the way home ({e.args[0]}): the checked way back instead")
                break
            except (ConnectionError, OSError, motion.MotionError) as e:
                if skills._cancel.is_set() or not _transient(e) or k == MOVE_TRIES - 1:
                    raise
                log(f"home: the controller dropped ({e}): planned again from where the arm stands")
                self._still()
        for j in home_way(self.joints(), table_plane()):
            self.move_joints(j)

    def begin(self):
        """At the start of a run only: an old body STOP (tasks/fetch.py's flag, set by POST /stop) must not end this
        new run, as every fetch task starts. Never cleared anywhere else: a STOP during the run stays a STOP."""
        from tasks import fetch
        fetch._stop.clear()
        fetch._pause.clear()                                # a stale pause would hold every waist turn

    def stop(self):
        motion.stop()

    def read_body(self):
        """body_state from the body controller now (waist, head yaw, head pitch, lift); the last one when it does not
        answer."""
        try:
            from robot import head
            lift, waist, yaw, pitch = head.status()
            body_state[:] = [float(waist), float(yaw), float(pitch), float(lift)]
        except Exception as e:
            log(f"body not read ({e!r}): the last reading counts")
        return list(body_state)

    def _body_guard(self, moves, error=skills.SkillError):
        """The last check before anything is sent: every joint move (j0, j1) of `moves` keeps BODY_CLEAR_MM from
        the robot's own body as it stands now (body_need); `error` (nothing sent) when one does not."""
        state = self.read_body()
        for j0, j1 in moves:
            need = body_need(j0, state)
            clear, an, bn = body_path(j0, j1, state, need=need, points=BODY_GUARD_POINTS)
            if clear < need:
                log(f"refused: the {an} would come {clear:.0f} mm from my {bn} (needs {need:.0f})")
                raise error(NEAR_BODY)

    # the gripper (no feedback: the wrist camera tells)
    def _grip(self, fn):
        for i in range(GRIP_RETRIES):
            try:
                return fn()
            except (ConnectionError, OSError, RuntimeError) as e:
                log(f"gripper: {e}; again")
                time.sleep(skills.RETRY_S * 2 ** i)
        raise skills.SkillError(NO_GRIPPER)

    def close(self):
        skills._go_on()
        return self._grip(gripper.close)

    def open(self):
        return self._grip(gripper.open_)

    # the cameras
    def wrist_image(self, focus):
        """A wrist picture taken now, focused for `focus`. KEEP_WRIST_CAM: from the camera kept open, the frames
        buffered while the arm moved thrown away first."""
        from vision import wrist_cam
        if not KEEP_WRIST_CAM:
            with wrist_cam.WristCam(focus) as cam:
                return cam.read()
        if self._wrist is None:
            self._wrist = wrist_cam.WristCam(focus)
            return self._wrist.read()
        cam = self._wrist
        if cam.cap is None:                                 # it dropped off the USB and did not open again
            cam.open()
        before = cam.focus_now
        cam.focus(focus)                                    # a new focus throws the old frames away itself
        if cam.focus_now == before:
            left = wrist_cam.FOCUS_SETTLE_S - (time.time() - self._focus_at)
            if left > 0:                                    # set by prefocus a moment ago: the lens still moving
                time.sleep(left)
            cam._drop()
        return cam.read()

    def prefocus(self, focus):
        """Turn the kept-open wrist camera's lens to `focus` now without waiting (wrist_image waits only for what is
        left of FOCUS_SETTLE_S): called before a move whose end takes a picture."""
        from vision import wrist_cam
        cam = self._wrist
        if not KEEP_WRIST_CAM or cam is None or cam.cap is None:
            return
        value = wrist_cam.focus_value(focus)
        if value != cam.focus_now:
            cam.cap.set(wrist_cam.cv2.CAP_PROP_FOCUS, value)
            cam.focus_now = value
            self._focus_at = time.time()

    def close_cameras(self):
        """Let go of the wrist camera (the end of a run): other programs may open it then."""
        if self._wrist is not None:
            self._wrist.close()
            self._wrist = None

    def save_look(self, img, tag):
        """Keep a wrist look picture in LOOKS_DIR (for looking into a failure later); never fails the skill."""
        try:
            import cv2
            LOOKS_DIR.mkdir(parents=True, exist_ok=True)
            t = time.time()
            name = time.strftime("%Y%m%d_%H%M%S", time.localtime(t)) + f"_{int(t * 1000) % 1000:03d}_{tag}.jpg"
            cv2.imwrite(str(LOOKS_DIR / name), img)
        except Exception as e:
            log(f"look picture not saved: {e!r}")

    def torso(self):
        """(colour BGR, depth) of a torso frame taken after the last move."""
        import cv2
        from vision import camview
        camview.want("torso")
        skills.fresh(camview.raw_path("torso"), "torso")
        return cv2.imread(str(camview.raw_path("torso"))), camview.depth("torso")

    # the body
    def _waist_steps(self, want, target=None):
        """The waist to `want` deg from the front in WAIST_STEP_DEG steps, STOP (both flags) looked at before each;
        `target`: the person's angle from the front the head keeps facing. False when a step is refused."""
        from tasks import fetch
        cur = fetch._waist_turn()
        while abs(want - cur) >= 1.0:
            skills._go_on()
            if fetch._stop.is_set():
                raise fetch.Stopped()
            nxt = cur + max(-WAIST_STEP_DEG, min(WAIST_STEP_DEG, want - cur))
            if not fetch._waist_to(nxt, in_place=True, look=None if target is None else target - cur):
                return False
            now = fetch._waist_turn()
            if abs(now - cur) < 0.5:                            # it did not turn: no endless loop
                return False
            cur = now
        return True

    def turn_to(self, bearing):
        """Waist (WAIST_MAX_DEG at most, in steps) and head to `bearing` deg from the waist (+ left), as
        wave_greet._face. Never clears a STOP."""
        from tasks import fetch
        from robot import head
        skills._go_on()
        start = fetch._waist_turn()
        want = max(-WAIST_MAX_DEG, min(WAIST_MAX_DEG, start + bearing))
        if abs(bearing) >= 5.0 and self._waist_steps(want, start + bearing):
            return True
        skills._go_on()
        try:
            lift, waist, _, pitch = head.status()
            yaw = max(-head.YAW_LIMIT, min(head.YAW_LIMIT, bearing))      # the head sits on the waist
            head.moveto([lift, waist, yaw, pitch], timeout=5)
        except Exception as e:
            log(f"head: {e!r}")
        return True

    def front(self):
        """Waist and head back to the front: the table zone and the cameras' views are measured there."""
        from tasks import fetch
        skills._go_on()
        if not self._waist_steps(0.0):
            raise skills.SkillError(NO_FRONT)
        skills._go_on()
        self._waist_fine()
        fetch.head_ahead()

    def waist_deg(self):
        """deg the waist is turned from the front (fetch._waist_turn)."""
        from tasks import fetch
        return float(self._read(fetch._waist_turn, "waist"))

    def _waist_fine(self):
        """The last bit to the front that fetch._waist_to leaves (it does not turn under 1 deg): a direct body move of
        at most 1.5 deg (no sweep to check), waited for up to 3 s."""
        from robot import head
        off = self.waist_deg()
        if WAIST_FRONT_DEG < abs(off) <= 1.5:
            lift, waist, yaw, pitch = head.status()
            log(f"waist {off:+.2f} deg from the front: the last bit")
            head.moveto([lift, waist - off, yaw, pitch])
            end = time.time() + 3.0
            while time.time() < end and abs(self.waist_deg()) > WAIST_FRONT_DEG:
                time.sleep(0.1)

    # the voice
    def say(self, line):
        text = line[0] if self.lang == "en" else line[1]
        log(f"say: {text}")

        def run():
            if not self._speaking.acquire(blocking=False):
                return
            try:
                from audio import mouth
                mouth.say(text)
            except Exception as e:
                log(f"say failed: {e!r}")
            finally:
                self._speaking.release()
        threading.Thread(target=run, daemon=True).start()

    def hear(self, wait_s):
        """Words said within `wait_s` (heard() first: the assistant hears while it runs), None when nothing."""
        got = wait_heard(0.0)
        if got:
            return got
        if self._speaking.acquire(timeout=SPEAK_MAX_S):     # never listen while Lumi itself speaks
            self._speaking.release()
        if self._listen is not None:
            return self._listen(wait_s)
        from audio import ears
        return ears.listen(wait_s, abort=skills._cancel.is_set)


class Eyes:
    """vision/flower.py (agent A1), imported when first used."""

    def _v(self):
        from vision import flower as vflower
        return vflower

    def rose_torso(self, frame, depth, plane):
        v = self._v()
        return v.find_rose_torso(frame, depth, plane=plane) if _takes(v.find_rose_torso, "plane") else \
            v.find_rose_torso(frame, depth)

    def rose_wrist(self, img, pose, plane):
        v = self._v()
        fn = getattr(v, "find_rose_wrist", None)
        return fn(img, pose, plane) if fn else None

    def heads_torso(self, frame, depth, plane):
        fn = getattr(self._v(), "heads_torso", None)
        return fn(frame, depth, plane=plane) if fn else []

    def heads_wrist(self, img, pose, plane):
        fn = getattr(self._v(), "heads_wrist", None)
        return fn(img, pose, plane) if fn else []

    def finger_gap(self, img, pose, tips_z):
        fn = getattr(self._v(), "finger_gap", None)
        return fn(img, pose, tips_z) if fn else None

    def stalk_wrist(self, img, pose, plane, hint=None):
        v = self._v()
        return v.find_stalk_wrist(img, pose, plane, hint=hint) if _takes(v.find_stalk_wrist, "hint") else \
            v.find_stalk_wrist(img, pose, plane)

    def in_hand(self, img, stage="lift"):
        v = self._v()
        return v.in_hand(img, stage) if _takes(v.in_hand, "stage") else v.in_hand(img)

    def head_side(self, frame, depth, head_at, other_at):
        """"head" / "other" / None: which end of the held rose the torso camera sees the red head at."""
        fn = getattr(self._v(), "head_side_torso", None)
        return fn(frame, depth, head_at, other_at) if fn else None

    def head_up(self, frame, depth, centre):
        """The torso camera sees the red head held up at `centre` (True / False; None: can't tell)."""
        fn = getattr(self._v(), "head_up_torso", None)
        return fn(frame, depth, centre) if fn else None

    def leaf_near(self, img, pose, plane, point, head_dir):
        return leaf_near(img, pose, plane, point, head_dir)

    def look_joints(self):
        """The joints of vision/flower.py's look over the near zone (LOOK_JOINTS), None when it has none."""
        j = getattr(self._v(), "LOOK_JOINTS", None)
        return list(j) if j else None

    def person(self):
        """(bearing deg from the waist's front, + left; the same from the base's front) of the nearest person, None
        when nobody is seen."""
        p = self._v().person_direction()
        self.last_person = p
        if p is None:
            return None
        b = float(_get(p, "bearing_deg", "bearing"))
        base = _get(p, "base_bearing_deg")
        return b, float(b if base is None else base)


def _takes(fn, name):
    import inspect
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _line_of(stalk):
    """(point xy, unit direction xy) of vision/flower.py's StalkLine (or a dict / tuple of the same)."""
    if stalk is None:
        return None
    if isinstance(stalk, (tuple, list)) and len(stalk) == 2:
        p, d = stalk
    else:
        p = _get(stalk, "point", "point_mm", "centre", "center")
        d = _get(stalk, "direction", "dir")
        if p is None or d is None:
            a, b = _get(stalk, "a", "start", "p0"), _get(stalk, "b", "end", "p1")
            if a is None or b is None:
                return None
            p, d = (np.array(a, float) + np.array(b, float)) / 2, np.array(b, float) - np.array(a, float)
    return np.array(p, float)[:2], _unit([d[0], d[1], 0.0])[:2]


class _Relook(Exception):
    """This pick can't go on: back up and look at the table again."""


# ---------- the skill ----------
class FlowerSkill:
    """Look, plan, pick, verify, turn to the person, offer, wait for thank you, release, check it is gone; again
    until STOP. method "rl": the learned policy (rl/flower/runner.py FlowerPolicy) gives the arm targets of the pick;
    everything else is the same."""

    def __init__(self, method="planned", lang="en", robot=None, eyes=None, listen=None):
        if method not in ("planned", "rl"):
            raise skills.SkillError(BAD_METHOD)
        if lang != "ko":                                    # the app's language is only a hint: Korean by default
            log(f"the app asked for {lang!r}: speaking Korean until someone says an English sentence")
        self.method, self.robot = method, _Pausable(robot or Robot("ko", listen), self)
        self.relook_ok = False                              # a pause now: look at the rose again on resume
        self.robot.lang = "ko"
        self.eyes = eyes or Eyes()
        self.policy = None
        self.plane = None
        self.looks = None                                   # look_poses(), worked out at the first wrist look
        self.wrist_looked = -1e9                            # when the wrist camera last went round its looks
        self.asked_at = -1e9
        self.waiting = None                                 # the rose no grasp reached: plan again once it is moved
        self.ask = CLOSER                                   # ... and what the person was asked
        self.given_at = None
        self.deeper = 0.0                                   # mm the next grasp goes below TIP_CLEAR_MM (same lie)
        self.max_along = None                               # no grasp further from the free end (a leaf seen; same lie)
        self.seen_from = self.lie_from = "a look"           # which camera and pose gave the estimate (for the log)
        self.near = None                                    # (x, y) of the last grasp spot after a miss / put-back
        self.lie = None                                     # the rose as it lay at the last pick
        self.head_hint = None                               # (x, y): the head lies at this end (the torso camera saw
                                                            # the ends swapped after a pick)

    # ----- set-up -----
    def _ready(self, hover=False):
        self.plane = table_plane()
        _head_centre()
        _wrist_calib()
        if FIRST_TEST:
            if table_touches() is None:
                raise skills.SkillError(NO_TOUCHES)
            if not hover and not hover_ok():
                log("no hover check for this jaw axis, table and wrist calibration")
                raise skills.SkillError(NO_HOVER)
        if self.method == "rl":
            try:
                from rl.flower.runner import FlowerPolicy
                self.policy = FlowerPolicy()
            except (ImportError, OSError) as e:                # not written, or no exported policy file
                log(f"rl: {e!r}")
                raise skills.SkillError(NO_RL) from e

    def _phase(self, p):
        if state["phase"] != p:
            log(f"phase {p}")
        state["phase"] = p

    def _hold(self, relook=False):
        """While paused: hold here (STOP ends it, raises). Seconds held. `relook` and a pause before the grasp closed
        (relook_ok): _Relook, the pick looks at the rose again from the align pose."""
        if not _paused.is_set():
            return 0.0
        t0 = time.time()
        log(f"paused ({state.get('phase')})")
        while _paused.is_set():
            skills._cancel.wait(0.2)
            skills._go_on()
        log("going on")
        if relook and self.relook_ok:
            self.relook_ok = False
            raise _Relook("paused before the grasp: looking at the rose again")
        return time.time() - t0

    def _wait_again(self):
        """After PUT_DOWN_ASK: until a yes (the assistant passes it through heard(), or Lumi hears it) or a voice / app
        repick; STOP ends it (raises)."""
        while True:
            skills._go_on()
            if _take_command("repick"):
                log("voice: pick it again")
                return
            text = self.robot.hear(HEAR_S)
            skills._go_on()
            if text and text != RELEASE_MARK:
                log(f"heard while asking: {text!r}")
                if wants_again(text):
                    return

    def _look_wait(self, s):
        """_wait while no rose is seen; ends early on a voice repick."""
        end = time.time() + s
        while time.time() < end and _command["name"] != "repick":
            self._wait(min(0.2, end - time.time()))

    def _wait(self, s):
        """Wait `s` (and while paused), or end at once on STOP."""
        if skills._cancel.wait(s):
            skills._go_on()
        self._hold()

    def run(self):
        """Hand over roses until STOP. Returns {given, picks, drops, stopped}; SkillError for a refusal or fault."""
        skills._cancel.clear()
        state.update(phase="looking", given=0, picks=0, drops=0, method=self.method, stopped=False, paused=False)
        _paused.clear()
        _drain_heard()
        self._ready()
        self.fails = 0
        if not self._near_home():                          # before the first open: a held rose must not drop
            self._bring_home()
        _set_command(None)
        _running.set()
        try:
            self.robot.begin()
            self.robot.open()
            self.robot.home()
            self._front()
            rose = None
            while True:
                rose = self.cycle(rose)
        except Exception as e:
            stopped = type(e).__name__ == "Stopped" or (
                skills._cancel.is_set() and isinstance(e, (skills.SkillError, motion.MotionError)))
            if not stopped:
                log(f"ended: {e}")
                self._safe_end(e)
                raise
            try:
                self.robot.say(STOP_SAID.pick())
            except Exception as e2:                         # never instead of the stop
                log(f"stop line not said: {e2!r}")
        finally:
            _running.clear()
            _paused.clear()
            state["paused"] = False
            _set_command(None)
            if hasattr(self.robot, "close_cameras"):
                self.robot.close_cameras()
        state["stopped"] = True
        log(f"stopped: given {state['given']}, picks {state['picks']}, drops {state['drops']}")
        return {"given": state["given"], "picks": state["picks"], "drops": state["drops"], "stopped": True}

    def _bring_home(self):
        """Flower pressed with the arm elsewhere: home (look) first, with the one press. Refused, said and
        SkillError(NOT_HOME), when the gripper holds something (tasks/fetch's state) or no checked way exists. A hand
        up for the greeting is handed over first: wave_greet.lower() ends its swings and brings it down by its own
        checked way and stops holding it up; then Robot.home: arm_route's checked graph, the body guard on every hop,
        else home_way's checked joint moves."""
        if _holding() is not False:
            log("away from home with something in the gripper (or it is not known): not moved")
            self.robot.say(HOLDING_SAID)
            raise skills.SkillError(NOT_HOME)
        log("away from home: to the home pose first, by the checked way")
        log("getting the arm ready first (silent)")
        try:
            from tasks import wave_greet
            wave_greet.lower()                              # the greeting lets go of the arm (nothing if it is off)
        except Exception as e:
            log(f"wave_greet did not let go of the arm: {e!r}")
        self.robot.begin()
        try:
            self.robot.home()
        except skills.SkillError as e:
            log(f"no checked way home: {e.args[0] if e.args else e!r}")
            self.robot.say(NOT_HOME_SAID)
            raise skills.SkillError(NOT_HOME) from e
        if not self._near_home():
            self.robot.say(NOT_HOME_SAID)
            raise skills.SkillError(NOT_HOME)

    def _safe_end(self, e):
        """A run ending on a fault (not a STOP) never leaves the arm hanging low: the controller is read again (each
        read reconnects); with the tips lower than SAFE_UP_MM over the table they go straight up to it at SAFE_UP_MM_S
        (the fingers as they are: a stalk between them stays held or lies on the table), checked as every move. Then
        the reason is said. Nothing here raises: the fault itself is what the run ends with."""
        try:
            pose = self.robot.tcp()
            t = tips_of(pose)
            gap = float(t[2] - table_z(t[0], t[1], self.plane))
            if gap < SAFE_UP_MM:
                log(f"ended with the tips {gap:.0f} mm over the table: up to {SAFE_UP_MM:.0f} mm first")
                R = calib.rpy_matrix(*pose[3:])
                self.robot.move_line(pose_for(t + [0.0, 0.0, SAFE_UP_MM - gap], R), SAFE_UP_MM_S)
        except Exception as e2:                             # still no controller, or the move refused: as it is
            log(f"could not lift the arm after the fault: {e2!r}")
        try:
            self.robot.say(ENDED_CONTROLLER if NO_CONTROLLER in str(e) or _transient(e) else ENDED_FAULT)
        except Exception as e2:
            log(f"could not say why it stopped: {e2!r}")

    # ----- one round -----
    def cycle(self, rose=None):
        """One round from a look to the rose given (or put down again). Returns a rose already seen for the next round
        (it fell back on the table), else None."""
        skills._go_on()
        if _take_command("repick"):                         # "떨어졌어, 다시 줘": a fresh look and a pick, as after a drop
            log("voice: looking again to pick it again")
            self.waiting, self.ask_first = None, False
            rose = None
        if rose is None and self.waiting is not None and self._still_there():
            return self._wait_moved()                       # from where the arm is: no trip home and back
        if rose is None:
            self._phase("looking")
            rose = self.look()
        if rose is None:
            self.waiting = None
            self._phase("no_rose")
            self._look_wait(LOOK_EVERY_S)
            return None
        if getattr(self, "ask_first", False):              # given, and a rose on the table again: the guest put it
            log("a rose on the table after it was given: the guest put it down; asking before picking it again")
            self._phase("put_down")                         # down (15:30-15:36): no "it fell", no pick of its own
            self.robot.say(PUT_DOWN_ASK.pick())
            self._wait_again()
            self.ask_first = False
            self._phase("repicking")
            return None                                     # a fresh look: it may have been moved meanwhile
        if self.waiting is not None:
            if not rose_moved(self.waiting, (rose.free, rose.head)):
                return self._wait_moved()
            log("the rose was moved: planning again")
            self.waiting = None
        if self.lie is not None and _look_kind(self.lie_from) == _look_kind(self.seen_from) and \
                max(np.linalg.norm((rose.free - self.lie.free)[:2]),
                    np.linalg.norm((rose.head - self.lie.head)[:2])) > DEPTH_RESET_MM:
            log("the rose lies elsewhere now: grasp depth back to normal")
            self.deeper, self.max_along = 0.0, None
        if self.lie is not None:                            # both estimates: a biased look shows here
            df, dh = (rose.free - self.lie.free)[:2], (rose.head - self.lie.head)[:2]
            log(f"against the last estimate ({self.lie_from}): free end {df[0]:+.0f}, {df[1]:+.0f} mm, head end "
                f"{dh[0]:+.0f}, {dh[1]:+.0f} mm (now {self.seen_from})")
        if self.head_hint is not None:
            if np.linalg.norm(rose.free[:2] - self.head_hint) < np.linalg.norm(rose.head[:2] - self.head_hint):
                rose = Rose(rose.head.copy(), rose.free.copy())
                log("head side: the torso camera saw the ends swapped at the last pick: turned round")
            self.head_hint = None
        self.lie, self.lie_from = rose, self.seen_from
        start = self.robot.joints()
        plan = self.plan(rose, start)
        if plan is None and not self._near_home():         # maybe it reaches from home: worked out first, the arm
            plan = self.plan(rose, motion.nearest(motion.poses()[skills.home()], start))   # goes only if it does
            if plan is not None:
                log("a grasp reaches from home: home first")
                self.robot.home()
        if plan is None:
            self._phase("no_rose")
            self.ask = move_hint(rose, table_touches() if FIRST_TEST else None)
            log(f"no grasp reaches the rose here: asking \"{self.ask[0]}\", then waiting for it to be moved")
            self._guide(self.ask)
            self.asked_at = time.time()
            self.waiting = rose
            self._look_wait(LOOK_EVERY_S)
            return None
        if isinstance(plan, Regrasp):
            log(f"regrasp: lay it down at ({plan.place[0]:.0f}, {plan.place[1]:.0f}) turned "
                f"{math.degrees(math.atan2(plan.u[1], plan.u[0])):.0f} deg first")
            if self.pick(plan.pick):
                self.lay_down(plan)
            self.robot.home()
            return None
        if not self.pick(plan):
            self.near = plan.point[:2].copy()               # look again from here, over where it was gripped
            return None
        return self.hand_over(plan)

    def _still_there(self):
        """A wrist picture from where the arm is (no move): True when it shows the rose no grasp reached lying as it
        did; False when it is moved, gone or not in view (then the full look)."""
        img = self._table_image()
        self.robot.save_look(img, "wait")
        est = self.eyes.rose_wrist(img, self.robot.tcp(), self.plane)
        if est is None:
            return False
        vis = _get(est, "visible")
        ends = list(vis) if vis is not None else [est_free(est), est_head(est)]
        if any(e is None for e in ends):
            return False
        if rose_moved(self.waiting, ends):
            log("the rose was moved: looking again")
            self.waiting = None
            self.wrist_looked = -1e9                        # moved by the person just now: the wrist camera looks at once
            return False
        return True

    def _wait_moved(self):
        """The rose still lies where no grasp reached it: ask again now and then, wait, no plan."""
        self._phase("no_rose")
        if time.time() - self.asked_at > NEAR_ASK_S:
            self._guide(self.ask)
            self.asked_at = time.time()
        self._look_wait(LOOK_EVERY_S)
        return None

    def plan(self, rose, start):
        if self.method == "rl":
            return self._rl_plan(rose, start)
        if self.max_along is not None:
            return choose_grasp(rose, self.plane, start, max_along=self.max_along)
        return choose_grasp(rose, self.plane, start)

    # ----- looking -----
    def look(self):
        """The rose on the table: the torso camera from home first (nothing moves), then the wrist camera over the near
        zone (the torso camera sees the table only from y ~474), back home when it is not there either. After a miss or
        a put-back (self.near) the wrist camera looks over the last grasp spot from where the arm is first."""
        if self.near is not None:
            r = self._look_near()
            if r is not None:
                return r
            log("not seen near the last grasp spot: the full look from home")
            self.wrist_looked = -1e9
        self._home_if_away()
        frame, depth = self.robot.torso()
        if depth is None:                                   # colour alone can take the floor for the table
            log("no torso depth: the torso camera's look does not count")
            r = None
        else:
            est = self.eyes.rose_torso(frame, depth, self.plane)
            r = self._on_table(as_rose(est), "torso")
        if r is not None:
            log(f"seen by the torso camera: free end ({r.free[0]:.0f}, {r.free[1]:.0f}), "
                f"head end ({r.head[0]:.0f}, {r.head[1]:.0f}); head side: {head_rule(est)}")
            self.seen_from = "the torso camera"
            return r
        if time.time() - self.wrist_looked < WRIST_LOOK_S:
            return None
        self.wrist_looked = time.time()
        if self.looks is None:
            self.looks = self._one_look() or look_poses(self.plane, self.robot.joints())
            if not self.looks:
                log("no wrist camera look over the near zone reaches")
        for pose, j, *via in self.looks:
            via = via[0] if via else None
            here = self.robot.joints()
            self._prefocus("table")                         # the lens moves while the arm does
            if path_margin(here, j, self.plane) is None:    # one joint move when it passes (2 to 3 s less than two)
                if via is None or max(abs(a - b) for a, b in
                                      zip(here, motion.nearest(motion.poses()[skills.home()], here))) > 1.0:
                    continue
                self.robot.move_joints(via)                 # from home: the checked way with its via pose
            self.robot.move_joints(j)
            r = self._wrist_rose("look")
            if r is not None:
                return r
        self._home_if_away()
        return None

    def _waist_at_front(self):
        """The waist within WAIST_FRONT_DEG of the front before a wrist picture of the table (the arm frame turns with
        it), else to the front again; SkillError(NO_FRONT) when it does not get there."""
        read = getattr(self.robot, "waist_deg", None)
        if read is None:
            return
        off = read()
        if abs(off) <= WAIST_FRONT_DEG:
            return
        log(f"waist {off:+.2f} deg from the front before a look: to the front again")
        self.robot.front()
        off = read()
        if abs(off) > WAIST_FRONT_DEG:
            log(f"the waist stays {off:+.2f} deg from the front")
            raise skills.SkillError(NO_FRONT)

    def _guide(self, line):
        """A guidance line (move or turn the rose), each one at most once per GUIDE_EVERY_S."""
        said = getattr(self, "_guided", None)
        if said is None:
            said = self._guided = {}
        now = time.time()
        if now - said.get(line, -1e9) < GUIDE_EVERY_S:
            log(f"not asking again so soon: {line[0]!r}")
            return
        said[line] = now
        self.robot.say(line)

    def _table_image(self):
        """A wrist picture of the table, the waist at the front first (_waist_at_front)."""
        self._waist_at_front()
        return self.robot.wrist_image("table")

    def _wrist_rose(self, tag):
        """The rose in a wrist picture taken here (kept, tagged `tag`), its head side found if the picture lacks it."""
        img = self._table_image()
        self.robot.save_look(img, tag)
        est = self.eyes.rose_wrist(img, self.robot.tcp(), self.plane)
        r = self._on_table(as_rose(est), "wrist")
        if r is None and est is not None and _get(est, "oriented") is False:
            r = self._on_table(self._orient(est), "wrist")
        if r is not None:
            R = calib.rpy_matrix(*self.robot.tcp()[3:])
            down = -float((R @ Z_F)[2]) >= math.cos(math.radians(5.0))
            self.seen_from = f"the wrist camera ({tag}, {'straight down' if down else 'tilted'})"
            log(f"seen by {self.seen_from}: free end ({r.free[0]:.0f}, {r.free[1]:.0f}), "
                f"head end ({r.head[0]:.0f}, {r.head[1]:.0f}); head side: {head_rule(est)}")
        return r

    def _go_way(self, way):
        """The checked joint moves of a way (look_at), one after the other."""
        if len(way) > 1:
            log("the straight way is too near my body or head: through the look pose")
        for q in way:
            self.robot.move_joints(q)

    def _look_near(self):
        """After a miss or a put-back: the wrist camera from where the arm is (when the hand points straight down),
        then a little higher over the last grasp spot (a checked joint move, slow). The rose or None."""
        spot, self.near = self.near, None
        log(f"looking again from here, over the last grasp spot ({spot[0]:.0f}, {spot[1]:.0f})")
        R = calib.rpy_matrix(*self.robot.tcp()[3:])
        if -float((R @ Z_F)[2]) >= math.cos(math.radians(5.0)):
            r = self._wrist_rose("near")
            if r is not None:
                return r
        got = look_at(spot, self.plane, self.robot.joints(), NEAR_LOOK_HALF_MM)
        if got is None:
            log("no checked wrist look a little higher over the last grasp spot")
            return None
        self._go_way(got[2])
        return self._wrist_rose("near_up")

    def _orient(self, est):
        """Which end is the head of a stalk the wrist sees without its head (never guessed): a red head near one end in
        the torso picture first (no motion), else the wrist looks along the stalk past one end, then past the other
        (checked joint moves, slow). Neither: the person is asked to turn the rose. Rose or None."""
        vis = _get(est, "visible")
        ends = [np.asarray(p, float) for p in (vis if vis is not None else (est_free(est), est_head(est)))]
        p0, p1 = ends[0][:2], ends[1][:2]
        z = float(ends[0][2]) if len(ends[0]) > 2 else table_z(p0[0], p0[1], self.plane)
        if np.linalg.norm(p1 - p0) < 30.0:
            return None
        frame, depth = self.robot.torso()                   # 1: the torso picture, nothing moves
        side = head_side(p0, p1, self.eyes.heads_torso(frame, depth, self.plane)) if depth is not None else None
        if side:
            log("the torso camera sees the head at one end of the stalk")
            return rose_from(p0, p1, side, z)
        d = _unit([*(p1 - p0), 0.0])[:2]
        for end, out in ((p1, d), (p0, -d)):                # 2: along the stalk past one end, then the other
            c = end + out * END_LOOK_PAST_MM
            now = self.robot.joints()
            got = look_at(c, self.plane, now)
            if got is None:
                log(f"no checked wrist look past the stalk's end at ({end[0]:.0f}, {end[1]:.0f})")
                continue
            self._go_way(got[2])
            img = self._table_image()
            self.robot.save_look(img, "end")
            side = head_side(p0, p1, self.eyes.heads_wrist(img, self.robot.tcp(), self.plane))
            if side:
                log(f"the wrist camera sees the head past the end at ({end[0]:.0f}, {end[1]:.0f})")
                return rose_from(p0, p1, side, z)
        if time.time() - self.asked_at > NEAR_ASK_S:        # 3: ask, never guess
            self._guide(TURN_ROSE)
            self.asked_at = time.time()
        log("no head seen at either end of the stalk: asked to turn the rose")
        return None

    def _on_table(self, r, cam):
        """r, or None when an end lies more than AREA_MARGIN_MM outside SEEN_AREA (a flower elsewhere in the room)."""
        if r is None:
            return None
        (x0, x1), (y0, y1) = SEEN_AREA
        m = AREA_MARGIN_MM
        for p in (r.free, r.head):
            if not (x0 - m <= p[0] <= x1 + m and y0 - m <= p[1] <= y1 + m):
                log(f"{cam} camera: a rose at ({r.free[0]:.0f}, {r.free[1]:.0f}) - ({r.head[0]:.0f}, {r.head[1]:.0f}) "
                    "lies off the table: not this one")
                return None
        return r

    def _one_look(self):
        """vision/flower.py's look pose (the whole near zone in one picture, the hand a little tilted) when it passes
        the checks here (a clear joint move from where the arm is, the zone in view): [(pose, joints)], else []."""
        j = self.eyes.look_joints()
        if j is None:
            return []
        pose = _fk(j)
        here = self.robot.joints()
        j = motion.nearest(list(j), here)
        via = list(here[:3]) + list(j[3:])                  # the wrist turned first, high up (J4 ~-94, J6 ~+16
        # from look), then the arm down: arm_route.move_problem's dip check (made for the cup gripper's offset
        # fingers) refuses the one joint move, this way passes it on the second leg and path_margin on both
        if path_margin(here, via, self.plane) is None or path_margin(via, j, self.plane) is None or \
                not _sees(ZONE, pose, self.plane, _wrist_calib()):
            log("vision/flower.py's look pose does not pass the checks: several straight-down looks instead")
            return []
        return [(pose, j, via)]

    def _near_home(self):
        now = self.robot.joints()
        home = motion.nearest(motion.poses()[skills.home()], now)
        return max(abs(a - b) for a, b in zip(now, home)) <= HOME_NEAR_DEG

    def _failed(self, why):
        """One more miss / drop / "can't tell" in a row; MAX_FAILS of them end the skill."""
        self.fails += 1
        log(f"{why} ({self.fails} in a row)")
        if self.fails >= MAX_FAILS:
            self._home_if_away()                            # the hand is empty here: the next GO starts at home
            raise skills.SkillError(TOO_MANY_FAILS)

    def _prefocus(self, focus):
        """Start the wrist camera's focus change for the next picture now (Robot.prefocus), while the arm moves."""
        pre = getattr(self.robot, "prefocus", None)
        if pre is not None:
            pre(focus)

    def _home_if_away(self):
        now = self.robot.joints()
        if max(abs(a - b) for a, b in zip(now, motion.nearest(motion.poses()[skills.home()], now))) > 1.0:
            self.robot.home()

    # ----- picking -----
    def _fix(self, plan, line):
        """The plan moved onto the stalk line the wrist camera sees (the grasp point dropped onto it, the hand turned
        along it); _Relook when it is too far off or no longer reaches."""
        p, d = line
        q = plan.point[:2]
        foot = p + float((q - p) @ d) * d
        u = plan.u[:2]
        d = d if float(d @ u) >= 0 else -d
        off = float(np.linalg.norm(foot - q))
        turn = math.degrees(math.acos(min(1.0, abs(float(d @ u)))))
        log(f"wrist camera: stalk {off:.1f} mm and {turn:.0f} deg from the plan")
        if off > ALIGN_MAX_MM or turn > ALIGN_MAX_DEG:
            raise _Relook("the stalk is not where it was seen")
        return self._replan(plan, foot, np.array([d[0], d[1], 0.0]))

    def _replan(self, plan, foot, u3):
        """The plan's waypoints for the grasp point moved to `foot` (x, y), the hand along `u3`; _Relook when the
        moved grasp does not reach."""
        here = self.robot.joints()
        last = plan.way[-1]                                  # "raise" (to the offer) or "carry" (a regrasp)
        for up in (ALIGN_MM, *ALIGN_LOWER_MM):               # the align view lower when it is out of reach there
            R, way = _grasp_way(foot, u3, plan.lean, self.plane, plan.clear, align_mm=up)
            way.append((last[0], pose_for([foot[0], foot[1], tips_of(last[1])[2]], R)))
            if not self._reaches(way[0][1], here):
                log(f"the corrected align pose {up:.0f} mm over the stalk is out of reach")
                continue
            rows = skills.ik_chain(way[1:], here)
            if not line_ok(rows):
                break                                        # the grasp itself: no lower align helps
            plan.point[:2], plan.u, plan.way = foot, u3, way
            plan.joints.update({r[0]: r[2] for r in rows})
            return plan
        raise _Relook("the corrected grasp does not reach")

    def _reaches(self, pose, here):
        """A straight move from the arm at `here` can end at `pose`: the offline IK, the limits, no J1 / J4 / J6 flip
        (motion.move_linear's checks), and the controller's own IK where it can be asked."""
        j = kinematics.ik(list(pose), here)
        if j is None:
            return False
        j = motion.nearest(list(j), here)
        try:
            motion.check(j)
        except motion.MotionError:
            return False
        if any(abs(j[i] - here[i]) > motion.MAX_FLIP for i in (0, 3, 5)):
            return False
        ask = getattr(self.robot, "reaches", None)
        return True if ask is None else bool(ask(pose))

    def _centre_on_gap(self, plan, agree_mm=None):
        """At "hover" (HOVER_MM over the stalk, both finger tips and the stalk in one wrist picture, near the same
        depth): the stalk against the finger gap's centre the camera sees, the hand moved across onto it. mm it was
        off, None when the camera sees no gap or no stalk (the grasp as planned); _Relook when it is too far off, or
        (`agree_mm`: this view checks the align view) when the stalk line lies further than that from the grasp point."""
        img = self._table_image()
        self.robot.save_look(img, "gap")
        pose = self.robot.tcp()
        gap = self.eyes.finger_gap(img, pose, float(tips_of(pose)[2])) if hasattr(self.eyes, "finger_gap") else None
        line = _line_of(self.eyes.stalk_wrist(img, pose, self.plane, hint=plan.point[:2])) if gap is not None else None
        if gap is None or line is None:
            log(f"over the stalk the wrist camera does not see {'the finger gap' if gap is None else 'the stalk'}: "
                "the grasp as planned")
            return None
        p, d = line
        if agree_mm is not None:
            v = plan.point[:2] - p
            across = abs(float(d[0] * v[1] - d[1] * v[0]))
            log(f"over the stalk: it lies {across:.1f} mm from the grasp point the align view gave")
            if across > agree_mm:
                raise _Relook("the wrist camera over the stalk does not agree with the align view")
        g = np.asarray(_get(gap, "centre"), float)[:2]
        shift = p + float((g - p) @ d) * d - g
        off = float(np.linalg.norm(shift))
        log(f"over the stalk: it lies {off:.1f} mm from the finger gap's centre (the gap {_get(gap, 'width'):.0f} mm)")
        if off > GAP_FIX_MAX_MM:
            raise _Relook("the stalk is not between the fingers")
        if off >= GAP_FIX_MIN_MM:
            self._replan(plan, plan.point[:2] + shift, plan.u)
            self.robot.move_line(plan.pose("hover"), DESCEND_MM_S)
        return off

    def pick(self, plan):
        """One try at the rose with `plan`; True when it is in the hand at "raise" / "carry". Missed: open where the
        lift ended and back to looking from there (the next try on the same lie deeper)."""
        self._phase("picking")
        start = self.robot.joints()
        if not self.robot.confirm(plan.way, plan.joints["align"]):
            log("the controller does not agree with the plan")
            return False
        m = path_margin(start, plan.joints["align"], self.plane)
        if m is None:
            log("the way to the stalk is not clear")
            return False
        log(f"grasp {plan.along:.0f} mm from the free end at ({plan.point[0]:.0f}, {plan.point[1]:.0f}), "
            f"lean {plan.lean:+.0f} deg, score {plan.score:.1f}")
        if plan.cam_up is not None and plan.offer is not None:
            log(f"at the offer the wrist camera stands {abs(plan.cam_up):.0f} mm "
                + ("above the flange (the yaw with the camera up)" if plan.cam_up > 0 else
                   "below the flange: no grasp with the camera up reaches here (IK, the way or the margins)")
                + f"; J6 {plan.joints['align'][5]:.0f} deg at the align pose, {plan.offer[1][5]:.0f} at the offer")
        area = table_touches() if FIRST_TEST else None
        if area is not None and outside_mm(plan.point, area) > 0:
            log(f"the grasp point lies {outside_mm(plan.point, area):.0f} mm outside the touched table area: "
                f"tips {plan.clear:.1f} mm higher")
        self._prefocus("table")
        self.robot.move_joints(plan.joints["align"])
        reached = self.robot.tcp()                          # the align pose the arm is at: back here on a relook
        if self.deeper:
            self._phase("repicking")
        self.relook_ok = True                               # open over the stalk: a pause looks again on resume
        try:
            if self._pick_once(plan):
                state["picks"] += 1
                return True
        except (_Relook, motion.MotionError) as e:
            self.relook_ok = False
            if isinstance(e, motion.MotionError) and not str(e).startswith("no IK solution"):
                raise
            log(f"{e}: looking again")
            self._back_to_align(plan, reached)
            if isinstance(e, motion.MotionError):           # the controller refused a move (nothing moved)
                self._failed("a straight move of the pick out of reach")
            return False
        finally:
            self.relook_ok = False
        # closed, lifted, the stalk seen still lying at the grasp spot: open right here (LIFT2_MM up, the hand is
        # empty) and look again from here, straight down; the next try on this lie goes deeper
        state["drops"] += 1
        self.robot.open()
        self.robot.say(FELL.pick())
        self._go_deeper()
        self._failed("missed: the stalk still lies on the table")
        return False

    def _back_to_align(self, plan, reached):
        """Straight up to the plan's align pose; when the controller can't reach it, to the one the pick began at."""
        try:
            self.robot.move_line(plan.pose("align"))
        except motion.MotionError as e:
            if not str(e).startswith("no IK solution"):
                raise
            log("the corrected align pose is out of reach: back to the first one")
            self.robot.move_line(reached)

    def _go_deeper(self):
        """A closed grasp did not hold: the next one on the same lie DEEPER_MM lower (floor TIP_FLOOR_MM)."""
        self.deeper = min(self.deeper + DEEPER_MM, TIP_CLEAR_MM - TIP_FLOOR_MM)

    def _grasp_pose(self, plan):
        """The grasp pose self.deeper lower, never below TIP_FLOOR_MM over the taught plane."""
        g = plan.pose("grasp")
        dz = -min(self.deeper, TIP_CLEAR_MM - TIP_FLOOR_MM)
        R = calib.rpy_matrix(*g[3:])
        return pose_for(tips_of(g) + [0.0, 0.0, dz], R)

    def _in_hand(self, where="", again_on_no=False):
        """in_hand() at focus "grip", read again up to IN_HAND_READS times while it can't tell (`again_on_no`: also
        while it says no); None when it never could. Every picture is kept, tagged grip_<where>_<answer>."""
        held = None
        stage = "offer" if where in ("offer", "released") else "lift" if where in ("lift", "") else "high"
        for _ in range(IN_HAND_READS):
            img = self.robot.wrist_image("grip")
            held = self.eyes.in_hand(img, stage)
            self.robot.save_look(img, "_".join(["grip", where, str(held).lower()]).replace("__", "_"))
            if held is True or (held is False and not again_on_no):
                return held
        return held

    def _table_view(self, plan):
        """What the wrist camera sees on the table from here: "lying" (a stalk line within LYING_MM of the grasp spot
        or of the point right under the hand), "bare" (both points in the picture, no stalk there) or None (it can't
        see them). The picture is kept, tagged grip_table_<answer>."""
        img = self._table_image()
        pose = self.robot.tcp()
        t = tips_of(pose)
        spots = [np.array(plan.point[:2], float), t[:2]]
        line = _line_of(self.eyes.stalk_wrist(img, pose, self.plane, hint=plan.point[:2]))
        seen = None
        if line is not None:
            p, d = line
            if min(abs(float(d[0] * (q - p)[1] - d[1] * (q - p)[0])) for q in spots) <= LYING_MM:
                seen = "lying"
        if seen is None:
            try:
                cam = _wrist_calib()
                px = to_pixel([[q[0], q[1], table_z(q[0], q[1], self.plane)] for q in spots], pose, cam)
                w, h = cam[2]
                if not (np.isnan(px).any() or px.min() < 0 or px[:, 0].max() > w or px[:, 1].max() > h) and line is None:
                    seen = "bare"
            except skills.SkillError:
                pass
        self.robot.save_look(img, f"grip_table_{seen or 'unseen'}")
        return seen

    def _held(self, plan, where, offer=False):
        """Is the rose in the closed hand (above LIFT_MM)? in_hand() True: yes. Else the wrist camera's table view
        decides (in_hand() alone never says dropped): the stalk lying at the grasp spot or under the hand: no (False).
        Before the offer anything else counts as held (True). At the offer a positive check is needed: the torso camera
        seeing the red head up there, or the grasp spot and the table under the hand seen bare: True. The hand clearly
        empty (in_hand() no at every read and the torso camera sees no head up there): False (open, look again). Else
        None (can't tell: it might be holding it)."""
        held = self._in_hand(where, again_on_no=offer)
        if held is True:
            return True
        up = None
        if offer:                                           # the torso camera: the red head up where it should be
            R, f = _frame_of(self.robot.tcp())
            _, head, top = plan.held.points(R, f)
            frame, depth = self.robot.torso()
            up = self.eyes.head_up(frame, depth, (np.asarray(head) + np.asarray(top)) / 2)
            log(f"held check at the offer: in hand {held}, the torso camera sees the head up there: {up}")
            if up is True:
                return True
        view = self._table_view(plan)
        log(f"held check at {where}: in hand {held}, the table view: {view or 'does not see the grasp spot'}")
        if view == "lying":
            return False
        if not offer or view == "bare":
            return True
        if held is False and up is False:
            log("the hand is empty: in hand no, and the torso camera sees no head up there")
            return False
        return None

    def _off_across(self, plan):
        """mm the wrist camera's stalk line passes beside the planned grasp point (across the fingers), seen from the
        corrected "align" pose; None when it does not see the stalk."""
        img = self._table_image()
        self.robot.save_look(img, "stalk")
        self._stalk_view = (img, self.robot.tcp())
        line = _line_of(self.eyes.stalk_wrist(img, self.robot.tcp(), self.plane, hint=plan.point[:2]))
        if line is None:
            return None, None
        p, d = line
        v = plan.point[:2] - p
        return abs(float(d[0] * v[1] - d[1] * v[0])), line

    def _align_views(self, plan, line):
        """Corrected onto the stalk `line` seen at "align" and looked at again from there, up to ALIGN_FIXES more
        times; _Relook unless the stalk is then within ALIGN_GATE_MM across the fingers."""
        for k in range(ALIGN_FIXES + 1):
            if line is None:
                raise _Relook("the wrist camera does not see the stalk")
            self._fix(plan, line)
            self.robot.move_line(plan.pose("align"), LINE_MM_S)
            off, line = self._off_across(plan)
            if off is not None:
                log(f"wrist camera from the corrected pose: stalk {off:.1f} mm across the fingers")
            if off is not None and off <= ALIGN_GATE_MM:
                break
        else:
            raise _Relook("the stalk stays more than 3 mm off across the fingers")

    def _pick_once(self, plan):
        """At "align": find the stalk, correct onto it, check again from the corrected pose (the hard gate: the stalk
        within ALIGN_GATE_MM across the fingers, one more correction, else look again), down, close, lift, look
        between the fingers. True when held (then at the last waypoint); False when missed (the hand at "lift")."""
        self.robot.open()                                   # never down onto the stalk with closed fingers
        off, line = self._off_across(plan)
        one = ALIGN_ONE_VIEW and line is not None and off <= ALIGN_GATE_MM and _stalk_turn_deg(plan, line) <= ALIGN_ONE_VIEW_DEG
        if one:
            self._fix(plan, line)
            log("wrist camera: within the gate from the first view, corrected on the way down to hover")
        else:
            self._align_views(plan, line)
        img, pose = self._stalk_view
        s = self.eyes.leaf_near(img, pose, self.plane, plan.point[:2], plan.head_sign * plan.u[:2])
        if s is not None:                                   # leaves this near: grasp nearer the free end
            self.max_along = plan.along + s - LEAF_CLEAR_MM
            raise _Relook(f"a leaf {s:+.0f} mm along the stalk from the grasp spot: grasps up to "
                          f"{self.max_along:.0f} mm from the free end")
        self.robot.move_line(plan.pose("hover"), APPROACH_MM_S)
        if self._centre_on_gap(plan, agree_mm=ALIGN_GATE_MM if one else None) is None and one:
            off, _ = self._off_across(plan)                 # no gap view: the second view is the stalk from here
            log("wrist camera over the stalk: " + ("no stalk" if off is None else f"{off:.1f} mm across the fingers"))
            if off is None or off > ALIGN_GATE_MM:
                raise _Relook("the second view does not find the stalk between the fingers")
        g = self._grasp_pose(plan)
        t = tips_of(g)
        log(f"grasp depth: tips {t[2] - table_z(t[0], t[1], self.plane):.1f} mm over the table "
            f"({self.deeper:.1f} mm deeper than {TIP_CLEAR_MM:.1f})")
        self.robot.move_line(g, DESCEND_MM_S)
        skills._go_on()
        self.robot.close()
        self._prefocus("grip")                            # the in_hand pictures after the lift
        self._wait(GRIP_SETTLE_S)                           # the full grip force before anything lifts
        self.robot.move_line(plan.pose("lift"), DESCEND_MM_S)   # slowly to LIFT_MM
        held = self._in_hand("lift")
        if held is not True:
            held = self._held_higher(plan, held)
        log(f"in hand after the lift: {held}")
        if held is False:
            return False
        if held is None:                                    # never carried on a guess: put it down, look again
            log("the wrist camera can't tell whether it is held: putting it down")
            self.robot.move_line(self._above_grasp(plan), DESCEND_MM_S)
            self.robot.open()
            self.robot.move_line(plan.pose("align"), LINE_MM_S)
            self._failed("can't tell whether it is held")
            raise _Relook("not sure it was held")
        last = plan.way[-1]
        self.robot.move_line(last[1], _hold_mm_s(plan))
        return True

    def _held_higher(self, plan, held):
        """in_hand() said no / not sure at LIFT_MM: on up slowly to LIFT2_MM (a tilted stalk whose other end still
        drags looks empty between the fingers) and decide there (_held: held unless the stalk is seen lying on the
        table at the grasp spot)."""
        log(f"in hand at {LIFT_MM:.0f} mm: {held}: on up to {LIFT2_MM:.0f} mm and looking again")
        R = calib.rpy_matrix(*plan.pose("lift")[3:])
        up = tips_of(plan.pose("grasp")) + [0.0, 0.0, LIFT2_MM]
        self.robot.move_line(pose_for(up, R), DESCEND_MM_S)
        return self._held(plan, f"{LIFT2_MM:.0f}mm")

    def lay_down(self, rg):
        """Carry the held rose to rg.place and let go of it there, then up."""
        self._phase("repicking")
        jc = self.robot.joints()
        if path_margin(jc, rg.joints["above"], self.plane, rg.pick.held, empty_sag=False) is None:
            log("the way to lay it down is not clear from here: putting it back where it was")
            self._put_back(rg.pick, sure=True)
            return
        self.robot.move_joints(rg.joints["above"], **_hold(rg.pick))
        self.robot.move_line(dict(rg.way)["down"], DESCEND_MM_S)
        self.robot.open()
        self._wait(SETTLE_S)
        self.robot.move_line(dict(rg.way)["up"], LINE_MM_S)

    # ----- handing over -----
    def hand_over(self, plan):
        """From "raise": held? (only True goes on), turn the waist to the person with the arm still in, then upright
        into the offer pose, held? again, offer, wait for a thank you (OFFER_TIMEOUT_S: back on the table), let go,
        check it is gone. Returns a rose seen on the table after (it fell: pick again) or None."""
        _drain_heard()
        self._phase("turning")
        pose, jo, yaw = plan.offer
        held = self._held(plan, "raise")
        if held is not True:
            self._not_held(plan, held)
            return None
        if self._head_check(plan, "raise") == "other":     # the ends were swapped: the offer the other way up
            if not self._flip(plan):
                log("no upright offer reaches with the ends swapped: the rose back on the table")
                self._put_back(plan, sure=True)
                self._swapped_back(plan)
                return None
            pose, jo, yaw = plan.offer
        if path_margin(self.robot.joints(), jo, self.plane, plan.held, empty_sag=False) is None:
            log("the way up to the offer is not clear from here: putting the rose back")
            self._put_back(plan, sure=True)
            self.near = plan.point[:2].copy()
            return None
        person = self.eyes.person()
        facing = None                                       # the person's bearing from the base's front
        turned = 0.0                                        # deg the waist turned to them
        if person is not None:
            facing = person[1]
            why = self._waist_why(person[0], plan.held)
            if why:
                log(f"not turning to the person: {why}")
            else:
                w0 = self._body()[0]
                self.robot.turn_to(person[0])               # the waist first, the arm still in; then reach out
                turned = self._body()[0] - w0 if hasattr(self.robot, "read_body") else \
                    (max(-WAIST_MAX_DEG, min(WAIST_MAX_DEG, w0 + person[0])) - w0 if abs(person[0]) >= 5.0 else 0.0)
        if OFFER_TOWARD:
            pose, jo, yaw = self._toward_person(plan, pose, jo, yaw, person, turned)
        self.robot.move_joints(jo, **_hold(plan))           # head up: slow, the wrist turns gradually
        held = self._held(plan, "offer", offer=True)
        if held is not True:                                # never offered on a drop or a guess
            return self._not_held(plan, held, jo)
        if self._head_check(plan, "offer") == "other":     # never offered head-down
            log("the head hangs below the hand: not offered, the rose back on the table")
            self._phase("putting_back")
            self._to_raise(plan, jo, NO_PUT_BACK)
            self._put_back(plan, sure=True)
            self._swapped_back(plan)
            return None
        self.fails = 0
        if facing is None:
            self._phase("no_person")
        else:
            self._phase("offering")
            self.robot.say(OFFER.pick())
        self._offering = (plan, jo)
        if not self._wait_thanks(facing):
            log(f"no thank you within {OFFER_TIMEOUT_S:.0f} s: the rose back on the table")
            self._take_back(plan, jo)
            return None
        return self._release(jo)

    def _toward_person(self, plan, pose, jo, yaw, person, turned):
        """The offer (flange pose, joints, finger yaw) held toward the person the body cameras see (person_offer_tips,
        checked as every offer: one checked joint move from here with the rose), else the planned one from OFFER_TIPS.
        Logged with why."""
        detail = getattr(self.eyes, "last_person", None) if person is not None else None
        tips = person_offer_tips(detail, turned) if detail is not None else []
        if not tips:
            log("offer: the fixed offer point (" + ("nobody seen" if person is None else "the person's place not known")
                + f"): held at ({', '.join(f'{v:.0f}' for v in tips_of(pose))})")
            return pose, jo, yaw
        here = self.robot.joints()
        for k, (tip, why) in enumerate(tips):               # in order: the first that passes, its best finger yaw
            got = _offer(plan.held, here, self.plane, tips=[tip])
            if got is not None:
                break
        else:
            log(f"offer: no offer toward the person passes the checks ({tips[0][1]}): the fixed offer point, held at "
                f"({', '.join(f'{v:.0f}' for v in tips_of(pose))})")
            return pose, jo, yaw
        pose, jo, yaw = got[1]
        t = tips_of(pose)
        log(f"offer: held at ({t[0]:.0f}, {t[1]:.0f}, {t[2]:.0f}), {why}" + ("" if k == 0 else
            f" (point {k + 1} tried: the ones closer to the person did not pass the checks)"))
        plan.offer = (pose, jo, yaw)
        return pose, jo, yaw

    def _head_check(self, plan, where):
        """The torso camera: is the held rose's red head where the plan puts it ("head"), at the other end ("other"),
        or can't it tell (None)? Logged."""
        if not hasattr(self.eyes, "head_side"):
            return None
        R, f = _frame_of(self.robot.tcp())
        free, head, top = plan.held.points(R, f)
        other = free - (top - head) / 2                     # the head's middle were the ends swapped
        frame, depth = self.robot.torso()
        side = self.eyes.head_side(frame, depth, (head + top) / 2, other)
        log(f"head check at {where}: the torso camera sees the head "
            + {"head": "where planned", "other": "at the other end (the ends were swapped)"}.get(side, "at neither end"))
        return side

    def _flip(self, plan):
        """The plan for the held rose with its ends swapped: the offer worked out again from here (the wrist turns
        the other way up on the way). False when no upright offer reaches."""
        held = Held(plan.held.length - plan.along, -plan.held.hf, plan.held.length)
        best = _offer(held, self.robot.joints(), self.plane)
        if best is None:
            return False
        plan.held, plan.along, plan.head_sign, plan.offer = held, held.along, -plan.head_sign, best[1]
        plan.cam_up = camera_up_mm(best[1][0])
        log("the ends were swapped: offering it the other way up")
        return True

    def _swapped_back(self, plan):
        """Put back after the torso camera saw the ends swapped: the next estimate of this rose is turned round
        unless its head is seen."""
        self.near = plan.point[:2].copy()
        R, f = _frame_of(plan.pose("grasp"))
        free, head, top = plan.held.points(R, f)
        self.head_hint = free[:2].copy()                    # the head really lies at the planned free end

    def _not_held(self, plan, held, jo=None):
        """_held() said False (the stalk seen lying on the table, or the hand clearly empty: open right here, look
        again) or None (can't tell) at "raise" or, with `jo`, at the offer. At the offer: the arm in to "raise" (still
        closed), the waist to the front and the torso camera's look at the table: a whole rose lying there means the
        hand is empty, so it opens there, high over the table, and that rose is returned to be planned straight away
        (no trip down to the old grasp spot). Only when the rose is not seen lying (it might still be holding it) is it
        put back down at the grasp spot. Returns the rose seen lying, or None."""
        if held is False:
            state["drops"] += 1
            log("dropped on the way up: open right here and look again")
            self.robot.open()                               # never down again with closed fingers
            self.robot.say(FELL.pick())
            self._go_deeper()
            if jo is None:                                  # over the grasp spot: look again from here
                self.near = plan.point[:2].copy()
                self._failed("dropped")
                return None
            self._back_home(jo)
            self._failed("dropped")
            return self._lying_rose("the hand is empty")
        if jo is not None:
            self._to_raise(plan, jo, NO_SURE)               # closed, slowly: it might still be holding it
            r = self._lying_rose("can't tell whether it is held")
            if r is not None:
                state["drops"] += 1
                log("the rose lies on the table, so the hand is empty: open here, high over the table, and plan "
                    "the rose where it lies now")
                self.robot.open()
                self.robot.say(FELL.pick())
                self._go_deeper()
                self._failed("dropped")
                return r
        log("the wrist camera can't tell whether it is held: putting it back on the table")
        self._phase("putting_back")
        self._put_back(plan)
        self.near = plan.point[:2].copy()
        self._failed("can't tell whether it is held")
        return None

    def _lying_rose(self, why):
        """The torso camera's rose when it lies whole on the table (both ends within LYING_Z_MM of the table, at
        least LYING_LENGTH of ROSE_MM long, in the table area), else None; logged with `why`."""
        frame, depth = self.robot.torso()
        if depth is None:
            log(f"{why}: no torso depth, the table not checked")
            return None
        r = self._on_table(as_rose(self.eyes.rose_torso(frame, depth, self.plane)), "torso")
        if r is not None:
            off = max(abs(float(p[2]) - table_z(p[0], p[1], self.plane)) for p in (r.free, r.head))
            if off > LYING_Z_MM or float(np.linalg.norm((r.head - r.free)[:2])) < LYING_LENGTH * ROSE_MM:
                r = None
        if r is None:
            log(f"{why}: the torso camera sees no rose lying on the table")
            return None
        log(f"{why}: the torso camera sees the rose lying on the table, free end ({r.free[0]:.0f}, {r.free[1]:.0f}), "
            f"head end ({r.head[0]:.0f}, {r.head[1]:.0f})")
        self.seen_from = "the torso camera"
        return r

    def _waist_why(self, bearing, held=None, plane=True):
        """None when the waist may turn as Robot.turn_to(bearing) would (WAIST_MAX_DEG at most) with the arm where it
        is (waist_turn_check), else why not."""
        cur = self._body()[0]
        want = max(-WAIST_MAX_DEG, min(WAIST_MAX_DEG, cur + bearing)) if abs(bearing) >= 5.0 else cur
        return waist_turn_check(self.robot.joints(), cur, want, self.plane if plane else None, held,
                                face=cur + bearing)

    def _body(self):
        """The body (waist, head yaw, head pitch, lift) read now when the robot can (body_state), else as last read."""
        read = getattr(self.robot, "read_body", None)
        return read() if read else list(body_state)

    def _front(self, held=None, plane=None):
        """Waist and head to the front (Robot.front) after waist_turn_check passed; SkillError(NO_FRONT) if not."""
        why = waist_turn_check(self.robot.joints(), self._body()[0], 0.0, plane, held, face=0.0)
        if why:
            log(f"not turning back to the front: {why}")
            raise skills.SkillError(NO_FRONT)
        self.robot.front()

    def _to_raise(self, plan, jo, reason):
        """From the offer back to "raise" over the table (a checked joint move), the waist to the front."""
        if path_margin(self.robot.joints(), plan.joints["raise"], self.plane, plan.held, empty_sag=False) is None:
            raise skills.SkillError(reason)
        self.robot.move_joints(plan.joints["raise"], **_hold(plan))
        self._front(plan.held, self.plane)

    def _take_back(self, plan, jo):
        """Nobody took it: the rose back on the table where it was picked, looking again from over it."""
        self._phase("putting_back")
        self.robot.say(PUT_BACK.pick())                     # as the motion starts; say() does not wait for the voice
        self._to_raise(plan, jo, NO_PUT_BACK)
        self._put_back(plan)
        self.near = plan.point[:2].copy()

    def _follow_turn(self, bearing):
        """Turn to a person who moved while the rose is held out: the arm back to "raise" first, the waist turns, out
        to the offer again (each joint move checked)."""
        plan, jo = self._offering
        held = plan.held
        if path_margin(self.robot.joints(), plan.joints["raise"], self.plane, held, empty_sag=False) is None:
            log("the arm can't come in from here: not turning")
            return
        self.robot.move_joints(plan.joints["raise"], **_hold(plan))
        why = self._waist_why(bearing, held)
        if why:
            log(f"not turning to the person: {why}")
        else:
            self.robot.turn_to(bearing)
        self.robot.move_joints(jo, **_hold(plan))

    def _wait_thanks(self, facing):
        """Hold it out until a thank you (True) or OFFER_TIMEOUT_S (False); follow the person; STOP ends it (raises)."""
        reminded = checked = began = time.time()
        offered = facing is not None                        # the OFFER line was said (hand_over): once per offer
        if facing is not None:
            self._phase("waiting_thanks")
        while True:
            skills._go_on()
            held = self._hold()                             # paused: the timeout and the reminder stand still
            began, reminded, checked = began + held, reminded + held, checked + held
            cmd = _take_command("release", "put_back")
            if cmd:
                log(f"voice command while offering: {cmd}")
                return cmd == "release"
            if time.time() - began >= OFFER_TIMEOUT_S:
                return False
            text = self.robot.hear(HEAR_S)
            skills._go_on()
            if text == RELEASE_MARK:
                continue                                    # a voice command: taken at the top
            if text:
                log(f"heard while offering: {text!r}")
                lang = heard_lang(text, getattr(self.robot, "lang", "ko"))
                if lang != getattr(self.robot, "lang", "ko"):
                    log(f"speaking {'English' if lang == 'en' else 'Korean'} now")
                    self.robot.lang = lang
                if is_thanks(text):
                    return True
            now = time.time()
            if now - checked >= PERSON_EVERY_S:
                checked = now
                person = self.eyes.person()
                if person is None:
                    if facing is None:
                        self._phase("no_person")
                elif facing is None or abs(person[1] - facing) > FOLLOW_DEG:
                    facing = person[1]
                    if not FIRST_TEST:                      # FIRST_TEST: no turns while the arm is out
                        self._follow_turn(person[0])
                    self._phase("offering")
                    if not offered:                         # the first person to face: the offer itself
                        self.robot.say(OFFER.pick())
                        offered, reminded = True, now
                    elif now - reminded >= REMIND_S:        # a follow turn: one short reminder at most, per REMIND_S
                        self.robot.say(REMIND.pick())       # (15:42-15:43: three offer lines in 27 s)
                        reminded = now
                    self._phase("waiting_thanks")
            if facing is not None and now - reminded > REMIND_S:
                self.robot.say(REMIND.pick())
                reminded = now

    def _release(self, jo):
        self._phase("releasing")
        _drain_heard()
        self.robot.open()
        self._wait(SETTLE_S)
        if self._in_hand("released"):
            log("still between the fingers: opening again")
            self.robot.open()
            self._wait(SETTLE_S)
        self.robot.say(WELCOME.pick())
        state["given"] += 1                                 # let go into the person's hand: given, even when STOP
        self.deeper, self.lie, self.max_along = 0.0, None, None   # comes during the look below
        log(f"given ({state['given']})")
        self._back_home(jo)
        self._phase("looking")
        self.wrist_looked = -1e9                            # did it fall near Lumi? the wrist camera looks too
        self.ask_first = True                               # a rose seen from now on: the guest put it down
        return self.look()

    def _back_home(self, j_from):
        """From the offer back home: the arm in first (a checked joint move, else arm_route's way), away from the
        person in front of the hand, then the waist and head to the front."""
        home = motion.nearest(motion.poses()[skills.home()], self.robot.joints())
        if path_margin(self.robot.joints(), home, self.plane, empty_sag=False) is None:
            self.robot.home()
        else:
            self.robot.move_joints(home)
        self._front()

    def _above_grasp(self, plan):
        """The grasp pose UNSURE_DROP_MM higher."""
        R = calib.rpy_matrix(*plan.pose("grasp")[3:])
        return pose_for(tips_of(plan.pose("grasp")) + [0.0, 0.0, UNSURE_DROP_MM], R)

    def _put_back(self, plan, sure=False):
        """The rose back down where it was picked, open, up. `sure` (in_hand() said True just before): down to the
        grasp height; else only to UNSURE_DROP_MM above it (it drops the last few mm)."""
        self.robot.move_line(plan.pose("lift"), _hold_mm_s(plan))
        self.robot.move_line(plan.pose("grasp") if sure else self._above_grasp(plan), DESCEND_MM_S)
        self.robot.open()
        self.robot.move_line(plan.pose("align"), LINE_MM_S)

    # ----- method "rl" -----
    def _rl_plan(self, rose, start):
        """The learned policy (rl/flower/runner.py) chooses the grasp: rolled out in the arm's kinematic model from here
        until it shuts the gripper, its grasp pose says where along the stalk, which way round and how leaned. That
        grasp is then planned and checked like any other (the stalk line, the table, the head, the offer), so the
        policy's free-space steps are not driven. None when its grasp does not pass; SkillError when it found none."""
        obs = {"rose_free": rose.free.tolist(), "rose_head": rose.head.tolist(), "joints": [float(v) for v in start],
               "table": [self.plane[0].tolist(), self.plane[1].tolist()]}
        target = self.policy.act(obs)
        pose = target if isinstance(target, (list, tuple, np.ndarray)) else _get(target, "pose", "grasp", "flange")
        if pose is None or len(pose) != 6:
            log(f"rl: no grasp ({_get(target, 'reason') or 'no pose'})")
            raise skills.SkillError(NO_RL_GRASP)
        R = calib.rpy_matrix(*pose[3:])
        t = tips_of(pose)
        along = float((t[:2] - rose.free[:2]) @ rose.direction[:2])
        along = min(max(along, GRIP_MM[0]), min(GRIP_MM[1], rose.length - 20.0))
        d = rose.direction
        u = d if float((R @ S_F) @ d) >= 0 else -d                  # its wrist direction, the hand along the stalk
        tilt = math.degrees(math.acos(min(1.0, max(-1.0, -float((R @ Z_F)[2])))))
        log(f"learned grasp {along:.0f} mm from the free end, fingers {tilt:.0f} deg from vertical")
        clear = 0.0
        if FIRST_TEST:
            area = table_touches()
            out, clear = area_clear(rose.at(along), area) if area is not None else (None, None)
            if out is None:
                log(f"the learned grasp lies more than {AREA_REACH_MM:.0f} mm outside the touched table area")
                return None
        leans = first_test_leans() if FIRST_TEST else LEANS
        for lean in sorted({l for x in leans for l in (x, -x)}, key=lambda l: abs(abs(l) - tilt)):
            p = _candidate(rose, along, u, lean, self.plane, start, clear=clear)
            if p is not None:
                return p
        log("the learned grasp does not pass the checks")
        return None


def run(method="planned", lang="en", listen=None):
    """The API's entry: FlowerSkill(method).run()."""
    return FlowerSkill(method, lang, listen=listen).run()


# ---------- teaching the table (owner at the robot, free drive) ----------
def teach_table(n=TABLE_TOUCHES):
    """The closed tips on the bare table at `n` places (3 or more) spread out near its edges, as far as the arm reaches
    (fingers near vertical), Enter at each: the least-squares plane through the tip points, refused when one lies
    more than TABLE_FIT_MM off it; FIRST_TEST's grasp area is their convex hull."""
    if n < 3:
        sys.exit("at least 3 touches")
    pts = []
    for k in range(n):
        input(f"touch {k + 1} of {n}: the closed finger tips on the table near its edge, as far out as the arm reaches "
              "(fingers near straight down), then Enter ")
        pose = motion.tcp()
        p = tips_of(pose)
        lean = math.degrees(math.acos(min(1.0, -(calib.rpy_matrix(*pose[3:]) @ Z_F)[2])))
        print(f"  tips at ({p[0]:.1f}, {p[1]:.1f}, {p[2]:.1f}) mm, fingers {lean:.0f} deg from vertical")
        pts.append(p)
    try:
        point, normal = plane_from(pts)
    except ValueError as e:
        sys.exit(f"{e}: touch again, spread out")
    tilt = math.degrees(math.acos(normal[2]))
    if tilt > 5.0:
        sys.exit(f"the touches give a table leaning {tilt:.1f} deg: touch again")
    off = [float((np.asarray(p) - point) @ normal) for p in pts]
    print("each touch off the fitted plane (mm):", ", ".join(f"{v:+.1f}" for v in off))
    if max(abs(v) for v in off) > TABLE_FIT_MM:
        sys.exit(f"touch {int(np.argmax(np.abs(off))) + 1} lies {max(abs(v) for v in off):.1f} mm off the plane of the "
                 f"others (more than {TABLE_FIT_MM:.0f}): touch again")
    TABLE_FILE.write_text(json.dumps({"point": [round(float(v), 2) for v in point],
                                      "normal": [round(float(v), 5) for v in normal],
                                      "touches": [[round(float(v), 2) for v in p] for p in pts],
                                      "time": time.strftime("%Y-%m-%d %H:%M")}, indent=1))
    print(f"saved {_shown(TABLE_FILE)}: table {tilt:.1f} deg from level, "
          f"z {table_z(125, 350, (point, normal)):.1f} mm at the zone centre")


def hover_check(wait_s=5.0, lean=0.0):
    """The morning check, nothing closes: look, plan, over the stalk, the wrist camera's line, slowly down until the
    tips are DRY_MM above the stalk, hold `wait_s` (are the fingers across the stalk, either side of it?), back up and
    home. `lean` (deg, one of LEANS): only a grasp leaned this much (either side) is planned, and the owner's yes is
    kept for that lean (LEAN_HOVER_FILE; the skill uses it only with LEAN_OK). Ctrl+C stops the arm."""
    lean = abs(float(lean))
    if lean not in LEANS:
        sys.exit(f"lean {lean:g} is not one of {', '.join(f'{v:g}' for v in LEANS)}")
    skills._cancel.clear()
    skill = FlowerSkill("planned")
    skill._ready(hover=True)
    robot = skill.robot
    try:
        robot.begin()
        robot.open()
        robot.home()
        robot.front()
        rose = skill.look()
        if rose is None:
            sys.exit("no rose seen")
        plan = choose_grasp(rose, skill.plane, robot.joints(), leans=(lean,))
        if not isinstance(plan, GraspPlan):
            sys.exit(f"no direct pick leaned {lean:g} deg for the rose as it lies: put it elsewhere in the near zone")
        print(f"grasp {plan.along:.0f} mm from the free end at ({plan.point[0]:.0f}, {plan.point[1]:.0f}), "
              f"lean {plan.lean:.0f}, score {plan.score:.1f}")
        if path_margin(robot.joints(), plan.joints["align"], skill.plane) is None:
            sys.exit("the way to the stalk is not clear")
        robot.move_joints(plan.joints["align"])
        line = _line_of(skill.eyes.stalk_wrist(robot.wrist_image("table"), robot.tcp(), skill.plane,
                                               hint=plan.point[:2]))
        if line is None:
            sys.exit("the wrist camera does not see the stalk")
        skill._fix(plan, line)
        robot.move_line(plan.pose("align"), LINE_MM_S)
        off, _ = skill._off_across(plan)
        print(f"from the corrected pose the stalk is {off} mm across the fingers (gate {ALIGN_GATE_MM:.0f} mm)")
        if off is None or off > ALIGN_GATE_MM:
            robot.home()
            sys.exit("the wrist camera does not agree with itself: no lower than this")
        robot.move_line(plan.pose("hover"), APPROACH_MM_S)
        try:
            gap_off = skill._centre_on_gap(plan)
        except _Relook as e:
            robot.move_line(plan.pose("align"), LINE_MM_S)
            robot.home()
            sys.exit(f"{e}: no lower than this")
        print(f"over the stalk it lay {gap_off} mm from the finger gap's centre (moved onto it from {GAP_FIX_MIN_MM} mm)")
        R = calib.rpy_matrix(*plan.pose("grasp")[3:])
        dry = pose_for(tips_of(plan.pose("grasp")) + [0.0, 0.0, DRY_MM], R)
        robot.move_line(dry, DESCEND_MM_S)
        print(f"the tips are {DRY_MM:.0f} mm over the stalk: they must stand either side of it, across it")
        time.sleep(wait_s)
        yes = input("do the two fingers stand either side of the stalk, across it? [y/N] ").strip().lower() == "y"
        robot.move_line(plan.pose("align"), LINE_MM_S)
        robot.home()
        _keep_hover(lean, yes, off)
    except KeyboardInterrupt:
        motion.stop()
        print("stopped")


def _keep_hover(lean, yes, off):
    """The owner's answer to a hover check: lean 0 in HOVER_FILE, a leaned one under its lean in LEAN_HOVER_FILE."""
    entry = {**hover_key(), "off_mm": round(float(off), 2), "time": time.strftime("%Y-%m-%d %H:%M")}
    if not lean:
        if yes:
            HOVER_FILE.write_text(json.dumps(entry, indent=1))
            print(f"saved {_shown(HOVER_FILE)}: the skill may run (FIRST_TEST)")
        else:
            HOVER_FILE.unlink(missing_ok=True)
            print("not recorded: the jaw axis (STALK_AXIS_DEG) or the stalk line needs a look first")
        return
    try:
        kept = json.loads(LEAN_HOVER_FILE.read_text())
    except (OSError, ValueError):
        kept = {}
    kept.pop(_lean_name(lean), None)
    if yes:
        kept[_lean_name(lean)] = entry
    LEAN_HOVER_FILE.write_text(json.dumps(kept, indent=1))
    print(f"saved {_shown(LEAN_HOVER_FILE)}: {lean:g} deg leaned grasps "
          + ("may be used once LEAN_OK is True" if yes else "not recorded"))


def _shown(path):
    """A path as printed: from the repository root when it lies in it."""
    try:
        return str(Path(path).relative_to(ROOT))
    except ValueError:
        return str(path)


def calib_check(out="/tmp/flower_calib_check.jpg"):
    """Tip length and wrist camera check, nothing moves by itself (free drive): the closed tips on a pen mark (Enter),
    the arm lifted straight up about 150 mm (Enter): the wrist picture is saved with a green cross where the camera
    thinks the touched point is; type the mark's pixel (u v) and it prints how far pixel_to_table puts it from the
    touch. More than 3 mm: no picks."""
    import cv2
    from vision import wrist_cam
    plane = table_plane()
    if plane is None:
        sys.exit(NO_TABLE)
    robot = Robot()
    input("closed tips on the mark, Enter ")
    touch = tips_of(robot.tcp())
    print(f"tips at ({touch[0]:.1f}, {touch[1]:.1f}, {touch[2]:.1f}); table there {table_z(touch[0], touch[1], plane):.1f}")
    input("lift straight up about 150 mm, Enter ")
    pose = robot.tcp()
    img = robot.wrist_image("table")
    guess = wrist_cam.table_to_pixel([touch], pose)[0]
    if np.all(np.isfinite(guess)):
        u, v = (int(round(c)) for c in guess)
        cv2.drawMarker(img, (u, v), (0, 255, 0), cv2.MARKER_CROSS, 30, 2)
    cv2.imwrite(out, img)
    print(f"saved {out}; the green cross is where the camera thinks the touch is ({guess.round(1)})")
    uv = input("the mark's pixel u v (Enter to skip): ").split()
    if len(uv) == 2:
        p = wrist_cam.pixel_to_table(np.array([[float(uv[0]), float(uv[1])]]), pose, plane)[0]
        err = float(np.linalg.norm(p[:2] - touch[:2]))
        print(f"the camera puts the mark at ({p[0]:.1f}, {p[1]:.1f}): {err:.1f} mm from the touch"
              + ("  OK" if err <= ALIGN_GATE_MM else "  TOO FAR: no picks until the wrist calibration is redone"))


def go_home():
    """`home`: the empty arm home from wherever the skill left it, slowly: arm_route's way, else home_way's checked joint
    moves (from the wrist look: the arm in first, the wrist last). Ctrl+C stops the arm."""
    skills._cancel.clear()
    robot = Robot()
    print("from", [round(v, 1) for v in robot.joints()])
    try:
        robot.home()
    except KeyboardInterrupt:
        motion.stop()
        sys.exit("stopped")
    print("home:", [round(v, 1) for v in robot.joints()])


def dry_run():
    """Look with the torso camera (nothing moves), plan, print."""
    plane = table_plane()
    start = skills._joints()
    looks = look_poses(plane, motion.poses()[skills.home()])
    print("wrist looks:", [[round(v) for v in p[:3]] for p, _ in looks] or "none")
    eyes, robot = Eyes(), Robot()
    rose = as_rose(eyes.rose_torso(*robot.torso(), plane))
    if rose is None:
        print("no rose seen by the torso camera")
        return
    print(f"rose: free end {np.round(rose.free, 0)}, head end {np.round(rose.head, 0)}, stalk {rose.length:.0f} mm")
    plan = choose_grasp(rose, plane, start)
    if plan is None:
        print("no pick reaches it: ask for it nearer")
    elif isinstance(plan, Regrasp):
        print(f"regrasp: lay it down at {np.round(plan.place, 0)} along {np.round(plan.u, 2)}, score {plan.score:.1f}")
        for name, pose in plan.pick.way + plan.way:
            print(f"  {name:7s} flange ({pose[0]:.0f}, {pose[1]:.0f}, {pose[2]:.0f})")
    else:
        print(f"grasp {plan.along:.0f} mm from the free end, lean {plan.lean:.0f}, score {plan.score:.1f}")
        for name, pose in plan.way:
            print(f"  {name:7s} flange ({pose[0]:.0f}, {pose[1]:.0f}, {pose[2]:.0f}) joints "
                  f"{[round(v) for v in plan.joints[name]]}")
        print(f"  offer   flange {[round(v) for v in plan.offer[0][:3]]}, fingers to {plan.offer[2]:.0f} deg")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    if cmd == "table":
        teach_table(int(sys.argv[2]) if len(sys.argv) > 2 else TABLE_TOUCHES)
    elif cmd == "plan":
        dry_run()
    elif cmd == "hover":
        hover_check(lean=float(sys.argv[2]) if len(sys.argv) > 2 else 0.0)
    elif cmd == "calib":
        calib_check()
    elif cmd == "home":
        go_home()
    elif cmd == "run":
        try:
            print(run("rl" if "rl" in sys.argv[2:] else "planned"))
        except KeyboardInterrupt:
            skills.cancel()
    else:
        sys.exit(__doc__)

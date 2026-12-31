"""Wave back at people who wave at Lumi: the dashboard switch "Wave greeting", with or without Greeter / Patrol. It
runs in the process that owns the robot: the API's (api/server.py) while the assistant is off, the assistant's
(assistant/lumi.py) while it runs. There it waits while a drive, task, skill or conversation has the robot; a drive
or turn brings a raised hand down first (lower()).

Someone waving GREET_MIN_M .. GREET_M from either camera (vision/waving.py; the head camera may look elsewhere): the head turns to them and the arm goes up at
once (manipulation/wave.py checks and plans the way, look -> wave_out -> wave_start, at the route speed), Lumi says a
greeting (tasks/wave_lines.py; it introduces itself once to a person, until they leave the cameras' view: vision/reid.py
face, else clothes), swings once even when they stopped meanwhile, then turns the waist to face them (fetch._waist_to,
its sweep checked; the head stays on them). It swings back to back while they wave (one swing always queued behind
the running one, no stop between), stops when they stop and keeps the hand up; waving again swings again. A long wave gets a joke now and then. Nobody waving for HOLD_S: the waist
back to its rest (the front unless start() says otherwise), the hand stays up (held, the idle swings now and then); only the switch turned off,
a drive or an order for the arm brings it down.

Any stop or failure of the arm (STOP, a person too close while the arm goes up, a refused move) stops the greeting's
arm, waist and swings: they never move again by itself after a stop, until Wave and Welcome are both switched off
(and on again). Only a STOP (the app's button, an order) keeps the arm still until then. Every other stop clears by
itself (owner, 2026-12-17 for a person too close; 2026-12-18 for the rest): a person too close, the controller's own
safety stop (someone touched the arm: it turns its servos off, "arm is not powered / enabled"), a move that stopped
short or timed out. Once nobody has been within IDLE_CLEAR_M for ARM_STOP_CLEAR_S the arm waves again; servos the
controller turned off are switched back on (enable only, never power: power off is a person's choice), at most
AUTO_ENABLE_MAX times in AUTO_ENABLE_WINDOW_S, after that the switches are needed. The door's words go on meanwhile
(owner review, 2026-12-11: the voice greeting re-arms by itself).
"""
import datetime
import itertools
import json
import math
import os
import pathlib
import random
import threading
import time

import cv2
import numpy as np

from manipulation import arm_route, wave
from robot import head, motion
from tasks import door_lines, morning, wave_lines
from robot import arm
from vision import camview, pose, reid, waving

CAMERAS = ("head", "torso")   # both watched: the head may look away while the person is in the torso camera's view
GREET_MIN_M, GREET_M = 1.0, 5.0   # m; people waving nearer or further away are not answered (owner)
PASSER_MIN_M, PASSER_M = 0.8, 6.0   # m; a drive with Wave on stops for people passing this near (passer_wave), each
                             # person once, and only when nobody is within IDLE_CLEAR_M (owner, 2026-11-16)
SHOULDER_M = 0.36            # m between the shoulder keypoints: a waver's distance from their width in the image when
                             # depth has none there (far, or a colour-only camera); estimate (recordings 0.32-0.40)
CUT_PX = 3                   # px from the frame's side within which a person's box is cut by it
DEPTH_JUMP_M = 0.5           # m further than the nearest of their box that a person's depth is the room behind them
NEAR_PCT = 10                # % of the box's depth that is nearest: the person (_near_depth; replays 2026-12-14)
PERSON_H_M = 1.65            # m a person's box is tall, for their distance without shoulders or depth (estimate)
HOLD_S = 15.0                # s the waist stays on the last one who waved, then back to its rest, the hand kept up and
                             # the idle swings at once (owner: every 15 s on the charger, also among many people). Off
                             # the charger only now: there HOME_HOLD_S
HOME_HOLD_S = 2.0            # s after the last wave (its owed swings done) that the waist and the head go back to the
                             # door rest (owner, 2026-12-17: straight back after every greeting; estimate)
GONE_S = 10.0                # s a greeted person may be out of both cameras' view and still be known (no new intro)
ROOM_GONE_S = 1800.0         # s someone greeted in the room (or waved at, welcomed at the door) may be out of view and
                             # still not be greeted again (owner, 2026-12-11: 30 min, was GONE_S)
SWING_POLL_S = 0.2           # s between looks at the controller's queue while swinging
SWING_S = 1.5                # s one swing takes (measured 1.5-1.6 at "swing"); with the queue reading, at most one swing
SWING_LEAD_S = 0.5           # is queued ahead: the next is sent only when the ones sent end within this
FRESH_S = 0.5                # s a waving person seen counts as waving now
NEW_WAVE_S = 3.0             # s without any waving after which a wave is a new episode: greeted anew ("안녕하세요...")
                             # and swung at again (owner, 2026-12-17: per wave episode)
WAVE_GAP_S = 1.0             # s a wave may go unseen and the swings go on without a break (the detector misses a
                             # frame now and then); longer: they stopped, the swings stop
GENTLE_AFTER_S = 8.0         # s of waving before the first gentle word (wave_lines.gentle_line) ...
GENTLE_EVERY_S = 8.0         # ... and between them (owner, 2026-12-17: one per 6-10 s of waving, never nonstop) ...
GENTLE_QUIET_S = 3.0         # ... and at least this long after Lumi's last line ended
WAIST_MIN_DEG = 10.0         # deg; a person nearer the front than this: only the head turns
WAIST_MAX_DEG = 30.0         # deg from the front the waist turns to a waving person at most, the head covers the rest
                             # (owner: it faces the front, a little toward them is fine); estimate. Off the charger
                             # only: resting toward the door it turns from that rest to WAIST_LEFT_DEG (_waist_span)
WAIST_LEFT_DEG = 30.0        # deg from the front the waist turns left to people at most when it rests toward the door,
WAIST_RIGHT_DEG = -45.0      # ... and right (owner, 2026-12-28: past the rest too, then straight back to it). At the
                             # charger's new place the lidar shows the arm's sweep clear from -50 to +45, not at -60; the
                             # head covers the rest; every turn still checked by fetch._waist_to
WAIST_FOLLOW_DEG = 20.0      # deg the waving person may move off the waist's front before it turns to them again ...
FOLLOW_EVERY_S = 3.0         # ... at most this often (between swings)
WAIST_PARTS = (1.0, 0.75, 0.5, 0.25)   # a blocked waist turn is tried again this much of the way (beside a wall)
HEAD_MIN_DEG = 8.0           # deg the person may move off the head's direction before the head follows
HOME_CHECK_S = 1.0           # s between two looks at an arm left away from wave_start with Wave on
RETURN_AFTER_S = 15.0        # s the arm stands still (no jog, no pose) before it goes back to wave_start
RETRY_HOME_S = 60.0          # s before a refused way back is tried again
STILL_DEG = 0.5              # deg; any joint moving more than this between two looks is not standing still
DOWN_SPEED = "normal"        # motion.JOINT_SPEED of the way down (owner: 2x the first "slow")
SWING_SPEED = "swing"        # motion.JOINT_SPEED of the swings, 60 deg/s at 4x the usual acceleration (owner: faster;
                             # wave.SWING_SPEED of an asked wave is "quick")
FREE_EVERY_S = 1.0           # s between checks that nothing else runs (it asks the AGV)
REFUSED_S = 30.0             # s before trying again after the arm was refused (off, busy, holding something) and
                             # between tries to bring a blocked waist back to the front
HEAD_TIMEOUT_S = 5.0         # s a head move may take; the body API now and then never answers a moveto, and the call
                             # holds the body lock all that time (the waist turn waited 30 s behind it)
IDLE_WAVE_EVERY_S = 15.0     # s between two waves while nothing is asked of Lumi on the charger (owner: now and then for
                             # the passers-by; estimate), from the end of the last one (or anyone's last wave)
IDLE_SWINGS = 3              # swings of such a wave (also keep alive and a wave at someone new)
KEEP_QUIET_S = 30.0          # s without a wave before keep alive (owner, 2026-11-16): on the way Lumi stops and waves;
                             # at home (Welcome) it waves every IDLE_WAVE_EVERY_S until someone comes or waves
KEEP_ALIVE = False           # keep alive on or off, on the way and at home (owner, 2026-12-09: off for now, Lumi
                             # waves only at people it sees)
DOOR = ((0.45, 2.26), (2.31, 2.39))  # m (right, ahead) from the base on its charger: the two ends of the glass door
                             # as the head camera's depth has them (its frame, 2026-12-29), the way _floor places people;
                             # the owner's line "door" on the map new_office has the same ends 0.3 m further.
                             # The frame starts at 0.11: the first end is 0.34 m inside it, as DOOR_SIDE_M reaches past the
                             # ends and someone walking along the shelf there "left through the door" (live). Measure
                             # again when the charger moves, with DOOR_REST_DEG
                             # None: no door, nobody is greeted by voice and people behind the glass are waved at like
                             # the others
DOOR_AIM = (0.97, 1.75)      # m (right, ahead) the head aims at on the charger (door_head, door_bearing): 2 m along
                             # DOOR_REST_DEG, so that the head is straight on the body (yaw 0) with the waist at its rest
                             # (owner, 2026-12-28). None: DOOR's middle
DOOR_REST_DEG = -29.0        # deg from the front (+ left, fetch._waist_turn) the waist rests at on the charger, toward
                             # the door: the owner turned it there (the charger's new place, 2026-12-28; before -47,
                             # old office -60.8). To people there it turns between
                             # WAIST_RIGHT_DEG and WAIST_LEFT_DEG, then back to it. Every drive turns it back to the front first
DOOR_PITCH_DEG = -5.0        # deg the head's pitch at the door rest (owner, 2026-12-21: its lowest); None: at the face
                             # of someone in the door (FACE_H_M)
DOOR_OUT_M = 0.6             # m inside the door line at most where someone coming in is first seen (the doorway;
                             # estimate), and where they were at most DOOR_ENTER_S before they are in (2026-12-17: 0.6,
                             # was 0.5: the old clips' 20th arrival found, no false one more)
DOOR_IN_M = 0.9              # m inside the door line they reach: they came in (estimate; depth of a person +-0.2 m)
DOOR_SIDE_M = 0.3            # m past either end of the door that still counts as the door (estimate)
DOOR_KEEP_S = 60.0           # s the door's events are kept
DOOR_ENTER_S = 10.0          # s at most from the doorway to DOOR_IN_M (someone who stays in the doorway is not in yet);
                             # owner, 2026-12-17: seen on the door line, then nearer, is coming in, also slowly (was 4 s;
                             # the old clips score the same)
DOOR_TRACK_M = 0.9           # m a person moves at most between two looks of one camera (the same person; estimate)
DOOR_TRACK_S = 1.5           # s a person may be missed by a camera and still be the same one (estimate)
DOOR_WALK_MPS = 2.5          # m/s a fast walker moves at most: their track's gate grows with the time between looks
DOOR_GATE_MAX_M = 2.0        # m a track's gate grows to at most (a camera that missed them for a second)
DOOR_REBORN_M = 1.2          # m from where a camera lost someone that a new person there is them again, ...
DOOR_REBORN_S = 3.0          # ... within this (the door's frosted band or frame hid them; a re-found person inside
                             # near the door is not someone coming in; someone lost behind the glass who shows up
                             # inside is)
DOOR_OUTSIDE_M = 0.4         # m behind the door line ...
DOOR_OUTSIDE_LOOKS = 2       # ... in this many looks in a row: outside (one depth off by 0.3 m is not; replays)
DOOR_GLASS_M = 1.5           # m the glass front runs on past the door's second end (the lidar, 2026-12-11): who is
                             # seen behind it is outside too
DOOR_FUSE_S = 3.5            # s and ...
DOOR_FUSE_M = 1.0            # ... m (or DOOR_FUSE_DEG) between the two cameras' arrivals (leaves) of the same person:
DOOR_FUSE_DEG = 35.0         # counted once (the two depths of one person differ by metres now and then: replays)
DOOR_SPLIT_S = 2.5           # s and ...
DOOR_SPLIT_DEG = 5.0         # ... deg between two events of one kind in the same direction from Lumi, either camera,
                             # their distances further apart than DOOR_FUSE_M: one person whose depth jumped (two
                             # tracks of them), counted once (replays, 2026-12-11); people in single file are close
                             # in distance and count apart
DOOR_ALONE_S = 3.0           # s after one camera's arrival (leave) that another of its tracks, never in one look
                             # with the first, doing the same is the same person (_door_alone; replays 2026-12-14)
DOOR_GATHER_S = 0.5          # s after the last of people coming in (leaving) together before Lumi speaks: one group ...
DOOR_GATHER_MAX_S = 2.0      # ... but never longer than this after the first of them
STAFF_BACK_S = 4 * 3600.0    # s after going out within which someone coming in again is staff ("다녀오셨습니까?")
STAFF_CROSSINGS = 2          # door crossings today from which someone is staff (owner, 2026-12-11)
STAFF_BACK_EVENT_S = 300.0   # on an event day (greetings.event_on: the 입주식) the staff's "back" only within this of
                             # going out (owner, 2026-12-17: guests' lines unless they clearly went out and came back
                             # within minutes; most who cross are guests, and two guests in dark suits look alike)
                             # their "out" as staff only once they came back so today (real come-and-go): a guest
                             # leaving after a visit hears the guest goodbye
RETURN_S = 1800.0            # s after their last door crossing (in or out) within which someone coming in again hears
                             # no welcome and no introduction again, only door_lines.return_line; later the whole
                             # welcome (owner, 2026-12-17: within 10 min, and 10-30 min the same)
STAFF_EVENT_BACKS = 1        # on an event day the staff's "다녀오셨습니까" only for someone who came back within
                             # STAFF_BACK_EVENT_S this often before already (clearly staff: real come-and-go; owner,
                             # 2026-12-17); a guest's first quick come-back hears the return word
DOOR_JOIN_S = 8.0            # s after the last of a group welcomed (seen off) that someone coming in (leaving) is one
                             # more of it: a short word without address; later a new guest (owner review, 2026-12-11)
DOOR_UNSURE_S = 3.0          # s between two arrivals (leaves) from the two cameras within which their count is unsure:
                             # a line without address or number (owner review, 2026-12-11)
DOOR_FRESH_S = 6.0           # s an arrival waits for its hello after it came in, or after the sentence Lumi was saying
                             # (never cut: they are welcomed after it), then it is late
DOOR_VIEW_MAX_S = 30.0       # s after coming in that someone still in view is welcomed at most (owner review: keep an
                             # arrival while the person is in view, not DOOR_FRESH_S only)
DOOR_CROSS_M = 0.15          # m outside the door line, within the door, that someone from the room (DOOR_IN_M inside
                             # before) is seen at: they went out, a goodbye (owner, 2026-12-11: only who leaves through
                             # the door, never who walks about inside, also close to the glass: the depth is +-0.2 m;
                             # 2026-12-17: 0.15, was 0.3, with the door line measured again the old clips score the same)
DOOR_LEAVE_M = 0.05          # m inside the door line at most where someone from the room was last seen, within the
                             # door, when a camera loses them: on the line, the door or its frosted band hid them on
                             # the way out. Not someone lost inside the room, nearer the door or not (the frame's edge,
                             # the head turning away: they got goodbyes, 2026-12-11)
DOOR_LEAVE_S = 4.0           # s at most from DOOR_IN_M inside to where a camera loses them for that to be a leave
                             # (estimate, to tune live)
DOOR_BYE_SAME_S = 6.0        # s after a goodbye someone said (heard_bye) that their leaving gets no second one
DOOR_BYE_FRESH_S = 8.0       # s a leave waits for its goodbye after it, or after the sentence Lumi was saying then
                             # (never cut), then they are gone and nothing is said (owner, 2026-12-17: a goodbye a little
                             # late, 5-8 s, rather than none; was 4 s from the leave, 8 of 17 leaves dropped live)
DOOR_BYE_MAX_S = 14.0        # s after the leave a goodbye is said at most, however long the sentence before it ran
HEAD_CAM_H_M = 1.38          # m above the floor of the head camera, the lift down (Lumi is 1.46 m tall; estimate)
FACE_H_M = 1.6               # m above the floor of a standing adult's face (estimate)
ASK_HOLD_S = 2.0             # s the head stays on a guest after a line that asked them something, then back to the door
                             # (sooner when nobody is in view any more; owner review, 2026-12-11; 2026-12-17: straight
                             # back after every greeting, was 5)
HEAD_BACK_GONE_S = 3.0       # s after the head turned to someone at home before it may go back to the door because
                             # nobody is in view any more (else after _hold_s())
FACING_LOOKS = 2             # looks in a row a person faces Lumi (nose and both eyes seen, the shoulders the right way
                             # round) before the room greeting: never someone whose back is turned (owner, 2026-12-11)
AWAY_M = 0.3                 # m further than the nearest Lumi saw them: walking away, not greeted (estimate; the depth of a
                             # person +-0.2 m)
GREET_SWINGS = 3             # swings at least for someone who starts waving, more while they go on (owner: one too few)
TALK_SWINGS_MAX = 4 * GREET_SWINGS   # swings at most while a greeting's sentence is still being said (as answer_waver),
                                     # more for a longer one (_talk_swings)
IDLE_CLEAR_M = 0.8           # m; nobody this near in either camera when such a wave starts (one coming closer while the
                             # arm goes up still stops it: _too_close); owner 2026-11-16 (was 1.0): the hand is already
                             # up in wave_start before drives and waves, so it does not sweep into someone in front
RAISE_WAIT_S = 10.0          # s a drive waits for someone right by the arm to step back before the hand goes up
                             # (else it drives in look); estimate
IDLE_RETRY_S = 1.0          # s between two asks whether Lumi is idle (it asks the base whether it charges)
CLOSE_FRESH_S = 1.5          # s a camera service detection counts for the too-close check
ROAM_M = 4.0                 # m; someone looking around the room this near hears a gentle word (owner, 2026-12-17)
ROAM_DWELL_S = 5.0           # s they stay in view first (not someone just passing through)
ROAM_EVERY_S = 45.0          # s at least between two such words, to anyone: a gentle pace, never a stream of offers
ROAM_FORGET_S = 60.0         # s out of view after which their stay starts again
INVITE_S = 8.0               # s after a line that asks for an answer (a question, "불러 주십시오") that the guest's
                             # answer is taken without a wake word: the invite window (owner review, 2026-12-11)
INVITE_TAIL_S = 0.7          # s after the line has played before an answer counts: never Lumi's own voice (live,
                             # 2026-12-17: the tail of its line, heard by the mic, was taken as the guest's reply)
INVITE_PATH = pathlib.Path("/dev/shm/lumi_greet_invite.json")   # the window for the talk, in another process
                             # (assistant/lumi.py) or the API's (GET /greet/invite)
ARM_STOP_CLEAR_S = 10.0      # s nobody near after a too-close stop: the arm may wave again (owner, 2026-12-17)
AUTO_ENABLE_MAX = 3          # times the servos are switched back on by themselves after a safety stop ...
AUTO_ENABLE_WINDOW_S = 600.0 # ... within this many s; more: the arm keeps still until the switches (a loop of bumps)
ARM_CHECK_S = 2.0            # s between two looks at the arm's state while a stop waits to clear
ARM_STOP_PATH = pathlib.Path("/dev/shm/lumi_wave_arm_stop")   # the arm stopped: no arm move until the switches are off
MODES_PATH = pathlib.Path("/dev/shm/lumi_modes.json")          # the dashboard's switches (api/server.py MODES_FILE)
VOICE_EVERY_S = 0.1          # s between two looks of _voice_run at arrivals and leaves waiting for their word
SYNTH_S = 1.0                # s before the voice starts a line (the speech synthesis; estimate)
LINK_RETRY_S = 3.0           # s before trying again when the arm controller or the base did not answer (the controller
                             # now and then closes the connection, the base refuses while it loads a map): not a stop

_seen = {c: {"t": 0.0, "wavers": []} for c in CAMERAS}   # wavers: [(bearing deg from the waist's front, + left;
                                                          # distance m)] in that camera, nearest first
_door_tracks = {c: [] for c in CAMERAS}   # people each camera follows near the door (_door_look)
_door_ids = itertools.count(1)            # a number for each door track (_door_alone)
_door_lost = {c: [] for c in CAMERAS}     # ... and those it lost lately (DOOR_REBORN_S)
_room_tracks = {c: [] for c in CAMERAS}   # people each camera follows for the room greeting (_room_look)
_door_events = []                    # who came in or left through the door: {kind ("in" / "out"), t, bearing, d, spot,
                                     # cam, said, twin}, one per person (_door_note), the last DOOR_KEEP_S
_door_said = {"in": 0.0, "out": 0.0}   # the last arrival / leave of the last group welcomed / seen off
_spoke = {"end": 0.0, "until": 0.0, "asked": False}   # when the last sentence (_say) ended, when it should end
                                     # (estimate), whether it asked the guest something (door_lines.asks)
_bye_said = {"t": 0.0, "heard": 0.0}   # when the last goodbye was said (for a leave or a spoken goodbye), and the last
                                     # one back to a goodbye heard (_bye)
_met = reid.People()                 # people greeted (introduced to), forgotten GONE_S after they leave the view
class _Memory(reid.People):
    """reid.People that forgets someone `forget_s` after they were last seen (reid.FORGET_S otherwise)."""

    def __init__(self, forget_s):
        super().__init__()
        self.forget_s = forget_s

    def recall(self, look, face, now, taken=()):
        self.known = [p for p in self.known if now - p.last_seen < self.forget_s]
        hits = [(reid.likeness(look, face, p.look, p.face), p) for p in self.known
                if p not in taken and reid.alike(look, face, p.look, p.face)]
        return max(hits, key=lambda h: (h[0][0] == "face", h[0][1]), default=(None, None))[1]


_passed = _Memory(ROOM_GONE_S)       # people waved at or greeted in the room (each once), forgotten ROOM_GONE_S after
                                     # they leave the view (a drive's passers too)
_drive_wave = threading.Lock()       # held while a drive's swings run (passer_wave, keep_alive_wave): no new drive then
_met_lock = threading.Lock()
_lingering = _Memory(ROAM_FORGET_S)  # people in the room not greeted yet, and since when they are in view (_roamer)
_busy = threading.Event()            # the arm is up or moving for a greeting
_speaking = threading.Lock()
_on = _free = _off = None            # set by start()
_rest = lambda: 0.0                  # waist angle (deg from the front) the waist goes back to; set by start()
_rest_arm = arm_route.rest_pose      # the pose the arm goes down to; set by start()
_idle = lambda: False                # nothing asked of Lumi for a while (on the charger): a wave now and then; set by start()
_talk = lambda: True                 # the greeting may speak (Greeter or Patrol on); only waves when not; set by start()
_welcome = lambda: False             # Welcome is on: the hand goes up to wave_start and stays; set by start()
_home = lambda: False                # Welcome, on the charger, nobody talked to: waves at someone new; set by start()
_drive_on = None                     # the hand rides up on drives only with this on (Wave; Welcome alone: down);
                                     # _on when not set by start()
_at_dock = lambda: False             # Lumi stands on its charger facing the door: the head rests toward DOOR; set by start()
_door_home = None                    # the door's hello and goodbye: docked on the charger (DOOR is measured from there),
# nobody talked to, with Welcome or Greeter on (owner, 2026-12-11); _home unless set by start()
_chat = lambda: _at_dock() and not _door_ok()   # Lumi is in its own conversation on the charger (Welcome on, docked,
                                     # not free for the door: assistant/lumi.py's talk); set by start(chat=...)
_lang = lambda: 1                    # the language to greet in, 0 English / 1 Korean: Korean unless the person has spoken
                                     # English to Lumi (owner, 2026-12-11: no random pick); set by start()


def log(*a):
    print(time.strftime("%H:%M:%S"), "wave greeting:", *a, flush=True)


def busy():
    return _busy.is_set()


# ---------- the head's rest ----------
def door_head(waist=0.0):
    """(yaw, pitch) deg of the head toward the middle of DOOR, at the face of someone standing there, the waist `waist`
    deg from the base's front (+ left: the head sits on the waist). Yaw + is the robot's left, as head.moveto takes it
    (assistant/lumi.py HEAD_SIGN only maps an image angle to it). None without a door."""
    if DOOR is None:
        return None
    right, ahead = _door_aim()
    yaw = math.degrees(math.atan2(-right, ahead)) - waist
    pitch = DOOR_PITCH_DEG if DOOR_PITCH_DEG is not None else \
        math.degrees(math.atan2(FACE_H_M - HEAD_CAM_H_M, math.hypot(right, ahead)))
    lo, hi = head.PITCH_RANGE
    return (round(max(-head.YAW_LIMIT, min(head.YAW_LIMIT, yaw)), 1) + 0.0, round(max(lo, min(hi, pitch)), 1))   # no -0.0


def door_bearing():
    """The bearing of the head's aim at the door (DOOR_AIM, else DOOR's middle) from the base on its charger (deg from the base's front, + left); None without a
    door."""
    if DOOR is None:
        return None
    right, ahead = _door_aim()
    return round(math.degrees(math.atan2(-right, ahead)), 1)


def _door_aim():
    """(right, ahead) m the head aims at on the charger: DOOR_AIM, else DOOR's middle."""
    if DOOR_AIM is not None:
        return DOOR_AIM
    (ax, ay), (bx, by) = DOOR
    return (ax + bx) / 2, (ay + by) / 2


def door_waist():
    """The waist's rest toward the door (deg from the base's front, + left): DOOR_REST_DEG, where the owner turned it
    by hand (2026-12-17), so that the torso camera faces the door too (owner, 2026-12-11); None without a door.
    assistant/lumi.py rests the waist here on the charger (start's rest), turned like every waist turn (fetch._waist_to
    checks the arm's sweep)."""
    return None if DOOR is None else DOOR_REST_DEG


def _waist_span():
    """(right, left) limits (deg from the front, + left) of a waist turn to people: from WAIST_RIGHT_DEG (never short of
    the rest) to WAIST_LEFT_DEG when it rests toward the door, else within WAIST_MAX_DEG of the front."""
    rest = _rest()
    if abs(rest) < 1.0:
        return -WAIST_MAX_DEG, WAIST_MAX_DEG
    return min(rest, WAIST_RIGHT_DEG), max(rest, WAIST_LEFT_DEG)


def _hold_s():
    """s after the last wave before the waist and the head go back to their rest: HOME_HOLD_S when it rests toward the
    door, else HOLD_S."""
    return HOLD_S if abs(_rest()) < 1.0 else HOME_HOLD_S


def waist_now():
    """The waist's turn now (deg from the front, + left); _rest() when the body does not answer."""
    from tasks import fetch
    try:
        return float(fetch._waist_turn())
    except Exception:
        return _rest()


def _door_rest():
    """The head's rest toward the door (door_head, from where the waist is now: a refused waist turn leaves the head
    to aim alone) on the charger (_at_dock) with DOOR known, else None."""
    return door_head(waist_now()) if DOOR is not None and _at_dock() else None


def rest_head(at_dock=None):
    """(yaw, pitch) of the head at rest, nobody being greeted: toward the door's middle on the charger (owner,
    2026-12-11: visitors come in there), else ahead looking down (head.HEAD_REST_PITCH). `at_dock`: on the charger
    (asked through start()'s at_dock unless given)."""
    if at_dock is None:
        door = _door_rest()
    else:
        door = door_head(waist_now()) if at_dock and DOOR is not None else None
    return door or (0.0, head.HEAD_REST_PITCH)


def _back_to_door():
    """On the charger with DOOR known: the waist to its rest (_rest(), toward the door with Welcome on; its sweep
    checked by fetch._waist_to, a refused turn logged and the head aiming alone), then the head (_head_home). False,
    and nothing moved, elsewhere."""
    if _door_rest() is None:
        return False
    if abs(waist_now() - _rest()) >= 1.0:
        from tasks import fetch
        fetch._stop.clear()
        if not fetch._waist_to(_rest(), in_place=True):
            _st["waist_out"] = True
            log("the waist's rest turn toward the door was refused: the head aims at the door alone")
    _head_home()
    return True


def _head_home():
    """The head back to the door at home (_door_rest), after the waist's own rest turn; nothing elsewhere (the head
    stays, as before)."""
    door = _door_rest()
    if door is not None:
        _turn_head(*door)
    return door is not None


# ---------- seeing ----------
def _head_yaw(cam="head"):
    """Yaw (deg) of a camera from the waist's front at its newest frame: the head's yaw for the head camera, 0 for the
    torso camera (it looks along the waist)."""
    try:
        return float(json.loads(camview.det_path(cam).read_text()).get("head_yaw") or 0.0)
    except (FileNotFoundError, ValueError):
        return 0.0


def _dist(depth, at):
    """Median depth (m) around a pixel, None without depth there."""
    if depth is None:
        return None
    x, y = int(at[0]), int(at[1])
    patch = depth[max(0, y - 6):y + 7, max(0, x - 6):x + 7]
    v = patch[patch > 0]
    return float(np.median(v)) / 1000 if v.size >= 5 else None


def _watch(cam):
    """Every frame of camera `cam` while the switch is on: who waves, where (_seen[cam])."""
    watcher, last, intr = waving.Watcher(), 0.0, None
    while True:
        if not (_on() or _arriving()):
            watcher, intr = waving.Watcher(), None
            time.sleep(0.5)
            continue
        camview.want(cam)
        try:
            m = camview.raw_path(cam).stat().st_mtime
        except FileNotFoundError:
            time.sleep(0.2)
            continue
        if m == last:
            time.sleep(0.01)
            continue
        last = m
        img = cv2.imread(str(camview.raw_path(cam)))
        intr = intr or camview.intrinsics(cam)
        if img is None or intr is None:
            continue
        look_frame(cam, watcher, m, img, camview.depth(cam), intr, _head_yaw(cam), _waist_deg(), time.time())


def _anchor(p, depth, intr):
    """_spot_anchor with the depth checked against the nearest of the person's box (_near_depth): the depth image
    comes a moment after the colour frame, so over someone walking across the view the depth between their shoulders
    often reads the room behind them, metres further (replays 2026-12-14: one person followed as two, far
    'arrivals', arrivals missed). Further than the box's near depth by DEPTH_JUMP_M: the near depth."""
    a = _spot_anchor(p, depth, intr)
    if a is None or depth is None:
        return a
    near = _near_depth(p["box"], depth)
    return (a[0], near) if near is not None and a[1] > near + DEPTH_JUMP_M else a


def _near_depth(box, depth):
    """The depth (m) of the nearest NEAR_PCT % of the person's box (its middle, shoulders to hips), None without
    enough depth there: them, also when their depth lags behind their colour (part of them is still in the box)."""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    rows, cols = depth.shape[:2]
    patch = depth[max(0, int(y1 + 0.1 * h)):min(rows, int(y1 + 0.6 * h)),
                  max(0, int(x1 + 0.15 * w)):min(cols, int(x2 - 0.15 * w))]
    v = patch[patch > 0]
    return float(np.percentile(v, NEAR_PCT)) / 1000 if v.size >= 20 else None


def _spot_anchor(p, depth, intr):
    """((x, y) px, distance m) of a person in a frame, None when there is no telling: between the shoulders, with the
    depth there or their width; else (only one shoulder or none in view: at the frame's edge, behind someone, in the
    doorway's frame) the middle of the upper half of their box, with the depth over it (the nearest third of it: the
    room behind is further) or their height when the whole box is in view (owner, 2026-12-11: never miss anyone)."""
    ls, rs = pose.seen(p["kp"], "left_shoulder"), pose.seen(p["kp"], "right_shoulder")
    if ls and rs:
        at = ((ls[0] + rs[0]) / 2, (ls[1] + rs[1]) / 2)
        return at, _dist(depth, at) or intr["fx"] * SHOULDER_M / max(1.0, math.hypot(ls[0] - rs[0], ls[1] - rs[1]))
    x1, y1, x2, y2 = p["box"]
    at = ((x1 + x2) / 2, y1 + (y2 - y1) / 4)
    if depth is not None:
        h, w = depth.shape[:2]
        patch = depth[max(0, int(y1)):min(h, int(y1 + (y2 - y1) / 2)),
                      max(0, int(x1 + (x2 - x1) / 4)):min(w, int(x2 - (x2 - x1) / 4))]
        v = patch[patch > 0]
        if v.size >= 20:
            return at, float(np.percentile(v, 30)) / 1000
    if y1 > 2 and y2 < intr["height"] - 2 and y2 - y1 > 20:
        return at, intr["fy"] * PERSON_H_M / (y2 - y1)
    return None


def _cut(box, intr):
    """The person's box touches the frame's left or right edge: only part of them is in view, their spot is unsure
    (the depth over a cut box often reads the room behind them: someone passing by Lumi's side 'left through the
    door', 2026-12-11 replays)."""
    return box[0] <= CUT_PX or box[2] >= intr.get("width", 1280) - CUT_PX


def door_spots(spots):
    """The spots the door watch trusts: [(bearing, distance, floor spot, look, face)] of people not cut by the frame's
    edge (look and face when the spot has them: the door memory)."""
    return [s[:3] + tuple(s[4:]) for s in spots if not (len(s) > 3 and s[3])]


def look_frame(cam, watcher, t, img, depth, intr, yaw, waist, now):
    """One frame `img` (taken at `t`) of camera `cam`, its `depth` (or None), the camera turned `yaw` deg on the waist,
    the waist `waist` deg: who waves, who stands where (_seen[cam]), who comes in or leaves through the door
    (_door_look). The replay of recorded clips (tests/test_door_replay.py) calls it as _watch does."""
    gray = cv2.cvtColor(cv2.resize(img, None, fx=waving.SCALE, fy=waving.SCALE), cv2.COLOR_BGR2GRAY)
    wavers, people, spots, facing = [], [], [], []
    for p, is_waving in watcher.update(t, gray, pose.detect(img)):
        a = _anchor(p, depth, intr)
        if a is None:
            continue
        at, d = a
        look = reid.look(img, p["box"])
        face = reid.face(img, p["box"]) if d <= reid.FACE_MAX_M and (is_waving or _facing(p["kp"])) else None
        with _met_lock:                          # someone greeted, still in view: stays known
            known = _known(look, face, now)
            if known:
                known.seen(look, face, now)
        bearing = yaw - math.degrees(math.atan((at[0] - intr["cx"]) / intr["fx"]))
        spot = _floor(bearing, d, yaw, waist)
        people.append([bearing, d, look, None, _behind_door(spot), False])
        spots.append((bearing, d, spot, _cut(p["box"], intr), look, face))
        facing.append(_facing(p["kp"]))
        with _met_lock:                          # someone already waved at, still in view: stays known
            _passed.known = [k for k in _passed.known if now - k.last_seen < ROOM_GONE_S]
            known = _passed.recall(look, None, now)
            if known:
                known.seen(look, None, now)
        if is_waving and GREET_MIN_M <= d <= GREET_M:
            wavers.append((bearing, d, look, face))
    _door_look(cam, door_spots(spots), now)
    for person, coming in zip(people, _room_look(cam, [(s[2], s[1], f) for s, f in zip(spots, facing)], now)):
        person[5] = coming
    people = [tuple(p) for p in people]
    _seen[cam].update(t=now, wavers=sorted(wavers, key=lambda w: w[1]), people=sorted(people, key=lambda w: w[1]))
    return spots


def _facing(kp):
    """The person faces the camera: the nose and both eyes seen, and their left shoulder on the image's right (seen
    from the front). A back, a profile walking past: False."""
    nose, le, re_ = pose.seen(kp, "nose"), pose.seen(kp, "left_eye"), pose.seen(kp, "right_eye")
    ls, rs = pose.seen(kp, "left_shoulder"), pose.seen(kp, "right_shoulder")
    return bool(nose and le and re_ and ls and rs and ls[0] > rs[0])


def _room_look(cam, people, now):
    """One look of camera `cam` at the people in the room, [(floor spot, distance, facing)]: each is followed from look
    to look (the nearest spot within DOOR_TRACK_M, DOOR_TRACK_S). For each: coming toward Lumi or facing it, FACING_LOOKS
    looks in a row, and not walking away (not AWAY_M further than the nearest it was seen)."""
    tracks = [k for k in _room_tracks[cam] if now - k["t"] < DOOR_TRACK_S]
    free, out = list(tracks), []
    for spot, d, facing in people:
        k = min(free, key=lambda k: math.dist(k["spot"], spot), default=None)
        if k is None or math.dist(k["spot"], spot) > DOOR_TRACK_M:
            k = {"near": d, "facing": 0}
            tracks.append(k)
        else:
            free.remove(k)
        k.update(spot=spot, t=now, near=min(k["near"], d), facing=k["facing"] + 1 if facing else 0)
        out.append(k["facing"] >= FACING_LOOKS and d - k["near"] <= AWAY_M)
    _room_tracks[cam] = tracks
    return out


def _waist_deg():
    """The waist's turn (deg from the front, + left) at the head camera's newest frame; both cameras sit on the waist.
    0 when it is not known (on the charger the waist rests at the front)."""
    try:
        return float((json.loads(camview.det_path("head").read_text()).get("head_pose") or [0.0, 0.0])[1])
    except (FileNotFoundError, ValueError, TypeError, IndexError):
        return 0.0


def _floor(bearing, d, yaw, waist):
    """Where someone stands, (right, ahead) m from the base: `bearing` deg from the waist's front (+ left), depth `d`
    m along the camera's view, the camera turned `yaw` deg on the waist, the waist `waist` deg from the base's front.
    ponytail: both cameras taken at the base centre (they sit ~0.1 m off it), fine for a door some metres away."""
    left = d * math.tan(math.radians(bearing - yaw))
    a = math.radians(yaw + waist)
    return (-(d * math.sin(a) + left * math.cos(a)), d * math.cos(a) - left * math.sin(a))


def _door_side(spot):
    """(m inside the door line, + on Lumi's side; m along the door from its first end) of a floor spot."""
    (ax, ay), (bx, by) = DOOR
    length = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / length, (by - ay) / length
    nx, ny = -uy, ux
    if nx * -ax + ny * -ay < 0:                  # the normal points to Lumi, at (0, 0)
        nx, ny = -nx, -ny
    px, py = spot[0] - ax, spot[1] - ay
    return nx * px + ny * py, ux * px + uy * py


def _behind_door(spot):
    """The spot is seen through the door's glass: the line of sight from Lumi to it crosses the door."""
    if DOOR is None:
        return False
    s, _ = _door_side(spot)
    s0, _ = _door_side((0.0, 0.0))
    if s >= 0:
        return False
    k = s0 / (s0 - s)                            # where the line of sight meets the door line
    _, along = _door_side((spot[0] * k, spot[1] * k))
    (ax, ay), (bx, by) = DOOR
    return -DOOR_SIDE_M <= along <= math.hypot(bx - ax, by - ay) + DOOR_SIDE_M


def _door_look(cam, spots, now):
    """One look of camera `cam` at the people near the door, `spots` [(bearing, distance, floor spot)]: each is
    followed from look to look (_door_match; a camera that loses someone and finds them again within DOOR_REBORN_S
    and DOOR_REBORN_M goes on with what they did). Someone seen outside behind the glass front, or first seen in the
    doorway, who is DOOR_IN_M inside (from the doorway within DOOR_ENTER_S) came in (_door_note).
    Someone first seen inside the room never does: people leaving, or walking past the door inside.
    Someone who was DOOR_IN_M inside (seen there first, or come in) and is seen DOOR_CROSS_M outside the line within
    the door leaves (_door_left), also when the camera loses them on the line (DOOR_LEAVE_M) at most DOOR_LEAVE_S after
    they were that far inside; never someone who walks about inside (to the door and back, along the glass, out of the
    frame), stays in the doorway inside or was only ever seen outside."""
    if DOOR is None:
        return
    (ax, ay), (bx, by) = DOOR
    length = math.hypot(bx - ax, by - ay)
    lost = [k for k in _door_lost[cam] if now - k["t"] < DOOR_REBORN_S]
    tracks = [k for k in _door_tracks[cam] if now - k["t"] < DOOR_TRACK_S]
    for k in _door_tracks[cam]:
        if now - k["t"] < DOOR_TRACK_S:
            continue
        if k["at_door"] and k["room_t"] and k.get("s", 1.0) <= DOOR_LEAVE_M and k["t"] - k["room_t"] <= DOOR_LEAVE_S \
                and not any(math.dist(o["spot"], k["spot"]) <= DOOR_REBORN_M for o in tracks):
            _door_left(k, now, cam)              # last seen on the door line on the way out: the door hides them
                                                 # (not when a track goes on there: them, their depth jumped)
        lost.append(k)
    match = _door_match(tracks, [s[2] for s in spots], now)
    notes = []                                   # arrivals and leaves of this look, noted once all its people are known
    for j, (bearing, d, spot, *who) in enumerate(spots):
        s, along = _door_side(spot)
        at_door = s <= DOOR_OUT_M and -DOOR_SIDE_M <= along <= length + DOOR_SIDE_M
        k = match.get(j)
        if k is None:                            # someone new here, or someone the camera lost a moment ago
            k = {"id": next(_door_ids), "spot": spot, "t": now, "born": now, "v": (0.0, 0.0), "from_door": at_door, "door_t": now if at_door else 0.0,
                 "out_t": 0.0, "in": False, "room_t": now if s >= DOOR_IN_M else 0.0}   # room_t: last DOOR_IN_M
            old = min(lost, key=lambda o: math.dist(o["spot"], spot), default=None)  # inside (0: never)
            if old is not None and math.dist(old["spot"], spot) <= DOOR_REBORN_M:
                lost.remove(old)                 # the same person again: what they did so far still counts
                k.update({n: old[n] for n in ("from_door", "door_t", "out_t", "in", "room_t", "look", "face")
                          if n in old})
            tracks.append(k)
        else:
            dt = max(1e-3, now - k["t"])
            k["v"] = tuple(max(-DOOR_WALK_MPS, min(DOOR_WALK_MPS, 0.5 * v + 0.5 * (b - a) / dt))
                           for v, a, b in zip(k["v"], k["spot"], spot))
        k.update(spot=spot, t=now, at_door=at_door, bearing=bearing, d=d, s=s)
        if who and who[0] is not None:           # how they look, for the door memory (_door_staff)
            k["look"] = reid.blend(k.get("look"), who[0])
        if len(who) > 1 and who[1] is not None:
            k["face"] = reid.blend_face(k.get("face"), who[1])
        if s >= DOOR_IN_M:
            k["room_t"] = now
        outside = s <= -DOOR_OUTSIDE_M and -DOOR_SIDE_M <= along <= length + DOOR_GLASS_M
        k["out_n"] = k.get("out_n", 0) + 1 if outside else 0
        if k["out_n"] >= DOOR_OUTSIDE_LOOKS and not k["room_t"]:
            k.update(from_door=True, out_t=now, door_t=now)   # behind the glass front: outside, they come in later
        if at_door:
            k["door_t"] = now
            if k["room_t"] and s <= -DOOR_CROSS_M:  # out through the door: a goodbye; never for anyone inside
                _door_left(k, now, cam, notes)
        elif k["from_door"] and not k["in"] and s >= DOOR_IN_M and (k["out_t"] or now - k["door_t"] <= DOOR_ENTER_S):
            k["in"] = True                       # seen outside, or in the doorway just now: they came in
            notes.append(("in", now, bearing, d, spot, cam, k))
    seen = [k for k in tracks if k["t"] == now]  # in this look together: two people, never one (_door_alone)
    for k in seen:
        k.setdefault("with", set()).update(o["id"] for o in seen if o is not k)
    for n in notes:
        _door_note(*n)
    _door_tracks[cam], _door_lost[cam] = tracks, lost


def _door_match(tracks, spots, now):
    """{index of a spot: the track it continues}: the nearest pairs first, each spot to where its track would be by
    now (its pace) or where it was, within DOOR_TRACK_M or the way a fast walker goes meanwhile (DOOR_WALK_MPS,
    DOOR_GATE_MAX_M at most): two people close together keep their own tracks, a fast walker seen 3 times a second
    keeps theirs."""
    pairs = []
    for k in tracks:
        dt = now - k["t"]
        ahead = (k["spot"][0] + k["v"][0] * dt, k["spot"][1] + k["v"][1] * dt)
        gate = min(DOOR_GATE_MAX_M, max(DOOR_TRACK_M, DOOR_WALK_MPS * dt))
        for j, spot in enumerate(spots):
            e = min(math.dist(ahead, spot), math.dist(k["spot"], spot))
            if e <= gate:
                pairs.append((e, j, id(k), k))
    match, used = {}, set()
    for e, j, i, k in sorted(pairs, key=lambda p: p[:3]):
        if j not in match and i not in used:
            match[j] = k
            used.add(i)
    return match


def _door_left(k, now, cam="", notes=None):
    """The person followed as `k` went out through the door: a goodbye is due (_door_note). From here on they are
    someone outside: turning round, they come in anew."""
    k.update({"from_door": True, "door_t": now, "out_t": now, "in": False, "room_t": 0.0})
    note = ("out", now, k["bearing"], k["d"], k["spot"], cam, k)
    if notes is None:
        _door_note(*note)
    else:
        notes.append(note)


def _door_note(kind, now, bearing, d, spot=None, cam="", track=None):
    """Someone came in (`kind` "in") or left ("out") through the door, seen by camera `cam` at floor `spot`: one more
    to welcome (see off), unless the other camera saw the same person do it (DOOR_FUSE_S, DOOR_FUSE_M), or one was
    just counted in the same direction at a depth that cannot be them both (DOOR_SPLIT_S, DOOR_SPLIT_DEG), or by the
    same camera for a `track` of it that never was in view at the same time as this one (one person, the camera lost
    and found again) or that was never in one look with this one (_door_alone). An event is the other camera's twin
    of one at most: each person is counted once (owner, 2026-12-11)."""
    if any(e["kind"] == kind and abs(e["t"] - now) <= DOOR_SPLIT_S and (
            abs(e["bearing"] - bearing) <= DOOR_SPLIT_DEG and abs(e["d"] - d) > DOOR_FUSE_M or
            track is not None and e.get("track") is not None and e["track"] is not track and e["cam"] == cam and
            e["track"]["t"] < track.get("born", 0.0)) or
            track is not None and _door_alone(e, kind, now, cam, track) for e in _door_events):
        return
    twins = [e for e in _door_events if e["kind"] == kind and not e["twin"] and e["cam"] != cam and
             abs(e["t"] - now) <= DOOR_FUSE_S and (spot is None or e["spot"] is None or
                                                   math.dist(e["spot"], spot) <= DOOR_FUSE_M or
                                                   abs(e["bearing"] - bearing) <= DOOR_FUSE_DEG)]
    if twins:
        e = min(twins, key=lambda e: 0.0 if spot is None or e["spot"] is None else math.dist(e["spot"], spot))
        e["twin"] = True
        e.setdefault("twins", []).append((cam, track))   # the other camera's track of them (_door_alone)
        return
    _door_events[:] = [e for e in _door_events if now - e["t"] < DOOR_KEEP_S]
    _door_events.append({"kind": kind, "t": now, "bearing": bearing, "d": d, "spot": spot, "cam": cam, "said": False,
                         "twin": False, "track": track})
    log(f"door: someone {'came in' if kind == 'in' else 'left'} at {bearing:+.0f} deg, {d:.1f} m ({cam or '-'})")


def _door_alone(e, kind, now, cam, track):
    """Event `e` was counted by camera `cam` (as itself or as the other camera's twin) for another of its tracks that
    was never in one look with `track`, DOOR_ALONE_S before: one person the camera followed as two (the depth over
    someone walking across the view reads the room behind them now and then, their spot jumps metres; replays
    2026-12-14)."""
    if e["kind"] != kind or not 0.0 <= now - e["t"] <= DOOR_ALONE_S or "id" not in track:
        return False                             # (tracks without a number: not the door watch's own)
    return any(c == cam and k is not None and k is not track and "id" in k and k["id"] not in track.get("with", ())
               for c, k in [(e["cam"], e.get("track"))] + e.get("twins", []))


def _door_coming(now):
    """Someone is coming in through the door now: an arrival waits for its welcome, or a camera follows someone from
    the door or outside who is in the doorway now (DOOR_OUTSIDE_M outside to DOOR_OUT_M inside), not in yet. The room's hello waits meanwhile (live, 2026-12-17: it took the voice for
    people walking in, "someone in the room comes my way", and their door welcome came 10 s late)."""
    if any(e["kind"] == "in" and not e["said"] for e in _door_events):
        return True
    return any(k.get("from_door") and not k.get("in") and now - k["t"] < DOOR_TRACK_S and
               -DOOR_OUTSIDE_M < k.get("s", -1e9) <= DOOR_OUT_M for c in CAMERAS for k in _door_tracks[c])


def _in_view(e, now):
    """The one who came in (event `e`) is still followed by the camera that saw them come in."""
    k = e.get("track")
    return k is not None and now - k["t"] < DOOR_TRACK_S


def _door_take(kind, now):
    """Those who came in (`kind` "in") or left ("out") through the door and got no word yet, once all of a group are
    through (DOOR_GATHER_S after the last, DOOR_GATHER_MAX_S after the first): [event], first first; [] while more
    are coming, or when there is nobody. An arrival is late DOOR_FRESH_S after it came in or after the sentence Lumi
    was saying then (they waited for it), unless they are still in view (DOOR_VIEW_MAX_S at most); a leave
    DOOR_BYE_FRESH_S after it or after the sentence it waited for (DOOR_BYE_MAX_S after it at most): dropped."""
    wait = [e for e in _door_events if e["kind"] == kind and not e["said"]]
    for e in wait:
        since = max(e["t"], _spoke["end"])
        if kind == "in" and _in_view(e, now) and now - e["t"] <= DOOR_VIEW_MAX_S:
            continue                             # still in view: welcomed late rather than not at all
        if now - since > (DOOR_FRESH_S if kind == "in" else DOOR_BYE_FRESH_S) or \
                kind == "out" and now - e["t"] > DOOR_BYE_MAX_S:
            e["said"] = True
            log(f"door: too late to {'welcome' if kind == 'in' else 'see off'} the one at {e['bearing']:+.0f} deg")
    wait = [e for e in wait if not e["said"]]
    if not wait or now - wait[-1]["t"] < DOOR_GATHER_S and now - wait[0]["t"] < DOOR_GATHER_MAX_S:
        return []
    for e in wait:
        e["said"] = True
    return wait


def _known(look, face, now):
    """The greeted person this is (call with _met_lock held), None for someone new or gone longer than GONE_S."""
    _met.known = [k for k in _met.known if now - k.last_seen < GONE_S]
    return _met.recall(look, face, now)


def _greeting(w):
    """The lines to greet waver `w` with: an introduction for someone new (they are remembered), else a hello."""
    now = time.time()
    with _met_lock:
        if _known(w[2], w[3], now):
            return wave_lines.GREET
        _met.add(w[2], w[3], now)
    return [wave_lines.intro_line(talk=_talk())]   # composed, never one of the last said (owner, 2026-12-15)


def _waver():
    """(bearing, distance, look, face) of the nearest person waving now in either camera, None when nobody waves."""
    now = [w for s in _seen.values() if time.time() - s["t"] < FRESH_S for w in s["wavers"]]
    return min(now, key=lambda w: w[1], default=None)


def _too_close():
    """A person really close in either camera (the assistant's rule, lumi.too_close)."""
    from assistant.lumi import too_close
    for cam in ("head", "torso"):
        try:
            d = json.loads(camview.det_path(cam).read_text())
        except (FileNotFoundError, ValueError):
            continue
        if time.time() - d["time"] < CLOSE_FRESH_S and \
                too_close([p for p in d["people"] if p.get("distance_m") is not None], d["height"]):
            return True
    return False


def people_near(m=4.0):
    """How many people the cameras see within `m` metres now (the larger count of the two cameras, which may see the
    same people); 0 when neither has a fresh detection. The WAVE and Goodbye buttons greet one guest or a group by it."""
    most = 0
    for cam in ("head", "torso"):
        try:
            d = json.loads(camview.det_path(cam).read_text())
        except (FileNotFoundError, ValueError):
            continue
        if time.time() - d["time"] < CLOSE_FRESH_S:
            most = max(most, sum(p.get("distance_m") is not None and p["distance_m"] < m for p in d["people"]))
    return most


def _someone_within(m):
    """A person within `m` metres in either camera's fresh detections."""
    for cam in ("head", "torso"):
        try:
            d = json.loads(camview.det_path(cam).read_text())
        except (FileNotFoundError, ValueError):
            continue
        if time.time() - d["time"] < CLOSE_FRESH_S and \
                any(p.get("distance_m") is not None and p["distance_m"] < m for p in d["people"]):
            return True
    return False


# ---------- moving and talking ----------
def _bg(fn, *args):
    threading.Thread(target=fn, args=args, daemon=True).start()


def _pick(lines):
    """One of `lines`, never the one picked last when there is another (owner, 2026-12-17: someone who goes on
    waving hears a different line each time, never the same twice in a row)."""
    pair = random.choice([l for l in lines if l != _spoke.get("pair")] or lines)
    _spoke["pair"] = pair
    return pair


def _say(lines, lang, always=False, bearing=None):
    """One line of `lines` in language 0 (English) / 1 (Korean), in the background; skipped while Lumi speaks and
    when talk is not allowed (only Wave / Welcome on: Lumi only waves, owner 2026-11-16) unless `always` (Welcome at
    home: the hello for someone who comes in through the door, the goodbye, the greeting of someone who waves; owner
    2026-12-09). With talk off only lines that promise and ask nothing (nobody would answer: owner review,
    2026-12-11). A line that asks for an answer said to someone at `bearing` (deg from the waist's front, + left)
    opens the invite window (_invite_open) with talk on."""
    talk = _talk()
    if not talk:
        lines = [l for l in lines if not door_lines.promises(l[1])] or lines
    pair = _pick(lines)
    line = pair[lang]
    asks = talk and bearing is not None and door_lines.asks(pair[1])
    _spoke["asked"] = asks
    if not (always or talk):
        log(f"skipped: {line!r} (talk is off: only Wave / Welcome away from the charger)")   # every greeting says
        return False                                                                       # why it is silent
    if not _speaking.acquire(blocking=False):  # taken here, not in the thread: the swings that follow at once see
        log(f"skipped: {line!r} (still saying the last one)")   # the sentence running (_talking) and go on while
        return False                                            # it is said
    log(f"said: {line!r}")
    _spoke["until"] = time.time() + SYNTH_S + door_lines.speech_s(line)   # when the voice should be done (the swings)
    if asks:                             # answers count only once the line has played (written again then)
        _invite_open(_spoke["until"] + INVITE_S, bearing, pair[1], opens=_spoke["until"] + INVITE_S)

    def run():
        try:
            from audio import mouth
            mouth.say(line)
        except Exception as e:
            log(f"say failed: {e!r}")
        finally:
            _spoke["end"] = time.time()
            if asks:
                _invite_open(_spoke["end"] + INVITE_S, bearing, pair[1], opens=_spoke["end"] + INVITE_TAIL_S)
            _speaking.release()
    _bg(run)
    return True


def _invite_open(until, bearing, line="", opens=None):
    """The invite window: from `opens` (epoch s; now unless given: before the line has played, `until`, so nothing
    counts until it is written again with the line's end + INVITE_TAIL_S) until `until` the guest at `bearing` (deg
    from the waist's front, + left; None: anyone in front, the WAVE button) may answer the line Lumi said (`line`,
    Korean: the talk keeps it as Lumi's own words) without a wake word. Written for the talk in another process
    (INVITE_PATH)."""
    data = json.dumps({"until": round(until, 2), "bearing_deg": None if bearing is None else round(bearing, 1),
                       "line": line, "from": round(time.time() if opens is None else opens, 2)}, ensure_ascii=False)
    try:
        tmp = INVITE_PATH.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(data)
        os.replace(tmp, INVITE_PATH)             # atomic: a reader never sees half a file
    except OSError as e:
        log(f"invite not written: {e!r}")
    log(f"invite open until {time.strftime('%H:%M:%S', time.localtime(until))} "
        f"{'to anyone' if bearing is None else f'at {bearing:+.0f} deg'}")


def invite(now=None):
    """{"until": epoch s, "bearing_deg": deg from the waist's front (+ left)} of the open invite window (a greeting
    line asked for an answer, INVITE_S after it ended), {"until": 0.0, "bearing_deg": None} when none is open. GET
    /greet/invite; the talk (assistant/lumi.py) takes an answer without a wake word while it is open."""
    now = time.time() if now is None else now
    try:
        d = json.loads(INVITE_PATH.read_text())
        if float(d["until"]) > now:
            return {"until": float(d["until"]), "bearing_deg": d.get("bearing_deg"), "line": d.get("line", ""),
                    "from": float(d.get("from") or 0.0)}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"until": 0.0, "bearing_deg": None, "line": ""}


def _talk_swings(now=None):
    """Swings at most while the sentence is said: TALK_SWINGS_MAX, more for a sentence the voice takes longer over
    (_spoke["until"], door_lines.speech_s): the wave never ends before the speech (owner, 2026-12-11)."""
    left = _spoke["until"] - (time.time() if now is None else now)
    return max(TALK_SWINGS_MAX, math.ceil(left / SWING_S) + 1)


def _talking():
    """A greeting's sentence is being said now (_say): the swings go on until it ends (owner, 2026-12-11: Lumi talks
    while it waves, at the same time)."""
    return _speaking.locked()


def _bye(lang, now, door=True, n=1, events=()):
    """A goodbye aloud in language `lang`, with only Welcome on too (owner, 2026-12-09). `door`: for `n` people who
    left through the door (`events`), as a host (door_lines.goodbye: one, the whole goodbye; a group, ONE shared line
    by n; more of a group (_door_more) or a count unsure (_door_sure), without address or number), less the one who
    said goodbye at most DOOR_BYE_SAME_S ago and was answered (heard, then seen leaving). Else a short one back to a
    goodbye heard, not within DOOR_BYE_SAME_S of any other. False, and nothing said, when nobody is left to see
    off."""
    if door:
        if now - _bye_said["heard"] <= DOOR_BYE_SAME_S:
            n, _bye_said["heard"] = n - 1, 0.0
        if n <= 0:
            return False
        events = list(events) or [{"t": now, "cam": ""}]
        staff = _door_staff(events, "out", now)
        pair = door_lines.staff_line(staff) if staff else \
            door_lines.goodbye(n, _door_more("out", events), sure=_door_sure(events))
        _door_said["out"], _bye_said["t"] = max(e["t"] for e in events), now
        _say([pair], lang, True)
        return True
    if now - _bye_said["t"] <= DOOR_BYE_SAME_S:
        return False
    _bye_said["t"] = _bye_said["heard"] = now
    _say([wave_lines.bye_line()], lang, True)
    return True


class _DoorMemory:
    """Who crossed the door today (owner, 2026-12-11: the staff): each person by face, else clothes (vision/reid.py),
    how often they crossed and their last crossing. In RAM only (numbers, no picture: nothing on the disk), cleared
    at midnight KST."""

    def __init__(self):
        self.day, self.people = None, []         # people: [{"who": reid.Person, "n": crossings, "kind", "t"}]

    def find(self, look, face, now):
        if self.day != door_lines.day(now):
            self.day, self.people = door_lines.day(now), []
        hits = [(reid.likeness(look, face, p["who"].look, p["who"].face), p) for p in self.people
                if reid.alike(look, face, p["who"].look, p["who"].face)]
        return max(hits, key=lambda h: (h[0][0] == "face", h[0][1]), default=(None, None))[1]

    def crossed(self, look, face, kind, now):
        """They crossed (`kind` "in" / "out") at `now`: what was known of them before ({"n", "kind", "t", "backs": times
        they came back in within STAFF_BACK_EVENT_S of going out}, None for someone not seen at the door today)."""
        p = self.find(look, face, now)
        before = None if p is None else {"n": p["n"], "kind": p["kind"], "t": p["t"], "backs": p["backs"]}
        if p is None:
            p = {"who": reid.Person(look, face, now), "n": 0, "backs": 0}
            self.people.append(p)
        else:
            p["who"].seen(look, face, now)
            if kind == "in" and p["kind"] == "out" and now - p["t"] <= STAFF_BACK_EVENT_S:
                p["backs"] += 1                  # out and back in within minutes (the staff on an event day)
        p.update(n=p["n"] + 1, kind=kind, t=now)
        return before


_door_memory = _DoorMemory()
_door_again = {"in": False, "out": False}   # the last _door_staff's people all crossed within RETURN_S already


def _door_staff(events, kind, now):
    """The staff case (door_lines.staff_case) of `events` [event] crossing now when they all are staff, else None:
    staff is someone back within STAFF_BACK_S of going out, or who crossed the door STAFF_CROSSINGS times today
    already (owner, 2026-12-11). On an event day (the 입주식) guests come first (owner, 2026-12-17): back only within
    STAFF_BACK_EVENT_S of going out, and going out as staff only after such a come-back today. Each crossing is remembered (_door_memory); someone without a look is a guest."""
    from tasks import greetings
    event = greetings.event_on(now)
    cases, agains = [], []
    for e in events:
        k = e.get("track") or {}
        if k.get("look") is None and k.get("face") is None:
            cases.append(None)
            agains.append(False)             # someone not known: a new guest, the whole welcome
            continue
        before = _door_memory.crossed(k.get("look"), k.get("face"), kind, now)
        back = bool(before) and kind == "in" and before["kind"] == "out" and \
            now - before["t"] <= (STAFF_BACK_EVENT_S if event else STAFF_BACK_S)
        if event:                        # clearly staff only (STAFF_EVENT_BACKS): else the guest's lines
            staff = back and before["backs"] >= STAFF_EVENT_BACKS or \
                bool(before) and kind == "out" and before["backs"] > STAFF_EVENT_BACKS
        else:
            staff = bool(before) and (back or before["n"] >= STAFF_CROSSINGS)
        cases.append(door_lines.staff_case(kind, back, now) if staff else None)
        agains.append(bool(before) and now - before["t"] <= RETURN_S)
    _door_again[kind] = bool(agains) and all(agains)   # every one of them crossed within RETURN_S (_door_welcome)
    if cases and all(cases):
        return cases[0]
    return None


def _door_more(kind, events):
    """`events` are more of the group Lumi just welcomed (`kind` "in") or saw off ("out"): the first of them came
    within DOOR_JOIN_S of the group's last (_door_said). Later, someone is a new guest of their own (owner review,
    2026-12-11: not "함께 오신 손님")."""
    last = _door_said[kind]
    return bool(last) and min(e["t"] for e in events) - last <= DOOR_JOIN_S


def _door_sure(events):
    """The count of `events` is sure: no two of them DOOR_UNSURE_S apart or less from the two cameras (one person
    the fusion missed, or two: owner review, 2026-12-11, then nobody is addressed or counted)."""
    return not any(a["cam"] and b["cam"] and a["cam"] != b["cam"] and abs(a["t"] - b["t"]) <= DOOR_UNSURE_S
                   for i, a in enumerate(events) for b in events[i + 1:])


def _door_welcome(ins, now):
    """The door's welcome for those who came in together, `ins` [event] (owner, 2026-12-11): one, the whole welcome; a
    group, ONE shared line by n; more of the group (_door_more) or a count unsure (_door_sure), a welcome without
    address or number; the staff (_door_staff), their own short line. Said with only Welcome on too."""
    more, sure, staff = _door_more("in", ins), _door_sure(ins), _door_staff(ins, "in", now)
    log(f"Welcome: {len(ins)} came in through the door at {ins[0]['bearing']:+.0f} deg, {ins[0]['d']:.1f} m"
        f"{' (more of the group)' if more else ''}{'' if sure else ' (count unsure)'}"
        f"{f' (staff: {staff})' if staff else ''}: hello")
    _door_said["in"] = max(e["t"] for e in ins)
    if staff:                                    # the staff: never the introduction or thanks for the visit
        _say([door_lines.staff_line(staff)], _lang(), True)
        return
    if _door_again["in"]:                        # back within RETURN_S (owner, 2026-12-17): no welcome again
        log(f"Welcome: {len(ins)} back through the door within {RETURN_S / 60:.0f} min: no welcome again")
        _say([door_lines.return_line()], _lang(), True)
        return
    _say([door_lines.welcome(len(ins), more, now, talk=_talk(), sure=sure)], _lang(), True, ins[0]["bearing"])


def _door_ok():
    """The door's hello and goodbye may be said: start(door_home=...), else as _home()."""
    return (_door_home or _home)()


def heard_bye(lang, now=None):
    """Someone said goodbye (assistant/lumi.py check_wake): Welcome at home answers aloud in their language `lang` (0
    English, 1 Korean), only with someone in either camera's view (a goodbye heard in an empty room is not a person
    at the door). True when it answered."""
    now = time.time() if now is None else now
    return _home() and _nearest_any(now) is not None and _bye(lang, now, door=False)


def _turn_head(yaw, pitch=None):
    """head.turn with HEAD_TIMEOUT_S; a move that times out is logged (the head finishes it anyway)."""
    try:
        lift, waist, _, now_pitch = head.status()
        yaw = max(-head.YAW_LIMIT, min(head.YAW_LIMIT, yaw))
        head.moveto([lift, waist, yaw, now_pitch if pitch is None else pitch], timeout=HEAD_TIMEOUT_S)
    except Exception as e:
        log(f"head move: {e!r}")


def _head_to(bearing):
    """The head to a bearing from the waist's front, in the background, unless it looks there already."""
    if abs(bearing - _head_yaw()) > HEAD_MIN_DEG:
        _bg(_turn_head, bearing)


def _up(route):
    """The way up (wave.plan) at the route speed, the last move at ARRIVE_SPEED; the arm stops when a person comes
    really close meanwhile (motion.MotionError)."""
    if not route:
        return
    done = threading.Event()

    def guard():
        while not done.wait(0.1):
            if _too_close():
                log("a person is too close - STOP arm")
                _st["close_stop"] = time.time()   # _stopped marks this stop as one that clears by itself
                motion.stop()
                return
    threading.Thread(target=guard, daemon=True).start()
    t0 = time.time()
    try:
        motion.move_path([(j, arm_route.SPEED) for _, j in route[:-1]] + [(route[-1][1], wave.ARRIVE_SPEED)])
    finally:
        done.set()
    log(f"arm up after {time.time() - t0:.1f} s")


def _swing():
    """One swing, START -> SWING -> START, waited for."""
    p, t0 = motion.poses(), time.time()
    motion.move_path([(p[wave.SWING], SWING_SPEED), (p[wave.START], SWING_SPEED)], queued=True)
    _st["any_wave"] = time.time()        # keep alive counts from the last swing of any kind
    log(f"swing {time.time() - t0:.1f} s")


def _pending():
    """Moves the controller has still to run (its queue), 9 when it does not say."""
    r = arm.cmd("get_motion_state")
    return r.get("queue", 9) if "queue" in r else 9


def _swing_on(now):
    """Keep the swings going back to back: one more swing is queued while the running one has at most its last move
    left. Not waited for, so a STOP or a protective stop is looked for here (motion._wait does it for waited moves).
    False when the arm is not at the wave any more (someone moved it)."""
    if motion._stopped.is_set():
        raise motion.MotionError("stopped")
    d = arm.cmd("get_data")
    if d.get("protective_stop") or d.get("emergency_stop"):
        raise motion.MotionError("the controller stopped the arm (protective / emergency stop)")
    if _st["swing_end"] - now > SWING_LEAD_S:    # the swings sent still run longer than that: never pile up
        return True
    n = _pending()
    if n > 1:
        return True
    if n == 0 and arm_route.where() not in (wave.START, wave.SWING):
        return False
    p = motion.poses()
    motion.move_path([(p[wave.SWING], SWING_SPEED), (p[wave.START], SWING_SPEED)], wait=False, queued=True)
    _st["swing_end"] = max(now, _st["swing_end"]) + SWING_S
    _st["owed"] = max(0, _st["owed"] - 1)
    return True


def _settle():
    """Let the queued swings end at START before the waist turns or the arm goes down."""
    start = motion.poses()[wave.START]
    motion._wait(lambda d: max(abs(a - b) for a, b in zip(d["joint_actual_position"],
                                                          motion.nearest(start, d["joint_actual_position"]))) <
                 motion.AT_JOINT_DEG, 10.0, queued=True)


def _face(bearing):
    """Waist turned to the person (they face each other), the head staying on them; only the head when they are
    nearly in front. The waist stays within _waist_span (on the charger WAIST_RIGHT_DEG to WAIST_LEFT_DEG); a turn
    whose sweep is not clear is tried part of the way (WAIST_PARTS); the head covers the rest."""
    from tasks import fetch
    fetch._stop.clear()                  # no task runs: an old stop must not end this turn
    tried = set()
    lo, hi = _waist_span()
    now = fetch._waist_turn()
    for part in WAIST_PARTS:
        if abs(bearing * part) < WAIST_MIN_DEG:
            break
        want = round(max(lo, min(hi, now + bearing * part)), 1)
        if abs(want - now) < 1.0:        # at the limit already: only the head turns
            break
        if want in tried:                # cut to the limit like a longer part before it
            continue
        tried.add(want)
        if fetch._waist_to(want, in_place=True, look=bearing):
            return
    _head_to(bearing)


def _greet(w, lang):
    """Head to them, a greeting, the arm up, GREET_SWINGS swings, the waist to them. False when the arm is refused."""
    bearing = w[0]
    try:
        route, _ = wave.plan()
    except Exception as e:               # refused (arm off, busy, holding) or the controller did not answer
        log(f"not waving: {e.args[0] if isinstance(e, wave.WaveError) else repr(e)}")
        return False
    log(f"someone waves at {bearing:+.0f} deg: arm up")
    _busy.set()
    _head_to(bearing)
    _say(_greeting(w), lang, _home(), bearing)   # Welcome at home greets who waves aloud, alone too (owner, 2026-12-09); said
    _up(route)                           # in the background while the arm goes up and swings
    n = 0
    most = _talk_swings()
    while n < GREET_SWINGS or _talking() and n < most:              # even if they stopped while the arm went up;
        _swing()                                                     # on while the greeting is said
        n += 1
    w = _waver()
    _face(w[0] if w else bearing)
    return True


def _idle_wave():
    """Nobody asks anything (on the charger, _idle): the hand goes up and stays up (owner, 2026-11-04: "held"), the
    waist where it is, no words; it swings IDLE_SWINGS times now and then (step) so passers-by see Lumi is on. A drive
    or an order for the arm takes it down (lower, a task), the switch turned off too. False when the arm is refused."""
    at = arm_route.where()
    if _someone_within(IDLE_CLEAR_M) or at not in (_rest_arm(), wave.START, wave.SWING):
        return True                          # someone near the arm, or the arm still on its way to rest: next time
    route = None                             # the hand already up (a wave's way down did not run): it swings from there
    if at == _rest_arm():
        try:
            route, _ = wave.plan()
        except Exception as e:
            log(f"no idle wave: {e.args[0] if isinstance(e, wave.WaveError) else repr(e)}")
            return False
    log("Welcome: the hand up to wave_start, held")
    _busy.set()
    try:
        if route:
            _up(route)
        _back_to_door()                      # Welcome on the charger: the waist and the head toward the door
        _st.update(up=True, held=True, held_at=0.0)
    finally:
        _busy.clear()
    return True


def _held_swings(bearing, allowed, now=None, ask=False):
    """The held hand: the head to `bearing` and IDLE_SWINGS swings while `allowed()` (_idle_swings ends them for a
    waver or a talk), on while the sentence is said. On the charger the waist and the head then go straight back to
    the door (owner, 2026-12-11: never linger following them, they walk past Lumi's side or behind it), but after a
    line that asked them something (`ask`) the head stays on them ASK_HOLD_S, or until nobody is in view (owner review,
    2026-12-11); elsewhere the head goes back later (step, _st["head_out"])."""
    t0 = time.time()
    _st["head_out"], _st["head_hold"] = (t0 if now is None else now), 0.0
    _busy.set()
    _head_to(bearing)
    try:
        _idle_swings(allowed)
        if ask and _door_rest() is not None:     # from the end of the swings (and the line) on
            _st["head_out"] = time.time() if now is None else now + time.time() - t0
            _st["head_hold"] = ASK_HOLD_S
        elif _back_to_door():
            _st["head_out"] = 0.0
    finally:
        _busy.clear()


def _nobody_seen(now):
    """Both cameras' newest looks are fresh and show nobody: whoever was greeted has left the view."""
    return all(now - _seen[cam]["t"] < CLOSE_FRESH_S and not _seen[cam].get("people") for cam in CAMERAS)


def _nearest_any(now=None):
    """Bearing of the nearest person either camera sees at any distance (also far beyond PASSER_M), else None."""
    now = time.time() if now is None else now
    seen = [p for cam in CAMERAS if now - _seen[cam]["t"] < CLOSE_FRESH_S for p in _seen[cam].get("people", [])]
    if seen:
        return min(seen, key=lambda p: p[1])[0]
    return _nearest(1e9)


def note_quiet_start(now=None):
    """A trip starts: keep alive counts KEEP_QUIET_S from here (not from a wave long ago)."""
    _st["any_wave"] = time.time() if now is None else now


def keep_alive_due(now=None):
    """On the way (lumi.Patrol, Wave on): KEEP_QUIET_S without a swing of any kind, nobody by the arm."""
    now = time.time() if now is None else now
    return KEEP_ALIVE and now - _st["any_wave"] >= KEEP_QUIET_S and not _someone_within(IDLE_CLEAR_M)


def answer_waver(speed=None):
    """A drive in look stopped for someone waving (Greeter / Patrol with Wave, lumi.Patrol): the hand up (wave.plan,
    refused while holding something), the head to them, swings while they wave (GREET_SWINGS at least), the head ahead
    and the hand down to the drive pose at `speed`. A stop or a failure switches the waving off and raises. True when
    it swung."""
    with _drive_wave:
        w = _waver()
        if _on is None or not _on() or not w or _arm_stopped() or _someone_within(IDLE_CLEAR_M):
            return False
        from tasks import fetch
        raised = arm_route.where() not in (wave.START, wave.SWING)
        _busy.set()
        try:
            if raised:
                try:
                    route, _ = wave.plan()
                except wave.WaveError as e:
                    log(f"no answer to a wave: {e.args[0]}")
                    return False
                _up(route)
            _head_to(w[0])
            n = 0
            while n < GREET_SWINGS or (_waver() and n < 4 * GREET_SWINGS):
                if _someone_within(IDLE_CLEAR_M):
                    break
                _swing()
                n += 1
        except Exception as e:
            _stopped(e)
            raise
        finally:
            _busy.clear()
            _turn_head(0.0)
        if raised:
            _down(0.0, fetch.drive_arm(), speed)
        return True


def keep_alive_wave():
    """See _keep_alive_wave; the next drive waits for it (_drive_wave)."""
    with _drive_wave:
        return _keep_alive_wave()


def _keep_alive_wave():
    """A drive with the hand up stopped for keep alive (the base stopped): the head toward the nearest person at any
    distance, else ahead, IDLE_SWINGS swings, the head ahead again. A stop or a failure switches the greeting off and
    raises. True when it swung."""
    if _on is None or not _on() or _arm_stopped() or _someone_within(IDLE_CLEAR_M) or \
            arm_route.where() not in (wave.START, wave.SWING):
        return False
    b = _nearest_any()
    b = 0.0 if b is None else b
    log(f"keep alive: nobody waved at for {KEEP_QUIET_S:.0f} s, a wave toward {b:+.0f} deg")
    _busy.set()
    _head_to(b)
    try:
        for _ in range(IDLE_SWINGS):
            if _someone_within(IDLE_CLEAR_M):
                break
            _swing()
    except Exception as e:
        _stopped(e)
        raise
    finally:
        _busy.clear()
        _turn_head(0.0)
    return True


def _idle_swings(allowed=None):
    """IDLE_SWINGS swings of the held hand, more while a hello or goodbye is still said (_talking, TALK_SWINGS_MAX at
    most); someone waving back (greeted as always, step) or talking to Lumi (the hand stays up, still) ends them."""
    n, most = 0, _talk_swings()
    while n < IDLE_SWINGS or _talking() and n < most:              # on while a hello or goodbye is said
        n += 1
        if w := _waver():
            log(f"idle wave: someone waves back at {w[0]:+.0f} deg, {w[1]:.1f} m")
            _st["last_wave"] = 0.0
            return
        if not (_free() and (allowed or _idle)()):
            log("idle wave: someone talks to me, the hand stays up")
            return
        if _someone_within(IDLE_CLEAR_M) or not _on():
            log("idle wave: someone by the arm, or switched off: no more swings")
            return
        _swing()


def raise_for_drive():
    """With the switch on, the empty arm drives with the hand up at START (owner, 2026-11-07): the way up (wave.plan)
    unless it is up already. A stop or a failure switches the greeting off (_stopped) and raises. True when it is up.
    Only with Wave on (_drive_on): Welcome alone drives with the hand down (owner, 2026-11-16)."""
    on = _drive_on or _on
    if on is None or not on() or _arm_stopped():
        return False
    if arm_route.where() in arm_route.WAVE_POSES:
        return True
    end = time.time() + RAISE_WAIT_S             # someone right by the arm (the one who sent Lumi): they step back
    while _too_close() and time.time() < end:    # first, else the guard stops the way up and the greeting is off
        time.sleep(0.2)
    if _too_close():
        log("a drive: someone right by me, the hand stays down")
        return False
    route, _ = wave.plan()
    log("a drive: the hand up")
    _busy.set()
    try:
        _up(route)
    except Exception as e:
        _stopped(e)
        raise
    finally:
        _busy.clear()
    return True


def _nearest(m):
    """Bearing (deg from the waist's front, + left) of the nearest person within `m` metres in either camera's fresh
    detections, None when there is none."""
    near = []
    for cam in ("head", "torso"):
        try:
            d = json.loads(camview.det_path(cam).read_text())
        except (FileNotFoundError, ValueError):
            continue
        if time.time() - d["time"] < CLOSE_FRESH_S:
            near += [(p["distance_m"], p["angle_deg"]) for p in d["people"]
                     if p.get("distance_m") is not None and p["distance_m"] < m]
    return min(near)[1] if near else None


def _in_range(now):
    """Everyone either camera sees now PASSER_MIN_M..PASSER_M away, not those behind the door's glass (they are
    greeted when they come in): [(bearing, distance, look, face, behind the door)], nearest first."""
    out = []
    for cam in CAMERAS:
        s = _seen[cam]
        if now - s["t"] < CLOSE_FRESH_S:
            out += [p for p in s.get("people", []) if PASSER_MIN_M <= p[1] <= PASSER_M and not any(p[4:5])]
    return sorted(out, key=lambda p: p[1])


def _new_passer(now=None):
    """The nearest person in range not waved at yet (each once until they were out of view ROOM_GONE_S), else None."""
    now = time.time() if now is None else now
    with _met_lock:
        _passed.known = [k for k in _passed.known if now - k.last_seen < ROOM_GONE_S]
        return next((p for p in _in_range(now) if _passed.recall(p[2], p[3], now) is None), None)


def _room_person(now=None):
    """Someone in the room to greet at home (Welcome): in range, not behind the door's glass, not greeted or waved at
    yet (each once until out of view ROOM_GONE_S, _passed), coming toward Lumi or facing it and not walking away (_room_look);
    the nearest, else None."""
    now = time.time() if now is None else now
    with _met_lock:
        _passed.known = [k for k in _passed.known if now - k.last_seen < ROOM_GONE_S]
        return next((p for p in _in_range(now) if len(p) > 5 and p[5] and _passed.recall(p[2], p[3], now) is None), None)


def _roamer(now=None):
    """Someone looking around the room to say a gentle word to (Welcome at home): within ROAM_M, not greeted or waved
    at yet (each once until out of view ROOM_GONE_S, _passed), in view ROAM_DWELL_S already; the nearest, else None.
    _room_person (facing Lumi, coming its way) goes first; this is for those who look around (owner, 2026-12-17)."""
    now = time.time() if now is None else now
    with _met_lock:
        _passed.known = [k for k in _passed.known if now - k.last_seen < ROOM_GONE_S]
        found = None
        for p in _in_range(now):
            if p[1] > ROAM_M or _passed.recall(p[2], p[3], now) is not None:
                continue
            k = _lingering.recall(p[2], p[3], now)
            if k is None:
                k = _lingering.add(p[2], p[3], now)
                k.first = now
            else:
                k.seen(p[2], p[3], now)
            if found is None and now - getattr(k, "first", now) >= ROAM_DWELL_S:
                found = p
        return found


def _roam_ok(now):
    """A gentle word may be said now: ROAM_EVERY_S since the last, nothing being said, no invite window open (someone
    may be answering), and Lumi at home (Welcome, docked, nobody talking to it: _home)."""
    return _home() and now - _st.get("roam_at", 0.0) >= ROAM_EVERY_S and not _talking() and invite(now)["until"] <= now


def _mark_passed(now=None):
    """Everyone in range now has been waved at (they saw the wave): no stop for them again while in view."""
    now = time.time() if now is None else now
    with _met_lock:
        for p in _in_range(now):
            known = _passed.recall(p[2], p[3], now)
            if known:
                known.seen(p[2], p[3], now)
            else:
                _passed.add(p[2], p[3], now)


def drive_wave_busy():
    """A drive's swings run (lumi.Patrol waits with the next drive until they end)."""
    return _drive_wave.locked()


def passer_due():
    """Someone new passing to wave at (_new_passer), nobody within IDLE_CLEAR_M (lumi.Patrol stops for it)."""
    return _new_passer() is not None and not _someone_within(IDLE_CLEAR_M)


def passer_wave():
    """See _passer_wave; the next drive waits for it (_drive_wave)."""
    with _drive_wave:
        return _passer_wave()


def _passer_wave():
    """A drive with the hand up (lumi.Patrol, the base stopped): the head to the one waving, else the nearest person
    within PASSER_M, and IDLE_SWINGS swings, waited for, then the head ahead again; none when nobody is within PASSER_M
    or someone is within IDLE_CLEAR_M of the arm. A stop or a failure switches the greeting off (_stopped) and
    raises. True when it swung."""
    w = _waver()
    p = None if w else _new_passer()
    bearing = w[0] if w else p[0] if p else None
    if _on is None or not _on() or bearing is None or _arm_stopped() or _someone_within(IDLE_CLEAR_M) or \
            arm_route.where() not in (wave.START, wave.SWING):
        return False
    log(f"{'someone waves' if w else 'people passing'} at {bearing:+.0f} deg: a wave")
    _busy.set()
    _head_to(bearing)
    try:
        for _ in range(IDLE_SWINGS):
            if _someone_within(IDLE_CLEAR_M):
                break
            _swing()
        _mark_passed()                   # each person once
    except Exception as e:
        _stopped(e)
        raise
    finally:
        _busy.clear()
        _turn_head(0.0)                  # the drive goes on looking ahead
    return True


def _rest_waist():
    """The waist back to _rest() with the hand kept up (its sweep checked, fetch._waist_to); the swings end first."""
    from tasks import fetch
    _busy.set()
    try:
        if arm_route.where() is None:
            _settle()
        fetch._stop.clear()
        _st["waist_out"] = not fetch._waist_to(_rest(), in_place=True, idle=True)
        if _st["waist_out"] and _door_rest() is not None:
            log("the waist's rest turn toward the door was refused: the head aims at the door alone")
        _head_home()                     # on the charger the head back toward the door too
        _st["head_out"] = 0.0
    finally:
        _busy.clear()


def _down(waist=None, arm_to=None, speed=None, lower=True):
    """Waist to its rest (`waist` deg from the front, else _rest()) first, the way it came with the hand up (in `look`
    the arm sticks out further and the same turn back can be blocked), then the arm slowly down (_rest_arm) and the
    head to rest."""
    from tasks import fetch
    _busy.set()
    try:
        if arm_route.where() is None:
            _settle()                    # mid-swing: the queued swings end first
        fetch._stop.clear()
        _st["waist_out"] = not fetch._waist_to(_rest() if waist is None else waist, in_place=True)
        at = arm_route.where()
        lowered = lower and at in arm_route.WAVE_POSES
        if lowered:
            arm_route.move(arm_route.plan(arm_to or _rest_arm()), speed or DOWN_SPEED)
        _turn_head(*(rest_head() if waist is None else (0.0, head.HEAD_REST_PITCH)))   # a drive: ahead
        log("arm down" if lowered or (lower and at in (_rest_arm(), arm_to)) else f"arm left where it is ({at or 'between poses'})")
    finally:
        _busy.clear()


_st = {"up": False, "last_wave": 0.0, "lang": 1, "next_joke": 0.0, "free": False, "free_at": 0.0, "refused_until": 0.0,
       "waist_out": False, "follow_at": 0.0, "swing_at": 0.0,
       "swing_end": 0.0, "idle_at": 0.0, "held": False, "held_at": 0.0, "owed": 0, "people_wave": 0.0, "any_wave": 0.0,
       "raise_at": 0.0, "home_at": 0.0, "home_j": None, "home_still": 0.0, "bye": None, "hello": None,
       "head_out": 0.0, "head_hold": 0.0, "engaged": 0.0}   # held: the hand kept up on the charger
                                                                          # (_idle_wave)                     # swing_end: when the swings sent so far should be done                    # waist_out: the way back to the front was blocked, tried again later


def _door_voice(now):
    """The door's words, whatever the arm does (owner review, 2026-12-11: an arrival was dropped while the arm could
    not swing or was not held): at home (_door_ok) the goodbye, then the welcome, never cutting a sentence, the
    swings to them later in step when the hand is held (_st "bye", "hello"). In Lumi's own conversation (_chat) a short
    "어서 오십시오" between its sentences (audio/mouth.py says one sentence at a time), no goodbye. During a task with
    the arm (_task_running: a flower run, a fetch) only a log line. Elsewhere (off the charger, the switches off)
    nobody at the door is spoken to, later either."""
    st = _st
    if any(not e["said"] for e in _door_events) and _arriving() and _arrive():
        _arrival_voice(now)
        return
    if _door_ok():
        if _talking():
            return
        out = _door_take("out", now)
        if out and _bye(_lang(), now, n=len(out), events=out):
            log(f"Welcome: {len(out)} left through the door at {out[0]['bearing']:+.0f} deg, {out[0]['d']:.1f} m: "
                "goodbye")
            st["bye"] = (out[0]["bearing"], now)   # said at once, they are out of hearing in a second or two; the
            st["held_at"] = 0.0                    # swings when the hand is held, in this same step
            return
        ins = _door_take("in", now)          # every time someone comes in, known or not (owner, 2026-12-09)
        if ins:
            _door_welcome(ins, now)
            st["hello"], st["held_at"] = (ins[0]["bearing"], now), 0.0
            _mark_passed()
            st["people_wave"] = st["idle_at"] = now
        return
    if _task_running():
        for kind in ("in", "out"):
            for e in _door_take(kind, now):
                _door_staff([e], kind, now)      # remembered all the same (the staff's crossings)
                log(f"door: someone {'came in' if kind == 'in' else 'left'} at {e['bearing']:+.0f} deg during a task "
                    "with the arm: not spoken to")
        return
    if _chat():
        for e in _door_take("out", now):
            _door_staff([e], "out", now)
            log(f"door: someone left at {e['bearing']:+.0f} deg during a conversation: no goodbye")
        ins = _door_take("in", now)
        _door_staff(ins, "in", now)
        if ins and not _talking():
            log(f"door: {len(ins)} came in during a conversation: a short welcome between its sentences")
            _say(door_lines.CHAT_WELCOME, _lang(), True)
        return
    for e in _door_events:
        if not e["said"]:
            _door_staff([e], e["kind"], now)
        e["said"] = True


ARRIVAL_FACE_MIN = 0.40              # SFace cosine at least this: greeted already (its makers: 0.363; reid.FACE_SAME 0.30 is laxer)


class _Arrivals:
    """The staff greeted this morning, each once (owner, 2026-12-29). Only the face tells who it is: by the clothes someone
    new was taken for one who had gone out (2026-12-30). Rather a second hello than none. In RAM only."""

    def __init__(self):
        self.day, self.people = None, []         # people: [reid.Person]

    def new(self, e, now):
        """True when the one who came in (event `e`) was not greeted yet today; they are from now on."""
        if self.day != door_lines.day(now):
            self.day, self.people = door_lines.day(now), []
        k = e.get("track") or {}
        look, face = k.get("look"), k.get("face")
        hits = [(reid.likeness(None, face, None, p.face), p) for p in self.people] if face is not None else []
        score, who = max(((h[1], p) for h, p in hits if h), key=lambda h: h[0], default=(0.0, None))
        known = who is not None and score >= ARRIVAL_FACE_MIN
        log("morning: " + ("no face seen" if face is None else f"the likest face greeted today {score:.2f} of {len(self.people)}")
            + (": greeted already" if known else ": a hello"))
        if known:
            who.seen(look, face, now)
            return False
        if face is not None:
            self.people.append(reid.Person(look, face, now))
        return True


_arrivals = _Arrivals()
_arrive = lambda: False              # the staff's morning greeting may be said now (on the charger, free); set by start()
_arrive_here = lambda: False         # this process says it (the API, or lumi.py while it runs); set by start()
_arriving_now = {"t": 0.0, "on": False}   # _arriving's last answer, kept ARRIVING_S
ARRIVING_S = 2.0


def _arriving():
    """The hour the staff come in (tasks/morning.py), greeted by this process: whatever the switches."""
    a = _arriving_now
    if time.time() - a["t"] > ARRIVING_S:
        a["on"] = bool(morning.arriving(datetime.datetime.now(), morning.settings()) and _arrive_here())
        a["t"] = time.time()
    return a["on"]


def _arrival_voice(now):
    """The staff come in (_arriving): a hello to each person once, one line for several at once; nothing to someone
    back again. Someone leaving gets the usual goodbye only with the switches on for it. The hand waves while it is said
    (owner, 2026-12-30): with the switches on as always (_st "hello"), else by _arrival_swings."""
    if _talking():
        return
    out = _door_take("out", now)
    if out:
        if _on() and _door_ok():
            if _bye(_lang(), now, n=len(out), events=out):
                _st["bye"], _st["held_at"] = (out[0]["bearing"], now), 0.0
                return
        else:
            _door_staff(out, "out", now)
    ins = _door_take("in", now)
    if not ins:
        return
    _door_staff(ins, "in", now)                  # remembered for the rest of the day
    _door_said["in"] = max(e["t"] for e in ins)
    new = [e for e in ins if _arrivals.new(e, now)]
    log(f"morning: {len(ins)} came in, {len(new)} not greeted yet today")
    if new:
        _say(morning.arrive_lines(datetime.datetime.fromtimestamp(now), len(new)), 1, True)
        if _on():
            _st["hello"], _st["held_at"] = (new[0]["bearing"], now), 0.0
            _mark_passed()
            _st["people_wave"] = _st["idle_at"] = now
        else:
            _bg(_arrival_swings, new[0]["bearing"], now)


ARRIVAL_WAIT_S = 7.0                 # s after the hello the hand still waits for the one coming in to be past the arm


def _arrival_hold():
    """Why the hand must not swing for someone coming in now, None when it may."""
    if _someone_within(IDLE_CLEAR_M):
        return f"someone within {IDLE_CLEAR_M} m of the arm"
    return None if _arrive() else "not free on the charger"


def _arrival_swings(bearing, now):
    """The hand waves to the staff coming in while the hello is said, the switches off: GREET_SWINGS, more while Lumi
    still speaks. Only on the charger with nothing else running (_arrive, asked before every swing), the hand up already
    (no way up beside someone passing) and nobody within IDLE_CLEAR_M: the hand waits up to ARRIVAL_WAIT_S for them to be
    past and waves then (12-31: 3 of 8 got no wave or one swing, they pass close by). After a STOP or a failed swing the words only for
    the rest of the day; a stop for someone really close (_too_close) holds only for that wave."""
    if _st.get("no_arrival_wave") == door_lines.day(now) or _busy.is_set():
        return
    n, most, done, swinging = 0, _talk_swings(), threading.Event(), threading.Event()

    def guard():
        while not done.wait(0.1):
            if swinging.is_set() and _too_close():
                log("morning: a person is too close - STOP arm")
                _st["close_stop"] = time.time()
                motion.stop()
                return
    _busy.set()
    try:
        if arm_route.where() not in (wave.START, wave.SWING):
            log("morning: the hand is not up, only words")
            return
        threading.Thread(target=guard, daemon=True).start()
        _head_to(bearing)
        end, told = time.time() + ARRIVAL_WAIT_S, None
        while n < GREET_SWINGS or _talking() and n < most:
            if _on():                                    # a switch came on: the usual greeting has the arm
                break
            why = _arrival_hold()
            if why:
                if why != told:
                    log(f"morning: {why}: the hand waits")
                    told = why
                if time.time() >= end:
                    log(f"morning: {why}: no more swings, {n} made")
                    break
                time.sleep(0.2)
                continue
            n += 1
            swinging.set()
            try:
                _swing()
            finally:
                swinging.clear()
    except Exception as e:
        log(f"morning: the wave ended: {e!r}")
        if time.time() - _st.get("close_stop", 0.0) > 3.0:
            _st["no_arrival_wave"] = door_lines.day(now)
    finally:
        done.set()
        _head_home()
        _busy.clear()


_voice_lock = threading.Lock()       # one _door_voice at a time: step's and _voice_run's


def _door_voice_once(now):
    """_door_voice unless the other thread is in it now."""
    if not _voice_lock.acquire(blocking=False):
        return
    try:
        _door_voice(now)
    finally:
        _voice_lock.release()


def _voice_run(stop=None):
    """The door's words in their own thread (live, 2026-12-17): step is held up for many seconds by the swings to
    someone (_held_swings goes on while a line is said, IDLE_SWINGS after it) and by waist turns, and the arrivals and
    leaves noted meanwhile came late or were dropped ("too late to see off"). Only when one waits (cheap otherwise:
    _door_ok asks the base). `stop`: an Event that ends it (tests)."""
    while stop is None or not stop.is_set():
        time.sleep(VOICE_EVERY_S)
        try:
            if _on is not None and (_on() or _arriving()) and any(not e["said"] for e in _door_events):
                _door_voice_once(time.time())
        except Exception as e:           # never the arm's stop (_stopped): only words here
            log(f"door voice: {e!r}")


def _task_running():
    """A task has the arm now (a flower run, a fetch): the door's words would disturb it, a log line only."""
    try:
        from manipulation import flower
        from tasks import fetch
        return flower._running.is_set() or fetch._busy()
    except Exception:
        return False


def step(now):
    """One look at what to do now (_run calls it every 50 ms)."""
    st = _st
    if not _on():
        if st["up"]:
            _down(lower=False)           # owner 2026-11-19: switched off (or an API restart), the arm stays where it is
        st["up"] = st["held"] = False
        _arm_stopped()                   # Wave and Welcome both off: an arm stop is forgotten here (live, 2026-12-17:
        return                           # only looked at while on, it was never forgotten and no wave was answered)
    _door_voice_once(now)                # the door's words, whatever the arm does (_voice_run too, while this
                                         # step is held up by swings or a waist turn)
    if _arm_stopped():                   # after a stop of the arm: the words only
        st["up"] = st["held"] = False
        return
    if now - st["free_at"] > FREE_EVERY_S:
        st["free"], st["free_at"] = _free(), now
    if not st["free"]:                   # the assistant or a task has the robot: it takes the arm from here
        st["up"] = st["held"] = False
        _busy.clear()
        return
    if not st["up"] and now - st["home_at"] >= HOME_CHECK_S:
        st["home_at"] = now
        _back_to_start(now)
    w = _waver()
    new = bool(w) and now - st["last_wave"] > NEW_WAVE_S
    if new:
        st["lang"], st["next_joke"] = _lang(), now + GENTLE_AFTER_S
        st["owed"] = GREET_SWINGS        # the hand up already: this many swings even if they stop sooner
    if w:
        st["last_wave"] = now
        st["held"] = False               # facing them now: after _hold_s() the waist goes back to its rest (held again)
    if not st["up"]:
        if w and now > st["refused_until"]:
            t0 = time.time()
            st["up"] = _greet(w, st["lang"])
            st["engaged"] = now + time.time() - t0      # the hold counts from the end of the greeting and the turn
            st["owed"] = 0               # _greet swung them
            if not st["up"]:
                st["refused_until"] = now + REFUSED_S
        elif not w and now > st["refused_until"] and now - st["raise_at"] >= IDLE_RETRY_S and _welcome():
            st["raise_at"] = now                 # Welcome: the hand up at once, whatever the pose (owner, 2026-11-16)
            if not _idle_wave():
                st["refused_until"] = now + REFUSED_S
        elif not w and st["waist_out"] and now > st["refused_until"]:
            from tasks import fetch
            fetch._stop.clear()
            st["waist_out"] = not fetch._waist_to(_rest(), in_place=True)
            st["refused_until"] = now + REFUSED_S
    elif w or st["owed"] > 0 or now - st["last_wave"] <= WAVE_GAP_S:   # waving on: the swings back to back; they
        if w and new:                                                     # stopped: the swings owed still run
            log(f"someone waves anew at {w[0]:+.0f} deg, {w[1]:.1f} m")   # who started it (live, 2026-12-17)
            _say(_greeting(w), st["lang"], _home(), w[0])                 # a new episode: "안녕하세요..." again
        elif w and now > st["next_joke"] and not _talking() and time.time() - _spoke["end"] >= GENTLE_QUIET_S:
            _say([wave_lines.gentle_line(talk=_talk())], st["lang"], _home())   # no second hello: now and then a
            st["next_joke"] = now + GENTLE_EVERY_S                              # gentle word (owner, 2026-12-17)
        if w and abs(w[0]) > WAIST_FOLLOW_DEG and now > st["follow_at"]:
            st["follow_at"] = now + FOLLOW_EVERY_S
            t0 = time.time()
            _settle()
            _face(w[0])                  # they moved: the waist turns to them again, between two swings
            st["engaged"] = now + time.time() - t0      # the cameras barely see a wave while the body turns: the hold
                                                         # counts from the turn's end (live, 2026-12-17)
        elif w:
            _head_to(w[0])
        if now > st["swing_at"]:
            st["swing_at"] = now + SWING_POLL_S
            if not _swing_on(now):
                st["up"] = False         # someone moved the arm: the next wave starts from where it is
    elif st["held"]:                     # held up (Welcome): someone new at home, keep alive on the charger
        if now - st["held_at"] >= IDLE_RETRY_S:
            st["held_at"] = now
            if arm_route.where() not in (wave.START, wave.SWING):
                st["up"] = st["held"] = False    # an order moved the arm meanwhile (Welcome raises it again)
            elif st["hello"] is not None and _door_ok():               # the door's welcome was said (_door_voice):
                (b, t), st["hello"] = st["hello"], None             # the swings to them while it is said, only
                if now - t <= DOOR_FRESH_S and not _someone_within(IDLE_CLEAR_M):   # with nobody by the arm
                    _held_swings(b, _door_ok, now, _spoke["asked"])
                    st["people_wave"] = st["idle_at"] = now
            elif st["bye"] is not None and _door_ok():                 # the goodbye was said (above): the swings to
                (b, t), st["bye"] = st["bye"], None                 # the one who left, like the hello's
                if now - t <= DOOR_FRESH_S and not _someone_within(IDLE_CLEAR_M):
                    _held_swings(b, _door_ok, now)
                    st["people_wave"] = st["idle_at"] = now
            elif _home() and not _door_coming(now) and (p := _room_person(now)) is not None:   # someone in the room comes toward
                log(f"Welcome: someone in the room at {p[0]:+.0f} deg, {p[1]:.1f} m comes my way: hello")   # Lumi
                # a hello, the introduction, an offer to help: never the door's welcome (owner, 2026-12-11); the
                # swings only with nobody by the arm
                _say([wave_lines.room_line(talk=_talk())], _lang(), True, p[0])
                if not _someone_within(IDLE_CLEAR_M):
                    _held_swings(p[0], _home, now, _spoke["asked"])
                _mark_passed()
                st["people_wave"] = st["idle_at"] = now
            elif _roam_ok(now) and (p := _roamer(now)) is not None:   # someone looking around: a gentle word, no
                log(f"Welcome: someone looking around at {p[0]:+.0f} deg, {p[1]:.1f} m: a gentle word")   # swings
                if _say([wave_lines.roam_line(talk=_talk())], _lang(), True, p[0]):
                    st["roam_at"] = now
                    _mark_passed()       # everyone in range heard it: each once (ROOM_GONE_S)
            elif st["head_out"] and (_home() or _door_ok()) and (
                    now - st["head_out"] >= (st["head_hold"] or _hold_s()) or
                    now - st["head_out"] >= min(HEAD_BACK_GONE_S, st["head_hold"] or _hold_s()) and _nobody_seen(now)):
                st["head_out"] = st["head_hold"] = 0.0   # they left, or the hold is over: the waist (when turned) and the
                _busy.set()                      # head back toward the door
                try:
                    if _back_to_door():
                        log("Welcome: back toward the door")
                finally:
                    _busy.clear()
            elif KEEP_ALIVE and _idle() and now - max(st["last_wave"], st["people_wave"]) >= KEEP_QUIET_S and \
                    now - st["idle_at"] >= IDLE_WAVE_EVERY_S and not _someone_within(IDLE_CLEAR_M):
                b = _nearest_any()
                log(f"keep alive at home: a wave toward {0.0 if b is None else b:+.0f} deg")
                _held_swings(0.0 if b is None else b, _idle, now)
                st["idle_at"] = now
    elif now - max(st["last_wave"], st["engaged"]) > _hold_s() and not _talking() and not invite(now)["until"]:
        # nothing more with them (no wave, no turn to them, no line being said, no reply window: owner, 2026-12-17):
        # the hand stays up (owner), the waist to its rest
        _rest_waist()
        st["held"], st["idle_at"], st["held_at"] = True, now - IDLE_WAVE_EVERY_S, 0.0   # swings due at once


def _back_to_start(now):
    """Wave on, the robot free, the hand not up: an empty arm left anywhere else (after a task, a pose, a jog) goes
    back up to wave.START once it has stood still RETURN_AFTER_S, along the checked pose graph (owner, 2026-11-19:
    with Wave on the arm waits in wave_start; never at rest unless asked)."""
    from tasks import fetch
    try:                                 # a read that fails only puts the next look off, never the greeting
        if fetch.state().get("holding") or fetch._busy():
            return
        j = motion.joints()
    except Exception:
        return
    if not any(j):                       # a switched-off arm reads all 0
        return
    last = _st["home_j"]
    if last is None or max(abs(a - b) for a, b in zip(j, last)) > STILL_DEG:
        _st["home_j"], _st["home_still"] = j, now
        return
    if now - _st["home_still"] < RETURN_AFTER_S:
        return
    if arm_route.where(j) in (wave.START, wave.SWING):
        _st.update(up=True, held=True, held_at=now)
        return
    log(f"Wave on: the arm back to {wave.START}")
    _busy.set()
    try:
        arm_route.goto(wave.START, speed=DOWN_SPEED)
        _st.update(up=True, held=True, held_at=now)
    except Exception as e:
        log(f"arm not back to {wave.START}: {e.args[0] if e.args else e!r}")
        _st["home_still"] = now + RETRY_HOME_S - RETURN_AFTER_S   # tried again after RETRY_HOME_S, not every check
    finally:
        _busy.clear()
        _st["home_j"] = None


def _stopped(e):
    """A stop or a failure of the arm: the arm never moves again by itself (ARM_STOP_PATH, for both processes) until
    Wave and Welcome are both switched off; the door's words go on (the switches stay on)."""
    kind = stop_kind(e, time.time() - _st.get("close_stop", 0) < 3)
    log(f"stopped ({e!r}) - " + ("no more arm moves until Wave and Welcome are switched off and on" if kind == "stop"
                                 else "the arm waves again once nobody is near") + "; the voice goes on")
    _busy.clear()
    _st["up"] = _st["held"] = False
    try:
        ARM_STOP_PATH.write_text(f"{time.time():.1f} {kind}")
    except OSError as e2:
        log(f"arm stop not written ({e2!r}): switched off instead")
        _off()
    _say(wave_lines.STOPPED, _st["lang"])


def _arm_stopped():
    """The arm stopped (_stopped) and Wave and Welcome were not both switched off since: no arm or waist move. Both
    seen off (MODES_PATH, written by api/server.py): the stop is forgotten."""
    if not ARM_STOP_PATH.exists():
        return False
    try:
        m = json.loads(MODES_PATH.read_text())
    except (OSError, ValueError):
        m = {}
    if not (m.get("wave_greet") or m.get("welcome")):
        ARM_STOP_PATH.unlink(missing_ok=True)
        log("Wave and Welcome were switched off: the arm may wave again")
        return False
    return not _close_stop_over()


def stop_kind(e, close=False):
    """How a stop of the arm clears: "stop" (a STOP: the app's button or an order; only the switches), "close" (a
    person came too close) or "auto" (the controller's safety stop or a failed move): both clear by themselves."""
    if close:
        return "close"
    from tasks.fetch import Stopped
    if isinstance(e, Stopped) or (isinstance(e, motion.MotionError) and e.args == ("stopped",)):
        return "stop"
    return "auto"


_near = {"at": 0.0, "checked": 0.0}      # a person last seen within IDLE_CLEAR_M after a stop; the arm last looked at
_enabled = []                            # when the servos were switched back on by themselves (AUTO_ENABLE_WINDOW_S)


def _arm_ready(now):
    """The arm can wave again: powered, its servos on (switched on here when only they are off, AUTO_ENABLE_MAX in
    AUTO_ENABLE_WINDOW_S) and no protective or emergency stop. False while it is not, or after too many."""
    try:
        st = arm.cmd("get_robot_state")
        if not st.get("power"):
            return False                 # power off: someone switched it off, never switched on here
        if not st.get("enable"):
            _enabled[:] = [t for t in _enabled if now - t < AUTO_ENABLE_WINDOW_S]
            if len(_enabled) >= AUTO_ENABLE_MAX:
                return False
            _enabled.append(now)
            log("the controller had switched the arm's servos off (a safety stop): switching them on again")
            arm.cmd("enable_robot")
            return False                 # looked at again on the next check
        d = arm.cmd("get_data")
        return not (d.get("protective_stop") or d.get("emergency_stop"))
    except Exception as e2:
        log(f"arm state not read after a stop ({e2!r})")
        return False


def _close_stop_over(now=None):
    """A stop that clears by itself (ARM_STOP_PATH says "close" or "auto") with nobody within IDLE_CLEAR_M for
    ARM_STOP_CLEAR_S since and the arm ready (_arm_ready): the stop is forgotten (the file removed). A STOP stays
    until the switches."""
    now = time.time() if now is None else now
    try:
        parts = ARM_STOP_PATH.read_text().split()
        since, kind = float(parts[0]), (parts[1:] or ["stop"])[0]
    except (OSError, ValueError, IndexError):
        return False
    if kind not in ("close", "auto"):
        return False
    if _someone_within(IDLE_CLEAR_M):
        _near["at"] = now
    if now - max(since, _near["at"]) < ARM_STOP_CLEAR_S or now - _near["checked"] < ARM_CHECK_S:
        return False
    _near["checked"] = now
    if not _arm_ready(now):
        return False
    ARM_STOP_PATH.unlink(missing_ok=True)
    log(f"nobody near for {ARM_STOP_CLEAR_S:.0f} s after a stop ({kind}) and the arm is ready: it may wave again")
    return True


def _run():
    try:                                 # the hand left up (an API restart mid-wave): held after HOLD_S
        if arm_route.where() in (wave.START, wave.SWING):
            _st.update(up=True, last_wave=time.time())
    except Exception as e:
        log(f"arm not read at start: {e!r}")
    while True:
        time.sleep(0.05)
        _tick(time.time())


def _tick(now):
    """One step; a stop or a failure of the arm switches the greeting off, no answer from a device does not."""
    try:
        step(now)
    except OSError as e:                 # ConnectionError too: the switch stays on
        log(f"no answer ({e!r}), trying again in {LINK_RETRY_S:.0f} s")
        _busy.clear()
        time.sleep(LINK_RETRY_S)
    except Exception as e:
        _stopped(e)


def up():
    """The hand is up for a greeting (or was, when someone else took the robot meanwhile)."""
    return _st["up"]


def _quiet(wait_s):
    """The way up and the swings sent without waiting end first (at most `wait_s` for the way up)."""
    end = time.time() + wait_s
    while _busy.is_set() and time.time() < end:
        time.sleep(0.05)
    if _st["swing_end"] > time.time() - SWING_S:
        _settle()
        _st["swing_end"] = 0.0


def front_hand_up(wait_s=10.0):
    """Before a drive with the switch on and the hand up (lumi.waist_home): the swings end and the waist turns to the
    front with the hand kept up, as _down turns it (owner, 2026-11-07: not down and up again). True when it did."""
    if _on is None or not _on() or _arm_stopped():
        return False
    _quiet(wait_s)
    if arm_route.where() not in arm_route.WAVE_POSES:
        return False
    from tasks import fetch
    fetch._stop.clear()
    return fetch._waist_to(0.0, in_place=True)


def lower(wait_s=10.0, speed=None):
    """A drive or a turn takes the robot (lumi.waist_home): the way up and the queued swings end, then a hand left in
    a wave pose comes down to look, the waist to the front. Never driven with the hand up. Nothing when the greeting
    does not run in this process (start() not called)."""
    if _on is None:
        return
    _quiet(wait_s)
    _st["up"] = arm_route.where() in arm_route.WAVE_POSES
    if _st["up"]:
        from tasks import fetch
        _down(0.0, fetch.drive_arm(), speed)   # a drive follows: the waist to the front, the arm to its drive pose
    _st["up"] = _st["held"] = False


def start(on, free, off, free_every=FREE_EVERY_S, rest=None, rest_arm=None, idle=None, talk=None, welcome=None,
          home=None, drive_on=None, lang=None, at_dock=None,
          door_home=None, chat=None, arrive=None, arrive_here=None):
    """`on()`: the switch is on; `free()`: nothing else has the robot (asked every `free_every` s); `off()`: turn the
    switch off; `rest()`: the waist's angle when the hand is down (the front unless given); `rest_arm()`: the arm's
    pose then (arm_route.rest_pose unless given); `idle()`: nothing asked for a while, a wave every IDLE_WAVE_EVERY_S
    (never unless given); `talk()`: the greeting may speak (always unless given); `welcome()`: the hand up and held;
    `home()`: wave at someone new (both never unless given); `drive_on()`: the hand up on drives (`on` unless given);
    `lang()`: 0 English / 1 Korean to greet in (Korean unless given); `at_dock()`: on the charger facing the door, the
    head rests toward DOOR (never unless given); `door_home()`: the door's hello and goodbye (`home` unless given);
    `chat()`: Lumi is in its own conversation, someone coming in gets a short word between its sentences (docked with
    Welcome on and not door_home, unless given); `arrive()`: the staff's morning greeting may be said now, `arrive_here()`:
    by this process (both never unless given)."""
    global _arrive, _arrive_here
    _arrive, _arrive_here = arrive or _arrive, arrive_here or _arrive_here
    global _on, _free, _off, FREE_EVERY_S, _rest, _rest_arm, _idle, _talk, _welcome, _home
    global _drive_on, _lang, _at_dock, _door_home, _chat
    _lang, _at_dock, _door_home, _chat = lang or _lang, at_dock or _at_dock, door_home, chat or _chat
    _welcome, _home, _drive_on = welcome or _welcome, home or _home, drive_on or _drive_on
    _on, _free, _off, FREE_EVERY_S = on, free, off, free_every
    _rest, _rest_arm, _idle, _talk = rest or _rest, rest_arm or _rest_arm, idle or _idle, talk or _talk
    for cam in CAMERAS:
        threading.Thread(target=_watch, args=(cam,), daemon=True).start()
    threading.Thread(target=_run, daemon=True).start()
    threading.Thread(target=_voice_run, daemon=True).start()

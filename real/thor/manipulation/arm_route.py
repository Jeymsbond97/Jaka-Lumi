"""The arm moves between named poses only by joint moves between taught poses, every joint move checked before
anything moves.

    give_pre - give - carry - look - wave_out - wave_start - wave       (EDGES: the moves run live first)
                               |
                             ready

`look` is where every arm action starts (picks and puts go out from it and come back to it, skills.py). With an empty
hand the arm goes from pose to pose by the route of least joint travel (each move its largest joint turn plus
STOP_DEG for the stop), any two poses one joint move apart when that move passes the checks below (all but NO_EDGES;
on equal travel the EDGES first): from wave_start straight to give, from give straight to look. With something in
the hand only the EDGES (fetch runs them as straight lines, the cup upright) and never a wave pose (WAVE_POSES). An
arm at no pose (after free
drive, after a stop half way) joins the graph by one checked joint move to a pose of it, the nearest first; when no
such move passes, first straight up by UP_MM (a joint move to the IK pose above, checked the same way), then the
join. When neither passes and the wrist is turned over against the taught poses (J5's sign flipped, J4 / J6 half a
turn off: a straight move that ended on the other IK branch, free drive), it first turns back where it is (flip):
FLIP_STEPS joint moves, J4 and J6 against each other, J5 through 0, J1-J3 holding the grasp point, each checked as
every move is (the cup upright). Joins further than JOIN_DEG run at HOLD_SPEED. Only when nothing passes, nothing
moves and Lumi asks for the arm to be brought near `look` by hand. A task's own
way back from the table (`leaf`: it went out from `look` along a checked plan) goes straight to its target.

Each joint move is checked at PATH_POINTS points (kine_forward): joint limits, no joint turning further than
motion.MAX_TRAVEL, the gripper (flange -> grasp point -> finger tips) at least HEAD_CLEAR_MM from the head's turning
centre (vision/head_cam.py), every arm link (elbow, wrist; offline kinematics) at least LINK_HEAD_CLEAR_MM from it,
never more than skills.PATH_SAG_MM below both ends, and with something in the hand the
cup's lean at most skills.MAX_TILT_DEG. Refusals are RouteError with the reason in English and Korean.

A route runs one move at a time (motion.move_path): each to a full stop and SETTLE_S standing, then the next; SPEED
with an empty hand, HOLD_SPEED with something in it.

With an empty hand and `give_pre` taught, every way to `give` ends give_pre -> give: the route goes to `give_pre`
(never through `give`), stands there, and the last move into `give` runs at GIVE_SPEED. Without `give_pre` the route
to `give` is the plain cheapest one. With something in the hand `give_pre` is not used (fetch's straight moves).

Cobo π programs start only from `look` (start_program); hand_shaking.jks never (it hit the head, 2026-10-21).

    python manipulation/arm_route.py check [pose]    # the route from here to pose (default look), checked; moves nothing
    python manipulation/arm_route.py goto <pose>     # go there along the route (SPEED; the owner at the STOP)

Teach a pose (arm moved by hand in Cobo π first): python robot/motion.py teach give_pre (then teach give)
"""
import functools
import math
import collections
import heapq
import sys
import time

import numpy as np

from manipulation import skills
from robot import arm, gripper, kinematics, motion
from vision import calib, head_cam

HOME = "look"                        # every arm action starts here
REST = "rest"                        # the empty arm rests and drives here (owner, 2026-11-04): after "thanks", "fold",
                                     # a wave, and before every drive or turn; a held cup still drives in look
GIVE = "give"                        # the hand held out to a person
GIVE_PRE = "give_pre"                # one step before GIVE: an empty-hand way to GIVE always ends GIVE_PRE -> GIVE
LOW_OUT = ("ready", "give", "give_pre", "rest")   # low, or held out in front: an empty hand goes there when sent there and
                                     # leaves from there, never through them on its way to another pose (owner, 12-29:
                                     # by the shelf or a table it swung down and out on the way to look or wave)
GIVE_SPEED = "route"                 # motion.JOINT_SPEED of the last move, GIVE_PRE -> GIVE
EDGES = (("give_pre", "give"), ("give", "carry"), ("carry", "look"), ("look", "wave_out"), ("wave_out", "wave_start"),
         ("wave_start", "wave"), ("look", "ready"), ("look", "bag"), ("carry", "bag"),
         ("rest", "look"), ("rest", "bag"), ("rest", "give_pre"))   # the moves with something in
                                                      # the hand (both ways)
WAVE_POSES = ("wave_out", "wave_start", "wave")       # never with something in the hand (the cup would tip)
NO_EDGES = {frozenset(("look", "wave_start")),       # never one joint move: passes 267 mm from the head (the wave
            *(frozenset(("give", w)) for w in ("wave_out", "wave_start", "wave")),   # goes up and down through
            *(frozenset((p, w)) for p in ("rest", "give_pre") for w in ("wave_start", "wave"))}   # wave_out, 309 mm);
                                                      # give and the wave poses through give_pre; rest and give_pre
                                                      # (110 deg moves) through wave_out too
STOP_DEG = 10.0                      # deg of joint travel one more stop on a route costs (SETTLE_S, slowing down and
                                     # starting again; an estimate, it only weighs routes against each other)
SPEED = "route"                      # motion.JOINT_SPEED of the moves along the graph, empty hand
HOLD_SPEED = "slow"                  # ... with something in the hand
AT_POSE_DEG = 3.0                    # deg; the arm is at a pose when every joint is this close (where, programs)
EXACT_DEG = 1.0                      # deg; further than this from the nearest pose a route first goes to it
SAVED_OUT = {"shop_look": "shop_carry"}   # an app pose left first by a joint move to this app pose (owner 12-23: out
                                     # of shop_look by ready or look the hand swung forward into what stood in front;
                                     # shop_carry lifts it straight up over the base)
SAVED_VIA = {"shop_look": HOME,      # an app pose entered and left through this graph pose: shop_look from look (owner
             "shop_carry": HOME}     # 12-22: leaving it by ready, 109 deg in one move, was rough); shop_carry is look
                                     # with the wrist turned (owner 12-23: by the shelf never down to rest or ready)
SAVED_IN = {"shop_look": "shop_carry"}   # an app pose entered last from this app pose: down to shop_look by shop_carry,
                                     # as it leaves (owner 12-23)
LIFT_VIA = ("shop_carry", "wave")    # an empty hand goes between this app pose and the raised poses (wave, wave_start) by
                                     # this wave pose, not by look: the wrist turns on the way up (owner 12-29: at look
                                     # only the gripper turned and it took time). 87 deg, not 165; 253 mm from the head,
                                     # as by look (shop_carry -> wave_start in one move: 221, refused)
STRETCH_MM = 60.0                    # mm the hand may reach further out than where it is and where it goes, on a way
                                     # from no known pose (owner 12-29: put by the shelf by hand and sent to shop_look it
                                     # joined by give, the hand held out: 757 mm out, the shelf's front at 650-680)
OUT_MM = 400.0                       # mm; the hand further out than this is out in front (look 316, rest 341, ready 625)
STRETCH_COST = 10.0                  # a mm further out than the ends counts as this many mm travelled out in front
BACK_MM = ((100.0, 0.0), (100.0, 100.0), (180.0, 60.0), (180.0, 160.0), (0.0, 100.0))   # (in toward the base, up) mm tried
                                     # first from no known pose: the hand drawn in and up as a person would, then on
NEAR_STRETCH_MM = 10.0                # an arm near a pose joins it when that reaches no further out than this
TIP_MM = 245.0                       # mm from the flange to the fingertips (owner measured, 12-28)
in_the_way = None                    # set by the API: f(joints of a way) -> why it must not run (a shelf in front), None
JOIN_DEG = 20.0                      # deg; an arm at no pose this close to one (every joint) joins it at the route speed
UP_MM = (100.0, 200.0)               # mm straight up tried before a join when no direct join passes
FLIP_STEPS = 4                       # joint moves turning a turned-over wrist back (flip): 45 deg of J4 / J6 each.
                                     # Offline, from the live stuck pose: 3 let the gripper dip 28 mm, 4 kept it within 16
BODY_MIN_MM = 20.0                   # mm every arm part keeps from Lumi's own body on a joint move (shop_look itself 42, a pick
                                     # at the near left 29)
BODY_OUT_MM = 5.0                    # an arm nearer than that already may come this much nearer on its way out
HOLD_MM = 0.5                        # mm; flip: the grasp point is held where it was this closely at each step
HOLD_STEPS = 20                      # ... Newton steps on J1-J3 at most (offline, the live stuck pose: 7)
PATH_POINTS = 21                     # points checked (kine_forward) on every joint move
HEAD_CLEAR_MM = 245.0                # mm the gripper keeps from the head's turning centre (was 250: the taught
                                     # wave_start -> wave_out passes 249.6 and the arm could not leave wave_start,
                                     # owner 2026-11-23). Estimate: the head camera
                                     # is 102 mm from it, the head's size is not measured. `look` keeps 327 mm
LINK_HEAD_CLEAR_MM = 220.0           # mm every arm link keeps from the head's turning centre. Estimate below the taught
                                     # graph's least (267 mm at `wave`, live); the head's size is not measured
NEVER_RUN = ("hand_shaking.jks",)    # Cobo π programs not started any more

# Why the arm does not move, (English, Korean)
UNKNOWN = ("My arm is in a position I don't know, so I won't move it. Please bring it near its look pose by hand.",
           "팔이 모르는 자세라서 움직이지 않을게요. 손으로 팔을 기본 자세 가까이 옮겨 주세요.")
NOT_TAUGHT = ("I haven't learned that arm pose yet.", "그 팔 자세는 아직 배우지 못했어요.")
BLOCKED = ("I can't move my arm there safely.", "팔을 거기로 안전하게 움직일 수 없어요.")
NEAR_HEAD = ("That would bring my hand too close to my head, so I won't move my arm.",
             "손이 머리에 너무 가까워져서 팔을 움직이지 않을게요.")
SPILL = ("I can't move my arm there without spilling it.", "쏟지 않고는 팔을 거기로 움직일 수 없어요.")
UNSURE = ("I can't check my arm right now, so I won't move it.", "지금 팔 상태를 확인할 수 없어서 움직이지 않을게요.")
NOT_AT_LOOK = ("My arm has to be in its look pose first.", "먼저 팔이 기본 자세에 있어야 해요.")
OFF = ("Please enable my arm first.", "먼저 제 팔을 켜 주세요.")   # not powered / enabled in Cobo π (joints read 0)
STRETCHED = ("I can't get there without stretching my arm out. Please pull my hand back and up a little by hand.",
             "팔을 앞으로 뻗지 않고는 갈 수 없어요. 손을 조금 뒤로, 위로 옮겨 주세요.")
BY_SHELF = ("My hand is too close to the shelf. Please pull it straight back by hand first.",
            "손이 선반에 너무 가까워요. 먼저 손을 뒤로 똑바로 빼 주세요.")
RETIRED = ("I don't use that arm program any more.", "그 팔 프로그램은 이제 쓰지 않아요.")


class RouteError(skills.SkillError):
    """args: (English, Korean) reason. Nothing was sent to the arm."""


def log(*a):
    skills.log(*a)


def _r(j):
    return [round(v, 1) for v in j]


def _deg(now, pose):
    """Largest joint difference (deg) between `now` and `pose` as move_joints would reach it."""
    return max(abs(a - b) for a, b in zip(motion.nearest(pose, now), now))


def graph(holding=False, skip=()):
    """{pose: joints} of the graph's taught poses but `skip` (`holding`: without WAVE_POSES and GIVE_PRE)."""
    p = motion.poses()
    return {n: p[n] for e in EDGES for n in e
            if n in p and n not in skip and not (holding and n in WAVE_POSES + (GIVE_PRE,))}


def rest_pose(holding=False):
    """REST for an empty hand when it is taught, else HOME (also with something in the hand)."""
    return REST if not holding and REST in motion.poses() else HOME


def where(now=None):
    """The graph pose the arm is at (every joint within AT_POSE_DEG), else None."""
    now = skills._joints() if now is None else now
    d = {n: _deg(now, j) for n, j in graph().items()}
    best = min(d, key=lambda n: (d[n], n != HOME), default=None)
    return best if best is not None and d[best] <= AT_POSE_DEG else None


def _path(a, b, nodes):
    """Shortest list of poses a .. b along EDGES between `nodes`, None when there is none."""
    back, todo = {a: None}, collections.deque([a])
    while todo:
        n = todo.popleft()
        if n == b:
            out = []
            while n is not None:
                out.append(n)
                n = back[n]
            return out[::-1]
        for e in EDGES:
            for x, y in (e, e[::-1]):
                if x == n and y in nodes and y not in back:
                    back[y] = n
                    todo.append(y)
    return None


def _cheapest(a, b, nodes, ok):
    """Poses a .. b of least joint travel, one joint move between any two of `nodes` but NO_EDGES and the moves
    refused in `ok` ({frozenset pair: passed}); on equal travel fewer moves off EDGES. None when there is none."""
    listed = {frozenset(e) for e in EDGES}
    todo, done = [((0.0, 0), [a])], set()
    while todo:
        cost, path = heapq.heappop(todo)
        n = path[-1]
        if n == b:
            return path
        if n in done:
            continue
        done.add(n)
        for m in nodes:
            e = frozenset((n, m))
            if m not in done and e not in NO_EDGES and ok.get(e) is not False:
                heapq.heappush(todo, ((cost[0] + _deg(nodes[n], nodes[m]) + STOP_DEG, cost[1] + (e not in listed)),
                                      path + [m]))
    return None


def route(a, b, nodes, holding=False):
    """Poses a .. b. Holding: the fewest EDGES. Empty hand: _cheapest, each of its moves checked (check_moves) before
    it is taken, a refused one left out and the next cheapest tried. RouteError when there is no way: why the last
    move was refused, else NOT_TAUGHT."""
    if holding:
        path = _path(a, b, nodes)
        if path is None:
            log(f"arm route: no way from {a} to {b} among {', '.join(nodes)}")
            raise RouteError(*NOT_TAUGHT)
        return path
    nodes = {n: j for n, j in nodes.items() if n not in LOW_OUT or n in (a, b)}
    ok, why = {}, NOT_TAUGHT
    while True:
        path = _cheapest(a, b, nodes, ok)
        if path is None:
            log(f"arm route: no checked way from {a} to {b}")
            raise RouteError(*why)
        for x, y in zip(path, path[1:]):
            e = frozenset((x, y))
            if e not in ok:
                try:
                    check_moves(nodes[x], [nodes[y]])
                    ok[e] = True
                except RouteError as err:
                    if err.args == UNSURE:
                        raise
                    ok[e], why = False, err.args
                    break
        else:
            return path


def hops(now, target, leaf=False, holding=False, skip=()):
    """The poses the arm goes through from the joints `now` to `target`, in order (not the one it is at). `leaf`: the
    arm is out on the task's own checked way from look (above a table): when it is at no pose, straight to target.
    `skip`: poses the way must not pass."""
    if holding and target in WAVE_POSES + (GIVE_PRE,):          # GIVE_PRE is the empty hand's (the gripper reads holding)
        raise RouteError(*SPILL)
    nodes = graph(holding, skip)
    if target not in nodes:
        log(f"arm route: {target} is not taught (robot/motion.py teach {target})")
        raise RouteError(*NOT_TAUGHT)
    d = {n: _deg(now, j) for n, j in nodes.items()}
    start = min(d, key=lambda n: (d[n], n != HOME))
    if d[start] > JOIN_DEG:
        if leaf:
            return [target]
        if not any(now):                                    # a switched-off arm reads all joints 0
            log("arm route: the arm reads all 0: switched off")
            raise RouteError(*OFF)
        log(f"arm route: arm at {_r(now)}, {d[start]:.0f} deg from {start}, the nearest pose (joins within "
            f"{JOIN_DEG:.0f})")
        raise RouteError(*UNKNOWN)
    path = route(start, target, nodes, holding)
    return path if d[start] > EXACT_DEG else path[1:]


def _seg_dist(c, a, b):
    """mm from point c to the segment a-b."""
    ab = b - a
    t = min(1.0, max(0.0, float((c - a) @ ab) / float(ab @ ab))) if ab @ ab else 0.0
    return float(np.linalg.norm(c - (a + t * ab)))


def _gripper(c):
    """Flange, grasp point, finger tips (mm) and the flange rotation of the flange pose c [x, y, z, rx, ry, rz]."""
    R, f = calib.rpy_matrix(*c[3:]), np.array(c[:3], float)
    g = f + R @ skills.GRASP_OFFSET
    return f, g, g + R @ (skills.TIP_MM * skills.FINGER_DIR), R


def links(j):
    """Joint origins (mm, arm base frame) from the shoulder to the flange at joints j (offline kinematics)."""
    return [f[:3, 3] for f in kinematics.chain(j)[2:]]


def link_clearance(j0, j1, centre):
    """Smallest distance (mm) from `centre` to the arm's links at PATH_POINTS points of the joint move j0 -> j1."""
    j0, j1 = np.array(j0, float), np.array(j1, float)
    out = np.inf
    for k in range(PATH_POINTS):
        pts = links(list(j0 + (j1 - j0) * k / (PATH_POINTS - 1)))
        out = min([out] + [_seg_dist(centre, a, b) for a, b in zip(pts, pts[1:])])
    return out


def flange_clearance(c, centre):
    """Smallest distance (mm) from `centre` to the gripper at the flange pose c."""
    f, g, tip, _ = _gripper(c)
    return min(_seg_dist(centre, f, g), _seg_dist(centre, g, tip))


def profile(j0, j1, centre):
    """(least gripper distance to `centre` mm, lowest z mm of the gripper at the ends, lowest z on the way, largest
    lean deg of a held cup's axis) at PATH_POINTS points of the joint move j0 -> j1 (all joints together, a straight
    line in joint space)."""
    j0, j1 = np.array(j0, float), np.array(j1, float)
    axis = calib.rpy_matrix(*skills.GRASP_RPY).T @ [0.0, 0.0, 1.0]     # a held cup's axis in the flange frame
    clear, low, tilt = [], [], 0.0
    for k in range(PATH_POINTS):
        c = skills._ask("kine_forward", jointPosition=[float(v) for v in j0 + (j1 - j0) * k / (PATH_POINTS - 1)])
        f, g, tip, R = _gripper(c["cartPosition"])
        clear.append(flange_clearance(c["cartPosition"], centre))
        low.append(float(min(f[2], g[2], tip[2])))
        tilt = max(tilt, float(np.degrees(np.arccos(np.clip((R @ axis)[2], -1.0, 1.0)))))
    return min(clear), min(low[0], low[-1]), min(low), tilt


def move_problem(j0, j1, centre, holding=False):
    """Why the joint move j0 -> j1 must not run as (reason, log text), None if it may."""
    clear, ends, low, tilt = profile(j0, j1, centre)
    if clear < HEAD_CLEAR_MM:
        return NEAR_HEAD, f"the gripper comes {clear:.0f} mm from the head (needs {HEAD_CLEAR_MM:.0f})"
    arm_clear = link_clearance(j0, j1, centre)
    if arm_clear < LINK_HEAD_CLEAR_MM:
        return NEAR_HEAD, f"the arm comes {arm_clear:.0f} mm from the head (needs {LINK_HEAD_CLEAR_MM:.0f})"
    if low < ends - skills.PATH_SAG_MM:
        return BLOCKED, f"the gripper dips to z {low:.0f} mm"
    if holding and tilt > skills.MAX_TILT_DEG:
        return SPILL, f"the held cup would lean {tilt:.0f} deg"
    gap, need, what = body_gap(j0, j1)
    if gap < need:
        return BLOCKED, f"{what} {gap:.0f} mm away (needs {need:.0f})"
    return None


def body_gap(j0, j1):
    """(mm, mm needed, text): how near the arm comes to Lumi's own body on the joint move j0 -> j1. 12-29: from the table
    by the pose "in" the forearm passed 4 mm from the torso, the owner pressed STOP."""
    return _body_gap(tuple(round(float(v), 1) for v in j0), tuple(round(float(v), 1) for v in j1))


@functools.lru_cache(maxsize=4096)
def _body_gap(j0, j1):
    from manipulation import flower                  # the body model (imports this module)
    need = min(BODY_MIN_MM, flower.body_clearance(list(j0))[0] - BODY_OUT_MM)
    gap, part, body = flower.body_path(j0, j1, need=need)
    return gap, need, f"the arm ({part}) comes to my own body ({body})"


def check_moves(now, targets, holding=False, quiet=False):
    """Joint targets of the moves now -> targets[0] -> ..., as move_joints will turn them (J1 / J4 / J6 nearest),
    each checked. RouteError when one must not run."""
    centre = head_cam.head_centre()
    if centre is None:
        log("arm route: the head's place is not measured (vision/head_cam.py fit)")
        raise RouteError(*UNSURE)
    seq, prev, done = [], list(now), {}
    for t in targets:
        try:
            motion.check(t)
        except motion.MotionError as e:
            log(f"arm route: {e}")
            raise RouteError(*BLOCKED) from e
        t = motion.nearest(t, prev)
        if max(abs(a - b) for a, b in zip(t, prev)) > motion.MAX_TRAVEL:
            log(f"arm route: {_r(prev)} -> {_r(t)} turns a joint further than {motion.MAX_TRAVEL:.0f} deg")
            raise RouteError(*BLOCKED)
        key = frozenset((tuple(np.round(prev, 1)), tuple(np.round(t, 1))))
        if key not in done:                          # a move there and back (a wave's swings): checked once
            done[key] = move_problem(prev, t, centre, holding)
        if done[key]:
            if not quiet:
                log(f"arm route: {_r(prev)} -> {_r(t)} refused: {done[key][1]}")
            raise RouteError(*done[key][0])
        seq.append(t)
        prev = t
    return seq


def reach(j):
    """mm the hand (flange or fingertips) stands out from the arm's base axis at joints `j`."""
    f = skills._ask("kine_forward", jointPosition=[float(v) for v in j])["cartPosition"]
    tip = np.asarray(f[:3], float) + calib.rpy_matrix(*f[3:])[:, 2] * TIP_MM
    return float(max(math.hypot(f[0], f[1]), math.hypot(tip[0], tip[1])))


def stretch(js):
    """mm the hand reaches further out on the joint moves js[0] -> js[1] -> ... than at their first and last."""
    out = [reach(js[0])]
    for a, b in zip(js, js[1:]):
        a = np.array(a, float)
        b = np.array(motion.nearest(list(b), list(a)), float)
        out += [reach(a + (b - a) * k / 10) for k in range(1, 11)]
    return max(out) - max(out[0], out[-1])


def out_front(now, seq):
    """What a way from no known pose is weighed by: the mm the fingertips travel while out in front (OUT_MM), and
    STRETCH_COST for each mm further out than where it starts and ends. (12-29: sent to wave from low in front, the first
    way that passed went by ready, 625 mm out and low, before it rose.)"""
    pts, js = [], [list(now)] + [j for _, j in seq]
    for a, b in zip(js, js[1:]):
        a = np.array(a, float)
        b = np.array(motion.nearest(list(b), list(a)), float)
        for k in range(11):
            f = skills._ask("kine_forward", jointPosition=[float(v) for v in a + (b - a) * k / 10])["cartPosition"]
            pts.append(np.asarray(f[:3], float) + calib.rpy_matrix(*f[3:])[:, 2] * TIP_MM)
    pts = np.array(pts)
    far = np.hypot(pts[:, 0], pts[:, 1])
    moved = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    low = max(0.0, min(pts[0, 2], pts[-1, 2]) - pts[:, 2].min())     # down below both ends: onto a table's edge
    return float(moved[np.maximum(far[1:], far[:-1]) > OUT_MM].sum()
                 + STRETCH_COST * (low + max(0.0, far.max() - max(far[0], far[-1]))))


def way_refused(now, seq):
    """The RouteError words why the checked way `seq` from no known pose must not run (it stretches the arm out, or
    something known stands in it), None when it may."""
    js = [list(now)] + [j for _, j in seq]
    why = in_the_way(js) if in_the_way is not None else None
    if why is not None:
        log(f"arm route: not by {' -> '.join(n for n, _ in seq)}: {why}")
        return BY_SHELF
    far = stretch(js)
    if far > STRETCH_MM:
        log(f"arm route: not by {' -> '.join(n for n, _ in seq)}: the hand would reach {far:.0f} mm further out")
        return STRETCHED
    return None


def _up(now, mm):
    """Joints with the flange `mm` straight above where it is at `now` (same orientation), None without an IK answer."""
    c = skills._ask("kine_forward", jointPosition=[float(v) for v in now])["cartPosition"]
    r = skills._ask("kine_inverse", jointPosition=[float(v) for v in now], cartPosition=[c[0], c[1], c[2] + mm, *c[3:]])
    return r.get("jointPosition")


def _drawn_in(now, back, up):
    """Joints with the flange `back` mm nearer the base's axis and `up` mm higher (same orientation), None without an IK
    answer or when it is no small move of the joints (another arm shape)."""
    c = skills._ask("kine_forward", jointPosition=[float(v) for v in now])["cartPosition"]
    far = math.hypot(c[0], c[1])
    if far - back < 150.0:
        return None
    k = (far - back) / far
    j = skills._ask("kine_inverse", jointPosition=[float(v) for v in now],
                    cartPosition=[c[0] * k, c[1] * k, c[2] + up, *c[3:]]).get("jointPosition")
    return j if j and _deg(now, j) <= 60.0 else None


FOLDS = [(a, b, c) for a in (0.0, 15.0, 30.0) for b in (0.0, -25.0, -50.0, -75.0) for c in (0.0, 25.0, -25.0) if (a, b) != (0.0, 0.0)]
                                     # deg on J2, J3 (the elbow bent) and J5: other ways to draw the hand in
FOLDS_KEPT = 4


def _starts_in(now):
    """Joints with the hand drawn in (and up) from `now`, to go on from: by _drawn_in, and by the elbow bent where that
    has no answer (J2 at its limit by the shelf, 12-29)."""
    out = [j for j in (_drawn_in(now, *b) for b in BACK_MM) if j]
    here, ways = _tip(now), []
    r0 = math.hypot(here[0], here[1])
    for a, b, c in FOLDS:
        j = [now[0], now[1] + a, now[2] + b, now[3], now[4] + c, now[5]]
        try:
            motion.check(j)
        except motion.MotionError:
            continue
        t = _tip(j)
        gain, up = r0 - math.hypot(t[0], t[1]), t[2] - here[2]
        if gain >= 40.0 and up >= -5.0:
            ways.append((gain + up, j))
    return out + [j for _, j in sorted(ways, key=lambda w: -w[0])[:FOLDS_KEPT]]


def _tip(j):
    f = skills._ask("kine_forward", jointPosition=[float(v) for v in j])["cartPosition"]
    return np.asarray(f[:3], float) + calib.rpy_matrix(*f[3:])[:, 2] * TIP_MM


def _grasp_point(j):
    return _gripper(skills._ask("kine_forward", jointPosition=[float(v) for v in j])["cartPosition"])[1]


def _hold(j, want):
    """`j` with J1-J3 turned (Newton steps on kine_forward) so the grasp point is at `want` (mm); None when it does not
    come within HOLD_MM in HOLD_STEPS."""
    j = np.array(j, float)
    for _ in range(HOLD_STEPS):
        g = _grasp_point(j)
        if np.linalg.norm(want - g) < HOLD_MM:
            return [float(v) for v in j]
        J = np.stack([(_grasp_point(j + 0.01 * np.eye(6)[i]) - g) / 0.01 for i in range(3)], 1)
        j[:3] += np.clip(np.linalg.lstsq(J, want - g, rcond=None)[0], -5.0, 5.0)
    return None


def flip(now):
    """Joints of the FLIP_STEPS joint moves that turn the wrist at `now` over where it is: J4 and J6 half a turn against
    each other (the same way round they would tumble a held cup), J5 through 0 to minus itself, J1-J3 holding the grasp
    point (_hold) on the way; the last one is `now`'s other wrist solution of the same flange pose. Either way round
    J4 turns, inside the joint limits; None when the grasp point can't be held."""
    g0 = _grasp_point(now)
    for s in (1.0, -1.0):
        end = [*now[:3], now[3] + 180.0 * s, -now[4], now[5] - 180.0 * s]
        if any(abs(v) > lim - motion.LIMIT_MARGIN for v, lim in zip(end, motion.LIMITS)):
            continue
        way = [_hold([a + (b - a) * k / FLIP_STEPS for a, b in zip(now, end)], g0) for k in range(1, FLIP_STEPS)]
        if None not in way:
            return way + [end]
    return None


def _saved_via(now):
    """The graph pose an arm standing at an app pose of SAVED_VIA leaves by, else None."""
    try:
        saved = motion.saved_poses()
    except Exception:
        return None
    for name, via in SAVED_VIA.items():
        if name in saved and _deg(now, saved[name]) <= JOIN_DEG:
            return via
    return None


def _saved_out(now):
    """(name, joints) of the app pose an arm standing at an app pose of SAVED_OUT leaves to first, else None."""
    try:
        saved = motion.saved_poses()
    except Exception:
        return None
    for name, out in SAVED_OUT.items():
        if name in saved and out in saved and _deg(now, saved[name]) <= JOIN_DEG:
            return out, saved[out]
    return None


def join(now, target, holding=False, skip=()):
    """[(pose, joints)] of a checked way from an arm at no pose of the graph to `target`: one joint move to a graph
    pose (the nearest first), then along the graph; else first straight up by UP_MM; else, with the wrist turned over
    (its other solution nearer the graph), first the wrist turned back where it is (flip). RouteError(UNKNOWN) when no
    way passes the checks; nothing moved."""
    nodes = graph(holding, skip)
    if not holding:
        nodes = {n: j for n, j in nodes.items() if n not in LOW_OUT or n == target}
    if target not in nodes:
        raise RouteError(*(SPILL if holding and target in WAVE_POSES else NOT_TAUGHT))
    near = lambda j: min(_deg(j, p) for p in nodes.values())

    def firsts():                                    # asked only when the one before found no way
        out = _saved_out(now)
        if out is not None:
            yield [out]                              # an app pose's own way out (SAVED_OUT) before all else
        yield []
        for mm in UP_MM:
            yield [("up", _up(now, mm))]
        over = flip(now)
        if over and near(over[-1]) < near(now):
            yield [("wrist", j) for j in over]
    worst, by_hand = UNKNOWN, not holding and target != GIVE and where(now) is None and _saved_out(now) is None
    if by_hand:                                      # put somewhere by hand: every way weighed, the best one taken
        starts = [[]]
        try:
            tuck = motion.saved_poses().get(SAVED_IN["shop_look"])
        except Exception:
            tuck = None
        if tuck is not None:                         # in over the base first, then up
            starts.append([(SAVED_IN["shop_look"], tuck)])
        starts += [[("in", j)] for j in _starts_in(now)]
        best = None
        for first in starts:
            for n in nodes if first in starts[:2] else [x for x in (target, HOME) if x in nodes]:
                try:
                    way = first + [(x, nodes[x]) for x in route(n, target, nodes, holding)]
                    seq = list(zip([x for x, _ in way], check_moves(now, [j for _, j in way], holding, quiet=True)))
                except RouteError as e:
                    if e.args == UNSURE:
                        raise
                    continue
                refused = way_refused(now, seq)
                if refused is not None:
                    worst = refused if worst != BY_SHELF else worst
                    continue
                cost = out_front(now, seq) + STOP_DEG * len(seq)
                if best is None or cost < best[0]:
                    best = (cost, seq)
        if best is not None:
            return best[1]
    for first in firsts():
        if first and first[-1][1] is None:
            continue
        here = first[-1][1] if first else now
        via = _saved_via(here)
        for n in sorted(nodes, key=lambda n: (n != via, _deg(here, nodes[n]), n != HOME)):   # an app pose's own way
                                                     # out (SAVED_VIA) first, then the nearest pose first, then on
            try:
                way = first + [(x, nodes[x]) for x in route(n, target, nodes, holding)]
                seq = list(zip([x for x, _ in way], check_moves(now, [j for _, j in way], holding)))
            except RouteError as e:
                if e.args == UNSURE:
                    raise
                continue
            refused = way_refused(now, seq)
            if refused is None:
                return seq
            worst = refused if worst != BY_SHELF else worst
    log(f"arm route: arm at {_r(now)}: no checked way to {target}")
    raise RouteError(*worst)


def _lifted(now, seq, holding):
    """The way `seq` by LIFT_VIA alone between its app pose and a raised pose, up or down; `seq` as it is when it
    has no such part or the shorter way does not pass every check."""
    carry, wave = LIFT_VIA
    try:
        saved, p = motion.saved_poses(), motion.poses()
    except Exception:
        return seq
    if holding or carry not in saved or wave not in p:
        return seq
    raised = (wave, "wave_start")
    here = carry if _deg(now, saved[carry]) <= AT_POSE_DEG else where(now)
    names = [here] + [n for n, _ in seq]
    way = None
    if names[-1] in raised and carry in names:                       # up
        way = names[:names.index(carry) + 1] + [wave] + ([names[-1]] if names[-1] != wave else [])
    elif here in raised and carry in names:                          # down
        way = ([here] if here == wave else [here, wave]) + names[names.index(carry):]
    if way is None:
        return seq
    joints = {**dict(seq), wave: p[wave]}
    try:
        got = list(zip(way[1:], check_moves(now, [joints[n] for n in way[1:]])))
    except RouteError as e:
        if e.args == UNSURE:
            raise
        return seq
    if in_the_way is not None and where(now) is None and in_the_way([list(now)] + [j for _, j in got]) is not None:
        return seq
    return got


def plan(target, holding=False, leaf=False, now=None):
    """[(pose, joints)] of the checked way from here to `target` ([] when it is there). RouteError to refuse.
    Empty hand to GIVE with GIVE_PRE taught: the way to GIVE_PRE (not through GIVE), then GIVE."""
    now = skills._joints() if now is None else now
    if target == GIVE and not holding and GIVE_PRE in graph() and where(now) != GIVE:
        seq = _plan(GIVE_PRE, False, leaf, now, skip=(GIVE,))
        return seq + [(GIVE, check_moves(seq[-1][1] if seq else now, [motion.poses()[GIVE]])[0])]
    return _lifted(now, _plan(target, holding, leaf, now), holding)


def _plan(target, holding, leaf, now, skip=()):
    by_hand = not holding and target != GIVE and where(now) is None   # at no known pose: never by GIVE (STRETCH_MM)
    if by_hand:
        skip = (*skip, *(n for n in LOW_OUT if n != target))
    try:
        names = hops(now, target, leaf, holding, skip)
    except RouteError as e:
        if e.args != UNKNOWN:
            raise
        return _join(now, target, holding, skip)
    p = motion.poses()
    try:
        seq = list(zip(names, check_moves(now, [p[n] for n in names], holding)))
        if not by_hand:
            return seq
        if way_refused(now, seq) is None and stretch([list(now)] + [j for _, j in seq]) <= NEAR_STRETCH_MM:
            return seq                               # by the pose it is near, as ever
        return _join(now, target, holding, skip)
    except RouteError as e:
        if e.args in (BY_SHELF, STRETCHED, UNKNOWN):
            raise
        if e.args in (UNSURE, OFF, NOT_TAUGHT, SPILL) or where(now) is not None:
            raise
        # an arm near a pose but not at it (a move stopped on its way): its one joint move there was refused; every
        # other checked join is tried too (other poses, up first, the wrist turned back) before it is refused
        # (2026-12-11 13:36: 17 deg from wave_start, that join 244.x mm from the head, WAVE refused for good)
        log("arm route: the join to the nearest pose is refused: other joins")
        try:
            return _join(now, target, holding, skip)
        except RouteError:
            raise e from None


def _join(now, target, holding, skip):
    seq = join(now, target, holding, skip)
    log(f"arm route: joining from {_r(now)} by {' -> '.join(n for n, _ in seq)}, checked")
    return seq


def move(seq, speed=None, holding=False, last_speed=None):
    """Run a plan() (made with the same `holding`) along its poses. motion.MotionError when stopped or failed on the
    way (the arm stays there). `last_speed`: of the last move alone (an empty hand coming down by something)."""
    if not seq:
        return
    t0 = time.time()
    log(f"arm to {' -> '.join(n for n, _ in seq)}")
    s = HOLD_SPEED if holding else speed or SPEED
    last = GIVE_SPEED if not holding and GIVE_PRE in graph() else s     # GIVE_PRE -> GIVE (plan)
    end = last_speed if last_speed and not holding else None
    motion.move_path([(j, end if end and i == len(seq) - 1 else last if n == GIVE else s) for i, (n, j) in enumerate(seq)])
    log(f"arm at {seq[-1][0]} after {time.time() - t0:.1f} s")


def goto(target, holding=False, leaf=False, speed=None):
    """Plan, check and go to pose `target` along the graph. Returns the poses passed."""
    now = skills._joints()
    seq = plan(target, holding, leaf, now)
    known = list(graph().values()) + [j for n, j in motion.saved_poses().items() if n == LIFT_VIA[0]]
    if not leaf and min(_deg(now, j) for j in known) > JOIN_DEG:
        speed = HOLD_SPEED                          # a join from far: slow
    if seq:
        log(f"arm route to {target}: {' -> '.join(n for n, _ in seq)}, checked")
    move(seq, speed, holding)
    return [n for n, _ in seq]


def plan_saved(name, holding=False, now=None):
    """[(pose, joints)] of the checked way to the app pose `name` (motion.saved_poses): along the graph to its
    SAVED_VIA pose (else the graph pose nearest it), then one joint move into it; [] when it is there."""
    saved = motion.saved_poses()
    target = saved[name]
    now = skills._joints() if now is None else now
    if _deg(now, target) <= EXACT_DEG:
        return []
    first = SAVED_IN.get(name)
    if where(now) is None and not any(_deg(now, s) <= AT_POSE_DEG for s in saved.values()):   # put somewhere by hand:
        found = _from_hand(name, saved, first, now, holding)            # the way that stretches the arm out the least
        if found:
            return found
    if first in saved and _deg(now, saved[name]) > JOIN_DEG:   # not already by it: through its SAVED_IN pose
        seq = plan_saved(first, holding, now)
        return seq + [(name, check_moves(seq[-1][1] if seq else now, [target], holding)[0])]
    nodes = graph(holding)
    anchor = SAVED_VIA.get(name) if SAVED_VIA.get(name) in nodes else min(nodes, key=lambda n: _deg(target, nodes[n]))
    seq = plan(anchor, holding, now=now)
    return _lifted(now, seq + [(name, check_moves(seq[-1][1] if seq else now, [target], holding)[0])], holding)


def _from_hand(name, saved, first, now, holding):
    """The checked way to the app pose `name` from an arm put somewhere by hand: straight there, or by its SAVED_IN pose
    (also from a little higher), the one reaching out the least. None when none passes (the graph's joins are tried)."""
    ways = [[(name, saved[name])]]
    if first in saved:
        ways.append([(first, saved[first]), (name, saved[name])])
        ways += [[("up", up)] + ways[1] for up in (_up(now, mm) for mm in UP_MM) if up]
        ways += [[("in", j)] + w for j in _starts_in(now) for w in ways[:2]]
    best, shelf = None, False                        # least out in front
    for way in ways:
        try:
            seq = list(zip([n for n, _ in way], check_moves(now, [j for _, j in way], holding)))
        except RouteError as e:
            if e.args == UNSURE:
                raise
            continue
        refused = way_refused(now, seq)
        shelf = shelf or refused == BY_SHELF
        if refused is None:
            far = out_front(now, seq) + STOP_DEG * len(seq)
            if best is None or far < best[0]:
                best = (far, seq)
    if best is None and shelf:
        raise RouteError(*BY_SHELF)
    return best and best[1]


def goto_saved(name, holding=False, speed=None, seq=None, last_speed=None):
    """To a pose saved from the app (motion.saved_poses): along the graph to the graph pose nearest it, then one
    checked joint move into it (an arm away from the graph joins it first, as goto); `seq`: a plan_saved() made
    already. Returns the poses passed."""
    seq = plan_saved(name, holding) if seq is None else seq
    if not seq:
        return []
    if speed is None and where() is None and min(_deg(skills._joints(), s) for s in motion.saved_poses().values()) > AT_POSE_DEG:
        speed = HOLD_SPEED                          # put there by hand: slowly
    log(f"arm route to {name} (saved): {' -> '.join(n for n, _ in seq)}, checked")
    move(seq, speed, holding, last_speed)
    return [n for n, _ in seq]


def start_program(name):
    """Start a Cobo π program, only from `look`. It ends wherever it was taught to end: the next move joins the graph
    from there (or is refused). RouteError to refuse."""
    if name.lower() in NEVER_RUN:
        raise RouteError(*RETIRED)
    if where() != HOME:
        log(f"program {name} refused: the arm is not at {HOME}")
        raise RouteError(*NOT_AT_LOOK)
    arm.start(name)


if __name__ == "__main__":
    a = sys.argv[1:]
    try:
        if a[:1] == ["check"]:
            now = skills._joints()
            centre = head_cam.head_centre()
            print(f"at {where(now) or 'no pose'}: {_r(now)}")
            prev = now
            for n, j in plan(a[1] if len(a) > 1 else HOME, gripper.state()["holding"], now=now):
                clear, _, low, tilt = profile(prev, j, centre)
                print(f"  -> {n:10s} {_r(j)}  head {clear:.0f} mm, lowest z {low:.0f} mm, cup lean {tilt:.0f} deg")
                prev = j
            print("checked, nothing moved")
        elif a[:1] == ["goto"] and len(a) == 2:
            print(goto(a[1], gripper.state()["holding"]))
        else:
            sys.exit(__doc__)
    except RouteError as e:
        sys.exit(f"refused: {e.args[0]}")
    except motion.MotionError as e:
        sys.exit(f"stopped: {e}")
    except KeyboardInterrupt:
        print(motion.stop())

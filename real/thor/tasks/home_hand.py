"""The hand up for the way home (owner, 2026-12-21). When the last stop of a drive is home (the charger), the empty
arm goes up slowly to wave_start before Lumi sets off, so it arrives at the charger with the hand up. The whole way up
is checked first against what the lidar, the map and the cameras show around the arm (fetch._sweep_blocked) and against
the head (way_up). When something is in the way, Lumi sets off in look and the way up is checked again every
CHECK_EVERY_M it drives; at the first place it is clear the base stops, the hand goes up, and the drive goes on. Stops
before the last one stay in look (something may be in the hand). Something held: the hand stays down the whole way.

    prepare()         before a home leg, the base standing: "up" (raised or up already), "blocked" or "down"
    Watch             on a home leg begun in look: due(pose) says when to look again, clear() whether to stop and raise
    drive_home(go, stop)   the whole leg for the API (the assistant does it in its Patrol)"""
import math
import threading
import time

from manipulation import arm_route, wave
from robot import agv, arm, motion

SPEED = "slow"                  # motion.JOINT_SPEED of the way up (owner: slowly)
CHECK_EVERY_M = 0.3             # m driven in look between two checks of the way up (estimate)
NEAR_DOCK_M = 1.0               # m from the charger within which the base is not stopped to raise: it docks (estimate)
STOP_WAIT_S = 10.0              # s at most for the base to stand after a cancel before raising
HAND_POINTS = 3                 # fetch._route_points: flange, grasp point, finger tips of every arm pose
NEARER_M = 0.02                 # m nearer than the hand is now counts as nearer
FOLD = "shop_carry"             # the app pose with the hand tucked in front of the body
FOLD_OUT_M = 0.02               # m further out than the hand is now: folding it in passes there only where it is free
WAIT_CLEAR_S = 6.0              # s the way up is looked at again for once the hand is tucked in (someone steps aside)
LAST_CHANCE_M = 0.6             # m before NEAR_DOCK_M: with the hand still down the base stops there to raise it
START_ANSWER_S = 5.0            # s the base may still tell the end of the drive before after a new one was sent
POLL_S = 0.5                    # s between two looks at the base on a leg driven here


def log(*a):
    print(time.strftime("%H:%M:%S"), "home hand:", *a, flush=True)


def is_home(target):
    """`target` is the charger: "home" or the map's dock marker."""
    return isinstance(target, str) and (target == "home" or target == agv.dock_marker())


def check(full=True):
    """(the way up, why): the joint moves to wave_start ([] when the hand is up already) when they are checked clear,
    else None and why not ("holding", "blocked", or the arm's own reason). Nothing moves. `full`: the lidar, the map
    and both cameras (the head turns to look; the base standing), else the lidar and the map only (while driving)."""
    from tasks import fetch
    if fetch.state().get("holding"):
        return None, "holding"
    try:
        if arm_route.where() == wave.START:
            return [], "up"
        why = _not_free() if full else None
        if why is not None:
            return None, why
        seq = way_up()
    except Exception as e:           # the arm or the controller did not answer: never up unchecked
        return None, f"{NO_ANSWER}: {e!r}"
    if seq is None:
        return None, "no way up that does not go down first"
    pts = fetch._route_points(seq)
    near = fetch.turn_hits(0.0, pts=_nearer(pts))
    if near is not None:
        log(f"the way up comes near something at ({near[0]:.2f}, {near[1]:.2f})")
        return None, "blocked"
    if not full:
        return seq, ""
    fetch._stop.clear()              # no task runs here: an old stop must not end the camera looks
    if fetch._sweep_blocked(0.0, "raising my hand for the way home", pts=pts, lidar=False):
        return None, "blocked"
    return seq, ""


def _not_free():
    """Why the arm must not move now, None when it may."""
    from tasks import fetch
    st = arm.cmd("get_robot_state")
    if not (st.get("power") and st.get("enable")):
        return "the arm is off"
    if arm.program_state() != "idle":
        return "an arm program runs"
    if fetch.state().get("status") in ("running", "waiting") and fetch._busy():
        return "a task runs"
    if (agv.status() or {}).get("move_status") == "running":
        return "the base drives"
    return None


NO_ANSWER = "no answer"


def held_out():
    """The hand is out somewhere it must not be driven with: neither up, nor tucked in, nor at a pose of the graph."""
    at = arm_route.where()
    if at is not None:
        return at == arm_route.GIVE
    to = motion.saved_poses().get(FOLD)
    return to is None or arm_route._deg(motion.joints(), to) > arm_route.AT_POSE_DEG


def way_up():
    """The checked joint moves from where the arm is up to wave.START that never take the hand lower than it is now
    (owner, 12-30: going home it went down to look and rest first and only then up); None when there is none."""
    from tasks import fetch
    now, poses = motion.joints(), {**motion.saved_poses(), **motion.poses()}

    def lowest(a, b):
        return min(p[2] for k in range(11) for p in fetch.arm_points_3d([x + (y - x) * k / 10 for x, y in zip(a, b)]))
    here = min(p[2] for p in fetch.arm_points_3d(now))
    for names in UP_WAYS:
        if any(n not in poses for n in names):
            continue
        try:
            js = arm_route.check_moves(now, [poses[n] for n in names], quiet=True)
        except arm_route.RouteError:
            continue
        if min(lowest(a, b) for a, b in zip([now] + js, js)) >= here - LOWER_OK_MM:
            return list(zip(names, js))
    return None


UP_WAYS = (("wave", wave.START), (FOLD, "wave", wave.START), (wave.START,))
LOWER_OK_MM = 20.0               # mm the hand may dip on the way up


def _nearer(pts):
    """The points of the way up (fetch._route_points: the hand now first) but those no nearer to what the lidar and the
    map show than the hand is already: it leaves that, not hits it (12-29: low at the table's edge the hand stayed
    down for its own place, and the base could not get home with it)."""
    from tasks import fetch
    x, y, th = agv.pose()
    R = fetch._rot(math.degrees(th))

    def room(p):
        return agv.clearance(*(R @ fetch.to_base(p[:2], fetch.arm_yaw(), fetch.arm_xy()) + [x, y]))
    here = min(room(p) for p in pts[:HAND_POINTS])
    return [p for p in pts[HAND_POINTS:] if room(p) < here - NEARER_M]


def _fold():
    """The way up is blocked and the hand is stretched out: folded in to FOLD first, slowly, so it never drives held out
    (owner, 12-30: from shop_look home the hand stayed out in front and the base swung left and right). Only one checked
    joint move, with nothing in the cameras' view of it; where it reaches further out than the hand is now (9 cm from
    shop_look, the wrist turning over) the lidar and the map must show room. True when the hand is tucked in."""
    from tasks import fetch
    to = motion.saved_poses().get(FOLD)
    if to is None:
        return False
    now = motion.joints()
    if arm_route._deg(now, to) <= arm_route.AT_POSE_DEG:
        return True
    if arm_route.where(now) is not None:             # at a pose of the graph: as before
        return False
    end = arm_route.check_moves(now, [to])[0]
    way = [[a + (b - a) * k / 10 for a, b in zip(now, end)] for k in range(11)]

    yaw, base = fetch.arm_yaw(), fetch.arm_xy()

    def out(p):
        return math.hypot(*fetch.to_base(p[:2], yaw, base))
    pts = [p for j in way for p in fetch.arm_points_3d(j)]
    here = max(out(p) for p in fetch.arm_points_3d(now))
    near = fetch.turn_hits(0.0, pts=[p for p in pts if out(p) > here + FOLD_OUT_M])
    if near is not None and not _shelf_clear([now, end]):
        log(f"folding the hand in comes near something at ({near[0]:.2f}, {near[1]:.2f}): not done")
        return False
    if fetch._sweep_blocked(0.0, "folding my hand in", pts=pts, lidar=False):
        return False
    _raise([(FOLD, end)], "folded in")
    return True


def _step_out():
    """The hand is out over the shop shelf or the table and can neither go up nor fold in there (a STOP while taking or
    putting down; 12-30: Home was pressed four times and Lumi stood): the base straight back to the marker it came in from,
    the way it went in, never behind it, the arm still. Something held goes straight up over the lip first, and to FOLD
    after. True when the hand is out of there."""
    from tasks import fetch, shop, shop_pick
    x, y, th = agv.pose()
    back = None
    for name in ("store", "table"):
        m = agv.marker_xy(name)
        if m is None:
            continue
        ahead = (x - m[0]) * math.cos(th) + (y - m[1]) * math.sin(th)
        side = -(x - m[0]) * math.sin(th) + (y - m[1]) * math.cos(th)
        if OUT_MIN_M <= ahead <= OUT_MAX_M and abs(side) <= OUT_SIDE_M:
            back = (ahead, name)
            break
    if back is None:
        return False
    holding = bool(fetch.state().get("holding"))
    fetch._stop.clear()                      # no task runs here: an old stop must not end this
    if holding:
        from vision import products
        now, j = motion.tcp(), motion.joints()
        up = [*now[:2], now[2] + products.LIFT_CLEAR_MM, *now[3:]]
        shop_pick.line(now, j, up, holding=True, label="up")
        motion.move_linear(target=up, speed=SPEED, path_checked=True)
    log(f"the hand is out over the {back[1]}: straight back {back[0]:.2f} m first")
    got = fetch._straight_clear(-back[0], speed=shop._slow_first(), front=False)
    if abs(got or 0.0) < min(back[0], OUT_ENOUGH_M) - 0.02:
        log(f"backed only {abs(got or 0.0):.2f} m: the hand stays where it is")
        return False
    if holding:
        motion.move_joints(shop_pick.joint_move(motion.joints(), motion.saved_poses()[FOLD], holding=True), SPEED)
    return True


OUT_MIN_M, OUT_MAX_M, OUT_SIDE_M = 0.05, 0.6, 0.2   # _step_out: the base this far ahead of a marker and to its side at most
OUT_ENOUGH_M = 0.2               # ... and backed at least this far (or all the way) before the arm moves


def _shelf_clear(js):
    """What the lidar sees near the arm is the shop shelf in front, and these joint moves keep clear of it."""
    from tasks import shop_pick
    lip = shop_pick.lip_here()
    return lip is not None and shop_pick.way_by_shelf(js, lip) is None


def _raise(seq, what="up"):
    """The checked way up, slowly; the arm stops when a person comes really close meanwhile (MotionError)."""
    from tasks import wave_greet
    if not seq:
        return
    done = threading.Event()

    def guard():
        while not done.wait(0.1):
            if wave_greet._too_close():
                log("a person is too close - STOP arm")
                motion.stop()
                return
    threading.Thread(target=guard, daemon=True).start()
    t0 = time.time()
    log(f"hand {what}: {' -> '.join(n for n, _ in seq)}")
    try:
        motion.move_path([(j, SPEED) for _, j in seq])
    finally:
        done.set()
    log(f"hand {what} after {time.time() - t0:.1f} s")


def _head_ahead():
    """The head facing the way Lumi drives (owner 12-22: it drove home looking left, where the check had left it)."""
    from tasks import fetch
    try:
        fetch.head_ahead()
    except Exception as e:
        log(f"head not turned ahead: {e!r}")


def prepare():
    """Before a home leg, the base standing: the hand up if the way is clear. "up": it is up; "blocked": something is
    in the way (drive in look and Watch); "down": it stays down (holding, the arm off or refused, stopped)."""
    from tasks import fetch
    try:
        seq, why = check()
        end = time.time() + WAIT_CLEAR_S
        while seq is None and why.startswith(NO_ANSWER) and time.time() < end:
            time.sleep(POLL_S)
            seq, why = check()
        if seq is None and why == "blocked":
            try:
                folded = _fold()
            except motion.MotionError as e:          # stopped, or someone too close: no other move now
                log(f"folding the hand in stopped: {e!r}")
                return "down"
            except Exception as e:
                log(f"the hand is not folded in: {e!r}")
                folded = False
            end = time.time() + WAIT_CLEAR_S
            while folded and seq is None and why == "blocked" and time.time() < end:
                time.sleep(POLL_S)
                seq, why = check()
        if seq is None and (why == "blocked" or why == "holding") and _held_out():
            try:
                if _step_out():
                    seq, why = check()
                    if seq is None and why == "blocked" and _fold():
                        seq, why = check()
            except (motion.MotionError, fetch.Stopped) as e:
                log(f"stepping out stopped: {e!r}")
                return "down"
            except Exception as e:
                log(f"not stepped out: {e!r}")
    finally:
        _head_ahead()                # check() turns the head to look round the arm: ahead again before the drive
    if seq is None:
        log(f"hand stays down for now: {why}")
        return "blocked" if why == "blocked" else "down"
    try:
        _raise(seq)
    except Exception as e:
        log(f"the way up stopped: {e!r}")
        return "down"
    return "up"


class Watch:
    """A home leg begun in look because the way up was blocked: due() every CHECK_EVERY_M driven while further than
    NEAR_DOCK_M from the charger, clear() whether the lidar and the map leave the way up clear here now (the cameras
    look once the base stands, in prepare)."""

    def __init__(self):
        self.last, self.told = None, False
        self.dock = agv.marker_xy("home")

    def due(self, x, y):
        if self.dock is not None and math.hypot(x - self.dock[0], y - self.dock[1]) <= NEAR_DOCK_M:
            return False
        if self.last is not None and math.hypot(x - self.last[0], y - self.last[1]) < CHECK_EVERY_M:
            return False
        self.last = (x, y)
        return True

    def last_chance(self, x, y):
        """The base comes near the charger with the hand still down: it stops and raises it here whatever the lidar shows
        (12-30: it stood before the charger with the hand out in front and could not dock). Once."""
        if self.dock is None or self.told:
            return False
        self.told = NEAR_DOCK_M < math.hypot(x - self.dock[0], y - self.dock[1]) <= NEAR_DOCK_M + LAST_CHANCE_M
        return self.told

    @staticmethod
    def clear():
        return check(full=False)[0] is not None


def _stand(stop):
    end = time.time() + STOP_WAIT_S
    while time.time() < end and not stop.is_set():
        if (agv.status() or {}).get("move_status") != "running":
            return True
        time.sleep(0.2)
    return False


def _held_out():
    try:
        return held_out()
    except Exception as e:           # not known where the hand is: no drive
        log(f"where the hand is could not be read: {e!r}")
        return True


def drive_home(go, stop):
    """A home leg driven by the API: prepare, go(), and while it drives with the hand blocked the Watch; at a clear
    place cancel, wait for the base, raise, go() again. Returns the base's last move_status ("succeeded", ...), or
    "refused: ..." when go() was refused, or "cancelled"."""
    if (agv.status() or {}).get("move_status") == "running":      # pressed again on the way: it stands before the hand moves
        agv.cancel()
        _stand(stop)
    try:
        hand = prepare()
    except Exception as e:           # never a drive that ends without a word
        log(f"the hand is not up: {e!r}")
        hand = "down"
    if stop.is_set():
        return "cancelled"
    if hand != "up" and _held_out():         # never home with the hand held out in front: the base took it for an
        log("no drive home: the hand is held out and can't go up or fold in here")     # obstacle and turned on the spot
        return "refused: my hand is held out and can't go up here"                     # (12-30)
    watch = Watch() if hand == "blocked" else None
    ok, msg = go()
    if not ok:
        return f"refused: {msg}"
    sent, rolling = time.time(), False
    time.sleep(1.0)
    while not stop.is_set():
        st = agv.status() or {}
        ms = st.get("move_status")
        if ms != "running":
            if not rolling and time.time() - sent < START_ANSWER_S:      # still the end of the drive before
                time.sleep(POLL_S)
                continue
            return ms
        rolling = True
        p = st.get("current_pose") or {}
        at = p.get("x", 0.0), p.get("y", 0.0)
        if watch is not None and (watch.last_chance(*at) or watch.due(*at) and watch.clear()):
            log("stopping on the way to raise the hand")
            agv.cancel()
            if _stand(stop) and not stop.is_set() and prepare() == "up":
                watch = None
            ok, msg = go()
            if not ok:
                return f"refused: {msg}"
            sent, rolling = time.time(), False
            time.sleep(1.0)
            continue
        time.sleep(POLL_S)
    return "cancelled"

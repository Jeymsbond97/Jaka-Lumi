"""The hand up for the way home (owner, 2026-12-21). When the last stop of a drive is home (the charger), the empty
arm goes up slowly to wave_start before Lumi sets off, so it arrives at the charger with the hand up. The whole way up
is checked first against what the lidar, the map and the cameras show around the arm (fetch._sweep_blocked) and against
the head (wave.plan). When something is in the way, Lumi sets off in look and the way up is checked again every
CHECK_EVERY_M it drives; at the first place it is clear the base stops, the hand goes up, and the drive goes on. Stops
before the last one stay in look (something may be in the hand). Something held: the hand stays down the whole way.

    prepare()         before a home leg, the base standing: "up" (raised or up already), "blocked" or "down"
    Watch             on a home leg begun in look: due(pose) says when to look again, clear() whether to stop and raise
    drive_home(go, stop)   the whole leg for the API (the assistant does it in its Patrol)"""
import math
import threading
import time

from manipulation import arm_route, wave
from robot import agv, motion

SPEED = "slow"                  # motion.JOINT_SPEED of the way up (owner: slowly)
CHECK_EVERY_M = 0.3             # m driven in look between two checks of the way up (estimate)
NEAR_DOCK_M = 1.0               # m from the charger within which the base is not stopped to raise: it docks (estimate)
STOP_WAIT_S = 10.0              # s at most for the base to stand after a cancel before raising
HAND_POINTS = 3                 # fetch._route_points: flange, grasp point, finger tips of every arm pose
NEARER_M = 0.02                 # m nearer than the hand is now counts as nearer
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
    if arm_route.where() == wave.START:
        return [], "up"
    try:                             # wave.plan refuses while the base drives: there the same graph way, unrun
        seq = wave.plan()[0] if full else arm_route.plan(wave.START, now=motion.joints())
    except (wave.WaveError, arm_route.RouteError) as e:
        return None, e.args[0]
    except Exception as e:           # the arm or the controller did not answer: never up unchecked
        return None, repr(e)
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


def _raise(seq):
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
    try:
        motion.move_path([(j, SPEED) for _, j in seq])
    finally:
        done.set()
    log(f"hand up after {time.time() - t0:.1f} s")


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
    try:
        seq, why = check()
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
        self.last = None
        self.dock = agv.marker_xy("home")

    def due(self, x, y):
        if self.dock is not None and math.hypot(x - self.dock[0], y - self.dock[1]) <= NEAR_DOCK_M:
            return False
        if self.last is not None and math.hypot(x - self.last[0], y - self.last[1]) < CHECK_EVERY_M:
            return False
        self.last = (x, y)
        return True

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


def drive_home(go, stop):
    """A home leg driven by the API: prepare, go(), and while it drives with the hand blocked the Watch; at a clear
    place cancel, wait for the base, raise, go() again. Returns the base's last move_status ("succeeded", ...), or
    "refused: ..." when go() was refused, or "cancelled"."""
    watch = Watch() if prepare() == "blocked" else None
    ok, msg = go()
    if not ok:
        return f"refused: {msg}"
    time.sleep(1.0)
    while not stop.is_set():
        st = agv.status() or {}
        ms = st.get("move_status")
        if ms != "running":
            return ms
        p = st.get("current_pose") or {}
        if watch is not None and watch.due(p.get("x", 0.0), p.get("y", 0.0)) and watch.clear():
            log("the way up is clear here: stopping to raise the hand")
            agv.cancel()
            if _stand(stop) and not stop.is_set() and prepare() == "up":
                watch = None
            ok, msg = go()
            if not ok:
                return f"refused: {msg}"
            time.sleep(1.0)
            continue
        time.sleep(POLL_S)
    return "cancelled"

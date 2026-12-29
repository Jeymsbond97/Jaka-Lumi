"""Self-check of POST /agv/go without the assistant (api/server.py, owner 12-24): the waist turns to the front and
the head ahead before the base drives, and a marker the base "reached" far short of is sent once more. Fake base,
no robot: python tests/test_agv_go_front.py"""
import json
import tempfile
import time
from pathlib import Path

import no_robot                                     # noqa: F401  any connection to the robot fails the test

from api import server
from tasks import fetch

tmp = Path(tempfile.mkdtemp())
fetch.STATE_FILE = tmp / "lumi_task.json"
server.BUSY_FILE = tmp / "lumi_busy.json"
server.MODES_FILE = tmp / "lumi_modes.json"
calls = []
server.assistant_pids = lambda: []
server.agv.markers = lambda: ["home", "store"]
server.home_hand.is_home = lambda m: m == "home"
server.held_to_look = lambda: None
fetch._waist_front = lambda: calls.append("waist front")
fetch.head_ahead = lambda: calls.append("head ahead")
poses = iter([(4.47, -1.41, 1.36), (5.20, -1.52, 1.36)])   # first 0.78 m short, then on it
server.agv.marker_xy = lambda m: (5.249, -1.530)
server.agv.pose = lambda: next(poses)
server.agv.go = lambda m: calls.append(f"go {m}") or (True, "ok")
server.agv.status = lambda: {"move_status": "succeeded"}
server.time.sleep = lambda s: None


def run(marker):
    calls.clear()
    server.go(server.GoBody(marker=marker))
    server._route.thread.join(5)
    return list(calls), server._route.state


got, st = run("store")
assert got[:3] == ["waist front", "head ahead", "go store"], got
assert got.count("go store") == 2 and st["status"] == "done", (got, st)     # short once: sent again, then done

poses = iter([(5.20, -1.52, 1.36)])
got, st = run("store")
assert got.count("go store") == 1, got                                     # on it: not sent again

# home without the assistant: on the charger the waist slowly to its rest and the head straight on it, after the drive
# only; not when it does not charge
server.HOME_REST_WAIT_S = 0.0
server.home_hand.drive_home = lambda go, stop: calls.append("drive home") or "succeeded"
fetch._waist_to = lambda rel, in_place=False, look=None, vel=None, **k: calls.append(("waist", rel, vel)) or True
server.head.turn = lambda *a: calls.append(("head", *a))
fetch.state = lambda: {"holding": False}
server.agv.status = lambda: {"move_status": "succeeded", "charge_state": True}
got, st = run("home")
assert got == ["waist front", "head ahead", "drive home", ("waist", -29.0, fetch.WAIST_SLOW_VEL), ("head", 0.0, -5.0)], got
server.agv.status = lambda: {"move_status": "succeeded", "charge_state": False}
got, st = run("home")
assert got == ["waist front", "head ahead", "drive home"] and st["status"] == "done", (got, st)
# a point on the map: the front first too
server.agv.go_point = lambda x, y, t: calls.append("go point") or (True, "ok")
calls.clear()
server.go_point(server.PointBody(x=1.0, y=0.0, theta=0.0))
assert calls == ["waist front", "head ahead", "go point"], calls

# an old STOP does not keep Lumi on the charger (2026-12-28); a STOP during the turn ends it, and no drive follows
def turn_unless_stopped():
    if fetch._stop.is_set():
        raise fetch.Stopped()
    calls.append("waist front")


fetch._waist_front = turn_unless_stopped
server.agv.status = lambda: {"move_status": "succeeded", "charge_state": False}
fetch._stop.set()
got, st = run("home")
assert got == ["waist front", "head ahead", "drive home"] and st["status"] == "done", (got, st)


def stopped_meanwhile():
    server._route.stop()
    fetch._stop.set()
    raise fetch.Stopped()


fetch._waist_front = stopped_meanwhile
got, st = run("home")
assert got == [] and st["status"] == "stopped", (got, st)


def stuck():
    raise fetch.FetchError("blocked")
fetch._waist_front = stuck
got, st = run("store")
assert "go store" not in got and "waist" in st["status"], (got, st)        # the waist can't turn: no drive
print("all agv go checks passed")

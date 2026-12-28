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


def stuck():
    raise fetch.FetchError("blocked")
fetch._waist_front = stuck
got, st = run("store")
assert "go store" not in got and "waist" in st["status"], (got, st)        # the waist can't turn: no drive
print("all agv go checks passed")

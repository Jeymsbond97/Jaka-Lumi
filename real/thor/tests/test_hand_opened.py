"""Opening the gripper by hand ends "holding" (no robot): .venv/bin/python tests/test_hand_opened.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from manipulation import skills
from tasks import fetch

fetch.STATE_FILE = Path(tempfile.mkdtemp()) / "task.json"
kept = {"status": "holding", "step": "", "task": {"shop": "vitaBottle"}, "holding": True, "held_object": "vitaBottle",
        "log": [], "since": 1.0, "held": {"what": {"object": "bottle"}}}
fetch.STATE_FILE.write_text(json.dumps(kept))              # written by another process
fetch.hand_opened()
st = fetch.state()
assert (st["status"], st["holding"], st["held_object"]) == ("idle", False, None), st
assert not skills._held

fetch._set(status="done", step="", holding=False)           # nothing held: the state stays as it is
fetch.hand_opened()
assert fetch.state()["status"] == "done"

busy, fetch._busy = fetch._busy, lambda: True               # a running task looks after its own hand
fetch._set(status="running", holding=True)
fetch.hand_opened()
assert fetch.state()["holding"] is True and fetch.state()["status"] == "running"
fetch._busy = busy
print("hand opened ok")

"""Self-check of robot/gripper.py with the DH AG-95: how a closing stroke ended, from the box's two outputs."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from robot import gripper                            # noqa: E402

gripper.FITTED = False
for do, di, grip in (([0, 0], [0, 1], "held"), ([0, 0], [1, 0], "empty"), ([0, 0], [0, 0], None), ([0, 0], [1, 1], None),
                     ([1, 0], [1, 0], None), ([1, 0], [0, 1], None)):       # open: nothing is held whatever they say
    gripper.arm.cmd = lambda name, do=do, di=di, **k: {"tio_ain": [489.0, 489.0], "tio_din": di, "tio_dout": do}
    s = gripper.state()
    assert s["grip"] == grip and s["holding"] == (grip == "held") and s["object_in_front"] is False, (do, di, s)
print("gripper grip ok")

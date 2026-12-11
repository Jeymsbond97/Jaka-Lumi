"""arm_route joins from an arm near a pose but not at it (python -m pytest tests/test_arm_route_join.py)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from manipulation import arm_route                  # noqa: E402
from robot import motion                            # noqa: E402
from vision import head_cam                         # noqa: E402


def test_a_refused_join_to_the_nearest_pose_tries_the_others():
    """2026-12-11 13:36: a way to look stopped 17 deg from wave_start (13:09, after a flower fault); the one joint move
    into wave_start grazes the head (244.x mm, needs 245) and WAVE was refused for good. Other joins are tried."""
    if head_cam.head_centre() is None or "wave_start" not in motion.poses():
        pytest.skip("no head fit or no wave_start taught here")
    now = [164.3, -83.8, -14.7, -192.6, 47.7, 127.5]
    seq = arm_route.plan("wave_start", now=now)
    assert seq and seq[-1][0] == "wave_start" and len(seq) >= 2      # not the refused straight join
    prev = now
    for _, j in seq:
        assert arm_route.move_problem(prev, j, head_cam.head_centre()) is None
        prev = j

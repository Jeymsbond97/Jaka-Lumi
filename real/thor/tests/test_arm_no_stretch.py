"""An arm put somewhere by hand never stretches out on its way to a pose (2026-12-29: by the shelf, sent to shop_look, it
went by give, the hand held out). python -m pytest tests/test_arm_no_stretch.py"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import no_robot                                     # noqa: F401,E402  any connection to the robot fails the test
from manipulation import arm_route                  # noqa: E402
from robot import motion                            # noqa: E402
from vision import head_cam                         # noqa: E402

# where the owner had put the arm each time it was sent to shop_look (11:26-11:28)
HAND = ([96.635, -119.818, -49.135, -177.313, -71.936, 41.736], [93.996, -108.413, -50.229, -174.219, -35.339, 73.596],
        [92.013, -99.839, -33.453, -171.883, -7.834, 97.551], [107.163, -95.918, -29.463, -171.899, 29.56, 97.549],
        [94.584, -90.919, -17.062, -169.766, 27.945, 119.31], [107.587, -90.919, -41.902, -169.784, 28.25, 119.281],
        [177.642, -64.228, -41.817, -169.783, 28.225, 119.282],
        [100.021, -115.477, -37.565, -105.512, -27.453, 41.81], [89.589, -98.336, -43.936, -118.985, -4.377, 58.815],
        [112.597, -119.839, -25.558, -256.274, 19.437, 140.298])   # and to wave (11:45)
pytestmark = pytest.mark.skipif(head_cam.head_centre() is None or "shop_carry" not in motion.saved_poses()
                                or "give" not in motion.poses(), reason="no head fit or poses taught here")


@pytest.mark.parametrize("now", HAND)
def test_no_way_by_give(now):
    for seq in (arm_route.plan_saved("shop_look", now=now), arm_route.plan("look", now=now)):
        assert seq and not set(arm_route.LOW_OUT) & {n for n, _ in seq}
        assert arm_route.stretch([now] + [j for _, j in seq]) <= arm_route.STRETCH_MM


def test_something_in_the_way_refuses(monkeypatch):
    monkeypatch.setattr(arm_route, "in_the_way", lambda js: "a shelf")
    for go in (lambda: arm_route.plan_saved("shop_look", now=HAND[0]), lambda: arm_route.plan("look", now=HAND[0])):
        with pytest.raises(arm_route.RouteError) as e:
            go()
        assert e.value.args == arm_route.BY_SHELF


def test_only_the_way_clear_of_the_shelf(monkeypatch):
    monkeypatch.setattr(arm_route, "in_the_way", lambda js: "a shelf" if len(js) == 2 else None)   # not straight there
    seq = arm_route.plan_saved("shop_look", now=HAND[0])
    assert len(seq) > 1 and seq[-1][0] == "shop_look"


@pytest.mark.parametrize("target", ["wave", "wave_start"])
@pytest.mark.parametrize("now", HAND)
def test_up_to_wave_not_out_by_ready(now, target):
    seq = arm_route.plan(target, now=now)
    assert seq[-1][0] == target and not set(arm_route.LOW_OUT) & {n for n, _ in seq}
    assert arm_route.stretch([now] + [j for _, j in seq]) <= 15.0


def test_never_through_the_low_poses():
    """From every pose to every other: ready, give, give_pre and rest are only ends (GIVE_PRE before GIVE)."""
    poses = arm_route.graph()
    for a, now in poses.items():
        for b in poses:
            if a == b:
                continue
            try:
                mid = {n for n, _ in arm_route.plan(b, now=now)} - {a, b}
            except arm_route.RouteError as e:
                assert False, (a, b, e.args[0])
            assert not (mid - ({"give_pre"} if b == "give" else set())) & set(arm_route.LOW_OUT), (a, b, mid)

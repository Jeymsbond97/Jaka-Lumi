"""Between shop_carry and the raised poses the empty arm goes by wave, never by look (owner, 12-29). Offline kinematics
of the controller, nothing moves: .venv/bin/python -m pytest -q tests/test_arm_lift_way.py"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from manipulation import arm_route
from robot import motion
from vision import head_cam

pytestmark = pytest.mark.skipif(head_cam.head_centre() is None or "shop_carry" not in motion.saved_poses()
                                or "wave" not in motion.poses(), reason="needs the taught poses")


def names(seq):
    return [n for n, _ in seq]


def test_up_and_down_without_look():
    s, p = motion.saved_poses(), motion.poses()
    assert names(arm_route.plan("wave_start", now=s["shop_carry"])) == ["wave", "wave_start"]
    assert names(arm_route.plan("wave", now=s["shop_carry"])) == ["wave"]
    assert names(arm_route.plan("wave_start", now=s["shop_look"])) == ["shop_carry", "wave", "wave_start"]
    assert names(arm_route.plan_saved("shop_look", now=p["wave_start"])) == ["wave", "shop_carry", "shop_look"]
    assert names(arm_route.plan_saved("shop_look", now=p["wave"])) == ["shop_carry", "shop_look"]


def test_other_ways_as_before():
    s, p = motion.saved_poses(), motion.poses()
    assert names(arm_route.plan("look", now=s["shop_carry"])) == ["look"]
    assert names(arm_route.plan_saved("shop_look", now=p["look"])) == ["shop_carry", "shop_look"]


def test_another_way_when_the_short_way_does_not_pass(monkeypatch):
    s, real = motion.saved_poses(), arm_route.check_moves
    wave = motion.poses()["wave"]

    def check(now, targets, holding=False, quiet=False):
        if arm_route._deg(now, s["shop_carry"]) < 1 and arm_route._deg(targets[0], wave) < 1:
            raise arm_route.RouteError(*arm_route.NEAR_HEAD)
        return real(now, targets, holding, quiet)
    monkeypatch.setattr(arm_route, "check_moves", check)
    got = names(arm_route.plan("wave_start", now=s["shop_carry"]))
    assert got[0] != "wave" and got[-1] == "wave_start", got

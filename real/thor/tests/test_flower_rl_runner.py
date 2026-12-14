"""Offline checks of the learned flower policy's runner (rl/flower/runner.py): the action clamps it shares with the
Isaac training (step size, workspace, the finger tips over the table, the tilt), the hand's turn across the seen stalk,
and the observation size, with a stand-in for the ONNX session (no model file needed)."""
import math

import numpy as np
import pytest

runner = pytest.importorskip("rl.flower.runner")

META = {
    "start_q": [-1.2603, 1.9578, -1.281, -4.9573, -1.7641, 0.6529], "tcp_in_flange": [0.001, 0.001, 0.119],
    "start_yaw_deg": 90.0, "step_m": 0.015, "step_yaw": 0.15, "step_tilt": 0.15, "tilt_max": 1.9,
    "yaw_clamp": [-2.5, 5.6], "open_yaw_clamp": [-1.2, 4.3], "gripper_deadband": 0.3, "grip_confirm": 2,
    "workspace_lo_xy_ztable": [-0.15, 0.13, 0.0035], "workspace_hi_xy_ztable": [0.60, 0.62, 0.45],
    "ref_xy": [0.25, 0.32], "table_z": -0.323, "offer_centre": [0.20, 0.36], "offer_reach": [0.10, 0.16],
    "offer_dz": 0.20, "person_dist_m": [0.5, 1.2], "policy_dt": 0.1,
    "observation_layout": [("x", 46)],
}


class FakeKin:
    """The flange with the fingers straight down and the grasp point at (270, 310) mm, `up` mm over the table."""
    def __init__(self, up=150.0):
        self.up = up

    def fk(self, joints_deg):
        T = np.eye(4)
        T[:3, :3] = runner.r_des(math.radians(90), 0.0)
        T[:3, 3] = [271.0, 309.0, -323.0 + self.up + 119.0]
        return T


class FakeSess:
    def __init__(self, action):
        self.action = np.array(action, np.float32)

    def run(self, _, feeds):
        assert feeds["obs"].shape == (1, 46)
        return [self.action[None]]


def make(action, up=150.0):
    p = runner.FlowerPolicy.__new__(runner.FlowerPolicy)
    p.meta = META
    p.sess = FakeSess(action)
    p.obs_name = "obs"
    p.state_in = []
    p.kin = FakeKin(up)
    p.start_q = np.array(META["start_q"])
    p.tcp_off = np.array(META["tcp_in_flange"])
    p.size = 46
    p.jaw_turn = 0.0
    p.reset()
    return p


OBS = {"rose_free": [150.0, 300.0, -321.0], "rose_head": [620.0, 300.0, -290.0], "joints": [0.0] * 6,
       "table": [[0.0, 300.0, -323.0], [0.0, 0.0, 1.0]]}


def test_step_is_clamped_to_step_size():
    out = make([1, 1, 1, 0, 0, 0]).step(dict(OBS))
    t = np.array(out["tcp_target"])
    assert np.allclose(t - [0.27, 0.31, -0.173], [0.015] * 3, atol=1e-6)


def test_tips_never_below_the_table():
    out = make([0, 0, -1, 0, 0, 0], up=8.0).step(dict(OBS))
    assert abs(out["tcp_target"][2] - (-0.323 + 0.0035)) < 1e-9


def test_open_hand_turns_across_the_stalk():
    out = make([0, 0, 0, 0, 0, -1]).step(dict(OBS))
    R = np.array(out["R"])
    stalk = np.array([1.0, 0.0, 0.0])
    assert abs(R[:, 1] @ stalk) < 1e-6           # the jaws close across the stalk
    assert R[2, 2] < -0.999                       # fingers down


@pytest.mark.parametrize("d", [(1.0, 0.0), (0.0, 1.0), (0.0, -1.0), (-1.0, 0.0)])
def test_open_hand_puts_the_head_on_minus_x(d):
    p = make([0, 0, 0, 0, 0, -1])
    p.meta = {**META, "head_minus_x": True}
    free = np.array(OBS["rose_free"])
    obs = dict(OBS, rose_head=[free[0] + 300.0 * d[0], free[1] + 300.0 * d[1], -290.0])
    R = np.array(p.step(obs)["R"])
    head = np.array([d[0], d[1], 0.0])
    assert abs(R[:, 1] @ head) < 1e-6             # across the stalk either way
    if d != (-1.0, 0.0):                          # that side needs a yaw past the open-jaw clamp
        assert R[:, 0] @ head < -0.999            # the head along the gripper's -x


@pytest.mark.parametrize("xy", [(0.20, 0.30), (0.55, 0.20), (0.15, 0.55)])
def test_open_hand_leans_out_for_a_far_grasp_point(xy):
    lean = (30.0, 0.47, 0.10, 300.0)
    deg = runner.reach_lean_deg(*xy, lean)
    R = runner.lean_out(*xy, deg) @ runner.r_des(0.3, 0.0)
    out = np.array([xy[0], xy[1], 0.0]) / math.hypot(*xy)
    assert abs(math.degrees(math.acos(-R[2, 2])) - deg) < 1e-6        # the fingers this far off vertical
    if math.hypot(*xy) < 0.40:
        assert deg == 0.0
    else:
        assert 20.0 <= deg <= 30.0 and R[:, 2] @ out > 0.3              # the finger tips point outward


def test_open_hand_leans_only_when_asked():
    p = make([0, 0, 0, 0, 0, -1])
    p.meta = {**META, "reach_lean": [30.0, 0.47, 0.10, 300.0]}
    obs = dict(OBS, rose_free=[500.0, 300.0, -321.0], rose_head=[500.0, 600.0, -290.0])
    R0 = np.array(make([0, 0, 0, 0, 0, -1]).step(dict(obs))["R"])
    R1 = np.array(p.step(dict(obs))["R"])
    want = runner.reach_lean_deg(0.27, 0.31, p.meta["reach_lean"])     # the hand 0.41 m out: about 5 deg
    assert R0[2, 2] < -0.999999 and want > 3.0
    assert abs(math.degrees(math.acos(-R1[2, 2])) - want) < 1e-6


def test_close_and_tilt_limits():
    p = make([0, 0, 0, 0, 1, 1])
    for _ in range(40):
        out = p.step(dict(OBS))
    assert out["close"] is True
    assert abs(p.tilt) <= META["tilt_max"] + 1e-9


def test_offer_point_towards_the_person():
    p = make([0] * 6)
    p.meta = dict(META, offer_bearing_deg=(-90.0, 90.0))
    right = p.offer_point(math.radians(90), 0.5, -0.323)
    ahead = p.offer_point(0.0, 1.2, -0.323)
    assert right[0] > 0.2 and abs(right[1] - 0.36) < 1e-9
    assert abs(ahead[1] - (0.36 + 0.16)) < 1e-9 and abs(ahead[2] - (-0.123)) < 1e-9


def test_rot_between_maps_vectors():
    a = np.array([1.0, 0, 0])
    for b in ([0, 0, 1.0], [0, -1.0, 0], [-1.0, 0, 0], [0.6, 0.0, 0.8]):
        Rm = runner.rot_between(a, np.array(b))
        assert np.allclose(Rm @ a, b, atol=1e-9)
        assert np.allclose(Rm @ Rm.T, np.eye(3), atol=1e-9)


def test_real_jaw_axis_turns_the_flange():
    p = make([0] * 6)
    p.jaw_turn = math.radians(45)
    out = p.step(dict(OBS))
    Rd = np.array(out["R"])
    F = Rd @ runner.rz(math.radians(-45))
    assert abs(out["pose"][5] - runner.rpy_deg(F)[2]) < 1e-9
    assert np.allclose(np.array(out["pose"][:3]) / 1000.0, np.array(out["tcp_target"]) - F @ p.tcp_off)


def test_gripper_needs_two_steps_in_a_row():
    p = make([0, 0, 0, 0, 0, 1])
    assert p.step(dict(OBS))["close"] is False
    assert p.step(dict(OBS))["close"] is True
    p.sess.action[5] = -1
    assert p.step(dict(OBS))["close"] is True
    p.sess.action[5] = 1
    assert p.step(dict(OBS))["close"] is True
    p.sess.action[5] = -1
    p.step(dict(OBS))
    assert p.step(dict(OBS))["close"] is False


def test_offer_point_bearing_clamped_to_reach():
    p = make([0] * 6)
    p.meta = dict(META, offer_bearing_deg=(-45.0, 90.0))
    far_left = p.offer_point(math.radians(-90), 0.5, -0.323)
    edge = p.offer_point(math.radians(-45), 0.5, -0.323)
    assert np.allclose(far_left, edge)


def test_rotation_helpers_round_trip():
    for rpy in ([180.0, 0.0, -90.0], [170.0, -12.0, 45.0], [30.0, 20.0, 10.0]):
        Rm = runner.rpy_matrix(rpy)
        assert np.allclose(runner.rpy_matrix(runner.rpy_deg(Rm)), Rm, atol=1e-9)
        assert np.allclose(runner.rotvec_matrix(runner.rotvec(Rm)), Rm, atol=1e-9)


class FakeKinAt(FakeKin):
    """The flange as FakeKin's, with the grasp point at (x, y) mm."""
    def __init__(self, x, y, up=150.0):
        super().__init__(up)
        self.x, self.y = x, y

    def fk(self, joints_deg):
        T = super().fk(joints_deg)
        T[:2, 3] += [self.x - 270.0, self.y - 310.0]
        return T


def test_grasp_point_kept_out_of_the_column():
    p = make([0, -1, 0, 0, 0, 0])
    p.meta = dict(META, column_keep=[0.09, 0.165])
    p.kin = FakeKinAt(0.0, 170.0)
    assert abs(p.step(dict(OBS))["tcp_target"][1] - 0.165) < 1e-9
    p = make([0, -1, 0, 0, 0, 0])
    p.kin = FakeKinAt(0.0, 170.0)
    assert abs(p.step(dict(OBS))["tcp_target"][1] - 0.155) < 1e-6      # without the key: as before

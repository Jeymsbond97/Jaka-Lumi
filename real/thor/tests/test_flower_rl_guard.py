"""Offline check of the flower body guard's joint goal (rl/flower/flower_env.py guard_goal): a stopped arm is held at
the joints where the stop began, not at the joints it sagged to (goal = q each step let gravity pull it into the body)."""
import pytest

torch = pytest.importorskip("torch")
fe = pytest.importorskip("rl.flower.flower_env")


def test_guard_holds_where_the_stop_began():
    q0 = torch.tensor([[0.0, 1.0, 0.0, 0.0, 0.0, 0.0]])
    ik_goal = q0 + 0.01
    on, hold = torch.tensor([False]), torch.zeros(1, 6)
    goal, hold, on = fe.guard_goal(torch.tensor([True]), on, hold, q0, ik_goal)
    assert torch.equal(goal, q0) and bool(on)
    sagged = q0 - 0.05                                     # the arm sank while stopped
    goal, hold, on = fe.guard_goal(torch.tensor([True]), on, hold, sagged, ik_goal)
    assert torch.equal(goal, q0)                           # still the latched joints, not the sagged ones


def test_guard_free_passes_the_ik_goal():
    q = torch.zeros(2, 6)
    ik_goal = torch.ones(2, 6)
    goal, _, on = fe.guard_goal(torch.tensor([False, True]), torch.tensor([True, False]), torch.zeros(2, 6), q, ik_goal)
    assert torch.equal(goal[0], ik_goal[0]) and torch.equal(goal[1], q[1])
    assert on.tolist() == [False, True]


def test_streak_reward_grows_with_the_still_run_and_caps():
    at = torch.tensor([True, True, True, False])
    streak = torch.tensor([1, 5, 30, 0])
    r = fe.streak_reward(at, streak, 10)
    assert torch.allclose(r, torch.tensor([0.1, 0.5, 1.0, 0.0]))


def test_drive_randomisation_off_by_default_and_scaled_when_set():
    cfg = pytest.importorskip("rl.flower.flower_env_cfg")
    assert cfg.drive_dr_term(cfg.FlowerEnvCfg().drive_dr) is None
    term = cfg.drive_dr_term((0.5, 1.5, 0.8, 1.2))
    assert term.mode == "startup" and term.params["operation"] == "scale"
    assert term.params["damping_distribution_params"] == (0.5, 1.5)
    assert term.params["stiffness_distribution_params"] == (0.8, 1.2)


def test_held_track_replaces_only_held_tracked_readings():
    read = torch.zeros(3, 3)
    fresh = torch.ones(3, 3)
    out = fe.held_track_reading(read, fresh, torch.tensor([True, False, True]))
    assert out[:, 0].tolist() == [1.0, 0.0, 1.0]

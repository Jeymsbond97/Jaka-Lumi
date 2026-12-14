"""Offline checks of the flower checkpoint surgery (rl/flower/ckpt_tools.py) on small stand-in checkpoints: the std cap
and learning rate of a teacher fine-tune, and the student-as-PPO-actor checkpoint that rsl_rl's PPO can load."""
import pytest

torch = pytest.importorskip("torch")
from rl.flower import ckpt_tools as ct  # noqa: E402


def model(n_in, rnn=False):
    sd = {"obs_normalizer._mean": torch.zeros(1, n_in), "obs_normalizer._var": torch.ones(1, n_in),
          "obs_normalizer._std": torch.ones(1, n_in), "obs_normalizer.count": torch.tensor(0),
          "distribution.std_param": torch.tensor([3.0, 0.1, 5.0]), "mlp.0.weight": torch.zeros(4, n_in),
          "mlp.0.bias": torch.zeros(4)}
    if rnn:
        sd["rnn.rnn.weight_ih_l0"] = torch.zeros(12, n_in)
    return sd


def ppo_ckpt():
    actor, critic = model(5), model(5)
    critic.pop("distribution.std_param")
    group = {"lr": 1.5e-5, "betas": (0.9, 0.999), "eps": 1e-8, "weight_decay": 0.0, "params": list(range(5))}
    return {"actor_state_dict": actor, "critic_state_dict": critic,
            "optimizer_state_dict": {"state": {0: {}}, "param_groups": [group]}, "iter": 6950, "infos": None}


def test_cap_std_caps_only_large_std_and_sets_lr():
    src = ppo_ckpt()
    out = ct.cap_std(src, max_std=1.0, lr=1e-4)
    assert out["actor_state_dict"]["distribution.std_param"].tolist() == pytest.approx([1.0, 0.1, 1.0])
    assert out["optimizer_state_dict"]["param_groups"][0]["lr"] == 1e-4
    assert src["actor_state_dict"]["distribution.std_param"][0] == 3.0       # the source stays as it was


def test_student_ppo_counts_actor_then_critic_params():
    student = {"student_state_dict": model(4, rnn=True), "teacher_state_dict": model(5), "iter": 2849,
               "infos": {"teacher": "t.pt", "student_from": "s.pt"}}
    out = ct.student_ppo(student, ppo_ckpt(), lr=5e-5, std=0.2)
    assert ct.n_params(out["actor_state_dict"]) == 4 and ct.n_params(out["critic_state_dict"]) == 2
    g = out["optimizer_state_dict"]["param_groups"][0]
    assert g["params"] == list(range(6)) and g["lr"] == 5e-5 and g["betas"] == (0.9, 0.999)
    assert out["optimizer_state_dict"]["state"] == {}
    assert out["actor_state_dict"]["distribution.std_param"].tolist() == pytest.approx([0.2] * 3)
    assert out["actor_state_dict"]["mlp.0.weight"].shape == (4, 4)


def test_student_ppo_loads_into_torch_adam():
    student = {"student_state_dict": model(4, rnn=True), "iter": 1}
    out = ct.student_ppo(student, ppo_ckpt(), lr=5e-5)
    params = [torch.nn.Parameter(torch.zeros(1)) for _ in range(6)]
    opt = torch.optim.Adam(params, lr=1.0)
    opt.load_state_dict(out["optimizer_state_dict"])
    assert opt.param_groups[0]["lr"] == 5e-5


def test_distill_from_ppo_puts_the_actor_under_a_new_teacher():
    template = {"student_state_dict": model(4, rnn=True), "teacher_state_dict": model(5), "iter": 2400,
                "optimizer_state_dict": {"state": {0: {}}, "param_groups": [{"lr": 1e-3, "betas": (0.9, 0.999),
                                                                               "params": list(range(4))}]}}
    sp = ppo_ckpt()
    sp["actor_state_dict"] = model(4, rnn=True)
    sp["iter"] = 2750
    teacher = ppo_ckpt()
    teacher["actor_state_dict"]["mlp.0.bias"] = torch.ones(4)
    out = ct.distill_from_ppo(sp, template, teacher, lr=1e-4)
    assert out["iter"] == 2750 and out["optimizer_state_dict"]["state"] == {}
    g = out["optimizer_state_dict"]["param_groups"][0]
    assert g["lr"] == 1e-4 and g["params"] == list(range(4)) and g["betas"] == (0.9, 0.999)
    assert torch.equal(out["teacher_state_dict"]["mlp.0.bias"], torch.ones(4))
    assert out["student_state_dict"]["rnn.rnn.weight_ih_l0"].shape == (12, 4)

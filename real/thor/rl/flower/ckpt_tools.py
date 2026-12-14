"""Checkpoint surgery for the flower runs (rsl_rl 5.x checkpoints, plain torch dicts).

    # a teacher PPO checkpoint with its action noise capped and a new learning rate (fine-tune with less noise)
    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/ckpt_tools.py cap <ppo model.pt> <out.pt> --max_std 1.0 --lr 1e-4

    # a distilled student as the actor of a PPO run (Lumi-Flower-StudentRL-v0), the teacher's critic as its critic
    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/ckpt_tools.py student_ppo <student model.pt> <teacher model.pt> \
        <out.pt> --lr 5e-5 [--std 0.1]

    # a student PPO actor back into a distillation checkpoint under a (new) teacher's actor, to distil it further
    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/ckpt_tools.py distill <student PPO model.pt> \
        <distillation model.pt (format template)> <teacher model.pt> <out.pt> --lr 1e-4

The PPO optimiser holds the actor's parameters, then the critic's (rsl_rl PPO: chain(actor, critic)); a fresh Adam state
with the teacher's parameter group settings is written for the student run, so Adam starts its moments anew.
"""
from __future__ import annotations

import argparse
import copy

NORM = "obs_normalizer."


def n_params(state_dict: dict) -> int:
    """Learnable tensors in an rsl_rl model state dict (the observation normaliser's entries are buffers)."""
    return sum(1 for k in state_dict if not k.startswith(NORM))


def cap_std(ckpt: dict, max_std: float | None = None, lr: float | None = None) -> dict:
    """A copy of a PPO checkpoint with the actor's std capped at max_std and the optimiser's learning rate set."""
    out = copy.deepcopy(ckpt)
    if max_std is not None:
        sp = out["actor_state_dict"]["distribution.std_param"]
        sp.clamp_(max=max_std)
    if lr is not None:
        for g in out["optimizer_state_dict"]["param_groups"]:
            g["lr"] = lr
    return out


def student_ppo(student: dict, teacher: dict, lr: float, std: float | None = None) -> dict:
    """A PPO checkpoint whose actor is the distilled student and whose critic is the teacher PPO run's critic."""
    actor = copy.deepcopy(student["student_state_dict"])
    critic = copy.deepcopy(teacher["critic_state_dict"])
    if std is not None:
        actor["distribution.std_param"].fill_(std)
    group = {k: v for k, v in teacher["optimizer_state_dict"]["param_groups"][0].items() if k != "params"}
    group["lr"] = lr
    group["params"] = list(range(n_params(actor) + n_params(critic)))
    return {"actor_state_dict": actor, "critic_state_dict": critic,
            "optimizer_state_dict": {"state": {}, "param_groups": [group]},
            "iter": student.get("iter", 0),
            "infos": {"student_from": (student.get("infos") or {}).get("student_from"),
                      "teacher": (student.get("infos") or {}).get("teacher")}}


def distill_from_ppo(ppo: dict, template: dict, teacher: dict, lr: float) -> dict:
    """A distillation checkpoint whose student is a student PPO run's actor and whose teacher is a teacher PPO run's
    actor; the optimiser takes the template's (an earlier distillation checkpoint) group settings, a fresh Adam
    state and the learning rate lr."""
    student = copy.deepcopy(ppo["actor_state_dict"])
    group = {k: v for k, v in template["optimizer_state_dict"]["param_groups"][0].items() if k != "params"}
    group["lr"] = lr
    group["params"] = list(range(n_params(student)))
    return {"student_state_dict": student, "teacher_state_dict": copy.deepcopy(teacher["actor_state_dict"]),
            "optimizer_state_dict": {"state": {}, "param_groups": [group]},
            "iter": ppo.get("iter", 0), "infos": {}}


def main(argv=None):
    import torch

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cap")
    c.add_argument("ckpt"), c.add_argument("out")
    c.add_argument("--max_std", type=float), c.add_argument("--lr", type=float)
    s = sub.add_parser("student_ppo")
    s.add_argument("student"), s.add_argument("teacher"), s.add_argument("out")
    s.add_argument("--lr", type=float, default=5e-5), s.add_argument("--std", type=float)
    d = sub.add_parser("distill")
    d.add_argument("ppo"), d.add_argument("template"), d.add_argument("teacher"), d.add_argument("out")
    d.add_argument("--lr", type=float, default=1e-4)
    a = ap.parse_args(argv)
    load = lambda p: torch.load(p, map_location="cpu", weights_only=False)  # noqa: E731
    if a.cmd == "cap":
        out = cap_std(load(a.ckpt), a.max_std, a.lr)
        print("std", out["actor_state_dict"]["distribution.std_param"].tolist())
    elif a.cmd == "distill":
        out = distill_from_ppo(load(a.ppo), load(a.template), load(a.teacher), a.lr)
        out["infos"] = {"student_from": a.ppo, "teacher": a.teacher}
    else:
        out = student_ppo(load(a.student), load(a.teacher), a.lr, a.std)
        out["infos"]["student_ckpt"], out["infos"]["critic_from"] = a.student, a.teacher
    torch.save(out, a.out)
    print("wrote", a.out)


if __name__ == "__main__":
    main()

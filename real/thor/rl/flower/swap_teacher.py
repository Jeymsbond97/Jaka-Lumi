"""Keep training a flower student under a better teacher: the student checkpoint (distillation) with its teacher
replaced by the actor of a newer teacher PPO checkpoint. Resume the distillation from the output with --checkpoint.

    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/swap_teacher.py <student model.pt> <teacher model.pt> <out.pt>
"""
import sys

import torch

student, teacher, out = sys.argv[1:4]
s = torch.load(student, map_location="cpu", weights_only=False)
t = torch.load(teacher, map_location="cpu", weights_only=False)
s["teacher_state_dict"] = t["actor_state_dict"]
s.setdefault("infos", {})
s["infos"] = dict(s["infos"] or {}, teacher=teacher, student_from=student)
torch.save(s, out)
print("wrote", out)

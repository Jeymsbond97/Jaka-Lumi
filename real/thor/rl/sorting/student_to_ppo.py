"""Make the starting checkpoint for the student's PPO fine-tuning: the distilled student as the actor and the
teacher's critic (it already values states from the simulator's truth, the critic's observations here too).

    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/sorting/student_to_ppo.py <student model.pt> <teacher model.pt>         <fresh model_0.pt of Lumi-Sort-StudentRL-v0> <out.pt>

The fresh checkpoint (one iteration of the task from scratch) supplies the rest a PPO checkpoint carries (optimizer).
"""
import sys

import torch

student, teacher, fresh, out = sys.argv[1:5]
s = torch.load(student, map_location="cpu", weights_only=False)
t = torch.load(teacher, map_location="cpu", weights_only=False)
f = torch.load(fresh, map_location="cpu", weights_only=False)
f["actor_state_dict"] = s["student_state_dict"]
f["critic_state_dict"] = t["critic_state_dict"]
# the distilled student explores almost nothing (std 0.1): PPO needs room to find what imitation could not
f["actor_state_dict"]["distribution.std_param"] = torch.full_like(f["actor_state_dict"]["distribution.std_param"], 0.3)
f["iter"] = 0
f["infos"] = {"from_student": student, "critic_from_teacher": teacher}
torch.save(f, out)
print("wrote", out)

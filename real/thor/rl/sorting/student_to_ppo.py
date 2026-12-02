"""Make the starting checkpoint for the student's PPO fine-tuning: the distilled student as the actor and the
teacher's critic (it already values states from the simulator's truth, the critic's observations here too).

    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/sorting/student_to_ppo.py <student model.pt> <teacher model.pt>         <fresh model_0.pt of Lumi-Sort-StudentRL-v0> <out.pt>

The fresh checkpoint (one iteration of the task from scratch) supplies the rest a PPO checkpoint carries (optimizer).
"""
import sys

import torch


def pad_critic(ckpt, extra, out):
    """The critic of a PPO checkpoint widened by `extra` observations (appended, weights zero): it values states as
    before and can learn to use the new inputs. Used when the critic starts seeing the student's view too."""
    c = torch.load(ckpt, map_location="cpu", weights_only=False)
    cr = c["critic_state_dict"]
    for k, fill in (("obs_normalizer._mean", 0.0), ("obs_normalizer._var", 1.0), ("obs_normalizer._std", 1.0)):
        cr[k] = torch.cat([cr[k], torch.full((1, extra), fill)], 1)
    cr["mlp.0.weight"] = torch.cat([cr["mlp.0.weight"], torch.zeros(cr["mlp.0.weight"].shape[0], extra)], 1)
    c["optimizer_state_dict"]["state"] = {}     # Adam's moments were for the old shapes: it starts them again
    c["iter"] = 0
    torch.save(c, out)
    print("wrote", out)


if len(sys.argv) > 1 and sys.argv[1] == "pad-critic":       # student_to_ppo.py pad-critic <in.pt> <extra> <out.pt>
    pad_critic(sys.argv[2], int(sys.argv[3]), sys.argv[4])
    sys.exit(0)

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

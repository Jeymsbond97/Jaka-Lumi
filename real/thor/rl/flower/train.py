"""Train the flower policy with rsl_rl in Isaac Lab, on the Thor's GPU (teacher PPO by default).

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/train.py \
        --num_envs 1024 --viz none [--task Lumi-Flower-Distill-v0 --checkpoint <teacher model_N.pt>]
    IsaacLab/.venv/bin/tensorboard --logdir logs/rsl_rl --host 0.0.0.0 --port 6007

Runs go to logs/rsl_rl/lumi_flower*/<date_time>/ under the folder it is started from.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import rl.flower  # noqa: E402,F401  registers the tasks

from isaaclab_rl.entrypoints import run_train_cli  # noqa: E402

if __name__ == "__main__":
    argv = sys.argv[1:]
    if "--task" not in argv:
        argv = ["--task", "Lumi-Flower-v0", *argv]
    if "--rl_library" not in argv:
        argv = ["--rl_library", "rsl_rl", *argv]
    sys.exit(run_train_cli(argv))

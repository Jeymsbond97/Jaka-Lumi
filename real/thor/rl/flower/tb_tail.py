"""Print the last values of a training run's TensorBoard scalars (mean over the last N iterations), to follow a run
from the console:  IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/tb_tail.py logs/rsl_rl/lumi_flower/<run> [N]"""
import sys
from pathlib import Path

from tensorboard.backend.event_processing.event_accumulator import EventAccumulator

KEYS = ("Metrics/success_rate", "Metrics/given_per_episode", "Metrics/picks_per_episode", "Metrics/slips_per_episode",
        "Metrics/drops_per_episode", "Metrics/off_table", "Metrics/closest_upright_to_offer_m", "Episode_Steps/held", "Episode_Steps/lifted",
        "Episode_Steps/upright", "Episode_Steps/at_offer", "Curriculum/stage", "Train/mean_reward",
        "Episode_Reward/table", "Episode_Reward/progress", "Loss/distillation", "Loss/behavior")


def main():
    run = Path(sys.argv[1])
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    ea = EventAccumulator(str(run), size_guidance={"scalars": 0})
    ea.Reload()
    tags = ea.Tags()["scalars"]
    out = []
    for k in KEYS:
        t = next((t for t in tags if t.endswith(k)), None)
        if t is None:
            continue
        ev = ea.Scalars(t)
        last = ev[-n:]
        out.append(f"{k.split('/')[-1]} {sum(e.value for e in last) / len(last):.3f}")
    step = max((ea.Scalars(t)[-1].step for t in tags), default=0)
    print(f"it {step}: " + ", ".join(out))


if __name__ == "__main__":
    main()

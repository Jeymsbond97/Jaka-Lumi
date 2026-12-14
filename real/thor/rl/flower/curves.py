"""Learning curves of the flower runs: a CSV and a PNG from the TensorBoard logs of a chain of runs (one run resumed
from the last), with the measured evaluation points (record_policy.py --evaluate logs) on top.

    IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/curves.py --name teacher --out rl/flower/media \
        --runs lumi_flower/2026-12-11_14-08-05 lumi_flower/2026-12-14_11-01-27 ... --evals ~/bdiag

Each --runs entry is <log family>/<run dir> under ~/isaaclab-spike/logs/rsl_rl. Evaluation logs are found by their
names, ev3_<run dir>_model_<it>_s<stage>_<case>.log, and read for "episodes with a hand-over = X % (95 % interval
lo-hi %)".
"""
from __future__ import annotations

import argparse
import csv
import glob
import re
from pathlib import Path

LOGS = Path.home() / "isaaclab-spike" / "logs" / "rsl_rl"
TAGS = ("Metrics/success_rate", "Train/mean_reward", "Policy/mean_std")
SPLITS = {("1", "random"): "stage 1", ("2", "random"): "stage 2", ("2", "reach"): "far zone"}
EVAL_RE = re.compile(r"episodes with a hand-over = ([\d.]+) % \(95 % interval ([\d.]+)-([\d.]+) %\)")
NAME_RE = re.compile(r"ev3_(.+)_model_(\d+)_s(\d)_(\w+)\.log$")


def parse_eval(text: str):
    """(success %, lo %, hi %) from a record_policy.py --evaluate log, or None."""
    m = EVAL_RE.search(text)
    return tuple(float(v) for v in m.groups()) if m else None


def eval_points(run_dirs, folder, spans=None):
    """[(it, split, pct, lo, hi)] of the evaluation logs of these runs in folder; spans {run dir: (first it, end it)}
    keeps each run's points inside its own span (a resumed run repeats its parent's checkpoint numbers)."""
    out = []
    for f in glob.glob(str(Path(folder) / "ev3_*.log")):
        m = NAME_RE.search(Path(f).name)
        if not m or m.group(1) not in run_dirs or (m.group(3), m.group(4)) not in SPLITS:
            continue
        if spans and m.group(1) in spans and not spans[m.group(1)][0] <= int(m.group(2)) < spans[m.group(1)][1]:
            continue
        r = parse_eval(Path(f).read_text(errors="ignore"))
        if r:
            out.append((int(m.group(2)), SPLITS[(m.group(3), m.group(4))], *r))
    return sorted(out)


def scalars(run):
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    data = {}
    for fn in sorted(glob.glob(str(LOGS / run / "events.out.tfevents.*"))):
        ea = EventAccumulator(fn, size_guidance={"scalars": 0})
        ea.Reload()
        for t in TAGS:
            if t in ea.Tags()["scalars"]:
                for e in ea.Scalars(t):
                    data.setdefault(e.step, {})[t] = e.value
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", required=True)
    ap.add_argument("--runs", nargs="+", required=True)
    ap.add_argument("--evals", default=str(Path.home() / "bdiag"))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent / "media"))
    ap.add_argument("--smooth", type=int, default=50)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = {}
    for run in a.runs:                       # a later run overwrites the iterations it repeats
        for it, vals in scalars(run).items():
            rows[it] = dict(vals, run=run)
    its = sorted(rows)
    with open(out / f"curves_{a.name}_train.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["iteration", "run", *TAGS])
        for it in its:
            w.writerow([it, rows[it]["run"], *[rows[it].get(t, "") for t in TAGS]])
    firsts = [min((i for i in its if rows[i]["run"] == r), default=10 ** 9) for r in a.runs]
    spans = {Path(r).name: (firsts[k], firsts[k + 1] if k + 1 < len(a.runs) else 10 ** 9)
             for k, r in enumerate(a.runs)}
    pts = eval_points({Path(r).name for r in a.runs}, a.evals, spans)
    with open(out / f"curves_{a.name}_eval.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["iteration", "split", "success_pct", "ci95_lo", "ci95_hi"])
        w.writerows(pts)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    fig, ax = plt.subplots(2, 1, figsize=(9, 7), sharex=True)
    sr = np.array([rows[i].get(TAGS[0], np.nan) for i in its], float)
    k = max(1, a.smooth)
    def smooth(y):                           # a trailing mean, no edge dips
        c = np.cumsum(np.insert(np.nan_to_num(y), 0, 0.0))
        n = np.minimum(np.arange(1, len(y) + 1), k)
        return (c[1:] - c[np.maximum(np.arange(1, len(y) + 1) - k, 0)]) / n
    sm = smooth(sr)
    ax[0].plot(its, 100 * sm, color="0.6", lw=1, label=f"training success (stochastic, {k}-it mean)")
    for split, col in (("stage 1", "C0"), ("stage 2", "C1"), ("far zone", "C2")):
        p = [x for x in pts if x[1] == split]
        if p:
            x = np.array([q[0] for q in p])
            y, lo, hi = (np.array([q[i] for q in p]) for i in (2, 3, 4))
            ax[0].errorbar(x, y, yerr=[y - lo, hi - y], fmt="o-", color=col, ms=3, lw=1, capsize=2,
                           label=f"eval {split} (256 episodes, 95 % CI)")
    ax[0].set_ylabel("hand-over success %")
    ax[0].legend(fontsize=7, loc="lower right")
    ax[0].grid(alpha=0.3)
    rw = np.array([rows[i].get(TAGS[1], np.nan) for i in its], float)
    ax[1].plot(its, smooth(rw), color="C3", lw=1)
    ax[1].set_ylabel("mean episode reward")
    ax[1].set_xlabel("PPO iteration")
    ax[1].grid(alpha=0.3)
    for r in a.runs[1:]:
        first = min((i for i in its if rows[i]["run"] == r), default=None)
        if first is not None:
            for x in ax:
                x.axvline(first, color="k", lw=0.5, ls=":")
    fig.suptitle(f"Lumi flower hand-over, {a.name}")
    fig.tight_layout()
    fig.savefig(out / f"curves_{a.name}.png", dpi=130)
    print("wrote", out / f"curves_{a.name}.png", len(its), "iterations,", len(pts), "eval points")


if __name__ == "__main__":
    main()

"""Record or evaluate a trained flower policy: loads a checkpoint (model_<iteration>.pt), writes an mp4 from Isaac Lab's
Newton view (one table close up, or a grid of scenes) for a chosen case, or with --evaluate runs N episodes and
prints the success with its Wilson 95 % interval (as rl/sorting/record_policy.py). Prints its result and stays: end
it by PID with plain kill.

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/record_policy.py \
        --checkpoint logs/rsl_rl/lumi_flower/<run>/model_300.pt --case random --seconds 30 --viz newton
    ... --evaluate 1000 --num_envs 256 --viz none

Cases: random (as in training), far (grip point at the reach edge), slip (the rose is knocked out while lifting,
every pick), left / right / front (the person there), lying (dropped from 10-15 cm, any roll).
Clips go to rl/flower/media/ (not in git): <run>_it<it>_<case>_<shot>_0000.mp4
"""
import argparse
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from isaaclab.app import add_launcher_args, launch_simulation

parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
parser.add_argument("--checkpoint", required=True)
parser.add_argument("--stage", type=int, default=2)
parser.add_argument("--case", default="random", choices=("random", "far", "reach", "slip", "left", "right", "front", "lying"))
parser.add_argument("--shot", choices=("close", "grid"), default="close")
parser.add_argument("--seconds", type=float, default=40.0)
parser.add_argument("--seed", type=int, default=7)
parser.add_argument("--out", default="media")
parser.add_argument("--offer", default=None, help="x,y,dz: the hand-over centre and height, if trained with others")
parser.add_argument("--inhand", type=float, default=0.0, help="share of episodes starting with the rose in hand")
parser.add_argument("--evaluate", type=int, default=0, help="no clip: this many episodes, success with 95 %% interval")
parser.add_argument("--num_envs", type=int, default=256)
parser.add_argument("--task", default="Lumi-Flower-v0")
parser.add_argument("--no-slips", action="store_true")
parser.add_argument("--open-yaw-max", type=float, default=None, help="open-jaw yaw clamp top (rad)")
parser.add_argument("--head-minus-x", type=int, default=None, help="1/0: force the open-jaw yaw rule (default: as trained)")
parser.add_argument("--held-track", default=None, help="p,noise_m: the held-stalk tracker ablation (default: as trained)")
parser.add_argument("--stress", type=float, default=1.0, help="camera noise / bias / dropout times this (student)")
add_launcher_args(parser)
args, _ = parser.parse_known_args()

import torch  # noqa: E402

from isaaclab.envs.utils.video_recorder_cfg import VideoRecorderCfg  # noqa: E402
from isaaclab.utils.seed import configure_seed  # noqa: E402
from isaaclab_rl.rsl_rl import RslRlVecEnvWrapper, create_rsl_rl_runner, handle_deprecated_rsl_rl_cfg  # noqa: E402
from isaaclab_rl.rsl_rl.utils import check_rsl_rl_version  # noqa: E402
from isaaclab_visualizers.newton import NewtonGLVisualizerCfg  # noqa: E402

from rl.flower.agents.rsl_rl_distillation_cfg import FlowerDistillationRunnerCfg  # noqa: E402
from rl.flower.agents.rsl_rl_ppo_cfg import FlowerPPORunnerCfg  # noqa: E402
from rl.flower.agents.rsl_rl_student_ppo_cfg import FlowerStudentPPORunnerCfg  # noqa: E402
from rl.flower.flower_env import FlowerEnv  # noqa: E402
from rl.flower.flower_env_cfg import (FlowerDistillEnvCfg, FlowerEnvCfg, FlowerStudentRLEnvCfg,  # noqa: E402
                                      run_setting)


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0, 0.0
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return p, c - h, c + h


def apply_case(cfg):
    c = args.case
    if c == "far":
        cfg.spawn_lo, cfg.spawn_hi = (0.40, 0.38), (0.52, 0.48)
    elif c == "reach":
        cfg.far_frac = 1.0                # every rose in the far reachable band (far_r, far_bearing)
    elif c == "slip":
        cfg.slip_prob = 1.0
    elif c in ("left", "right", "front"):
        b = {"left": (-90.0, -60.0), "right": (60.0, 90.0), "front": (-10.0, 10.0)}[c]
        cfg.person_bearing_deg = b
    elif c == "lying":
        cfg.drop_h = (0.10, 0.15)
    if args.no_slips:
        cfg.slip_prob = 0.0


def main():
    ckpt = Path(args.checkpoint).resolve()
    it = re.search(r"model_(\d+)\.pt", ckpt.name).group(1)
    student = args.task in ("Lumi-Flower-Distill-v0", "Lumi-Flower-StudentRL-v0")
    student_rl = args.task == "Lumi-Flower-StudentRL-v0"
    cfg = (FlowerStudentRLEnvCfg() if student_rl else FlowerDistillEnvCfg()) if student else FlowerEnvCfg()
    cfg.stage = args.stage
    lean = run_setting(ckpt, "reach_lean")
    if lean:
        cfg.reach_lean = lean                 # the outward lean the policy trained with
    keep = run_setting(ckpt, "column_keep")
    if keep:
        cfg.column_keep = keep                # the column keep-out it trained with (mirrored in runner.py)
    track = run_setting(ckpt, "held_track")
    if track:
        cfg.held_track = track                # the held-stalk tracker ablation it trained with
    if args.held_track:
        cfg.held_track = tuple(float(v) for v in args.held_track.split(","))
    guard = run_setting(ckpt, "body_guard")
    if guard:
        cfg.body_guard = guard                # the body guard it trained with (the robot has its own)
    cfg.stage_up = 9.0
    cfg.inhand_start = args.inhand        # the task as asked: every episode starts with the rose on the table
    cfg.pregrasp_start = 0.0
    if args.offer:
        x, y, dz = (float(v) for v in args.offer.split(","))
        cfg.offer_centre, cfg.offer_dz = (x, y), dz
    cfg.seed = args.seed
    apply_case(cfg)
    if args.open_yaw_max is not None:
        cfg.open_yaw_max = args.open_yaw_max
    if args.head_minus_x is not None:
        cfg.head_minus_x = bool(args.head_minus_x)
    if args.stress != 1.0:
        cfg.cam_bias_m *= args.stress
        cfg.cam_noise_m = tuple(v * args.stress for v in cfg.cam_noise_m)
        cfg.cam_angle_deg *= args.stress
        cfg.cam_dropout = min(0.9, cfg.cam_dropout * args.stress)
    if args.evaluate:
        cfg.scene.num_envs = args.num_envs
    elif args.shot == "close":
        cfg.scene.num_envs = 1
        eye, look = (0.70, 0.95, 0.05), (0.18, 0.36, -0.22)
    else:
        cfg.scene.num_envs = 9
        eye, look = (3.4, 5.6, 1.6), (0.2, 1.6, -0.5)
    if not args.evaluate:
        cfg.sim.visualizer_cfgs = [NewtonGLVisualizerCfg(headless=True, eye=eye, lookat=look, window_width=1280,
                                                         window_height=720, max_visible_envs=cfg.scene.num_envs,
                                                         visible_env_indices=list(range(cfg.scene.num_envs)),
                                                         randomly_sample_visible_envs=False)]
    fps = round(1 / (cfg.sim.dt * cfg.decimation))
    steps = int(args.seconds * fps)
    tag = "student" if student else "teacher"
    if not args.evaluate:
        cfg.video_recorders = [VideoRecorderCfg(
            source="visualizer:newton", output_dir=str(Path(__file__).resolve().parent / args.out),
            output_filename_prefix=f"{ckpt.parent.name}_it{it}_{tag}_{args.case}_{args.shot}", video_length=steps,
            fps=fps)]
    configure_seed(args.seed)
    with launch_simulation(cfg, args):
        env = FlowerEnv(cfg)
        agent = handle_deprecated_rsl_rl_cfg((FlowerStudentPPORunnerCfg() if student_rl else FlowerDistillationRunnerCfg())
                                             if student else FlowerPPORunnerCfg(), check_rsl_rl_version())
        agent.device = env.device
        wenv = RslRlVecEnvWrapper(env, clip_actions=agent.clip_actions)
        runner = create_rsl_rl_runner(wenv, agent)
        runner.load(str(ckpt))
        policy = runner.get_inference_policy(device=env.device)
        obs = wenv.get_observations()
        per_env = -(-args.evaluate // env.num_envs) if args.evaluate else 10 ** 9
        counted = torch.zeros(env.num_envs, dtype=torch.long, device=env.device)
        tot = {"episodes": 0, "success": 0, "given": 0, "picks": 0, "slips": 0, "drops": 0, "off": 0, "t_first": 0.0,
               "repick_after_slip": 0, "slip_eps": 0}
        n = 0
        while (n < steps + 5) if not args.evaluate else bool((counted < per_env).any()):
            # read the episode's counters before a reset clears them
            given, picks, slips, drops = env.given.clone(), env.picks.clone(), env.slips.clone(), env.drops.clone()
            first = env.first_given_step.clone()
            best = env.best_offer.clone()
            mind, ever, bear = env.min_dist.clone(), env.ever_held.clone(), env.bearing.clone()
            sfh = env.spawn_fh.clone()
            ups = env.up_s.clone()
            ptilt, pr = env.pick_tilt.clone(), env.pick_r.clone()
            deps, gad = env.drop_eps.clone(), env.given_after_drop.clone()
            rel = env.best_rel.clone()
            diag = torch.stack([env.near_n, env.near_still_n, env.near_v, env.streak_max.float(), env.near_w, env.near_tv, env.near_hw, env.near_rw,
                                env.held_pos, env.held_neg, env.up_pos, env.up_neg], -1).clone()
            length = env.episode_length_buf.clone()
            with torch.inference_mode():
                obs, _, dones, _ = wenv.step(policy(obs))
                policy.reset(dones)
            given_now = env.given_now.clone()
            take = dones.bool() & (counted < per_env)
            counted += take.long()
            if take.any():
                g = given[take] + given_now[take].float()   # + a hand-over on this step (stage 1 ends the episode there)
                tot["episodes"] += int(take.sum())
                tot["success"] += int((g > 0).sum())
                tot["given"] += int(g.sum())
                tot["picks"] += int(picks[take].sum())
                tot["slips"] += int(slips[take].sum())
                tot["drops"] += int(drops[take].sum())
                tot["off"] += int(env.off_now[take].sum())
                tot.setdefault("best", []).extend(best[take].tolist())
                tot.setdefault("rel", []).extend(rel[take][best[take] < 9].tolist())
                tot.setdefault("diag", []).extend(diag[take].tolist())
                first = torch.where((first < 0) & given_now, length, first)  # stage 1: this step
                ok = first[take] >= 0
                tot["t_first"] += float((first[take][ok].float() * env.step_dt).sum())
                # why a failed episode failed (first that applies)
                fail = (g <= 0)
                off_t = env.off_now[take]
                hit_b = fail & env.body_hit_now[take]
                fail = fail & ~hit_b
                cats = {"touched the robot body": hit_b,
                        "off the table, held": fail & off_t & env.off_held_now[take],
                        "off the table, dropped after a pick": fail & off_t & ~env.off_held_now[take] & ever[take],
                        "off the table, never held": fail & off_t & ~env.off_held_now[take] & ~ever[take],
                        "never near the stalk (>30 mm)": fail & ~off_t & ~ever[take] & (mind[take] > 0.03),
                        "near the stalk, never held": fail & ~off_t & ~ever[take] & (mind[take] <= 0.03),
                        "held, never head-up": fail & ~off_t & ever[take] & (best[take] >= 9),
                        "head-up, never within 50 mm of the point": fail & ~off_t & (best[take] < 9) & (best[take] > env.cfg.offer_tol),
                        "at the point, not still long enough": fail & ~off_t & (best[take] <= env.cfg.offer_tol)}
                far_up = cats["head-up, never within 50 mm of the point"]
                tot.setdefault("far_up", []).extend(zip(best[take][far_up].tolist(),
                                                        torch.rad2deg(bear[take][far_up]).tolist()))
                tot.setdefault("far_rel", []).extend((1000 * rel[take][far_up]).round().int().tolist())
                tot.setdefault("s_ok", []).extend(ups[take][(g > 0) & (ups[take] > 0)].tolist())
                tot.setdefault("s_far", []).extend(ups[take][far_up & (ups[take] > 0)].tolist())
                fh = sfh[take]
                u_ = fh[:, 2:] - fh[:, :2]
                u_ = u_ / torch.linalg.norm(u_, dim=-1, keepdim=True).clamp_min(1e-6)
                mid = fh[:, :2] + 0.155 * u_                       # the middle of the grippable stalk at the drop
                cls = torch.full_like(g, -1, dtype=torch.long)
                for i_, v_ in reversed(list(enumerate(cats.values()))):
                    cls = torch.where(v_, i_, cls)                  # the first failure class that applies
                tot["cat_names"] = list(cats)
                tot.setdefault("band", []).extend(zip(torch.linalg.norm(mid, dim=-1).tolist(), (g > 0).tolist(),
                                                      ptilt[take].tolist(), pr[take].tolist(), cls.tolist()))
                tot.setdefault("body", []).extend(env.body_min_done[take].tolist())
                tot.setdefault("body_pt", []).extend(env.body_pt_done[take].tolist())
                hk = take[env.body_hit_now[take]] if take.dtype != torch.bool else take & env.body_hit_now
                tot.setdefault("hit_info", []).extend(env.body_hit_info[hk].tolist())
                tot["hit_end"] = tot.get("hit_end", 0) + int(env.body_hit_now[take].sum())
                tot["hit_held"] = tot.get("hit_held", 0) + int(env.body_hit_held[take].sum())
                tot["hit_after_given"] = tot.get("hit_after_given", 0) + int((env.body_hit_now[take] & (g > 0)).sum())
                tot["drop_eps"] = tot.get("drop_eps", 0) + int(deps[take].sum())
                tot["given_after_drop"] = tot.get("given_after_drop", 0) + int((deps[take] & (gad[take] | given_now[take])).sum())
                offk = fail & off_t
                early = offk & ~ever[take] & (length[take] * env.step_dt < 3.0)
                tot.setdefault("off_early", []).extend((1000 * sfh[take][early]).round().int().tolist())
                tot.setdefault("off_t", []).extend((length[take][offk].float() * env.step_dt).tolist())
                for k_, v_ in cats.items():
                    tot.setdefault("fail", {}).setdefault(k_, 0)
                    tot["fail"][k_] += int(v_.sum())
                se = slips[take] > 0
                tot["slip_eps"] += int(se.sum())
                tot["repick_after_slip"] += int((se & (g > 0)).sum())
            n += 1
        e = max(tot["episodes"], 1)
        p, lo, hi = wilson(tot["success"], tot["episodes"])
        msg = (f"{'evaluated' if args.evaluate else 'recorded'} {tag} iteration {it}, case {args.case}, stage {args.stage}: "
               f"{tot['success']} of {tot['episodes']} episodes with a hand-over = {100 * p:.1f} % "
               f"(95 % interval {100 * lo:.1f}-{100 * hi:.1f} %); hand-overs per 40 s episode {tot['given'] / e:.2f}, "
               f"picks {tot['picks'] / e:.2f}, slips {tot['slips'] / e:.2f}, own drops {tot['drops'] / e:.2f}, "
               f"off the table {tot['off']}; mean time to the first hand-over "
               f"{tot['t_first'] / max(tot['success'], 1):.1f} s; episodes with a slip {tot['slip_eps']}, of them handed "
               f"over after a re-pick {tot['repick_after_slip']}; head up in {sum(b < 9 for b in tot.get('best', []))} "
               f"episodes, closest to the hand-over point then (median) "
               f"{1000 * sorted([b for b in tot.get('best', []) if b < 9] or [float('nan')])[len([b for b in tot.get('best', []) if b < 9]) // 2]:.0f} mm")
        if tot.get("fail"):
            msg += "; failed episodes: " + ", ".join(f"{k_} {v_}" for k_, v_ in tot["fail"].items())
        if tot.get("far_up"):
            import numpy as np
            fu = np.array(tot["far_up"])
            msg += (f"; head-up but far: closest (mm) median {1000 * np.median(fu[:, 0]):.0f}, person bearing (deg) "
                    f"{np.round(np.sort(fu[:, 1])).astype(int).tolist()}")
        if tot.get("off_t"):
            import numpy as np
            msg += f"; off the table after (s) {np.round(np.sort(np.array(tot['off_t'])), 1).tolist()}"
        if tot.get("body"):
            import numpy as np
            bm = np.array(tot["body"])
            msg += (f"; arm clearance to the robot body (mm, smallest per episode) quartiles "
                    f"{np.round(np.percentile(bm, [25, 50, 75]) * 1000).astype(int).tolist()}, "
                    f"under 20 mm in {int((bm < 0.02).sum())}, touching in {int((bm < 0).sum())} of {len(bm)} "
                    f"(ended by it {tot['hit_end']}: rose in hand {tot['hit_held']}, after a hand-over "
                    f"{tot['hit_after_given']}, at (tcp x y z, rose free end x y mm, arm point, step) "
                    f"{[[round(v * 1000) if i < 5 else int(v) for i, v in enumerate(r)] for r in tot['hit_info']]}); "
                    "the closest point there (upper arm 50 75 %, a3 a4 a5 a6 gripper tcp, then the segments a3-a4 ... "
                    "gripper-tcp at 50 75 %): " + str(np.bincount(np.array(tot["body_pt"])[bm < 0.02].astype(int),
                                                                     minlength=18).tolist()))
        if tot.get("band"):
            import numpy as np
            b_ = np.array(tot["band"], dtype=float)
            parts = []
            for lo_, hi_ in ((0.0, 0.40), (0.40, 0.50), (0.50, 0.60), (0.60, 9.0)):
                k_ = (b_[:, 0] >= lo_) & (b_[:, 0] < hi_)
                pk = k_ & (b_[:, 2] >= 0)
                parts.append(f"{lo_:.2f}-{hi_:.2f} m: {int(b_[k_, 1].sum())}/{int(k_.sum())} handed over, lean at the "
                             f"first pick median {np.degrees(np.median(b_[pk, 2])) if pk.any() else float('nan'):.0f} deg "
                             f"(max {np.degrees(b_[pk, 2].max()) if pk.any() else float('nan'):.0f}), picked in {int(pk.sum())}, "
                             "failed as " + ", ".join(f"{tot['cat_names'][int(ci)]} {int((b_[k_, 4] == ci).sum())}"
                                                       for ci in sorted(set(b_[k_, 4].tolist())) if ci >= 0))
            msg += "; by reach of the dropped rose (grippable middle from the arm base): " + "; ".join(parts)
            msg += (f"; episodes with an own drop {tot['drop_eps']}, of them handed over after it "
                    f"{tot['given_after_drop']}")
        if tot.get("s_far"):
            import numpy as np
            q_ = lambda v: np.round(1000 * np.percentile(np.array(v), [25, 50, 75])).astype(int).tolist() if v else []
            msg += (f"; held head-up at (mm from the free end, quartiles) handed over {q_(tot.get('s_ok', []))}, "
                    f"head-up but far {q_(tot['s_far'])}")
        if tot.get("far_rel"):
            msg += f"; head-up but far: the hand then relative to the point (mm) {tot['far_rel']}"
        if tot.get("off_early"):
            msg += f"; off the table within 3 s untouched, dropped at (free x y, head x y mm) {tot['off_early']}"
        if tot.get("rel"):
            import numpy as np
            r = np.array(tot["rel"]) * 1000
            msg += (f"; the hand then relative to the point (mm, median x y z) {np.median(r, 0).round().tolist()}, "
                    f"spread {np.percentile(r, 25, 0).round().tolist()} ... {np.percentile(r, 75, 0).round().tolist()}")
        if tot.get("diag"):
            import numpy as np
            dg = np.array(tot["diag"])
            nn = dg[:, 0].sum()
            msg += (f"; steps upright within {env.cfg.offer_tol * 1000:.0f} mm {nn / e:.1f} per episode, of them still "
                    f"{100 * dg[:, 1].sum() / max(nn, 1):.0f} %, head speed there {dg[:, 2].sum() / max(nn, 1):.3f} m/s, "
                    f"turn rate {dg[:, 4].sum() / max(nn, 1):.2f} rad/s, hand speed {dg[:, 5].sum() / max(nn, 1):.3f} m/s, "
                    f"hand turn {dg[:, 6].sum() / max(nn, 1):.2f} rad/s, rose turning in the fingers {dg[:, 7].sum() / max(nn, 1):.2f} rad/s, "
                    f"held steps with the head along gripper +x {dg[:, 8].sum():.0f} / -x {dg[:, 9].sum():.0f}, "
                    f"upright +x {dg[:, 10].sum():.0f} / -x {dg[:, 11].sum():.0f}, "
                    f"longest still run (median of episodes with one) "
                    f"{np.median(dg[dg[:, 3] > 0, 3]) if (dg[:, 3] > 0).any() else 0:.0f} steps")
        print(msg, flush=True)
        env.close()


if __name__ == "__main__":
    main()

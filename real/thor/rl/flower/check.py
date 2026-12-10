"""A scripted controller on the flower task (no learning): checks that the thin stalk can be gripped, lifted, turned
head-up and handed over in this physics before any training, and prints how often each stage is reached.

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/check.py \
        --num_envs 64 --seconds 30 --viz none [--record]
"""
import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from isaaclab.app import add_launcher_args, launch_simulation

parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
parser.add_argument("--num_envs", type=int, default=64)
parser.add_argument("--seconds", type=float, default=30.0)
parser.add_argument("--stage", type=int, default=1)
parser.add_argument("--record", action="store_true")
parser.add_argument("--grip_s", type=float, default=-1.0, help="grasp this far from the free end (m); < 0: the grippable point nearest the arm")
parser.add_argument("--seed", type=int, default=3)
parser.add_argument("--hz", type=int, default=400, help="physics rate")
parser.add_argument("--torsion", type=float, default=-1, help="rose torsional friction [m] (a test asset)")
parser.add_argument("--table_dz", type=float, default=0.0, help="table height +- this (kinematic table)")
add_launcher_args(parser)
args, _ = parser.parse_known_args()

import torch  # noqa: E402

from isaaclab.utils.seed import configure_seed  # noqa: E402

from rl.flower.flower_env import FlowerEnv  # noqa: E402
from rl.flower.flower_env_cfg import TABLE_Z, FlowerEnvCfg  # noqa: E402


def scripted(env):
    """Actions from the simulator's truth: over the stalk at grip_s, down, shut, lift while turning head-up, to the
    hand-over point."""
    tcp, Rg, _ = env._poses()
    free, ax, head, v, _ = env._rose()
    held, dist, s, c_s = env._held(tcp, Rg, free, ax)
    n = env.num_envs
    a = torch.zeros(n, 6, device=env.device)
    comfy = torch.tensor([0.27, 0.31, TABLE_Z], device=env.device)
    sg = ((comfy - free) * ax).sum(-1).clamp(0.05, 0.27) if args.grip_s < 0 else torch.full_like(free[:, 0], args.grip_s)
    g = free + sg[:, None] * ax
    g[:, 2] = torch.maximum(g[:, 2], env.table_belief + 0.0035)
    above = g.clone()
    above[:, 2] += 0.05
    dxy = torch.linalg.norm((tcp - g)[:, :2], dim=-1)
    aligned = (Rg[:, :, 2] * torch.tensor([0, 0, -1.0], device=env.device)).sum(-1) > math.cos(math.radians(12))
    target = torch.where((dxy > 0.006)[:, None] | ~aligned[:, None], above, g)
    # held: lift, turn head-up, go to the hand-over point
    lifted_z = TABLE_Z + 0.12
    up_target = env.offer.clone()
    lift_t = tcp.clone()
    lift_t[:, 2] = torch.maximum(tcp[:, 2], torch.full_like(tcp[:, 2], lifted_z))
    hi_enough = (tcp[:, 2] - TABLE_Z) > 0.08
    held_target = torch.where(hi_enough[:, None], up_target, lift_t)
    target = torch.where(held[:, None], held_target, target)
    a[:, :3] = ((target - tcp) / env.cfg.step_m).clamp(-1, 1)
    # tilt: turn the stalk towards upright once off the table
    y = Rg[:, :, 1]
    grad = torch.cross(y, ax, dim=-1)[:, 2]
    a[:, 4] = torch.where(held & hi_enough & (ax[:, 2] < 0.97), torch.sign(grad) * 0.7, torch.zeros_like(grad))
    # gripper: shut when at the stalk; open if shut on nothing
    at = torch.linalg.norm(tcp - g, dim=-1) < 0.004
    jaw = env.robot.data.joint_pos.torch[:, env.jaw_ids[0]]
    idle = (env.jaw_cmd - env.jaw_goal).abs() < 1e-6
    missed = env.close_cmd & idle & ~env.pending & (jaw < 0.0008)
    grip = torch.where(env.close_cmd, torch.ones(n, device=env.device), -torch.ones(n, device=env.device))
    grip = torch.where(at & aligned & ~env.close_cmd, torch.ones_like(grip), grip)
    grip = torch.where(missed, -torch.ones_like(grip), grip)
    a[:, 5] = grip
    env._dbg = (dxy[0].item(), bool(aligned[0]), [round(v, 3) for v in (target[0] - tcp[0]).tolist()], [round(v,3) for v in g[0].tolist()])
    return a


def main():
    cfg = FlowerEnvCfg()
    cfg.scene.num_envs = 1 if args.record else args.num_envs
    cfg.stage = args.stage
    cfg.stage_up = 2.0
    cfg.seed = args.seed
    if args.torsion >= 0:
        from rl.flower import scene
        p = scene.rose_usd(write=True, torsion=args.torsion, path=scene.OUT / f"rose_t{args.torsion:g}.usda")
        cfg.scene.rose.spawn.usd_path = str(p)
    if args.table_dz > 0:
        from rl.flower.flower_env_cfg import FlowerSceneDRCfg
        cfg.scene = FlowerSceneDRCfg(num_envs=cfg.scene.num_envs, env_spacing=2.5, replicate_physics=True)
        cfg.table_dz_m = args.table_dz
    cfg.sim.dt = 1.0 / args.hz
    cfg.decimation = args.hz // 10
    cfg.sim.render_interval = cfg.decimation
    if args.record:
        from isaaclab.envs.utils.video_recorder_cfg import VideoRecorderCfg
        from isaaclab_visualizers.newton import NewtonGLVisualizerCfg
        cfg.sim.visualizer_cfgs = [NewtonGLVisualizerCfg(headless=True, eye=(0.62, 0.80, -0.02), lookat=(0.20, 0.33, -0.27),
                                                         window_width=1280, window_height=720, max_visible_envs=1,
                                                         visible_env_indices=[0], randomly_sample_visible_envs=False)]
        fps = round(1 / (cfg.sim.dt * cfg.decimation))
        cfg.video_recorders = [VideoRecorderCfg(source="visualizer:newton",
                                                output_dir=str(Path(__file__).resolve().parent / "media"),
                                                output_filename_prefix="scripted_check", video_length=int(args.seconds * fps),
                                                fps=fps)]
    configure_seed(args.seed)
    with launch_simulation(cfg, args):
        env = FlowerEnv(cfg)
        env.reset()
        steps = int(args.seconds * 10)
        seen = {k: torch.zeros(env.num_envs, dtype=torch.bool, device=env.device) for k in ("held", "lifted", "upright", "given")}
        given_total = 0
        for t in range(steps):
            with torch.inference_mode():
                a = scripted(env)
                env.step(a)
            tcp, Rg, _ = env._poses()
            free, ax, head, v, _ = env._rose()
            held, dist, s, c_s = env._held(tcp, Rg, free, ax)
            seen["held"] |= held
            seen["lifted"] |= held & ((c_s[:, 2] - TABLE_Z) > 0.05)
            seen["upright"] |= held & (ax[:, 2] > math.cos(math.radians(25)))
            seen["given"] |= env.given_now
            given_total += int(env.given_now.sum())
            if t % 5 == 0 and t < 0:
                zd = Rg[0, :, 2]
                print(f"   dbg held {int(held[0])} close {int(env.close_cmd[0])} jaw {env.robot.data.joint_pos.torch[0, env.jaw_ids[0]].item()*1000:.2f} ax {[round(v,2) for v in ax[0].tolist()]} s {s[0].item():.3f} dist {dist[0].item()*1000:.1f} {getattr(env, '_dbg', None)}", flush=True)
                print(f"   dbg tcp {[round(v,3) for v in tcp[0].tolist()]} fingers {[round(v,2) for v in zd.tolist()]} "
                      f"Rdes z {[round(v,2) for v in env.R_des[0, :, 2].tolist()]} yaw {env.yaw[0].item():.2f} tilt {env.tilt[0].item():.2f} "
                      f"q {[round(v,2) for v in env.robot.data.joint_pos.torch[0, env.arm_ids].tolist()]}", flush=True)
            if not hasattr(env, "_watch") and held.any():
                env._watch = int(held.nonzero()[0])
            if hasattr(env, "_watch") and t % 3 == 0 and t < 200:
                k = env._watch
                print(f"   w{k} t{t} held {int(held[k])} close {int(env.close_cmd[k])} jaw {env.robot.data.joint_pos.torch[k, env.jaw_ids[0]].item()*1000:.2f} "
                      f"ax {[round(v,2) for v in ax[k].tolist()]} grip z {1000*(c_s[k,2].item()-TABLE_Z):.0f} tcp z {1000*(tcp[k,2].item()-TABLE_Z):.0f} "
                      f"s {s[k].item():.3f} dist {dist[k].item()*1000:.1f} tilt {env.tilt[k].item():.2f} fingers {[round(v,2) for v in Rg[k,:,2].tolist()]}", flush=True)
            if t % 50 == 0:
                print(f"t {t / 10:5.1f}s " + " ".join(f"{k} {int(v.sum())}" for k, v in seen.items()) +
                      f" | jaw {env.robot.data.joint_pos.torch[0, env.jaw_ids[0]].item() * 1000:.2f} mm"
                      f" tcp-g {dist[0].item() * 1000:.1f} mm, rose z {free[0, 2].item():.3f}", flush=True)
        b = env.best_offer[env.best_offer < 9]
        print("head up in", len(b), "scenes; closest to the hand-over point then (mm):",
              sorted(round(1000 * v) for v in b.tolist())[:20], "offer z over table (mm)",
              round(1000 * float((env.offer[:, 2] - env.table_true).mean())))
        print("table tops (mm):", [round(1000 * v, 1) for v in env.table_true[:8].tolist()])
        print("result over", env.num_envs, "scenes:", " ".join(f"{k} {int(v.sum())}" for k, v in seen.items()),
              "hand-overs", given_total, flush=True)
        env.close()


if __name__ == "__main__":
    main()

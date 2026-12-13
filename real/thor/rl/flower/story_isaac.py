"""The flower showcase story in Isaac Lab: one continuous run of a trained flower policy (teacher or student
checkpoint) in the flower task (FlowerEnv, Newton / MuJoCo-Warp physics) with a few injected events, rendered from
the Newton viewer at 1080p 30 fps. The same story as sim/flower/story.py (MuJoCo):

- the policy picks the rose; on the way up the grip loosens twice (injected through the task's own slip: the
  gripper is forced open and the rose gets a small push), so it drops back onto the table and the policy picks again;
- the third time the policy brings it head up to the hand-over point and holds it still for a second (the task's
  hand-over rule);
- a scripted person (drawn only, sim/flower/person.py) takes it: the rose's velocity follows the hand; the gripper
  opens; the person holds it, then lays it back on the table and lets go with a small toss (free fall);
- the policy picks it again and offers it again; the person takes it.

The arm only ever moves by the policy; while the person has the rose the policy is paused and the arm holds still
(the robot's skill waits after a release).

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/story_isaac.py \
        --checkpoint logs/rsl_rl/lumi_flower/2026-12-11_14-08-05/model_6900.pt --seed 1 --video out.mp4 --viz newton
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sim" / "flower"))

from isaaclab.app import add_launcher_args, launch_simulation

parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
parser.add_argument("--checkpoint", required=True)
parser.add_argument("--task", default="Lumi-Flower-v0")
parser.add_argument("--seed", type=int, default=1)
parser.add_argument("--video", default=None, help="mp4 to write (1080p 30 fps); none: run only")
parser.add_argument("--events", default=None)
parser.add_argument("--bearing", type=float, default=65.0)
parser.add_argument("--usd", default=None, help="robot USD to use instead of rl/flower/assets (e.g. a fresh conversion)")
parser.add_argument("--max-pick-s", type=float, default=35.0)
add_launcher_args(parser)
args, _ = parser.parse_known_args()

import numpy as np  # noqa: E402
import torch  # noqa: E402

import person as P  # noqa: E402
import rose as R  # noqa: E402
from isaaclab.utils.math import matrix_from_quat, quat_from_euler_xyz  # noqa: E402
from isaaclab.utils.seed import configure_seed  # noqa: E402
from isaaclab_rl.rsl_rl import RslRlVecEnvWrapper, create_rsl_rl_runner, handle_deprecated_rsl_rl_cfg  # noqa: E402
from isaaclab_rl.rsl_rl.utils import check_rsl_rl_version  # noqa: E402
from isaaclab_visualizers.newton import NewtonGLVisualizerCfg  # noqa: E402

from rl.flower.agents.rsl_rl_distillation_cfg import FlowerDistillationRunnerCfg  # noqa: E402
from rl.flower.agents.rsl_rl_ppo_cfg import FlowerPPORunnerCfg  # noqa: E402
from rl.flower.flower_env import FlowerEnv  # noqa: E402
from rl.flower.flower_env_cfg import FLOOR_Z, TABLE_C, TABLE_HALF, TABLE_Z, FlowerDistillEnvCfg, FlowerEnvCfg, run_setting  # noqa: E402

S_HAND = 0.39            # as sim/flower/story.py
TAU = 0.03
SLIP_H = 0.07
SLIP_KICK = 0.06
PDIST = 0.8
INTRO_S, HOLD_S, OUTRO_S = 3.0, 2.0, 4.0


def smooth(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def rotvec(Rm):
    """Axis-angle vector of a 3x3 rotation (numpy)."""
    c = max(-1.0, min(1.0, (np.trace(Rm) - 1) / 2))
    a = math.acos(c)
    if a < 1e-6:
        return np.zeros(3)
    v = np.array([Rm[2, 1] - Rm[1, 2], Rm[0, 2] - Rm[2, 0], Rm[1, 0] - Rm[0, 1]])
    s = math.sin(a)
    if s < 1e-4:                     # near 180 deg: rare here
        w, V = np.linalg.eigh((Rm + Rm.T) / 2)
        return V[:, -1] * a
    return v / (2 * s) * a


def slerp_R(R0, R1, t):
    return R0 @ _exp(t * rotvec(R0.T @ R1))


def _exp(v):
    a = np.linalg.norm(v)
    if a < 1e-9:
        return np.eye(3)
    k = v / a
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def quat_xyzw(m):
    """(x, y, z, w) of a 3x3 rotation (warp's order)."""
    w = math.sqrt(max(0.0, 1 + m[0, 0] + m[1, 1] + m[2, 2])) / 2
    x = math.copysign(math.sqrt(max(0.0, 1 + m[0, 0] - m[1, 1] - m[2, 2])) / 2, m[2, 1] - m[1, 2])
    y = math.copysign(math.sqrt(max(0.0, 1 - m[0, 0] + m[1, 1] - m[2, 2])) / 2, m[0, 2] - m[2, 0])
    z = math.copysign(math.sqrt(max(0.0, 1 - m[0, 0] - m[1, 1] + m[2, 2])) / 2, m[1, 0] - m[0, 1])
    return x, y, z, w


def lying_R(angle):
    x = np.array([math.cos(angle), math.sin(angle), 0.0])
    z = np.array([0.0, 0.0, 1.0])
    return np.stack([x, np.cross(z, x), z], 1)


class StoryEnv(FlowerEnv):
    """The flower task with the story's hooks: a fixed first rose, a fixed person, slips armed by the story, the
    hand-over kept (no throw-back), the person's hold on the rose and a frame grab inside the physics loop."""

    def __init__(self, cfg, **kw):
        self.story_ready = False
        super().__init__(cfg, **kw)
        self.carry = None
        self.paused = False
        self.given_flag = False
        self.slip_flag = False
        self.frame_cb = None
        self.t = 0.0
        self.story_ready = True

    def _person_reset(self, ids):
        c = self.cfg
        b = math.radians(args.bearing)
        self.bearing[ids] = b
        self.pdist[ids] = PDIST
        lo, hi = c.person_dist_m
        k = (PDIST - lo) / (hi - lo)
        r = c.offer_reach[0] + k * (c.offer_reach[1] - c.offer_reach[0])
        bb = min(max(b, math.radians(c.offer_bearing_deg[0])), math.radians(c.offer_bearing_deg[1]))
        self.offer[ids, 0] = c.offer_centre[0] + r * math.sin(bb)
        self.offer[ids, 1] = c.offer_centre[1] + r * math.cos(bb)
        self.offer[ids, 2] = self.table_true[ids] + c.offer_dz

    def _spawn_rose(self, ids, drop_h, at_hand=None):
        super()._spawn_rose(ids, drop_h, at_hand)
        # the story's start: the rose lies in front of Lumi, as in the MuJoCo story
        m, d = len(ids), self.device
        ang = math.radians(160.0)
        u = torch.tensor([math.cos(ang), math.sin(ang)], device=d)
        free = torch.tensor([0.18, 0.42], device=d) - 0.15 * u
        pitch = -math.asin((R.HEAD_R - R.STALK_R) / R.HEAD_X)
        quat = quat_from_euler_xyz(torch.zeros(m, device=d), torch.full((m,), pitch, device=d), torch.full((m,), ang, device=d))
        pos = torch.cat([free.repeat(m, 1), (self.table_true[ids] + R.STALK_R + 0.004)[:, None]], -1)
        self.rose.write_root_pose_to_sim_index(root_pose=torch.cat([pos + self.scene.env_origins[ids], quat], -1), env_ids=ids)
        self.rose.write_root_velocity_to_sim_index(root_velocity=torch.zeros(m, 6, device=d), env_ids=ids)
        if self.cfg.student_obs:
            ax = torch.cat([u * math.cos(pitch), torch.tensor([-math.sin(pitch)], device=d)])[None].repeat(m, 1)
            self._camera_reset(ids, pos, pos + R.HEAD_X * ax)

    def _mid_episode_events(self, alive):
        c, d = self.cfg, self.device
        if bool((self.given_now & alive).any()):
            self.given_flag = True                      # kept: the story's person takes it (no throw-back)
        ids = (self.slip_now & alive).nonzero().flatten()
        if len(ids):
            # the task's slip (forced open + a small push), armed by the story
            self._open_now(ids, lockout=5)
            vel = torch.zeros(len(ids), 6, device=d)
            vel[:, :2] = (torch.rand(len(ids), 2, device=d) * 2 - 1) * c.slip_kick
            self.rose.write_root_velocity_to_sim_index(root_velocity=vel + self._rose_vel(ids), env_ids=ids)
            self.slip_armed[ids] = False
            self.slips[ids] += 1
            self.slip_flag = True

    def _get_dones(self):
        done, time_out = super()._get_dones()
        if self.story_ready and (self.carry is not None or self.paused):
            # the rose in the person's hand is not "off the table"
            done = torch.zeros_like(done)
        return done, time_out

    def _pre_physics_step(self, actions):
        if self.paused:
            # the policy is paused: the arm holds where it is, the gripper stays as it is
            tcp, _, _ = self._poses()
            self.target = tcp.clone()
            return
        super()._pre_physics_step(actions)

    def _apply_action(self):
        super()._apply_action()
        if not self.story_ready:
            return
        if self.hand_path is not None:
            self.hand_path(self.t)
        if self.carry is not None:
            self._drive_rose()
        if self.frame_cb is not None and self.t >= self.frame_t:
            self.frame_cb(self)
            self.frame_t += 1.0 / 30.0
        self.t += self.physics_dt

    hand_path = None
    frame_t = 0.0

    def rose_np(self):
        pose = self.rose.data.root_pose_w.torch[0]
        o = (pose[:3] - self.scene.env_origins[0]).cpu().numpy()
        Rr = matrix_from_quat(pose[None, 3:7])[0].cpu().numpy()
        return o, Rr

    def _drive_rose(self):
        tgt, Rt, vt = self.carry
        o, Rr = self.rose_np()
        pt = o + S_HAND * Rr[:, 0]
        w = rotvec(Rt @ Rr.T) / TAU
        v_pt = (tgt - pt) / TAU + vt
        com = o + R.com_x() * Rr[:, 0]
        v_com = v_pt + np.cross(w, com - pt)
        vel = torch.tensor(np.concatenate([v_com, w])[None], dtype=torch.float32, device=self.device)
        self.rose.write_root_velocity_to_sim_index(root_velocity=vel, env_ids=torch.tensor([0], device=self.device))


class Story:
    def __init__(self, env, wenv, policy):
        self.env, self.wenv, self.policy = env, wenv, policy
        self.obs = wenv.get_observations()
        self.events = []
        e = env
        e.carry = None
        self.offer = e.offer[0].cpu().numpy()
        come_from = math.radians(args.bearing) - math.radians(10)
        self.stand, self.facing = P.stand_for(self.offer + np.array([0, 0, 0.12]), math.pi / 2 - come_from, FLOOR_Z,
                                              dist=0.50)
        Rp = P._frame(self.facing)
        base = np.array([*self.stand, FLOOR_Z])
        self.hand_rest = base + Rp @ np.array([0.22, 0.06, 0.82])
        self.hand_chest = base + Rp @ np.array([0.10, 0.32, 1.12])
        self.hand = self.hand_rest.copy()
        self.zero = torch.zeros(1, 6, device=e.device)

    @property
    def t(self):
        return self.env.t

    def mark(self, name):
        self.events.append((round(self.t, 2), name))
        print(f"{self.t:6.1f} s  {name}", flush=True)

    def step(self, act=True):
        with torch.inference_mode():
            a = self.policy(self.obs) if act else self.zero
            self.obs, _, dones, _ = self.wenv.step(a)
        if bool(dones.any()):
            raise RuntimeError("the episode ended (the rose left the table or the arm touched the body)")

    def wait(self, seconds, act=False):
        for _ in range(int(round(seconds / 0.1))):
            self.step(act)

    def held_state(self):
        e = self.env
        tcp, Rg, _ = e._poses()
        free, ax, head, v, w = e._rose()
        held, dist, s, c_s = e._held(tcp, Rg, free, ax)
        return bool(held[0]), ax[0].cpu().numpy(), c_s[0].cpu().numpy(), tcp[0].cpu().numpy()

    def move_rose(self, a, b, Ra, Rb, T):
        e = self.env
        t0 = self.t

        def path(t):
            s = min(max((t - t0) / T, 0.0), 1.0)
            k = smooth(s)
            self.hand = a + k * (b - a)
            e.carry = (self.hand.copy(), slerp_R(Ra, Rb, k), 6 * s * (1 - s) / T * (b - a))
        e.hand_path = path
        self.wait(T)
        e.hand_path = None

    def run(self):
        e = self.env
        e.slip_h[:] = SLIP_H
        e.slip_armed[:] = False
        self.wait(INTRO_S, act=False)
        self.mark("pick")
        handovers, slips = 0, 0
        while handovers < 2:
            e.slip_armed[:] = slips < 2
            t_start, offer_marked = self.t, False
            e.given_flag = False
            while True:
                if self.t - t_start > args.max_pick_s:
                    return False, f"no hand-over within {args.max_pick_s:.0f} s (hand-overs {handovers}, slips {slips})"
                e.slip_flag = False
                self.step()
                held, ax, c, tcp = self.held_state()
                up = held and ax[2] > math.cos(math.radians(25))
                if up and not offer_marked and slips >= 2:
                    self.mark("offer" if handovers == 0 else "re-pick and offer")
                    offer_marked = True
                if e.slip_flag:
                    slips += 1
                    self.mark("slip")
                    self.wait(0.6, act=True)
                    self.mark("re-pick")
                    e.slip_armed[:] = slips < 2
                    t_start = self.t
                    continue
                if e.given_flag:
                    break
            handovers += 1
            # ---- the person takes it: the hand comes while the policy holds the rose still ----
            o, Rr = e.rose_np()
            grab = o + S_HAND * Rr[:, 0]
            h0, t0, T = self.hand.copy(), self.t, 1.4

            def reach(t, h0=h0, grab=grab, t0=t0):
                self.hand = h0 + smooth((t - t0) / T) * (grab - h0)
            e.hand_path = reach
            self.wait(T, act=True)
            e.hand_path = None
            o, Rr = e.rose_np()
            pt = o + S_HAND * Rr[:, 0]
            self.hand = pt
            e.carry = (pt.copy(), Rr.copy(), np.zeros(3))
            self.mark("person takes it")
            e.paused = True                                  # the policy pauses; the arm holds
            e._open_now(torch.tensor([0], device=e.device), lockout=0)   # the release
            self.wait(0.5)
            self.move_rose(pt, self.hand_chest, Rr, Rr, 1.3)
            self.wait(HOLD_S)
            if handovers == 2:
                self.mark("the person keeps it")
                self.wait(OUTRO_S)
                return True, "story told"
            self.mark("person returns it")
            Rl = lying_R(math.radians(200.0))
            drop_c = np.array([0.22, 0.42, TABLE_Z + 0.07])
            drop_pt = drop_c + (S_HAND - 0.17) * Rl[:, 0]
            above = drop_pt + np.array([0.0, 0.0, 0.16])             # over the table first, then down
            self.move_rose(self.hand_chest, above, Rr, Rl, 1.0)
            self.move_rose(above, drop_pt, Rl, Rl, 0.6)
            e.carry = None                                   # let go with a small toss towards Lumi
            vel = e._rose_vel(torch.tensor([0], device=e.device))
            vel[:, :3] += torch.tensor([0.0, -0.20, -0.10], device=e.device)
            e.rose.write_root_velocity_to_sim_index(root_velocity=vel, env_ids=torch.tensor([0], device=e.device))
            hand_from, t1 = self.hand.copy(), self.t

            def back(t, hand_from=hand_from, t1=t1):
                up = hand_from + np.array([0.0, 0.0, 0.18])          # up and away from the table, then down
                if t - t1 < 0.5:
                    self.hand = hand_from + smooth((t - t1) / 0.5) * (up - hand_from)
                else:
                    self.hand = up + smooth((t - t1 - 0.5) / 1.1) * (self.hand_rest - up)
            e.hand_path = back
            self.wait(1.6)
            e.hand_path = None
            e.paused = False
            e.at_offer[:] = 0
            if hasattr(self.policy, "reset"):
                self.policy.reset(torch.ones(1, dtype=torch.bool, device=e.device))
            self.mark("re-pick")
            slips = 2
        return True, "story told"


class Film:
    def __init__(self, env, story, path):
        import imageio_ffmpeg
        self.viz = env.sim._visualizers[0]
        self.story = story
        self.origin = env.scene.env_origins[0].cpu().numpy()
        self.w = imageio_ffmpeg.write_frames(path, (1920, 1080), fps=30, codec="libx264", quality=None, macro_block_size=1,
                                             output_params=["-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p"])
        self.w.send(None)
        self.n = 0
        import newton
        import warp as wp
        self.nt, self.wp = newton, wp
        self.meshes = {}
        self.one = wp.array([wp.vec3(1.0, 1.0, 1.0)], dtype=wp.vec3)
        self.mat = wp.array([wp.vec4(0.5, 0.0, 0.0, 0.0)], dtype=wp.vec4)

    def _shapes(self):
        nt, wp = self.nt, self.wp
        viewer = self.viz._viewer
        st = self.story
        parts = P.parts(st.stand, st.facing, st.hand, FLOOR_Z)
        # the table's legs (looks; the task's table is the top only), as the MuJoCo scene
        h = (TABLE_Z - 0.03 - FLOOR_Z) / 2
        for sx in (-0.55, 0.55):
            for sy in (-0.30, 0.30):
                parts.append(("box", (0.02, 0.02, h), np.array([TABLE_C[0] + sx, TABLE_C[1] + sy, FLOOR_Z + h]),
                              np.eye(3), (0.93, 0.93, 0.92, 1.0)))
        for k, (kind, size, pos, Rm, rgba) in enumerate(parts):
            q = quat_xyzw(np.asarray(Rm, float))
            p = np.asarray(pos, float) + self.origin
            xf = wp.array([wp.transform(wp.vec3(*p), wp.quat(*q))], dtype=wp.transform)
            col = wp.array([wp.vec3(*rgba[:3])], dtype=wp.vec3)
            # own meshes under own names: log_shapes' cached /geometry/<type>_<n> paths get reused by the scene's own
            # shapes in this viewer (the figure came out with the robot's and the rose's meshes)
            key = (kind, tuple(round(float(v), 5) for v in size))
            mesh = self.meshes.get(key)
            if mesh is None:
                mesh = f"/story_mesh/m{len(self.meshes)}"
                gt = {"capsule": nt.GeoType.CAPSULE, "sphere": nt.GeoType.SPHERE, "box": nt.GeoType.BOX}[kind]
                viewer.log_geo(mesh, int(gt), tuple(float(v) for v in size), 0.0, True, hidden=True)
                self.meshes[key] = mesh
            viewer.log_instances(f"/story/p{k}", mesh, xf, self.one, col, self.mat)

    def __call__(self, env):
        s = env.t
        # the same slow swing as the MuJoCo film (MuJoCo's azimuth / elevation / distance around the same point)
        look = np.array([0.24, 0.33, -0.07])
        dist = 1.90 - 0.15 * math.sin(s / 45.0)
        az = math.radians(292.0 + 12.0 * math.sin(s / 30.0))
        el = math.radians(-17.0)
        fwd = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
        eye = look - dist * fwd
        self.viz.set_camera_view(tuple(eye + self.origin), tuple(look + self.origin))
        self.viz._viewer.camera.fov = 45.0                 # MuJoCo's free camera (fovy 45)
        self._shapes()
        frame = self.viz.render_rgb_array()
        self.w.send(np.ascontiguousarray(frame[:, :, :3]))
        self.n += 1

    def close(self):
        self.w.close()


def main():
    ckpt = Path(args.checkpoint).resolve()
    student = args.task == "Lumi-Flower-Distill-v0"
    cfg = FlowerDistillEnvCfg() if student else FlowerEnvCfg()
    cfg.stage = 2
    lean = run_setting(ckpt, "reach_lean")
    if lean:
        cfg.reach_lean = lean
    guard = run_setting(ckpt, "body_guard")
    if guard:
        cfg.body_guard = guard
    cfg.stage_up = 9.0
    cfg.inhand_start = 0.0
    cfg.pregrasp_start = 0.0
    cfg.far_frac = 0.0
    cfg.slip_prob = 0.0
    cfg.slip_kick = SLIP_KICK
    cfg.episode_length_s = 400.0
    cfg.seed = args.seed
    cfg.scene.num_envs = 1
    if args.usd:
        cfg.scene.robot.spawn.usd_path = args.usd
    if args.video:
        cfg.sim.visualizer_cfgs = [NewtonGLVisualizerCfg(headless=True, eye=(0.7, 0.95, 0.05), lookat=(0.2, 0.4, -0.2),
                                                         window_width=1920, window_height=1080, max_visible_envs=1,
                                                         visible_env_indices=[0], randomly_sample_visible_envs=False,
                                                         enable_shadows=True, background_color=(0.92, 0.93, 0.95))]
    configure_seed(args.seed)
    with launch_simulation(cfg, args):
        env = StoryEnv(cfg)
        agent = handle_deprecated_rsl_rl_cfg(FlowerDistillationRunnerCfg() if student else FlowerPPORunnerCfg(),
                                             check_rsl_rl_version())
        agent.device = env.device
        wenv = RslRlVecEnvWrapper(env, clip_actions=agent.clip_actions)
        runner = create_rsl_rl_runner(wenv, agent)
        runner.load(str(ckpt))
        policy = runner.get_inference_policy(device=env.device)
        story = Story(env, wenv, policy)
        film = Film(env, story, args.video) if args.video else None
        env.frame_cb = film
        try:
            with torch.inference_mode():
                ok, why = story.run()
        except RuntimeError as exc:
            ok, why = False, str(exc)
        if film:
            film.close()
            print(f"wrote {args.video}: {film.n} frames", flush=True)
        print(f"seed {args.seed}: {'OK' if ok else 'FAILED'} ({why}), {env.t:.1f} s", flush=True)
        if args.events:
            Path(args.events).write_text(json.dumps({"ok": ok, "why": why, "seconds": env.t, "events": story.events},
                                                    indent=1))
        env.close()


if __name__ == "__main__":
    main()

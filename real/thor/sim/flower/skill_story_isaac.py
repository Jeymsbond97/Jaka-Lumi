"""The flower story of sim/flower/skill_story.py in Isaac Lab: the same Story (Lumi's flower skill planner at the real
speeds, the same injected slips and person) on Newton physics (the MuJoCo-Warp solver) instead of MuJoCo, filmed with
the Newton GL viewer from the same camera. Only the simulator under the Story changes: the arm's joint targets and the
gripper go to Isaac's drives, the rose is Isaac's rigid body and the skill re-plans from where Isaac puts it.

The robot is the MJCF of sim/flower/flower_real.xml (the real jaw yaw and tip) converted to a private USD
(~/flower_video/usd_real, see --usd); the table is the round table of flower_real.xml.

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/sim/flower/skill_story_isaac.py \
        --usd ~/flower_video/usd_real/lumi_robot/lumi_robot.usda --video out.mp4 --events out.json --viz newton
"""
import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from isaaclab.app import add_launcher_args, launch_simulation  # noqa: E402

parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
parser.add_argument("--usd", required=True, help="robot USD converted from flower_real.xml")
parser.add_argument("--video", default=None)
parser.add_argument("--events", default=None)
parser.add_argument("--test", action="store_true", help="the first pick and the offer only")
add_launcher_args(parser)
args, _ = parser.parse_known_args()

import numpy as np  # noqa: E402
import torch  # noqa: E402

try:
    import cv2  # noqa: F401
except ImportError:                                      # the skill's vision code is not used offline
    from unittest import mock
    sys.modules["cv2"] = mock.MagicMock()
import build  # noqa: E402
import person as P  # noqa: E402
import rose as R  # noqa: E402
import skill_story as S  # noqa: E402
import isaaclab.sim as sim_utils  # noqa: E402
from isaaclab.actuators import ImplicitActuatorCfg  # noqa: E402
from isaaclab.assets import AssetBaseCfg  # noqa: E402
from isaaclab.sim import RigidBodyMaterialCfg  # noqa: E402
from isaaclab.utils.math import matrix_from_quat, quat_from_euler_xyz  # noqa: E402
from isaaclab_visualizers.newton import NewtonGLVisualizerCfg  # noqa: E402

from rl.flower.flower_env import ARM_JOINTS, JAW_JOINTS, FlowerEnv  # noqa: E402
from rl.flower.flower_env_cfg import FlowerEnvCfg  # noqa: E402

TABLE_T = 0.03


class IsaacSim:
    """The Isaac side, the same calls as skill_story.MjSim: joint targets to stiff drives, the gripper by its drive,
    the rose free."""

    def __init__(self, env):
        self.env = env
        self.robot, self.rose_obj, self.scene = env.scene["robot"], env.scene["rose"], env.scene
        self.arm_ids = self.robot.find_joints(ARM_JOINTS, preserve_order=True)[0]
        self.jaw_ids = self.robot.find_joints(JAW_JOINTS, preserve_order=True)[0]
        self.grip_body = self.robot.find_bodies("gripper")[0][0]
        self.dev = env.device
        self.origin = env.scene.env_origins[0]
        self.dt = env.physics_dt
        self.t = 0.0
        self.ids = torch.tensor([0], device=self.dev)

    def _tensor(self, v):
        return torch.tensor(np.asarray(v, np.float32)[None], device=self.dev)

    def reset(self, q_deg, free, deg):
        q = self.robot.data.default_joint_pos.torch.clone()
        q[:, self.arm_ids] = self._tensor(np.radians(q_deg))
        q[:, self.jaw_ids] = R.JAW_STROKE
        self.robot.write_joint_position_to_sim_index(position=q, env_ids=self.ids)
        self.robot.write_joint_velocity_to_sim_index(velocity=torch.zeros_like(q), env_ids=self.ids)
        self.robot.set_joint_position_target_index(target=q[:, self.arm_ids], joint_ids=self.arm_ids, env_ids=self.ids)
        self.robot.set_joint_position_target_index(target=q[:, self.jaw_ids], joint_ids=self.jaw_ids, env_ids=self.ids)
        self.place_rose(free, deg)

    def place_rose(self, free, deg, lift=0.002):
        pitch = -math.asin((R.HEAD_R - R.STALK_R) / R.HEAD_X)
        z = torch.zeros(1, device=self.dev)
        quat = quat_from_euler_xyz(z, z + pitch, z + math.radians(deg))
        pos = self._tensor([free[0], free[1], build.TABLE_Z + R.STALK_R + lift]) + self.origin
        self.rose_obj.write_root_pose_to_sim_index(root_pose=torch.cat([pos, quat], -1), env_ids=self.ids)
        self.rose_obj.write_root_velocity_to_sim_index(root_velocity=torch.zeros(1, 6, device=self.dev),
                                                       env_ids=self.ids)
        self.scene.write_data_to_sim()
        self.scene.update(0.0)

    def step(self, q_deg, dq_deg, grip):
        self.robot.set_joint_position_target_index(target=self._tensor(np.radians(q_deg)), joint_ids=self.arm_ids)
        self.robot.set_joint_position_target_index(target=self._tensor([grip, grip]), joint_ids=self.jaw_ids)
        self.scene.write_data_to_sim()
        self.env.sim.step(render=False)
        self.scene.update(self.dt)
        self.t += self.dt

    def rose(self):
        pose = self.rose_obj.data.root_pose_w.torch[0]
        o = (pose[:3] - self.origin).cpu().numpy().astype(float)
        Rr = matrix_from_quat(pose[None, 3:7])[0].cpu().numpy().astype(float)
        return o, Rr

    def set_rose_vel(self, v, w):
        """v: the velocity of the rose's origin (the free end), w: angular, both world; Isaac takes the centre of mass's."""
        o, Rr = self.rose()
        com = o + R.com_x() * Rr[:, 0]
        v_com = np.asarray(v) + np.cross(w, com - o)
        self.rose_obj.write_root_velocity_to_sim_index(root_velocity=self._tensor(np.concatenate([v_com, w])),
                                                       env_ids=self.ids)

    def add_rose_vel(self, v):
        vel = self.rose_obj.data.root_vel_w.torch[0:1].clone()
        vel[:, :3] += self._tensor(v)
        self.rose_obj.write_root_velocity_to_sim_index(root_velocity=vel, env_ids=self.ids)

    def jaw_gap(self):
        return float(self.robot.data.joint_pos.torch[0, self.jaw_ids].sum())

    def tcp_pos(self):
        pose = self.robot.data.body_pose_w.torch[0, self.grip_body]
        Rg = matrix_from_quat(pose[None, 3:7])[0].cpu().numpy()
        return (pose[:3] - self.origin).cpu().numpy() + Rg @ np.asarray(R.TCP)


class Film:
    """The Newton GL viewer from the MuJoCo film's camera (same look-at point, distance, azimuth, elevation and lens);
    drawn on top: the person, the rose's petals and leaves (rose_look_parts), the table's pedestal and the walls."""

    def __init__(self, env, path):
        import imageio_ffmpeg
        import newton
        import warp as wp
        self.nt, self.wp = newton, wp
        self.viz = env.sim._visualizers[0]
        self.origin = env.scene.env_origins[0].cpu().numpy()
        self.w = imageio_ffmpeg.write_frames(path, (1920, 1080), fps=30, codec="libx264", quality=None,
                                             macro_block_size=1,
                                             output_params=["-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p"])
        self.w.send(None)
        self.n = 0
        self.meshes = {}
        self.one = wp.array([wp.vec3(1.0, 1.0, 1.0)], dtype=wp.vec3)
        self.mat = wp.array([wp.vec4(0.5, 0.0, 0.0, 0.0)], dtype=wp.vec4)
        self.looks = build.rose_look_parts()
        self._hide_rose_shapes()
        self.viz._viewer.show_ground = False               # the checker ground: a plain floor is drawn instead
        cx, cy = build.ROUND_C
        foot_h = 0.01
        ped_h = (build.TABLE_Z - TABLE_T - build.FLOOR_Z) / 2
        white, wall = (0.93, 0.93, 0.92, 1.0), (0.90, 0.88, 0.85, 1.0)
        self.fixed = [("cylinder", (0.045, ped_h), (cx, cy, build.FLOOR_Z + ped_h), np.eye(3), white),
                      ("cylinder", (0.24, foot_h), (cx, cy, build.FLOOR_Z + foot_h), np.eye(3), white),
                      ("box", (4.0, 4.0, 0.005), (0.6, 0.8, build.FLOOR_Z - 0.004), np.eye(3), (0.93, 0.91, 0.88, 1)),
                      ("box", (3.0, 0.02, 1.5), (0.6, -0.95, build.FLOOR_Z + 1.5), np.eye(3), wall),
                      ("box", (0.02, 3.0, 1.5), (2.2, 0.8, build.FLOOR_Z + 1.5), np.eye(3), wall)]

    def _hide_rose_shapes(self):
        """The rose's collision ball and boxes are drawn by the viewer too: made see-through (the drawn petals and
        leaves stand for them), else coloured like the bloom's centre and the leaves."""
        model = self.viz._viewer.model
        labels = list(getattr(model, "body_label", None) or getattr(model, "body_key", []))
        rose_bodies = [i for i, n in enumerate(labels) if "rose" in str(n).lower()]
        body = model.shape_body.numpy()
        kind = model.shape_type.numpy()
        hide = [s for s in range(len(body)) if body[s] in rose_bodies
                and int(kind[s]) in (int(self.nt.GeoType.SPHERE), int(self.nt.GeoType.BOX))]
        print(f"film: rose bodies {rose_bodies}, shapes made see-through {hide}", flush=True)
        if getattr(model, "shape_opacity", None) is not None:
            op = model.shape_opacity.numpy()
            op[hide] = 0.0
            model.shape_opacity.assign(op)
        if getattr(model, "shape_color", None) is not None:
            col = model.shape_color.numpy()
            for s in hide:
                col[s] = (0.34, 0.01, 0.04) if int(kind[s]) == int(self.nt.GeoType.SPHERE) else (0.18, 0.38, 0.14)
            model.shape_color.assign(col)

    def _draw(self, k, kind, size, pos, Rm, rgba):
        nt, wp = self.nt, self.wp
        viewer = self.viz._viewer
        q = S_quat_xyzw(np.asarray(Rm, float))
        p = np.asarray(pos, float) + self.origin
        xf = wp.array([wp.transform(wp.vec3(*p), wp.quat(*q))], dtype=wp.transform)
        col = wp.array([wp.vec3(*rgba[:3])], dtype=wp.vec3)
        key = (kind, tuple(round(float(v), 5) for v in size))
        mesh = self.meshes.get(key)
        if mesh is None:
            mesh = f"/story_mesh/m{len(self.meshes)}"
            gt = {"capsule": nt.GeoType.CAPSULE, "sphere": nt.GeoType.SPHERE, "box": nt.GeoType.BOX,
                  "ellipsoid": nt.GeoType.ELLIPSOID, "cylinder": nt.GeoType.CYLINDER}[kind]
            viewer.log_geo(mesh, int(gt), tuple(float(v) for v in size), 0.0, True, hidden=True)
            self.meshes[key] = mesh
        viewer.log_instances(f"/story/p{k}", mesh, xf, self.one, col, self.mat)

    def __call__(self, story):
        s = story.t
        look = np.array([0.18, 0.45, 0.02])                    # skill_story.Film.view
        dist = 3.10 - 0.06 * math.sin(s / 40.0)
        az = math.radians(300.0 + 4.0 * math.sin(s / 35.0))
        el = math.radians(-6.0)
        fwd = np.array([math.cos(el) * math.cos(az), math.cos(el) * math.sin(az), math.sin(el)])
        eye = look - dist * fwd
        self.viz.set_camera_view(tuple(eye + self.origin), tuple(look + self.origin))
        self.viz._viewer.camera.fov = S.FOVY
        parts = list(self.fixed)
        o, Rr = story.sim.rose()
        for kind, c, size, Rm, rgba in self.looks:
            parts.append((kind, size, o + Rr @ np.asarray(c, float), Rr @ Rm, rgba))
        if not story.test:
            parts += P.parts(story.stand, story.facing, story.hand, build.FLOOR_Z)
        for k, part in enumerate(parts):
            self._draw(k, *part)
        frame = self.viz.render_rgb_array()
        self.w.send(np.ascontiguousarray(frame[:, :, :3]))
        self.n += 1

    def close(self):
        self.w.close()


def S_quat_xyzw(m):
    w = math.sqrt(max(0.0, 1.0 + m[0, 0] + m[1, 1] + m[2, 2])) / 2.0
    if w > 1e-6:
        return ((m[2, 1] - m[1, 2]) / (4 * w), (m[0, 2] - m[2, 0]) / (4 * w), (m[1, 0] - m[0, 1]) / (4 * w), w)
    i = int(np.argmax(np.diag(m)))
    j, k = (i + 1) % 3, (i + 2) % 3
    r = math.sqrt(max(0.0, 1.0 + m[i, i] - m[j, j] - m[k, k]))
    q = [0.0, 0.0, 0.0, 0.0]
    q[i] = r / 2
    q[j] = (m[j, i] + m[i, j]) / (2 * r)
    q[k] = (m[k, i] + m[i, k]) / (2 * r)
    q[3] = (m[k, j] - m[j, k]) / (2 * r)
    return tuple(q)


def make_cfg():
    cfg = FlowerEnvCfg()
    cfg.scene.num_envs = 1
    cfg.episode_length_s = 1000.0
    cfg.scene.robot.spawn.usd_path = args.usd
    # the story's stiff servos (skill_story.ARM_KP / ARM_KV), the gripper as in the flower task
    cfg.scene.robot.actuators["arm_big"] = ImplicitActuatorCfg(joint_names_expr=["j[1-6]"], stiffness=S.ARM_KP,
                                                               damping=S.ARM_KV, effort_limit_sim=500.0)
    cfg.scene.robot.actuators.pop("arm_small", None)
    cx, cy = build.ROUND_C
    cfg.scene.table = AssetBaseCfg(
        prim_path="{ENV_REGEX_NS}/table",
        spawn=sim_utils.CylinderCfg(
            radius=build.ROUND_R, height=TABLE_T, axis="Z",
            collision_props=sim_utils.CollisionPropertiesCfg(),
            physics_material=RigidBodyMaterialCfg(static_friction=0.6, dynamic_friction=0.5),
            visual_material=sim_utils.PreviewSurfaceCfg(diffuse_color=(0.93, 0.93, 0.92))),
        init_state=AssetBaseCfg.InitialStateCfg(pos=(cx, cy, build.TABLE_Z - TABLE_T / 2)))
    cfg.scene.floor = AssetBaseCfg(prim_path="/World/floor", spawn=sim_utils.GroundPlaneCfg(color=(0.93, 0.91, 0.88)),
                                   init_state=AssetBaseCfg.InitialStateCfg(pos=(0.0, 0.0, build.FLOOR_Z)))
    if args.video:
        cfg.sim.visualizer_cfgs = [NewtonGLVisualizerCfg(headless=True, eye=(1.5, 2.5, 0.2), lookat=(0.18, 0.45, 0.0),
                                                         window_width=1920, window_height=1080, max_visible_envs=1,
                                                         visible_env_indices=[0], randomly_sample_visible_envs=False,
                                                         enable_shadows=True, background_color=(0.90, 0.88, 0.85),
                                                         enable_markers=False)]
    return cfg


def main():
    cfg = make_cfg()
    with launch_simulation(cfg, args):
        env = FlowerEnv(cfg)
        env.reset()
        sim = IsaacSim(env)
        story = S.Story(sim, test=args.test)
        film = Film(env, args.video) if args.video else None
        try:
            ok, why = story.run(frame_cb=film)
        except RuntimeError as exc:
            ok, why = False, str(exc)
        if film:
            film.close()
            print(f"wrote {args.video}: {film.n} frames", flush=True)
        print(f"{'OK' if ok else 'FAILED'} ({why}), {sim.t:.1f} s", flush=True)
        if args.events:
            Path(args.events).write_text(json.dumps({"ok": ok, "why": why, "seconds": sim.t, "events": story.events},
                                                    indent=1))
        env.close()


if __name__ == "__main__":
    main()

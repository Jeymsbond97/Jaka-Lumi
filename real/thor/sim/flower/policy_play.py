"""The sim-to-sim check of the flower policy: the exported student (rl/flower/policies/*.onnx + .json) run in the
MuJoCo scene (flower.xml) through the robot's own runner (rl/flower/runner.py FlowerPolicy.step: the same
observations, clamps and gripper logic the robot uses), with the same damped least squares IK as the Isaac task, the
binary Zimmer, and the same camera model for the rose (late, noisy, sometimes missing). Counts episodes with at
least one hand-over (head up within 25 deg, head still (< 0.10 m/s), within 5 cm of the hand-over point for 1 s) and prints the success
with its Wilson 95 % interval.

    MUJOCO_GL=egl .venv-sim/bin/python sim/flower/policy_play.py rl/flower/policies/<name>.onnx --episodes 200
    ... --video rl/flower/media/mujoco_<name>.mp4 --episodes 2

Physics: MuJoCo 2 ms steps (the Isaac task uses MuJoCo-Warp at 2.5 ms), the gripper drive as in Isaac (stiff, ~6 N).
"""
import argparse
import math
import sys
import time
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import build  # noqa: E402
import rose as R  # noqa: E402
from rl.flower.runner import FlowerPolicy  # noqa: E402

DT_POLICY = 0.1
JAW_SQUEEZE = -0.0005
GRIP_S = (0.02, R.GRIP_MAX - 0.01)


def seg_closest(p, a, b):
    ab = b - a
    t = float(np.clip(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-12), 0, 1))
    return a + t * ab, t


class MjKin:
    """robot/kinematics-like fk(joints deg) -> 4x4 flange (mm), from the MuJoCo model (for the runner)."""
    def __init__(self, m):
        self.m = m
        self.d = mujoco.MjData(m)
        self.adr = [m.jnt_qposadr[m.joint(f"j{i + 1}").id] for i in range(6)]
        self.site = m.site("flange").id

    def fk(self, joints_deg):
        self.d.qpos[self.adr] = np.radians(joints_deg)
        mujoco.mj_kinematics(self.m, self.d)
        T = np.eye(4)
        T[:3, :3] = self.d.site_xmat[self.site].reshape(3, 3)
        T[:3, 3] = self.d.site_xpos[self.site] * 1000.0
        return T

    def ik(self, pose, seed):
        return None


class Play:
    def __init__(self, onnx, seed, cam_scale=1.0, slips=0.0, dt=0.002, pad_solref=None, eq_solref=None, isaac_drives=True):
        self.m = mujoco.MjModel.from_xml_path(str(build.OUT))
        self.m.opt.timestep = dt
        if eq_solref:
            # the right jaw follows the left through an equality; at its default (0.02 s) the stalk pushes it
            # open by several mm, a parallel gripper that is not parallel
            self.m.eq_solref[:] = (eq_solref, 1.0)
        if pad_solref:
            # stiffer finger pads (MuJoCo raises a contact time constant below 2 x timestep to 2 x timestep, so a
            # smaller dt is needed for it): at dt 0.002 the 10 N pinch sank 1.5 mm per side into the 4.4 mm stalk
            for g in range(self.m.ngeom):
                if self.m.geom(g).name in ("pad_l", "pad_r") or self.m.geom_bodyid[g] == self.m.body("rose").id:
                    self.m.geom_solref[g] = (pad_solref, 1.0)
        self.d = mujoco.MjData(self.m)
        m = self.m
        a = m.actuator("gripper").id
        m.actuator_gainprm[a, 0] = 3000.0
        m.actuator_biasprm[a, 1] = -3000.0
        m.actuator_ctrlrange[a] = (-0.003, R.JAW_STROKE)
        m.actuator_forcerange[a] = (-R.GRIP_FORCE, R.GRIP_FORCE)
        self.isaac_drives = isaac_drives
        if isaac_drives:
            # the Isaac task's drives (rl/flower/flower_env_cfg.py ROBOT_CFG): damping 80 / 20 / 30 N s/m. The MJCF's
            # dampratio 1 gives only 28-45 (j1-j3) and 13 (j4-j6), an arm that rings where Isaac's settles
            for i in range(6):
                m.actuator_biasprm[m.actuator(f"j{i + 1}").id, 2] = -(80.0 if i < 3 else 20.0)
            m.actuator_biasprm[a, 2] = -30.0
        self.arm_adr = [m.jnt_qposadr[m.joint(f"j{i + 1}").id] for i in range(6)]
        self.arm_dof = [m.jnt_dofadr[m.joint(f"j{i + 1}").id] for i in range(6)]
        self.arm_act = [m.actuator(f"j{i + 1}").id for i in range(6)]
        self.jaw_adr = m.jnt_qposadr[m.joint("jaw_l").id]
        self.jaw_r_adr = m.jnt_qposadr[m.joint("jaw_r").id]
        self.grip_act = a
        self.rose_adr = m.jnt_qposadr[m.joint("rose").id]
        self.rose_dof = m.jnt_dofadr[m.joint("rose").id]
        self.rose_body = m.body("rose").id
        self.tcp = m.site("tcp").id
        self.person = m.body("person").mocapid[0]
        self.lim = np.array([m.jnt_range[m.joint(f"j{i + 1}").id] for i in range(6)]) * 0.97
        self.pol = FlowerPolicy(onnx, kinematics=MjKin(m), stalk_axis_deg=0.0)   # the sim hand
        self.rng = np.random.default_rng(seed)
        self.cam_scale = cam_scale
        self.slips = slips

    # ---------- the scene ----------
    def spawn_rose(self, drop=(0.01, 0.10)):
        rng = self.rng
        tc, th = np.array(build.TABLE_C), np.array(build.TABLE_HALF[:2]) - 0.06   # as the Isaac spawn_margin
        # draw until the whole rose lies on the table: near the table's front edge neither direction may fit, and a
        # clipped free end then left the head hanging over the edge (the rose fell off before the first move)
        for _ in range(100):
            g = np.array([rng.uniform(0.02, 0.52), rng.uniform(0.18, 0.50)])
            ang = rng.uniform(0, 2 * math.pi)
            s = rng.uniform(0.05, 0.27)
            u = np.array([math.cos(ang), math.sin(ang)])
            free = g - s * u
            head = free + R.ROSE_LEN * u
            if (np.abs(free - tc) <= th).all() and (np.abs(head - tc) <= th).all():
                break
        u = np.array([math.cos(ang), math.sin(ang)])
        free = np.clip(g - s * u, tc - th, tc + th)
        h = rng.uniform(*drop)
        pitch = -math.asin((R.HEAD_R - R.STALK_R) / R.HEAD_X)
        roll = rng.uniform(-math.pi, math.pi)
        q = np.zeros(4)
        mujoco.mju_euler2Quat(q, np.array([roll, pitch, ang]), "XYZ")
        self.d.qpos[self.rose_adr:self.rose_adr + 3] = [free[0], free[1], build.TABLE_Z + R.STALK_R + 0.002 + h]
        self.d.qpos[self.rose_adr + 3:self.rose_adr + 7] = q
        self.d.qvel[self.rose_dof:self.rose_dof + 6] = 0
        self.cam_bias = self.rng.uniform(-0.005, 0.005, 3) * self.cam_scale
        self.cam_noise = self.rng.uniform(0.002, 0.004) * self.cam_scale

    def reset(self, bearing=None):
        mujoco.mj_resetData(self.m, self.d)
        q0 = np.array(self.pol.meta["start_q"]) + self.rng.uniform(-0.03, 0.03, 6)
        self.d.qpos[self.arm_adr] = q0
        self.d.qpos[self.jaw_adr] = self.d.qpos[self.jaw_r_adr] = R.JAW_STROKE
        self.arm_goal = q0.copy()
        self.jaw_goal = self.jaw_cmd = R.JAW_STROKE
        self.closed = False
        self.spawn_rose()
        self.bearing = math.radians(self.rng.uniform(-90, 90)) if bearing is None else bearing
        self.pdist = self.rng.uniform(0.5, 1.2)
        self.d.mocap_pos[self.person] = [build.TABLE_C[0] + 1.0 * math.sin(self.bearing) + 0.0,
                                         0.36 + (0.55 + self.pdist) * math.cos(self.bearing), build.FLOOR_Z]
        mujoco.mj_forward(self.m, self.d)
        self.pol.reset()
        self.read = None
        self.pending = None
        self.age = 0.0
        self.t = 0
        self.slip_armed = self.rng.random() < self.slips
        self.slip_h = self.rng.uniform(0.02, 0.15)
        f, h = self.rose_ends()
        self.read = (f + self.cam_bias, h + self.cam_bias, False)

    def rose_ends(self):
        p = self.d.xpos[self.rose_body].copy()
        ax = self.d.xmat[self.rose_body].reshape(3, 3)[:, 0].copy()
        return p, p + R.HEAD_X * ax

    def held(self):
        f, h = self.rose_ends()
        ax = (h - f) / np.linalg.norm(h - f)
        Rg = self.d.site_xmat[self.tcp].reshape(3, 3)
        tcp = self.d.site_xpos[self.tcp]
        tips = tcp + 0.003 * Rg[:, 2]
        top = tips - 0.045 * Rg[:, 2]
        a, b = f + GRIP_S[0] * ax, f + GRIP_S[1] * ax
        c2, _ = seg_closest(0.5 * (top + tips), a, b)
        for _ in range(3):
            c1, _ = seg_closest(c2, top, tips)
            c2, _ = seg_closest(c1, a, b)
        jaw = self.d.qpos[self.jaw_adr]
        return self.closed and 0.0009 < jaw < 0.0045 and np.linalg.norm(c1 - c2) < 0.007, ax, c2

    # ---------- the camera model ----------
    def camera(self, held):
        self.age += DT_POLICY
        if self.pending is not None:
            self.pending[0] -= 1
            if self.pending[0] <= 0:
                if self.pending[1] is not None:
                    self.read = self.pending[1]
                    self.age = self.pending[2]
                self.pending = None
        if self.t % 3 == 0 and self.pending is None:
            f, h = self.rose_ends()
            mid = 0.5 * (f + h)
            a = math.radians(self.rng.uniform(-5, 5) * self.cam_scale)
            c, s = math.cos(a), math.sin(a)

            def turn(p):
                r = p - mid
                return mid + np.array([c * r[0] - s * r[1], s * r[0] + c * r[1], r[2]])
            mf = turn(f) + self.cam_bias + self.rng.normal(0, self.cam_noise, 3)
            mh = turn(h) + self.cam_bias + self.rng.normal(0, self.cam_noise, 3)
            lost = self.rng.random() < (0.5 if held else 0.1) * min(self.cam_scale, 1.8)
            inh = held if self.rng.random() > 0.05 else not held
            delay = int(self.rng.integers(1, 3))
            self.pending = [delay, None if lost else (mf, mh, inh), delay * DT_POLICY]

    # ---------- control ----------
    def ik_step(self, target, Rd, point):
        m, d = self.m, self.d
        jp = np.zeros((3, m.nv))
        jr = np.zeros((3, m.nv))
        mujoco.mj_jacSite(m, d, jp, jr, self.tcp)
        Rg = d.site_xmat[self.tcp].reshape(3, 3)
        e_p = target - d.site_xpos[self.tcp]
        if point:
            e_r = np.cross(Rg[:, 0], Rd[:, 0])
        else:
            e_r = 0.5 * sum(np.cross(Rg[:, k], Rd[:, k]) for k in range(3))
        w = self.pol.meta["tilt_weight"]
        J = np.vstack([jp[:, self.arm_dof], w * jr[:, self.arm_dof]])
        e = np.concatenate([e_p, w * e_r])
        dq = J.T @ np.linalg.solve(J @ J.T + 0.05 ** 2 * np.eye(6), e)
        if self.isaac_drives:
            # as the Isaac task (400 Hz, ik_gain 0.1, clamp 0.025): the same goal speed per second at any step
            dq = np.clip(dq, -0.025, 0.025)
            gain = 0.1 * m.opt.timestep / 0.0025
        else:
            lim = 0.02 * m.opt.timestep / 0.002
            dq = np.clip(dq, -lim, lim)                   # x 0.1 per step: 1 rad/s, but a 2.5x faster servo at 1 ms
            gain = 0.1
        q = d.qpos[self.arm_adr]
        self.arm_goal = np.clip(np.clip(self.arm_goal + gain * dq, q - 0.1, q + 0.1), self.lim[:, 0], self.lim[:, 1])
        d.ctrl[self.arm_act] = self.arm_goal

    def policy_step(self):
        held, ax, _ = self.held()
        self.camera(held)
        f, h, inh = self.read
        joints = np.degrees(self.d.qpos[self.arm_adr])
        out = self.pol.step({"rose_free": f * 1000, "rose_head": h * 1000, "joints": joints, "table": None,
                             "seen_age_s": self.age, "in_hand": inh, "gripper_closed": self.closed,
                             "person_bearing": self.bearing, "person_dist": self.pdist})
        if out["close"] != self.closed and abs(self.jaw_cmd - self.jaw_goal) < 1e-9:
            self.closed = out["close"]
            self.jaw_goal = JAW_SQUEEZE if self.closed else R.JAW_STROKE
        else:
            self.pol.closed = self.closed                # a stroke still running: the command waits (binary Zimmer)
        return out, held, ax

    def run_episode(self, seconds=40.0, frames=None, renderer=None):
        self.reset()
        given = 0
        first = None
        at = 0
        h_prev = None
        picks = slips = 0
        was_held = False
        min_dist, ever_held, best, off = 9.0, False, 9.0, False      # for the failure breakdown
        at_v, run_max = [], 0                                       # head speed at the point, longest still run
        n_sub = int(round(DT_POLICY / self.m.opt.timestep))
        offer = self.pol.offer_point(self.bearing, self.pdist, build.TABLE_Z)
        for k in range(int(seconds / DT_POLICY)):
            self.t = k
            out, held, ax = self.policy_step()
            picks += int(held and not was_held)
            was_held = held
            target = np.array(out["tcp_target"])
            Rd = np.array(out["R"])
            for _ in range(n_sub):
                self.ik_step(target, Rd, self.closed)
                step = R.JAW_STROKE / 0.3 * self.m.opt.timestep
                self.jaw_cmd += float(np.clip(self.jaw_goal - self.jaw_cmd, -step, step))
                self.d.ctrl[self.grip_act] = self.jaw_cmd
                mujoco.mj_step(self.m, self.d)
            if renderer is not None and frames is not None:
                renderer.update_scene(self.d, camera="overview")
                frames.append(renderer.render())
            f, h = self.rose_ends()
            held, ax, c = self.held()
            if min(f[2], h[2] - R.HEAD_R) < build.TABLE_Z - 0.04 and not held:
                off = True
                break                                    # off the table (held past the edge is fine, as in Isaac)
            tcp = self.d.site_xpos[self.tcp]
            Rg_ = self.d.site_xmat[self.tcp].reshape(3, 3)
            fc, _ = seg_closest(c, tcp - 0.042 * Rg_[:, 2], tcp + 0.003 * Rg_[:, 2])
            min_dist = min(min_dist, float(np.linalg.norm(c - fc)))
            ever_held |= bool(held)
            if held and ax[2] > math.cos(math.radians(25)):
                best = min(best, float(np.linalg.norm(tcp - offer)))
            # the head speed over the last policy step (as the Isaac task: still = head slower than 0.10 m/s)
            v = np.linalg.norm(h - h_prev) / DT_POLICY if h_prev is not None else 1.0
            h_prev = h.copy()
            if self.slip_armed and held and c[2] - build.TABLE_Z > self.slip_h and ax[2] < math.cos(math.radians(25)):
                self.closed, self.jaw_goal, self.jaw_cmd = False, R.JAW_STROKE, R.JAW_STROKE
                self.pol.closed = False
                self.d.qvel[self.rose_dof:self.rose_dof + 2] += self.rng.uniform(-0.3, 0.3, 2)
                self.slip_armed = False
                slips += 1
            near_pt = held and ax[2] > math.cos(math.radians(25)) and np.linalg.norm(tcp - offer) < 0.05
            if near_pt:
                at_v.append(v)                           # diagnostics: the head speed while at the point
            ok = near_pt and v < 0.10
            run_max = max(run_max, at + 1 if ok else 0)
            at = at + 1 if ok else 0
            if at >= 10:
                given += 1
                first = first if first is not None else (k + 1) * DT_POLICY
                at = 0
                self.closed, self.jaw_goal, self.jaw_cmd = False, R.JAW_STROKE, R.JAW_STROKE
                self.pol.closed = False
                self.spawn_rose(drop=(0.04, 0.15))
                self.slip_armed = self.rng.random() < self.slips
                mujoco.mj_forward(self.m, self.d)
        return {"given": given, "first": first, "picks": picks, "slips": slips, "min_dist": min_dist,
                "ever_held": ever_held, "best": best, "off": off, "at_v": at_v, "run_max": run_max}


def failure(r):
    """Why an episode without a hand-over failed (the same classes as the Isaac evaluation)."""
    if r["given"] > 0:
        return None
    if r["off"]:
        return "off the table"
    if not r["ever_held"]:
        return "never near the stalk (>30 mm)" if r["min_dist"] > 0.03 else "near the stalk, never held"
    if r["best"] >= 9:
        return "held, never head-up"
    return "head-up, never within 50 mm of the point" if r["best"] > 0.05 else "at the point, not still long enough"


def wilson(k, n, z=1.96):
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return p, c - h, c + h


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("onnx")
    ap.add_argument("--episodes", type=int, default=100)
    ap.add_argument("--seconds", type=float, default=40.0)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--video", default=None)
    ap.add_argument("--cam-scale", type=float, default=1.0)
    ap.add_argument("--slips", type=float, default=0.35)
    # the real gripper is stiff: by default the jaw coupling and the pad contacts are stiff too (2 ms, at a 1 ms step);
    # --dt 0.002 --pad-solref 0 --eq-solref 0 gives the model's own softer values
    ap.add_argument("--dt", type=float, default=0.001, help="physics step (s)")
    ap.add_argument("--pad-solref", type=float, default=0.002, help="contact time constant of the pads and the rose (0: the model's)")
    ap.add_argument("--eq-solref", type=float, default=0.002, help="time constant of the jaw coupling (0: the model's)")
    ap.add_argument("--mjcf-drives", action="store_true", help="the MJCF's own drives (dampratio 1) and the old IK servo "
                    "(gain 0.1 per physics step) in place of the Isaac task's")
    a = ap.parse_args()
    play = Play(a.onnx, a.seed, a.cam_scale, a.slips, a.dt, a.pad_solref, a.eq_solref, isaac_drives=not a.mjcf_drives)
    renderer, frames = None, None
    if a.video:
        renderer = mujoco.Renderer(play.m, 720, 1280)
        frames = []
    t0 = time.time()
    res = []
    for e in range(a.episodes):
        r = play.run_episode(a.seconds, frames, renderer)
        res.append(r)
        if (e + 1) % 10 == 0 or a.video:
            ok = sum(x["given"] > 0 for x in res)
            print(f"{e + 1} episodes: {ok} with a hand-over, {time.time() - t0:.0f} s", flush=True)
    n = len(res)
    ok = sum(x["given"] > 0 for x in res)
    p, lo, hi = wilson(ok, n)
    firsts = [x["first"] for x in res if x["first"] is not None]
    print(f"MuJoCo: {ok} of {n} episodes with a hand-over = {100 * p:.1f} % (95 % interval {100 * lo:.1f}-{100 * hi:.1f} %); "
          f"hand-overs per {a.seconds:.0f} s episode {sum(x['given'] for x in res) / n:.2f}, picks {sum(x['picks'] for x in res) / n:.2f}, "
          f"slips {sum(x['slips'] for x in res) / n:.2f}; mean time to the first {np.mean(firsts) if firsts else float('nan'):.1f} s",
          flush=True)
    fails = {}
    for x in res:
        k = failure(x)
        if k:
            fails[k] = fails.get(k, 0) + 1
    print("failed episodes: " + ", ".join(f"{k} {v}" for k, v in fails.items()), flush=True)
    ns = [r for r in res if not r["given"] and failure(r) == "at the point, not still long enough"]
    if ns:
        av = np.concatenate([np.asarray(r["at_v"], float) for r in ns if r["at_v"]] or [np.zeros(0)])
        print(f"not still at the point: {len(av)} steps there in {len(ns)} episodes, head speed quartiles "
              f"{np.round(np.percentile(av, [25, 50, 75]), 3).tolist() if len(av) else []} m/s, still (< 0.10) "
              f"{100 * float((av < 0.10).mean()) if len(av) else 0:.0f} %, longest still run per episode "
              f"{[r['run_max'] for r in ns]} (10 needed)", flush=True)
    if a.video and frames:
        import imageio.v2 as imageio
        imageio.mimsave(a.video, frames, fps=10, quality=7)
        print("wrote", a.video)


if __name__ == "__main__":
    main()

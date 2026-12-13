"""The flower showcase story in MuJoCo: one continuous run of the exported student policy through the robot's own
runner (policy_play.Play: rl/flower/runner.py FlowerPolicy, the same IK, gripper and camera model as the sim-to-sim
check), with a few injected events, rendered at 1080p 30 fps.

Beats: the policy picks the rose; on the way up the grip loosens twice (injected: the gripper is opened and the rose
gets a small push, as the training's slips), so the rose drops back onto the table and the policy picks it again;
the third time it brings the rose head up to the hand-over point. A scripted person takes it, holds it, and puts it
back on the table with a small toss (the rose is carried by the hand: its velocity follows the hand; let go, it
falls freely). The policy picks it again and offers it again; the person takes it.

The arm only ever moves by the policy (and holds still while the person has the rose: the policy is paused then,
as the robot's skill waits after a release). The person is drawn only (sim/flower/person.py), it collides with
nothing.

    MUJOCO_GL=egl .venv-sim/bin/python sim/flower/story.py rl/flower/policies/flower_student_s9.onnx --seed 3
    ... --video out.mp4 --events out.json      # render the chosen run

Prints whether the run told the whole story and the beat times.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402
import person as P  # noqa: E402
import rose as R  # noqa: E402
from policy_play import DT_POLICY, Play  # noqa: E402

S_HAND = 0.39                  # where the person takes the stalk (m from the free end, under the bloom)
TAU = 0.03                     # the hand's hold on the stalk: its velocity follows the hand with this time constant
SLIP_H = 0.07                  # the injected slips: at this height of the grip over the table (offer: +0.25)
SLIP_KICK = 0.06               # m/s sideways
INTRO_S, HOLD_S, OUTRO_S = 3.0, 2.0, 4.0   # the still look at the scene, the person holding the rose, the end


def smooth(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def rotvec(Rm):
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, Rm.flatten())
    v = np.zeros(3)
    mujoco.mju_quat2Vel(v, q, 1.0)
    return v


def slerp_R(R0, R1, t):
    q0, q1 = np.zeros(4), np.zeros(4)
    mujoco.mju_mat2Quat(q0, R0.flatten())
    mujoco.mju_mat2Quat(q1, R1.flatten())
    if np.dot(q0, q1) < 0:
        q1 = -q1
    q = (1 - t) * q0 + t * q1
    q /= np.linalg.norm(q)
    m = np.zeros(9)
    mujoco.mju_quat2Mat(m, q)
    return m.reshape(3, 3)


def lying_R(angle):
    """The rose lying with its stalk along angle, leaves flat."""
    x = np.array([math.cos(angle), math.sin(angle), 0.0])
    z = np.array([0.0, 0.0, 1.0])
    return np.stack([x, np.cross(z, x), z], 1)


class Story:
    def __init__(self, onnx, seed, bearing_deg=65.0, pdist=0.8, toss_angle_deg=200.0):
        # the robot's stiff gripper, as policy_play's defaults
        self.p = Play(onnx, seed, 1.0, 0.0, 0.001, 0.002, 0.002)
        p = self.p
        m = p.m
        for g in range(m.ngeom):                     # the scene's stand-in person column: replaced by the drawn one
            if m.geom_bodyid[g] == m.body("person").id:
                m.geom_rgba[g, 3] = 0.0
        self.bearing = math.radians(bearing_deg)
        self.pdist = pdist
        self.toss_angle = math.radians(toss_angle_deg)
        self.events = []
        self.t = 0.0

    # ---------- scene ----------
    def reset(self):
        p = self.p
        p.reset(bearing=self.bearing)
        p.pdist = self.pdist
        p.slips = 0.0
        p.slip_armed = False
        # the rose lies in front of Lumi (a fixed start, so every seed starts alike)
        ang = math.radians(160.0)
        g = np.array([0.18, 0.42])
        u = np.array([math.cos(ang), math.sin(ang)])
        free = g - 0.15 * u
        q = np.zeros(4)
        pitch = -math.asin((R.HEAD_R - R.STALK_R) / R.HEAD_X)
        mujoco.mju_euler2Quat(q, np.array([0.0, pitch, ang]), "XYZ")
        p.d.qpos[p.rose_adr:p.rose_adr + 3] = [free[0], free[1], build.TABLE_Z + R.STALK_R + 0.004]
        p.d.qpos[p.rose_adr + 3:p.rose_adr + 7] = q
        mujoco.mj_forward(p.m, p.d)
        f, h = p.rose_ends()
        p.read = (f + p.cam_bias, h + p.cam_bias, False)
        self.offer = p.pol.offer_point(self.bearing, self.pdist, build.TABLE_Z)
        # the person stands off the table's right side, facing the hand-over point
        come_from = self.bearing - math.radians(10)
        self.stand, self.facing = P.stand_for(self.offer + np.array([0, 0, 0.12]), math.pi / 2 - come_from,
                                              build.FLOOR_Z, dist=0.50)
        Rp = P._frame(self.facing)
        base = np.array([*self.stand, build.FLOOR_Z])
        self.hand_rest = base + Rp @ np.array([0.22, 0.06, 0.82])
        self.hand_chest = base + Rp @ np.array([0.10, 0.32, 1.12])
        self.hand = self.hand_rest.copy()
        self.hand_R = None
        self.carry = None             # (target point, target R, target velocity) while the person holds the rose
        self.t = 0.0
        self.frame_t = 0.0

    def mark(self, name):
        self.events.append((round(self.t, 2), name))
        print(f"{self.t:6.1f} s  {name}", flush=True)

    # ---------- the person's hold on the rose ----------
    def drive_rose(self):
        p = self.p
        d = p.d
        tgt, Rt, vt = self.carry
        o = d.xpos[p.rose_body].copy()
        Rr = d.xmat[p.rose_body].reshape(3, 3).copy()
        pt = o + S_HAND * Rr[:, 0]
        w = rotvec(Rt @ Rr.T) / TAU
        v_pt = (tgt - pt) / TAU + vt
        v_o = v_pt - np.cross(w, pt - o)
        d.qvel[p.rose_dof:p.rose_dof + 3] = v_o
        d.qvel[p.rose_dof + 3:p.rose_dof + 6] = Rr.T @ w

    # ---------- run ----------
    def physics(self, seconds, arm=True, frame_cb=None, hand_path=None):
        """Step the physics for seconds: the IK follows the policy's last target (arm=True) or the arm holds."""
        p = self.p
        n = int(round(seconds / p.m.opt.timestep))
        for _ in range(n):
            if hand_path is not None:
                hand_path(self.t)
            if self.carry is not None:
                self.drive_rose()
            if arm:
                p.ik_step(self.target, self.Rd, p.closed)
            step = R.JAW_STROKE / 0.3 * p.m.opt.timestep
            p.jaw_cmd += float(np.clip(p.jaw_goal - p.jaw_cmd, -step, step))
            p.d.ctrl[p.grip_act] = p.jaw_cmd
            mujoco.mj_step(p.m, p.d)
            self.t += p.m.opt.timestep
            if frame_cb is not None and self.t >= self.frame_t:
                frame_cb(self)
                self.frame_t += 1.0 / 30.0

    def open_gripper(self):
        p = self.p
        p.closed, p.jaw_goal = False, R.JAW_STROKE
        p.pol.closed = False

    def run(self, frame_cb=None, max_pick_s=35.0):
        p = self.p
        self.reset()
        tcp0 = p.d.site_xpos[p.tcp].copy()
        self.target, self.Rd = tcp0, p.d.site_xmat[p.tcp].reshape(3, 3).copy()
        self.physics(INTRO_S, frame_cb=frame_cb)      # a still look at the scene
        self.mark("pick")
        handovers, slips = 0, 0
        while handovers < 2:
            # ---- the policy picks and offers ----
            armed = slips < 2
            at, t_start, h_prev, was_held, offer_marked = 0, self.t, None, False, False
            while True:
                if self.t - t_start > max_pick_s:
                    return False, f"no hand-over within {max_pick_s:.0f} s (hand-overs {handovers}, slips {slips})"
                p.t = int(round(self.t / DT_POLICY))
                out, held, ax = p.policy_step()
                self.target, self.Rd = np.array(out["tcp_target"]), np.array(out["R"])
                self.physics(DT_POLICY, frame_cb=frame_cb)
                f, h = p.rose_ends()
                held, ax, c = p.held()
                if min(f[2], h[2] - R.HEAD_R) < build.TABLE_Z - 0.04 and not held:
                    return False, f"the rose left the table (hand-overs {handovers}, slips {slips})"
                up = held and ax[2] > math.cos(math.radians(25))
                if up and not offer_marked and slips >= 2:
                    self.mark("offer" if handovers == 0 else "re-pick and offer")
                    offer_marked = True
                if armed and held and c[2] - build.TABLE_Z > SLIP_H and not up:
                    # injected: the grip loosens on the way up, the rose slips out with a small push
                    self.open_gripper()
                    p.jaw_cmd = R.JAW_STROKE * 0.5
                    p.d.qvel[p.rose_dof:p.rose_dof + 2] += p.rng.uniform(-SLIP_KICK, SLIP_KICK, 2)
                    slips += 1
                    armed = slips < 2                # the next pick slips too, until two have
                    self.mark("slip")
                    self.physics(0.6, frame_cb=frame_cb)
                    self.mark("re-pick")
                    t_start = self.t                 # a new pick: its own time
                    continue
                tcp = p.d.site_xpos[p.tcp]
                v = np.linalg.norm(h - h_prev) / DT_POLICY if h_prev is not None else 1.0
                h_prev = h.copy()
                ok = up and np.linalg.norm(tcp - self.offer) < 0.05 and v < 0.10
                at = at + 1 if ok else 0
                if at >= 10:
                    break
            handovers += 1
            # ---- the person takes it ----
            f, h = p.rose_ends()
            ax = (h - f) / np.linalg.norm(h - f)
            grab = f + S_HAND * ax
            h0 = self.hand.copy()
            T = 1.4
            t0 = self.t

            def reach(t, h0=h0, grab=grab, t0=t0):
                self.hand = h0 + smooth((t - t0) / T) * (grab - h0)
            # the arm keeps holding the rose still (the policy runs on) while the hand comes
            while self.t - t0 < T:
                out, _, _ = p.policy_step()
                self.target, self.Rd = np.array(out["tcp_target"]), np.array(out["R"])
                self.physics(DT_POLICY, frame_cb=frame_cb, hand_path=reach)
            o = p.d.xpos[p.rose_body].copy()
            Rr = p.d.xmat[p.rose_body].reshape(3, 3).copy()
            pt = o + S_HAND * Rr[:, 0]
            self.hand = pt
            self.carry = (pt.copy(), Rr.copy(), np.zeros(3))
            self.mark("person takes it")
            self.open_gripper()                           # the release (the robot lets go when the person holds it)
            # policy paused: the arm holds where it is
            self.target = p.d.site_xpos[p.tcp].copy()
            self.Rd = p.d.site_xmat[p.tcp].reshape(3, 3).copy()
            self.physics(0.5, arm=True, frame_cb=frame_cb)
            # to the chest, the rose still upright
            self.move_rose(pt, self.hand_chest, Rr, Rr, 1.3, frame_cb)
            self.physics(HOLD_S, frame_cb=frame_cb)
            if handovers == 2:
                self.mark("the person keeps it")
                self.physics(OUTRO_S, frame_cb=frame_cb)
                return True, "story told"
            # back onto the table: laid over and let go a little above it, with a small push
            self.mark("person returns it")
            Rl = lying_R(self.toss_angle)
            drop_c = np.array([0.22, 0.42, build.TABLE_Z + 0.07])
            drop_pt = drop_c + (S_HAND - 0.17) * Rl[:, 0]
            above = drop_pt + np.array([0.0, 0.0, 0.16])             # over the table first, then down
            self.move_rose(self.hand_chest, above, Rr, Rl, 1.0, frame_cb)
            self.move_rose(above, drop_pt, Rl, Rl, 0.6, frame_cb)
            self.carry = None                              # let go with a small toss towards Lumi: it falls freely
            p.d.qvel[p.rose_dof:p.rose_dof + 3] += [0.0, -0.20, -0.10]
            hand_from = self.hand.copy()
            t1 = self.t

            def back(t, hand_from=hand_from, t1=t1):
                up = hand_from + np.array([0.0, 0.0, 0.18])          # up and away from the table, then down
                if t - t1 < 0.5:
                    self.hand = hand_from + smooth((t - t1) / 0.5) * (up - hand_from)
                else:
                    self.hand = up + smooth((t - t1 - 0.5) / 1.1) * (self.hand_rest - up)
            self.physics(1.6, frame_cb=frame_cb, hand_path=back)
            f, h = p.rose_ends()
            if min(f[2], h[2] - R.HEAD_R) < build.TABLE_Z - 0.04:
                return False, "the returned rose fell off the table"
            p.pol.reset()                                  # the policy starts again from what it sees now
            p.closed = False
            self.mark("re-pick")
            slips = 2
        return True, "story told"

    def move_rose(self, a, b, Ra, Rb, T, frame_cb):
        t0 = self.t

        def path(t):
            s = min(max((t - t0) / T, 0.0), 1.0)
            k = smooth(s)
            dk = 6 * s * (1 - s) / T
            pos = a + k * (b - a)
            vel = dk * (b - a)
            self.hand = pos
            self.carry = (pos, slerp_R(Ra, Rb, k), vel)
        self.physics(T, frame_cb=frame_cb, hand_path=path)


# ---------- rendering ----------
class Film:
    def __init__(self, story, path, width=1920, height=1080):
        import imageio.v2 as imageio
        m = story.p.m
        m.vis.global_.offwidth, m.vis.global_.offheight = width, height
        m.vis.quality.shadowsize = 8192
        self.r = mujoco.Renderer(m, height, width)
        self.w = imageio.get_writer(path, fps=30, codec="libx264", quality=None, macro_block_size=1,
                                    output_params=["-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p"])
        self.cam = mujoco.MjvCamera()
        self.n = 0

    def __call__(self, story):
        cam = self.cam
        s = story.t
        # a slow, smooth swing round the scene from across the table, at Lumi's front left
        cam.lookat[:] = [0.24, 0.33, -0.07]
        cam.distance = 1.90 - 0.15 * math.sin(s / 45.0)
        cam.azimuth = 292.0 + 12.0 * math.sin(s / 30.0)
        cam.elevation = -17.0
        self.r.update_scene(story.p.d, cam)
        scn = self.r.scene
        types = {"capsule": mujoco.mjtGeom.mjGEOM_CAPSULE, "sphere": mujoco.mjtGeom.mjGEOM_SPHERE,
                 "box": mujoco.mjtGeom.mjGEOM_BOX}
        for kind, size, pos, Rm, rgba in P.parts(story.stand, story.facing, story.hand, build.FLOOR_Z):
            if scn.ngeom >= scn.maxgeom:
                break
            sz = np.zeros(3)
            sz[:len(size)] = size
            mujoco.mjv_initGeom(scn.geoms[scn.ngeom], types[kind], sz, np.asarray(pos, float),
                                np.asarray(Rm, float).flatten(), np.asarray(rgba, np.float32))
            scn.ngeom += 1
        self.w.append_data(self.r.render())
        self.n += 1

    def close(self):
        self.w.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("onnx")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--video", default=None)
    ap.add_argument("--events", default=None)
    ap.add_argument("--bearing", type=float, default=65.0)
    a = ap.parse_args()
    st = Story(a.onnx, a.seed, bearing_deg=a.bearing)
    film = Film(st, a.video) if a.video else None
    ok, why = st.run(frame_cb=film)
    if film:
        film.close()
        print(f"wrote {a.video}: {film.n} frames", flush=True)
    print(f"seed {a.seed}: {'OK' if ok else 'FAILED'} ({why}), {st.t:.1f} s", flush=True)
    if a.events:
        Path(a.events).write_text(json.dumps({"ok": ok, "why": why, "seconds": st.t, "events": st.events}, indent=1))


if __name__ == "__main__":
    main()

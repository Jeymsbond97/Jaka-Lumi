"""Where the new gripper reaches the 695 mm table (MuJoCo IK on flower.xml): for each table cell, the share of stalk
directions it can grip with the fingers at most `--lean` degrees off vertical, and the hand-over pose (stalk upright,
fingers level) along person bearings. A calculation only; nothing moves.

    .venv-sim/bin/python sim/flower/reach.py
"""
import argparse
import math
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
import sys  # noqa: E402
sys.path.insert(0, str(HERE))
import build  # noqa: E402
import rose as R  # noqa: E402

START_Q = [-1.2348, 2.0271, -0.9701, -4.6218, -1.79, 2.3861]


def r_des(yaw, tilt):
    """The gripper's wanted rotation: fingers down, the jaws closing along (cos yaw, sin yaw), then turned by `tilt`
    about the jaw axis (tilt 90 deg: the fingers level, a gripped stalk upright)."""
    y = np.array([math.cos(yaw), math.sin(yaw), 0.0])
    z = np.array([0.0, 0.0, -1.0])
    x = np.cross(y, z)
    Rd = np.stack([x, y, z], 1)
    c, s = math.cos(tilt), math.sin(tilt)
    K = np.array([[0, -y[2], y[1]], [y[2], 0, -y[0]], [-y[1], y[0], 0]])
    Rt = np.eye(3) + s * K + (1 - c) * K @ K
    return Rt @ Rd


class Arm:
    def __init__(self):
        self.m = mujoco.MjModel.from_xml_path(str(build.OUT))
        self.d = mujoco.MjData(self.m)
        self.adr = [self.m.jnt_qposadr[self.m.joint(f"j{i + 1}").id] for i in range(6)]
        self.lim = np.array([self.m.jnt_range[self.m.joint(f"j{i + 1}").id] for i in range(6)]) * 0.97
        self.site = self.m.site("tcp").id

    def fk(self, q):
        self.d.qpos[self.adr] = q
        mujoco.mj_kinematics(self.m, self.d)
        mujoco.mj_comPos(self.m, self.d)
        return self.d.site_xpos[self.site].copy(), self.d.site_xmat[self.site].reshape(3, 3).copy()

    def ik(self, p, Rd, q0, w_rot=0.3, iters=80):
        q = np.array(q0, float)
        jp, jr = np.zeros((3, self.m.nv)), np.zeros((3, self.m.nv))
        for _ in range(iters):
            x, Rx = self.fk(q)
            ep = p - x
            er = 0.5 * sum(np.cross(Rx[:, k], Rd[:, k]) for k in range(3))
            mujoco.mj_jacSite(self.m, self.d, jp, jr, self.site)
            J = np.vstack([jp[:, self.adr], w_rot * jr[:, self.adr]])
            e = np.concatenate([ep, w_rot * er])
            dq = J.T @ np.linalg.solve(J @ J.T + 1e-4 * np.eye(6), e)
            q = np.clip(q + np.clip(dq, -0.2, 0.2), self.lim[:, 0], self.lim[:, 1])
        x, Rx = self.fk(q)
        ang = math.degrees(math.acos(np.clip((np.trace(Rd.T @ Rx) - 1) / 2, -1, 1)))
        down = math.degrees(math.acos(np.clip(-Rx[2, 2], -1, 1)))
        return q, np.linalg.norm(p - x), ang, down


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lean", type=float, default=30.0)
    a = ap.parse_args()
    arm = Arm()
    z = build.TABLE_Z + 0.0045
    print(f"grasp point {1000 * z:.0f} mm (table {1000 * build.TABLE_Z:.0f}); share of 6 stalk directions reachable "
          f"with the fingers <= {a.lean:.0f} deg off vertical")
    xs = np.arange(-0.30, 0.51, 0.05)
    print("   y\\x " + " ".join(f"{1000 * x:5.0f}" for x in xs))
    for y in np.arange(0.70, 0.14, -0.05):
        row = []
        for x in xs:
            ok = 0
            for k in range(6):
                yaw = math.radians(30 * k)
                best = None
                for tilt in (0.0, 0.35, -0.35):
                    for seed in (START_Q, [START_Q[0] + 0.6, *START_Q[1:]], [START_Q[0] - 0.6, *START_Q[1:]]):
                        q, e, ang, down = arm.ik(np.array([x, y, z]), r_des(yaw, tilt), seed)
                        if e < 0.003 and down <= a.lean and abs(((math.degrees(math.atan2(*_jaw(arm, q))) - 30 * k) + 90) % 180 - 90) < 15:
                            best = True
                            break
                    if best:
                        break
                ok += bool(best)
            row.append(ok)
        print(f"{1000 * y:6.0f} " + " ".join(f"{v:5d}" for v in row), flush=True)
    print("hand-over: stalk upright, fingers level, grasp point 0.25 m over the table, along the bearing")
    for r in (0.30, 0.38, 0.45):
        out = []
        for b in range(-90, 91, 15):
            br = math.radians(b)
            p = np.array([r * math.sin(br), r * math.cos(br), build.TABLE_Z + 0.25])
            good = False
            for yaw_k in range(8):
                for seed in (START_Q, [START_Q[0] + 0.8, *START_Q[1:]], [START_Q[0] - 0.8, *START_Q[1:]]):
                    q, e, ang, down = arm.ik(p, r_des(math.radians(22.5 * yaw_k), math.pi / 2), seed)
                    up = arm.fk(q)[1][:, 0]       # the stalk lies along the gripper's x
                    if e < 0.005 and abs(up[2]) > math.cos(math.radians(20)):
                        good = True
                        break
                if good:
                    break
            out.append(f"{b:+d}:{'Y' if good else '.'}")
        print(f"r {r:.2f}: " + " ".join(out), flush=True)


def _jaw(arm, q):
    _, Rx = arm.fk(q)
    return Rx[1, 1], Rx[0, 1]


if __name__ == "__main__":
    main()

"""The learned flower policy on the robot: loads the exported ONNX (rl/flower/policies/, export_policy.py) and maps
what the robot measures to arm targets with the same safety clamps as in training. Needs numpy and onnxruntime only
(the robot's .venv), plus robot/kinematics.py for the flange pose of the joints.

Two ways to use it (manipulation/flower.py FlowerSkill(method="rl")):

- act(obs) -> {"pose": [x, y, z mm, rx, ry, rz deg], "close": bool, "steps": [...], ...}: the grasp. The policy is
  rolled out in a kinematic model of the arm from the given joints (the arm reaches each 10 Hz target; the rose lies
  still as seen) until it shuts the gripper; "pose" is the flange pose there and "steps" the flange poses on the way.
  The caller checks and drives them (the same table, head and joint checks as a planned pick). obs keys: rose_free,
  rose_head (mm, arm base frame), joints (deg), table ([point mm, normal]); optional person_bearing (rad, 0 ahead,
  positive towards the arm frame's +x, Lumi's right), person_dist (m).
- step(obs) -> the same dict for one 10 Hz step, closed loop: obs as above plus seen_age_s (age of the rose
  estimate), in_hand (wrist camera's in_hand(): True / False / None), gripper_closed (the last command),
  joints measured now. reset() before a new pick.

Frames: the arm controller's base frame; the policy works in m and rad, the robot in mm and deg. The flange pose's
angles are R = Rz Ry Rx (the controller's convention, robot/kinematics.pose).
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
POLICIES = Path(__file__).resolve().parent / "policies"
DEFAULT = POLICIES / "flower_student.onnx"
# The simulated hand holds the stalk along the flange's x axis (jaws closing along y). On the real flange a held stalk
# runs at STALK_AXIS_DEG in the flange's x-y plane (manipulation/flower.py, from the wrist camera): the policy's
# "gripper frame" is the real flange turned by that angle about its z axis (and joint 6 reads that much more).
SIM_STALK_AXIS_DEG = 0.0


def _stalk_axis_deg():
    try:
        sys.path.insert(0, str(ROOT))
        from manipulation.flower import STALK_AXIS_DEG
        return float(STALK_AXIS_DEG)
    except Exception:
        return 45.0


def rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def _kin():
    sys.path.insert(0, str(ROOT))
    from robot import kinematics
    return kinematics


def rpy_deg(R):
    return [math.degrees(math.atan2(R[2, 1], R[2, 2])), math.degrees(math.asin(max(-1.0, min(1.0, -R[2, 0])))),
            math.degrees(math.atan2(R[1, 0], R[0, 0]))]


def rpy_matrix(rpy_deg_):
    """R = Rz Ry Rx from [rx, ry, rz] deg (the controller's convention)."""
    a, b, c = (math.radians(v) for v in rpy_deg_)
    Rx = np.array([[1, 0, 0], [0, math.cos(a), -math.sin(a)], [0, math.sin(a), math.cos(a)]])
    Ry = np.array([[math.cos(b), 0, math.sin(b)], [0, 1, 0], [-math.sin(b), 0, math.cos(b)]])
    Rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


def rotvec(R):
    """Axis x angle of a rotation matrix."""
    c = max(-1.0, min(1.0, (np.trace(R) - 1) / 2))
    a = math.acos(c)
    if a < 1e-9:
        return np.zeros(3)
    v = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    if math.pi - a < 1e-6:                      # half a turn: the axis from the symmetric part
        k = int(np.argmax(np.diag(R)))
        ax = (R[:, k] + np.eye(3)[k]) / math.sqrt(2 * (1 + R[k, k]))
        return a * ax
    return a * v / (2 * math.sin(a))


def rotvec_matrix(v):
    a = float(np.linalg.norm(v))
    if a < 1e-12:
        return np.eye(3)
    k = v / a
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def rot_between(a, b):
    """The smallest rotation taking unit vector a onto b."""
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if c < -0.999999:
        p = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        k = np.cross(a, p)
        k /= np.linalg.norm(k)
        return 2 * np.outer(k, k) - np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


def r_des(yaw, tilt):
    """Fingers down, the jaws closing along (cos yaw, sin yaw), turned by tilt about the jaw axis (as the env)."""
    y = np.array([math.cos(yaw), math.sin(yaw), 0.0])
    z = np.array([0.0, 0.0, -1.0])
    x = np.cross(y, z)
    Rd = np.stack([x, y, z], 1)
    K = np.array([[0, -y[2], y[1]], [y[2], 0, -y[0]], [-y[1], y[0], 0]])
    Rt = np.eye(3) + math.sin(tilt) * K + (1 - math.cos(tilt)) * K @ K
    return Rt @ Rd


def reach_lean_deg(x, y, lean):
    """The training's outward lean for a far grasp point (x, y) from the arm base: 0 near, rising with the distance
    past r0 - rs * sin(bearing) at `slope` deg per m, at most `deg`. lean = (deg, r0, rs, slope)."""
    deg, r0, rs, slope = lean
    r = math.hypot(x, y)
    return min(max((r - (r0 - rs * y / max(r, 1e-6))) * slope, 0.0), deg)


def lean_out(x, y, deg):
    """Rotation that leans the finger tips outward, away from the arm base, by deg."""
    r = math.hypot(x, y)
    if deg <= 0.0 or r < 1e-6:
        return np.eye(3)
    a = np.array([-y / r, x / r, 0.0])                # z x outward
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    t = -math.radians(deg)
    return np.eye(3) + math.sin(t) * K + (1 - math.cos(t)) * K @ K


class FlowerPolicy:
    def __init__(self, path=None, kinematics=None, stalk_axis_deg=None):
        import onnxruntime as ort
        path = Path(path) if path else DEFAULT
        if not path.exists():
            raise FileNotFoundError(f"{path} is missing: export a policy with rl/flower/export_policy.py")
        self.meta = json.loads(path.with_suffix(".json").read_text())
        self.sess = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        ins = self.sess.get_inputs()
        self.obs_name = ins[0].name
        self.state_in = [(i.name, [d if isinstance(d, int) else 1 for d in i.shape]) for i in ins[1:]]
        self.kin = kinematics or _kin()
        m = self.meta
        self.start_q = np.array(m["start_q"])
        self.tcp_off = np.array(m["tcp_in_flange"])
        self.size = sum(n for _, n in m["observation_layout"])
        d = (_stalk_axis_deg() if stalk_axis_deg is None else stalk_axis_deg) - SIM_STALK_AXIS_DEG
        self.jaw_turn = math.radians(d)                         # gripper frame = flange Rz(jaw_turn); j6 += jaw_turn
        self.reset()

    # ---------- state ----------
    def reset(self):
        self.state = {name: np.zeros(shape, np.float32) for name, shape in self.state_in}
        self.prev = np.zeros(6, np.float32)
        self.smooth = np.zeros(5, np.float32)                  # the training's low-pass of the move actions
        self.yaw = math.radians(self.meta["start_yaw_deg"])
        self.tilt = 0.0
        self.closed = False
        self.votes = 0
        self.q_prev = None

    # ---------- helpers ----------
    def _table_z(self, table, xy):
        """The table top (m) under xy (m) from the plane [point mm, normal]."""
        if table is None:
            return self.meta["table_z"]
        p, n = np.array(table[0], float) / 1000.0, np.array(table[1], float)
        return float(p[2] - (n[0] * (xy[0] - p[0]) + n[1] * (xy[1] - p[1])) / n[2])

    def offer_point(self, bearing, dist, table_z):
        m = self.meta
        lo, hi = m["person_dist_m"]
        k = min(max((dist - lo) / (hi - lo), 0.0), 1.0)
        r = m["offer_reach"][0] + k * (m["offer_reach"][1] - m["offer_reach"][0])
        c = m["offer_centre"]
        lo_b, hi_b = m.get("offer_bearing_deg", (-90.0, 90.0))
        bearing = min(max(bearing, math.radians(lo_b)), math.radians(hi_b))
        return np.array([c[0] + r * math.sin(bearing), c[1] + r * math.cos(bearing), table_z + m["offer_dz"]])

    def _flange(self, joints_deg):
        T = self.kin.fk(joints_deg)
        F = T[:3, :3]
        return F @ rz(self.jaw_turn), T[:3, 3] / 1000.0 + F @ self.tcp_off   # gripper frame, grasp point (m)

    def _obs(self, joints_deg, free, head, age, in_hand, table_z, bearing, dist, qd):
        R, tcp = self._flange(joints_deg)
        q = np.radians(np.asarray(joints_deg, float))
        q[5] += self.jaw_turn
        # the controller may give a joint a full turn away from the training's start (j4 is -284 deg there): the same
        # pose, so each angle is taken within half a turn of the start
        q = self.start_q + (q - self.start_q + math.pi) % (2 * math.pi) - math.pi
        ref = np.array([self.meta["ref_xy"][0], self.meta["ref_xy"][1], table_z])
        offer = self.offer_point(bearing, dist, table_z)
        o = np.concatenate([q - self.start_q, 0.1 * qd, tcp - ref, R[:, 2], R[:, 1],
                            [math.sin(self.yaw), math.cos(self.yaw), self.tilt, float(self.closed)],
                            free - tcp, head - tcp, [min(max(age, 0.0), 2.0), float(age < 0.5),
                                                     0.5 if in_hand is None else float(in_hand)],
                            offer - tcp, [math.sin(bearing), math.cos(bearing), dist - 0.85], self.prev])
        assert o.shape[0] == self.size, (o.shape, self.size)
        return np.clip(np.nan_to_num(o), -10, 10).astype(np.float32), R, tcp

    def _policy(self, o):
        feeds = {self.obs_name: o[None]}
        feeds.update(self.state)
        outs = self.sess.run(None, feeds)
        for (name, _), v in zip(self.state_in, outs[1:]):
            self.state[name] = v
        return np.clip(outs[0][0], -1.0, 1.0)

    def _target(self, a, R, tcp, free, head, table_z):
        """The policy's action as the next grasp point and hand rotation, with the training's clamps: at most step_m,
        inside the workspace box, the finger tips >= 0.5 mm over the believed table, tilt within tilt_max."""
        m = self.meta
        al = float(m.get("action_alpha", 1.0))
        self.smooth = al * np.asarray(a[:5], np.float32) + (1.0 - al) * self.smooth
        a = np.concatenate([self.smooth, np.asarray(a[5:], np.float32)])
        lo, hi = m["workspace_lo_xy_ztable"], m["workspace_hi_xy_ztable"]
        t = tcp + a[:3] * m["step_m"]
        t = np.minimum(np.maximum(t, [lo[0], lo[1], table_z + lo[2]]), [hi[0], hi[1], table_z + hi[2]])
        keep = m.get("column_keep")
        if keep and t[0] < keep[0]:              # out of the robot's column, as in training
            t[1] = max(t[1], keep[1])
        if self.closed:
            self.yaw = float(np.clip(self.yaw + a[3] * m["step_yaw"], *m["yaw_clamp"]))
        else:
            ax = head - free
            sy = math.atan2(ax[1], ax[0])
            cand = (sy + math.pi / 2) % math.pi
            best = min((cand, cand - math.pi, cand + math.pi), key=lambda v: abs(v - self.yaw))
            if m.get("head_minus_x", False):     # the head on the gripper's -x side, as in training
                side = (sy + math.pi / 2 + 1.2) % (2 * math.pi) - 1.2
                if side <= m["open_yaw_clamp"][1]:
                    best = side
            self.yaw = float(np.clip(best, *m["open_yaw_clamp"]))
        self.tilt = float(np.clip(self.tilt + a[4] * m["step_tilt"], -m["tilt_max"], m["tilt_max"]))
        Rd = r_des(self.yaw, self.tilt)
        if m.get("reach_lean") and not self.closed:      # open: lean out towards a far grasp point, as in training
            Rd = lean_out(t[0], t[1], reach_lean_deg(t[0], t[1], m["reach_lean"])) @ Rd
        if self.closed:          # only the stalk's direction (the gripper's x) is aimed, as in training
            Rd = rot_between(R[:, 0], Rd[:, 0]) @ R
        want = self.closed
        if a[5] > m["gripper_deadband"]:
            want = True
        elif a[5] < -m["gripper_deadband"]:
            want = False
        # a change needs the same wish on grip_confirm steps in a row, as in training
        self.votes = self.votes + 1 if want != self.closed else 0
        close = want if self.votes >= m.get("grip_confirm", 1) else self.closed
        if close != self.closed:
            self.votes = 0
        return t, Rd, close

    def _pose(self, t, Rd):
        F = Rd @ rz(-self.jaw_turn)
        flange = t - F @ self.tcp_off
        return [float(v) for v in flange * 1000.0] + rpy_deg(F)

    # ---------- one step, closed loop ----------
    def step(self, obs):
        free = np.array(obs["rose_free"], float) / 1000.0
        head = np.array(obs["rose_head"], float) / 1000.0
        joints = list(obs["joints"])
        mid = 0.5 * (free + head)
        table_z = self._table_z(obs.get("table"), mid[:2])
        if "gripper_closed" in obs:
            self.closed = bool(obs["gripper_closed"])
        q = np.radians(np.asarray(joints, float))
        qd = np.zeros(6) if self.q_prev is None else (q - self.q_prev) / self.meta["policy_dt"]
        self.q_prev = q
        o, R, tcp = self._obs(joints, free, head, float(obs.get("seen_age_s", 0.0)), obs.get("in_hand"),
                              table_z, float(obs.get("person_bearing", 0.0)), float(obs.get("person_dist", 0.85)), qd)
        a = self._policy(o)
        t, Rd, close = self._target(a, R, tcp, free, head, table_z)
        self.prev = a.astype(np.float32)
        changed = close != self.closed
        self.closed = close
        return {"pose": self._pose(t, Rd), "close": close, "gripper_changed": changed, "action": a.tolist(),
                "tcp_target": t.tolist(), "R": Rd.tolist()}

    def _ik_moving(self, pose, joints, pieces=(1, 3, 8), strict=False):
        """IK for the flange pose from the joints now; a big turn (the controller's IK takes bounded steps) is split
        into smaller moves, each solved from the last."""
        T0 = self.kin.fk(joints)
        p0, R0 = T0[:3, 3], T0[:3, :3]
        p1, R1 = np.array(pose[:3], float), rpy_matrix(pose[3:])
        rv = rotvec(R0.T @ R1)
        for n in pieces:
            q = list(joints)
            for k in range(1, n + 1):
                f = k / n
                Rk = R0 @ rotvec_matrix(f * rv)
                q = self.kin.ik([*(p0 + f * (p1 - p0)), *rpy_deg(Rk)], q)
                if q is None:
                    break
            if q is not None:
                return q
        return None if strict else self._dls(pose, joints)

    def _dls(self, pose, joints, iters=60, lam=20.0):
        """As the training's arm: damped least squares towards the pose, position first (1 rad weighs as
        tilt_weight m), the closest reachable joints when the exact pose is not (the controller's IK refuses it).
        The roll-out goes on from what the arm can do (as in training, where the arm lags a target it cannot reach)."""
        w = 1000.0 * self.meta.get("tilt_weight", 0.25)
        p1, R1 = np.array(pose[:3], float), rpy_matrix(pose[3:])
        q = np.array(joints, float)

        def err(qq):
            T = self.kin.fk(list(qq))
            return np.concatenate([p1 - T[:3, 3], w * (T[:3, :3] @ rotvec(T[:3, :3].T @ R1))])
        e = err(q)
        for _ in range(iters):
            J = np.zeros((6, 6))
            for j in range(6):
                dq = np.zeros(6)
                dq[j] = 0.05
                J[:, j] = (err(q + dq) - e) / -0.05
            step = np.linalg.solve(J.T @ J + lam * np.eye(6), J.T @ e)
            step *= min(1.0, 5.0 / max(np.abs(step).max(), 1e-9))
            q = q + step
            e = err(q)
            if np.linalg.norm(e[:3]) < 0.5 and np.linalg.norm(e[3:]) < 1.0:
                break
        return [float(v) for v in q]

    # ---------- the grasp, by a kinematic roll-out ----------
    def act(self, obs, max_steps=150):
        """Roll the policy out from obs["joints"] with the arm reaching every target (robot/kinematics.ik) and the
        rose lying as seen, until it shuts the gripper. Returns {"pose": flange pose at the grasp, "steps": flange poses
        on the way, "close": True} or {"pose": None, "reason": ...}."""
        self.reset()
        joints = list(obs["joints"])
        steps = []
        o2 = dict(obs)
        o2["gripper_closed"] = False
        for k in range(max_steps):
            o2["joints"] = joints
            o2["seen_age_s"] = 0.1
            o2["in_hand"] = False
            out = self.step(o2)
            if out["close"]:
                q = self._ik_moving(out["pose"], joints, strict=True)
                if q is None:
                    return {"pose": None, "steps": steps, "reason": "grasp out of reach", "policy_steps": k + 1}
                pose = self.kin.pose(q) if hasattr(self.kin, "pose") else out["pose"]
                return {"pose": pose, "joints": q, "steps": steps, "close": True, "policy_steps": k + 1}
            nxt = self._ik_moving(out["pose"], joints)
            steps.append(out["pose"] if nxt is None else self.kin.pose(nxt) if hasattr(self.kin, "pose")
                         else out["pose"])
            if nxt is None:
                return {"pose": None, "steps": steps, "reason": "target out of reach", "policy_steps": k + 1}
            joints = nxt
        return {"pose": None, "steps": steps, "reason": "no grasp within the roll-out", "policy_steps": max_steps}


if __name__ == "__main__":
    p = FlowerPolicy(sys.argv[1] if len(sys.argv) > 1 else None)
    q0 = [math.degrees(v) for v in p.meta["start_q"]]
    r = p.act({"rose_free": [150.0, 250.0, -321.0], "rose_head": [520.0, 600.0, -290.0], "joints": q0,
               "table": [[0.0, 300.0, p.meta["table_z"] * 1000.0], [0.0, 0.0, 1.0]]})
    print({k: v for k, v in r.items() if k != "steps"}, "steps", len(r["steps"]))

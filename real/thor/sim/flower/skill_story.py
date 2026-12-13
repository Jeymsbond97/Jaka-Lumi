"""The flower showcase story driven by the robot's own flower skill (method A, manipulation/flower.py), in MuJoCo.

The arm is not moved by a learned policy here. The skill's planner (choose_grasp: the align, hover, grasp, lift and
raise poses, their joints, and the head-up offer) works on the rose's true pose in the simulation, and its moves are
run the way the robot's controller runs them: joint moves synchronised at the skill's speeds (60 deg/s, the Cobo pi
limit; 85 % of it with the rose in the hand) with trapezoidal acceleration (robot/motion.py JOINT_ACCEL_FACTOR),
straight moves at the skill's speeds (120 mm/s in the air, 25 mm/s for the last approach, 8 mm/s for the descent and
the first lift, 60 mm/s with the rose) with the controller's acceleration (ACCEL_FACTOR), and the skill's pauses (the
wrist camera's looks, the grip settling, the checks). The arm follows its joint path exactly, as the real arm does
(no sway): stiff joint servos follow the path within 0.05 deg. The planner's kinematics are the offline ones (robot/kinematics.py,
the arm model the controller's answers were fitted to); nothing here talks to the robot (every controller call is
refused).

Injected events (the skill does not cause them): the two slips (the gripper opens half way during a lift, the rose
falls under physics), and the person (drawn only), who takes the rose at the offer (its velocity follows the hand
while held), holds it, and lays it back on the table. What the skill does after each of them is the skill's own
logic: after a drop it opens, looks again from where the arm is and plans again; after a release it goes home, sees
the rose on the table again and, asked, picks it again.

    MUJOCO_GL=egl .venv-sim/bin/python sim/flower/skill_story.py --video out.mp4 --events out.json
    ... --test           # only the first pick: look, align, down, grip, lift, head up (no slips, no person)

The model is sim/flower/flower_real.xml (`python sim/flower/build.py --real-jaws`): the jaws turned as on the robot.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import mujoco
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
from manipulation import skills  # noqa: E402
from robot import kinematics, motion  # noqa: E402


def _offline_only(name, controller=False, **args):
    """skills._ask without the robot: the offline kinematics answer, anything else is refused."""
    if name in ("kine_forward", "kine_inverse"):
        return kinematics.ask(name, **args)
    raise RuntimeError(f"skill_story: no robot here ({name} refused)")


skills._ask = _offline_only
import manipulation.flower as F  # noqa: E402
import build  # noqa: E402
import person as P  # noqa: E402
import rose as R  # noqa: E402

MODEL = build.OUT_REAL
DT = 0.001                    # physics step (the stiff pads need it, as the sim-to-sim check)
CTRL_DT = 0.01                # joint path samples (100 Hz); linear in between
ARM_KP, ARM_KV = 3000.0, 100.0   # N m / rad, N m s / rad: the joints follow their path within 0.05 deg
# ---- the controller's motion (robot/motion.py, manipulation/flower.py) ----
JOINT_DEG_S = motion.joint_deg_s(F.JOINT_SPEED)                        # 60 deg/s at the owner's 102 %
HOLD_DEG_S = JOINT_DEG_S * F.HOLD_PERCENT / 100.0                      # with the rose in the hand
J_ACCEL = motion.JOINT_ACCEL_FACTOR
L_ACCEL = motion.ACCEL_FACTOR
ORI_DEG_S = 30.0              # a straight move that mostly turns the hand: at most this fast (estimate)
GRIP_S = 0.21                 # GEP2006IO at switch level 1: 0.21 s to close or open (datasheet)
GRIP_N = 40.0                 # N per jaw: the GEP2006IO's force at switch level 1 (datasheet; the RL work caps it at 10)
# ---- the skill's pauses (s): from a real run's log (logs/api.log, 2026-12-11 16:03-16:05) ----
LOOK_S = 5.0                  # the wrist camera's look and the rose found ("phase looking" -> "seen by ...")
PLAN_S = 1.0                  # the head side and the plan
ALIGN_VIEW_S = 1.5            # the stalk seen from the align pose ...
CORRECT_S = 1.0               # ... and from the corrected pose
GAP_VIEW_S = 1.0              # over the stalk: between the fingers
CHECK_S = 0.8                 # in_hand() after the lift, the head check at raise and at the offer
NEAR_LOOK_S = 2.0             # after a drop: the wrist camera from where the arm is
ASK_S = 4.0                   # a rose on the table after one was given: asked first, then the guest's yes
# ---- the story ----
S_HAND = 0.39                 # the person takes the stalk this far from the free end (under the bloom)
TAU = 0.03                    # the hand's hold on the stalk: its velocity follows the hand
SLIP_AT = (0.70, 0.55)        # the injected slips: at this part of the first lift (1st pick), of the raise (2nd)
INTRO_S, OUTRO_S = 2.0, 4.0
FOVY = 32.0                   # deg, the film camera's vertical field of view
ROSE_START = ((0.136, 0.245), 162.6)  # free end (m), stalk direction (deg): as the rose lay in a real run (api.log
                                      # 2026-12-11 16:04: free end (136, 245), head end (-284, 376) mm)
PUT_BACK = ((0.120, 0.270), 170.0)    # where the person lays it down
PERSON_SIDE_DEG = -45.0               # the person stands this far to Lumi's right (+: left, as the skill's bearings) ...
PERSON_M = 1.20                       # ... this far from the arm's base, across the table
CHEST_Z = 1.28                        # their chest above the floor (what the torso camera would measure)


def smooth(t):
    t = min(max(t, 0.0), 1.0)
    return t * t * (3 - 2 * t)


def rotvec(Rm):
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, np.asarray(Rm, float).flatten())
    v = np.zeros(3)
    mujoco.mju_quat2Vel(v, q, 1.0)
    return v


def slerp_R(R0, R1, t):
    q0, q1 = np.zeros(4), np.zeros(4)
    mujoco.mju_mat2Quat(q0, np.asarray(R0, float).flatten())
    mujoco.mju_mat2Quat(q1, np.asarray(R1, float).flatten())
    if np.dot(q0, q1) < 0:
        q1 = -q1
    q = (1 - t) * q0 + t * q1
    q /= np.linalg.norm(q)
    m = np.zeros(9)
    mujoco.mju_quat2Mat(m, q)
    return m.reshape(3, 3)


def lying_R(deg):
    a = math.radians(deg)
    x = np.array([math.cos(a), math.sin(a), 0.0])
    z = np.array([0.0, 0.0, 1.0])
    return np.stack([x, np.cross(z, x), z], 1)


def trapezoid(dist, v, a):
    """Duration and s(t) of a trapezoidal profile over `dist` at top speed v, acceleration a."""
    if dist <= 1e-9:
        return 0.0, lambda t: dist
    ta = v / a
    if v * ta >= dist:                       # never reaches v: a triangle
        ta = math.sqrt(dist / a)
        v = a * ta
    tc = (dist - v * ta) / v
    T = 2 * ta + tc

    def s(t):
        t = min(max(t, 0.0), T)
        if t < ta:
            return 0.5 * a * t * t
        if t < ta + tc:
            return 0.5 * a * ta * ta + v * (t - ta)
        r = T - t
        return dist - 0.5 * a * r * r
    return T, s


class MjSim:
    """The MuJoCo side: the arm set on its path every step, the gripper by its actuator, the rose free."""

    def __init__(self):
        m = self.m = mujoco.MjModel.from_xml_path(str(MODEL))
        m.opt.timestep = DT
        m.eq_solref[:] = (0.002, 1.0)                # the right jaw follows the left stiffly (parallel gripper)
        for g in range(m.ngeom):
            if m.geom(g).name in ("pad_l", "pad_r") or m.geom_bodyid[g] == m.body("rose").id:
                m.geom_solref[g] = (0.002, 1.0)
            if m.geom_bodyid[g] == m.body("person").id:  # the stand-in column: the drawn person replaces it
                m.geom_rgba[g, 3] = 0.0
        a = self.grip_act = m.actuator("gripper").id
        m.actuator_gainprm[a, 0] = 3000.0
        m.actuator_biasprm[a, 1] = -3000.0
        m.actuator_ctrlrange[a] = (-0.003, R.JAW_STROKE)
        m.actuator_forcerange[a] = (-GRIP_N, GRIP_N)
        self.d = mujoco.MjData(m)
        self.arm_adr = [m.jnt_qposadr[m.joint(f"j{i + 1}").id] for i in range(6)]
        self.arm_dof = [m.jnt_dofadr[m.joint(f"j{i + 1}").id] for i in range(6)]
        self.arm_act = [m.actuator(f"j{i + 1}").id for i in range(6)]
        for a in self.arm_act:                       # stiff position servos (the real arm does not sway)
            m.actuator_gainprm[a, 0] = ARM_KP
            m.actuator_biasprm[a, 1] = -ARM_KP
            m.actuator_biasprm[a, 2] = -ARM_KV
            m.actuator_forcelimited[a] = 1
            m.actuator_forcerange[a] = (-500.0, 500.0)
        self.jaw = [m.jnt_qposadr[m.joint(n).id] for n in ("jaw_l", "jaw_r")]
        self.rose_adr = m.jnt_qposadr[m.joint("rose").id]
        self.rose_dof = m.jnt_dofadr[m.joint("rose").id]
        self.rose_body = m.body("rose").id
        self.tcp = m.site("tcp").id
        self.t = 0.0
        self.dt = DT

    def reset(self, q_deg, free, deg):
        mujoco.mj_resetData(self.m, self.d)
        self.d.qpos[self.arm_adr] = np.radians(q_deg)
        self.d.qpos[self.jaw] = R.JAW_STROKE
        self.d.ctrl[self.grip_act] = R.JAW_STROKE
        self.place_rose(free, deg)

    def place_rose(self, free, deg, lift=0.002):
        a = math.radians(deg)
        q = np.zeros(4)
        pitch = -math.asin((R.HEAD_R - R.STALK_R) / R.HEAD_X)
        mujoco.mju_euler2Quat(q, np.array([0.0, pitch, a]), "XYZ")
        self.d.qpos[self.rose_adr:self.rose_adr + 3] = [free[0], free[1], build.TABLE_Z + R.STALK_R + lift]
        self.d.qpos[self.rose_adr + 3:self.rose_adr + 7] = q
        self.d.qvel[self.rose_dof:self.rose_dof + 6] = 0
        mujoco.mj_forward(self.m, self.d)

    def step(self, q_deg, dq_deg, grip):
        d = self.d
        d.ctrl[self.arm_act] = np.radians(q_deg)
        d.ctrl[self.grip_act] = grip
        mujoco.mj_step(self.m, d)
        self.t += DT

    def rose(self):
        return self.d.xpos[self.rose_body].copy(), self.d.xmat[self.rose_body].reshape(3, 3).copy()

    def set_rose_vel(self, v, w):
        Rr = self.d.xmat[self.rose_body].reshape(3, 3)
        self.d.qvel[self.rose_dof:self.rose_dof + 3] = v
        self.d.qvel[self.rose_dof + 3:self.rose_dof + 6] = Rr.T @ w

    def add_rose_vel(self, v):
        self.d.qvel[self.rose_dof:self.rose_dof + 3] += v

    def jaw_gap(self):
        return float(sum(self.d.qpos[self.jaw]))

    def tcp_pos(self):
        return self.d.site_xpos[self.tcp].copy()


class Story:
    def __init__(self, sim, test=False):
        self.sim = sim
        self.test = test
        self.plane = F.table_plane()
        self.home = motion.poses()[skills.home()]
        self.q = np.array(self.home, float)
        self.grip_goal = self.grip_cmd = R.JAW_STROKE
        self.events = []
        self.frame_cb = None
        self.frame_t = 0.0
        self.slip = None              # (segment name, part of it) armed
        self.slips = 0
        self.carry = None             # (point, R, velocity) while the person holds the rose
        self.hand_path = None
        # the person: across the table to Lumi's right, facing the arm's base
        a = math.radians(PERSON_SIDE_DEG)
        self.chest = np.array([-PERSON_M * math.sin(a), PERSON_M * math.cos(a), build.FLOOR_Z + CHEST_Z])
        self.stand = (float(self.chest[0]), float(self.chest[1]))
        self.facing = math.atan2(-self.chest[1], -self.chest[0])
        Rp = P._frame(self.facing)
        base = np.array([*self.stand, build.FLOOR_Z])
        self.hand_rest = base + Rp @ np.array([0.22, 0.06, 0.82])
        self.hand_chest = base + Rp @ np.array([0.10, 0.30, 1.12])
        self.hand = self.hand_rest.copy()

    @property
    def t(self):
        return self.sim.t

    def mark(self, name):
        self.events.append((round(self.t, 2), name))
        print(f"{self.t:6.1f} s  {name}", flush=True)

    # ---------- stepping ----------
    def _step(self, q, dq):
        if self.hand_path is not None:
            self.hand_path(self.t)
        if self.carry is not None:
            self._drive_rose()
        step = R.JAW_STROKE / GRIP_S * self.sim.dt
        self.grip_cmd += float(np.clip(self.grip_goal - self.grip_cmd, -step, step))
        self.sim.step(q, dq, self.grip_cmd)
        if self.frame_cb is not None and self.t >= self.frame_t:
            self.frame_cb(self)
            self.frame_t += 1.0 / 30.0

    def wait(self, s):
        for _ in range(int(round(s / self.sim.dt))):
            self._step(self.q, np.zeros(6))

    def run_path(self, qs, name=""):
        """Joint samples at CTRL_DT: linear in between, the velocity from the samples."""
        qs = np.asarray(qs, float)
        n = max(1, int(round(CTRL_DT / self.sim.dt)))
        slip_k = None
        if self.slip is not None and self.slip[0] == name:
            slip_k = int(self.slip[1] * (len(qs) - 1))
        for k in range(1, len(qs)):
            a, b = qs[k - 1], qs[k]
            dq = (b - a) / CTRL_DT
            for i in range(n):
                self._step(a + (b - a) * (i + 1) / n, dq)
            if slip_k is not None and k == slip_k:
                self._slip()
        self.q = qs[-1].copy()

    def move_joints(self, target, deg_s=JOINT_DEG_S, name=""):
        start = self.q.copy()
        target = np.array(motion.nearest(list(target), list(start)), float)
        delta = target - start
        dist = float(np.abs(delta).max())
        T, s = trapezoid(dist, deg_s, deg_s * J_ACCEL)
        n = max(1, int(math.ceil(T / CTRL_DT)))
        qs = [start + delta * (s(T * k / n) / dist if dist > 0 else 1.0) for k in range(n + 1)]
        self.run_path(qs, name)

    def move_line(self, pose, mm_s, name=""):
        T0 = kinematics.fk(list(self.q))
        p0, R0 = T0[:3, 3], T0[:3, :3]
        R1, p1 = F._frame_of(pose)
        dist = float(np.linalg.norm(p1 - p0))
        ang = math.degrees(np.linalg.norm(rotvec(R1 @ R0.T)))
        Tp, sp = trapezoid(dist, mm_s, mm_s * L_ACCEL)
        Ta, sa = trapezoid(ang, ORI_DEG_S, ORI_DEG_S * L_ACCEL)
        if Ta > Tp:                                          # mostly a turn: timed by the turn
            Tp, frac = Ta, (lambda t: sa(t) / ang)
        else:
            frac = (lambda t: sp(t) / dist) if dist > 0 else (lambda t: 1.0)
        n = max(1, int(math.ceil(Tp / CTRL_DT)))
        qs, seed = [self.q.copy()], list(self.q)
        for k in range(1, n + 1):
            f = frac(Tp * k / n)
            p = p0 + f * (p1 - p0)
            Rm = slerp_R(R0, R1, f)
            j = kinematics.ik(list(p) + skills.rpy_of(Rm), seed)
            if j is None:
                raise RuntimeError(f"no IK on the straight move ({name}) at {f:.2f}")
            j = motion.nearest(list(j), seed)
            qs.append(np.array(j, float))
            seed = j
        self.run_path(qs, name)

    def close(self):
        self.grip_goal = -0.003
        self.wait(GRIP_S)

    def open(self):
        self.grip_goal = R.JAW_STROKE
        self.wait(GRIP_S)

    # ---------- the rose ----------
    def rose_seen(self):
        """The rose as the skill's eyes would give it: free end and where the head begins (mm, arm base frame)."""
        o, Rr = self.sim.rose()
        free = o * 1000.0
        head = (o + R.STALK_END * Rr[:, 0]) * 1000.0
        return F.Rose(free, head)

    def held(self):
        o, Rr = self.sim.rose()
        tcp = self.sim.tcp_pos()
        ax = Rr[:, 0]
        c = o + np.clip(np.dot(tcp - o, ax), 0, R.ROSE_LEN) * ax
        return np.linalg.norm(c - tcp) < 0.012 and self.sim.jaw_gap() < 0.006

    def lying(self):
        o, Rr = self.sim.rose()
        return abs(Rr[2, 0]) < 0.2 and o[2] < build.TABLE_Z + 0.03

    def _drive_rose(self):
        tgt, Rt, vt = self.carry
        o, Rr = self.sim.rose()
        pt = o + S_HAND * Rr[:, 0]
        w = rotvec(Rt @ Rr.T) / TAU
        v_pt = (tgt - pt) / TAU + vt
        self.sim.set_rose_vel(v_pt - np.cross(w, pt - o), w)

    def _slip(self):
        """Injected: the grip loosens (the gripper opens half way), the rose falls under physics."""
        self.slip = None
        self.slips += 1
        self.grip_goal = self.grip_cmd = R.JAW_STROKE * 0.5
        self.mark("slip")

    # ---------- the skill's steps ----------
    def look(self):
        self.wait(LOOK_S)
        rose = self.rose_seen()
        self.wait(PLAN_S)
        return rose

    def pick(self, rose):
        """FlowerSkill.pick / _pick_once with the planner's poses; True when held at raise."""
        plan = F.choose_grasp(rose, self.plane, list(self.q))
        if plan is None or isinstance(plan, F.Regrasp):
            raise RuntimeError(f"no plain grasp plan for the rose at {rose.free[:2]} -> {rose.head[:2]}")
        self.plan = plan
        self.open()
        self.move_joints(plan.joints["align"], name="align")
        self.wait(ALIGN_VIEW_S + CORRECT_S)
        self.move_line(plan.pose("hover"), F.APPROACH_MM_S, "hover")
        self.wait(GAP_VIEW_S)
        self.move_line(plan.pose("grasp"), F.DESCEND_MM_S, "grasp")
        self.close()
        self.mark("grip")
        self.wait(F.GRIP_SETTLE_S)
        self.move_line(plan.pose("lift"), F.DESCEND_MM_S, "lift")
        self.wait(CHECK_S)
        if not self.held():                                   # in_hand() no: on up slowly and look again
            Rm = F._frame_of(plan.pose("lift"))[0]
            up = F.tips_of(plan.pose("grasp")) + [0.0, 0.0, F.LIFT2_MM]
            self.move_line(F.pose_for(up, Rm), F.DESCEND_MM_S, "lift2")
            self.wait(CHECK_S)
            if not self.held():
                return self._dropped()
        self.move_line(plan.way[-1][1], F.HOLD_MM_S, "raise")
        self.wait(CHECK_S)
        if not self.held():                                   # _not_held at raise
            return self._dropped()
        return True

    def _dropped(self):
        """The skill after a drop: open right here, say it fell, look again from here."""
        self.open()
        self.wait(1.0)                                        # the rose settles; FELL is said
        self.wait(NEAR_LOOK_S)
        return False

    def offer(self):
        """hand_over's offer: toward the person (person_offer_tips from their chest, as the torso camera gives it,
        each checked by _offer from here; the first that passes), else the plan's fixed offer."""
        plan = self.plan
        jo = plan.offer[1]
        tips = F.person_offer_tips({"chest_mm": list(self.chest * 1000.0)}, 0.0)
        for tip, why in tips:
            got = F._offer(plan.held, list(self.q), self.plane, tips=[tip])
            if got is not None:
                jo = got[1][1]
                print(f"offer toward the person: held at {np.round(tip)} ({why})", flush=True)
                break
        else:
            print("offer: the fixed offer point (no offer toward the person passes)", flush=True)
        self.move_joints(jo, HOLD_DEG_S, "offer")
        self.wait(CHECK_S)
        return self.held()

    # ---------- the person ----------
    def person_takes(self):
        o, Rr = self.sim.rose()
        grab = o + S_HAND * Rr[:, 0] + np.array([0.0, 0.0, 0.0])
        h0, t0, T = self.hand.copy(), self.t, 1.6

        def reach(t):
            self.hand = h0 + smooth((t - t0) / T) * (grab - h0)
        self.hand_path = reach
        self.wait(T)
        self.hand_path = None
        o, Rr = self.sim.rose()
        pt = o + S_HAND * Rr[:, 0]
        self.hand = pt
        self.carry = (pt.copy(), Rr.copy(), np.zeros(3))
        self.mark("person takes it")
        self.wait(1.0)                                        # "thank you": the skill hears it
        self.open()                                           # _release: open, settle
        self.wait(F.SETTLE_S)
        return pt, Rr

    def move_hand(self, a, b, Ra, Rb, T, arm_target=None):
        """The person's hand (with the rose when it holds it) from a to b in T s; the arm meanwhile on its own path
        (arm_target: a joint move run alongside) or still."""
        t0 = self.t

        def path(t):
            s = min(max((t - t0) / T, 0.0), 1.0)
            k = smooth(s)
            dk = 6 * s * (1 - s) / T
            self.hand = a + k * (b - a)
            if self.carry is not None:
                self.carry = (self.hand.copy(), slerp_R(Ra, Rb, k), dk * (b - a))
        self.hand_path = path
        if arm_target is not None:
            self.move_joints(arm_target)
        if self.t < t0 + T:
            self.wait(t0 + T - self.t)
        self.hand_path = None

    # ---------- the story ----------
    def run(self, frame_cb=None):
        self.frame_cb = frame_cb
        self.sim.reset(self.home, *ROSE_START)
        self.wait(INTRO_S)
        self.mark("look")
        rose = self.look()
        self.mark("pick")
        if self.test:
            if not self.pick(rose):
                return False, "the test pick dropped it"
            self.mark("head up")
            self.offer()
            self.wait(2.0)
            return True, "test pick"
        given = 0
        while True:
            if given == 0 and self.slips < 2:
                self.slip = (("lift", SLIP_AT[0]) if self.slips == 0 else ("raise", SLIP_AT[1]))
            if not self.pick(rose):
                if not self.lying():
                    return False, "the rose did not land lying on the table"
                self.mark("re-pick")
                rose = self.rose_seen()
                self.wait(PLAN_S)
                continue
            self.mark("offer" if given == 0 else "re-pick and offer")
            if not self.offer():
                return False, "dropped on the way to the offer"
            self.wait(2.0)                                    # OFFER is said
            pt, Rr = self.person_takes()
            given += 1
            home = motion.nearest(self.home, list(self.q))
            # the person brings the rose in while the arm goes home (_back_home)
            self.move_hand(pt, self.hand_chest, Rr, Rr, 1.5, arm_target=home)
            self.wait(1.5)
            if given == 2:
                self.mark("the person keeps it")
                self.wait(OUTRO_S)
                return True, "story told"
            self.mark("person puts it back")
            (fx, fy), deg = PUT_BACK
            Rl = lying_R(deg)
            o_target = np.array([fx, fy, build.TABLE_Z + R.STALK_R + 0.03])
            drop_pt = o_target + S_HAND * Rl[:, 0]
            above = drop_pt + np.array([0.0, 0.0, 0.15])
            self.move_hand(self.hand_chest, above, Rr, Rl, 1.8)
            self.move_hand(above, drop_pt, Rl, Rl, 1.0)
            self.carry = None                                 # let go 3 cm over the table: it drops and lies
            h0, t1 = self.hand.copy(), self.t

            def back(t):
                up = h0 + np.array([0.0, 0.0, 0.15])
                if t - t1 < 0.6:
                    self.hand = h0 + smooth((t - t1) / 0.6) * (up - h0)
                else:
                    self.hand = up + smooth((t - t1 - 0.6) / 1.2) * (self.hand_rest - up)
            self.hand_path = back
            self.wait(1.8)
            self.hand_path = None
            if not self.lying():
                return False, "the put-back rose is not lying on the table"
            self.mark("look")
            rose = self.look()                                # seen again: asked first (ask_first), then yes
            self.wait(ASK_S)
            self.mark("re-pick")
            rose = self.rose_seen()


# ---------- rendering ----------
class Film:
    def __init__(self, sim, path, width=1920, height=1080, cam=None):
        import imageio.v2 as imageio
        m = sim.m
        m.vis.global_.offwidth, m.vis.global_.offheight = width, height
        m.vis.quality.shadowsize = 8192
        m.vis.headlight.ambient[:] = (0.35, 0.35, 0.35)
        m.vis.headlight.diffuse[:] = (0.45, 0.45, 0.45)
        m.vis.global_.fovy = FOVY                      # a longer lens from further away: less distortion
        m.light_castshadow[:] = 0                      # one soft shadow from the light overhead, no hard side shadows
        m.light_castshadow[0] = 1
        if hasattr(m, "light_bulbradius"):
            m.light_bulbradius[0] = 0.25
        fl = m.material("floor").id                    # a plain light floor (the owner's room), not the checker
        m.mat_texid[fl] = -1
        m.mat_rgba[fl] = (0.93, 0.91, 0.88, 1.0)
        m.mat_reflectance[fl] = 0.0
        self.r = mujoco.Renderer(m, height, width)
        self.w = imageio.get_writer(path, fps=30, codec="libx264", quality=None, macro_block_size=1,
                                    output_params=["-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p"])
        self.cam = mujoco.MjvCamera()
        self.camp = cam or {}
        self.n = 0

    def view(self, s):
        c = self.camp
        cam = self.cam
        cam.lookat[:] = c.get("lookat", (0.18, 0.45, 0.02))
        cam.distance = c.get("distance", 3.10) - 0.06 * math.sin(s / 40.0)
        cam.azimuth = c.get("azimuth", 300.0) + 4.0 * math.sin(s / 35.0)
        cam.elevation = c.get("elevation", -6.0)

    def __call__(self, story):
        self.view(story.t)
        self.r.update_scene(story.sim.d, self.cam)
        scn = self.r.scene
        types = {"capsule": mujoco.mjtGeom.mjGEOM_CAPSULE, "sphere": mujoco.mjtGeom.mjGEOM_SPHERE,
                 "box": mujoco.mjtGeom.mjGEOM_BOX}
        if not story.test:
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
    ap.add_argument("--video", default=None)
    ap.add_argument("--events", default=None)
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--cam", default=None, help="json: lookat, distance, azimuth, elevation")
    a = ap.parse_args()
    sim = MjSim()
    st = Story(sim, test=a.test)
    film = Film(sim, a.video, cam=json.loads(a.cam) if a.cam else None) if a.video else None
    try:
        ok, why = st.run(frame_cb=film)
    except RuntimeError as e:
        ok, why = False, str(e)
    if film:
        film.close()
        print(f"wrote {a.video}: {film.n} frames", flush=True)
    print(f"{'OK' if ok else 'FAILED'} ({why}), {st.t:.1f} s", flush=True)
    if a.events:
        Path(a.events).write_text(json.dumps({"ok": ok, "why": why, "seconds": st.t, "events": st.events}, indent=1))


if __name__ == "__main__":
    main()

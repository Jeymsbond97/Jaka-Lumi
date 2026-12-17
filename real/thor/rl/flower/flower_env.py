"""The flower hand-over in Isaac Lab: the rose lies anywhere on the table in any direction; Lumi picks it by the stalk,
lifts it, turns it head-up and holds it at the hand-over point towards the person, still, for a second ("given").
Then the person hands it back: it is thrown onto the table again and the next pick starts, in the same episode. While
lifting, the rose is sometimes knocked out of the fingers (a slip) and has to be picked again.

Actions (10 Hz): the grasp point (3 mm up the fingers from the closed tips) moves by up to `step_m`; the hand turns
about the vertical (`dyaw`, only while the gripper is shut: while open, code turns the jaws across the stalk as it is
seen) and tilts about the jaw axis (`dtilt`: 90 deg puts a gripped stalk upright); the binary Zimmer opens or shuts.
The hand's target goes through a damped least squares IK every physics step, as in rl/sorting.

The teacher sees the simulator's rose; the student (cfg.student_obs) only what the robot has: its joints, its own
gripper command, the camera's late, noisy, sometimes missing rose estimate, a noisy in-hand flag, and the person's
bearing and distance.
"""
from __future__ import annotations

import math
from collections.abc import Sequence

import torch

from isaaclab.envs import DirectRLEnv
from isaaclab.utils.math import matrix_from_quat, quat_from_euler_xyz

from .flower_env_cfg import (ARM_JOINTS, JAW_JOINTS, JAW_OPEN, JOINT_LIM_DEG, START_Q, START_YAW_DEG, TABLE_C,
                             TABLE_HALF, TABLE_Z, TCP_IN_GRIPPER, FlowerEnvCfg, R, drive_dr_term)

GRIP_S = (0.02, R.GRIP_MAX - 0.01)     # where along the stalk a grasp counts (m from the free end)
HEAD_C = R.HEAD_X                      # the head's centre along the stalk
TCP0 = torch.tensor([0.27, 0.31, TABLE_Z + 0.15])   # the grasp point at START_Q (sim/flower/reach.py IK)
FINGER_LEN = 0.045                     # the grasping part of the fingers, from the tips up
JAW_SQUEEZE = -0.0005                  # the shut jaws are driven past closed, so the stiff drive squeezes with its full
                                       # (capped) force on a 4 mm stalk, as the Zimmer does


def seg_closest(p, a, b):
    """Closest point to p on segment a-b, and its parameter 0..1 (batched (..., 3))."""
    ab = b - a
    t = ((p - a) * ab).sum(-1) / (ab * ab).sum(-1).clamp_min(1e-9)
    t = t.clamp(0.0, 1.0)
    return a + t[..., None] * ab, t


def guard_goal(stop, on, hold, q, goal):
    """The body guard's joint goal: while it stops the arm, the joints where the stop began (latched on the first
    stopped step), else the IK goal. Returns (goal, hold, on)."""
    hold = torch.where((stop & ~on)[:, None], q, hold)
    return torch.where(stop[:, None], hold, goal), hold, stop


def streak_reward(at, streak, hold_steps):
    """The still-streak term per step: at the hand-over point, head up and still (`at`), the reward grows with the
    streak of such steps (`streak`, this step included) up to 1 at `hold_steps`, so breaking a nearly full streak
    costs most (the student's main failure: still runs of 9 steps where 10 hand the rose over)."""
    return at.float() * (streak.float() / hold_steps).clamp(max=1.0)


def held_track_reading(read, fresh, use):
    """The held-stalk tracker: where `use` (held and the tracker saw it this step) the reading is the fresh estimate."""
    return torch.where(use[:, None], fresh, read)


def seg_seg(p1, q1, p2, q2, iters=3):
    """Approximate closest points between two segments (alternating projection, batched)."""
    c2, _ = seg_closest(0.5 * (p1 + q1), p2, q2)
    for _ in range(iters):
        c1, t1 = seg_closest(c2, p1, q1)
        c2, t2 = seg_closest(c1, p2, q2)
    return c1, c2, t1, t2


class FlowerEnv(DirectRLEnv):
    cfg: FlowerEnvCfg

    def __init__(self, cfg: FlowerEnvCfg, render_mode: str | None = None, **kwargs):
        term = drive_dr_term(cfg.drive_dr)
        if term is not None:
            cfg.events.drives = term
        super().__init__(cfg, render_mode, **kwargs)
        self.robot = self.scene["robot"]
        self.rose = self.scene["rose"]
        self.arm_ids = self.robot.find_joints(ARM_JOINTS, preserve_order=True)[0]
        self.jaw_ids = self.robot.find_joints(JAW_JOINTS, preserve_order=True)[0]
        self.grip_body = self.robot.find_bodies("gripper")[0][0]
        self.link_bodies = self.robot.find_bodies(["a2", "a3", "a4", "a5", "a6", "gripper"], preserve_order=True)[0]
        # keep-out boxes of the robot body in the env frame (from the meshes): the column below the shoulder, then
        # the chest, the shoulder housing and the head
        self.body_lo = torch.tensor([[-0.14, -0.065, -1.0], [-0.27, -0.095, -0.07]], device=self.device)
        self.body_hi = torch.tensor([[-0.005, 0.065, -0.07], [0.035, 0.07, 0.42]], device=self.device)
        self.jac_idx = self.grip_body - 1 if self.robot.is_fixed_base else self.grip_body
        self.jac_cols = [j + self.robot.num_base_dofs for j in self.arm_ids]
        n, d = self.num_envs, self.device
        self.tcp_off = torch.tensor(TCP_IN_GRIPPER, device=d)
        self.start_q = torch.tensor(START_Q, device=d)
        self.qlim = torch.tensor([math.radians(v) for v in JOINT_LIM_DEG], device=d)
        self.lo = torch.tensor(cfg.workspace_lo, device=d)
        self.hi = torch.tensor(cfg.workspace_hi, device=d)
        self.ref = torch.tensor([0.25, 0.32, TABLE_Z], device=d)

        self.target = torch.zeros(n, 3, device=d)
        self.yaw = torch.full((n,), math.radians(START_YAW_DEG), device=d)
        self.tilt = torch.zeros(n, device=d)
        self.R_des = torch.eye(3, device=d).repeat(n, 1, 1)
        self.jaw_goal = torch.full((n,), JAW_OPEN, device=d)
        self.jaw_cmd = torch.full((n,), JAW_OPEN, device=d)
        self.close_cmd = torch.zeros(n, dtype=torch.bool, device=d)
        self.pending = torch.zeros(n, dtype=torch.bool, device=d)      # a command waiting out the delay
        self.pending_close = torch.zeros(n, dtype=torch.bool, device=d)
        self.pending_left = torch.zeros(n, dtype=torch.long, device=d)
        self.cmd_delay = torch.zeros(n, dtype=torch.long, device=d)
        self.jaw_speed = torch.full((n,), JAW_OPEN / 0.3, device=d)
        self.lockout = torch.zeros(n, dtype=torch.long, device=d)       # steps the gripper stays open after a slip
        self.actions = torch.zeros(n, 6, device=d)
        self.prev_actions = torch.zeros(n, 6, device=d)
        self.arm_goal = self.start_q.repeat(n, 1)
        self.table_belief = torch.full((n,), TABLE_Z, device=d)
        self.table_true = torch.full((n,), TABLE_Z, device=d)     # the table top this episode (cfg.table_dz_m)
        self.table_obj = self.scene["table"] if "table" in self.scene.rigid_objects else None
        self.mass0 = self.rose.data.body_mass.torch.clone() if hasattr(self.rose.data.body_mass, "torch") \
            else self.rose.data.body_mass.clone()
        self.inertia0 = self.rose.data.body_inertia.torch.clone() if hasattr(self.rose.data.body_inertia, "torch") \
            else self.rose.data.body_inertia.clone()
        self.mass_k = torch.ones(n, device=d)

        # the person
        self.bearing = torch.zeros(n, device=d)
        self.pdist = torch.ones(n, device=d)
        self.offer = torch.zeros(n, 3, device=d)

        # episode bookkeeping
        self.given = torch.zeros(n, device=d)
        self.picks = torch.zeros(n, device=d)
        self.slips = torch.zeros(n, device=d)
        self.drops = torch.zeros(n, device=d)
        self.at_offer = torch.zeros(n, dtype=torch.long, device=d)
        self.slip_armed = torch.zeros(n, dtype=torch.bool, device=d)
        self.slip_h = torch.zeros(n, device=d)
        self.held = torch.zeros(n, dtype=torch.bool, device=d)
        self.was_lifted = torch.zeros(n, dtype=torch.bool, device=d)
        self.slip_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.given_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.off_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.off_held_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.spawn_fh = torch.zeros(n, 4, device=d)
        self.up_s = torch.zeros(n, device=d)
        self.pick_tilt = torch.full((n,), -1.0, device=d)      # at the first pick: lean (rad) and grasp radius (m)
        self.pick_r = torch.full((n,), -1.0, device=d)
        self.drop_eps = torch.zeros(n, dtype=torch.bool, device=d)
        self.given_after_drop = torch.zeros(n, dtype=torch.bool, device=d)
        self.bad_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.body_hit_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.body_hit_held = torch.zeros(n, dtype=torch.bool, device=d)
        self.guard_prev = torch.full((n,), 9.0, device=d)
        self.guard_stops = torch.zeros(n, device=d)             # physics steps the body guard held the arm
        self.guard_on = torch.zeros(n, dtype=torch.bool, device=d)
        self.guard_hold = torch.zeros(n, 6, device=d)          # the joints the guard holds (latched when it starts)
        self.body_hit_info = torch.zeros(n, 7, device=d)       # at the last contact: tcp, rose free end xy, point, step
        self.body_min = torch.full((n,), 9.0, device=d)       # closest any arm point came to the body, per episode
        self.body_min_done = torch.full((n,), 9.0, device=d)  # the same for the episode that ended last
        self.body_pt = torch.zeros(n, dtype=torch.long, device=d)
        self.body_pt_min = torch.zeros(n, dtype=torch.long, device=d)
        self.body_pt_done = torch.zeros(n, dtype=torch.long, device=d)
        self.close_empty_now = torch.zeros(n, dtype=torch.bool, device=d)
        self.first_given_step = torch.full((n,), -1, dtype=torch.long, device=d)
        self.grip_votes = torch.zeros(n, dtype=torch.long, device=d)
        self.best_offer = torch.full((n,), 9.0, device=d)
        self.min_dist = torch.full((n,), 9.0, device=d)       # closest the fingers came to the grippable stalk
        self.ever_held = torch.zeros(n, dtype=torch.bool, device=d)
        self.best_rel = torch.zeros(n, 3, device=d)
        # diagnostics: steps upright within offer_tol, of them still, the longest still run, the rose speed there
        self.near_n = torch.zeros(n, device=d)
        self.near_still_n = torch.zeros(n, device=d)
        self.near_v = torch.zeros(n, device=d)
        self.near_w = torch.zeros(n, device=d)
        self.near_tv = torch.zeros(n, device=d)
        self.near_hw = torch.zeros(n, device=d)
        self.near_rw = torch.zeros(n, device=d)
        self.held_pos, self.held_neg = torch.zeros(n, device=d), torch.zeros(n, device=d)
        self.up_pos, self.up_neg = torch.zeros(n, device=d), torch.zeros(n, device=d)
        self.smooth = torch.zeros(n, 5, device=d)
        self.streak_max = torch.zeros(n, dtype=torch.long, device=d)
        self.reward_now = torch.zeros(n, device=d)
        self.phi_prev = torch.zeros(n, device=d)
        self.fresh = torch.ones(n, dtype=torch.bool, device=d)
        self.rethrow = torch.zeros(n, dtype=torch.bool, device=d)
        self.stage = cfg.stage
        self.success_rate = 0.0
        self.sums = {k: torch.zeros(n, device=d) for k in
                     ("progress", "stage", "given", "drop", "off_table", "close_empty", "action_rate", "joint_speed",
                      "joint_limit", "table", "body", "still", "hand_speed", "hand_turn", "streak")}
        self.steps_in = {k: torch.zeros(n, device=d) for k in ("held", "lifted", "upright", "at_offer")}

        # the camera model (student)
        self.read_free = torch.zeros(n, 3, device=d)
        self.read_head = torch.zeros(n, 3, device=d)
        self.read_age = torch.zeros(n, device=d)
        self.read_inhand = torch.zeros(n, device=d)
        self.pend_free = torch.zeros(n, 3, device=d)
        self.pend_head = torch.zeros(n, 3, device=d)
        self.pend_inhand = torch.zeros(n, device=d)
        self.pend_ok = torch.zeros(n, dtype=torch.bool, device=d)
        self.pend_due = torch.full((n,), -1, dtype=torch.long, device=d)
        self.pend_age = torch.zeros(n, device=d)
        self.cam_phase = torch.zeros(n, dtype=torch.long, device=d)
        self.cam_bias = torch.zeros(n, 3, device=d)
        self.cam_noise = torch.zeros(n, 1, device=d)

    # ---------- state ----------
    def _poses(self):
        pose = self.robot.data.body_pose_w.torch[:, self.grip_body]
        Rg = matrix_from_quat(pose[:, 3:7])
        g = pose[:, :3] - self.scene.env_origins
        return g + (Rg @ self.tcp_off), Rg, g

    def body_clearance(self, tcp):
        """Smallest distance (N,) from points along the arm (the upper arm from its middle, the forearm, the wrist, the
        hand and the finger tips) to the robot body boxes, minus the link radius; below 0 the arm touches the body."""
        p = self.robot.data.body_pos_w.torch[:, self.link_bodies] - self.scene.env_origins[:, None]
        p = torch.cat([p, tcp[:, None]], 1)                               # a2 a3 a4 a5 a6 gripper tcp
        f = torch.tensor([0.5, 0.75], device=self.device)
        upper = p[:, :1] + f[None, :, None] * (p[:, 1:2] - p[:, :1])     # the half of the upper arm away from the shoulder
        seg = [p[:, i:i + 1] + f[None, :, None] * (p[:, i + 1:i + 2] - p[:, i:i + 1]) for i in range(1, 6)]
        pts = torch.cat([upper, p[:, 1:]] + seg, 1)                       # (N, P, 3)
        q = pts[:, :, None] - torch.maximum(torch.minimum(pts[:, :, None], self.body_hi), self.body_lo)
        dist = torch.linalg.norm(q, dim=-1).amin(2)                      # (N, P)
        self.body_pt = dist.argmin(1)                                     # which point is closest (diagnostics)
        return dist.amin(1) - self.cfg.body_link_r

    def _rose(self):
        """Free end (N, 3), stalk axis towards the head (N, 3), head centre, linear speed, angular speed."""
        pose = self.rose.data.root_pose_w.torch
        p = pose[:, :3] - self.scene.env_origins
        Rr = matrix_from_quat(pose[:, 3:7])
        ax = Rr[:, :, 0]
        v = self.rose.data.root_lin_vel_w.torch
        w = self.rose.data.root_ang_vel_w.torch
        return p, ax, p + HEAD_C * ax, v, w

    def _grip_geometry(self, tcp, Rg, free, ax):
        """The stalk against the fingers: the closest point of the grippable stalk to the fingers' grasping strip, its
        distance and where along the stalk it is."""
        z = Rg[:, :, 2]
        tips = tcp + 0.003 * z
        top = tips - FINGER_LEN * z
        a = free + GRIP_S[0] * ax
        b = free + GRIP_S[1] * ax
        c_f, c_s, _, t = seg_seg(top, tips, a, b)
        s = GRIP_S[0] + t * (GRIP_S[1] - GRIP_S[0])
        return torch.linalg.norm(c_f - c_s, dim=-1), s, c_s

    def _held(self, tcp, Rg, free, ax):
        """Held: the jaws shut and stopped on something, with the grippable stalk between the finger strips."""
        dist, s, c_s = self._grip_geometry(tcp, Rg, free, ax)
        jaw = self.robot.data.joint_pos.torch[:, self.jaw_ids[0]]
        return self.close_cmd & (jaw > 0.0009) & (jaw < 0.0045) & (dist < 0.007), dist, s, c_s

    # ---------- acting ----------
    def _pre_physics_step(self, actions: torch.Tensor) -> None:
        c = self.cfg
        self.prev_actions[:] = self.actions
        self.actions = actions.clamp(-1.0, 1.0)
        # the hand's moves are low-passed (action_alpha 1 = off): a dithering policy cannot shake the rose
        a_ = c.action_alpha
        self.smooth = a_ * self.actions[:, :5] + (1.0 - a_) * self.smooth
        mv = self.smooth
        tcp, Rg, _ = self._poses()
        lo = torch.stack([torch.full_like(self.table_belief, self.lo[0]), torch.full_like(self.table_belief, self.lo[1]),
                          self.table_belief + self.lo[2]], -1)
        hi = torch.stack([torch.full_like(self.table_belief, self.hi[0]), torch.full_like(self.table_belief, self.hi[1]),
                          self.table_belief + self.hi[2]], -1)
        self.target = torch.max(torch.min(tcp + mv[:, :3] * c.step_m, hi), lo)
        if c.column_keep[1] > 0.0:
            near = self.target[:, 0] < c.column_keep[0]
            self.target[:, 1] = torch.where(near, self.target[:, 1].clamp_min(c.column_keep[1]), self.target[:, 1])
        # the hand's turn: while open, across the stalk as seen (code); while shut, the policy's
        seen_ax = self._seen_axis()
        stalk_yaw = torch.atan2(seen_ax[:, 1], seen_ax[:, 0])
        cand = torch.remainder(stalk_yaw + math.pi / 2, math.pi)          # 0 ... pi
        alt = cand - math.pi
        alt2 = cand + math.pi
        best = cand
        for o in (alt, alt2):
            best = torch.where((o - self.yaw).abs() < (best - self.yaw).abs(), o, best)
        if c.head_minus_x:
            # the gripper's x is (-sin yaw, cos yaw, 0): yaw = stalk yaw + 90 deg puts the head on its -x side
            side = torch.remainder(stalk_yaw + math.pi / 2 + 1.2, 2 * math.pi) - 1.2     # in -1.2 ... 5.08
            best = torch.where(side <= c.open_yaw_max, side, best)
        best = best.clamp(-1.2, c.open_yaw_max)
        self.yaw = torch.where(self.close_cmd, self.yaw + mv[:, 3] * c.step_yaw, best)
        self.yaw = self.yaw.clamp(-2.5, 5.6)
        self.tilt = (self.tilt + mv[:, 4] * c.step_tilt).clamp(-c.tilt_max, c.tilt_max)
        self.R_des = self._r_des(self.yaw, self.tilt)
        if c.reach_lean[0] > 0.0:
            self.R_des = torch.where(self.close_cmd[:, None, None], self.R_des,
                                     self._lean_out(self.target[:, :2]) @ self.R_des)
        # the gripper: a stroke starts only when the last has ended, after the command's delay
        idle = (self.jaw_cmd - self.jaw_goal).abs() < 1e-6
        db = c.gripper_deadband
        want = torch.where(self.actions[:, 5] > db, torch.ones_like(self.close_cmd),
                           torch.where(self.actions[:, 5] < -db, torch.zeros_like(self.close_cmd), self.close_cmd))
        # a change of the gripper needs the same wish on grip_confirm steps in a row (one noisy action does not drop
        # the rose); the robot's runner does the same
        self.grip_votes = torch.where(want != self.close_cmd, self.grip_votes + 1, torch.zeros_like(self.grip_votes))
        want_close = torch.where(self.grip_votes >= c.grip_confirm, want, self.close_cmd)
        want_close &= self.lockout <= 0
        self.lockout -= 1
        start = idle & ~self.pending & (want_close != self.close_cmd)
        self.close_empty_now = start & want_close
        self.pending_close = torch.where(start, want_close, self.pending_close)
        self.pending_left = torch.where(start, self.cmd_delay, self.pending_left)
        self.pending |= start
        self.close_cmd = torch.where(start, want_close, self.close_cmd)

    def _seen_axis(self):
        if self.cfg.student_obs:
            v = self.read_head - self.read_free
        else:
            _, ax, _, _, _ = self._rose()
            v = ax
        return v / torch.linalg.norm(v, dim=-1, keepdim=True).clamp_min(1e-6)

    def _lean_out(self, xy):
        """The outward lean for far grasp points (cfg reach_lean; runner.reach_lean_deg and lean_out are the same)."""
        deg, r0, rs, slope = self.cfg.reach_lean
        r = torch.linalg.norm(xy, dim=-1).clamp_min(1e-6)
        lean = torch.deg2rad(((r - (r0 - rs * xy[:, 1] / r)) * slope).clamp(0.0, deg))
        a = torch.stack([-xy[:, 1] / r, xy[:, 0] / r, torch.zeros_like(r)], -1)
        K = torch.zeros(xy.shape[0], 3, 3, device=self.device)
        K[:, 0, 1], K[:, 0, 2], K[:, 1, 2] = -a[:, 2], a[:, 1], -a[:, 0]
        K = K - K.transpose(1, 2)
        s, c = torch.sin(-lean)[:, None, None], torch.cos(-lean)[:, None, None]
        return torch.eye(3, device=self.device) + s * K + (1 - c) * (K @ K)

    def _r_des(self, yaw, tilt):
        n = yaw.shape[0]
        y = torch.stack([torch.cos(yaw), torch.sin(yaw), torch.zeros_like(yaw)], -1)
        z = torch.tensor([0.0, 0.0, -1.0], device=self.device).expand(n, 3)
        x = torch.cross(y, z, dim=-1)
        Rd = torch.stack([x, y, z], -1)
        K = torch.zeros(n, 3, 3, device=self.device)
        K[:, 0, 1], K[:, 0, 2], K[:, 1, 2] = -y[:, 2], y[:, 1], -y[:, 0]
        K = K - K.transpose(1, 2)
        s, c = torch.sin(tilt)[:, None, None], torch.cos(tilt)[:, None, None]
        Rt = torch.eye(3, device=self.device) + s * K + (1 - c) * (K @ K)
        return Rt @ Rd

    def _ik(self):
        tcp, Rg, _ = self._poses()
        J = self.robot.data.body_link_jacobian_w.torch[:, self.jac_idx][:, :, self.jac_cols]
        r = Rg @ self.tcp_off
        skew = torch.zeros(self.num_envs, 3, 3, device=self.device)
        skew[:, 0, 1], skew[:, 0, 2], skew[:, 1, 2] = -r[:, 2], r[:, 1], -r[:, 0]
        skew = skew - skew.transpose(1, 2)
        Jp = J[:, :3] - skew @ J[:, 3:]
        w = self.cfg.tilt_weight
        e_p = self.target - tcp
        e_full = 0.5 * sum(torch.cross(Rg[:, :, k], self.R_des[:, :, k], dim=-1) for k in range(3))
        # with the gripper shut only the stalk's direction matters (the gripper's x, along a gripped stalk): a
        # pointing error, free about the stalk, so the arm can reach "head up" from more places
        e_point = torch.cross(Rg[:, :, 0], self.R_des[:, :, 0], dim=-1)
        e_r = torch.where(self.close_cmd[:, None], e_point, e_full)
        Jw = torch.cat([Jp, w * J[:, 3:]], 1)
        e = torch.cat([e_p, w * e_r], 1)
        A = Jw @ Jw.transpose(1, 2) + (self.cfg.ik_damping ** 2) * torch.eye(6, device=self.device)
        dq = (Jw.transpose(1, 2) @ torch.linalg.solve(A, e[..., None]))[..., 0]
        dq = dq.clamp(-0.025, 0.025)          # x ik_gain x 400 Hz: at most 1 rad/s (the arm's cap is 60 deg/s)
        q = self.robot.data.joint_pos.torch[:, self.arm_ids]
        goal = torch.max(torch.min(self.arm_goal + self.cfg.ik_gain * dq, q + 0.1), q - 0.1)
        self.arm_goal = torch.max(torch.min(goal, 0.97 * self.qlim), -0.97 * self.qlim)
        if self.cfg.body_guard > 0.0:
            # as the robot's body guard (manipulation/flower.py _body_guard refuses moves into its 50 mm margin): the
            # arm stops where it stands while it comes nearer the body inside body_guard; moving away stays free
            clear = self.body_clearance(tcp)
            stop = (clear < self.cfg.body_guard) & (clear < self.guard_prev)
            # held at the joints where the stop began: a goal that follows q each step has no spring, so gravity let
            # the stopped arm sag into the column (S9/SP1 far-zone contacts, tcp low in front of it)
            self.arm_goal, self.guard_hold, self.guard_on = guard_goal(stop, self.guard_on, self.guard_hold, q,
                                                                       self.arm_goal)
            self.guard_prev = clear
            self.guard_stops += stop.float()

    def _apply_action(self) -> None:
        self._ik()
        # the delayed gripper command reaches the Zimmer
        self.pending_left -= self.pending.long()
        go = self.pending & (self.pending_left <= 0)
        self.jaw_goal = torch.where(go, torch.where(self.pending_close, torch.full_like(self.jaw_goal, JAW_SQUEEZE),
                                                    torch.full_like(self.jaw_goal, JAW_OPEN)), self.jaw_goal)
        self.pending &= ~go
        step = self.jaw_speed * self.physics_dt
        self.jaw_cmd = self.jaw_cmd + (self.jaw_goal - self.jaw_cmd).clamp(-step, step)
        self.robot.set_joint_position_target_index(target=self.arm_goal, joint_ids=self.arm_ids)
        self.robot.set_joint_position_target_index(target=self.jaw_cmd[:, None].repeat(1, 2), joint_ids=self.jaw_ids)

    # ---------- the camera, for the student ----------
    def _camera(self, free, head, held, tcp):
        c, n, d = self.cfg, self.num_envs, self.device
        self.read_age += self.step_dt
        self.pend_due = torch.where(self.pend_due >= 0, self.pend_due - 1, self.pend_due)
        due = (self.pend_due == 0) & self.pend_ok
        self.read_free = torch.where(due[:, None], self.pend_free, self.read_free)
        self.read_head = torch.where(due[:, None], self.pend_head, self.read_head)
        self.read_inhand = torch.where(due, self.pend_inhand, self.read_inhand)
        self.read_age = torch.where(due, self.pend_age, self.read_age)
        self.pend_due = torch.where(self.pend_due == 0, torch.full_like(self.pend_due, -1), self.pend_due)
        frame = (self.episode_length_buf + self.cam_phase) % c.cam_period_steps == 0
        mf, mh = self._measure(free, head)
        near = torch.linalg.norm(tcp - 0.5 * (free + head), dim=-1) < 0.30
        lost = torch.rand(n, device=d) < torch.where(near & ~held, torch.full((n,), c.cam_dropout, device=d),
                                                    torch.where(held, torch.full((n,), c.cam_hidden_dropout, device=d),
                                                                torch.full((n,), c.cam_dropout, device=d)))
        flip = torch.rand(n, device=d) < c.in_hand_error
        inhand = torch.where(flip, ~held, held).float()
        lo, hi = c.cam_delay_steps
        delay = torch.randint(lo, hi + 1, (n,), device=d)
        self.pend_free = torch.where(frame[:, None], mf, self.pend_free)
        self.pend_head = torch.where(frame[:, None], mh, self.pend_head)
        self.pend_inhand = torch.where(frame, inhand, self.pend_inhand)
        self.pend_ok = torch.where(frame, ~lost, self.pend_ok)
        self.pend_due = torch.where(frame, delay, self.pend_due)
        self.pend_age = torch.where(frame, delay.float() * self.step_dt, self.pend_age)
        if c.held_track[0] > 0.0:
            # the wrist-camera tracker (ablation): fresh, undelayed ends of a held rose, no episode bias
            use = held & (torch.rand(n, device=d) < c.held_track[0])
            nz = c.held_track[1]
            self.read_free = held_track_reading(self.read_free, free + nz * torch.randn(n, 3, device=d), use)
            self.read_head = held_track_reading(self.read_head, head + nz * torch.randn(n, 3, device=d), use)
            self.read_age = torch.where(use, torch.zeros_like(self.read_age), self.read_age)
            self.read_inhand = torch.where(use, torch.ones_like(self.read_inhand), self.read_inhand)

    def _measure(self, free, head):
        """The vision estimate: the stalk's ends with this episode's bias, noise, and a direction error of up to
        cam_angle_deg about the vertical through the stalk's middle."""
        n, d, c = self.num_envs, self.device, self.cfg
        mid = 0.5 * (free + head)
        a = (torch.rand(n, device=d) * 2 - 1) * math.radians(c.cam_angle_deg)
        ca, sa = torch.cos(a)[:, None], torch.sin(a)[:, None]

        def turn(p):
            r = p - mid
            return mid + torch.stack([ca[:, 0] * r[:, 0] - sa[:, 0] * r[:, 1], sa[:, 0] * r[:, 0] + ca[:, 0] * r[:, 1],
                                      r[:, 2]], -1)
        noise = self.cam_noise * torch.randn(n, 3, device=d)
        return turn(free) + self.cam_bias + noise, turn(head) + self.cam_bias + self.cam_noise * torch.randn(n, 3, device=d)

    def _camera_reset(self, env_ids, free, head):
        c, m, d = self.cfg, len(env_ids), self.device
        self.cam_bias[env_ids] = (torch.rand(m, 3, device=d) * 2 - 1) * c.cam_bias_m
        lo, hi = c.cam_noise_m
        self.cam_noise[env_ids] = lo + (hi - lo) * torch.rand(m, 1, device=d)
        self.read_free[env_ids] = free + self.cam_bias[env_ids]
        self.read_head[env_ids] = head + self.cam_bias[env_ids]
        self.read_age[env_ids] = 0.0
        self.read_inhand[env_ids] = 0.0
        self.pend_due[env_ids] = -1
        self.cam_phase[env_ids] = torch.randint(0, c.cam_period_steps, (m,), device=d)

    # ---------- observations ----------
    def _common(self, tcp, Rg):
        q = self.robot.data.joint_pos.torch[:, self.arm_ids]
        qd = self.robot.data.joint_vel.torch[:, self.arm_ids]
        ref = self.ref.clone().expand(self.num_envs, 3).clone()
        ref[:, 2] = self.table_belief
        return [q - self.start_q, 0.1 * qd, tcp - ref, Rg[:, :, 2], Rg[:, :, 1],
                torch.sin(self.yaw)[:, None], torch.cos(self.yaw)[:, None], self.tilt[:, None],
                self.close_cmd.float()[:, None]]

    def _person(self, tcp):
        return [self.offer - tcp, torch.sin(self.bearing)[:, None], torch.cos(self.bearing)[:, None],
                self.pdist[:, None] - 0.85]

    def _get_observations(self) -> dict:
        tcp, Rg, _ = self._poses()
        free, ax, head, v, _ = self._rose()
        held, _, _, c_s = self._held(tcp, Rg, free, ax)
        nz = self.cfg.obs_noise_m
        jaw = self.robot.data.joint_pos.torch[:, self.jaw_ids[0]]
        obs = torch.cat(self._common(tcp, Rg) + [
            (jaw / JAW_OPEN)[:, None],
            free - tcp + nz * torch.randn_like(free), head - tcp + nz * torch.randn_like(head),
            c_s - tcp, v, ax,
            held.float()[:, None], (self.lockout > 0).float()[:, None],
        ] + self._person(tcp) + [self.actions, (self.mass_k - 1.0)[:, None]], -1)
        out = {"policy": torch.nan_to_num(obs).clamp(-10.0, 10.0)}
        if self.cfg.student_obs:
            self._camera(free, head, held, tcp)
            sobs = torch.cat(self._common(tcp, Rg) + [
                self.read_free - tcp, self.read_head - tcp,
                self.read_age.clamp(0.0, 2.0)[:, None], (self.read_age < 0.5).float()[:, None],
                self.read_inhand[:, None],
            ] + self._person(tcp) + [self.actions], -1)
            out["student"] = torch.nan_to_num(sobs).clamp(-10.0, 10.0)
        return out

    # ---------- reward and end ----------
    def _evaluate(self):
        c = self.cfg
        tcp, Rg, _ = self._poses()
        free, ax, head, v, w = self._rose()
        held, dist, s, c_s = self._held(tcp, Rg, free, ax)
        table = self.table_true
        low = torch.minimum(free[:, 2], head[:, 2] - R.HEAD_R)
        lift = ((c_s[:, 2] - table - 0.012) / 0.08).clamp(0.0, 1.0) * held.float()
        lifted = held & (lift > 0.25)
        up = ax[:, 2].clamp(0.0, 1.0)
        upright = held & (ax[:, 2] > math.cos(math.radians(c.upright_deg)))
        d_offer = torch.linalg.norm(tcp - self.offer, dim=-1)
        # the head's speed (what the person takes): the free end's plus the turn about it
        speed = (v + torch.cross(w, head - free, dim=-1)).norm(dim=-1)
        still = speed < c.still_speed
        at = upright & (d_offer < c.offer_tol) & still
        self.at_offer = torch.where(at, self.at_offer + 1, torch.zeros_like(self.at_offer))
        at_point = upright & (d_offer < c.offer_tol)
        self.near_n += at_point.float()
        self.near_still_n += at.float()
        self.near_v += at_point.float() * speed
        self.near_w += at_point.float() * w.norm(dim=-1)
        hand_v = self.robot.data.body_lin_vel_w.torch[:, self.grip_body].norm(dim=-1)
        hand_w = self.robot.data.body_ang_vel_w.torch[:, self.grip_body]
        self.near_tv += at_point.float() * hand_v
        self.near_hw += at_point.float() * hand_w.norm(dim=-1)
        self.near_rw += at_point.float() * (w - hand_w).norm(dim=-1)      # the rose turning in the fingers
        gxa = (Rg[:, :, 0] * ax).sum(-1)                                     # the head along the gripper's +x or -x
        self.held_pos += (held & (gxa > 0)).float()
        self.held_neg += (held & (gxa <= 0)).float()
        self.up_pos += (upright & (gxa > 0)).float()
        self.up_neg += (upright & (gxa <= 0)).float()
        self.streak_max = torch.maximum(self.streak_max, self.at_offer)
        # how near the hand came to the hand-over point with the head up (a diagnostic, metres)
        closer = upright & (d_offer < self.best_offer)
        self.best_rel = torch.where(closer[:, None], tcp - self.offer, self.best_rel)
        self.best_offer = torch.where(upright, torch.minimum(self.best_offer, d_offer), self.best_offer)
        given = self.at_offer >= c.offer_hold_steps
        # a slip, staged: knocked out of the fingers while lifting (only once per pick)
        slip = self.slip_armed & lifted & (c_s[:, 2] - table > self.slip_h) & ~upright
        # the rose left the fingers on its own after being lifted
        dropped = self.was_lifted & ~held & ~self.slip_now & ~self.given_now
        off = (low < table - 0.04) | (free[:, 0] - TABLE_C[0]).abs().gt(TABLE_HALF[0] + 0.3) | \
            (free[:, 1] - TABLE_C[1]).abs().gt(TABLE_HALF[1] + 0.3)
        if c.off_needs_free:
            off = off & ~held
        newpick = held & ~self.held
        first = newpick & (self.pick_tilt < 0)
        lean = torch.acos((-Rg[:, 2, 2]).clamp(-1.0, 1.0))                  # gripper z from straight down
        self.pick_tilt = torch.where(first, lean, self.pick_tilt)
        self.pick_r = torch.where(first, torch.linalg.norm(c_s[:, :2], dim=-1), self.pick_r)
        self.drop_eps |= dropped
        self.given_after_drop |= self.drop_eps & given
        self.picks += (held & ~self.held).float()
        self.held = held
        self.was_lifted = torch.where(held, self.was_lifted | lifted, torch.zeros_like(self.was_lifted))

        # progress potential: reach the grippable stalk, hold, lift, turn head-up, bring it to the person
        reach_phi = 0.5 * (1 - torch.tanh(dist / 0.08))
        self.min_dist = torch.minimum(self.min_dist, dist)
        self.ever_held |= held
        self.up_s = torch.where(held & (ax[:, 2] > 0.9), s, self.up_s)     # where along the stalk a head-up rose is held
        # towards the person: a broad pull (felt 0.3 m away, the head-up rose was left ~0.3 m off: T10) and a sharp one
        near = 2.0 * (1 - torch.tanh(d_offer / c.offer_scale_m)) + 2.0 * (1 - torch.tanh(d_offer / 0.08))
        hold_phi = 1.0 + lift + lift * up + lift * up * near + at.float()
        phi = torch.where(held, hold_phi, reach_phi)
        shaping = torch.where(self.fresh, torch.zeros_like(phi), c.gamma * phi - self.phi_prev)
        self.phi_prev = phi
        self.fresh[:] = False
        # finger tips under the table top (the fingers pressing on it): both tips
        z = Rg[:, :, 2]
        xg = Rg[:, :, 0]
        tips = tcp + 0.003 * z
        tip_low = torch.minimum((tips + R.FINGER_HALF_X * xg)[:, 2], (tips - R.FINGER_HALF_X * xg)[:, 2])
        q = self.robot.data.joint_pos.torch[:, self.arm_ids]
        near_lim = ((q.abs() - (self.qlim - math.radians(10))).clamp_min(0.0)).sum(-1)
        clear = self.body_clearance(tcp)
        hit = clear < self.cfg.body_end_clear
        self.body_pt_min = torch.where(clear < self.body_min, self.body_pt, self.body_pt_min)
        self.body_min = torch.minimum(self.body_min, clear)
        self.body_hit_now = hit
        self.body_hit_held = hit & held                       # diagnostics: the contact came with the rose in hand
        info = torch.cat([tcp, free[:, :2], self.body_pt[:, None].float(), self.episode_length_buf[:, None].float()], -1)
        self.body_hit_info = torch.where(hit[:, None], info, self.body_hit_info)   # diagnostics: where and when
        terms = {
            "progress": c.rew_progress * shaping,
            "stage": c.rew_stage * (held.float() + lifted.float() + upright.float() + at.float()),
            "given": c.rew_given * given.float(),
            "drop": c.rew_drop * dropped.float(),
            "off_table": c.rew_off_table * off.float(),
            "close_empty": c.rew_close_empty * (self.close_empty_now & (dist > 0.01)).float(),
            "action_rate": c.rew_action_rate * (self.actions - self.prev_actions).square().sum(-1),
            "joint_speed": c.rew_joint_speed * self.robot.data.joint_vel.torch[:, self.arm_ids].square().sum(-1),
            "joint_limit": c.rew_joint_limit * near_lim,
            "table": c.rew_table * (table - tip_low).clamp_min(0.0),
            "body": c.rew_body * (c.body_clear - clear).clamp_min(0.0) + c.rew_body_hit * hit.float(),
            # keep the rose calm at the hand-over point: T14b/T15 reached it but the hand dithered at 0.16 m/s and
            # the head swung at 0.37 m/s, never 1 s still
            "still": c.rew_still * at_point.float() * (1.0 - torch.tanh(speed / c.still_scale)),
            # the hand itself: hold it, do not dither (per m/s, within 0.10 m of the point with the head up)
            "hand_speed": c.rew_hand_speed * (upright & (d_offer < 0.10)).float() * hand_v,
            # and its turn (T17: hand 0.06 m/s but turning 0.68 rad/s at the point, the head swinging 0.24 m/s)
            "hand_turn": c.rew_hand_turn * (upright & (d_offer < 0.10)).float() * hand_w.norm(dim=-1),
            "streak": c.rew_streak * streak_reward(at, self.at_offer, c.offer_hold_steps),
        }
        for k, val in (("held", held), ("lifted", lifted), ("upright", upright), ("at_offer", at)):
            self.steps_in[k] += val.float()
        total = torch.zeros(self.num_envs, device=self.device)
        for k, t in terms.items():
            self.sums[k] += t
            total += t
        q_all = self.robot.data.joint_pos.torch
        self.bad_now = ~(torch.isfinite(total) & torch.isfinite(free).all(-1) & torch.isfinite(q_all).all(-1)
                         & torch.isfinite(tcp).all(-1))
        self.reward_now = torch.where(self.bad_now, torch.zeros_like(total), total)
        self.given_now = given & ~self.bad_now
        self.slip_now = slip & ~self.bad_now
        self.off_now = off & ~self.bad_now
        self.off_held_now = self.off_now & held                 # the rose went below the table while in the fingers
        self.drops += dropped.float()
        self.given += self.given_now.float()
        self.first_given_step = torch.where(self.given_now & (self.first_given_step < 0), self.episode_length_buf,
                                            self.first_given_step)

    def _get_dones(self) -> tuple[torch.Tensor, torch.Tensor]:
        self._evaluate()
        time_out = self.episode_length_buf >= self.max_episode_length - 1
        # stage 1 ends at the first hand-over (learn that first); later stages go on (rethrow and pick again)
        first_only = self.given_now if self.stage == 1 else torch.zeros_like(self.given_now)
        done = self.off_now | self.bad_now | first_only
        if self.cfg.body_hit_ends:
            done = done | (self.body_hit_now & ~self.bad_now)
        # a hand-over or a slip within an episode that goes on: handled here, before the next step
        self._mid_episode_events(~done)
        return done, time_out

    def _mid_episode_events(self, alive):
        """Hand-over: the person takes the rose; it is thrown back on the table at once (the next pick). Slip: the
        gripper is forced open and the rose kicked sideways."""
        c, d = self.cfg, self.device
        ids = (self.given_now & alive).nonzero().flatten()
        if len(ids):
            self._open_now(ids, lockout=3)
            self._spawn_rose(ids, c.rethrow_h)
            self.at_offer[ids] = 0
            self.fresh[ids] = True
            self.slip_armed[ids] = (torch.rand(len(ids), device=d) < c.slip_prob) & (self.stage >= 2)
            # sometimes the person moves too
            move = ids[torch.rand(len(ids), device=d) < 0.5]
            if len(move):
                self._person_reset(move)
        ids = (self.slip_now & alive).nonzero().flatten()
        if len(ids):
            self._open_now(ids, lockout=5)
            vel = torch.zeros(len(ids), 6, device=d)
            vel[:, :2] = (torch.rand(len(ids), 2, device=d) * 2 - 1) * c.slip_kick
            vel[:, 3:] = (torch.rand(len(ids), 3, device=d) * 2 - 1) * 2.0
            self.rose.write_root_velocity_to_sim_index(root_velocity=vel + self._rose_vel(ids), env_ids=ids)
            self.slip_armed[ids] = False
            self.slips[ids] += 1
            self.fresh[ids] = True

    def _rose_vel(self, ids):
        return torch.cat([self.rose.data.root_lin_vel_w.torch[ids], self.rose.data.root_ang_vel_w.torch[ids]], -1)

    def _open_now(self, ids, lockout):
        self.close_cmd[ids] = False
        self.grip_votes[ids] = 0
        self.pending[ids] = False
        self.jaw_goal[ids] = JAW_OPEN
        self.jaw_cmd[ids] = JAW_OPEN
        self.lockout[ids] = lockout
        self.held[ids] = False
        self.was_lifted[ids] = False

    def _get_rewards(self) -> torch.Tensor:
        return self.reward_now

    # ---------- reset ----------
    def _person_reset(self, ids):
        c, m, d = self.cfg, len(ids), self.device
        lo, hi = c.person_bearing_deg
        self.bearing[ids] = torch.deg2rad(lo + (hi - lo) * torch.rand(m, device=d))
        lo, hi = c.person_dist_m
        self.pdist[ids] = lo + (hi - lo) * torch.rand(m, device=d)
        k = (self.pdist[ids] - lo) / (hi - lo)
        r = c.offer_reach[0] + k * (c.offer_reach[1] - c.offer_reach[0])
        # towards the person as far as the arm reaches with the rose upright (left of -45 deg it does not)
        b = self.bearing[ids].clamp(math.radians(c.offer_bearing_deg[0]), math.radians(c.offer_bearing_deg[1]))
        self.offer[ids, 0] = c.offer_centre[0] + r * torch.sin(b)
        self.offer[ids, 1] = c.offer_centre[1] + r * torch.cos(b)
        self.offer[ids, 2] = self.table_true[ids] + c.offer_dz

    def _spawn_rose(self, ids, drop_h, at_hand=None):
        """The rose dropped onto the table: a grippable point at a random place (some out of reach), any direction,
        any roll; it falls from drop_h and lies as it lands."""
        c, m, d = self.cfg, len(ids), self.device
        if self.stage == 1:
            lo, hi = (0.15, 0.24), (0.42, 0.40)
        else:
            lo, hi = c.spawn_lo, c.spawn_hi
        g = torch.stack([lo[0] + (hi[0] - lo[0]) * torch.rand(m, device=d),
                         lo[1] + (hi[1] - lo[1]) * torch.rand(m, device=d)], -1)
        if self.stage > 1 and c.far_frac > 0.0:
            # the far band: the grip point lands this far from the arm base (the rose turned or slid onto the table below)
            r = c.far_r[0] + (c.far_r[1] - c.far_r[0]) * torch.rand(m, device=d)
            b = c.far_bearing[0] + (c.far_bearing[1] - c.far_bearing[0]) * torch.rand(m, device=d)
            fb = torch.stack([r * torch.cos(b), (r * torch.sin(b)).clamp_min(TABLE_C[1] - TABLE_HALF[1] + 0.02)], -1)
            g = torch.where((torch.rand(m, device=d) < c.far_frac)[:, None], fb, g)
        if at_hand is not None and bool(at_hand.any()):
            # curriculum: the grippable point right under the hand at the start pose (+- 3 cm): descend and shut
            near = TCP0[:2].to(d) + (torch.rand(m, 2, device=d) * 2 - 1) * 0.03
            g = torch.where(at_hand[:, None], near, g)
        th = torch.rand(m, device=d) * 2 * math.pi
        s = 0.05 + 0.22 * torch.rand(m, device=d)
        for _ in range(2):          # keep the whole rose on the table: turn it round if it sticks out
            u = torch.stack([torch.cos(th), torch.sin(th)], -1)
            free = g - s[:, None] * u
            head = free + R.ROSE_LEN * u
            tc = torch.tensor(TABLE_C, device=d)
            th_ = torch.tensor(TABLE_HALF[:2], device=d) - c.spawn_margin
            out = (((free - tc).abs() > th_) | ((head - tc).abs() > th_)).any(-1)
            th = torch.where(out, th + math.pi, th)
        u = torch.stack([torch.cos(th), torch.sin(th)], -1)
        free = g - s[:, None] * u
        tc = torch.tensor(TABLE_C, device=d)
        th_ = torch.tensor(TABLE_HALF[:2], device=d) - c.spawn_margin
        # still sticking out (both ways out near an edge): slide the whole rose onto the table (it fits any way round)
        head = free + R.ROSE_LEN * u
        lo_p, hi_p = torch.minimum(free, head), torch.maximum(free, head)
        free = free + (tc - th_ - lo_p).clamp_min(0.0) - (hi_p - tc - th_).clamp_min(0.0)
        h = drop_h[0] + (drop_h[1] - drop_h[0]) * torch.rand(m, device=d)
        pitch = -math.asin((R.HEAD_R - R.STALK_R) / HEAD_C) * torch.ones(m, device=d)   # the head on the table
        roll = (torch.rand(m, device=d) * 2 - 1) * math.pi
        quat = quat_from_euler_xyz(roll, pitch, th)
        pos = torch.cat([free, (self.table_true[ids] + R.STALK_R + 0.002 + h)[:, None]], -1)
        # the head's sphere must clear the table: the stalk rises towards it
        pose = torch.cat([pos + self.scene.env_origins[ids], quat], -1)
        self.spawn_fh[ids] = torch.cat([free, free + R.ROSE_LEN * u], -1)      # where it was dropped (diagnostics)
        self.rose.write_root_pose_to_sim_index(root_pose=pose, env_ids=ids)
        self.rose.write_root_velocity_to_sim_index(root_velocity=torch.zeros(m, 6, device=d), env_ids=ids)
        if self.cfg.student_obs:
            ax = torch.cat([u * math.cos(pitch[0]), torch.full((m, 1), -math.sin(pitch[0]), device=d)], -1)
            self._camera_reset(ids, pos, pos + HEAD_C * ax)

    def _reset_idx(self, env_ids: Sequence[int] | None):
        if env_ids is None:
            env_ids = self.robot._ALL_INDICES
        env_ids = torch.as_tensor(env_ids, device=self.device)
        c = self.cfg
        if self.common_step_counter > 0 and len(env_ids):
            ok = (self.given[env_ids] > 0).float()
            self.success_rate = 0.97 * self.success_rate + 0.03 * float(ok.mean())
            log = self.extras.setdefault("log", {})
            log["Metrics/success_rate"] = self.success_rate
            log["Metrics/given_per_episode"] = float(self.given[env_ids].mean())
            log["Metrics/picks_per_episode"] = float(self.picks[env_ids].mean())
            log["Metrics/slips_per_episode"] = float(self.slips[env_ids].mean())
            log["Metrics/drops_per_episode"] = float(self.drops[env_ids].mean())
            log["Metrics/off_table"] = float(self.off_now[env_ids].float().mean())
            log["Metrics/physics_restarts"] = float(self.bad_now[env_ids].float().sum())
            log["Metrics/body_hit"] = float(self.body_hit_now[env_ids].float().mean())
            log["Metrics/guard_stops"] = float(self.guard_stops[env_ids].mean())
            self.guard_stops[env_ids] = 0.0
            log["Metrics/body_clear_min"] = float(self.body_min[env_ids].mean())
            log["Curriculum/stage"] = float(self.stage)
            log["Metrics/closest_upright_to_offer_m"] = float(self.best_offer[env_ids].clamp(max=1.0).mean())
            for k, s in self.sums.items():
                log[f"Episode_Reward/{k}"] = float(s[env_ids].mean())
            for k, s in self.steps_in.items():
                log[f"Episode_Steps/{k}"] = float(s[env_ids].mean())
            if self.success_rate > c.stage_up and self.stage < 2:
                self.stage += 1
                self.success_rate = 0.0
        for s in list(self.sums.values()) + list(self.steps_in.values()):
            s[env_ids] = 0.0
        for t in (self.given, self.picks, self.slips, self.drops):
            t[env_ids] = 0.0
        self.first_given_step[env_ids] = -1
        self.best_offer[env_ids] = 9.0
        self.min_dist[env_ids] = 9.0
        self.ever_held[env_ids] = False
        self.up_s[env_ids] = 0.0
        self.body_min_done[env_ids] = self.body_min[env_ids]
        self.body_pt_done[env_ids] = self.body_pt_min[env_ids]
        self.body_min[env_ids] = 9.0
        self.guard_prev[env_ids] = 9.0
        self.guard_on[env_ids] = False
        self.pick_tilt[env_ids] = -1.0
        self.pick_r[env_ids] = -1.0
        self.drop_eps[env_ids] = False
        self.given_after_drop[env_ids] = False
        for t in (self.near_n, self.near_still_n, self.near_v, self.near_w, self.near_tv, self.near_hw, self.near_rw,
                  self.held_pos, self.held_neg, self.up_pos, self.up_neg):
            t[env_ids] = 0.0
        self.streak_max[env_ids] = 0
        self.fresh[env_ids] = True
        super()._reset_idx(env_ids)
        m, d = len(env_ids), self.device

        q = self.robot.data.default_joint_pos.torch[env_ids].clone()
        q[:, self.arm_ids] = self.start_q + (torch.rand(m, 6, device=d) - 0.5) * 0.06
        q[:, self.jaw_ids] = JAW_OPEN
        self.robot.write_joint_position_to_sim_index(position=q, env_ids=env_ids)
        self.robot.write_joint_velocity_to_sim_index(velocity=torch.zeros_like(q), env_ids=env_ids)
        self.robot.set_joint_position_target_index(target=q[:, self.arm_ids], joint_ids=self.arm_ids, env_ids=env_ids)
        self.arm_goal[env_ids] = q[:, self.arm_ids]
        self.yaw[env_ids] = math.radians(START_YAW_DEG)
        self.tilt[env_ids] = 0.0
        self._open_now(env_ids, lockout=0)
        self.actions[env_ids] = 0.0
        self.prev_actions[env_ids] = 0.0
        self.smooth[env_ids] = 0.0
        self.at_offer[env_ids] = 0
        lo, hi = c.stroke_s
        self.jaw_speed[env_ids] = JAW_OPEN / (lo + (hi - lo) * torch.rand(m, device=d))
        lo, hi = c.cmd_delay_steps
        self.cmd_delay[env_ids] = torch.randint(lo, hi + 1, (m,), device=d)
        # the table's height (a kinematic box when cfg.table_dz_m > 0), and the height the arm believes (taught)
        if self.table_obj is not None and c.table_dz_m > 0:
            self.table_true[env_ids] = TABLE_Z + (torch.rand(m, device=d) * 2 - 1) * c.table_dz_m
            tp = torch.zeros(m, 7, device=d)
            tp[:, 0], tp[:, 1] = TABLE_C[0], TABLE_C[1]
            tp[:, 2] = self.table_true[env_ids] - TABLE_HALF[2]
            tp[:, 6] = 1.0
            tp[:, :3] += self.scene.env_origins[env_ids]
            self.table_obj.write_root_pose_to_sim_index(root_pose=tp, env_ids=env_ids)
            self.table_obj.write_root_velocity_to_sim_index(root_velocity=torch.zeros(m, 6, device=d), env_ids=env_ids)
        self.table_belief[env_ids] = self.table_true[env_ids] + (torch.rand(m, device=d) * 2 - 1) * c.table_belief_noise_m
        self.slip_armed[env_ids] = (torch.rand(m, device=d) < c.slip_prob) & (self.stage >= 2)
        lo, hi = c.slip_h
        self.slip_h[env_ids] = lo + (hi - lo) * torch.rand(m, device=d)
        # the rose's mass (inertia scaled with it)
        lo, hi = c.mass_range
        k = lo + (hi - lo) * torch.rand(m, device=d)
        self.mass_k[env_ids] = k
        self.rose.set_masses_index(masses=self.mass0[env_ids] * k[:, None], env_ids=env_ids)
        self.rose.set_inertias_index(inertias=self.inertia0[env_ids] * k[:, None, None], env_ids=env_ids)
        self._person_reset(env_ids)
        self._spawn_rose(env_ids, c.drop_h, at_hand=torch.rand(m, device=d) < c.pregrasp_start)
        # some episodes start with the rose pinched at the start pose (exact start joints, the jaws shut on the stalk)
        inh = env_ids[torch.rand(m, device=d) < c.inhand_start]
        if len(inh):
            k = len(inh)
            q = self.robot.data.default_joint_pos.torch[inh].clone()
            q[:, self.arm_ids] = self.start_q
            q[:, self.jaw_ids] = R.STALK_R_SIM - 0.0004
            self.robot.write_joint_position_to_sim_index(position=q, env_ids=inh)
            self.robot.write_joint_velocity_to_sim_index(velocity=torch.zeros_like(q), env_ids=inh)
            self.robot.set_joint_position_target_index(target=q[:, self.arm_ids], joint_ids=self.arm_ids, env_ids=inh)
            self.arm_goal[inh] = q[:, self.arm_ids]
            self.close_cmd[inh] = True
            self.jaw_goal[inh] = JAW_SQUEEZE
            self.jaw_cmd[inh] = JAW_SQUEEZE
            sgn = torch.where(torch.rand(k, device=d) < 0.5, 1.0, -1.0)
            s_g = 0.08 + 0.20 * torch.rand(k, device=d)
            u = torch.stack([sgn, torch.zeros_like(sgn), torch.zeros_like(sgn)], -1)    # along the jaws' normal (x)
            free = TCP0.to(d) - s_g[:, None] * u
            yaw = torch.where(sgn > 0, torch.zeros_like(sgn), torch.full_like(sgn, math.pi))
            roll = (torch.rand(k, device=d) * 2 - 1) * math.pi
            quat = quat_from_euler_xyz(roll, torch.zeros_like(roll), yaw)
            pose = torch.cat([free + self.scene.env_origins[inh], quat], -1)
            self.rose.write_root_pose_to_sim_index(root_pose=pose, env_ids=inh)
            self.rose.write_root_velocity_to_sim_index(root_velocity=torch.zeros(k, 6, device=d), env_ids=inh)
            if self.cfg.student_obs:
                self._camera_reset(inh, free, free + HEAD_C * u)

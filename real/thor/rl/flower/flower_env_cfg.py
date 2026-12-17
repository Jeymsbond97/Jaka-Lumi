"""Isaac Lab configuration of the flower hand-over (docs/private/flower/PLAN.md, OVERNIGHT.md role B): Lumi's arm with
the new Zimmer GEP2006IO and the owner's printed fingers, the 695 mm table and the owner's artificial rose, all from
the MuJoCo scene (sim/flower/build.py) so both simulators are the same. Physics: Newton with the MuJoCo-Warp solver.

Frame: the arm controller's base frame (m, z up, y forward) is each environment's origin.
"""
from __future__ import annotations

import sys
from pathlib import Path

from isaaclab_newton.physics import MJWarpSolverCfg, NewtonCfg, NewtonCollisionPipelineCfg

import isaaclab.sim as sim_utils
from isaaclab.actuators import ImplicitActuatorCfg
from isaaclab.assets import ArticulationCfg, AssetBaseCfg, RigidObjectCfg
from isaaclab.envs import DirectRLEnvCfg
from isaaclab.envs import mdp
from isaaclab.managers import EventTermCfg, SceneEntityCfg
from isaaclab.scene import InteractiveScene, InteractiveSceneCfg
from isaaclab.sim import RigidBodyMaterialCfg, SimulationCfg
from isaaclab.utils import configclass
from isaaclab.visualizers import VisualizerCfg

from . import scene

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sim" / "flower"))
import build as mj  # noqa: E402  (sim/flower/build.py: table numbers)
import rose as R  # noqa: E402

ARM_JOINTS = ["j1", "j2", "j3", "j4", "j5", "j6"]
JAW_JOINTS = ["jaw_l", "jaw_r"]
# the grasp point 150 mm over the table at (270, 310) mm, fingers straight down, the jaws closing along x (yaw 90 deg
# in rose.py's convention: the jaw axis (cos yaw, sin yaw) ... here (0, 1) turned; sim/flower/reach.py IK)
START_Q = [-1.2603, 1.9578, -1.281, -4.9573, -1.7641, 0.6529]
START_YAW_DEG = 90.0
JAW_OPEN = R.JAW_STROKE
TCP_IN_GRIPPER = R.TCP
TABLE_Z = mj.TABLE_Z
FLOOR_Z = mj.FLOOR_Z
TABLE_C = mj.TABLE_C
TABLE_HALF = mj.TABLE_HALF
JOINT_LIM_DEG = [360, 125, 130, 360, 120, 360]


ROBOT_CFG = ArticulationCfg(
    prim_path="{ENV_REGEX_NS}/Robot",
    spawn=sim_utils.UsdFileCfg(usd_path=str(scene.robot_usd())),
    init_state=ArticulationCfg.InitialStateCfg(
        joint_pos={**dict(zip(ARM_JOINTS, START_Q)), "jaw_l": JAW_OPEN, "jaw_r": JAW_OPEN},
    ),
    actuators={
        "arm_big": ImplicitActuatorCfg(joint_names_expr=["j[1-3]"], stiffness=1500.0, damping=80.0, effort_limit_sim=60.0),
        "arm_small": ImplicitActuatorCfg(joint_names_expr=["j[4-6]"], stiffness=400.0, damping=20.0, effort_limit_sim=20.0),
        # GEP2006IO squeezes ~30 N; capped at 20 N here (rose.py GRIP_FORCE) so the contacts on the thin stalk stay
        # stable
        "jaws": ImplicitActuatorCfg(joint_names_expr=["jaw_.*"], stiffness=3000.0, damping=30.0,
                                    effort_limit_sim=R.GRIP_FORCE),
    },
)

ROSE_CFG = RigidObjectCfg(
    prim_path="{ENV_REGEX_NS}/rose",
    spawn=sim_utils.UsdFileCfg(usd_path=str(scene.rose_usd())),
    init_state=RigidObjectCfg.InitialStateCfg(pos=(0.15, 0.30, TABLE_Z + 0.04)),
)


@configclass
class FlowerSceneCfg(InteractiveSceneCfg):
    class_type: type = InteractiveScene
    robot: ArticulationCfg = ROBOT_CFG
    rose: RigidObjectCfg = ROSE_CFG
    table = AssetBaseCfg(
        prim_path="{ENV_REGEX_NS}/table",
        spawn=sim_utils.CuboidCfg(
            size=tuple(2 * h for h in TABLE_HALF),
            collision_props=sim_utils.UsdPhysicsCollisionCfg(),
            physics_material=RigidBodyMaterialCfg(static_friction=0.6, dynamic_friction=0.5),
            visual_material=sim_utils.PreviewSurfaceCfg(diffuse_color=(0.93, 0.93, 0.92)),
        ),
        init_state=AssetBaseCfg.InitialStateCfg(pos=(TABLE_C[0], TABLE_C[1], TABLE_Z - TABLE_HALF[2])),
    )
    floor = AssetBaseCfg(prim_path="/World/floor", spawn=sim_utils.GroundPlaneCfg(),
                         init_state=AssetBaseCfg.InitialStateCfg(pos=(0.0, 0.0, FLOOR_Z)))
    light = AssetBaseCfg(prim_path="/World/light", spawn=sim_utils.DomeLightCfg(intensity=2500.0))


# the table as a kinematic box, so its height can change per episode (domain randomisation, cfg.table_dz_m)
TABLE_KINEMATIC = RigidObjectCfg(
    prim_path="{ENV_REGEX_NS}/table",
    spawn=sim_utils.CuboidCfg(
        size=tuple(2 * h for h in TABLE_HALF),
        rigid_props=sim_utils.UsdPhysicsRigidBodyCfg(kinematic_enabled=True),
        mass_props=sim_utils.MassCfg(mass=10.0),
        collision_props=sim_utils.UsdPhysicsCollisionCfg(),
        physics_material=RigidBodyMaterialCfg(static_friction=0.6, dynamic_friction=0.5),
        visual_material=sim_utils.PreviewSurfaceCfg(diffuse_color=(0.93, 0.93, 0.92)),
    ),
    init_state=RigidObjectCfg.InitialStateCfg(pos=(TABLE_C[0], TABLE_C[1], TABLE_Z - TABLE_HALF[2])),
)


@configclass
class FlowerSceneDRCfg(FlowerSceneCfg):
    table: RigidObjectCfg = TABLE_KINEMATIC


@configclass
class FlowerEventCfg:
    # every reset: the rose's friction drawn anew (plastic stalk on a painted table and on printed fingers)
    rose_material = EventTermCfg(
        func=mdp.randomize_rigid_body_material, mode="reset",
        params={"asset_cfg": SceneEntityCfg("rose"), "static_friction_range": (0.5, 1.1),
                "dynamic_friction_range": (0.45, 1.0), "restitution_range": (0.0, 0.2), "num_buckets": 64})


def drive_dr_term(dr):
    """The event term for FlowerEnvCfg.drive_dr (None when off): the arm joints' damping and stiffness scaled per env."""
    if tuple(dr) == (1.0, 1.0, 1.0, 1.0):
        return None
    return EventTermCfg(func=mdp.randomize_actuator_gains, mode="startup",
                        params={"asset_cfg": SceneEntityCfg("robot", joint_names=list(ARM_JOINTS)),
                                "damping_distribution_params": (dr[0], dr[1]),
                                "stiffness_distribution_params": (dr[2], dr[3]),
                                "operation": "scale", "distribution": "uniform"})


def run_setting(ckpt, key):
    """A number or tuple setting the training run used, from params/env.yaml next to the checkpoint (None if absent): the
    evaluation and the export then act as the policy was trained (e.g. reach_lean)."""
    f = Path(ckpt).resolve().parent / "params" / "env.yaml"
    if not f.exists():
        return None
    lines = f.read_text().splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith(f"{key}:"):
            rest = ln.split(":", 1)[1].split("!!")[0].strip()
            if rest:
                return float(rest)                                         # a number
            vals = []
            for nxt in lines[i + 1:]:
                if not nxt.startswith("- "):
                    break
                vals.append(float(nxt[2:]))
            return tuple(vals) if vals else None
    return None


@configclass
class FlowerEnvCfg(DirectRLEnvCfg):
    decimation = 40                   # policy 10 Hz, physics 400 Hz: at 200 Hz (MuJoCo's soft contacts can be no
                                      # stiffer than 2 physics steps) the pinched 4 mm stalk squirted out of the fingers
                                      # far more often (scripted check: 1 vs 10 hand-overs of 64, RL_LOG)
    episode_length_s = 40.0
    action_space = 6                  # dx dy dz of the grasp point, dyaw (only while closed), dtilt, gripper (> 0 close)
    observation_space = 56
    state_space = 0

    sim: SimulationCfg = SimulationCfg(
        dt=1 / 400,
        render_interval=decimation,
        physics=NewtonCfg(
            solver_cfg=MJWarpSolverCfg(
                solver="newton", integrator="implicitfast", njmax=600, nconmax=300, impratio=10.0,
                cone="elliptic", iterations=60, ls_iterations=30, use_mujoco_contacts=False,
            ),
            collision_cfg=NewtonCollisionPipelineCfg(rigid_contact_max=3_000_000),
            num_substeps=1,
            debug_mode=False,
        ),
    )
    scene: FlowerSceneCfg = FlowerSceneCfg(num_envs=1024, env_spacing=2.5, replicate_physics=True)
    events: FlowerEventCfg = FlowerEventCfg()
    # arm drive randomisation per env, drawn once at start (scale ranges): damping lo, hi, stiffness lo, hi. The MuJoCo
    # check showed the policy depends on the servo dynamics (RL_LOG 2026-12-14); (1, 1, 1, 1) = off
    drive_dr = (1.0, 1.0, 1.0, 1.0)

    # action
    step_m = 0.015                    # grasp point per policy step at most (0.15 m/s)
    head_minus_x = True               # open: aim the jaws so the rose head lies along the gripper's -x (policies up to
                                      # S5 lift a head-up rose only from that side); False = the yaw nearest the last
    open_yaw_max = 5.1                # open-jaw yaw clamp top (rad; was 4.3); 5.1 lets head_minus_x reach every stalk direction
                                      # (j6 turns +-360 deg, the closed clamp is 5.6)
    action_alpha = 0.5                # low-pass of the move actions, smooth = a x new + (1 - a) x smooth (1 = off)
    step_yaw = 0.15                   # rad per step
    step_tilt = 0.15
    tilt_max = 1.9                    # rad either way (90 deg puts a gripped stalk upright)
    workspace_lo = (-0.15, 0.13, 0.0035)    # x, y; z over the (believed) table top: tips 0.5 mm over it
    workspace_hi = (0.60, 0.62, 0.45)
    # the grasp point stays out of the robot's column: with x under column_keep[0] its y is at least column_keep[1]
    # (0 = off). The workspace corner (x -0.15, y 0.13) lies 15 mm from contact at the tcp (column face y 0.065, link
    # radius 0.05): students parked there with an unreachable rose and touched the column (SP1 far zone)
    column_keep = (0.0, 0.0)
    tilt_weight = 0.25                # IK: orientation against the grasp point's place
    # with the jaws open the fingers lean outward, away from the arm base, for a far grasp point: the straight-down
    # grasp ends near 0.45 m ahead (less towards +y); 15-30 deg reach 0.60 m (sim/flower reach check). The lean is
    # min(deg, slope * (r - (r0 - rs * sin(bearing)))); deg 0 turns it off
    reach_lean = (0.0, 0.47, 0.10, 300.0)
    ik_damping = 0.05
    ik_gain = 0.1
    stroke_s = (0.2, 0.45)            # a full jaw stroke (s), drawn per episode (NOT measured; GEP2006 is quick)
    cmd_delay_steps = (0, 30)         # gripper command delay in physics steps (0-150 ms), per episode
    table_belief_noise_m = 0.002      # the taught table height is this far off (3 touches, docs/private PLAN step 2)
    table_dz_m = 0.0                  # table height +- this per episode (needs the kinematic table: FlowerSceneDRCfg)

    # the rose
    spawn_margin = 0.06               # the dropped rose lies this far inside the table's edges (0.02 let it roll off)
    off_needs_free = True             # "off the table" only for a rose out of the fingers (held past the edge is fine)
    spawn_lo = (0.02, 0.18)           # where the spawn's grip point lands (part of it lies out of reach: reach.py)
    spawn_hi = (0.52, 0.50)
    # stage 2 and up: this share of the roses lands with its grip point in the far reachable band
    # (far_r from the arm base, bearing far_bearing from +x towards +y), where a pick needs a long or leaned reach
    far_frac = 0.0
    far_r = (0.45, 0.60)
    far_bearing = (0.35, 1.85)
    drop_h = (0.01, 0.10)             # the rose falls from this high onto the table (it lies as it lands)
    rethrow_h = (0.04, 0.15)          # after a hand-over the person throws it back
    mass_range = (0.7, 1.4)
    slip_prob = 0.35                  # per pick: the rose is knocked out of the fingers while lifting
    slip_h = (0.02, 0.15)             # ... at this lift height
    slip_kick = 0.3                   # m/s sideways
    gripper_deadband = 0.3            # gripper action > this: close, < -this: open
    grip_confirm = 2                  # ... on this many policy steps in a row
    pregrasp_start = 0.3              # share of episodes with the rose's grippable part right under the start hand
    inhand_start = 0.3                # share of episodes that start with the rose already pinched at the start pose
                                      # (a curriculum aid: lifting, turning and handing over are learned while the
                                      # grasp itself is still being found)

    # the person and the hand-over point
    person_bearing_deg = (-90.0, 90.0)
    person_dist_m = (0.5, 1.2)
    # the hand-over point: from offer_centre towards the person, 0.25 m over the table. Where the arm presents the
    # rose upright: T11-T13 held it head-up around (0.38, 0.12 ... 0.25) whatever point they were given, the lower
    # stalk hanging past the table's front edge (y 0.17); T14b, with the point there, got within 23 mm (median)
    offer_centre = (0.37, 0.12)
    offer_reach = (0.03, 0.06)        # the hand-over point this far from the centre towards the person (near ... far)
    offer_dz = 0.25
    offer_bearing_deg = (-45.0, 90.0)  # the point's direction is the person's, within this (upright reach, 03:25)
    offer_tol = 0.05
    offer_scale_m = 0.4               # the broad pull towards the hand-over point (potential)
    upright_deg = 25.0
    offer_hold_steps = 10             # 1 s still at the hand-over point, head up: given
    still_speed = 0.10                # "still": the rose head slower than this (m/s)
    still_scale = 0.3                 # the calm reward falls off over this head speed (m/s)

    # noise (teacher: small; the student's camera model below)
    obs_noise_m = 0.001

    # student (vision) model
    student_obs = False
    student_observation_space = 46
    cam_period_steps = 3              # the torso/wrist camera's rose estimate every 0.3 s
    cam_delay_steps = (1, 2)
    cam_bias_m = 0.005                # per episode, each axis
    cam_noise_m = (0.002, 0.004)
    cam_angle_deg = 5.0               # the stalk's direction error (each reading), +- this
    cam_dropout = 0.10
    cam_hidden_dropout = 0.5          # with the hand at the stalk the reading is lost this often
    in_hand_error = 0.05
    # sim-only ablation of a wrist-camera stalk tracker: while the rose is held, a fresh estimate of its ends every step
    # (no delay) with this chance, with this noise (m) and no per-episode bias; (0, 0) = off (the torso camera only)
    held_track = (0.0, 0.0)

    # curriculum: stage 1 the rose lies near the start in reach, no slips; 2 everything; moves on at stage_up
    stage = 1
    stage_up = 0.6

    # reward
    gamma = 1.0                       # progress = Phi - Phi_prev: a step up pays, a step down costs, holding is free
                                      # (0.99, policy-invariant shaping, gave no reason to keep the rose: T2)
    rew_stage = 0.05                  # per step: held 1, lifted 2, head up 3, at the person 4 (x this)
    rew_progress = 10.0
    rew_given = 50.0
    rew_hand_turn = -0.5              # per rad/s of hand turn per step near the point, head up
    rew_hand_speed = -2.0             # per m/s of hand speed per step near the point, head up
    rew_still = 1.0                   # per step upright at the point, more the calmer the rose
    rew_streak = 0.0                  # per step of a still streak at the point, x streak / offer_hold_steps (0: off)
    rew_drop = -10.0
    rew_off_table = -20.0
    rew_close_empty = -0.1
    rew_action_rate = -0.01
    rew_joint_speed = -0.0005
    rew_joint_limit = -1.0
    rew_table = -300.0                # per m of finger tip below the table top (a contact force proxy)
    # the robot's own body (column, chest, head). Isaac builds the robot with self-collision off, so the arm would
    # pass through it: points along the forearm and the hand keep this clearance, a penalty inside it and the
    # episode ends at contact (link radius body_link_r)
    rew_body = -100.0                 # per m inside the clearance
    rew_body_hit = -20.0              # once, at contact
    body_clear = 0.03
    body_link_r = 0.05
    body_hit_ends = True
    body_guard = 0.0                  # > 0: the arm stops while it comes nearer the body inside this (as the robot)
    body_end_clear = 0.0              # the episode ends (and rew_body_hit) below this clearance; > 0 trains a margin

    def __post_init__(self):
        self.sim.default_visualizer_cfg = VisualizerCfg(eye=(4.2, 6.0, 1.6), lookat=(0.0, 1.0, -0.3),
                                                        max_visible_envs=9, visible_env_indices=list(range(9)),
                                                        randomly_sample_visible_envs=False)


@configclass
class FlowerDistillEnvCfg(FlowerEnvCfg):
    """The student's training: everything on, the camera model on."""
    student_obs = True
    stage = 2
    stage_up = 2.0
    scene: FlowerSceneDRCfg = FlowerSceneDRCfg(num_envs=1024, env_spacing=2.5, replicate_physics=True)
    table_dz_m = 0.010                # the owner's table height in the arm frame is known to ~10 mm before teaching


@configclass
class FlowerStudentRLEnvCfg(FlowerDistillEnvCfg):
    """The student's own PPO fine-tuning (asymmetric: the critic sees the truth)."""
    pass

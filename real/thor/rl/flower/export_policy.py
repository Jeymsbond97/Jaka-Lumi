"""Export a trained flower policy for use outside Isaac Lab (rl/flower/runner.py, sim/flower/policy_play.py): the actor
with its observation normaliser as ONNX (a student's GRU memory as extra inputs / outputs), and a JSON with everything
needed to build its observations and use its actions the same way.

    cd ~/isaaclab-spike && . ./env.sh && IsaacLab/.venv/bin/python ~/Dev/lumi-wave/rl/flower/export_policy.py \
        --checkpoint logs/rsl_rl/lumi_flower_student/<run>/model_<it>.pt --task Lumi-Flower-Distill-v0 --viz none

Writes rl/flower/policies/<name>.onnx and .json (the .onnx is small; kept out of git like the sorting ones).
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from isaaclab.app import add_launcher_args, launch_simulation

parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
parser.add_argument("--checkpoint", required=True)
parser.add_argument("--task", default="Lumi-Flower-v0")
parser.add_argument("--name", default=None)
add_launcher_args(parser)
args, _ = parser.parse_known_args()

from isaaclab_rl.rsl_rl import RslRlVecEnvWrapper, create_rsl_rl_runner, handle_deprecated_rsl_rl_cfg  # noqa: E402
from isaaclab_rl.rsl_rl.utils import check_rsl_rl_version  # noqa: E402

from rl.flower import flower_env as fe  # noqa: E402
from rl.flower import flower_env_cfg as fc  # noqa: E402
from rl.flower.agents.rsl_rl_distillation_cfg import FlowerDistillationRunnerCfg  # noqa: E402
from rl.flower.agents.rsl_rl_ppo_cfg import FlowerPPORunnerCfg  # noqa: E402
from rl.flower.agents.rsl_rl_student_ppo_cfg import FlowerStudentPPORunnerCfg  # noqa: E402

COMMON = [("q_minus_start", 6), ("0.1_qd", 6), ("tcp_minus_ref(0.25,0.32,table)", 3), ("gripper_z_axis", 3),
          ("gripper_y_axis(jaws)", 3), ("sin_yaw", 1), ("cos_yaw", 1), ("tilt", 1), ("gripper_closed_cmd", 1)]
PERSON = [("offer_point_minus_tcp", 3), ("sin_bearing", 1), ("cos_bearing", 1), ("person_dist_minus_0.85", 1)]
TEACHER_LAYOUT = COMMON + [("jaw_over_open", 1), ("free_end_minus_tcp", 3), ("head_minus_tcp", 3),
                           ("nearest_grippable_minus_tcp", 3), ("rose_velocity", 3), ("rose_axis", 3), ("held", 1),
                           ("lockout", 1)] + PERSON + [("previous_action", 6), ("mass_factor_minus_1", 1)]
STUDENT_LAYOUT = COMMON + [("seen_free_end_minus_tcp", 3), ("seen_head_minus_tcp", 3), ("reading_age_s_clip2", 1),
                           ("reading_fresh_under_0.5s", 1), ("in_hand_seen", 1)] + PERSON + [("previous_action", 6)]


def main():
    ckpt = Path(args.checkpoint).resolve()
    it = re.search(r"model_(\d+)\.pt", ckpt.name).group(1)
    out = Path(__file__).resolve().parent / "policies"
    out.mkdir(exist_ok=True)
    student = args.task in ("Lumi-Flower-Distill-v0", "Lumi-Flower-StudentRL-v0")
    student_rl = args.task == "Lumi-Flower-StudentRL-v0"
    name = args.name or f"{ckpt.parent.name}_it{it}"
    cfg = (fc.FlowerStudentRLEnvCfg() if student_rl else fc.FlowerDistillEnvCfg()) if student else fc.FlowerEnvCfg()
    cfg.scene.num_envs = 1
    if fc.run_setting(ckpt, "reach_lean"):
        cfg.reach_lean = fc.run_setting(ckpt, "reach_lean")
    if fc.run_setting(ckpt, "column_keep"):
        cfg.column_keep = fc.run_setting(ckpt, "column_keep")
    with launch_simulation(cfg, args):
        env = fe.FlowerEnv(cfg)
        agent = handle_deprecated_rsl_rl_cfg((FlowerStudentPPORunnerCfg() if student_rl else FlowerDistillationRunnerCfg())
                                             if student else FlowerPPORunnerCfg(), check_rsl_rl_version())
        agent.device = env.device
        runner = create_rsl_rl_runner(RslRlVecEnvWrapper(env, clip_actions=agent.clip_actions), agent)
        runner.load(str(ckpt))
        runner.export_policy_to_onnx(path=str(out), filename=f"{name}.onnx")
        try:                                             # one self-contained file (the exporter may split the weights)
            import onnx
            model = onnx.load(str(out / f"{name}.onnx"))
            onnx.save_model(model, str(out / f"{name}.onnx"), save_as_external_data=False)
            (out / f"{name}.onnx.data").unlink(missing_ok=True)
        except ImportError:
            pass
        meta = {
            "checkpoint": str(ckpt), "student": student, "recurrent": student,
            "observation_layout": STUDENT_LAYOUT if student else TEACHER_LAYOUT, "observation_clip": 10.0,
            "action": ["dx", "dy", "dz", "dyaw (only while shut)", "dtilt", "gripper (> 0.3 close, < -0.3 open)"],
            "action_clip": 1.0, "gripper_deadband": cfg.gripper_deadband, "grip_confirm": cfg.grip_confirm,
            "policy_dt": cfg.sim.dt * cfg.decimation, "step_m": cfg.step_m, "step_yaw": cfg.step_yaw,
            "step_tilt": cfg.step_tilt, "action_alpha": cfg.action_alpha, "head_minus_x": cfg.head_minus_x, "reach_lean": list(cfg.reach_lean) if cfg.reach_lean[0] > 0 else None, "tilt_max": cfg.tilt_max, "yaw_clamp": [-2.5, 5.6],
            "open_yaw_clamp": [-1.2, cfg.open_yaw_max], "start_yaw_deg": fc.START_YAW_DEG,
            "column_keep": list(cfg.column_keep) if cfg.column_keep[1] > 0 else None, "workspace_lo_xy_ztable": cfg.workspace_lo, "workspace_hi_xy_ztable": cfg.workspace_hi,
            "ref_xy": [0.25, 0.32], "start_q": fc.START_Q, "tcp_in_flange": list(fc.TCP_IN_GRIPPER),
            "jaw_open": fc.JAW_OPEN, "table_z": fc.TABLE_Z, "tilt_weight": cfg.tilt_weight,
            "offer_centre": cfg.offer_centre, "offer_reach": cfg.offer_reach, "offer_dz": cfg.offer_dz, "offer_bearing_deg": list(cfg.offer_bearing_deg),
            "person_dist_m": cfg.person_dist_m, "upright_deg": cfg.upright_deg,
            "camera": {"period_steps": cfg.cam_period_steps, "delay_steps": cfg.cam_delay_steps,
                       "bias_m": cfg.cam_bias_m, "noise_m": cfg.cam_noise_m, "angle_deg": cfg.cam_angle_deg,
                       "dropout": cfg.cam_dropout, "fresh_s": 0.5},
            "rose": {"length": fc.R.ROSE_LEN, "grip_max": fc.R.GRIP_MAX, "head_centre": fc.R.HEAD_X},
        }
        (out / f"{name}.json").write_text(json.dumps(meta, indent=1))
        print(f"exported {out / name}.onnx and .json", flush=True)
        env.close()


if __name__ == "__main__":
    main()

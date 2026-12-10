"""The flower hand-over task for Isaac Lab (docs/private/flower, role B). Importing this registers `Lumi-Flower-v0`
(the teacher, privileged), `Lumi-Flower-Distill-v0` (the student imitating it) and `Lumi-Flower-StudentRL-v0`.

Needs the Isaac Lab environment (~/isaaclab-spike on the Thor), not the robot's .venv. The runner for the robot is
rl/flower/runner.py (onnxruntime only).
"""
try:
    import gymnasium as gym
except ImportError:          # the robot's .venv: only the runner is used there
    gym = None

if gym is not None:
    for _id, _cfg, _agent in (
            ("Lumi-Flower-v0", "FlowerEnvCfg", "rsl_rl_ppo_cfg:FlowerPPORunnerCfg"),
            ("Lumi-Flower-Distill-v0", "FlowerDistillEnvCfg", "rsl_rl_distillation_cfg:FlowerDistillationRunnerCfg"),
            ("Lumi-Flower-StudentRL-v0", "FlowerStudentRLEnvCfg", "rsl_rl_student_ppo_cfg:FlowerStudentPPORunnerCfg")):
        if _id not in gym.registry:
            gym.register(id=_id, entry_point=f"{__name__}.flower_env:FlowerEnv", disable_env_checker=True,
                         kwargs={"env_cfg_entry_point": f"{__name__}.flower_env_cfg:{_cfg}",
                                 "rsl_rl_cfg_entry_point": f"{__name__}.agents.{_agent}", "default_agent": "rsl_rl"})

"""Teacher to student for the flower: the student sees only what the robot has (joints, its gripper command, the
camera's late, noisy, sometimes missing rose estimate, a noisy in-hand flag, the person's bearing) and learns to act as
the teacher (DAgger-style distillation in rsl_rl). A GRU carries the rose's place while the camera does not see it."""
from isaaclab.utils import configclass

from isaaclab_rl.rsl_rl import (RslRlDistillationAlgorithmCfg, RslRlDistillationRunnerCfg, RslRlMLPModelCfg,
                                RslRlRNNModelCfg)


@configclass
class FlowerDistillationRunnerCfg(RslRlDistillationRunnerCfg):
    num_steps_per_env = 48
    max_iterations = 1500
    save_interval = 50
    experiment_name = "lumi_flower_student"
    obs_groups = {"student": ["student"], "teacher": ["policy"]}
    student = RslRlRNNModelCfg(
        hidden_dims=[256, 256, 128],
        activation="elu",
        obs_normalization=True,
        distribution_cfg=RslRlMLPModelCfg.GaussianDistributionCfg(init_std=0.1),
        rnn_type="gru",
        rnn_hidden_dim=128,
        rnn_num_layers=1,
    )
    teacher = RslRlMLPModelCfg(
        hidden_dims=[256, 256, 128],
        activation="elu",
        obs_normalization=True,
        distribution_cfg=RslRlMLPModelCfg.GaussianDistributionCfg(init_std=0.8),
    )
    algorithm = RslRlDistillationAlgorithmCfg(num_learning_epochs=2, learning_rate=1.0e-3, gradient_length=16,
                                              max_grad_norm=1.0)

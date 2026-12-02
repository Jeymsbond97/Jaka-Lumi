"""PPO fine-tuning of the student (after distillation): the actor sees only what the robot can measure (the student's
observations, its memory included), the critic sees the simulator's truth (asymmetric actor-critic). Imitation alone
cannot teach the student what the teacher never needed, such as waiting for a fresh camera reading or coming at the
ball so the camera keeps it in view; reward can. Start from student_to_ppo.py's checkpoint (the distilled student as
the actor, the teacher's critic)."""
from isaaclab.utils import configclass

from isaaclab_rl.rsl_rl import RslRlMLPModelCfg, RslRlOnPolicyRunnerCfg, RslRlPpoAlgorithmCfg, RslRlRNNModelCfg


@configclass
class SortStudentPPORunnerCfg(RslRlOnPolicyRunnerCfg):
    num_steps_per_env = 32
    max_iterations = 1500
    save_interval = 100
    experiment_name = "lumi_sort_student_rl"
    # the critic sees the truth and what the student sees (so it can value a wrong or stale reading)
    obs_groups = {"actor": ["student"], "critic": ["policy", "student"]}
    actor = RslRlRNNModelCfg(                  # as the distilled student (agents/rsl_rl_distillation_cfg.py)
        hidden_dims=[256, 128, 64],
        activation="elu",
        obs_normalization=True,
        distribution_cfg=RslRlMLPModelCfg.GaussianDistributionCfg(init_std=0.1),
        rnn_type="gru",
        rnn_hidden_dim=128,
        rnn_num_layers=1,
    )
    critic = RslRlMLPModelCfg(hidden_dims=[256, 128, 64], activation="elu", obs_normalization=True)  # the teacher's
    algorithm = RslRlPpoAlgorithmCfg(
        value_loss_coef=1.0,
        use_clipped_value_loss=True,
        clip_param=0.2,
        entropy_coef=0.003,
        num_learning_epochs=4,
        num_mini_batches=4,
        learning_rate=3.0e-4,
        schedule="adaptive",
        gamma=0.995,
        lam=0.95,
        desired_kl=0.01,
        max_grad_norm=1.0,
    )

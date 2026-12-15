"""Register the Microduck task and use the installed Isaac Lab PPO runner."""
from pathlib import Path
import runpy
import sys

import gymnasium as gym

gym.register(
    id="Isaac-Microduck-Balance-Direct-v0",
    entry_point="balance:BalanceEnv",
    disable_env_checker=True,
    kwargs={"env_cfg_entry_point": "balance:BalanceCfg",
            "rsl_rl_cfg_entry_point": "balance:BalancePPORunnerCfg"},
)
runner = Path("scripts/reinforcement_learning/rsl_rl/train.py").resolve()
sys.path.insert(0, str(runner.parent))
runpy.run_path(str(runner), run_name="__main__")

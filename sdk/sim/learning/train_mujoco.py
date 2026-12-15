"""Train a PPO baseline and persist its policy plus environment metadata."""
import argparse
import json
from hashlib import sha256
from pathlib import Path

import gymnasium as gym
from stable_baselines3 import PPO


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.steps < 1:
        parser.error("--steps must be positive")
    args.output.mkdir(parents=True, exist_ok=False)
    with gym.make("InvertedPendulum-v5") as env:
        policy = PPO("MlpPolicy", env, seed=args.seed, device="cpu",
                     n_steps=min(2048, max(2, args.steps)), verbose=1)
        policy.learn(total_timesteps=args.steps)
        path = args.output / "policy.zip"
        policy.save(path)
        manifest = {
            "schema_version": 1, "environment": env.spec.id, "seed": args.seed,
            "num_timesteps": policy.num_timesteps,
            "sha256": sha256(path.read_bytes()).hexdigest(),
            "observation": ["slider_position_m", "hinge_angle_rad",
                            "slider_velocity_m_s", "hinge_velocity_rad_s"],
            "observation_dtype": str(env.observation_space.dtype),
            "action_dtype": str(env.action_space.dtype),
            "action_shape": list(env.action_space.shape),
            "action_bounds": [env.action_space.low.tolist(), env.action_space.high.tolist()],
            "normalization": "none", "step_seconds": env.unwrapped.dt,
        }
        (args.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()

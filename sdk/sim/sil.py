"""Lockstep MuJoCo SIL with the native control process."""
import argparse
from hashlib import file_digest
import json
import math
from pathlib import Path
import select
import subprocess
import time

import gymnasium as gym
import numpy as np
import rclpy
from builtin_interfaces.msg import Time
from rosgraph_msgs.msg import Clock
from sensor_msgs.msg import JointState
from std_msgs.msg import Header, String


def run(args):
    env = gym.make("InvertedPendulum-v5", render_mode="human" if args.gui else None)
    node = None
    try:
        policy = None
        policy_hash = None
        if args.policy:
            from stable_baselines3 import PPO

            with args.policy.open("rb") as policy_file:
                policy_hash = file_digest(policy_file, "sha256").hexdigest()
            policy = PPO.load(args.policy, env=env, device="cpu")
        node = rclpy.create_node("mujoco_sil")
        joints = node.create_publisher(JointState, "/sil/joint_states", 10)
        clock = node.create_publisher(Clock, "/sil/clock", 10)
        sample = node.create_publisher(String, "/sil/step", 10)
        deadline = time.monotonic() + 15
        topics = (joints.topic_name, clock.topic_name, sample.topic_name)
        while args.wait_for_recorder:
            if all(any(info.node_name == "rosbag2_recorder"
                       for info in node.get_subscriptions_info_by_topic(topic)) for topic in topics):
                break
            if time.monotonic() >= deadline:
                raise TimeoutError("rosbag2 recorder did not subscribe to all SIL topics")
            rclpy.spin_once(node, timeout_sec=0.1)
        tick_ns = round(env.unwrapped.dt * 1_000_000_000)
        low, high = env.action_space.low, env.action_space.high
        observation, _ = env.reset(seed=args.seed)
        episode = 0
        tick_seconds = tick_ns / 1_000_000_000
        with subprocess.Popen([str(args.worker.resolve())], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as controller:
            try:
                next_tick = time.monotonic()
                for step in range(1, args.steps + 1):
                    observation_before = observation.tolist()
                    controller.stdin.write(f"{step} " + " ".join(map(str, observation)) + "\n")
                    controller.stdin.flush()
                    if not select.select([controller.stdout], [], [], 2)[0]:
                        raise TimeoutError(f"Controller timed out at step {step}")
                    sequence, effort = controller.stdout.readline().split()
                    effort = float(effort)
                    if int(sequence) != step or not math.isfinite(effort) or abs(effort) > 1:
                        raise RuntimeError("Invalid controller reply")
                    baseline = np.array([effort * float(high[0])], dtype=env.action_space.dtype)
                    requested = baseline
                    if policy is not None:
                        requested, _ = policy.predict(observation, deterministic=True)
                    applied = np.clip(requested, low, high)
                    observation, reward, terminated, truncated, _ = env.step(applied)
                    seconds, nanos = divmod(step * tick_ns, 1_000_000_000)
                    stamp = Time(sec=seconds, nanosec=nanos)
                    clock.publish(Clock(clock=stamp))
                    joints.publish(JointState(
                        header=Header(stamp=stamp), name=["slider", "hinge"],
                        position=observation[:2].tolist(), velocity=observation[2:].tolist()))
                    # The recorded step ties actions and rewards to the post-step state.
                    sample.publish(String(data=json.dumps({
                        "schema_version": 1, "episode": episode, "step": step,
                        "planned_steps": args.steps,
                        "seed": args.seed, "sim_time_ns": step * tick_ns,
                        "observation_before": observation_before,
                        "observation_after": observation.tolist(), "reward": float(reward),
                        "terminated": terminated, "truncated": truncated,
                        "requested_action": requested.tolist(), "applied_action": applied.tolist(),
                        "baseline_action": baseline.tolist(), "policy_sha256": policy_hash,
                    }, allow_nan=False)))
                    if terminated or truncated:
                        episode += 1
                        observation, _ = env.reset()
                    if args.realtime:
                        next_tick += tick_seconds
                        remaining = next_tick - time.monotonic()
                        if remaining > 0:
                            time.sleep(remaining)
                        else:
                            next_tick = time.monotonic()
                    elif args.wait_for_recorder:
                        time.sleep(0.01)
            finally:
                controller.stdin.close()
                try:
                    controller.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    controller.kill()
                    controller.wait()
        # Allow delivery of cached publications before closing the ROS session.
        rclpy.spin_once(node, timeout_sec=0.25)
        print(f"Completed {args.steps} SIL steps with seed {args.seed}", flush=True)
    finally:
        if node is not None:
            node.destroy_node()
        env.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, default=Path("/workspace/artifacts/bin/pendulum/balance"))
    parser.add_argument("--steps", type=int, default=500)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--realtime", action="store_true")
    parser.add_argument("--wait-for-recorder", action="store_true")
    args = parser.parse_args()
    if not args.worker.is_file():
        parser.error("Build the worker first with /sdk/build pendulum or /sdk/build defaults")
    if args.steps < 1:
        parser.error("--steps must be positive")
    rclpy.init()
    try:
        run(args)
    finally:
        rclpy.try_shutdown()


if __name__ == "__main__":
    main()

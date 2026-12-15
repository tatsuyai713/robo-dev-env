"""Train a short-range goal controller on top of the frozen Microduck walking ONNX."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
import math
import os
from pathlib import Path
import sys

import numpy as np

SPEED = 0.20
LATERAL = 0.05
SCALE = 0.20
TOLERANCE = 0.05
DT = 0.02


def command(theta, delta, yaw):
    distance = np.linalg.norm(delta)
    if distance <= TOLERANCE:
        return np.zeros(2)
    c, s = math.cos(yaw), math.sin(yaw)
    obs = np.array([[c, s], [-s, c]]) @ delta / max(SCALE, distance)
    hidden = np.tanh(theta[:16].reshape(8, 2) @ obs)
    return SPEED * np.tanh(theta[16:].reshape(2, 8) @ hidden)


def pose(position, quat):
    w, x, y, z = quat
    yaw = math.atan2(2*(w*z + x*y), 1 - 2*(y*y + z*z))
    if not np.isfinite([*position, *quat]).all():
        raise ValueError("non-finite physics state")
    fallen = position[2] < 0.065 or 1 - 2*(x*x+y*y) < 0.45
    return np.array(position[:2]), yaw, fallen


class Mujoco:
    def __init__(self, model):
        from robot.microduck.runtime import Microduck
        self.r = Microduck(Path("vendor/microduck_rl"), model, (0., 0., 0.))
        self.start_pose = self.r.data.qpos.copy()

    def reset(self):
        import mujoco
        r = self.r
        mujoco.mj_resetData(r.model, r.data)
        r.data.qpos[:] = self.start_pose
        r.policy.last_action.fill(0)
        r.motor.reset(r.data.qpos)
        r.policy.bam_delay.rng = np.random.default_rng(42)
        r.policy.bam_delay.reset(r.policy.full_targets(r.policy.default_pose))
        r.policy.set_position_targets(r.policy.default_pose)
        mujoco.mj_forward(r.model, r.data)
        return pose(r.data.xpos[r.body], r.data.xquat[r.body])

    def step(self, velocity):
        r = self.r
        with redirect_stdout(io.StringIO()):
            r.set_twist((*velocity, 0.))
        r.step()
        return pose(r.data.xpos[r.body], r.data.xquat[r.body])


def episode(env, theta, goal, steps):
    pos, yaw, fallen = env.reset()
    target = pos + goal
    initial = float(np.linalg.norm(goal))
    remaining = 0.
    for k in range(steps):
        velocity = command(theta, target - pos, yaw)
        # Same lateral limit as the Microduck runtime (sdk/policy/duck.cpp).
        velocity[1] = np.clip(velocity[1], -LATERAL, LATERAL)
        pos, yaw, fallen = env.step(velocity)
        dist = float(np.linalg.norm(target - pos))
        remaining += dist / initial
        if fallen or dist <= TOLERANCE:
            break
    reached = not fallen and dist <= TOLERANCE
    score = 1 - dist/initial - remaining/steps - 2*int(fallen) + int(reached)
    return dict(score=score, error_m=dist, reached=bool(reached), fallen=bool(fallen),
                seconds=(k+1)*DT, goal=goal.tolist())


def check_motion(env, weights):
    pos, yaw, fallen = env.reset()
    # Reproduce the application timeline. Latch arrival so the policy cannot
    # restart in response to the final few centimetres of settling motion.
    for _ in range(round(7 / DT)):
        pos, yaw, fallen = env.step(np.zeros(2))
        if fallen:
            return dict(passed=False, reason="fell during stand")
    target = pos + .20 * np.array([math.cos(yaw), math.sin(yaw)])
    active = reached = False
    for _ in range(round(5 / DT)):
        velocity = np.zeros(2) if reached else command(weights, target - pos, yaw)
        velocity[1] = np.clip(velocity[1], -LATERAL, LATERAL)
        active |= bool(velocity[0] > 0)
        pos, yaw, fallen = env.step(velocity)
        distance = float(np.linalg.norm(target - pos))
        reached |= distance <= TOLERANCE
        if fallen:
            break
    return dict(passed=active and reached and not fallen and distance <= TOLERANCE, reached=reached,
                active=active, fallen=bool(fallen), final_distance_m=distance)


def export(theta, path):
    if theta.shape != (32,) or not np.isfinite(theta).all():
        raise ValueError("expected 32 finite parameters")
    with path.open("x") as f:
        print("#pragma once\n#define ROBOT_POLICY_SPEED 0.20f\nnamespace s1_policy {", file=f)
        for name, mat in (("W1", theta[:16].reshape(8, 2)), ("W2", theta[16:].reshape(2, 8))):
            print(f"inline constexpr float {name}[{len(mat)}][{mat.shape[1]}] = {{", file=f)
            for row in mat:
                print("    {" + ", ".join(f"{v:.9e}f" for v in row) + "},", file=f)
            print("};", file=f)
        print("}", file=f)


def train(env, args, model):
    rng = np.random.default_rng(args.seed)
    mean = np.zeros(32)
    spread = np.full(32, 0.75)
    highest = -math.inf
    finalists = []
    validation = [np.array([.20, 0.])]
    if args.backend == "isaac":
        # A candidate can reach the nominal goal yet stall on longer walks.
        # Rank on both ranges, separate from the held-out evaluation goals.
        validation.append(np.array([.265, -.015]))
    out = args.output
    out.mkdir(parents=True, exist_ok=False)
    # Isaac Lab runs as root in its container. The host SDK subsequently
    # creates control.hpp and a build directory as the owner of the bind mount.
    if args.backend == "isaac" and os.geteuid() == 0:
        owner = out.parent.stat()
        os.chown(out, owner.st_uid, owner.st_gid, follow_symlinks=False)
    with (out/"metrics.jsonl").open("x") as f:
        for generation in range(args.generations):
            # Common random goals within a generation keep return comparisons fair.
            goal = rng.uniform([.16, -.035], [.30, .035])
            trials = rng.normal(mean, spread, (args.population, 32)).astype(np.float32)
            trials[0] = mean
            if args.backend == "isaac":
                # PhysX may drift during settling. Discard candidates whose
                # forward action cannot engage the stock walking controller.
                for trial in trials:
                    for _ in range(2048):
                        if (command(trial, np.array([.2, 0.]), 0.)[0] >= .165 and
                                command(trial, np.array([.10, 0.]), 0.)[0] >= .12):
                            break
                        trial[:] = rng.normal(mean, spread)
                    else:
                        raise RuntimeError("No policy above the measured gait dead band")
            returns = [episode(env, w, goal, args.steps) for w in trials]
            elite = trials[np.argsort([x["score"] for x in returns])[-max(2, len(trials)//4):]]
            mean = .25*mean + .75*elite.mean(axis=0)
            spread = np.maximum(.03, .4*spread + .6*elite.std(axis=0))
            for candidate in [elite[-1], mean.astype(np.float32)]:
                if args.backend == "isaac" and command(candidate, np.array([.2, 0.]), 0.)[0] < .165:
                    continue
                score = sum(episode(env, candidate, g, args.steps)["score"] for g in validation) / len(validation)
                if args.backend == "isaac":
                    finalists.append((score, candidate.copy()))
                if score > highest:
                    highest, best = score, candidate.copy()
            metrics = dict(generation=generation+1, best_validation=highest,
                           reaches=sum(t["reached"] for t in returns),
                           falls=sum(t["fallen"] for t in returns))
            print(json.dumps(metrics), file=f, flush=True)
            print(json.dumps(metrics), flush=True)
    if args.backend == "isaac":
        # The deployed policy stands for 7 s, then latches zero velocity
        # on arrival. Rank finalists on settling over the full SIM timeline.
        settled = []
        for score, weights in sorted(finalists, key=lambda item: -item[0]):
            trial = check_motion(env, weights)
            if trial["passed"]:
                settled.append((trial["final_distance_m"], weights))
        if settled:
            best = min(settled, key=lambda item: item[0])[1]
        print(f"Settled finalists: {len(settled)}/{len(finalists)}", flush=True)
    evaluation = [episode(env, best, np.array(g), args.steps) for g in
                  ((.17, -.02), (.21, .02), (.24, 0.), (.27, -.03))]
    np.save(out/"policy.npy", best)
    passed = any(x["reached"] for x in evaluation) and not any(x["fallen"] for x in evaluation)
    if passed:
        export(best, out/"weights.hpp")
    manifest = dict(version=1, task="microduck-short-forward-goal", backend=args.backend,
                    seed=args.seed, population=args.population, generations=args.generations,
                    steps=args.steps, training_dt=DT, algorithm="cross-entropy method",
                    max_axis_m_s=SPEED, max_lateral_m_s=LATERAL, obs_scale_m=SCALE, tolerance_m=TOLERANCE,
                    walking_sha256=sha256(model.read_bytes()).hexdigest(), evaluation=evaluation,
                    sha256=sha256((out/"policy.npy").read_bytes()).hexdigest(), exported=passed)
    (out/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
    if args.backend == "isaac" and os.geteuid() == 0:
        for name in ("policy.npy", "metrics.jsonl", "manifest.json", "weights.hpp"):
            if (out/name).exists():
                os.chown(out/name, owner.st_uid, owner.st_gid, follow_symlinks=False)
    if not passed:
        raise SystemExit("Evaluation failed; inspect manifest.json. No C++ policy exported.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("mujoco", "isaac"), required=True)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--population", type=int, default=8)
    parser.add_argument("--generations", type=int, default=5)
    parser.add_argument("--steps", type=int, default=170)
    isaac = "isaac" in sys.argv[1:]
    if isaac:
        from isaaclab.app import AppLauncher
        AppLauncher.add_app_launcher_args(parser)
    args = parser.parse_args()
    if args.population < 4 or args.steps < 1 or args.generations < 1 or args.seed < 0:
        parser.error("need population >= 4, steps and generations >= 1, seed >= 0")
    if args.backend == "mujoco":
        model = Path("vendor/microduck-policies/velstand.onnx")
        train(Mujoco(model), args, model)
    else:
        model = Path("/policies/velstand.onnx")
        app = AppLauncher(args).app
        try:
            from goal_physx import IsaacWalk
            train(IsaacWalk(model, args.device, pose), args, model)
        finally:
            app.close(skip_cleanup=True)


if __name__ == "__main__":
    main()

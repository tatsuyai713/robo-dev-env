"""Move the imported Microduck articulation in Isaac Sim and stream telemetry."""
import argparse
import json
import math
from pathlib import Path
import time
import traceback

from isaaclab.app import AppLauncher


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--steps", type=int, default=500)
    parser.add_argument("--free-base", action="store_true")
    AppLauncher.add_app_launcher_args(parser)
    args = parser.parse_args()
    if args.steps < 1:
        parser.error("--steps must be positive")

    app = AppLauncher(args).app
    try:
        run(args, app)
    except Exception:
        traceback.print_exc()
        raise
    else:
        app.close(skip_cleanup=True)


def run(args, app):
    import isaaclab.sim as sim_utils
    from asset import asset_config, standing_pose, spawn_microduck

    dt = 0.005
    substeps = 4
    sim = sim_utils.SimulationContext(sim_utils.SimulationCfg(dt=dt, render_interval=substeps, device=args.device))
    ground = sim_utils.GroundPlaneCfg()
    ground.func("/World/Ground", ground)
    light = sim_utils.DomeLightCfg(intensity=2000.0)
    light.func("/World/Light", light)
    robot = spawn_microduck(asset_config("/World/Microduck", fixed_base=not args.free_base))
    sim.set_camera_view([0.45, 0.32, 0.32], [0.0, 0.0, 0.13])
    sim.reset()
    expected = set(standing_pose()[1])
    if expected != set(robot.joint_names):
        raise RuntimeError(f"USD joints differ from MJCF: {sorted(expected.symmetric_difference(robot.joint_names))}")
    head = robot.joint_names.index("head_yaw")
    robot.write_joint_state_to_sim(robot.data.default_joint_pos, robot.data.default_joint_vel)
    robot.reset()
    target = robot.data.default_joint_pos.clone()
    next_tick = time.monotonic()
    with args.trace.open("x", buffering=1) as trace:
        for step in range(1, args.steps + 1):
            if not app.is_running():
                break
            target[:, head] = robot.data.default_joint_pos[:, head] + 0.2 * math.sin(step * dt * substeps * 2)
            robot.set_joint_position_target(target)
            for substep in range(substeps):
                robot.write_data_to_sim()
                sim.step(render=substep == substeps - 1)
                robot.update(dt)
            data = robot.data
            sample = {
                "step": step, "time_ns": step * 20_000_000, "names": robot.joint_names,
                "position": data.joint_pos[0].tolist(), "velocity": data.joint_vel[0].tolist(),
                "target": target[0].tolist(), "base": data.root_link_pos_w[0].tolist(),
                "quat_wxyz": data.root_link_quat_w[0].tolist(),
                "links": data.body_link_pos_w[0].tolist() if step == 1 or step % 5 == 0 else [],
            }
            trace.write(json.dumps(sample, allow_nan=False) + "\n")
            next_tick = max(next_tick + dt * substeps, time.monotonic())
            time.sleep(max(0.0, next_tick - time.monotonic()))


if __name__ == "__main__":
    main()

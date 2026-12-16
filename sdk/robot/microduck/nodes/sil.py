"""Native node SIL: one LWRCL process per role, no UART or robotd."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

import mujoco
import numpy as np

from robot.microduck.robotd import JOINTS
from robot.microduck.runtime import Microduck


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, default=Path("/robo-dev-env/dev-env/vendor/microduck-policies/velstand.onnx"))
    parser.add_argument("--steps", type=int, default=200)
    parser.add_argument("--bin", type=Path, default=Path("/robo-dev-env/dev-env/artifacts/bin/yocto/x86_64"))
    args = parser.parse_args()
    if args.steps < 10:
        parser.error("use at least 10 frames")
    # Use the existing physical model and actuator delay, but never invoke its actor.
    robot = Microduck(Path("/robo-dev-env/dev-env/vendor/microduck_rl"), args.model, (0., 0., 0.))
    if set(robot.actuator_names) != set(JOINTS):
        raise ValueError(f"Unexpected actuator order: {robot.actuator_names}")
    order = [JOINTS.index(name) for name in robot.actuator_names]
    pos = [robot.model.joint(name).qposadr.item() for name in JOINTS]
    vel = [robot.model.joint(name).dofadr.item() for name in JOINTS]
    root = Path("/robo-dev-env/workspace/microduck/results/recordings")
    root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="native-sil-", dir=root))
    print("Recording", folder, flush=True)
    binary = args.bin / "duck_nodes"
    with tempfile.TemporaryDirectory() as ipc, (folder/"trace.jsonl").open("w") as log:
        os.environ["LWRCL_IPC_DIR"] = ipc + "/nodes"
        os.environ["DUCK_READY_DIR"] = ipc
        runner = subprocess.Popen([args.bin/"duck_policy", args.model, "--sim", "--steps", str(args.steps)],
                                  start_new_session=True)
        children = [runner]
        try:
            recorder = subprocess.Popen([binary, "record", "--sim", "--steps", str(args.steps)], stdout=log)
            children.append(recorder)
            bus = subprocess.Popen([binary, "bus", "--sim", "--steps", str(args.steps)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            children.append(bus)
            # Wait for the Native endpoints before the first simulation tick.
            deadline = time.monotonic()+4
            while time.monotonic() < deadline:
                if any(c.poll() is not None for c in children):
                    raise RuntimeError("node failed to start")
                if all((Path(ipc)/name).exists() for name in ("policy.ready", "record.ready")):
                    break
                time.sleep(.02)
            else:
                raise TimeoutError("Native subscribers did not start")
            accepted = 0
            for seq in range(args.steps):
                data = robot.data
                frame = dict(joints=data.qpos[pos].tolist(), velocities=data.qvel[vel].tolist(),
                             gyro=robot.policy.get_base_ang_vel().tolist(),
                             gravity=robot.policy.get_projected_gravity().tolist(),
                             quat=data.xquat[robot.body].tolist(), truth=data.xpos[robot.body].tolist())
                print(json.dumps(frame, allow_nan=False), file=bus.stdin, flush=True)
                line = bus.stdout.readline()
                if not line:
                    raise RuntimeError(f"bus stopped at frame {seq}")
                target = json.loads(line)
                if target is not None:
                    accepted += 1
                    robot.policy.bam_delay.command = np.asarray(target)[order]
                for _ in range(round(robot.period/robot.model.opt.timestep)):
                    robot.policy.bam_delay.apply(robot.motor)
                    robot.motor.update()
                    mujoco.mj_step(robot.model, data)
                mujoco.mj_forward(robot.model, data)
            for child in children:
                if child.wait(timeout=6):
                    raise RuntimeError(f"{child.args[0]} failed")
            log.flush()
            print(f"Accepted {accepted}/{args.steps} joint goals")
            if accepted < math.ceil(.95 * args.steps):
                raise RuntimeError("Too many missed goals")
        finally:
            for child in reversed(children):
                if child.poll() is None:
                    if child is runner:
                        os.killpg(child.pid, 15)
                    else:
                        child.terminate()
                    child.wait(timeout=5)


if __name__ == "__main__":
    main()

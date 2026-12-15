"""Single-client PhysX service for the SDK SIM launchers."""
import json
import os
from pathlib import Path
import socket
import sys


def chassis():
    sys.path.insert(0, '/robot-learning/s1')
    from engines import Isaac
    import torch

    class Single(Isaac):
        count = 1
        dt = .01

    model = Single()
    body = model.robot
    state = torch.zeros_like(body.data.default_root_state)
    state[:, 2] = .08
    state[:, 3] = 1.
    force = torch.zeros((1, 1, 3), device=state.device)
    torque = torch.zeros_like(force)

    def advance(request):
        # World-frame roller forces. Rotation and wheel contact stay in MuJoCo.
        steps = round(request['dt'] / model.dt)
        if steps not in (2, 5) or abs(request['dt'] - steps * model.dt) > 1e-8:
            raise ValueError('S1 Isaac SIM expects 20 or 50 Hz')
        state[0, :2] = torch.tensor(request['position'], device=state.device)
        state[0, 7:9] = torch.tensor(request['velocity'], device=state.device)
        body.write_root_state_to_sim(state)
        force[0, 0, :2] = torch.tensor(request['force'], device=state.device)
        body.set_external_force_and_torque(force, torque)
        for _ in range(steps):
            body.write_data_to_sim()
            model.sim.step(render=False)
            body.update(model.dt)
        return [body.data.root_pos_w[0, :2].tolist(), body.data.root_lin_vel_w[0, :2].tolist()]
    return advance


def walk():
    sys.path.insert(0, '/microduck-isaac')
    from goal_physx import IsaacWalk
    from goal import pose
    robot = IsaacWalk(Path('/policies/velstand.onnx'), 'cpu', pose)
    robot.reset()

    def advance(twist):
        robot.step(twist)
        data = robot.r.data
        return dict(names=robot.r.joint_names, joints=data.joint_pos[0].tolist(),
                    velocities=data.joint_vel[0].tolist(), xyz=data.root_link_pos_w[0].tolist(),
                    quat=data.root_link_quat_w[0].tolist(), gyro=data.root_ang_vel_b[0].tolist())
    return advance


def main():
    from isaaclab.app import AppLauncher
    robot, = sys.argv[1:]
    sys.argv[1:] = []
    launcher = AppLauncher(headless=True)
    advance = {'s1': chassis, 'duck': walk}[robot]()
    with socket.socket(socket.AF_UNIX) as server:
        server.bind('/ipc/physics.sock')
        os.chmod('/ipc/physics.sock', 0o666)
        server.listen(1)
        server.settimeout(600)
        Path('/ipc/ready').touch()
        client, _ = server.accept()
        Path("/ipc/connected").touch()
        with client, client.makefile('rb') as stream:
            for line in stream:
                result = advance(json.loads(line))
                client.sendall((json.dumps(result, allow_nan=False) + '\n').encode())
    launcher.app.close(skip_cleanup=True)


if __name__ == '__main__':
    main()

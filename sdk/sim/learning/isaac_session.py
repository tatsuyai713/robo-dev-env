"""Single-client PhysX service for the SDK SIM launchers."""
import json
import os
from pathlib import Path
import socket
import sys


def create_s1():
    from isaaclab import sim
    sys.path.insert(0, "/s1")  # 両エンジンで共有する背景定義 s1_scene.py
    from isaac_camera import MeshRenderer
    from isaac_chassis import Chassis, MountedCamera
    from s1_world import World

    context = sim.SimulationContext(sim.SimulationCfg(dt=Chassis.dt, device="cpu"))
    scene = World(context.stage)
    robot = Chassis(context, scene.contact_ids)
    context.reset()
    mount = MountedCamera(context.stage)
    return robot, scene, mount, MeshRenderer(mount.camera)


def chassis():
    robot, scene, mount, renderer = create_s1()

    def capture(width, height, fovy):
        mount.update(robot.pose, robot.gimbal)
        renderer.set_perspective(width, height, fovy)
        return renderer.render(width, height, *scene.mesh())

    # サーバーの準備完了通知より前に Warp のカーネルをコンパイルする。
    scene.configure('arena', [])
    capture(2, 2, 58.72)

    def advance(request):
        if request['op'] == 'configure_scene':
            scene.configure(request['world'], request['objects'])
            return {'ready': True}
        if request['op'] == 'render':
            return capture(request['width'], request['height'], request['fovy'])
        if request['op'] != 'step':
            raise ValueError('Unknown S1 SIM operation')
        # 時刻の更新と同時に配置を更新する。撮影の有無や回数で世界を変更しない。
        scene.move(request['positions'])
        return robot.step(request['dt'], request['rates'], request['gimbal'])
    return advance


def walk():
    """Run one instance of the same PhysX articulation and gait controller used by duck train."""
    sys.path[:0] = ['/robot-learning/microduck', '/microduck-isaac']
    import torch
    import control
    from isaac_bodies import IsaacBodies, World

    device = torch.device('cpu')
    bodies = IsaacBodies(World(1, device), 1, device)
    zero = torch.zeros(1)
    bodies.place(zero, zero, zero)

    def advance(request):
        project = isinstance(request, dict)
        intents = bodies.intents
        if project:
            intents.look(torch.tensor([request['head']]))
            intents.open_mouth(torch.tensor([request['mouth']]))
        intents.move(torch.tensor([request['twist'] if project else request]))
        bodies.tick()
        state = bodies.state()
        data = bodies.robot.data
        links = [] if project else list(zip(bodies.robot.body_names, data.body_link_pos_w[0].tolist(),
                                             data.body_link_quat_w[0].tolist()))
        return dict(links=links, targets=bodies.previous[0].tolist(), applied=intents.twist_ema[0].tolist(),
                    names=control.JOINTS, joints=state['joint_pos'][0].tolist(),
                    velocities=state['joint_vel'][0].tolist(), fallen=state['fallen'][0].item(),
                    xyz=[state[k][0].item() for k in ('x', 'y', 'z')],
                    quat=state['quat'][0].tolist(), gyro=state['gyro'][0].tolist())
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
                if isinstance(result, bytes):
                    client.sendall(result)
                else:
                    client.sendall((json.dumps(result, allow_nan=False) + '\n').encode())
    launcher.app.close(skip_cleanup=True)


if __name__ == '__main__':
    main()

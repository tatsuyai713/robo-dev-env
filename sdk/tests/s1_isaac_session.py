"""End-to-end PhysX + camera regression. Run with ACCEPT_EULA=Y python3 sdk/tests/s1_isaac_session.py."""
import json
import os
from pathlib import Path
import socket
import sys


def exercise(sock, stream):
    import numpy as np

    def request(**fields):
        sock.sendall((json.dumps(fields) + '\n').encode())

    positions = [[.8, 0, .05]]
    request(op='configure_scene', world='ball',
            objects=[dict(id='target', type='sphere', position=positions[0], radius=.05, color=[225, 35, 35])])
    assert json.loads(stream.readline()) == {'ready': True}

    def red_area():
        request(op='render', width=1280, height=720, fovy=58.72)
        rgb = np.frombuffer(stream.read(1280*720*3), np.uint8).reshape(720, 1280, 3)
        return ((rgb[:, :, 0] > 180) & (rgb[:, :, 1] < 65)).sum()

    def move(count, rates, gimbal=(0, 0), dt=.05):
        for _ in range(count):
            request(op='step', positions=positions, dt=dt, rates=rates, gimbal=gimbal)
            out = json.loads(stream.readline())
        return out

    before = red_area()
    out = move(50, [2]*4, dt=.02)
    assert .09 < out['pose'][0] < .105 and abs(out['velocity'][0]-.1) < .001, out
    assert 0 < before < red_area()
    out = move(50, [20]*4)
    assert out['walls'] == ['east'] and abs(out['pose'][0]-1.84) < .001, out
    move(15, [-10]*4)
    move(10, [0]*4)
    out = move(20, [-4, 4, -4, 4], (20, 40))
    assert .95 < out['pose'][2] < 1.02 and out['gimbal'] == [20., 35.], out
    assert abs(out['velocity'][2]-1) < .001, out
    move(10, [0]*4)
    move(20, [4, -4, 4, -4])
    out = move(10, [0]*4)
    assert abs(out['pose'][2]) < .005, out
    out = move(45, [-20, 20, 20, -20])
    assert out['walls'] == ['north'] and abs(out['pose'][1]-1.87) < .001, out
    print('S1 Isaac camera, forward, yaw, gimbal limits, lateral and wall contacts OK')


if __name__ == '__main__':
    if sys.argv[1:] == ['--client']:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(8)
            client.connect(os.environ['ROBOT_ISAAC_SOCKET'])
            with client.makefile('rb') as reader:
                exercise(client, reader)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
        import robot_config
        robot_config.simulate('s1', 'isaac', [sys.executable, str(Path(__file__).resolve()), '--client'])

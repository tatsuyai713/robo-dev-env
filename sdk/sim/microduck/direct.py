"""Native app connected directly to the MuJoCo or Isaac runtime over JSON Lines."""
from contextlib import contextmanager
import json
import math
from pathlib import Path
import select
import socket
import tempfile
import time

from robot.microduck.bridge import SOURCE
from robot.microduck.robotd import JOINTS


@contextmanager
def direct(vx, isaac=None, *, lockstep=False):
    if isaac:
        period = .02
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(isaac)
            physics = sock.makefile('rwb')
        tick = 0

        def sample(twist):
            nonlocal tick
            physics.write((json.dumps(twist, allow_nan=False) + "\n").encode())
            physics.flush()
            data = json.loads(physics.readline())
            body["links"] = data["links"]
            tick += 1
            order = [data['names'].index(j) for j in JOINTS]
            return (tick * period, data['xyz'], data['quat'], data['gyro'],
                    [data['joints'][i] for i in order], [data['velocities'][i] for i in order])
    else:
        from robot.microduck.runtime import Microduck
        robot = Microduck(SOURCE, Path("vendor/microduck-policies/velstand.onnx"), (vx, 0., 0.))
        pos = [robot.model.joint(j).qposadr.item() for j in JOINTS]
        vel = [robot.model.joint(j).dofadr.item() for j in JOINTS]
        period = robot.period

        def sample(twist):
            robot.set_twist(twist)
            robot.step()
            data = robot.data
            return (data.time, data.xpos[robot.body].tolist(), data.xquat[robot.body].tolist(),
                    data.sensor("imu_ang_vel").data.tolist(), data.qpos[pos].tolist(), data.qvel[vel].tolist())
    body = {}

    def frames(server):
        conn, _ = server.accept()
        with conn:
            conn.settimeout(5)
            buf = b""
            hz = 0
            deadline = time.monotonic()
            twist = (vx, 0., 0.)
            last_move = None
            waiting = False
            next_sample = 0.
            while True:
                if select.select([conn], [], [], 0 if hz and not waiting else 5)[0]:
                    chunk = conn.recv(4096)
                    if not chunk:
                        return
                    buf += chunk
                    if len(buf) > 65536:
                        raise ValueError("Oversized application request")
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        msg = json.loads(line)
                        params = msg["params"]
                        if msg["method"] == "subscribe":
                            hz = int(params["hz"])
                            if not 1 <= hz <= 50:
                                raise ValueError("Expected 1–50 Hz")
                        elif msg["method"] == "move":
                            twist = tuple(params[k] for k in ("vx", "vy", "vyaw"))
                            waiting = False
                            last_move = time.monotonic()
                        else:
                            raise ValueError("Unknown method")
                elif waiting:
                    raise TimeoutError("No action for the current SIM frame")
                elif not hz:
                    raise TimeoutError("Application did not subscribe")
                if not hz or waiting:
                    continue
                if last_move and time.monotonic() - last_move > .5:
                    twist = (0., 0., 0.)
                elapsed, xyz, q, gyro, joints, velocities = sample(twist)
                w, x, y, z = q
                imu = dict(quat=q, gyro=gyro)
                body.update(trunk=xyz, imu=imu)
                yaw = math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))
                state = dict(t_ns=round(elapsed*1e9), joints=joints, velocities=velocities, imu=imu,
                             odom=dict(position=xyz, yaw=yaw))
                if isaac:
                    state["links"] = body["links"]
                if elapsed + 1e-9 >= next_sample:
                    try:
                        conn.sendall((json.dumps(state, allow_nan=False) + "\n").encode())
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    waiting = lockstep
                    next_sample = max(next_sample + 1/hz, elapsed + .001)
                yield state
                deadline = max(deadline + period, time.monotonic())
                time.sleep(max(0, deadline - time.monotonic()))

    with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as server:
        path = folder + "/microduck.sock"
        server.bind(path)
        server.listen(1)
        server.settimeout(5)
        stream = frames(server)
        try:
            yield path, None, lambda: body, stream, "jsonl"
        finally:
            stream.close()
            if isaac:
                physics.close()

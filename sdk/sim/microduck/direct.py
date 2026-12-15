"""Native app connected directly to the MuJoCo/ONNX runtime over JSON Lines."""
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
from robot.microduck.runtime import Microduck


@contextmanager
def direct(vx):
    robot = Microduck(SOURCE, Path("vendor/microduck-policies/velstand.onnx"), (vx, 0., 0.))
    pos = [robot.model.joint(j).qposadr.item() for j in JOINTS]
    vel = [robot.model.joint(j).dofadr.item() for j in JOINTS]
    body = {}

    def frames(server):
        conn, _ = server.accept()
        with conn:
            conn.settimeout(5)
            buf = b""
            hz = 0
            deadline = time.monotonic()
            last_move = None
            next_sample = 0.
            while True:
                if select.select([conn], [], [], 0 if hz else 5)[0]:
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
                            robot.set_twist(tuple(params[k] for k in ("vx", "vy", "vyaw")))
                            last_move = time.monotonic()
                        else:
                            raise ValueError("Unknown method")
                elif not hz:
                    raise TimeoutError("Application did not subscribe")
                if not hz:
                    continue
                if last_move and time.monotonic() - last_move > .5:
                    robot.set_twist((0., 0., 0.))
                robot.step()
                data = robot.data
                w, x, y, z = q = data.xquat[robot.body].tolist()
                xyz = data.xpos[robot.body].tolist()
                imu = dict(quat=q, gyro=data.sensor("imu_ang_vel").data.tolist())
                body.update(trunk=xyz, imu=imu)
                yaw = math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))
                state = dict(t_ns=round(data.time*1e9), joints=data.qpos[pos].tolist(),
                             velocities=data.qvel[vel].tolist(), imu=imu,
                             odom=dict(position=xyz, yaw=yaw))
                if data.time >= next_sample:
                    try:
                        conn.sendall((json.dumps(state, allow_nan=False) + "\n").encode())
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    next_sample = max(next_sample + 1/hz, data.time + .001)
                yield state
                deadline = max(deadline + robot.period, time.monotonic())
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

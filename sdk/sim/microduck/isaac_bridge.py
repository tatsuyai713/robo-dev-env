"""Expose a single Isaac articulation to duck_bridge's state and command sockets."""
from contextlib import contextmanager, ExitStack
import json
import math
import select
import socket
import time

from robot.microduck.robotd import JOINTS


def encode(message):
    return (json.dumps(message, allow_nan=False) + "\n").encode()


def frames(server, physics, body, stack):
    clients = {}
    subscriber = None
    twist = [0.] * 3
    head = [0.] * 4
    mouth = 0.
    enabled = True
    last_move = 0.
    deadline = time.monotonic()
    tick = 0
    while True:
        ready = select.select([server, *clients], [], [], 0 if subscriber else 10)[0]
        if not ready and not subscriber:
            raise TimeoutError("duck_bridge did not subscribe")
        for client in ready:
            if client is server:
                conn, _ = server.accept()
                stack.enter_context(conn)
                conn.settimeout(5)
                clients[conn] = b""
                continue
            chunk = client.recv(8192)
            if not chunk:
                raise ConnectionError("duck_bridge disconnected")
            clients[client] += chunk
            if len(clients[client]) > 65536:
                raise ValueError("Oversized duck_bridge request")
            while b"\n" in clients[client]:
                line, clients[client] = clients[client].split(b"\n", 1)
                msg = json.loads(line)
                method, params = msg["method"], msg["params"]
                if method == "robot.subscribe":
                    subscriber = client
                elif method == "robot.move":
                    twist = [max(-v, min(v, params[k])) for k, v in
                             zip(("vx", "vy", "vyaw"), (.4, .3, 1.))]
                    last_move = time.monotonic()
                elif method == "robot.head":
                    head = [max(-1., min(1., params[k])) for k in
                            ("neck_pitch", "head_pitch", "head_yaw", "head_roll")]
                elif method == "robot.mouth":
                    mouth = max(0., min(1., params["open"]))
                elif method == "robot.enable":
                    enabled = params["on"]
                if "id" in msg:
                    reply = dict(jsonrpc="2.0", id=msg["id"])
                    if method == "robot.do":
                        reply["error"] = dict(code=-32601, message="Isaac supports walk only")
                    elif method == "robot.mode":
                        reply["result"] = {"mode": "walk"}
                    else:
                        reply["result"] = {}
                    client.sendall(encode(reply))
        if not subscriber:
            continue
        if not enabled or time.monotonic() - last_move > .3:
            twist = [0.] * 3
        physics.write(encode(dict(twist=twist, head=head, mouth=mouth)))
        physics.flush()
        data = json.loads(physics.readline())
        tick += 1
        order = [data["names"].index(name) for name in JOINTS]
        state = {k: [data[k][i] for i in order] for k in ("joints", "velocities", "targets")}
        xyz, q = data["xyz"], data["quat"]
        w, x, y, z = q
        yaw = math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))
        imu = dict(quat=q, gyro=data["gyro"])
        body.update(trunk=xyz, imu=imu, sim_time=tick*.02)
        state.update(t_ns=time.monotonic_ns(), t=body["sim_time"], imu=imu, policy="velstand",
                     odom=dict(position=xyz, yaw=yaw), move=dict(requested=twist, applied=data["applied"]),
                     safety=dict(fallen=data["fallen"], limp=not enabled, picked_up=False))
        subscriber.sendall(encode(dict(jsonrpc="2.0", method="robot.state", params=state)))
        yield state
        deadline = max(deadline + .02, time.monotonic())
        time.sleep(max(0, deadline - time.monotonic()))


@contextmanager
def isaac_bridge(folder, endpoint):
    path = folder + "/robotd.sock"
    body = {}
    with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client, ExitStack() as stack:
        client.settimeout(15)
        client.connect(endpoint)
        server.bind(path)
        server.listen(2)
        with client.makefile("rwb") as physics:
            yield path, None, lambda: body, frames(server, physics, body, stack), "robotd"

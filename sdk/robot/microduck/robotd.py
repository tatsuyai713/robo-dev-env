"""Read-only robotd IPC client shared by physical robots and MuJoCo."""
import json
import socket
from contextlib import contextmanager

JOINTS = ("left_hip_yaw left_hip_roll left_hip_pitch left_knee left_ankle "
          "neck_pitch head_pitch head_yaw head_roll mouth "
          "right_hip_yaw right_hip_roll right_hip_pitch right_knee right_ankle").split()


@contextmanager
def states(path):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(str(path))
        sock.sendall(b'{"jsonrpc":"2.0","id":1,"method":"robot.subscribe","params":{"hz":50}}\n')
        with sock.makefile("rb") as stream:
            yield notifications(stream)


def notifications(stream):
    while line := stream.readline(1048576):
        msg = json.loads(line)
        if "error" in msg:
            raise RuntimeError(msg["error"])
        if msg.get("method") == "robot.state":
            state = msg["params"]
            for field in ("joints", "velocities", "currents_ma", "targets"):
                if field in ("velocities", "currents_ma") and not state.get(field):
                    continue
                if len(state[field]) != len(JOINTS):
                    raise ValueError(f"Unexpected robotd joint layout in {field}")
            yield state
    raise ConnectionError("robotd closed the subscription")

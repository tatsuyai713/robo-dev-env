"""Read-only robotd IPC client shared by physical robots and MuJoCo."""
import json
import socket
import sys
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


def finite_number(value):
    return type(value) in (int, float) and -sys.float_info.max <= value <= sys.float_info.max


def check_vector(values, field, size):
    if not isinstance(values, list) or len(values) != size or not all(map(finite_number, values)):
        raise ValueError(f"Expected {size} finite robotd values in {field}")


def notifications(stream):
    while line := stream.readline(1048576):
        if line[-1:] not in (b"\n", "\n"):
            raise ValueError("Incomplete or oversized robotd frame")
        msg = json.loads(line)
        if not isinstance(msg, dict):
            raise ValueError("Expected robotd message object")
        if "error" in msg:
            raise RuntimeError(msg["error"])
        if msg.get("method") == "robot.state":
            state = msg.get("params")
            if not isinstance(state, dict):
                raise ValueError("Expected robotd state object")
            for field in ("joints", "targets", "velocities", "currents_ma"):
                values = state.get(field)
                if field in ("velocities", "currents_ma") and (field not in state or values == []):
                    continue
                check_vector(values, field, len(JOINTS))
            if "odom" in state:
                odom = state["odom"]
                if not isinstance(odom, dict) or not finite_number(odom.get("yaw")):
                    raise ValueError("Invalid robotd odometry yaw")
                check_vector(odom.get("position"), "odom.position", 3)
            imu = state.get("imu")
            if imu is not None:
                if not isinstance(imu, dict):
                    raise ValueError("Expected robotd IMU object")
                check_vector(imu.get("quat"), "imu.quat", 4)
                check_vector(imu.get("gyro"), "imu.gyro", 3)
            yield state
    raise ConnectionError("robotd closed the subscription")

"""Exercise both duck_bridge sockets against a deterministic Isaac session stub."""
from contextlib import ExitStack
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sim.microduck.isaac_bridge import JOINTS, encode, frames


class IsaacBridgeTest(unittest.TestCase):
    def test_command_and_state(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            def unix():
                return stack.enter_context(socket.socket(socket.AF_UNIX))

            server, state, commands = unix(), unix(), unix()
            path = folder + "/robotd.sock"
            server.bind(path)
            server.listen(2)
            state.connect(path)
            commands.connect(path)
            state.settimeout(2)
            state.sendall(encode(dict(method="robot.subscribe", params={"hz": 50})))
            commands.sendall(encode(dict(method="robot.move", params=dict(vx=1., vy=0., vyaw=0.)))
                             + encode(dict(method="robot.mouth", params={"open": .8})))
            joints = list(range(len(JOINTS)))
            sample = dict(names=JOINTS[::-1], xyz=[1., 2., .125], quat=[1., 0., 0., 0.], gyro=[0.]*3,
                          joints=joints, velocities=joints, targets=joints, applied=[.08, 0., 0.], fallen=False)

            class Physics(io.BytesIO):
                def readline(self):
                    return encode(sample)

            physics, body = Physics(), {}
            stream = frames(server, physics, body, stack)
            next(stream)
            # Queue the control connection before the second tick even if accept staggered.
            next(stream)
            request = json.loads(physics.getvalue().splitlines()[-1])
            self.assertEqual(request["twist"], [.4, 0., 0.])
            self.assertEqual(request["mouth"], .8)
            with state.makefile("rb") as reader:
                notification = json.loads(reader.readline())
            self.assertEqual(notification["method"], "robot.state")
            self.assertEqual(notification["params"]["joints"], joints[::-1])
            self.assertEqual(body["sim_time"], .04)
            self.assertEqual(body["trunk"], sample["xyz"])

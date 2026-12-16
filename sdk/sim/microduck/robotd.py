"""Run the upstream MuJoCo body and robotd in a private simulation namespace."""
from contextlib import contextmanager, nullcontext
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from robot.microduck.bridge import SCENE, SOURCE


@contextmanager
def process(command, **env):
    proc = subprocess.Popen(command, env={**os.environ, **env}, start_new_session=True)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def ready(proc, address):
    for _ in range(200):
        if proc.poll() is not None:
            raise RuntimeError(f"{proc.args} exited with {proc.returncode}")
        try:
            with socket.socket(socket.AF_UNIX if isinstance(address, str) else socket.AF_INET) as s:
                s.connect(address)
                return
        except (FileNotFoundError, ConnectionRefusedError):
            time.sleep(.1)
    raise TimeoutError(address)


@contextmanager
def simulator(folder=None, before_enable=None):
    """robotd --sim on FOLDER/robotd.sock, enabled. A given folder lets a client
    such as duck_bridge be started before the socket exists. before_enable(path)
    runs once robotd listens, e.g. to wait until that client streams."""
    ort = next(Path(sys.prefix).glob("lib/python*/site-packages/onnxruntime/capi/libonnxruntime.so*"))
    with (nullcontext(folder) if folder else TemporaryDirectory(prefix="duck-")) as folder, process(
        [sys.executable, "-m", "mjlab_microduck.sim.body_server", "--headless",
         "--scene", str(SCENE), "--keyframe", "SIT"],
        PYTHONPATH=str(SOURCE / "src")) as body:
        ready(body, ("127.0.0.1", 7801))
        path = folder + "/robotd.sock"
        with process(["robotd", "--sim", "127.0.0.1:7801", "--params", "config/robotd.toml",
                      "--socket", path], ORT_DYLIB_PATH=str(ort), DUCK_RUNTIME_DIR=folder,
                     DUCK_IDENTITY="duck-a") as daemon:
            ready(daemon, path)
            with socket.socket(socket.AF_UNIX) as control:
                control.settimeout(5)
                control.connect(path)
                with control.makefile("rb") as stream:
                    def request(method, **params):
                        packet = dict(jsonrpc="2.0", id=1, method=method, params=params)
                        control.sendall(json.dumps(packet).encode() + b"\n")
                        reply = json.loads(stream.readline())
                        if "error" in reply or reply["result"].get("accepted") is False:
                            raise RuntimeError(reply)
                    if before_enable:
                        before_enable(path)
                    request("robot.enable", on=True)
                    yield path, request


@contextmanager
def ground_truth():
    """Query the official body's independent pose, never the daemon's odometry."""
    with socket.create_connection(("127.0.0.1", 7801), timeout=2) as sock, sock.makefile("rb") as stream:
        def exchange(op, **fields):
            sock.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\n")
            return json.loads(stream.readline())
        exchange("hello", protocol=1, joints=15)
        yield lambda: exchange("read")

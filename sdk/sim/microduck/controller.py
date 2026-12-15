"""Run a built Microduck controller for one SIL session."""
from contextlib import contextmanager
from hashlib import file_digest
from pathlib import Path
import select
import shutil
import subprocess
import tempfile

import numpy as np


@contextmanager
def controller(binary):
    with tempfile.TemporaryDirectory() as directory:
        # Snapshot once so a concurrent build cannot change the weights or code.
        program = Path(directory) / "worker"
        shutil.copy(binary, program)
        with program.open("rb") as f:
            digest = file_digest(f, "sha256").hexdigest()
        weights = Path(directory) / "policy.onnx"
        with weights.open("wb") as out:
            subprocess.run([program, "--weights"], stdout=out, check=True, timeout=10)
        if not weights.stat().st_size:
            raise ValueError("Expected a Microduck SDK executable with embedded weights")
        with subprocess.Popen([program], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as process:
            tick = 0

            def step(obs, prediction):
                nonlocal tick
                tick += 1
                values = np.concatenate((obs, prediction)).tolist()
                process.stdin.write(f"{tick} " + " ".join(map(str, values)) + "\n")
                process.stdin.flush()
                if not select.select([process.stdout], [], [], 2)[0]:
                    raise TimeoutError(f"Microduck controller timed out at tick {tick}")
                reply = process.stdout.readline().split()
                if len(reply) != 15 or int(reply[0]) != tick:
                    raise RuntimeError(f"Invalid controller reply at tick {tick}")
                return np.asarray(reply[1:], dtype=np.float32)

            try:
                yield weights, digest, step
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    process.kill()

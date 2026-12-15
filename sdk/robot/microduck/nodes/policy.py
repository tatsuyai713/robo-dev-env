#!/usr/bin/env python3
"""Feed-forward Microduck ONNX policy. The child owns the LWRCL endpoints."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

import numpy as np
import onnxruntime as ort


class Policy:
    def __init__(self, path):
        self.sha = hashlib.sha256(path.read_bytes()).hexdigest()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        inp, = self.session.get_inputs()
        out, = self.session.get_outputs()
        self.layout = {(61, 14): "legacy", (65, 15): "mouth-v1"}.get((inp.shape[-1], out.shape[-1]))
        self.meta = self.session.get_modelmeta().custom_metadata_map
        if (not self.layout or self.meta.get("layout", self.layout) != self.layout
                or inp.shape[0] != 1 or out.shape[0] != 1 or len(inp.shape) != 2 or len(out.shape) != 2
                or inp.type != "tensor(float)" or out.type != "tensor(float)"):
            raise ValueError("Expected float32 [1,61] -> [1,14] or [1,65] -> [1,15]")
        self.mouth = self.meta.get("mouth", "robot")
        if self.mouth not in ("robot", "policy") or (self.layout == "legacy" and self.mouth != "robot"):
            raise ValueError("Invalid mouth ownership")
        self.input = inp.name
        self.idx = [i for i in range(15) if i != 9 or self.layout != "legacy"]
        self.last = np.zeros(len(self.idx), dtype=np.float32)
        self.scale = np.array(self.meta.get("action_scale", "1").split(","), dtype=np.float32)
        if self.scale.size not in (1, len(self.idx)) or not np.all(np.isfinite(self.scale) & (self.scale > 0)):
            raise ValueError("Invalid action scale")
        self.session.run(None, {inp.name: np.zeros(inp.shape, dtype=np.float32)})

    def step(self, s):
        start = time.monotonic_ns()
        home = np.asarray(s["home"], dtype=np.float32)
        if "joint_names" in self.meta and self.meta["joint_names"].split(",") != [s["names"][i] for i in self.idx]:
            raise ValueError("Unexpected joint order")
        if "default_joint_pos" in self.meta:
            ref = np.asarray(self.meta["default_joint_pos"].split(","), dtype=np.float32)
            if ref.shape != self.last.shape or not np.allclose(ref, home[self.idx], atol=.001):
                raise ValueError("Unexpected model home pose")
        mouth = -np.pi / 36
        obs = np.concatenate((s["imu"]["gyro"], s["imu"]["gravity"],
                              (np.asarray(s["joints"]) - home)[self.idx],
                              np.asarray(s["velocities"])[self.idx], self.last,
                              s["command"], np.zeros(10), [] if self.layout == "legacy" else [mouth]))
        if not np.isfinite(obs).all():
            raise ValueError("Non-finite observation")
        action = self.session.run(None, {self.input: obs[None, :].astype(np.float32)})[0][0]
        if not np.isfinite(action).all():
            raise ValueError("Non-finite action")
        if self.layout == "mouth-v1" and self.mouth == "robot":
            action[9] = mouth / self.scale[-1 if self.scale.size == 1 else 9]
        self.last = action.copy()
        targets = home.copy()
        if self.layout == "legacy":
            targets[9] = mouth
        targets[self.idx] += self.scale * action
        return dict(policy_sha256=self.sha, layout=self.layout, observation=obs.tolist(),
                    action=action.tolist(), targets=targets.tolist(), policy_ns=time.monotonic_ns()-start)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--nodes", type=Path, default=Path(__file__).with_name("duck_nodes_zenoh" if __file__.endswith("_zenoh") else "duck_nodes"))
    parser.add_argument("--steps", type=int, default=0)
    parser.add_argument("--sim", action="store_true")
    args = parser.parse_args()
    policy = Policy(args.model)
    with subprocess.Popen([str(args.nodes.resolve()), "policy", *(["--sim"] if args.sim else []), "--steps", str(args.steps)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        try:
            for line in child.stdout:
                result = policy.step(json.loads(line))
                print(json.dumps(result, allow_nan=False), file=child.stdin, flush=True)
        finally:
            child.stdin.close()
        if child.wait():
            raise SystemExit("LWRCL policy node stopped with error")


if __name__ == "__main__":
    main()

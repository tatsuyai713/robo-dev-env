#!/usr/bin/env python3
"""Feed-forward Microduck ONNX policy. The child owns the LWRCL endpoints."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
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
        self.tick = 0
        if self.layout == "mouth-v1" and self.meta.get("layout") == "rhythm-v1":
            self.layout = "rhythm-v1"
            self.period = int(self.meta["period_ticks"])
            if self.period < 2:
                raise ValueError("Invalid period")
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
        if self.layout == "rhythm-v1":
            # 学習時と同じ 50 Hz の位相を予約領域に置く。旧モデルの入力は変えない。
            phase = 2*np.pi*self.tick/self.period
            ramp = min(1., max(0., (self.tick-8)/12))
            obs[54:56] = [ramp*np.sin(phase), ramp*np.cos(phase)]
        if not np.isfinite(obs).all():
            raise ValueError("Non-finite observation")
        action = self.session.run(None, {self.input: obs[None, :].astype(np.float32)})[0][0]
        if not np.isfinite(action).all():
            raise ValueError("Non-finite action")
        if self.layout != "legacy" and self.mouth == "robot":
            action[9] = mouth / self.scale[-1 if self.scale.size == 1 else 9]
        self.tick += 1
        self.last = action.copy()
        targets = home.copy()
        if self.layout == "legacy":
            targets[9] = mouth
        targets[self.idx] += self.scale * action
        return dict(policy_sha256=self.sha, layout=self.layout, observation=obs.tolist(),
                    action=action.tolist(), targets=targets.tolist(), policy_ns=time.monotonic_ns()-start)


def shadow(policy, lines):
    """保存済みのセンサー標本を順に推論する。通信ノードやサーボは開かない。"""
    count = 0
    for line in lines:
        sample = json.loads(line)
        if sample.get("topic", "microduck/control/sample") != "microduck/control/sample":
            continue
        if not sample.get("ready", True):
            continue
        # duck_nodes record の標本には、通常は制御ノードで補う基準姿勢と指令がない。
        # 指令の記録がない区間は停止指令として扱い、推論に使った値を出力する。
        if "home" not in sample:
            sample["home"] = [float(x) for x in policy.meta["default_joint_pos"].split(",")]
        sample.setdefault("command", [0., 0., 0.])
        yield dict(seq=sample.get("seq", count), command=sample["command"], **policy.step(sample))
        count += 1
    if not count:
        raise ValueError("No ready sensor samples")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--nodes", type=Path, default=Path(__file__).with_name("duck_nodes_zenoh" if __file__.endswith("_zenoh") else "duck_nodes"))
    parser.add_argument("--steps", type=int, default=0)
    parser.add_argument("--sim", action="store_true")
    parser.add_argument("--shadow", action="store_true", help="Replay JSONL from stdin without starting nodes")
    parser.add_argument("--compare", type=Path, help="Check shadow targets against trajectory.csv")
    args = parser.parse_args()
    if args.compare and not args.shadow:
        parser.error("--compare requires --shadow")
    policy = Policy(args.model)
    if args.shadow:
        results = shadow(policy, sys.stdin)
        if args.compare:
            # 前回出力も含む全時刻を照合する。記録の欠落や余分な標本を許容しない。
            expected = np.genfromtxt(args.compare, delimiter=",", names=True, ndmin=1)
            names = policy.meta["joint_names"].split(",")
            targets = np.column_stack([expected[name] for name in names])
            actual = np.array([result["targets"] for result in results])
            if targets.shape != actual.shape or not np.allclose(targets, actual, atol=1e-5, rtol=0):
                raise SystemExit("ONNX targets differ from the recorded trajectory")
            print(json.dumps(dict(frames=len(actual), max_error_rad=float(np.abs(actual-targets).max()))))
        else:
            for result in results:
                print(json.dumps(result, allow_nan=False), flush=True)
        return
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

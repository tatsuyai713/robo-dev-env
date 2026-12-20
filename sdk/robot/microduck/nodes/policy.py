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
    def __init__(self, path, hold_heading=False):
        self.sha = hashlib.sha256(path.read_bytes()).hexdigest()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        self.session = ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])
        inputs = {x.name: x for x in self.session.get_inputs()}
        outputs = {x.name: x for x in self.session.get_outputs()}
        self.state = {}
        self.outputs = None
        if len(inputs) == len(outputs) == 1:
            inp, = inputs.values()
            out, = outputs.values()
        elif set(inputs) == {"obs", "h_in", "c_in"} and set(outputs) == {"actions", "h_out", "c_out"}:
            # 純正 robotd と同様、試行ごとに状態を初期化し、出力を次回の入力に戻す。
            inp, out = inputs["obs"], outputs["actions"]
            self.outputs = ["actions", "h_out", "c_out"]
            shape = inputs["h_in"].shape
            if (len(shape) != 3 or shape[1] != 1 or not all(isinstance(d, int) and d > 0 for d in shape)
                    or shape[0]*shape[2] > 1048576 or any(
                        item.shape != shape or item.type != "tensor(float)"
                        for item in (inputs["c_in"], inputs["h_in"], outputs["h_out"], outputs["c_out"]))):
                raise ValueError("Invalid recurrent state")
            self.state = {k: np.zeros(shape, np.float32) for k in ("h_in", "c_in")}
        else:
            raise ValueError("Unexpected ONNX inputs/outputs")
        self.layout = {(61, 14): "legacy", (65, 15): "mouth-v1"}.get((inp.shape[-1], out.shape[-1]))
        self.meta = self.session.get_modelmeta().custom_metadata_map
        self.tick = 0
        self.hold_heading = hold_heading
        self.heading = None
        if (inp.shape, out.shape) == ([1, 39], [1, 15]) and self.meta.get("layout") == "seated-v1":
            self.layout = "seated-v1"
            self.sit = np.array(json.loads(self.meta["sit"]), dtype=float)
            self.limits = np.array(json.loads(self.meta["limits"]), dtype=float)
            self.prior = None
            if "prior" in self.meta:
                self.prior = np.array(json.loads(self.meta["prior"]), dtype=float)
                if self.prior.shape != (25,) or not np.isfinite(self.prior).all():
                    raise ValueError("Invalid joint prior")
            if (self.sit.shape != (15,) or self.limits.shape != (15,) or not np.isfinite(self.sit).all()
                    or not np.isfinite(self.limits).all() or not (self.limits > 0).all()):
                raise ValueError("Invalid seated pose or limits")
        if self.layout == "mouth-v1" and self.meta.get("layout") in ("rhythm-v1", "timed-v1"):
            self.layout = self.meta["layout"]
            self.delay = int(self.meta["delay_ticks"]) if self.layout == "timed-v1" else 0
            self.period = int(self.meta["period_ticks"])
            if self.period < 2:
                raise ValueError("Invalid period")
        if (not self.layout or self.meta.get("layout", self.layout) != self.layout
                or inp.shape[0] != 1 or out.shape[0] != 1 or len(inp.shape) != 2 or len(out.shape) != 2
                or inp.type != "tensor(float)" or out.type != "tensor(float)"):
            raise ValueError("Expected seated-v1 [1,39] -> [1,15], float32 [1,61] -> [1,14] or [1,65] -> [1,15]")
        self.mouth = self.meta.get("mouth", "robot")
        if self.mouth not in ("robot", "policy") or (self.layout == "legacy" and self.mouth != "robot"):
            raise ValueError("Invalid mouth ownership")
        self.input = inp.name
        self.idx = [i for i in range(15) if i != 9 or self.layout != "legacy"]
        self.last = np.zeros(len(self.idx), dtype=np.float32)
        self.scale = np.array(self.meta.get("action_scale", "1").split(","), dtype=np.float32)
        if self.scale.size not in (1, len(self.idx)) or not np.all(np.isfinite(self.scale) & (self.scale > 0)):
            raise ValueError("Invalid action scale")
        if self.state and "period_ticks" in self.meta:
            self.period = int(self.meta["period_ticks"])
        self.session.run(self.outputs, {inp.name: np.zeros(inp.shape, dtype=np.float32), **self.state})

    def seated_targets(self, s, action):
        # 座位方策は直前の補正角を履歴に使う。機体の HOME は起立姿勢なので加算しない。
        base = self.sit.copy()
        if self.prior is not None:
            # 旧教材の基準運動も ONNX 内のデータだけで復元する。外部の NPY は不要。
            mid, end, sine, cosine = self.prior[:20].reshape(4, 5)
            t = self.tick*.02
            first, second = min(t/.24, 1), np.clip((t-.24)/.32, 0, 1)
            pose = base[:5] + (first-second)*mid + second*end
            phase = (t-.8)*(2*np.pi/.44)
            swing = np.clip((t-.8)/.2, 0, 1)*(sine*np.sin(phase)+cosine*np.cos(phase))
            for sign, offset in ((1, 0), (-1, 10)):
                base[offset:offset+5] = np.clip(sign*pose+swing, -self.limits[:5], self.limits[:5])
            pitch, rate = 2*s["imu"]["quat"][2], s["imu"]["gyro"][1]
            a, b, c, ref, d = self.prior[20:]
            for correction in (np.clip(a*pitch+b*rate, -.45, .45)*np.clip((self.tick-25)/10, 0, 1),
                               np.clip(c*(pitch-ref)+d*rate, -.2, .2)*np.clip((self.tick-80)/25, 0, 1)):
                base[[4, 14]] = np.clip(base[[4, 14]] + [correction, -correction], -self.limits[4], self.limits[4])
        return np.clip(base+action, -self.limits, self.limits)

    def reset(self):
        """新しい試行の先頭で前回の姿勢制御と位相の履歴を消す。"""
        self.tick = 0
        self.heading = None
        self.last.fill(0)
        for value in self.state.values():
            value.fill(0)

    def step(self, s, controller=None):
        start = time.monotonic_ns()
        home = np.asarray(s["home"], dtype=np.float32)
        if "joint_names" in self.meta and self.meta["joint_names"].split(",") != [s["names"][i] for i in self.idx]:
            raise ValueError("Unexpected joint order")
        if "default_joint_pos" in self.meta:
            ref = np.asarray(self.meta["default_joint_pos"].split(","), dtype=np.float32)
            if ref.shape != self.last.shape or not np.allclose(ref, home[self.idx], atol=.001):
                raise ValueError("Unexpected model home pose")
        mouth = -np.pi / 36
        command = np.asarray(s["command"], dtype=float).copy()
        if self.hold_heading:
            w, x, y, z = s["imu"]["quat"]
            yaw = np.arctan2(2*(w*z+x*y), 1-2*(y*y+z*z))
            if self.heading is None:
                self.heading = yaw
            error = self.heading-yaw
            command[2] = np.clip(4*np.arctan2(np.sin(error), np.cos(error)), -.3, .3)
        if self.layout == "seated-v1":
            phase = self.tick*(2*np.pi/22)
            obs = np.r_[command[0]*10, s["imu"]["quat"], s["imu"]["gyro"][1]*.1,
                        min(self.tick/40, 1), np.sin(phase), np.cos(phase),
                        np.asarray(s["joints"])-self.sit, self.last]
        else:
            obs = np.concatenate((s["imu"]["gyro"], s["imu"]["gravity"],
                                  (np.asarray(s["joints"]) - home)[self.idx],
                                  np.asarray(s["velocities"])[self.idx], self.last,
                                  command, np.zeros(10), [] if self.layout == "legacy" else [mouth]))
        if self.layout in ("rhythm-v1", "timed-v1"):
            # 学習時と同じ 50 Hz の位相を予約領域に置く。旧モデルの入力は変えない。
            if self.layout == "timed-v1":
                obs[56] = self.tick
            elapsed = self.tick-self.delay
            phase = 2*np.pi*elapsed/self.period
            ramp = min(1., max(0., (elapsed-8)/12))
            obs[54:56] = [ramp*np.sin(phase), ramp*np.cos(phase)]
        if not np.isfinite(obs).all():
            raise ValueError("Non-finite observation")
        values = self.session.run(self.outputs, {self.input: obs[None, :].astype(np.float32), **self.state})
        action = values[0][0]
        if any(not np.isfinite(value).all() for value in values[1:]):
            raise ValueError("Non-finite recurrent state")
        # SDK の外部制御プログラムがあれば、その出力を次周期の履歴にも反映する。
        if controller is not None:
            action = np.asarray(controller(obs.astype(np.float32), action), dtype=np.float32)
            if action.shape != self.last.shape:
                raise ValueError("Unexpected controller output shape")
        if not np.isfinite(action).all():
            raise ValueError("Non-finite action")
        if self.layout != "legacy" and self.mouth == "robot":
            action[9] = mouth / self.scale[-1 if self.scale.size == 1 else 9]
        if self.layout == "seated-v1":
            targets = self.seated_targets(s, action)
        else:
            targets = home.copy()
            if self.layout == "legacy":
                targets[9] = mouth
            targets[self.idx] += self.scale * action
        if not np.isfinite(targets).all():
            raise ValueError("Non-finite targets")
        if self.state:
            self.state = dict(h_in=values[1], c_in=values[2])
        self.tick += 1
        self.last = action.copy()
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
            home = [float(x) for x in policy.meta["default_joint_pos"].split(",")]
            if policy.layout == "legacy" and len(home) == 14:
                home.insert(9, 0.)  # 旧形式のモデルは口の関節を含まない。
            sample["home"] = home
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
    parser.add_argument("--hold-heading", action="store_true", help="Correct yaw using the initial IMU heading")
    parser.add_argument("--shadow", action="store_true", help="Replay JSONL from stdin without starting nodes")
    parser.add_argument("--compare", type=Path, help="Check shadow targets against trajectory.csv")
    args = parser.parse_args()
    if args.compare and not args.shadow:
        parser.error("--compare requires --shadow")
    policy = Policy(args.model, hold_heading=args.hold_heading)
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

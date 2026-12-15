#!/usr/bin/env python3
"""Offline ROS 2 API inventory. Parse declarations without loading ROS or the SDK."""
import argparse
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "dev-env/artifacts/robomaster_ros-reference"
# Explicit scope prevents importing the Wi-Fi SDK submodule, tools or mixed teleop.
MODULES = set("arm battery camera chassis gripper led pwm sbus sensor_adapter servo speaker tof uart vision".split())
NODES = set("client decompress_h264 display_battery play_audio play_audio_opus".split())
KINDS = {"create_publisher": "publisher", "create_subscription": "subscriber",
         "create_service": "service", "ActionServer": "action"}
INTERFACES = {
    "msg": set("""AudioData AudioLevel AudioOpus CameraConfig ChassisStatus DetectedGesture
        DetectedLine DetectedMarker DetectedPerson DetectedRobot Detection GripperState H264Packet
        LEDEffect PWM RegionOfInterest SBus SensorAdapter Serial ServoCommand ServoRawState
        SpeakerCommand WheelSpeeds""".split()),
    "srv": set("GetADC GetIO GetPulse GetServoAngle".split()),
    "action": set("GripperControl Move MoveArm MoveServo PlaySound".split()),
}
SKIP_PARAMS = {"appid", "serial_number", "robot_ip", "chassis.timeout"}
NOTES = {
    "state": "制限付き S1 バックエンドでは状態更新の購読を行わない。",
    "camera/image_color/ffmpeg": "FFmpeg 用メッセージパッケージが必要。",
    "camera/camera_info": "キャリブレーション設定に依存。",
    "range_{index}": "センサー番号ごとに実行時に生成。",
    "servo_raw_state": "アームとサーボの両モジュールに宣言あり。",
    "image_h264": "カメラ側の camera/image_h264 と名前空間やリマップを照合する。",
}


def entry(path, root, module, line, kind, name, signature, returns, summary):
    return dict(layer="ROS2", module=module, api=f"{kind}:{name}", signature=signature,
                returns=returns, source=path.relative_to(root).as_posix(), line=line, summary=summary)


def interfaces(root):
    folder = root / "robomaster_msgs"
    cmake = (folder / "CMakeLists.txt").read_text()
    for kind in sorted(INTERFACES):
        for name in sorted(INTERFACES[kind]):
            rel = f"{kind}/{name}.{kind}"
            if f'"{rel}"' not in cmake:
                raise ValueError(f"Unregistered interface: {rel}")
            path = folder / rel
            sections = [[]]
            first = None
            for line, raw in enumerate(path.read_text().splitlines(), 1):
                field = " ".join(raw.split("#", 1)[0].split())
                if not field:
                    continue
                first = first or line
                if field == "---":
                    sections.append([])
                elif "=" not in field:  # constants are not payload fields
                    sections[-1].append(field)
            labels = {"msg": ["fields"], "action": ["goal", "result", "feedback"],
                      "srv": ["request", "response"]}[kind]
            if len(sections) != len(labels) or first is None:
                raise ValueError(f"Invalid interface sections: {rel}")
            parts = [f"{label}({', '.join(fields)})" for label, fields in zip(labels, sections)]
            key = f"robomaster_msgs/{kind}/{name}"
            note = {"msg": "メッセージ", "srv": "サービス", "action": "アクション"}[kind]
            yield entry(path, root, "robomaster_msgs", first, "interface", key, parts[0],
                        ", ".join(parts[1:]) or key, f"{name} の{note}定義。定数は除外。")


def key(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(item.value if isinstance(item, ast.Constant)
                       else "{" + ast.unparse(item.value) + "}" for item in node.values)
    raise ValueError(f"Unresolved name: {ast.unparse(node)}")


def declarations(root):
    folder = root / "robomaster_ros/robomaster_ros"
    registry = ast.parse((folder / "modules/__init__.py").read_text())
    assignments = [x for x in registry.body if isinstance(x, ast.Assign)
                   and ast.unparse(x.targets[0]) == "ALL_MODULE_NAMES"]
    registered = ast.literal_eval(assignments[0].value)
    if not MODULES <= registered:
        raise ValueError("Review module list against modules/__init__.py")
    constrained = next({key(k) for k in x.value.keys} for x in ast.walk(registry)
                       if isinstance(x, ast.AnnAssign) and ast.unparse(x.target) == "result")
    for module in sorted(MODULES | NODES):
        path = (folder / "modules" if module in MODULES else folder) / (module + ".py")
        tree = ast.parse(path.read_text())
        imports = {}
        defaults = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                for a in node.names:
                    imports[a.asname or a.name] = node.module + "." + a.name
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                target = ast.unparse(node.targets[0])
                if target.isupper() or target == "self._video_height":
                    defaults.setdefault(target, node.value)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = ast.unparse(node.func).split(".")[-1]
            if func not in KINDS and func not in {"declare_parameter", "rate"}:
                continue
            args = node.args
            if func in KINDS:
                kind = KINDS[func]
                if kind == "action":
                    args = args[1:]
                name = key(args[1])
                t = ast.unparse(args[0])
                t = imports.get(t, t).replace(".", "/")
                if t.startswith("robomaster_msgs/") and t.split("/")[-1] not in INTERFACES[t.split("/")[1]]:
                    continue
                suffix = "制限付き S1 では対象外。" if module in MODULES - constrained else ""
                role = {"publisher": "配信", "subscriber": "購読", "action": "アクション受付",
                        "service": "サービス受付"}[kind]
                output = {"publisher": t, "subscriber": "void", "action": t + ".Result, " + t + ".Feedback",
                          "service": t + ".Response"}[kind]
                input_type = {"publisher": "", "subscriber": t, "action": t + ".Goal",
                              "service": t + ".Request"}[kind]
                yield entry(path, root, module, node.lineno, kind, name, f"{name}({input_type})",
                            output, f"{name} を{role}。" + NOTES.get(name, "") + suffix)
                continue
            if func == "rate":
                name, default = key(args[1]) + ".rate", args[2]
                context = "utils.py の rate() で周波数を宣言。"
            else:
                name, default = key(args[0]), args[1]
                context = "ノードの宣言時既定値。起動設定で変更可能。"
            if name in SKIP_PARAMS:
                continue
            default = defaults.get(ast.unparse(default), default)
            value = ast.literal_eval(default)
            typ = type(value).__name__
            if isinstance(value, list) and value:
                typ = type(value[0]).__name__ + "[]"
            owners = sorted(MODULES) if name == "{name}.enabled" else [module]
            for owner in owners:
                param = name.replace("{name}", owner)
                note = "モジュール有効化の宣言。" if name != param else context
                if owner in MODULES - constrained:
                    note += "制限付き S1 では対象外。"
                yield entry(path, root, owner, node.lineno, "parameter", param,
                            f"{param} = {json.dumps(value, ensure_ascii=False)}", typ, note)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    rows = sorted([*declarations(args.root), *interfaces(args.root)],
                  key=lambda r: (r["module"], r["source"], r["line"], r["api"]))
    data = json.dumps(rows, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(data, encoding="utf-8")
    else:
        print(data, end="")


if __name__ == "__main__":
    main()

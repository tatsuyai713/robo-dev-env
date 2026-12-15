#!/usr/bin/env python3
"""Extract public LAB Python declarations with AST only (Python 3.10+).

Count each declaration once. Direct public reexports are noted in summaries.
Do not expand inherited members or synthesize constructors for dataclasses.
Templates are internal. No SDK code, imports or annotations are evaluated.
"""
import argparse
import ast
from collections import defaultdict
import json
from pathlib import Path
import re
import sys


DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "dev-env/artifacts/robomaster_ros-reference"
LAB = Path("robomaster_s1_wifi_sdk/LAB-SDK")
PACKAGES = ("robomaster", "robomaster_lab_sdk", "robomaster_lab_sdk/base")
MODULES = {
    "__init__", "action", "ai_module", "audio", "battery", "camera", "chassis",
    "config", "dds", "event", "exceptions", "gripper", "led", "media", "module",
    "robot", "robotic_arm", "sensor", "sensor_adaptor", "servo", "subscription",
    "uart", "util", "version", "vision",
}
# Restrict robot facade and base to ordinary session and status operations.
ROBOT_METHODS = {
    "__init__", "initialize", "close", "on", "off", "connected", "is_initialized",
    "ip", "info", "get_version", "get_battery", "get_robot_mode", "play_sound",
    "play_audio", "log",
}
OMIT = re.compile(
    r"blaster|gimbal|armor|fire|gun|shoot|attack|damage|launcher|target|hit_event|"
    r"calibration|format_sd|poweroff|upload|serial_send|(?:^|\.)Drone|Tello", re.I)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def sources(root):
    for package in PACKAGES:
        directory = root / LAB / package
        if not (directory / "__init__.py").is_file():
            raise FileNotFoundError(directory)
        for path in sorted(directory.glob("*.py")):
            if path.stem not in MODULES:
                continue
            name = package.replace("/", ".")
            if path.stem != "__init__":
                name += "." + path.stem
            yield name, path.relative_to(root).as_posix(), ast.parse(path.read_text(encoding="utf8"))


def reexports(units):
    aliases = defaultdict(set)
    for module, source, tree in units:
        if not (module.startswith("robomaster.") or source.endswith("/__init__.py")):
            continue
        package = module if source.endswith("/__init__.py") else module.rpartition(".")[0]
        for stmt in tree.body:
            if not isinstance(stmt, ast.ImportFrom) or not stmt.module or stmt.level > 1:
                continue
            origin = (package + "." if stmt.level else "") + stmt.module
            if not origin.startswith("robomaster_lab_sdk."):
                continue
            for item in stmt.names:
                alias = item.asname or item.name
                if not alias.startswith("_") and not OMIT.search(alias):
                    aliases[origin, item.name].add(module + "." + alias)
    return aliases


def details(node, owner):
    if isinstance(node, ast.ClassDef):
        bases = [ast.unparse(base) for base in node.bases]
        return "", "", "クラス" + ("（継承元 " + ", ".join(bases) + "）" if bases else "")
    kind = "関数" if not owner else "コンストラクタ" if node.name == "__init__" else "メソッド"
    for decorator in node.decorator_list:
        name = ast.unparse(decorator)
        if name == "property":
            kind = "プロパティ"
        elif name in ("classmethod", "staticmethod"):
            kind = name
    signature = "(" + ast.unparse(node.args) + ")"
    signature = re.sub(r"((?:appid|robot_ip|local_ip|password)(?:: [^,=]+)?\s*=\s*)[^,)]*",
                       r"\1...", signature, flags=re.I)
    returns = ast.unparse(node.returns) if node.returns is not None else ""
    for stmt in node.body:
        if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                and ast.unparse(stmt.value.func) == "unsupported"):
            kind += "（実装上は非対応）"
            break
        if isinstance(stmt, ast.Raise) and isinstance(stmt.exc, ast.Call):
            if ast.unparse(stmt.exc.func) in ("NotImplementedError", "UnsupportedError"):
                kind += "（実装上は非対応）"
                break
    return signature, returns, kind


def inventory(root):
    units = list(sources(root))
    aliases = reexports(units)
    for module, source, tree in units:
        for top in tree.body:
            if not isinstance(top, (*FUNCTIONS, ast.ClassDef)) or top.name.startswith("_"):
                continue
            items = [("", top)]
            if isinstance(top, ast.ClassDef):
                items.extend((top.name, n) for n in top.body if isinstance(n, FUNCTIONS))
            seen = set()
            for owner, node in items:
                if node.name.startswith("_") and node.name != "__init__":
                    continue
                if owner == "Robot" and node.name not in ROBOT_METHODS:
                    continue
                api = owner + "." + node.name if owner else node.name
                if OMIT.search(api) or api in seen:
                    continue
                seen.add(api)
                signature, returns, summary = details(node, owner)
                if OMIT.search(signature + returns):
                    continue
                names = aliases[module, top.name] if not owner else set()
                if names:
                    summary += "。別名 " + ", ".join(sorted(names))
                yield {"layer": "LAB", "module": module, "api": api, "signature": signature,
                       "returns": returns, "source": source, "line": node.lineno, "summary": summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=DEFAULT_ROOT)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    entries = list(inventory(args.root.resolve()))
    data = json.dumps(entries, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(data, encoding="utf8")
    else:
        sys.stdout.write(data)
    print(f"LAB: {len(entries)} declarations, {len({e['module'] for e in entries})} modules",
          file=sys.stderr)


if __name__ == "__main__":
    main()

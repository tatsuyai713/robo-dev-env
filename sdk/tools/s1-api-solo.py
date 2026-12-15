#!/usr/bin/env python3
"""Offline SOLO API inventory. Parse source only, never import or execute the SDK.

Count top-level public functions and classes plus explicitly defined public
methods, properties and __init__. Ignore generated/inherited methods, nested
helpers, private names, data constants and re-exports. --aliases emits public
re-exports of catalogued definitions separately. Exclude weapons and related
components, wire-level packet transmission, session manipulation, pairing
secrets, storage administration, file transfer, and power controls. Redact
identifier defaults. Signatures describe source declarations, not runtime tests.
"""
import argparse
import ast
import copy
import json
from pathlib import Path

REFERENCE = Path(__file__).resolve().parents[2] / "dev-env/artifacts/robomaster_ros-reference"
SDK = Path("robomaster_s1_wifi_sdk/SDK")
SKIP = {"blaster", "armor", "gimbal", "probe", "transport", "qr"}
SKIP_NAMES = {
    "FtpConnection", "build_qrcode_string", "format_sd_card", "poweroff",
    "send_duss", "send_control_payload", "set_control_payload", "set_control_action",
    "queue_control_sequence", "pulse_control_payload", "reset_control_state",
    "send_named_action", "open_udp", "normalize_appid", "build_chassis_velocity_payload",
}
DEFS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def include(name):
    return ((not name.startswith("_") or name == "__init__") and name not in SKIP_NAMES
            and not any(k in name.lower() for k in ("fire", "gun", "gimbal", "blaster", "armor")))


def describe(node, owner):
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(map(ast.unparse, node.bases))
        return f"({bases})" if bases else "", "", "クラス" if not bases else "派生クラス"
    args = copy.deepcopy(node.args)
    for arg, default in zip(reversed(args.posonlyargs + args.args), reversed(args.defaults)):
        if arg.arg in {"appid", "password", "token"}:
            args.defaults[args.defaults.index(default)] = ast.Constant(value=Ellipsis)
    kind = "メソッド" if owner else "関数"
    if node.name == "__init__":
        kind = "初期化"
    if any(ast.unparse(x) == "property" for x in node.decorator_list):
        kind = "読み取りプロパティ"
    if any(isinstance(x, ast.Raise) and isinstance(x.exc, ast.Call)
           and ast.unparse(x.exc.func) == "NotImplementedError" for x in node.body):
        kind += "（未実装）"
    return "(" + ast.unparse(args) + ")", ast.unparse(node.returns) if node.returns else "", kind


def collect(root):
    definitions, aliases = {}, {}
    for package in ("robomaster", "robomaster_s1_sdk"):
        folder = root / SDK / package
        if not (folder / "__init__.py").is_file():
            raise FileNotFoundError(folder)
        for path in sorted(folder.rglob("*.py")):
            if path.stem in SKIP or (path.stem.startswith("_") and path.stem != "__init__"):
                continue
            source = path.relative_to(root).as_posix()
            module = ".".join(path.relative_to(root / SDK).with_suffix("").parts).removesuffix(".__init__")
            tree = ast.parse(path.read_bytes(), filename=source)
            exports = None
            for n in tree.body:
                if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "__all__":
                    exports = set(ast.literal_eval(n.value))

            def record(node, owner=""):
                if not isinstance(node, DEFS) or not include(node.name):
                    return
                api = owner + node.name
                signature, returns, summary = describe(node, owner)
                doc = ast.get_docstring(node)
                if doc and not any(x in doc.lower() for x in ("gun", "fire", "blaster", "gimbal", "armor")):
                    summary += " / " + doc.splitlines()[0]
                definitions[module + "." + api] = dict(
                    layer="SOLO", module=module, api=api, signature=signature, returns=returns,
                    source=source, line=node.lineno, summary=summary)
                if isinstance(node, ast.ClassDef):
                    for child in node.body:
                        record(child, api + ".")

            for n in tree.body:
                record(n)
                names = {}
                if isinstance(n, ast.ImportFrom) and n.module:
                    base = package + "." + n.module if n.level else n.module
                    names = {a.asname or a.name: base + "." + a.name for a in n.names}
                elif isinstance(n, ast.Assign) and isinstance(n.value, ast.Name):
                    names = {a.id: module + "." + n.value.id for a in n.targets if isinstance(a, ast.Name)}
                for name, target in names.items():
                    if include(name) and (exports is None or name in exports):
                        aliases[module + "." + name] = (target, source, n.lineno)
    refs = []
    for name, (target, source, line) in aliases.items():
        visited = set()
        while target in aliases and target not in visited:
            visited.add(target)
            target = aliases[target][0]
        if target in definitions and name not in definitions:
            refs.append(dict(alias=name, target=target, source=source, line=line))
    return list(definitions.values()), refs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=REFERENCE)
    parser.add_argument("--aliases", action="store_true")
    parser.add_argument("-o", "--output", type=Path)
    opts = parser.parse_args()
    rows, refs = collect(opts.root)
    output = json.dumps(refs if opts.aliases else rows, ensure_ascii=False, indent=2)
    if opts.output:
        opts.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)

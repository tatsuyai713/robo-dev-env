"""Validate installed KDE shortcuts as the logged-in user, without executing actions."""
from configparser import ConfigParser
from pathlib import Path
import json
import os
import shlex
import shutil
import subprocess

from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QApplication

app = QApplication([])
desktop = Path.home() / "Desktop"
expected = {"home", "trash"}
expected.update("container-" + key for key in ("commit", "flatten", "stop", "usb"))
expected.update("robot-" + key for key in (
    "chrome", "containers", "isaac", "lichtblick", "mcap-navigator",
    "microduck", "robotd", "artifacts", "workspace-folder", "workspace"))
microduck = {"robot-"+s for s in ("microduck", "robotd", "isaac", "microduck-live", "microduck-mcap")}
s1 = {"robot-s1-"+s for s in ("sim", "record", "live", "mcap", "tour")}
expected.update(microduck | s1)
errors = []


def check(condition, reason):
    if not condition:
        errors.append(reason)


for name in sorted(expected):
    folder = "Microduck" if name in microduck else "RoboMaster S1" if name in s1 else ""
    path = desktop / folder / (name + ".desktop")
    if name.startswith("container-"):
        path = desktop / "Container Tools" / path.name
    if folder:
        check(not (desktop / path.name).exists(), f"Duplicate launcher {name}")
        path = Path("/robo-dev-env/dev-env/containers/webtop/files") / path.name
    config = ConfigParser(interpolation=None, strict=True)
    config.read(path)
    if "Desktop Entry" not in config:
        errors.append(f"Missing {path}")
        continue
    item = config["Desktop Entry"]
    if folder:
        shortcut = desktop / folder / (item["Name"] + ".robot")
        check(shortcut.is_file() and not shortcut.is_symlink(), f"Missing shortcut {shortcut}")
        mime = subprocess.check_output(["kmimetypefinder5", str(shortcut)], text=True).strip() if shortcut.is_file() else ""
        check(mime == "application/x-" + name, f"Wrong file association for {shortcut}: {mime}")
        if mime:
            handler = subprocess.check_output(["xdg-mime", "query", "default", mime], text=True).strip()
            check(handler == "robot-workspace-open.desktop", f"Wrong handler for {shortcut}: {handler}")
    else:
        check(os.access(path, os.X_OK), f"{path} is not executable")
    icon = item["Icon"]
    check(Path(icon).is_file() if icon.startswith("/") else QIcon.hasThemeIcon(icon),
          f"{name}: missing icon {icon}")
    if item["Type"] == "Application":
        command = shlex.split(item["Exec"])
        check(shutil.which(command[0]), f"{name}: missing {command[0]}")
        for arg in command:
            if arg.startswith("/"):
                check(os.access(arg, os.X_OK), f"{name}: cannot run {arg}")
    else:
        check(item["URL"] in ("trash:/", Path.home().as_uri()), f"{name}: invalid link")
    print(name, item.get("Exec", item.get("URL")))
for cmd in ("/sdk/duck", "/sdk/s1", "konsole", "kate", "kdialog", "dolphin", "docker", "kioclient5", "flock",
            "/opt/container-tools/bin/docker-squash", "/opt/sim/bin/python"):
    check(shutil.which(cmd), f"Missing {cmd}")
repo = Path("/robo-dev-env")
for folder, alias in (("dev-env", "/robo-dev-env/dev-env"), ("sdk", "/sdk"), ("samples", "/samples")):
    path = repo / folder
    check(path.is_dir() and path.samefile(alias), f"Incorrect VS Code mount {path}")
tasks = json.loads((repo / ".vscode/tasks.json").read_text())
check(tasks.get("tasks"), "Missing VS Code tasks")
for path in ("/robo-dev-env/docs/MD/User/README.md", "/sdk/tools/robot_control.py", "/robo-dev-env/dev-env/scripts/workspace",
             "/usr/local/lib/docker-flatten-lib.sh", "/robo-dev-env/dev-env/compose.yaml", Path.home() / "host_home", "/host_home"):
    check(Path(path).exists(), f"Missing {path}")
check(any(os.access(p, os.X_OK) for p in Path("/robo-dev-env/dev-env/artifacts/bin/microduck").glob("*")),
      "Missing microduck program. Run /sdk/build defaults.")
if errors:
    raise SystemExit("\n".join(errors))
subprocess.run(["bash", "-ec", "source /usr/local/lib/desktop-target.sh"], check=True)
print(f"Validated {len(expected)} KDE entries and desktop container identity.")

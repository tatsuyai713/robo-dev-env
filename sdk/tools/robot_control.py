"""KDE control center for the local robot-dev-env Compose project."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PyQt5 import QtWidgets as W
from PyQt5.QtCore import QProcess, Qt, QTimer
from PyQt5.QtGui import QColor, QIcon

COMPOSE = ["./scripts/workspace", "--profile", "*"]
LAUNCHER = "/usr/local/bin/robot-desktop-launch"
PROTECTED = {"desktop", "gateway", "s1-sim", "s1-foxglove"}
JOBS = {"s1-observer", "lwrcl-sdk", "lwrcl-arm64", "microduck-app", "android", "microduck-train"}
QUICK_OPEN = {
    "vscode": ["kate", "/robo-dev-env/dev-env/VSCode-WSL.md"],
    "start": ["kate", "/robo-dev-env/docs/MD/User/quickstart.md"],
    "guide": ["kate", "/robo-dev-env/docs/MD/User/README.md"],
    "signals": ["kate", "/robo-dev-env/docs/MD/User/signals.md"],
    "terminal": ["konsole", "--workdir", "/robo-dev-env/dev-env"],
    "sdk": ["dolphin", "/sdk"],
    "samples": ["dolphin", "/samples"],
    "results": ["dolphin", "/robo-dev-env/workspace"],
    "test": ["konsole", "--hold", "--workdir", "/robo-dev-env/dev-env", "-e", "/sdk/test"],
    "build-sample": ["konsole", "--hold", "--workdir", "/robo-dev-env/dev-env", "-e",
                     "/sdk/build", "/samples/microduck-app", "--target", "sil", "--",
                     "-DDUCK_NAME=microduck_sample"],
}
# Each group has a short workflow hint, visible without hovering over the buttons.
GROUPS = [
    ("Development", "New C++ App opens an editable copy in Kate. Save changes, then choose Run in SIM to rebuild and record.",
     [("New C++ App", "project-new", "document-new"), ("Edit App", "project-edit", "document-edit"),
      ("New Training Package", "project-training", "document-new"),
      ("Train Package", "project-train", "system-run"),
      ("Run in SIM", "project-run", "media-playback-start"),
      ("Quick Start", "start", "help-browser"), ("Terminal", "terminal", "utilities-terminal"),
      ("Projects and Results", "results", "folder-documents")]),
    ("SDK and Guides", "Use the host VS Code Dev Container for multi-folder editing. Samples are read-only.",
     [("User Guide", "guide", "help-browser"), ("Signal YAML Guide", "signals", "text-x-generic"),
      ("SDK Sources", "sdk", "folder-development"), ("Samples (read-only)", "samples", "folder"),
      ("VS Code Guide", "vscode", "text-x-generic")]),
    ("Microduck", "Build the sample, then choose microduck_sample in App SIL. Use Live to inspect a running SIM.",
     [("Build Sample", "build-sample", "system-run"), ("App SIL", "microduck-app", "application-x-executable"),
      ("Live", "duck-live", "lichtblick"), ("robotd SIL", "robotd", "/samples/microduck-render.png"),
      ("Controller SIL", "microduck", "mujoco"), ("Isaac Sim", "isaac", "isaac")]),
    ("RoboMaster S1", "Tour plays a recording. SIM + Record starts a simulation. Press Ctrl+C in its terminal to finish recording.",
     [("S1 Tour", "s1-tour", "media-playback-start"), ("S1 MuJoCo SIM", "s1-sim", "mujoco"),
      ("S1 SIM + Record MCAP", "s1-record", "media-record"), ("S1 Live", "s1-view", "lichtblick"),
      ("MCAP Navigator", "mcap-navigator", "utilities-file-archiver"),
      ("S1 USB / ADB Tools", "s1", "network-wireless")]),
    ("Test and Replay", "Use Lichtblick for live data and MCAP Navigator for recordings. Select a service below to inspect its logs.",
     [("SDK Unit Tests", "test", "tools-check-spelling"), ("Lichtblick", "lichtblick", "lichtblick"),
      ("MCAP Navigator", "mcap-navigator", "utilities-file-archiver"),
      ("Run Compiled App", "program", "system-run")]),
]


def command(args, timeout=12):
    result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Command failed")
    return result.stdout + (result.stderr if args[:2] == ["docker", "logs"] else "")


def records(output):
    if output.lstrip().startswith("["):
        return json.loads(output)
    return [json.loads(line) for line in output.splitlines() if line.strip()]


def snapshot():
    services = command(COMPOSE + ["config", "--services"]).splitlines()
    rows = records(command(COMPOSE + ["ps", "--all", "--format", "json"]))
    found = {row["Service"] for row in rows}
    rows.extend({"Service": s, "State": "idle"} for s in services
                if s not in found and s not in {"setup-tools", "certificates"})
    return sorted(rows, key=lambda r: (r["Service"], r.get("Name", "")))


def metrics(ids):
    data = command(["docker", "stats", "--no-stream", "--format", "{{json .}}", *ids])
    return {r["ID"][:12]: (r["CPUPerc"], r["MemUsage"].split("/")[0]) for r in records(data)}


class Control(W.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Robot Control Center")
        self.setWindowIcon(QIcon("/usr/local/share/robot-icons/docker.png"))
        self.resize(1080, 750)
        self.pool = ThreadPoolExecutor(4)
        self.pending, self.stats, self.rows = {}, {}, []
        panel = W.QWidget()
        self.setCentralWidget(panel)
        layout = W.QVBoxLayout(panel)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        self.summary = W.QLabel("Connecting to Docker…")
        self.summary.setStyleSheet("font-size:17px;font-weight:600")
        layout.addWidget(self.summary)
        tabs = W.QTabWidget()
        layout.addWidget(tabs)
        for title, hint, entries in GROUPS:
            page = W.QWidget()
            tabs.addTab(page, title)
            grid = W.QGridLayout(page)
            note = W.QLabel(hint)
            note.setWordWrap(True)
            grid.addWidget(note, 0, 0, 1, 3)
            for index, (label, action, icon) in enumerate(entries):
                if icon in {"mujoco", "isaac", "lichtblick"}:
                    icon = f"/usr/local/share/robot-icons/{icon}.png"
                image = QIcon(icon) if icon.startswith("/") else QIcon.fromTheme(icon)
                button = W.QPushButton(image, label)
                button.setMinimumHeight(36)
                button.clicked.connect(lambda _, name=action: self.launch(name))
                if action in QUICK_OPEN:
                    button.setToolTip(" ".join(QUICK_OPEN[action]))
                grid.addWidget(button, 1 + index // 3, index % 3)
        self.table = W.QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.setHeaderLabels(["Service", "State", "Health", "CPU", "Memory", "Status", "Container"])
        for index, width in enumerate([216, 87, 90, 82, 106, 185]):
            self.table.setColumnWidth(index, width)
        self.table.itemSelectionChanged.connect(self.select)
        layout.addWidget(self.table, 3)
        actions = W.QHBoxLayout()
        layout.addLayout(actions)
        self.controls = {}
        for label in ["Start", "Restart", "Stop", "Shell", "Refresh"]:
            button = W.QPushButton(label)
            button.clicked.connect(lambda _, name=label: self.action(name))
            actions.addWidget(button)
            self.controls[label] = button
        self.follow = W.QCheckBox("Live logs")
        self.follow.setChecked(True)
        actions.addWidget(self.follow)
        self.output = W.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(200)
        self.output.setStyleSheet("background:#121c2a;color:#d6e4ef;font-family:monospace;padding:6px")
        layout.addWidget(self.output, 1)
        self.notice = W.QLabel("Ready")
        self.notice.setTextFormat(Qt.PlainText)
        layout.addWidget(self.notice)
        self.select()
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(200)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.refresh)
        self.poll.start(3000)

    def submit(self, key, fn, done):
        if key not in self.pending:
            self.pending[key] = (self.pool.submit(fn), done)

    def tick(self):
        for key, (future, done) in list(self.pending.items()):
            if not future.done():
                continue
            del self.pending[key]
            try:
                done(future.result())
            except Exception as exc:
                self.notice.setText(f"{key} failed — {str(exc)[:140]}")
                if key == "status":
                    self.summary.setText("Docker unavailable • Last snapshot may be stale")
                if key == "action" or key.startswith("launch-"):
                    W.QMessageBox.warning(self, "Operation failed", str(exc)[-2000:])
                    self.enable()

    def refresh(self):
        self.submit("status", snapshot, self.render)
        self.logs()

    def current(self):
        item = self.table.currentItem()
        return item.data(0, Qt.UserRole) if item else {}

    def render(self, rows):
        previous = self.current()
        if not self.rows:
            previous = {"Service": "dev"}
        self.rows = rows
        running = [r["ID"] for r in rows if r["State"] == "running"]
        if running:
            self.submit("stats", lambda: metrics(running), self.update_stats)
        bad = sum(r.get("Health") == "unhealthy" or bool(r.get("ExitCode")) for r in rows)
        self.summary.setText(f"Robot Control Center    •    {len(running)} running    •    {bad} alerts    •    {datetime.now():%H:%M:%S}")
        self.table.blockSignals(True)
        scroll = self.table.verticalScrollBar().value()
        self.table.clear()
        selected = None
        for row in rows:
            service, state = row["Service"], row["State"]
            cpu, mem = self.stats.get(row.get("ID", "")[:12], ("—", "—"))
            item = W.QTreeWidgetItem([service, state, row.get("Health") or "—", cpu, mem,
                                      row.get("Status", "On demand"), row.get("Name", "")])
            item.setData(0, Qt.UserRole, row)
            item.setToolTip(0, row.get("Image", service))
            if state == "running":
                item.setForeground(1, QColor("#159b79"))
            if row.get("Health") == "unhealthy" or row.get("ExitCode"):
                item.setForeground(1, QColor("#e45750"))
            self.table.addTopLevelItem(item)
            if row.get("ID", service) == previous.get("ID") or (not previous.get("ID") and service == previous.get("Service")):
                selected = item
        self.table.setCurrentItem(selected if selected is not None else self.table.topLevelItem(0))
        self.table.verticalScrollBar().setValue(scroll)
        self.table.blockSignals(False)
        if previous.get("ID") != self.current().get("ID"):
            self.select()
        self.enable()

    def update_stats(self, stats):
        self.stats = stats
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            values = stats.get(item.data(0, Qt.UserRole).get("ID", "")[:12], ("—", "—"))
            for column, value in enumerate(values, 3):
                item.setText(column, value)

    def select(self):
        self.output.clear()
        self.enable()
        self.logs(force=True)

    def enable(self):
        row = self.current()
        name = row.get("Service")
        active = row.get("State") == "running"
        available = bool(name) and "action" not in self.pending
        self.controls["Start"].setEnabled(available and not active and name not in PROTECTED | {"certificates", "setup-tools"})
        self.controls["Stop"].setEnabled(available and active and name not in PROTECTED)
        self.controls["Restart"].setEnabled(available and active and name not in PROTECTED | JOBS | {"isaac"})
        self.controls["Shell"].setEnabled(active)

    def logs(self, force=False):
        cid = self.current().get("ID")
        if cid and (force or self.follow.isChecked()):
            def display(text):
                if self.current().get("ID") == cid and text != self.output.toPlainText():
                    self.output.setPlainText(text)
                    self.output.verticalScrollBar().setValue(self.output.verticalScrollBar().maximum())
            self.submit("logs-" + cid, lambda: command(["docker", "logs", "--tail", "100", cid]), display)

    def s1_dialog(self, selected=None):
        options = {
            "List ADB devices": ("devices", []),
            "Attach USB device": ("usb", ["Host USB path (/dev/bus/usb/BBB/DDD)"]),
            "Connect Wi-Fi ADB": ("connect", ["Authorized ADB endpoint (IPv4:port)"]),
            "Inspect device": ("probe", ["ADB serial"]),
            "Inspect stock services": ("inventory", ["ADB serial"]),
            "Deploy s1_node": ("deploy", ["ADB serial"]),
            "Deploy Native LWRCL": ("deploy", ["ADB serial", "Executable name"]),
            "Verify Native LWRCL": ("check", ["ADB serial", "Executable name"]),
            "Run Native LWRCL": ("exec", ["ADB serial", "Executable name"]),
            "Deploy ARMv7 LWRCL": ("deploy", ["ADB serial"]),
            "Start Zenoh router": ("router", ["PC Wi-Fi IPv4"]),
            "Run ARMv7 LWRCL": ("zenoh", ["ADB serial", "PC Wi-Fi IPv4"]),
            "Verify s1_node": ("check", ["ADB serial"]),
            "Observe and record": ("observe", ["PC Wi-Fi IPv4", "S1 Wi-Fi IPv4"]),
            "Run s1_node": ("run", ["ADB serial", "PC Wi-Fi IPv4", "Frames (0 for continuous)"]),
            "Live plots": ("view", []),
            "Test telemetry": ("test", []),
        }
        if not selected:
            selected, ok = W.QInputDialog.getItem(self, "RoboMaster S1", "Action", list(options), 0, False)
            if not ok:
                return
        action, fields = options[selected]
        args = [action]
        for field in fields:
            value, ok = W.QInputDialog.getText(self, "RoboMaster S1", field)
            if not ok or not value.strip():
                return
            args.append(value.strip())
        if selected == "Deploy ARMv7 LWRCL":
            args.append("s1_lwrcl")
        if action == "run" and W.QMessageBox.question(
                self, "RoboMaster S1", "Read Android motion sensors when available?",
                W.QMessageBox.Yes | W.QMessageBox.No, W.QMessageBox.No) == W.QMessageBox.Yes:
            args.append("--sensors")
        prefix = ["env", "S1_LWRCL_BACKEND=native"] if selected.endswith("Native LWRCL") else []
        QProcess.startDetached("konsole", ["--hold", "--workdir", "/robo-dev-env/dev-env", "-e", *prefix, "/sdk/s1", *args])

    def project(self, action):
        robots = {"Microduck": ("duck", "microduck/app", "src/behavior.cpp"),
                  "RoboMaster S1": ("s1", "s1/app", "main.cpp")}
        robot, ok = W.QInputDialog.getItem(self, "Package", "Robot", list(robots), 0, False)
        if not ok:
            return
        tool, directory, entry = robots[robot]
        cli = "/sdk/" + tool
        try:
            if action in ("project-new", "project-training"):
                key, ok = W.QInputDialog.getText(self, robot, "New package name (lowercase, e.g. myapp)")
                if not ok:
                    return
                key = key.strip()
                kind = "training" if action == "project-training" else "app"
                command([cli, "project", "new", key] + (["--training"] if kind == "training" else []))
                if kind == "training":
                    self.notice.setText(f"Created {key}. Choose Train Package or run {tool} train {key}")
                    return
            else:
                items = command([cli, "project", "list"]).splitlines()
                kinds = {"app", "inference"}
                if action == "project-train":
                    kinds = {"training", "roundtrip"}
                elif action == "project-run":
                    kinds.add("training" if tool == "duck" else "roundtrip")
                apps = [row.split()[0] for row in items if len(row.split()) == 2
                        and row.split()[1] in kinds]
                if not apps:
                    W.QMessageBox.information(self, robot, "Create a package first.")
                    return
                key, ok = W.QInputDialog.getItem(self, robot, "Package", apps, 0, False)
                if not ok:
                    return
            if action in ("project-run", "project-train"):
                args = ["sim", key, "--live"] if action == "project-run" else ["train", key]
                cmd = ["konsole", "--hold", "--workdir", "/robo-dev-env/dev-env", "-e", cli, *args]
            else:
                source = Path("/robo-dev-env/workspace") / directory / key / entry
                if tool == "s1" and (source.parent / "control.hpp").is_file():
                    source = source.parent / "control.hpp"
                if not source.is_file():
                    raise RuntimeError(f"Missing source: {source}")
                cmd = ["kate", str(source)]
            if not QProcess.startDetached(cmd[0], cmd[1:]):
                raise RuntimeError("Could not start " + cmd[0])
            self.notice.setText(" ".join(cmd))
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            W.QMessageBox.warning(self, robot, str(exc))

    def launch(self, name):
        self.notice.setText("Opening " + name)
        if name.startswith("project-"):
            self.project(name)
        elif name in QUICK_OPEN:
            cmd = QUICK_OPEN[name]
            if not QProcess.startDetached(cmd[0], cmd[1:]):
                self.notice.setText("Could not start " + cmd[0])
        elif name == "duck-live":
            QProcess.startDetached(LAUNCHER, ["lichtblick", "--microduck"])
        elif name == "s1":
            self.s1_dialog()
        elif name in {"s1-tour", "s1-sim", "s1-record", "s1-view"}:
            action = name.removeprefix("s1-")
            launcher = "/robo-dev-env/dev-env/scripts/s1-desktop"
            if action in {"sim", "record"}:
                ok = QProcess.startDetached("konsole", ["--hold", "-e", launcher, action])
            else:
                ok = QProcess.startDetached(launcher, [action])
            if not ok:
                self.notice.setText("Could not start " + name)
        elif name == "microduck-app":
            root = Path("/robo-dev-env/dev-env/artifacts/bin/yocto/x86_64")
            apps = sorted(p.name for p in root.glob("*") if p.is_file() and not p.is_symlink()
                          and os.access(p, os.X_OK))
            if not apps:
                self.notice.setText("Build an application with /sdk/build PROJECT_DIR --target sil")
                return
            app, ok = W.QInputDialog.getItem(self, "Microduck App SIL", "x86_64 application", apps, 0, False)
            if not ok:
                return
            backend, ok = W.QInputDialog.getItem(self, "Microduck App SIL", "Backend",
                                                  ["robotd", "mujoco"], 0, False)
            if ok:
                QProcess.startDetached("konsole", ["--hold", "--workdir", "/robo-dev-env/dev-env", "-e",
                                       "/sdk/microduck", "sil", app, "--backend", backend])
        elif name in {"lichtblick", "mcap-navigator"}:
            self.submit("launch-" + name, lambda: command([LAUNCHER, name], 260),
                        lambda _: self.notice.setText("Opened " + name))
        elif name in {"microduck", "program", "robotd"}:
            QProcess.startDetached(LAUNCHER, [name])
        elif not QProcess.startDetached("kioclient5", ["exec", f"/usr/share/applications/robot-{name}.desktop"]):
            self.notice.setText("Could not start " + name)

    def action(self, label):
        if label == "Refresh":
            self.refresh()
            return
        row = self.current()
        name, cid = row["Service"], row.get("ID")
        if label == "Shell":
            QProcess.startDetached("konsole", ["-e", "docker", "exec", "-it", cid, "sh"])
            return
        if label == "Start" and name == "s1-observer":
            self.s1_dialog("Observe and record")
            return
        if label == "Start" and name in {"lwrcl-sdk", "lwrcl-arm64"}:
            if name == "lwrcl-sdk":
                args = ["/robo-dev-env/dev-env/scripts/check-lwrcl-yocto"]
            else:
                root = Path("/robo-dev-env/dev-env/artifacts/bin/lwrcl")
                apps = sorted(str(p.relative_to(root)) for p in root.glob("*/*")
                              if p.is_file() and not p.is_symlink() and os.access(p, os.X_OK))
                if not apps:
                    self.notice.setText("Build a Yocto application with /sdk/build lwrcl SOURCE.cpp")
                    return
                app, ok = W.QInputDialog.getItem(self, "lwrcl Yocto ARM64", "Backend / Application", apps, 0, False)
                if not ok:
                    return
                args = ["/robo-dev-env/dev-env/scripts/run-lwrcl-yocto", *app.split("/")]
            QProcess.startDetached("konsole", ["--hold", "--workdir", "/robo-dev-env/dev-env", "-e", *args])
            return
        if label == "Start" and name in {"isaac", "robotd", "microduck-app"}:
            self.launch(name)
            return
        if label != "Start" or name in JOBS:
            if W.QMessageBox.question(self, label, f"{label} {name}?") != W.QMessageBox.Yes:
                return
        if label == "Start":
            args = COMPOSE + ["up", "-d", "--no-build", "--pull", "never", "--no-recreate", name]
        else:
            args = ["docker", label.lower(), cid]
        self.notice.setText(f"{label} • {name}…")
        def finished(_):
            self.notice.setText(f"{label} • {name} completed")
            self.refresh()
            self.enable()
        self.submit("action", lambda: command(args, 120), finished)
        self.enable()


if __name__ == "__main__":
    os.chdir("/robo-dev-env/dev-env")
    app = W.QApplication(sys.argv)
    window = Control()
    window.show()
    sys.exit(app.exec_())

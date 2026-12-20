"""What duck sim APP shows on the terminal, and the log file that keeps everything (as s1 sim's sim.log).

By default the terminal shows the CLI's own Japanese lines, the app's log lines ([app_NAME]), genuine errors
(ERROR lines, Python tracebacks, Japanese failure messages, anything this module does not know), the WARN
lines of robotd / duck_control / Zenoh that are not on the known-routine list (BENIGN_WARN), also when the run
succeeds, and one Japanese result line with the MCAP path. Everything else the SIM's infrastructure prints
(docker compose, the MCAP recorder, robotd's routine WARN lines, MuJoCo, Zenoh, duck_bridge's routine lines)
goes only to the log file, whose
absolute path is printed first. duck sim APP --verbose shows every line as before. On a failure the end of
the log is shown, so nothing that explains the failure is hidden.

robotd warns once per second "intents went stale — the velocity command is zeroed" while no velocity command
arrives: the normal case for an app that does not send velocity. It is explained once in Japanese."""
import re
import sys
import threading
from pathlib import Path

ANSI = re.compile(r'\x1b\[[0-9;]*[A-Za-z]')
# Rust tracing (robotd, Zenoh): 2026-12-19T00:38:35.492166Z  WARN robotd: ...
TRACING = re.compile(r'^\d{4}-\d\d-\d\dT[\d:.]+Z\s+(TRACE|DEBUG|INFO|WARN|ERROR)\b')
# rclcpp / rclpy / LWRCL: [INFO] [stamp] [node]: text
ROS = re.compile(r'^\[(DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]\s+\[[^\]]*\]\s+\[([^\]]+)\]:')
ROUTINE = re.compile(
    r'^(?:\s*(?:Container|Network|Volume) \S+\s+\w+\s*$'      # docker compose run
    r'|== '                                                    # the MuJoCo body of robotd SIM
    r'|artifacts/bin/\S+ SHA256='                              # the app copied for this run
    r'|Connected to \S+\. Recording '
    r'|SIGINT/SIGTERM received'
    r'|\[duck_bridge\] (?:duck_bridge \S+ starting|commands: |waiting for robotd|connected to '
    r'|robotd api_version \d|cmd_skill allow-list|robotd disconnected, retrying|shutdown: '
    r'|stopped by a signal))')
# Rust WARN lines that every healthy SIM run prints (robotd logs its start-up steps at WARN). Only these stay in
# the log; any other WARN is shown, as it may explain why the duck does not move as expected.
BENIGN_WARN = re.compile(
    r'(?:robotd: (?:starting service=|--sim: the body is in MuJoCo|posture: |policy loaded |enabling the policy'
    r'|control loop running|at the seat pose)'
    r'|robotd::sound: no voice bank'
    r'|robotd::pickup: pickup detection unavailable'
    r'|duck_control::safety: torque on='
    r'|zenoh_shm::watchdog::periodic_task: .*error setting scheduling priority'
    r'|zenoh::net::runtime::orchestrator: Scouting delay elapsed)')
# 同じ文言を含むアプリ出力やエラーを隠さないよう、既知の警告だけをまとめる。
STALE = re.compile(r'\s+duck_control::safety: intents went stale — the velocity command is zeroed'
                   r'(?:\s+intent_age_ms=\d+)?\s*$')
MCAP = re.compile(r'^MCAP (.+\.mcap)\s*$')  # robotd_session.py prints the path as it is (it may contain spaces)
STALE_NOTE = ('メモ: robotd の「intents went stale — the velocity command is zeroed」は、速度指令（io.yaml の velocity、'
              '/microduck/cmd_vel）が 0.5 秒以上届いていないので速度を 0 にした、という知らせです。'
              'アプリが速度指令を送らないときはふつうの表示で、ダックはその場に立っています'
              '（同じ表示は 2 回目から端末に出さず、ログにだけ残します）')
TAIL = 30
# Compiler messages of a build (sdk/build mounts the project at /project).
COMPILER = re.compile(r'^\S+:\d+(?::\d+)?:\s*(?:error|fatal error|warning):')


def shown(text):
    """True when a line of the SIM session belongs on the terminal by default."""
    if not text.strip() or ROUTINE.match(text) or MCAP.match(text):
        return False
    match = TRACING.match(text)
    if match:
        if match[1] == 'WARN':
            return not BENIGN_WARN.search(text)
        return match[1] == 'ERROR'
    match = ROS.match(text)
    if match:
        level, node = match[1], match[2].rsplit('.', 1)[-1].rsplit('/', 1)[-1]
        if node.startswith('app_'):
            return True  # the app's own log, at any level
        if node.startswith('rosbag2'):
            return level in ('ERROR', 'FATAL')
        return level in ('WARN', 'WARNING', 'ERROR', 'FATAL')
    return True  # unknown: the app's own output, a Japanese message or an error


class SimOutput:
    """output= of cli_guard.child for one duck sim run."""

    def __init__(self, log, verbose=False, out=None):
        self.path = Path(log)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = self.path.open('ab')
        self.verbose = verbose
        self.out = out or sys.stdout
        self.mcap = None
        self.stale = False
        self.lock = threading.Lock()

    def write(self, text):
        self.out.write(text)
        self.out.flush()

    def __call__(self, raw, muted=False):
        with self.lock:
            self.file.write(raw)
            self.file.flush()
            line = raw.decode(errors='replace')
            text = ANSI.sub('', line).rstrip('\r\n')
            match = MCAP.match(text)
            if match:
                self.mcap = match[1]
            if self.verbose:
                if not muted:
                    self.write(line)
                return
            if muted:
                return  # after Ctrl-C: the session's own reaction is not news (it stays in the log)
            trace = TRACING.match(text)
            if trace and trace[1] == 'WARN' and STALE.match(text, trace.end()):
                if not self.stale:
                    self.stale = True
                    self.write(STALE_NOTE + '\n')
                return
            if shown(text):
                self.write(line)

    def close(self):
        with self.lock:
            self.file.close()

    def tail(self, count=TAIL):
        try:
            lines = self.path.read_text(errors='replace').splitlines()[-count:]
        except OSError:
            return []
        return [ANSI.sub('', line) for line in lines]


def build_filter(log, verbose=False, out=None):
    """A line sink for a build: everything to the log, the compiler's warnings and errors (with their
    source context) to the terminal. Returns (sink, lines) where lines keeps the whole output for a failure."""
    file = Path(log).open('ab')
    out = out or sys.stdout
    state = {'context': False}
    kept = []

    def sink(line):
        kept.append(line)
        file.write(line.encode())
        file.flush()
        text = ANSI.sub('', line)
        if not verbose:
            if COMPILER.match(text):
                state['context'] = True
            elif not (state['context'] and text[:1] == ' '):
                state['context'] = False
                return  # CMake, ninja, ctest and install lines: only in the log
        out.write(line)
        out.flush()

    sink.close = file.close
    return sink, kept

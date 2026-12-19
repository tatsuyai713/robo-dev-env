"""Foreseeable failures of the s1 and duck command lines, reported the same way on both robots.

One place decides how the CLIs end when something goes wrong, so the two robots cannot drift apart:

  main(function, *args)    runs a CLI entry. Ctrl-C prints one Japanese line and exits 130; a failed
                           child command exits with its code (it has printed its own error); a missing or
                           unreadable file, a corrupt JSON/YAML file and the other expected errors print one
                           Japanese line, never a Python traceback.
  child(cmd, ...)          runs a long child (training, SIM, build) so that Ctrl-C stops the whole child
                           process group promptly and quietly. Python tracebacks the child prints are
                           filtered: an interrupt or a failed sub-command is not a program error, so their
                           traceback is dropped; a traceback that passes through the user's own files
                           (train.py, model.py ...) is kept, because it shows their line, and is followed by
                           a one-line Japanese summary of what to do.
  ssh_reachable(...)       a short SSH probe before any build or upload, with ssh's own error text.
  docker_ready(...)        tells "the Docker daemon is unreachable" apart from "the image is missing".
  read_json(path)          JSON / YAML readers whose error names the file.
  read_yaml(path)
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading

INTERRUPTED = 130  # the shell's exit status for SIGINT


class Failure(RuntimeError):
    """An expected failure whose message is already written for the user (Japanese)."""
    code = 1


class Unreachable(Failure):
    """SSH could not reach the robot. Exit status 255, as ssh itself (scripts test for it)."""
    code = 255


def say(text):
    print(text, file=sys.stderr, flush=True)


def interrupted():
    say('\n中断しました')
    return INTERRUPTED


def build_failed(name, kind, code=1):
    """The one Japanese line that ends a failed build (s1 and duck, SIM and robot builds)."""
    return (f'{name}（{kind}）のビルドに失敗しました（終了コード {code}）。上に出ているエラー'
            '（error: の行。ファイル名と行番号が付いています）を直してから、もう一度実行してください')


def describe(exc):
    """One Japanese line for an OSError that a user can meet (missing file, permission ...)."""
    name = getattr(exc, 'filename', None)
    if isinstance(exc, FileNotFoundError) and name:
        return f'{name} がありません'
    if isinstance(exc, PermissionError) and name:
        return f'{name} を読み書きする権限がありません'
    if isinstance(exc, IsADirectoryError) and name:
        return f'{name} はファイルではなくフォルダーです'
    return str(exc)


def main(function, *args):
    """Run a CLI entry and turn the foreseeable failures into one line and an exit status."""
    try:
        function(*args)
    except KeyboardInterrupt:
        sys.exit(interrupted())
    except subprocess.CalledProcessError as exc:
        if exc.returncode in (-signal.SIGINT, INTERRUPTED):
            sys.exit(interrupted())
        sys.exit(exc.returncode if exc.returncode and exc.returncode > 0 else 1)
    except Failure as exc:
        say(str(exc))
        sys.exit(exc.code)
    except OSError as exc:
        sys.exit(describe(exc))
    except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
    sys.exit(0)


# ------------------------------------------------------------------ files

def read_json(path):
    path = Path(path)
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise Failure(f'{path} を JSON として読めません（{exc.lineno} 行 {exc.colno} 文字目: {exc.msg}）。'
                      'ファイルを直すか、作り直してください') from None
    except UnicodeDecodeError:
        raise Failure(f'{path} は UTF-8 のテキストではありません') from None
    except OSError as exc:
        raise Failure(describe(exc)) from None


def read_yaml(path):
    import yaml
    path = Path(path)
    try:
        return yaml.safe_load(path.read_text())
    except yaml.YAMLError as exc:
        mark = getattr(exc, 'problem_mark', None)
        where = f'{mark.line + 1} 行 {mark.column + 1} 文字目: ' if mark else ''
        raise Failure(f'{path} を YAML として読めません（{where}{getattr(exc, "problem", None) or exc}）') from None
    except OSError as exc:
        raise Failure(describe(exc)) from None


# ------------------------------------------------------------------ SSH and Docker

def ssh_reachable(ssh, target, cli='duck', timeout=5):
    """Probe ssh (the full command up to the destination) with a short timeout, before any build or upload.

    ssh keeps the first value of an option, so the probe's own ConnectTimeout goes first. Raises Unreachable
    (exit status 255, like ssh) with ssh's error text and the command that checks the robot."""
    cmd = list(ssh)
    if target in cmd:
        cmd = cmd[:cmd.index(target)]
    cmd[1:1] = ['-o', f'ConnectTimeout={timeout}', '-o', 'BatchMode=yes']
    try:
        result = subprocess.run([*cmd, target, 'true'], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=timeout + 15)
    except subprocess.TimeoutExpired:
        error = f'{timeout + 15} 秒で応答がありません'
    except FileNotFoundError:
        raise Failure('ssh コマンドがありません。OpenSSH クライアントを入れてください') from None
    else:
        if result.returncode == 0:
            return
        lines = [line.strip() for line in result.stderr.splitlines() if line.strip()]
        error = lines[-1] if lines else f'ssh の終了コード {result.returncode}'
    hint = (f'known_hosts の鍵と機体の鍵が合いません。{cli} setup {target} で確かめてください'
            if 'Host key verification failed' in error or 'REMOTE HOST IDENTIFICATION' in error
            else f'機体の電源、ネットワーク、USER@HOST と鍵を確認し、{cli} setup {target} で接続を確かめてください')
    raise Unreachable(f'{target} に SSH で接続できません（{error}）。{hint}')


def docker_ready(image=None, missing=None):
    """Raise Failure when the Docker daemon is unreachable, or (image given) when the image is missing."""
    try:
        info = subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'], capture_output=True,
                              text=True, timeout=30)
    except FileNotFoundError:
        raise Failure('docker コマンドがありません。ホストかデスクトップ（KDE）の端末で実行してください') from None
    except subprocess.TimeoutExpired:
        raise Failure('Docker デーモンが 30 秒応答しません。Docker の状態（systemctl status docker）を確認してください') from None
    if info.returncode:
        lines = [line.strip() for line in info.stderr.splitlines() if line.strip()]
        raise Failure('Docker デーモンに接続できません（' + (lines[-1] if lines else f'終了コード {info.returncode}')
                      + '）。Docker が動いているか（systemctl status docker）、DOCKER_HOST を確認してください')
    if image and subprocess.run(['docker', 'image', 'inspect', image], capture_output=True).returncode:
        raise Failure(missing or f'Docker イメージ {image} がありません')


# ------------------------------------------------------------------ child processes

TRACEBACK = 'Traceback (most recent call last):'
CHAINED = ('During handling of the above exception', 'The above exception was the direct cause')
QUIET = ('KeyboardInterrupt', 'subprocess.CalledProcessError', 'CalledProcessError', 'SystemExit')


class _Relay(threading.Thread):
    """Copy the child's stderr to ours, holding back Python tracebacks until they are complete."""

    def __init__(self, stream, user, output=None):
        super().__init__(daemon=True)
        self.stream, self.user, self.output = stream, user, output
        self.muted = False
        self.user_error = None  # (file, line, exception line) of a traceback through the user's files
        self.failed_command = None

    def write(self, lines):
        if self.output:  # the caller decides (a log file, the terminal), also after Ctrl-C
            for line in lines:
                self.output(line, self.muted)
            return
        if not self.muted:
            for line in lines:
                sys.stderr.buffer.write(line)
            sys.stderr.flush()

    def finish(self, block):
        text = [line.decode(errors='replace').rstrip('\n') for line in block]
        last = text[-1].strip() if text else ''
        frames = [re.match(r'\s*File "([^"]+)", line (\d+)', line) for line in text]
        frames = [m for m in frames if m]
        mine = [m for m in frames if self.user and self.user.search(m.group(1))]
        if mine:  # the user's code failed: their traceback is the useful part
            self.write(block)
            self.user_error = (Path(mine[-1].group(1)).name, mine[-1].group(2), last)
        elif last.startswith(QUIET):  # an interrupt, or a sub-command that already printed its error
            match = re.search(r"returned non-zero exit status (\d+)", last)
            if match and not self.muted:
                self.failed_command = int(match.group(1))
        else:  # an unexpected program error: keep it for the bug report
            self.write(block)

    def run(self):
        block = None
        for line in iter(self.stream.readline, b''):
            text = line.decode(errors='replace')
            if block is None:
                if text.startswith(TRACEBACK):
                    block = [line]
                else:
                    self.write([line])
                continue
            block.append(line)
            stripped = text.strip()
            if (text[:1].isspace() or not stripped or text.startswith(TRACEBACK)
                    or stripped.startswith(CHAINED) or stripped.startswith('^')):
                continue
            self.finish(block)  # the exception line ends the block
            block = None
        if block:
            self.finish(block)


def _copy(stream, output, relay):
    for line in iter(stream.readline, b''):
        output(line, relay.muted)


def child(cmd, *, user=None, summary=None, stop=None, interrupt=None, env=None, cwd=None, stdin=None, output=None):
    """Run cmd in its own process group; return its exit status (INTERRUPTED after Ctrl-C).

    user: regex of paths of the user's own files (their tracebacks are kept and summarised).
    summary: the Japanese line printed after such a traceback; {file}, {line}, {error} are filled in.
    stop: called after Ctrl-C when the child has not ended within 20 s (e.g. docker stop NAME).
    interrupt: called on Ctrl-C instead of sending SIGINT to the child's process group. For a container whose
    CLI must stay attached to relay the end of the run (docker compose run exits at once on SIGINT and leaves
    the container running): signal the container (docker kill --signal INT NAME) and keep reading.
    output: called as output(line_bytes, muted) for every line of the child's stdout and stderr instead of
    writing them to the terminal (duck sim sends the SIM's own output to a log file). muted is True after
    Ctrl-C. Tracebacks are filtered as above before they reach it."""
    proc = subprocess.Popen([str(c) for c in cmd], stderr=subprocess.PIPE, start_new_session=True,
                            env=env, cwd=cwd, stdin=stdin, stdout=subprocess.PIPE if output else None)
    relay = _Relay(proc.stderr, re.compile(user) if isinstance(user, str) else user, output)
    relay.start()
    copier = None
    if output:
        copier = threading.Thread(target=_copy, args=(proc.stdout, output, relay), daemon=True)
        copier.start()
    previous = signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        status = proc.wait()
    except KeyboardInterrupt:
        relay.muted = True  # the child's own reaction to the interrupt is not news to the user
        say('\n中断しています…')
        try:
            interrupt() if interrupt else os.killpg(proc.pid, signal.SIGINT)
        except (ProcessLookupError, OSError, subprocess.SubprocessError):
            pass
        for wait, action in ((20, stop), (10, lambda: os.killpg(proc.pid, signal.SIGTERM)),
                             (5, lambda: os.killpg(proc.pid, signal.SIGKILL))):
            try:
                proc.wait(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                try:
                    if action:
                        action()
                except (ProcessLookupError, OSError, subprocess.SubprocessError):
                    pass
            except KeyboardInterrupt:
                continue  # a second Ctrl-C: go on stopping, faster
        relay.join(timeout=5)
        if copier:
            copier.join(timeout=5)
        say('中断しました')
        return INTERRUPTED
    finally:
        signal.signal(signal.SIGTERM, previous)
    relay.join(timeout=10)
    if copier:
        copier.join(timeout=10)
    if status and relay.user_error:
        file, line, error = relay.user_error
        say((summary or '{file} の {line} 行目（自分のコード）でエラーになりました: {error}。上の Traceback で場所を確かめて直し、'
             'もう一度実行してください').format(file=file, line=line, error=error))
    elif status and relay.failed_command is not None:
        say(f'途中のコマンドが失敗しました（終了コード {relay.failed_command}）。原因は上の出力にあります')
    return status


def run_child(cmd, **kwargs):
    """child() for an entry that ends with it: exit with the child's status."""
    status = child(cmd, **kwargs)
    if status:
        sys.exit(status)

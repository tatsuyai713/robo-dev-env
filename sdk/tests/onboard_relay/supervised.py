"""Run only in the isolated SIL container. No robot or PC service."""
import ctypes
from pathlib import Path
import os
import select
import signal
import subprocess

app = '/tmp/bin/app'
relay = Path('/tmp/lib/onboard_relay')
# Reap the orphan in the parent-death case even under a minimal container init.
assert ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0  # PR_SET_CHILD_SUBREAPER
relay.chmod(0o600)
subprocess.run([app, '--self-test'], check=True, timeout=5)
assert relay.stat().st_mode & 0o777 == 0o600
env = dict(os.environ, LWRCL_IPC_DIR='/tmp/missing-parent/ipc')
failed = subprocess.run([app], env=env, timeout=5, stdout=subprocess.PIPE)
assert failed.returncode == 70 and b'app ready' not in failed.stdout
assert relay.stat().st_mode & 0o777 == 0o700
for case in ('normal', 'relay-failed', 'app-killed'):
    with subprocess.Popen([app], stdout=subprocess.PIPE) as parent:
        assert select.select([parent.stdout], [], [], 8)[0]
        assert parent.stdout.readline() == b'app ready\n'
        pid = int(Path(f'/proc/{parent.pid}/task/{parent.pid}/children').read_text())
        assert Path(f'/proc/{pid}/exe').resolve() == relay
        if case == 'normal':
            parent.terminate()
            assert parent.wait(timeout=4) == 0
        elif case == 'relay-failed':
            os.kill(pid, signal.SIGKILL)
            assert parent.wait(timeout=4) == 70
        else:
            parent.kill()
            parent.wait(timeout=4)
            signal.alarm(4)
            assert os.waitpid(pid, 0) == (pid, signal.SIGKILL)
            signal.alarm(0)
        assert not Path(f'/proc/{pid}').exists()
        print(case, 'OK')

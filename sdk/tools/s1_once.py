"""Transient S1 execution. Never register a sample as a boot service."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import time


class Session:
    def __init__(self, child, path, device):
        self.child = child
        self.path = path
        self.device = device

    def log(self):
        return self.path.read_text(errors='replace')

    def poll(self):
        code = self.child.poll()
        if code is not None and self.device:
            status = re.search(r'^S1_EXIT (-?\d+)\s*\Z', self.log(), re.M)
            if not status:
                raise RuntimeError('Device session ended without a cleanup receipt:\n'+self.log())
            return code or int(status[1])
        return code


@contextmanager
def launch(bundle, uid=None, *, prepare=None):
    name = 'once_'+secrets.token_hex(12)
    if uid is not None:
        import s1_onboard as onboard
        if onboard.via_wifi():
            import projects
            with projects.launch(uid, name, onboard.pack(bundle), prepare) as app:
                yield app
            return
    with tempfile.TemporaryDirectory(prefix=name) as tmp:
        root = Path(tmp)
        path = root/'app.log'
        with path.open('wb') as output:
            opts = dict(cwd=root, stdin=subprocess.DEVNULL, stdout=output,
                        stderr=subprocess.STDOUT, start_new_session=True)
            if uid is None:
                exe = root/bundle.name
                shutil.copy2(bundle, exe)
                env = dict(os.environ, S1_NAMESPACE='/sim', S1_PROJECT_NODE=name, S1_ONESHOT='1')
                for key in ('LD_LIBRARY_PATH', 'ZENOH_SESSION_CONFIG_URI', 'ZENOH_ROUTER'):
                    env.pop(key, None)
                if env.get('ZENOH_CONNECT'):
                    env['ZENOH_ROUTER'] = env['ZENOH_CONNECT']
                child = subprocess.Popen([exe], env=env, **opts)
                try:
                    yield Session(child, path, False)
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGTERM)
                        try:
                            child.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            os.killpg(child.pid, signal.SIGKILL)
                            child.wait()
                return

            import s1_onboard as onboard
            with onboard.staging(uid, onboard.pack(bundle), require_active=True) as (usb, command):
                addr = onboard.wifi_address(usb) or '-'
                port = None
                if prepare is not None:
                    response = usb.shell(command+' port '+name)
                    if not re.fullmatch(r'S1_PORT [0-9]{5}', response):
                        raise RuntimeError('Cannot select device port: '+response)
                    port = int(response.split()[1])
                    if not 17678 <= port <= 65535:
                        raise RuntimeError('Invalid device port')
                    prepare(port, usb)
                workspace = onboard.provision.DEV_ENV/'scripts/workspace'
                cmd = [workspace, 'exec', '-T', 's1-adb', *usb.adb, 'shell',
                       command+' once '+name+' '+addr+(' '+str(port) if port else '')]
                # workspace scripts resolve paths relative to the desktop mount.
                opts.pop('cwd')
                child = subprocess.Popen(cmd, **opts)
                session = Session(child, path, True)
                try:
                    deadline = time.monotonic()+30
                    while not re.search(r'^S1_READY \d+ \d+', session.log(), re.M):
                        if child.poll() is not None or time.monotonic()>deadline:
                            raise RuntimeError('Failed to launch temporary app:\n'+session.log())
                        time.sleep(.05)
                    if port and not re.search(r'^S1_READY \d+ '+str(port)+r'$', session.log(), re.M):
                        raise RuntimeError('Unexpected temporary app port')
                    print('S1 temporary app', name, 'started on', uid, flush=True)
                    yield session
                finally:
                    if child.poll() is None:
                        usb.checked(command+' cancel '+name)
                        child.wait(timeout=12)
                    session.poll()
                    print('S1 temporary app', name, 'removed', flush=True)

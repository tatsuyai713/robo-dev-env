"""Verified USB deployment for independent S1 Zenoh projects."""
import fcntl
import json
import ipaddress
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'robot/s1/wifi'))
import provision
import units


def pack(bundle):
    files = []
    contents = bytearray()
    for directory in ('bin', 'lib'):
        folder = bundle/directory
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError('Missing bundle directory: '+directory)
        for path in sorted(folder.iterdir()):
            if (not re.fullmatch(r'[A-Za-z0-9_+.-]+', path.name) or not path.is_file()
                    or path.resolve().parent != folder.resolve()):
                raise ValueError('Invalid bundle entry: '+str(path))
            data = path.read_bytes()
            files.append((directory+'/'+path.name, len(data)))
            contents.extend(data)
        if directory == 'bin' and len(files) != 1:
            raise ValueError('Expected one executable in bin/')
    return json.dumps(files).encode()+b'\n'+contents


def dispatch(action, name, bundle, uid, now=False):
    if action not in ('deploy','run','start','stop','restart','status','enable','disable','installed','remove') or not re.fullmatch('[a-z][a-z0-9_-]{0,48}', name):
        raise ValueError('Invalid S1 project command')
    if not re.fullmatch('s1-[a-f0-9]{12}|[A-Z0-9]{10,32}', uid):
        raise ValueError('Expected resolved S1 ID')
    payload = pack(bundle) if action == 'deploy' else None
    pair = units.ROOT/uid
    with (pair/'lock').open('a') as lock, (pair/'projects.lock').open('a') as projects:
        fcntl.flock(projects, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        subprocess.run([SDK/'s1', 'usb', 'auto'], check=True)
        usb = provision.USB('auto')
        key = provision.pairing_key(usb)
        if not key or key != (pair/'key').read_bytes():
            raise ValueError('USB device does not match selected S1')
        stage = provision.STAGE
        paths = usb.inspect([provision.BASE, stage, provision.DISABLED])
        for path, mode in ((provision.BASE, 0o711), (stage, 0o700)):
            if path == stage and path not in paths:
                continue
            if paths.get(path, [])[:4] != [stat.S_IFDIR, 0, 0, mode]:
                raise ValueError('Unexpected S1 launcher permissions: '+path)
        if action == 'run' and provision.DISABLED in paths:
            raise ValueError('S1 SDK is paused')
        if stage not in paths:
            usb.checked('umask 077 && mkdir '+stage)
        helper = stage+'/project.py'
        try:
            usb.install(helper, Path(__file__).with_name('s1_project_device.py').read_bytes(), 600)
            if payload is not None:
                usb.install(stage+'/bundle', payload, 600)
            # Keep the privileged entry point and its imports outside the app workspace.
            code = "exec(compile(open(%r,'rb').read(),%r,'exec'))" % (helper, helper)
            args = action+' '+name
            if action in ('run','start','restart','deploy') or now:
                addr = usb.shell('ip -4 addr show wlan0')
                match = re.search(r'\binet\s+([0-9.]+)/', addr)
                if match:
                    args += ' '+str(ipaddress.IPv4Address(match[1]))
                elif now:
                    args += ' -'
            if now:
                args += ' --now'
            output = usb.shell(provision.PYTHON+shlex.quote(code)+' '+args)
            if not output.startswith('S1_OK '):
                raise RuntimeError(output or 'S1 project command failed')
            print(output[6:])
        finally:
            usb.checked('rm -f '+helper+' '+stage+'/bundle '+stage+'/payload && rmdir '+stage)

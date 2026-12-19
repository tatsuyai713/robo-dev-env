"""Paired deployment for independent S1 Zenoh projects."""
from contextlib import contextmanager
import fcntl
import json
import ipaddress
import os
from pathlib import Path
import re
import shlex
import stat
import socket
import subprocess
import sys

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'robot/s1/wifi'))
import provision
import units


def pack(bundle):
    files = []
    contents = []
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
            contents.append(data)
        if directory == 'bin' and len(files) != 1:
            raise ValueError('Expected one executable in bin/')
    return b''.join([json.dumps(files).encode(), b'\n', *contents])


def via_wifi():
    mode = os.environ.get('S1_APP_TRANSPORT','wifi')
    if mode not in ('wifi','usb'):
        raise ValueError('S1_APP_TRANSPORT must be wifi or usb')
    return mode == 'wifi'


def dispatch(action, name, bundle, uid, now=False, lines=100):
    if action not in ('deploy','start','stop','restart','status','enable','disable','installed','remove','check','logs') or not re.fullmatch('[a-z][a-z0-9_-]{0,48}', name):
        raise ValueError('Invalid S1 project command')
    if not re.fullmatch('s1-[a-f0-9]{12}|[A-Z0-9]{10,32}', uid):
        raise ValueError('Expected resolved S1 ID')
    payload = pack(bundle) if action == 'deploy' else None
    if via_wifi():
        import projects
        with projects.locked(uid), projects.connection(uid) as agent:
            # Require registration-only semantics. Launchers without this flag
            # reject the request before unpacking or starting an executable.
            arg = 2 if action == 'deploy' else lines if action == 'logs' else int(now)
            bulk = name == 'all' and action != 'installed'
            try:
                reply = projects.request(agent, 'bulk_'+action if bulk else action, name, arg, payload or b'')
            except RuntimeError as error:
                if bulk and 'Unknown project action' in str(error):
                    raise RuntimeError('一括操作には s1 setup と機体の再起動が必要です') from error
                if action == 'deploy' and 'Invalid project argument' in str(error):
                    raise RuntimeError('停止状態で登録するには s1 setup と機体の再起動が必要です') from error
                raise
            ports, result = reply['ports'], reply['result']
            show_result(uid, action, name, ports, result)
        return
    with staging(uid, payload, require_active=action in ('start', 'restart', 'deploy') or (action == 'enable' and now)) as (usb, command):
        args = action+' '+name
        if action in ('start','restart','deploy') or now:
            addr = wifi_address(usb)
            if addr or now:
                args += ' '+(addr or '-')
        if now:
            args += ' --now'
        if action == 'logs':
            args += ' - '+str(int(lines))
        output = usb.shell(command+' '+args)
        if not output.startswith('S1_OK '):
            if action in ('check','logs') and output.startswith('Traceback '):
                output = output.splitlines()[-1]
            if 'Not installed' in output:
                raise RuntimeError(f'{name} は機体に常駐登録されていません（s1 project deploy {name}）')
            raise RuntimeError(output or 'S1 project command failed')
        result, marker, snapshot = output[6:].rpartition('\nS1_PORTS ')
        if not marker:
            raise RuntimeError('Missing S1 app port snapshot: '+output)
        ports = json.loads(snapshot)
        show_result(uid, action, name, ports, json.loads(result) if action=='logs' else result)
        if action == 'check' and usb.pull(provision.HELPER) != Path(__file__).with_name('s1_project_device.py').read_bytes():
            print('The app manager used at boot is from another SDK version. Run s1 setup to update it.', file=sys.stderr)


def show_result(uid, action, name, ports, result):
    if not isinstance(ports, dict) or not all(
            re.fullmatch('[a-z][a-z0-9_-]{0,48}', app)
            and type(port) is int and 17678 <= port <= 65535
            for app, port in ports.items()):
        raise ValueError('Invalid S1 app port snapshot')
    provision.save(units.ROOT/uid/'app-ports.json', json.dumps(ports, sort_keys=True).encode())
    if action == 'logs':
        result = result or f'{name} のログはまだありません'
    if result.strip() == 'No installed apps':
        result = '機体に常駐登録したアプリはありません'
    print(result.rstrip())


def wifi_address(usb):
    addr = usb.shell('ip -4 addr show wlan0')
    match = re.search(r'\binet\s+([0-9.]+)/', addr)
    return str(ipaddress.IPv4Address(match[1])) if match else None


def observation_address(usb):
    """Prefer paired USB Ethernet for bench telemetry, never for TLS control."""
    import os
    mode = os.getenv('S1_BENCH_OBSERVATION', 'auto')
    if usb is None and mode in ('auto','wifi'):
        return None
    if usb is None and mode=='usb':
        raise ValueError('USB observation requires S1_APP_TRANSPORT=usb')
    if mode not in ('auto', 'wifi', 'usb'):
        raise ValueError('S1_BENCH_OBSERVATION must be auto, wifi or usb')
    if mode == 'wifi':
        return None
    match = re.search(r'\binet\s+([0-9.]+)/', usb.shell('ip -4 addr show rndis0'))
    if match:
        ip = ipaddress.IPv4Address(match[1])
        if ip.is_private and not (ip.is_loopback or ip.is_unspecified or ip.is_multicast):
            # A host may have several interfaces with the same private subnet.
            # Check that a new connection actually reached this paired device.
            endpoint = ip.packed[::-1].hex().upper()+':450D'
            def connected():
                rows = (line.split() for line in usb.shell('cat /proc/net/tcp').splitlines())
                return {row[2] for row in rows if len(row)>3 and row[1]==endpoint and row[3]=='01'}
            before = connected()
            try:
                with socket.create_connection((str(ip), 17677), timeout=.35):
                    if connected()-before:
                        return str(ip)
            except OSError:
                pass
    if mode == 'usb':
        raise RuntimeError('Cannot verify paired S1 USB Ethernet. Check rndis0.')
    return None


@contextmanager
def staging(uid, payload, require_active=False):
    if not re.fullmatch('s1-[a-f0-9]{12}|[A-Z0-9]{10,32}', uid):
        raise ValueError('Expected resolved S1 ID')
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
        if require_active and provision.DISABLED in paths:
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
            yield usb, provision.PYTHON+shlex.quote(code)
        finally:
            usb.checked('rm -f '+helper+' '+stage+'/bundle '+stage+'/payload && rmdir '+stage)


def start_supervised(name, seconds=None):
    """Run the checked, installed release under the Wi-Fi motion lease, until it ends, `seconds` pass,
    Ctrl+C, or the terminal closes (SIGTERM, SIGHUP). Without the lease the robot stops the app itself."""
    import projects
    import signal
    import time
    uid = subprocess.check_output([sys.executable, '-B', SDK/'robot/s1/wifi/units.py', 'resolve'], text=True).strip()
    previous = {sig: signal.signal(sig, signal.default_int_handler) for sig in (signal.SIGTERM, signal.SIGHUP)}
    stopped_by = None
    try:
        print(f'{uid} の {name} を監視付きで起動します…', flush=True)
        with projects.launch(uid, name, None, None) as app:
            limit = f'{seconds:g} 秒たつか、' if seconds else ''
            print(f'{name} を監視付きで起動しました。車輪とジンバルの指令は、この間だけ機体に届きます。\n'
                  f'アプリが終わるか、{limit}Ctrl+C を押すと止めます（端末を閉じる、Wi-Fi が切れる場合も止まります）。'
                  f'非常停止は別の端末で s1 estop stop。', flush=True)
            deadline = time.monotonic()+seconds if seconds else None
            try:
                while app.poll() is None:
                    if deadline and time.monotonic() >= deadline:
                        stopped_by = f'{seconds:g} 秒たったので'
                        break
                    response = app.agent.request('BENCH_KEEP')
                    if response != 'OK':
                        raise RuntimeError('機体が動作の許可（監視の継続）を拒否しました。s1 estop status で停止状態を確認してください')
                    time.sleep(.065)
            except KeyboardInterrupt:
                stopped_by = '中断の操作（Ctrl+C、端末の終了）があったので'
            finally:
                if app.code is None:
                    app.poll(cancel=True)
                print(app.log(), flush=True)
            if stopped_by:
                print(f'{name} を止めました（{stopped_by}）。登録は残っています（停止状態）。', flush=True)
                return
            if app.code:
                raise RuntimeError(f'{name} が終了コード {app.code} で終わりました')
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

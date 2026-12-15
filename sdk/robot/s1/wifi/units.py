"""Local Wi-Fi identities. USB serial numbers are not unique."""
from pathlib import Path
import hashlib
import argparse
import json
import subprocess
from contextlib import contextmanager
import fcntl
import os
import re
import sys
import tempfile

SDK_ROOT = Path(__file__).resolve().parents[3]
DEV_ENV = Path('/workspace') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'dev-env'
ROOT = DEV_ENV / 'artifacts/s1-pair'


def unit_id(key):
    if len(key) != 32:
        raise ValueError('invalid S1 pairing key')
    # A random 256-bit PSK already persists on the S1 across Launcher upgrades.
    return 's1-' + hashlib.sha256(b'S1 unit ID v1\0'+key).hexdigest()[:12]


def labels(root, units):
    result = {}
    for uid in units:
        path = root/uid/'serial'
        serial = path.read_text().strip() if path.is_file() else None
        if serial is not None and not re.fullmatch('[A-Z0-9]{10,32}', serial):
            raise ValueError(f'Invalid serial in {path}')
        if serial and serial in result.values():
            raise ValueError(f'Ambiguous S1 serial: {serial}')
        result[uid] = serial or uid
    return result


def refresh_usb(units):
    from provision import USB, pairing_key, remember_serial
    usb = USB('auto')
    key = pairing_key(usb)
    if key is None:
        raise ValueError('USB S1 is not paired')
    uid = select(units, unit_id(key))
    if (ROOT/uid/'key').read_bytes() != key:
        raise ValueError('S1 ID collision')
    with (ROOT/uid/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        serial = usb.robot_serial()
        if not serial:
            raise ValueError('No hardware serial returned. Existing registration unchanged.')
        remember_serial(ROOT/uid, serial)


def inventory(root):
    result = {}
    for folder in sorted(root.iterdir()):
        if folder.is_symlink() or not (folder/'key').is_file() or not (folder/'address').is_file():
            continue
        uid = unit_id((folder/'key').read_bytes())
        if folder.name != uid:
            if folder.name.startswith('s1-') or (root/uid).exists():
                raise ValueError(f'Conflicting S1 identity in {folder}')
            with (folder/'lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                folder.rename(root/uid)
        result[uid] = (root/uid/'address').read_text().strip()
    names = labels(root, result)
    listing = 'S1 ID             Wi-Fi IPv4 (setup)\n' + ''.join(
        f'{names[uid]}   {ip}\n' for uid,ip in result.items())
    dest = root/'devices.txt'
    if not dest.exists() or dest.read_text() != listing:
        with tempfile.NamedTemporaryFile(mode='w',dir=root,delete=False) as tmp:
            tmp.write(listing)
        os.replace(tmp.name,dest)
    return result


def select(units, requested=None):
    if requested:
        if requested in units:
            return requested
        raise ValueError('Unknown S1 ID. Run s1 list')
    if len(units) == 1:
        return next(iter(units))
    if not units:
        raise ValueError('No paired S1. Run s1 setup')
    raise ValueError('Multiple S1 units. Run s1 list, then s1 select ID')


@contextmanager
def live_session(uid, ros2):
    """A held lock identifies a running gateway even across PID namespaces."""
    path = ROOT/uid/'session.json'
    if not (path.parent/'key').is_file():
        yield
        return
    with path.open('w') as stream:
        json.dump(dict(ros2=ros2, domain=os.getenv('ROS_DOMAIN_ID','78'),
                       port=os.getenv('S1_ROS_PORT','7458')), stream)
        stream.flush()
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def session(uid):
    try:
        with (ROOT/uid/'session.json').open() as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return json.load(stream)
    except FileNotFoundError:
        pass
    return None


def probe(cmd, **env):
    try:
        result = subprocess.run(cmd, env={**os.environ, **env}, capture_output=True,
                                text=True, timeout=7)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 0:
        return result.stdout.strip()
    return None


def info(uid, address, current):
    print('ID:', labels(ROOT, [uid])[uid], '(selected)' if current == uid else '')
    print('Setup IPv4:', address)
    nodes = probe([SDK_ROOT/'s1', 'node', 'list'])
    print('Wi-Fi peers (domain 78, all visible devices):')
    graph = [n for n in (nodes or '').splitlines() if n.startswith('/') and not n.startswith('/sim/')]
    print('\n'.join(graph) or 'No visible nodes. Check Wi-Fi and Zenoh discovery.')
    active = session(uid)
    if not active:
        result = probe([SDK_ROOT/'s1', 'wifi-status', uid])
        print(result or 'Live status unavailable (offline, busy, or SDK not configured).')
        return
    print('Gateway: active')
    if not active['ros2']:
        print('ROS 2 bridge: disabled')
        return
    print('ROS_DOMAIN_ID:', active['domain'], ' S1_ROS_PORT:', active['port'])
    # Use a direct graph query. A daemon could be connected to a different domain.
    nodes = probe(['bash', '-c', 'source /opt/ros/jazzy/setup.bash && source "$1" && '
                   'exec ros2 node list --no-daemon --spin-time 1', 's1-info',
                   SDK_ROOT/'robot/s1/ros2/zenoh.bash'],
                  ROS_DOMAIN_ID=active['domain'], S1_ROS_PORT=active['port'])
    if nodes is None or session(uid) != active:
        print('ROS 2 nodes: unavailable')
        return
    graph = sorted(line for line in nodes.splitlines()
                   if line.startswith('/') and not line.startswith('/sim/'))
    print(f'ROS 2 nodes visible to bridge ({len(graph)}):')
    for node in graph:
        print(' ', node)


def device_shell(uid):
    from provision import USB, KEY
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('s1 shell requires an interactive terminal.')
    with (ROOT/uid/'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('S1 is busy. End the current session first.') from None
        subprocess.run([SDK_ROOT/'s1', 'usb', 'auto'], check=True)
        usb = USB('auto')
        # ADB serial numbers can be identical across S1 units.
        if KEY not in usb.inspect([KEY]) or unit_id(usb.pull(KEY)) != uid:
            raise ValueError('USB device does not match the paired S1 ID. Check s1 list.')
        print(f'{labels(ROOT,[uid])[uid]} USB Android shell (root). Type exit to disconnect.', flush=True)
        result = subprocess.run([DEV_ENV/'scripts/workspace', 'exec', 's1-adb', *usb.adb, 'shell'])
        if result.returncode:
            raise SystemExit(result.returncode)


def main():
    os.umask(0o077)
    action = sys.argv[1]
    parser = argparse.ArgumentParser(prog='s1 '+action, description={
        'select':'Remember a paired ID for this workspace.',
        'list':'List paired devices. * marks the current target.',
        'shell':'Open the Android root shell on one paired USB S1. An explicit ID does not change selection.',
        'resolve':'Validate an explicit or selected ID.',
        'id':'Print the current target ID.',
        'info':'Inspect the selected device or another paired ID without selecting it.'
    }[action])
    if action in ('select', 'info', 'resolve', 'shell'):
        parser.add_argument('uid', metavar='ID', nargs=None if action == 'select' else '?')
    if action == 'list':
        parser.add_argument('--usb', action='store_true', help='Read the paired robot hardware SN via USB')
        parser.add_argument('--ids', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(sys.argv[2:])
    ROOT.mkdir(parents=True,exist_ok=True)
    if action == 'list' and args.usb:
        subprocess.run([SDK_ROOT/'s1', 'usb', 'auto'], check=True)
    saved = ROOT/'selected'
    with (ROOT/'.registry.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        units = inventory(ROOT)
        if action == 'list' and args.usb:
            refresh_usb(units)
            units = inventory(ROOT)
        names = labels(ROOT, units)
        internal = {label: uid for uid, label in names.items()}
        def resolve(value):
            return internal.get((value or '').upper(), value)
        override = resolve(os.getenv('S1_ID'))
        current = override or (saved.read_text().strip() if saved.exists() else None)
        if not current and len(units) == 1:
            current = next(iter(units))
        if action == 'list':
            if args.ids:
                print(*names.values(), sep='\n')
                return
            print('  S1 ID             Wi-Fi IPv4 (setup)')
            for uid, address in units.items():
                print('*' if uid == current else ' ', names[uid], ' ', address)
            if not units:
                print('No paired S1.')
            elif current not in units:
                print('No valid selection. Use s1 select ID.')
            if override:
                print('Target overridden by S1_ID')
            return
        uid = select(units, resolve(getattr(args, 'uid', None)) or current)
        if action == 'select':
            if override and override != uid:
                parser.error('S1_ID overrides selection. Run unset S1_ID first.')
            with tempfile.NamedTemporaryFile(mode='w',dir=ROOT,delete=False) as tmp:
                tmp.write(uid+'\n')
            os.replace(tmp.name, saved)
            print('Selected:', names[uid])
            return
    if action == 'shell':
        device_shell(uid)
    elif action in ('id', 'resolve'):
        print(names[uid] if action == 'id' else uid)
    else:
        info(uid, units[uid], current)


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc))

"""Local Wi-Fi identities. USB serial numbers are not unique."""
from pathlib import Path
import hashlib
import argparse
import json
import subprocess
import fcntl
import os
import re
import sys
import tempfile

SDK_ROOT = Path(__file__).resolve().parents[3]
DEV_ENV = Path('/robo-dev-env/dev-env') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'dev-env'
WORK = Path('/robo-dev-env/workspace') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'workspace'
ROOT = WORK / 'settings/s1-pair'


def namespace(uid):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',uid):
        raise ValueError('Expected a resolved S1 ID')
    return '/s1_' + uid.replace('-', '_')


def free_port():
    import socket
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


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


def paired_id(root, units, key):
    fallback = unit_id(key)
    for uid in units:
        if (root/uid/'key').read_bytes() == key:
            return uid
    return fallback


def refresh_usb(units):
    from provision import USB, pairing_key, remember_serial
    usb = USB('auto')
    key = pairing_key(usb)
    if key is None:
        raise ValueError('USB S1 is not paired')
    uid = select(units, paired_id(ROOT, units, key))
    if (ROOT/uid/'key').read_bytes() != key:
        raise ValueError('S1 ID collision')
    with (ROOT/uid/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        serial = usb.robot_serial()
        if not serial:
            raise ValueError('No hardware serial returned. Existing registration unchanged.')
        remember_serial(ROOT/uid, serial)


def inventory(root):
    result = {}
    for folder in sorted(root.iterdir()):
        if folder.is_symlink() or not (folder/'key').is_file() or not (folder/'address').is_file():
            continue
        legacy = unit_id((folder/'key').read_bytes())
        uid = labels(root, [folder.name])[folder.name] if (folder/'serial').is_file() else legacy
        if folder.name != uid:
            if (folder.name.startswith('s1-') and folder.name != legacy) or os.path.lexists(root/uid):
                raise ValueError(f'Conflicting S1 identity in {folder}')
            with (folder/'lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                folder.rename(root/uid)
                saved = root/'selected'
                if saved.is_file() and saved.read_text().strip() in (folder.name, legacy):
                    with tempfile.NamedTemporaryFile(mode='w',dir=root,delete=False) as tmp:
                        tmp.write(uid+'\n')
                    os.replace(tmp.name,saved)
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
        raise ValueError(f'{requested} というペアリング済みの S1 はありません。s1 list で ID を確認してください')
    if len(units) == 1:
        return next(iter(units))
    if not units:
        raise ValueError('ペアリング済みの S1 がありません。先に s1 setup を実行してください')
    raise ValueError('ペアリング済みの S1 が複数あります。s1 list で ID を確認して s1 select ID で選んでください')


def peer_ids():
    # Discovery must never migrate a provisional pairing or contend with setup.
    if not ROOT.exists():
        return []
    return sorted(d.name for d in ROOT.iterdir()
                  if not d.is_symlink() and (d/'key').is_file() and (d/'address').is_file()
                  and re.fullmatch(r'[A-Z0-9]{10,32}|s1-[0-9a-f]{12}', d.name)
                  and labels(ROOT, [d.name])[d.name] == d.name)


def reachable_endpoints(endpoints, timeout=0.25):
    """Bound discovery across all paired IPv4 endpoints to one shared deadline."""
    import selectors
    import socket
    import time
    import errno
    from contextlib import ExitStack
    deadline = time.monotonic() + timeout
    ready = set()
    with ExitStack() as stack:
        selector = stack.enter_context(selectors.DefaultSelector())
        for endpoint in dict.fromkeys(endpoints):
            host, port = endpoint[4:].rsplit(':', 1)
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            sock.setblocking(False)
            result = sock.connect_ex((host, int(port)))
            if result == 0:
                ready.add(endpoint)
            elif result in (errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY):
                selector.register(sock, selectors.EVENT_WRITE, endpoint)
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            for key, _ in selector.select(remaining):
                selector.unregister(key.fileobj)
                result = key.fileobj.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if result == 0:
                    ready.add(key.data)
    return [ep for ep in endpoints if ep in ready]


def duck_endpoints():
    sys.path.insert(0, str(SDK_ROOT/'tools'))
    try:
        from duck_peers import endpoints
        return endpoints()
    finally:
        sys.path.pop(0)


def robot_endpoints(uid, app_port=None, *, observation_ip=None):
    import ipaddress
    try:
        address = (ROOT/uid/'address').read_text().strip()
    except FileNotFoundError:
        # A simultaneous restore or serial migration removed the entry.
        return []
    ip = ipaddress.IPv4Address(address)
    if not ip.is_private or ip.is_multicast or ip.is_unspecified:
        raise ValueError('Expected private S1 address')
    # Only the four built-in publishers listen on both interfaces. User
    # projects and the temporary app still listen on Wi-Fi and loopback.
    builtins = {17674, 17675, 17676, 17677}
    media = ipaddress.IPv4Address(observation_ip) if observation_ip else ip
    ports = builtins.copy()
    if app_port is not None:
        ports.add(app_port)
    manifest = ROOT/uid/'app-ports.json'
    if manifest.is_file():
        ports.update(json.loads(manifest.read_text()).values())
    return [f'tcp/{media if p in builtins else ip}:{p}' for p in sorted(ports) if 1024<=p<=65535]


def peer_config(ids=None, include_sim=False, *, snapshot=False, duck_only=False, app_port=None, observation_ip=None):
    endpoints = duck_endpoints() if ids is None else []
    robots = peer_ids() if ids is None and not duck_only else ids or []
    if observation_ip and len(robots)!=1:
        raise ValueError('USB observation requires one paired S1')
    for uid in robots:
        endpoints.extend(robot_endpoints(uid, app_port, observation_ip=observation_ip))
    if snapshot:
        endpoints = reachable_endpoints(endpoints)
    autoconnect = '[]'
    if include_sim and os.getenv('ZENOH_ROUTER'):
        endpoints.insert(0, os.environ['ZENOH_ROUTER'])
        # The router only introduces SIM peers, it does not relay between them.
        autoconnect = '["router","peer"]'
    return ('mode="peer";listen/endpoints=["tcp/127.0.0.1:0"];scouting/multicast/enabled=false;'
            'scouting/gossip/enabled=true;scouting/gossip/autoconnect='+autoconnect+';'
            'open/return_conditions/connect_scouted=false;'
            'connect/timeout_ms=350;connect/exit_on_failure=false;'
            'connect/endpoints='+json.dumps(endpoints))


def direct(uid):
    os.environ.pop('ROS_DOMAIN_ID', None)
    os.environ.pop('ZENOH_CONNECT', None)
    os.environ.pop('ZENOH_ROUTER',None)
    os.environ.pop('ZENOH_SESSION_CONFIG_URI',None)
    os.environ.update(RMW_IMPLEMENTATION='rmw_zenoh_cpp',
                      ZENOH_ROUTER_CHECK_ATTEMPTS='-1',ZENOH_CONFIG_OVERRIDE=peer_config([uid]),
                      S1_NAMESPACE=namespace(uid))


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
    prefix = namespace(uid)
    print('ROS 2', prefix)
    nodes = probe([SDK_ROOT/'s1','node','list'])
    graph = [n for n in (nodes or '').splitlines() if n.startswith(prefix+'/')]
    print('\n'.join(graph) or 'No onboard nodes visible.')
    print(probe([SDK_ROOT/'s1','wifi-status',uid]) or 'TLS status unavailable.')


def request_power(usb, uid, action):
    if action not in ('reboot', 'poweroff'):
        raise ValueError('Unknown power action')
    usb.checked('sync')
    if action == 'reboot':
        usb.run(usb.adb + ['reboot'])
    else:
        usb.shell('/system/bin/reboot -p')
    print(uid, action, 'requested. Check the device power indicator.')


def restored_power(action, requested):
    """Called under the registry lock after restore removed the pairing key."""
    from provision import USB, KEY
    subprocess.run([SDK_ROOT/'s1', 'usb', 'auto'], check=True)
    usb = USB('auto')
    if KEY in usb.inspect([KEY]):
        raise ValueError('USB S1 is paired. Check s1 list and select the matching ID.')
    serial = usb.robot_serial()
    if requested and (not serial or requested.upper() != serial):
        raise ValueError('USB S1 does not match the requested hardware serial.')
    request_power(usb, serial or 'USB L1860', action)


def device_shell(uid, action="shell"):
    from provision import USB, KEY
    if action == "shell" and (not sys.stdin.isatty() or not sys.stdout.isatty()):
        raise ValueError('s1 shell requires an interactive terminal.')
    with (ROOT/uid/'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('S1 is busy. End the current session first.') from None
        subprocess.run([SDK_ROOT/'s1', 'usb', 'auto'], check=True)
        usb = USB('auto')
        # ADB serial numbers can be identical across S1 units.
        if KEY not in usb.inspect([KEY]) or usb.pull(KEY) != (ROOT/uid/'key').read_bytes():
            raise ValueError('USB device does not match the paired S1 ID. Check s1 list.')
        if action in ('reboot', 'poweroff'):
            request_power(usb, uid, action)
            return
        print(f'{labels(ROOT,[uid])[uid]} USB Android shell (root). Type exit to disconnect.', flush=True)
        result = subprocess.run([DEV_ENV/'scripts/workspace', 'exec', 's1-adb', *usb.adb, 'shell'])
        if result.returncode:
            raise SystemExit(result.returncode)


def wifi_control(uid, action):
    import projects
    if action in ('poweroff','reboot'):
        with projects.locked(uid), projects.connection(uid) as agent:
            if agent.request(action.upper()) != 'ACCEPTED':
                raise ValueError('Wi-Fi 電源操作に対応するランチャーが必要です。s1 setup と再起動を確認してください。')
        print(uid, action, 'requested. Check the device power indicator.')
        return
    print('S1 Wi-Fi SDK console  |  id, uptime, ps, df, installed, status NAME, logs NAME, check NAME, exit')
    while True:
        try:
            parts = input('s1> ').split()
        except EOFError:
            return
        if not parts:
            continue
        if parts == ['exit']:
            return
        if len(parts)==1 and parts[0] in ('id','uptime','ps','df','installed'):
            cmd, name = ('installed','all') if parts[0]=='installed' else ('diagnostic',parts[0])
        elif len(parts)==2 and parts[0] in ('status','logs','check') and re.fullmatch('[a-z][a-z0-9_-]{0,48}',parts[1]):
            cmd, name = parts
        else:
            print('Unknown SDK command')
            continue
        with projects.locked(uid), projects.connection(uid) as agent:
            print(projects.request(agent,cmd,name,100 if cmd=='logs' else 0)['result'])


def main():
    os.umask(0o077)
    action = sys.argv[1]
    if action == 'peers':
        ids = peer_ids()
        combined = '--sim' in sys.argv
        if ids or '--if-paired' not in sys.argv or (combined and duck_endpoints()):
            duck_only = '--duck' in sys.argv
            print(peer_config(None if combined or duck_only else ids, include_sim=combined, duck_only=duck_only,
                              snapshot='--snapshot' in sys.argv or
                              ('--if-paired' in sys.argv and '--watch' not in sys.argv)))
        return
    parser = argparse.ArgumentParser(prog='s1 '+action, description={
        'reboot':'Wi-Fi で S1 を再起動します。',
        'poweroff':'Wi-Fi で S1 の電源を切ります。',
        'select':'このワークスペースで使う、ペアリング済みの S1 の ID を保存します。',
        'list':'ペアリング済みの S1 の一覧を表示します。* は選択中の機体です。',
        'shell':'Wi-Fi で SDK 診断コンソールを開きます。ID を指定しても選択は変わりません。',
        'resolve':'指定した ID か選択中の ID を確かめます。',
        'id':'選択中の S1 の ID を表示します。',
        'info':'選択中か指定した S1 の情報と ROS 2 のノードを表示します（選択は変わりません）。'
    }[action])
    if action in ('select', 'info', 'resolve', 'shell', 'reboot', 'poweroff'):
        parser.add_argument('uid', metavar='ID', nargs=None if action == 'select' else '?')
    if action in ('shell','reboot','poweroff'):
        parser.add_argument('--usb', action='store_true', help='USB 保守用。shell は Android root シェル')
    if action == 'list':
        parser.add_argument('--usb', action='store_true', help='USB でペアリング済みの機体のシリアル番号を読み直す')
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
        for uid in units:
            internal[unit_id((ROOT/uid/'key').read_bytes()).upper()] = uid
        def resolve(value):
            return internal.get((value or '').upper(), value)
        override = resolve(os.getenv('S1_ID'))
        current = override or resolve(saved.read_text().strip() if saved.exists() else None)
        if not current and len(units) == 1:
            current = next(iter(units))
        if action == 'list':
            if args.ids:
                print(*names.values(), sep='\n')
                return
            print('  S1 ID             Wi-Fi IPv4（setup 時）')
            for uid, address in units.items():
                print('*' if uid == current else ' ', names[uid], ' ', address)
            if not units:
                print('ペアリング済みの S1 はありません（s1 setup）。')
            elif current not in units:
                print('有効な選択がありません。s1 select ID で選んでください。')
            if override:
                print('環境変数 S1_ID の機体を使います（選択より優先）')
            return
        requested = resolve(getattr(args, 'uid', None)) or current
        if action in ('reboot', 'poweroff') and (not units or (requested and requested not in units)):
            # A saved key-derived alias cannot identify a restored robot.
            if not args.uid and not override and requested and requested.startswith('s1-'):
                requested = None
            return restored_power(action, requested)
        uid = select(units, requested)
        if action == 'select':
            if override and override != uid:
                parser.error('環境変数 S1_ID が選択より優先されています。先に unset S1_ID を実行してください')
            with tempfile.NamedTemporaryFile(mode='w',dir=ROOT,delete=False) as tmp:
                tmp.write(uid+'\n')
            os.replace(tmp.name, saved)
            print('選択しました:', names[uid])
            return
    if action in ('shell', 'reboot', 'poweroff'):
        (device_shell if args.usb else wifi_control)(uid, action)
    elif action in ('id', 'resolve'):
        print(names[uid] if action == 'id' else uid)
    else:
        info(uid, units[uid], current)


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc))

"""Cache private robot endpoints for discovery from Docker, where multicast may not cross NAT."""
from contextlib import contextmanager, ExitStack
from datetime import datetime
import fcntl
import json
import re
import subprocess
import sys
import time
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import tempfile

DEV = Path('/robo-dev-env/dev-env') if Path(__file__).resolve().parents[1] == Path('/sdk') else Path(__file__).resolve().parents[2]/'dev-env'
WORK = Path('/robo-dev-env/workspace') if DEV == Path('/robo-dev-env/dev-env') else DEV.parent/'workspace'
ROOT = DEV/'artifacts/duck-peers'
TOPICS = '^/duck_[0-9a-f]{12}/'


def selected_target(work):
    """Terminal override, workspace selection, or the only registered robot."""
    if os.getenv('DUCK_ID'):
        return os.environ['DUCK_ID']
    selected = work/'settings/duck-ssh-target'
    if selected.is_file():
        return selected.read_text().strip()
    registry = work/'settings/duck-targets'
    if registry.is_file():
        entries = set(registry.read_text().splitlines()) - {''}
        if len(entries) == 1:
            return entries.pop()
    return None


def endpoint(target, name):
    return ROOT/hashlib.sha256((target+'/'+name).encode()).hexdigest()


def robot_ip(target):
    host = target.split('@')[1]
    try:
        ip = ipaddress.IPv4Address(socket.gethostbyname(host))
    except OSError as exc:  # socket.gaierror: "[Errno -5] No address associated with hostname"
        raise ValueError(f'{host} の IP アドレスがわかりません（{exc.strerror or exc}）。USER@HOST と機体のネットワークを確認し、'
                         f'duck setup {target} で接続を確かめてください') from None
    if not ip.is_private or ip.is_multicast or ip.is_unspecified:
        raise ValueError(f'{host} は {ip} で、プライベートな（家庭や研究室の LAN の）アドレスではありません。'
                         'Microduck は同じ LAN の機体だけに接続します')
    return ip


def load(path):
    """Return the endpoint and its SSH target. Older files have no second line."""
    if not re.fullmatch('[a-f0-9]{64}',path.name) or path.is_symlink():
        return None
    try:
        value, *target = path.read_text().splitlines() or ['']
    except FileNotFoundError:
        return None
    match = re.fullmatch(r'tcp/([0-9.]+):(2[0-9]{4})',value.strip())
    if match:
        ip = ipaddress.IPv4Address(match[1])
        if ip.is_private and not ip.is_multicast and not ip.is_unspecified:
            return value.strip(), target[0].strip() if target else None


def replace_text(path, text):
    """Write text atomically (temporary file in the same folder, then rename)."""
    with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,prefix=f'.{path.name}.',delete=False) as temp:
        temp.write(text)
    os.replace(temp.name,path)


def write(path, value, target):
    with tempfile.NamedTemporaryFile(mode='w',dir=ROOT,delete=False) as temp:
        temp.write(f'{value}\n{target}\n')
    os.replace(temp.name,path)


def reserve(target, name, temporary):
    ip = robot_ip(target)
    ROOT.mkdir(parents=True,exist_ok=True)
    path = endpoint(target, secrets.token_hex(20) if temporary else name)
    with (ROOT/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        previous = path.read_text().strip() if path.exists() else None
        used = {int(e.rsplit(':',1)[1]) for e in endpoints() if e.startswith('tcp/'+str(ip)+':')}
        if previous and previous.startswith('tcp/'+str(ip)+':'):
            value = previous.splitlines()[0]
            if previous == value:
                write(path, value, target)
            return path, int(value.rsplit(':',1)[1]), previous
        start = 20000+secrets.randbelow(10000)
        port = next(p for i in range(10000) if (p:=20000+(start+i)%10000) not in used)
        write(path, f'tcp/{ip}:{port}', target)
        return path, port, previous


def endpoints():
    return sorted({entry[0] for path in ROOT.glob('*') if (entry:=load(path))})


def target_endpoints(target):
    """All saved app ports of one robot, at its current address."""
    ip = robot_ip(target)
    legacy = {endpoint(target,p.name) for p in (WORK/'microduck/app').glob('*')}
    ports = {entry[0].rsplit(':',1)[1] for path in ROOT.glob('*') if (entry:=load(path)) and
             (entry[1] == target or
              (entry[1] is None and (path in legacy or entry[0].startswith(f'tcp/{ip}:'))))}
    if not ports:
        raise ValueError(f'この PC から {target} に配布したアプリがありません。先に duck project deploy NAME を実行してください')
    return [f'tcp/{ip}:{port}' for port in sorted(ports)]


def running_endpoints(target):
    from robot.s1.wifi.units import reachable_endpoints
    peers = target_endpoints(target)
    # systemd may report active before Zenoh binds its socket. A refused
    # connection returns immediately, so retry within the same two-second budget.
    deadline = time.monotonic() + 2
    while not reachable_endpoints(peers, max(0., deadline - time.monotonic())):
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(.1, remaining))
            continue
        raise RuntimeError(f'{target} で動いているアプリにつながりません（No running application: {", ".join(peers)}）。'
                           'duck project installed か duck bridge status で確かめて、アプリを起動するか '
                           'duck bridge deploy を実行してください')
    return peers


def peer_config(addresses):
    # The other discovery paths stay off, so only the given robot is visible.
    return ('mode="peer";listen/endpoints=["tcp/127.0.0.1:0"];scouting/multicast/enabled=false;'
            'scouting/gossip/enabled=true;scouting/gossip/autoconnect=[];'
            'open/return_conditions/connect_scouted=false;connect/timeout_ms=-1;'
            'connect/retry={period_init_ms:100,period_max_ms:250,period_increase_factor:1.5};'
            'connect/exit_on_failure=false;connect/endpoints='+json.dumps(addresses))


def recorder(path, addresses, name):
    """Record every topic below the namespace of the robot at these endpoints."""
    from observation import observe
    return observe.recorder(path, ['dev','bash','-ec',
        'unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER ROS_DOMAIN_ID; exec "$@"','record',
        *observe.BAG, '--output',observe.inside(path),'--regex',TOPICS], name=name,
        env=('ZENOH_CONFIG_OVERRIDE='+peer_config(addresses),'ZENOH_ROUTER_CHECK_ATTEMPTS=-1'))


def received(path, namespace=None):
    """Message counts of exactly one robot. Anything else is a failed recording."""
    from observation import observe
    counts = {t:n for t,n in observe.counts(path).items() if n}
    robots = sorted({'/'+t.split('/')[1] for t in counts})
    if not robots or (namespace and namespace not in robots):
        raise RuntimeError(f'{namespace or "Microduck"} から何も受信できませんでした。Wi-Fi の接続と {path} を確認してください')
    if len(robots) != 1:
        raise RuntimeError(f'2 台以上の機体を記録しました: {" ".join(robots)}')
    return robots[0], counts


def bench(name, address, command, payload, show):
    """Run one SSH bench command while recording. Keep a report even on failure."""
    from observation import observe
    folder = WORK/'microduck/results/sessions'/name
    run = folder/datetime.now().strftime('bench-%Y%m%d-%H%M%S-%f')
    run.mkdir(parents=True)
    log = run/'app.log'
    result = dict(mode='bench',namespace=None,session=run.name,success=False,
                  digest=hashlib.sha256(payload).hexdigest())
    try:
        with ExitStack() as stack:
            alive = stack.enter_context(recorder(run/'recording',[address],'microduck-'+run.name))
            if show:
                stack.enter_context(live([address]))
            upload = stack.enter_context(tempfile.TemporaryFile())
            upload.write(payload)
            upload.seek(0)
            output = stack.enter_context(log.open('wb'))
            tail = stack.enter_context(log.open(errors='replace'))
            app = subprocess.Popen(command,stdin=upload,stdout=output,stderr=subprocess.STDOUT)
            try:
                checked = time.monotonic()
                while (code:=app.poll()) is None:
                    print(tail.read(),end='',flush=True)
                    if time.monotonic()-checked > 1:
                        alive()
                        checked = time.monotonic()
                    time.sleep(.1)
                # Let the last samples reach the recorder before it stops.
                time.sleep(.5)
            finally:
                if app.poll() is None:
                    app.terminate()
                    try:
                        app.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        app.kill()
                        app.wait()
                print(tail.read(),end='',flush=True)
            found = re.search(r'^Namespace: (/duck_[0-9a-f]{12})\r?$',log.read_text(errors='replace'),re.M)
            result['namespace'] = found[1] if found else None
            if code:
                raise subprocess.CalledProcessError(code,'duck bench '+name)
        result['namespace'], result['counts'] = received(run/'recording',result['namespace'])
        result['success'] = True
    except BaseException as exc:
        result['error'] = str(exc) or type(exc).__name__
        raise
    finally:
        text = json.dumps(result,indent=2)+'\n'
        replace_text(run/'report.json',text)
        if result['success']:
            replace_text(folder/'bench.json',text)
        print(text,end='',flush=True)
        print('Session',run,file=sys.stdout if result['success'] else sys.stderr,flush=True)
    print('./sdk/observe replay',run/'recording')


@contextmanager
def live(addresses):
    """Own a read-only viewer bridge. Yield a check that raises when it stopped."""
    from foxglove_probe import check_websocket
    workspace = DEV/'scripts/workspace'
    subprocess.run([workspace,'up','-d','--no-recreate','--no-build','--pull','never',
                    '--wait','gateway','browser','lichtblick'], check=True)
    # Older Desktop installations expose only the original dedicated viewer
    # URL. Coordinate its use with S1 sessions without replacing any session.
    modern = '/duck-live' in subprocess.check_output(
        [workspace,'exec','-T','gateway','cat','/etc/nginx/nginx.conf'],text=True)
    alias = 'duck' if modern else 's1'
    stage = DEV/'artifacts'/(alias+'-lichtblick')
    stage.mkdir(parents=True,exist_ok=True)
    name = 'robot-dev-duck-view-'+secrets.token_hex(5)
    with (stage/'session.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('ほかのライブ表示が開いています。先にそちらを Ctrl+C で閉じてください') from None
        command=[workspace,'run','--rm','--no-deps','--pull','never','--use-aliases','-T',
                 '--name',name,'-e','ZENOH_CONFIG_OVERRIDE='+peer_config(addresses),
                 '-e','ZENOH_ROUTER_CHECK_ATTEMPTS=-1']
        if modern:
            command+=['duck-foxglove','bash','-ec',
                'unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER ROS_DOMAIN_ID; '
                'exec /opt/ros/jazzy/lib/foxglove_bridge/foxglove_bridge --ros-args '
                '-p port:=8765 -p "capabilities:=[connectionGraph]" -p sysinfo:=false']
        else:
            command+=['-e','S1_NAMESPACE=/duck','s1-foxglove']
        proc=subprocess.Popen(command,start_new_session=True)
        try:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError('Microduck viewer exited during startup')
                try:
                    if DEV == Path('/robo-dev-env/dev-env'):
                        with socket.create_connection((name,8765),timeout=.25) as sock:
                            check_websocket(sock,name,8765)
                            break
                    elif subprocess.run([workspace,'exec','-T','gateway','bash','-c',
                                          f'exec 3<>/dev/tcp/{alias}-foxglove/8765'],stderr=subprocess.DEVNULL).returncode==0:
                        break
                except OSError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('Microduck viewer failed to open port 8765')
            url=('https://gateway:8080/?robot=microduck&source=robotd&openIn=web'
                 '&ds=foxglove-websocket&ds.url=wss%3A%2F%2Fgateway%3A8080%2F'+alias+'-live')
            subprocess.run([workspace,'exec','-T','-d','browser','/usr/bin/google-chrome','--app='+url],check=True)
            def check():
                if proc.poll() is not None:
                    raise RuntimeError('Microduck viewer exited during execution')
            yield check
            check()
        finally:
            if proc.poll() is None:
                subprocess.run(['docker','stop','-t','5',name],check=True)
                proc.wait(timeout=15)

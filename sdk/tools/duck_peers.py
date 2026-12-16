"""Cache private robot endpoints for discovery from Docker, where multicast may not cross NAT."""
from contextlib import contextmanager
import fcntl
import json
import subprocess
import time
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import tempfile

DEV = Path('/workspace') if Path(__file__).resolve().parents[1] == Path('/sdk') else Path(__file__).resolve().parents[2]/'dev-env'
ROOT = DEV/'artifacts/duck-peers'


def endpoint(target, name):
    return ROOT/hashlib.sha256((target+'/'+name).encode()).hexdigest()


def reserve(target, name, temporary):
    ip = ipaddress.IPv4Address(socket.gethostbyname(target.split('@')[1]))
    if not ip.is_private or ip.is_multicast or ip.is_unspecified:
        raise ValueError('Expected a private Microduck address')
    ROOT.mkdir(parents=True,exist_ok=True)
    path = endpoint(target, secrets.token_hex(20) if temporary else name)
    with (ROOT/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        previous = path.read_text().strip() if path.exists() else None
        used = {int(e.rsplit(':',1)[1]) for e in endpoints() if e.startswith('tcp/'+str(ip)+':')}
        if previous and previous.startswith('tcp/'+str(ip)+':'):
            return path, int(previous.rsplit(':',1)[1]), previous
        start = 20000+secrets.randbelow(10000)
        port = next(p for i in range(10000) if (p:=20000+(start+i)%10000) not in used)
        with tempfile.NamedTemporaryFile(mode='w',dir=ROOT,delete=False) as temp:
            temp.write(f'tcp/{ip}:{port}')
        os.replace(temp.name,path)
        return path, port, previous


def endpoints():
    import re
    peers=[]
    for path in ROOT.glob('*'):
        if not re.fullmatch('[a-f0-9]{64}',path.name) or path.is_symlink():
            continue
        try:
            value = path.read_text().strip()
        except FileNotFoundError:
            continue
        match = re.fullmatch(r'tcp/([0-9.]+):(2[0-9]{4})',value)
        if match:
            ip = ipaddress.IPv4Address(match[1])
            if ip.is_private and not ip.is_multicast and not ip.is_unspecified:
                peers.append(value)
    return sorted(set(peers))


@contextmanager
def live(address):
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
    config = ('mode="peer";listen/endpoints=["tcp/127.0.0.1:0"];scouting/multicast/enabled=false;'
              'scouting/gossip/enabled=true;scouting/gossip/autoconnect=[];'
              'open/return_conditions/connect_scouted=false;connect/timeout_ms=-1;'
              'connect/retry={period_init_ms:100,period_max_ms:250,period_increase_factor:1.5};'
              'connect/exit_on_failure=false;connect/endpoints='+json.dumps([address]))
    name = 'robot-dev-duck-view-'+secrets.token_hex(5)
    with (stage/'session.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        command=[workspace,'run','--rm','--no-deps','--pull','never','--use-aliases','-T',
                 '--name',name,'-e','ZENOH_CONFIG_OVERRIDE='+config,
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
                    if DEV == Path('/workspace'):
                        with socket.create_connection((name,8765),timeout=.25) as sock:
                            check_websocket(sock,name,8765)
                            break
                    elif subprocess.run([workspace,'exec','-T','gateway','bash','-c',
                                          f'exec 3<>/dev/tcp/{alias}-foxglove/8765']).returncode==0:
                        break
                except OSError:
                    pass
                time.sleep(.1)
            else:
                raise RuntimeError('Microduck viewer failed to open port 8765')
            url=('https://gateway:8080/?robot=microduck&source=robotd&openIn=web'
                 '&ds=foxglove-websocket&ds.url=wss%3A%2F%2Fgateway%3A8080%2F'+alias+'-live')
            subprocess.run([workspace,'exec','-T','-d','browser','/usr/bin/google-chrome','--app='+url],check=True)
            yield
            if proc.poll() is not None:
                raise RuntimeError('Microduck viewer exited during execution')
        finally:
            if proc.poll() is None:
                subprocess.run(['docker','stop','-t','5',name],check=True)
                proc.wait(timeout=15)

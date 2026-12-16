"""S1 bundled Python entry point. Open the verified upload, then drop privileges."""
import fcntl
import re
import socket
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

BASE = '/data/s1-launcher'
UID = 29051
PUBLISHERS = {'s1_hw': 17674, 's1_camera': 17675, 's1_mic': 17676, 's1_telemetry': 17677}


def shm_config(pool):
    # S1 has a 32 MiB tmpfs shared by all publishers and user processes.
    prefix = 'transport/shared_memory/'
    opt = prefix+'transport_optimization/'
    return ';'.join([prefix+'enabled=true', prefix+'mode="init"', opt+'enabled=true',
                     opt+'pool_size='+str(pool), opt+'message_size_threshold=1'])


def publisher_config(role):
    return ('mode="peer";listen/endpoints=["tcp/0.0.0.0:%d"];'
            'scouting/multicast/enabled=false;scouting/gossip/enabled=true;'
            'scouting/gossip/autoconnect=[];' % PUBLISHERS[role]
            + shm_config(6291456 if role == 's1_camera' else 262144))


SHM_DIR = '/tmp/s1-zenoh'


def reclaim_shm():
    # Zenoh holds a shared flock on each mapped segment. Android has no
    # /dev/shm cleanup pass. Never unlink a live segment or a replaced inode.
    if os.geteuid() != UID or not os.path.isdir(SHM_DIR):
        return
    st = os.lstat(SHM_DIR)
    if st.st_uid != UID or st.st_mode != 0o40700:
        return
    for name in os.listdir(SHM_DIR):
        if not re.fullmatch(r'[0-9]{1,10}\.zenoh', name):
            continue
        path = SHM_DIR+'/'+name
        try:
            info = os.lstat(path)
            if info.st_uid != UID or info.st_mode != 0o100600 or time.time()-info.st_mtime < 1:
                continue
            fd = os.open(path,os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                fcntl.flock(fd,fcntl.LOCK_EX | fcntl.LOCK_NB)
                if os.path.samestat(os.fstat(fd),info) and os.path.samestat(os.lstat(path),info):
                    os.unlink(path)
            finally:
                os.close(fd)
        except (BlockingIOError, FileNotFoundError):
            continue


def prepare_shm():
    path = SHM_DIR
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(path)
    if st.st_uid != UID or st.st_mode != 0o40700:
        raise RuntimeError('Unsafe Zenoh SHM directory')


def deploy(folder, upload):
    entries = json.loads(upload.readline().decode())
    os.makedirs(folder, exist_ok=True)
    stage = tempfile.mkdtemp(dir=folder)
    try:
        for sub in ('bin', 'lib'):
            os.mkdir(stage+'/'+sub)
        for path, size in entries:
            if not re.fullmatch(r'(bin|lib)/[A-Za-z0-9_+.-]+',path) or path.split('/')[1] in ('.','..') or type(size) != int or size < 0:
                raise ValueError('Invalid bundle entry')
            with open(stage+'/'+path, 'wb') as output:
                while size:
                    data = upload.read(min(size, 65536))
                    if not data:
                        raise ValueError('Incomplete S1 bundle')
                    output.write(data)
                    size -= len(data)
            os.chmod(stage+'/'+path, 0o700 if path.startswith('bin/') else 0o600)
        current = folder+'/current'
        previous = os.readlink(current) if os.path.islink(current) else None
        pending = stage+'.link'
        os.symlink(os.path.basename(stage), pending)
        os.replace(pending, current)
    except Exception:
        shutil.rmtree(stage)
        raise
    if previous and previous.startswith('tmp') and '/' not in previous:
        shutil.rmtree(folder+'/'+previous, ignore_errors=True)


def identity(pid, executable):
    try:
        path = '/proc/%d/' % pid
        with open(path+'stat') as info:
            fields = info.read().rsplit(')', 1)[1].split()
        if fields[0] != 'Z' and os.readlink(path+'exe') == os.path.realpath(executable):
            return fields[19]  # /proc/pid/stat field 22, process start ticks
    except OSError:
        pass
    return None


def running(folder):
    if os.path.isfile(folder+'/process'):
        with open(folder+'/process') as record:
            pid, ticks, port = json.load(record)
        if pid > 1 and ticks and identity(pid, executable(folder)) == ticks:
            return pid, ticks, port
    return None


def executable(folder):
    directory = folder+'/current/bin/'
    binary, = os.listdir(directory)
    return directory+binary


def wlan_address():
    # Linux SIOCGIFADDR on the same WLAN interface as the paired launcher.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            data = fcntl.ioctl(probe.fileno(), 0x8915, b'wlan0'.ljust(40, b'\0'))
        address = socket.inet_ntoa(data[20:24])
        return address if address != '0.0.0.0' else None
    except OSError:
        return None


def config(port, peers, wifi=None):
    listeners = ['tcp/127.0.0.1:%d' % port]
    options = ['mode="peer"', 'scouting/gossip/enabled=true','scouting/gossip/autoconnect=[]',
               'scouting/multicast/enabled='+json.dumps(bool(wifi))]
    if wifi:
        listeners.append('tcp/%s:%d' % (wifi, port))
        options += ['scouting/multicast/interface='+json.dumps(wifi),
                    'scouting/multicast/listen=true',
                    'scouting/multicast/autoconnect=["peer"]']
    options += ['listen/endpoints='+json.dumps(listeners),
                'connect/endpoints='+json.dumps(['tcp/127.0.0.1:%d' % p for p in peers])]
    return ';'.join(options+[shm_config(1048576)])


def free_port(peers, requested=None):
    if requested is not None and not 17678 <= requested <= 65535:
        raise ValueError('Invalid temporary app port')
    candidates = [requested] if requested is not None else range(17678, 65536)
    for port in candidates:
        if port in peers:
            continue
        with socket.socket() as probe:
            try:
                probe.bind(('', port))
                return port
            except OSError:
                pass
    raise RuntimeError('No free project port')


def launch_env(folder, peers, wifi, runtime=None, requested=None):
    if runtime:
        port = None
        env = runtime(folder)
    else:
        port = free_port(peers, requested)
        if os.path.isfile(BASE+'/unit-id'):
            peers = list(PUBLISHERS.values()) + peers
        env = dict(HOME=folder, TMPDIR=folder, PATH='/system/bin', ANDROID_ROOT='/system',
                   ANDROID_DATA='/data', LD_LIBRARY_PATH=folder+'/current/lib',
                   S1_NAMESPACE=os.getenv('S1_NAMESPACE','/'), S1_PROJECT_NODE=os.path.basename(folder).replace('-', '_'),
                   ZENOH_CONFIG_OVERRIDE=config(port, peers, wifi))
    return port, env


def start(folder, peers, wifi, runtime=None):
    binary = executable(folder)
    port, env = launch_env(folder, peers, wifi, runtime)
    with open(os.devnull, 'rb') as null, open(folder+'/app.log', 'ab') as log:
        child = subprocess.Popen([binary], cwd=folder, env=env, start_new_session=True,
                                 stdin=null, stdout=log, stderr=log, close_fds=True)
    try:
        time.sleep(0.3)
        ticks = identity(child.pid, binary)
        if child.poll() is not None or not ticks:
            raise RuntimeError('S1 project failed to start. See '+folder+'/app.log')
        with open(folder+'/process.tmp', 'w') as record:
            json.dump([child.pid, ticks, port], record)
        os.replace(folder+'/process.tmp', folder+'/process')
    except Exception:
        if child.poll() is None:
            child.kill()
            child.wait()
        raise
    return port


def manage(root, action, name, upload=None, wifi=None, runtime=None):
    folder = root+'/'+name
    current = running(folder)
    if action == 'stop':
        if current:
            pid, ticks, port = current
            os.kill(pid, signal.SIGTERM)
            for _ in range(50):
                if not running(folder):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError('Project did not stop: '+name)
            os.unlink(folder+'/process')
        return name+' stopped'
    if current:
        raise RuntimeError('Stop '+name+' before '+action)
    if action == 'deploy':
        deploy(folder, upload)
        return name+' deployed'
    if action != 'start' or not os.path.isdir(folder+'/current'):
        raise ValueError('Deploy '+name+' first')
    peers = []
    for entry in sorted(os.listdir(root)):
        other = running(root+'/'+entry)
        if other:
            peers.append(other[2])
    port = start(folder, peers, wifi, runtime)
    return name+' running on tcp/127.0.0.1:'+str(port)+(
        ' and tcp/'+wifi+':'+str(port)+' (Wi-Fi scouting)' if wifi else ' (no wlan0 IPv4)')


def names(root):
    return sorted(n for n in os.listdir(root)
                  if re.fullmatch('[a-z][a-z0-9_-]{0,48}', n)
                  and os.path.isdir(root+'/'+n+'/current')
                  and not os.path.islink(root+'/'+n))


def active_ports(root):
    ports = {}
    for name in names(root):
        current = running(root+'/'+name)
        if current and current[2] is not None:
            ports[name] = current[2]
    return ports


def registration(folder):
    path = folder+'/unit.json'
    if not os.path.isfile(path):
        return {'enabled': False, 'version': 0}
    with open(path) as source:
        return json.load(source)


def record(folder, unit):
    with tempfile.NamedTemporaryFile(mode='w', dir=folder, delete=False) as tmp:
        json.dump(unit, tmp, sort_keys=True)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, folder+'/unit.json')


def status(root, name):
    folder = root+'/'+name
    process = running(folder)
    unit = registration(folder)
    state = 'active' if process else ('failed' if os.path.exists(folder+'/process') else 'inactive')
    return '%s %s %s pid=%s port=%s revision=%s' % (
        name, state, 'enabled' if unit['enabled'] else 'disabled',
        process[0] if process else '-', process[2] if process and process[2] else '-', unit['version'])


def service(root, action, name, upload=None, wifi=None, now=False, runtime=None):
    os.makedirs(root, exist_ok=True)
    entries = names(root)
    if action == 'installed':
        return '\n'.join(status(root, n) for n in entries) or 'No installed apps'
    if action in ('boot','shutdown'):
        for n in entries:
            try:
                if action == 'shutdown':
                    service(root, 'stop', n)
                elif registration(root+'/'+n)['enabled']:
                    service(root, 'start', n, wifi=wifi, runtime=runtime)
            except Exception as exc:
                if action == 'shutdown':
                    raise
                with open(root+'/boot.log','a') as log:
                    print(n, exc, file=log)
        return action
    if not re.fullmatch('[a-z][a-z0-9_-]{0,48}', name):
        raise ValueError('Invalid app name')
    folder = root+'/'+name
    if os.path.islink(folder):
        raise ValueError('Invalid project directory')
    existing = name in entries
    if not existing and action != 'deploy':
        raise ValueError('Not installed: '+name)
    unit = registration(folder)
    active = running(folder)
    if action == 'deploy':
        # Extract and validate the complete bundle before touching the running version.
        stage = tempfile.mkdtemp(dir=root, prefix='.upload-')
        try:
            deploy(stage, upload)
            executable(stage)
            os.makedirs(folder, exist_ok=True)
            previous = os.readlink(folder+'/current') if existing else None
            if previous and not re.fullmatch('tmp[a-zA-Z0-9_-]+', previous):
                raise ValueError('Invalid previous release')
            release = os.readlink(stage+'/current')
            os.rename(stage+'/'+release, folder+'/'+release)
            if active:
                manage(root, 'stop', name)
            try:
                os.replace(stage+'/current', folder+'/current')
                if active or not existing:
                    manage(root, 'start', name, wifi=wifi, runtime=runtime)
                record(folder, {'enabled': unit['enabled'] if existing else True,
                                'version': unit['version'] + 1})
            except Exception:
                if running(folder):
                    manage(root,'stop',name)
                if previous:
                    os.symlink(previous,stage+'/rollback')
                    os.replace(stage+'/rollback',folder+'/current')
                    if active:
                        manage(root,'start',name,wifi=wifi, runtime=runtime)
                elif os.path.islink(folder+'/current'):
                    os.unlink(folder+'/current')
                shutil.rmtree(folder+'/'+release)
                raise
            if previous:
                shutil.rmtree(folder+'/'+previous, ignore_errors=True)
        finally:
            shutil.rmtree(stage, ignore_errors=True)
    elif action in ('enable','disable'):
        unit['enabled'] = action == 'enable'
        record(folder, unit)
        if now:
            return service(root, 'start' if unit['enabled'] else 'stop', name, wifi=wifi, runtime=runtime)
    elif action == 'remove':
        manage(root, 'stop', name)
        shutil.rmtree(folder)
        return name+' removed'
    elif action in ('start','restart','stop'):
        if action in ('restart','stop'):
            manage(root, 'stop', name)
            if os.path.isfile(folder+'/process'):
                os.unlink(folder+'/process')
        if action != 'stop' and not running(folder):
            manage(root, 'start', name, wifi=wifi, runtime=runtime)
    elif action != 'status':
        raise ValueError('Unknown action')
    return status(root, name)


def once(folder, root, upload, wifi, requested=None):
    # Run in the foreground so even short-lived apps return their actual status.
    # No project registration, persistent symlink or autostart entry is created.
    os.mkdir(folder, 0o700)
    child = None
    cancelled = [False]
    def interrupt(signum, frame):
        cancelled[0] = True
    for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, interrupt)
    try:
        deploy(folder, upload)
        peers = []
        with open(BASE+'/work/units.lock', 'a') as mutex:
            fcntl.flock(mutex, fcntl.LOCK_EX)
            if os.path.isdir(root):
                for name in names(root):
                    process = running(root+'/'+name)
                    if process:
                        peers.append(process[2])
            port, env = launch_env(folder, peers, wifi, requested=requested)
            env['S1_ONESHOT'] = '1'
            if cancelled[0] or os.path.exists(folder+'/cancel'):
                raise RuntimeError('Cancelled before launch')
            with open(os.devnull, 'rb') as null:
                child = subprocess.Popen([executable(folder)], cwd=folder, env=env,
                                         stdin=null, start_new_session=True, close_fds=True)
            print('S1_READY %d %d' % (child.pid, port), flush=True)
        while child.poll() is None:
            if cancelled[0] or os.path.exists(folder+'/cancel'):
                break
            time.sleep(.1)
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        shutil.rmtree(folder)
        reclaim_shm()
    print('\nS1_EXIT %d' % child.returncode, flush=True)


def dispatch():
    action, name = sys.argv[1:3]
    upload = open(BASE+'/.incoming/bundle', 'rb') if action in ('deploy','once') else None
    os.umask(0o077)
    if os.geteuid() == 0:
        os.setgroups([3003])
        os.setgid(UID)
        os.setuid(UID)
    if os.getuid() != UID or os.geteuid() != UID:
        raise RuntimeError('Failed to drop privileges')
    reclaim_shm()
    root = BASE+'/work/projects'
    if not os.path.isfile(BASE+'/unit-id'):
        raise RuntimeError('Run s1 setup to install the on-device app manager')
    with open(BASE+'/unit-id') as source:
        uid = source.read().strip()
    os.environ['S1_NAMESPACE'] = '/s1_'+uid.replace('-', '_')
    if action == 'boot':
        prepare_shm()
        telemetry = BASE+'/telemetry'
        mic_only = os.environ.pop('S1_MIC_ONLY', '') == '1'
        preview = int(os.environ.pop('S1_PREVIEW_FD', '-1'))
        roles = ('s1_mic',) if mic_only else ('s1_hw', 's1_camera', 's1_telemetry')
        for role in roles:
            env = dict(os.environ, LD_LIBRARY_PATH=telemetry,
                       ZENOH_CONFIG_OVERRIDE=publisher_config(role))
            fds = ()
            if role == 's1_camera':
                if preview < 3:
                    raise RuntimeError('Missing HAL control descriptor')
                env['S1_PREVIEW_FD'] = str(preview)
                fds = (preview,)
            with open(BASE+'/work/'+role[3:]+'.log','ab') as log:
                subprocess.Popen([role], executable=telemetry+'/s1_telemetry',
                                 env=env,stdout=log,stderr=log,
                                 close_fds=True,pass_fds=fds,start_new_session=True)
        if mic_only:
            return
        os.close(preview)
    wifi = wlan_address() if action == 'boot' else None
    if len(sys.argv)>3 and sys.argv[3] != '-':
        wifi = sys.argv[3]
    if action == 'port':
        print('S1_PORT %d' % free_port([]))
        return
    if action in ('once', 'cancel'):
        if not re.fullmatch('once_[0-9a-f]{24}', name):
            raise ValueError('Invalid temporary session')
        folder = BASE+'/work/'+name
        if action == 'cancel':
            if os.path.isdir(folder) and not os.path.islink(folder):
                with open(folder+'/cancel', 'xb'):
                    pass
            return
        return once(folder, root, upload, wifi, int(sys.argv[4]) if len(sys.argv)>4 else None)
    with open(BASE+'/work/units.lock','a') as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        result = service(root, action, name, upload, wifi, '--now' in sys.argv)
        ports = active_ports(root)
    reclaim_shm()
    if action != 'boot':
        print('S1_OK '+result)
        print('S1_PORTS '+json.dumps(ports, sort_keys=True))


if __name__ == '__main__':
    dispatch()

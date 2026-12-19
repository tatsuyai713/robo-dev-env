"""S1 bundled Python entry point. Open the verified upload, then drop privileges."""
import fcntl
import io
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


HASHES = 'sha256.json'


def check(folder, name):
    import hashlib
    current = folder+'/current/'
    if not os.path.isfile(current+HASHES):
        raise ValueError('No deployed SHA-256 for '+name+'. It was installed by an older SDK. Deploy it again.')
    with open(current+HASHES) as source:
        expected = json.load(source)
    actual = {}
    for sub in ('bin', 'lib'):
        for entry in os.listdir(current+sub):
            path = sub+'/'+entry
            digest = hashlib.sha256()
            if os.path.islink(current+path) or not os.path.isfile(current+path):
                raise ValueError('Invalid installed file: '+name+'/'+path)
            with open(current+path, 'rb') as source:
                for data in iter(lambda: source.read(65536), b''):
                    digest.update(data)
            actual[path] = digest.hexdigest()
    changed = [p for p in sorted(set(expected) | set(actual)) if expected.get(p) != actual.get(p)]
    if changed:
        raise ValueError('SHA-256 mismatch: '+name+' '+' '.join(changed)+'. Deploy it again.')
    return '\n'.join([name+' SHA256 OK']+[actual[p]+'  '+p for p in sorted(actual)])


def tail(folder, lines):
    if not 1 <= lines <= 500:
        raise ValueError('Expected 1..500 lines')
    if not os.path.isfile(folder+'/app.log'):
        return ''
    with open(folder+'/app.log', 'rb') as log:
        log.seek(max(0, os.fstat(log.fileno()).st_size-262144))
        return '\n'.join(log.read().decode('utf-8', 'replace').splitlines()[-lines:])


def deploy(folder, upload):
    # dispatch() loads this before dropping privileges. The boot entry point
    # cannot import further modules, and never deploys.
    import hashlib
    hashes = {}
    header = upload.readline(65537)
    if len(header)>65536 or not header.endswith(b'\n'):
        raise ValueError('Invalid bundle header')
    entries = json.loads(header.decode())
    if not isinstance(entries, list) or not entries or len(entries)>512:
        raise ValueError('Invalid bundle manifest')
    buffer = memoryview(bytearray(65536))
    os.makedirs(folder, exist_ok=True)
    stage = tempfile.mkdtemp(dir=folder)
    try:
        for sub in ('bin', 'lib'):
            os.mkdir(stage+'/'+sub)
        for path, size in entries:
            if path in hashes or not re.fullmatch(r'(bin|lib)/[A-Za-z0-9_+.-]+',path) or path.split('/')[1] in ('.','..') or type(size) != int or size < 0:
                raise ValueError('Invalid bundle entry')
            digest = hashlib.sha256()
            with open(stage+'/'+path, 'wb') as output:
                while size:
                    count = upload.readinto(buffer[:size])
                    if not count:
                        raise ValueError('Incomplete S1 bundle')
                    data = buffer[:count]
                    output.write(data)
                    digest.update(data)
                    size -= len(data)
            hashes[path] = digest.hexdigest()
            os.chmod(stage+'/'+path, 0o700 if path.startswith('bin/') else 0o600)
        if upload.read(1) or sum(path.startswith('bin/') for path in hashes)!=1:
            raise ValueError('Invalid bundle contents')
        with open(stage+'/'+HASHES, 'w') as output:
            json.dump(hashes, output, sort_keys=True)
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


RESIDENT_MARKER = bytes((0x53, 0x31, 0x52, 0x41))  # resident_marker of sdk/robot/s1/motion_source.hpp


def resident_id():
    """The Zenoh session id of a resident app: RESIDENT_MARKER in its four lowest bytes, the rest random.
    Zenoh writes an id as one hex number, byte 0 in the last two digits, without a leading zero. LWRCL puts
    the id into each publisher's gid (bytes 12-15 changed), and the robot's hardware node ignores motion
    commands whose gid carries the marker (motion_source.hpp): a resident app never moves the robot."""
    rest = bytearray(os.urandom(12))
    rest[-1] |= 0x10
    return bytes(reversed(RESIDENT_MARKER + bytes(rest))).hex()


def resident_env(env):
    """env with the resident Zenoh session id added (start(); a session's app, once(), keeps a random id)."""
    override = env.get('ZENOH_CONFIG_OVERRIDE')
    return dict(env, ZENOH_CONFIG_OVERRIDE=(override+';' if override else '')+'id="%s"' % resident_id())


def start(folder, peers, wifi, runtime=None):
    binary = executable(folder)
    port, env = launch_env(folder, peers, wifi, runtime)
    env = resident_env(env)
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


BULK_ACTIONS = ('start','stop','restart','status','check','logs','enable','disable','remove')


def ordered_apps(root, entries):
    def order(key):
        try:
            number = registration(root+'/'+key).get('order', 0)
            return (number if type(number) is int else 0), key
        except (OSError, ValueError, AttributeError):
            # A damaged registration must not prevent stopping the others.
            return 0, key
    return sorted(entries, key=order)


def s1_service(root, action, name, upload=None, wifi=None, now=False, runtime=None, lines=100):
    if name == 'all' and action == 'deploy':
        raise ValueError('Reserved app name: all')
    if name != 'all' or action not in BULK_ACTIONS:
        return service(root, action, name, upload, wifi, now, runtime, lines)
    # Caller holds the registry lock for the snapshot and the whole operation.
    entries = ordered_apps(root, names(root)) if os.path.isdir(root) else []
    if not entries:
        return 'No installed apps'
    if 'all' in entries:
        raise ValueError('Reserved project name in registry: all')
    if action == 'restart':
        s1_service(root, 'stop', name, wifi=wifi, runtime=runtime)
        action = 'start'
    if action in ('stop','remove','disable'):
        entries.reverse()
    results, failures = [], []
    for key in entries:
        try:
            value = service(root, action, key, wifi=wifi, now=now, runtime=runtime, lines=lines)
            if action == 'logs':
                # Reserve a share of the JSON response budget for every app.
                limit = 1500000 // len(entries)
                if len(json.dumps(value)) > limit:
                    value = '[truncated]\n' + value[-max(1,limit//12):]
                value = '['+key+']\n'+value
            results.append(value)
        except Exception as error:
            failures.append(key+': '+str(error))
    if failures:
        raise RuntimeError('\n'.join(failures))
    return '\n'.join(results)


def service(root, action, name, upload=None, wifi=None, now=False, runtime=None, lines=100):
    os.makedirs(root, exist_ok=True)
    entries = names(root)
    if action == 'installed':
        return '\n'.join(status(root, n) for n in ordered_apps(root, entries)) or 'No installed apps'
    if action in ('boot','shutdown'):
        for n in ordered_apps(root, entries):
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
    if action == 'check':
        return check(folder, name)
    if action == 'logs':
        return tail(folder, lines)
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
            elif os.path.isfile(folder+'/process'):
                os.unlink(folder+'/process')
            try:
                os.replace(stage+'/current', folder+'/current')
                # A new release stays stopped until explicitly started.
                order = unit.get('order')
                if order is None:
                    order = 1 + max((registration(root+'/'+key).get('order',0) for key in entries), default=0)
                record(folder, {'enabled': False, 'order': order,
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
        raise ValueError('Unknown action: '+action+'. Run s1 setup to update the on-device app manager')
    return status(root, name)


def once(folder, root, upload, wifi, requested=None, link=None, registered=False):
    # Run in the foreground so even short-lived apps return their actual status.
    if not registered:
        os.mkdir(folder, 0o700)
    child = None
    log = None
    cancelled = [False]
    def interrupt(signum, frame):
        cancelled[0] = True
    for sig in (() if link else (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)):
        signal.signal(sig, interrupt)
    try:
        if not registered:
            deploy(folder, upload)
        peers = []
        with open(BASE+'/work/units.lock', 'a') as mutex:
            fcntl.flock(mutex, fcntl.LOCK_EX)
            if registered:
                key = os.path.basename(folder)
                if key not in names(root) or os.path.islink(folder) or running(folder):
                    raise ValueError('Expected a stopped, registered application')
                check(folder, key)
            if os.path.isdir(root):
                for name in names(root):
                    process = running(root+'/'+name)
                    if process:
                        peers.append(process[2])
            port, env = launch_env(folder, peers, wifi, requested=requested)
            env['S1_ONESHOT'] = '1'
            if cancelled[0] or os.path.exists(folder+'/cancel'):
                raise RuntimeError('Cancelled before launch')
            # The app shares stdout with this supervisor. Hold it behind a pipe until S1_READY is
            # written, so a partial line of app output can never hide the marker from the host.
            # exec keeps the PID that S1_READY reports. EOF (supervisor died) exits without starting.
            shell = '/system/bin/sh' if os.path.exists('/system/bin/sh') else '/bin/sh'
            if link:
                log = tempfile.TemporaryFile(dir=folder)
            gate, release = os.pipe()
            try:
                child = subprocess.Popen(
                    [shell, '-c', 'read -r go || exit 125; exec "$0" </dev/null', executable(folder)],
                    cwd=folder, env=env, stdin=gate, stdout=log, stderr=log, start_new_session=True, close_fds=True)
                if link:
                    reply(link, dict(ready=port))
                else:
                    print('S1_READY %d %d' % (child.pid, port), flush=True)
                os.write(release, b'go\n')
                if registered:
                    for _ in range(100):
                        ticks = identity(child.pid, executable(folder))
                        if ticks or child.poll() is not None:
                            break
                        time.sleep(.001)
                    if ticks:
                        with open(folder+'/process.tmp', 'w') as record:
                            json.dump([child.pid, ticks, port], record)
                        os.replace(folder+'/process.tmp', folder+'/process')
            finally:
                os.close(gate)
                os.close(release)
        while link:
            if link.readline(16) != b'POLL\n' or child.poll() is not None:
                break
            reply(link, dict(running=True))
        while not link and child.poll() is None:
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
        if log:
            log.seek(max(0, os.fstat(log.fileno()).st_size-262144))
            output = log.read().decode('utf-8','replace')
            log.close()
        if not registered:
            shutil.rmtree(folder)
        elif child:
            with open(BASE+'/work/units.lock','a') as mutex:
                fcntl.flock(mutex, fcntl.LOCK_EX)
                if os.path.isfile(folder+'/process'):
                    with open(folder+'/process') as record:
                        if json.load(record)[0] == child.pid:
                            os.unlink(folder+'/process')
                if os.path.isdir(folder):
                    with open(folder+'/app.log','a') as stream:
                        stream.write(output)
        reclaim_shm()
    if link:
        return dict(exit=child.returncode, log=output)
    print('\nS1_EXIT %d' % child.returncode, flush=True)


def reply(link, value):
    data = json.dumps(value, ensure_ascii=True).encode('ascii')
    if len(data) > 2*1024*1024:
        data = b'{"error":"Response too large"}'
    link.write(data+b'\n')
    link.flush()


def wifi_request(link, root, args, upload):
    action, name, arg = args
    if action == 'diagnostic' and name in ('id','uptime','ps','df'):
        data = subprocess.check_output(['/system/bin/'+name], timeout=5)
        return dict(result=data[:262144].decode('utf-8','replace'))
    if action == 'port':
        return dict(port=free_port([]))
    if action == 'supervised':
        if name == 'all' or (arg and not 17678 <= arg <= 65535) or not re.fullmatch('[a-z][a-z0-9_-]{0,48}', name):
            raise ValueError('Invalid registered session')
        return once(root+'/'+name, root, None, wlan_address(), requested=arg or None, link=link, registered=True)
    # An older client targeting a single app named 'all' must never initiate a batch.
    if action.startswith('bulk_'):
        action = action[5:]
        if name != 'all' or action not in BULK_ACTIONS:
            raise ValueError('Invalid bulk operation')
    elif name == 'all' and (action in BULK_ACTIONS or action == 'deploy'):
        raise ValueError('Reserved app name: all')
    if action not in ('deploy','installed','status','start','stop','restart','enable',
                      'disable','remove','check','logs'):
        raise ValueError('Unknown project action')
    if action == 'logs' and not 1 <= arg <= 500:
        raise ValueError('Invalid log length')
    allowed_args = {'deploy': (0, 2), 'enable': (0, 1), 'disable': (0, 1)}
    if action != 'logs' and arg not in allowed_args.get(action, (0,)):
        raise ValueError('Invalid project argument')
    with open(BASE+'/work/units.lock','a') as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        result = s1_service(root, action, name, upload, wlan_address(), bool(arg) if action!='logs' else False,
                         lines=arg if action=='logs' else 100)
        return dict(result=result, ports=active_ports(root))


class BundleStream(io.RawIOBase):
    """Read exactly one upload, including partial blocks, without a spool file."""
    def __init__(self, link, length):
        self.link = link
        self.remaining = length
        self.block = 0

    def readable(self):
        return True

    def readinto(self, buf):
        if not self.remaining:
            return 0
        if not self.block:
            marker = self.link.read(1)
            if marker == b'-':
                self.remaining = 0
                raise ValueError('Upload interrupted')
            if marker != b'+':
                raise EOFError('Invalid upload block')
            self.block = min(16384, self.remaining)
        n = self.link.readinto(memoryview(buf)[:self.block])
        if not n:
            raise EOFError('Truncated upload')
        self.remaining -= n
        self.block -= n
        return n


def wifi_loop(link, root):
    # One request at a time on the launcher's private socket, after UID drop.
    while True:
        header = link.readline(256)
        if not header:
            return
        size, command = header.decode('ascii').rstrip('\n').split(' ', 1)
        length = int(size)
        if not 0 <= length <= 64*1024*1024:
            raise ValueError('Invalid upload size')
        with io.BufferedReader(BundleStream(link, length), 16384) as upload:
            try:
                action, name, arg = command.split()
                if bool(length) != (action == 'deploy'):
                    raise ValueError('Unexpected bundle size')
                reclaim_shm()
                result = wifi_request(link, root, (action,name,int(arg)), upload)
            except Exception as exc:
                # A rejected manifest must not leave bytes in the next request.
                try:
                    while upload.read(65536):
                        pass
                except ValueError:
                    pass
                result = dict(error=str(exc))
            reply(link, result)


def dispatch():
    action, name = sys.argv[1:3]
    upload = open(BASE+'/.incoming/bundle', 'rb') if action in ('deploy','once') else None
    if action in ('deploy', 'once', 'check'):
        import hashlib  # noqa: F401  The app UID cannot list Android's stdlib.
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
    if action == 'wifi':
        with socket.socket(fileno=int(name)) as channel:
            with channel.makefile('rwb') as link:
                return wifi_loop(link, root)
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
        result = s1_service(root, action, name, upload, wifi, '--now' in sys.argv,
                         lines=int(sys.argv[4]) if action == 'logs' else 100)
        ports = active_ports(root)
    reclaim_shm()
    if action != 'boot':
        # ADB changes newlines and the device locale may be ASCII.
        print('S1_OK '+(json.dumps(result) if action == 'logs' else result))
        print('S1_PORTS '+json.dumps(ports, sort_keys=True))


if __name__ == '__main__':
    dispatch()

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


def config(port, peers, wifi=None):
    listeners = ['tcp/127.0.0.1:%d' % port]
    options = ['mode="peer"', 'scouting/gossip/enabled='+json.dumps(bool(wifi)),
               'scouting/multicast/enabled='+json.dumps(bool(wifi))]
    if wifi:
        listeners.append('tcp/%s:%d' % (wifi, port))
        options += ['scouting/multicast/interface='+json.dumps(wifi),
                    'scouting/multicast/listen=true',
                    'scouting/multicast/autoconnect=["peer"]']
    options += ['listen/endpoints='+json.dumps(listeners),
                'connect/endpoints='+json.dumps(['tcp/127.0.0.1:%d' % p for p in peers])]
    return ';'.join(options)


def start(folder, peers, wifi, runtime=None):
    binary = executable(folder)
    if runtime:
        port = None
        env = runtime(folder)
    else:
        for port in range(17678, 65536):
            if port in peers:
                continue
            with socket.socket() as probe:
                try:
                    probe.bind(('', port))
                    break
                except OSError:
                    pass
        else:
            raise RuntimeError('No free project port')
        if os.path.isfile(BASE+'/unit-id'):
            peers = [17677] + peers
        env = dict(HOME=folder, TMPDIR=folder, PATH='/system/bin', ANDROID_ROOT='/system',
                   ANDROID_DATA='/data', LD_LIBRARY_PATH=folder+'/current/lib',
                   S1_NAMESPACE=os.getenv('S1_NAMESPACE','/'), S1_PROJECT_NODE=os.path.basename(folder).replace('-', '_'),
                   ZENOH_CONFIG_OVERRIDE=config(port, peers, wifi))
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
    if action != 'run' or not os.path.isdir(folder+'/current'):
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
                    manage(root, 'run', name, wifi=wifi, runtime=runtime)
                record(folder, {'enabled': unit['enabled'] if existing else True,
                                'version': unit['version'] + 1})
            except Exception:
                if running(folder):
                    manage(root,'stop',name)
                if previous:
                    os.symlink(previous,stage+'/rollback')
                    os.replace(stage+'/rollback',folder+'/current')
                    if active:
                        manage(root,'run',name,wifi=wifi, runtime=runtime)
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
    elif action in ('start','run','restart','stop'):
        if action in ('restart','stop'):
            manage(root, 'stop', name)
            if os.path.isfile(folder+'/process'):
                os.unlink(folder+'/process')
        if action != 'stop' and not running(folder):
            manage(root, 'run', name, wifi=wifi, runtime=runtime)
    elif action != 'status':
        raise ValueError('Unknown action')
    return status(root, name)


def dispatch():
    action, name = sys.argv[1:3]
    upload = open(BASE+'/.incoming/bundle', 'rb') if action == 'deploy' else None
    os.umask(0o077)
    if os.geteuid() == 0:
        os.setgroups([3003])
        os.setgid(UID)
        os.setuid(UID)
    if os.getuid() != UID or os.geteuid() != UID:
        raise RuntimeError('Failed to drop privileges')
    root = BASE+'/work/projects'
    if not os.path.isfile(BASE+'/unit-id'):
        raise RuntimeError('Run s1 setup to install the on-device app manager')
    with open(BASE+'/unit-id') as source:
        uid = source.read().strip()
    os.environ['S1_NAMESPACE'] = '/s1_'+uid.replace('-', '_')
    if action == 'boot':
        telemetry = BASE+'/telemetry'
        env = dict(os.environ, LD_LIBRARY_PATH=telemetry,
                   ZENOH_CONFIG_OVERRIDE='mode="peer";listen/endpoints=["tcp/0.0.0.0:17677"];'
                   'scouting/multicast/enabled=false;scouting/gossip/enabled=false')
        with open(BASE+'/work/telemetry.log','ab') as log:
            subprocess.Popen([telemetry+'/s1_telemetry'], env=env, stdout=log, stderr=log,
                             close_fds=True, start_new_session=True)
    wifi = None
    if len(sys.argv)>3 and sys.argv[3] != '-':
        wifi = sys.argv[3]
    with open(BASE+'/work/units.lock','a') as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        result = service(root, action, name, upload, wifi, '--now' in sys.argv)
    print('S1_OK '+result)


if __name__ == '__main__':
    dispatch()

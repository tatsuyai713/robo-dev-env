"""S1 bundled Python entry point. Open the verified upload, then drop privileges."""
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
                    'scouting/multicast/autoconnect=["peer","router"]']
    options += ['listen/endpoints='+json.dumps(listeners),
                'connect/endpoints='+json.dumps(['tcp/127.0.0.1:%d' % p for p in peers])]
    return ';'.join(options)


def start(folder, peers, wifi):
    binary = executable(folder)
    port = next(p for p in range(17678, 65536) if p not in peers)
    env = dict(HOME=folder, TMPDIR=folder, PATH='/system/bin', ANDROID_ROOT='/system',
               ANDROID_DATA='/data', LD_LIBRARY_PATH=folder+'/current/lib',
               ROS_DOMAIN_ID='78', S1_PROJECT_NODE=os.path.basename(folder).replace('-', '_'),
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


def manage(root, action, name, upload=None, wifi=None):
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
    port = start(folder, peers, wifi)
    return name+' running on tcp/127.0.0.1:'+str(port)+(
        ' and tcp/'+wifi+':'+str(port)+' (Wi-Fi scouting)' if wifi else ' (no wlan0 IPv4)')


if __name__ == '__main__':
    action, name = sys.argv[1:3]
    wifi = sys.argv[3] if len(sys.argv) == 4 else None
    upload = open(BASE+'/.incoming/bundle', 'rb') if action == 'deploy' else None
    os.umask(0o077)
    os.setgroups([3003])  # AID_INET, same as the S1 launcher
    os.setgid(UID)
    os.setuid(UID)
    if os.getuid() != UID or os.geteuid() != UID:
        raise RuntimeError('Failed to drop privileges')
    print('S1_OK '+manage(BASE+'/work/projects', action, name, upload, wifi))

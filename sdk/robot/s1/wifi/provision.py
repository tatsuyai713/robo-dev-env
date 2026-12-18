#!/usr/bin/env python3
"""USB pairing and stock rollback for the S1 (L1860, Android API 19)."""
import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import stat
import subprocess
import sys
import tempfile
import time

if __package__:
    from .units import inventory, paired_id, unit_id
else:
    from units import inventory, paired_id, unit_id


SDK_ROOT = Path(__file__).resolve().parents[3]
DEV_ENV = Path('/robo-dev-env/dev-env') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'dev-env'
ARTIFACTS = DEV_ENV / 'artifacts'
SDK = SDK_ROOT / 'robot/s1'
BINARY = ARTIFACTS / 'cmake/s1wifi/s1_wifi'
PAIRS = (Path('/robo-dev-env/workspace') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'workspace') / 'settings/s1-pair'
STOCK = '4d3dc175f1b50bfb3f3a64ce0e053cd67f702c97c96c1f2f1f8c220335ee16bb'
PROFILE = '0285b9620fcbf37a63dfa7382d937449fb67ca0390f2e8739e40cd11529f87cb'
SCRIPT = 'cdf0b7b2f0f09f63efdd25a17a5dcb8eeab3c10b7631d7804b00be079586c2c3'
PREVIOUS_SCRIPT = '96ce16917168b7b80e496b8ffa88c55ca6327a0c7769def9606f7a802cbf8603'
RECOVERY_BASE = 'fc3df23c82de38178551fdff911325d86d2cb756a8394bc380a6f59c7f2c76db'
LEGACY_SCRIPT = '62c89252962f0df84e7e4abca99bbc7544f1223fcdcc1547fed5bdd8ba5db737'
OLD_SCRIPT = '2b5d0ade584ef3210b286501285a405b67a7a373d6f00e7f0c1c28564d9f7e3e'
SCRATCH = '/data/dji_scratch/bin/dji_scratch.py'
SCRIPT_PATH = '/data/sdk.sh'
OLD_PATH = SCRIPT_PATH + '.s1-boot-Lzdq0wP3.bak'
LOG = '/data/sdk-vision.log'
DISABLED = '/data/sdk.disabled'
PAUSE_TAG = b'S1 SDK paused by provision.py v1\n'
BASE = '/data/s1-launcher'
WORK = BASE + '/work'
KEY = BASE + '/key'
EXE = BASE + '/s1_wifi'
STAGE = BASE + '/.incoming'
HELPER = BASE+'/units.py'
UNIT_ID = BASE+'/unit-id'
TELEMETRY = BASE+'/telemetry'
PYTHON = 'HOME=/data /data/python_files/bin/python -B -c '
MARKER = b'\nwhile not G_SCRIPT_FINISH:'
LEGACY_HOOK = b"""
# S1 SDK paired Wi-Fi launcher. USB restore removes this block.
if os.path.isfile('/data/s1-launcher/s1_wifi') and not os.path.exists('/data/sdk.disabled'):
    try:
        import subprocess
        with open('/dev/null', 'r+b') as null:
            subprocess.Popen(['/data/s1-launcher/s1_wifi'], cwd='/data/s1-launcher',
                             stdin=null, stdout=null, stderr=null, close_fds=True)
    except Exception:
        logger.error(traceback.format_exc())
"""


# Keep the guard inline so a missing or damaged launcher cannot bypass it.
GUARD = Path(__file__).with_name('sd_recovery.py').read_bytes()
PREVIOUS_HOOK = b'\n' + GUARD + b"""
if os.path.isfile('/data/s1-launcher/s1_wifi'):
    try:
        if s1_safe_boot():
            logger.info('S1 SDK skipped for recovery')
        else:
            import subprocess
            with open('/dev/null', 'r+b') as null:
                subprocess.Popen(['/data/s1-launcher/s1_wifi'], cwd='/data/s1-launcher',
                                 stdin=null, stdout=null, stderr=null, close_fds=True)
    except Exception:
        logger.error(traceback.format_exc())
"""


ADB_CHECK = b"""
def s1_adb_ready():
    import subprocess
    try:
        if subprocess.check_output(['/system/bin/getprop', 'init.svc.adbd']).strip() != b'running':
            return False
        with open('/sys/class/android_usb/android0/functions', 'rb') as f:
            return b'adb' in f.read().strip().split(b',')
    except Exception:
        return False
"""
# Recovery takes precedence over both USB debugging and SDK startup.
HOOK = ADB_CHECK + b'\n' + GUARD + b"""
def s1_prepare_usb():
    import subprocess
    import time
    if s1_adb_ready():
        return True
    try:
        with open('/dev/null', 'r+b') as null:
            subprocess.run(['/system/bin/sh', '/system/bin/adb_en.sh'],
                           stdin=null, stdout=null, stderr=null, close_fds=True,
                           timeout=6, check=True)
        for attempt in range(25):
            if s1_adb_ready():
                return True
            time.sleep(0.2)
    except Exception:
        logger.error(traceback.format_exc())
    return False

if os.path.isfile('/data/s1-launcher/s1_wifi'):
    try:
        if s1_safe_boot():
            logger.info('S1 SDK skipped for recovery')
        elif not s1_prepare_usb():
            logger.error('S1 SDK skipped: USB ADB unavailable')
        elif not os.path.exists('/data/sdk.disabled'):
            import subprocess
            with open('/dev/null', 'r+b') as null:
                subprocess.Popen(['/data/s1-launcher/s1_wifi'], cwd='/data/s1-launcher',
                                 stdin=null, stdout=null, stderr=null, close_fds=True)
    except Exception:
        logger.error(traceback.format_exc())
"""


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def patched(source):
    require(source.count(MARKER) == 1, 'Unexpected Scratch main loop')
    return source.replace(MARKER, HOOK + MARKER)


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    require(path.read_bytes() == data, f'Backup verification failed: {path}')


class USB:
    def __init__(self, serial):
        rows = [s.split() for s in self.run(['adb', 'devices', '-l']).decode().splitlines()]
        matches = [r[0] for r in rows if len(r)>1 and r[1]=='device' and
                   'model:L1860' in r and any(v.startswith('usb:') for v in r)]
        require(len(matches)==1 and serial in ('auto',matches[0]), 'Connect exactly one authorized USB L1860')
        self.serial = matches[0]
        require(re.fullmatch(r'[A-Za-z0-9_-]+', self.serial), 'Invalid USB serial')
        require(sum(r[:1]==[self.serial] for r in rows)==1, 'Ambiguous USB serial')
        self.adb = ['adb', '-s', self.serial]
        identity = self.shell('getprop ro.product.model; getprop ro.build.version.sdk; busybox id -u')
        require(identity.splitlines() == ['L1860', '19', '0'], 'Expected L1860 API 19 with root USB shell')

    def run(self, cmd, data=None):
        return subprocess.run([str(DEV_ENV/'scripts/workspace'), 'exec', '-T', 's1-adb', *cmd],
                              input=data, stdout=subprocess.PIPE, check=True, timeout=60).stdout

    def shell(self, command):
        return self.run(self.adb+['shell', command]).decode().strip()

    def robot_serial(self):
        code = Path(__file__).with_name('read_serial.py').read_text()
        result = self.shell(PYTHON + shlex.quote(code))
        return result if re.fullmatch('[A-Z0-9]{10,32}', result) else None

    def checked(self, command):
        output = self.shell(command + ' && echo S1_OK')
        require(output.splitlines()[-1:] == ['S1_OK'], 'S1 operation failed: ' + (output or command))

    def inspect(self, paths):
        # lstat rejects symlinks and non-regular files before any backup or replacement.
        code = '''import json,os,stat
out={}
for p in %s:
    if os.path.lexists(p):
        s=os.lstat(p)
        out[p]=[stat.S_IFMT(s.st_mode),s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),s.st_size]
print(json.dumps(out))''' % json.dumps(list(paths), separators=(',', ':'))
        return json.loads(self.shell(PYTHON + shlex.quote(code)))

    def pull(self, path):
        return self.run(['sh', '-ec', '''
d=$(mktemp -d)
trap 'rm -f "$d/file"; rmdir "$d"' EXIT
adb -s "$1" pull "$2" "$d/file" >/dev/null
cat "$d/file"''', 'sh', self.serial, path])

    def install(self, path, data, mode):
        # Stage under a root-only directory so ADB's default permissions never expose the PSK.
        temp = STAGE + '/payload'
        self.run(['sh', '-ec', '''
d=$(mktemp -d)
trap 'rm -f "$d/file"; rmdir "$d"' EXIT
cat > "$d/file"
adb -s "$1" push "$d/file" "$2" >/dev/null''', 'sh', self.serial, temp], data)
        require(self.pull(temp) == data, 'Staging verification failed')
        self.checked(f'busybox chown 0:0 {temp} && chmod {mode} {temp}')
        if path == SCRATCH:
            code = f'compile(open("{temp}","rb").read(),"{SCRATCH}","exec")'
            self.checked(PYTHON + shlex.quote(code))
        self.checked(f'busybox mv -f {temp} {path}')
        require(self.pull(path) == data, f'Installed content mismatch at {path}')

    def running(self):
        # pidof includes exited children waiting for Scratch to reap them.
        states = self.shell("for p in $(busybox pidof s1_wifi 2>/dev/null); do "
                            "busybox awk '{print $3}' /proc/$p/stat 2>/dev/null; done")
        return any(state not in ('Z', 'X') for state in states.split())

    def restore_runtime(self):
        # The guard must outlive the parent to restart the stock services.
        # Match the executable as well as argv[0], including unlinked old installs.
        code = """import os, signal, time
def launcher_processes():
    result = {}
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        path = '/proc/' + pid
        try:
            argv = open(path+'/cmdline','rb').read().split(bytes(1))[0]
            if argv in (b's1_hw',b's1_camera',b's1_mic',b's1_telemetry',
                        b'/data/s1-launcher/telemetry/s1_telemetry'):
                if os.readlink(path+'/exe').split(' (deleted)')[0] == '/data/s1-launcher/telemetry/s1_telemetry':
                    result[int(pid)] = 'publisher'
                continue
            if argv != b'/data/s1-launcher/s1_wifi':
                continue
            exe = os.readlink(path+'/exe').split(' (deleted)')[0]
            if exe not in ('/data/s1-launcher/s1_wifi','/data/s1-launcher/.incoming/s1_wifi',
                           '/data/s1-launcher/.incoming/payload'):
                raise RuntimeError('Unexpected launcher executable: '+exe)
            result[int(pid)] = open(path+'/comm').read().strip()
        except (FileNotFoundError, ProcessLookupError):
            continue
    return result
for pid, name in launcher_processes().items():
    if name == 's1_wifi' and launcher_processes().get(pid) == name:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
for _ in range(350):
    pending = launcher_processes()
    if not pending:
        break
    time.sleep(.1)
else:
    raise RuntimeError('SDK processes still active: '+str(pending))
"""
        self.checked(PYTHON + shlex.quote(code))
        for service in ('dji_sw_uav', 'dji_camera', 'dji_vision'):
            query = 'getprop init.svc.' + service
            if self.shell(query) == 'stopped':
                self.checked('setprop ctl.start ' + service)
            for _ in range(25):
                if self.shell(query) == 'running':
                    break
                time.sleep(.2)
            else:
                raise SystemExit(f'{service} did not start. Check the device and retry s1 restore.')
        require(not self.running(), 'Launcher restarted during restoration')
        print('SDK processes stopped. dji_sw_uav, dji_camera and dji_vision running.', flush=True)


def read_device_files(usb):
    directories = [BASE, WORK, STAGE]
    files = [DISABLED, SCRATCH, SCRATCH+'.bak', SCRIPT_PATH, OLD_PATH, LOG, KEY, EXE,
             WORK+'/user', WORK+'/.stage', STAGE+'/payload']
    metadata = usb.inspect(directories+files)
    for p, info in metadata.items():
        require(info[0] == (stat.S_IFDIR if p in directories else stat.S_IFREG),
                f'Unexpected file type at {p}')
        require(info[4] < 128*1024*1024, f'Unexpected size at {p}')
        if not p.startswith(WORK):
            require(info[1] == 0, f'Unexpected owner at {p}')
    require(SCRATCH in metadata, 'Missing Scratch script')
    data = {}
    for p in files:
        if p in metadata:
            content = usb.pull(p)
            require(len(content) == metadata[p][4], f'File changed during backup: {p}')
            data[p] = content
    return data, metadata


def already_restored(usb, files, meta):
    # A restored S1 has no pairing key. Inspect the device, not PC receipts.
    if set(meta) != {SCRATCH} or digest(files[SCRATCH]) not in (STOCK, RECOVERY_BASE):
        return False
    require(meta[SCRATCH][1:4] == [0, 0, 0o600], 'Unexpected Scratch owner or permissions')
    if usb.running():
        return False  # A previous removal may have left the launcher running.
    workers = usb.shell(r"""ps | busybox awk '$8 != "Z" && $NF ~ /^\/data\/s1-launcher\// {print $2}'""")
    require(not workers, 'SDK processes still active: ' + workers)
    services = ('dji_camera', 'dji_vision', 'dji_sw_uav', 'dji_network', 'dji_scratch')
    inactive = [name for name in services if usb.shell('getprop init.svc.' + name) != 'running']
    require(not inactive, '純正サービスの稼働を確認できません: ' + ', '.join(inactive))
    print('復元済みです。起動ファイル、SDK の撤去、純正サービス 5 件の稼働を確認しました。')
    print('機体への書き込みや追加のバックアップは行っていません。')
    return True


def snapshot(usb, pair, action, data, metadata):
    saved = Path(tempfile.mkdtemp(prefix=action+'-', dir=pair))
    for p, content in data.items():
        save(saved / p.replace('/', '_'), content)
    manifest = dict(serial=usb.serial, stock_sha256=STOCK, metadata=metadata,
                    sha256={p:digest(v) for p,v in data.items()})
    save(saved/'manifest.json', json.dumps(manifest, indent=2).encode())
    print('Verified USB backup', saved, flush=True)


def shutdown_apps(usb):
    helper = STAGE + '/shutdown.py'
    usb.checked(f'umask 077 && mkdir -p {STAGE} && chmod 700 {STAGE}')
    try:
        usb.install(helper, (SDK_ROOT/'tools/s1_project_device.py').read_bytes(), 600)
        code = f"exec(compile(open({helper!r},'rb').read(),{helper!r},'exec'))"
        usb.checked(PYTHON + shlex.quote(code) + ' shutdown all')
    finally:
        usb.checked(f'rm -f {helper} {STAGE}/payload')


def provision(usb, pair, action, expected_key=None, *, inspected=None):
    require(action in ('setup', 'restore'), 'Unknown provisioning action')
    if inspected is None:
        files, meta = read_device_files(usb)
        if action == 'restore' and expected_key is None and already_restored(usb, files, meta):
            return True
    else:
        files, meta = inspected
    if expected_key is not None:
        require(files.get(KEY, expected_key) == expected_key and
                ((pair/'key').read_bytes() == expected_key if (pair/'key').exists()
                 else unit_id(expected_key) == pair.name), 'Pairing changed during backup')
    source = files[SCRATCH]
    base = source
    for hook in (HOOK, PREVIOUS_HOOK, LEGACY_HOOK):
        if hook + MARKER in source:
            base = source.replace(hook + MARKER, MARKER, 1)
            break
    fingerprint = digest(base)
    known_base = fingerprint in (STOCK, PROFILE, RECOVERY_BASE)
    modified = known_base and (source != base or fingerprint == PROFILE)
    if action != 'setup' or not modified:
        snapshot(usb, pair, action, files, meta)
    require(known_base,
            'Unknown Scratch changes. Preserved backup and left device untouched.')
    # Only remove the legacy SDK block from a known profile. Verify the
    # resulting stock bytes independently before allowing any device writes.
    restore_source = base
    if fingerprint == PROFILE:
        prefix, found, tail = base.partition(b'\n# S1 SDK vision profile.')
        _, loop, body = tail.partition(MARKER)
        restore_source = prefix + loop + body
        require(found and loop and digest(restore_source) == STOCK, 'Cannot verify stock Scratch')
    original = pair/'original'/'dji_scratch.py.bak'
    if action == 'setup' or not original.exists():
        # Reconstruct the verified pre-SDK copy even on a new PC.
        original.parent.mkdir(mode=0o700, exist_ok=True)
        if original.exists():
            require(original.read_bytes() == restore_source,
                    f'Existing original differs. Backup preserved, device untouched: {original}')
        else:
            save(original, restore_source)
        print('Verified pre-SDK backup', original, digest(restore_source), flush=True)
    has_launcher = source != base
    # Keep the paired hashes across upgrades, even if an earlier transfer failed mid-install.
    known = pair/'versions.json'
    hashes = set(json.loads(known.read_text())) if known.exists() else set()
    if BINARY.is_file():
        hashes.add(digest(BINARY.read_bytes()))
    if EXE in files:
        require(digest(files[EXE]) in hashes or has_launcher, 'Unknown launcher executable')
        hashes.add(digest(files[EXE]))
    if KEY in files:
        require(len(files[KEY]) == 32, 'Invalid existing pairing key')
    if BASE in meta:
        require(has_launcher or known.exists() or EXE in files,
                'Unrecognized /data/s1-launcher directory')
    if action == 'setup' and SCRIPT_PATH in files:
        require(digest(files[SCRIPT_PATH]) == SCRIPT,
                'Legacy or unknown sdk.sh. Restore before activating the launcher.')
    if action == 'setup':
        require(usb.shell(PYTHON + shlex.quote(ADB_CHECK.decode()+'\nprint(int(s1_adb_ready()))')) == '1',
                'USB ADB の起動状態を確認できません。SDK の導入を中止しました。')
        check = GUARD.decode() + '\nprint(int(s1_safe_boot()))'
        require(usb.shell(PYTHON + shlex.quote(check)) == '0',
                'Recovery marker present or SD check failed. Launcher setup skipped.')
        bundle = os.environ.get('S1_TELEMETRY_BUNDLE')
        if bundle:
            bundle = Path(bundle)
            require((bundle/'bin/s1_telemetry').is_file(), 'Build s1_telemetry first')
        program = BINARY.read_bytes()
        require(program[:6] == b'\x7fELF\x01\x01' and program[18:20] == b'\x28\x00',
                'Build the ARMv7 S1 Wi-Fi launcher first')
        require(usb.shell('if [ -e /data/sdk.disabled ]; then echo disabled; fi') != 'disabled',
                'SDK disabled by /data/sdk.disabled')
        if fingerprint == PROFILE:
            require(digest(files.get(SCRIPT_PATH,b'')) == SCRIPT, 'Unexpected existing SDK profile')
        ip = re.search(r'\binet\s+(\d+\.\d+\.\d+\.\d+)/', usb.shell('ip -4 addr show wlan0'))
        require(ip, 'Connect the S1 to Wi-Fi before pairing')
        address = str(ipaddress.IPv4Address(ip.group(1)))
        secret = files[KEY] if KEY in files else (expected_key or secrets.token_bytes(32))
        serial = usb.robot_serial()
        if serial:
            remember_serial(pair, serial)
        else:
            print('Hardware serial unavailable. Retaining existing ID.', file=sys.stderr)
        save(pair/'key', secret)
        save(pair/'address', (address+'\n').encode())
    save(known, json.dumps(sorted(hashes)).encode())
    if action == 'setup' or source != restore_source:
        usb.checked(f'umask 077 && mkdir -p {STAGE} && chmod 711 {BASE} && chmod 700 {STAGE}')
    if action == 'setup':
        usb.checked(f'mkdir -p {WORK} && busybox chown 29051:29051 {WORK} && chmod 700 {WORK}')
        if bundle:
            uid = (pair/'serial').read_text().strip() if (pair/'serial').exists() else unit_id(secret)
            auth_key = BASE+'/telemetry.key'
            usb.install(auth_key, secrets.token_bytes(32), 440)
            usb.checked(f'busybox chown 0:29051 {auth_key}')
            usb.install(UNIT_ID, (uid+'\n').encode(), 644)
            usb.install(HELPER, (SDK_ROOT/'tools/s1_project_device.py').read_bytes(), 644)
            usb.checked(f'mkdir -p {TELEMETRY} && chmod 755 {TELEMETRY}')
            for lib in sorted((bundle/'lib').glob('*.so')):
                require(re.fullmatch(r'lib[A-Za-z0-9_+.-]+\.so',lib.name), 'Invalid library name')
                usb.install(TELEMETRY+'/'+lib.name, lib.read_bytes(), 644)
            usb.install(TELEMETRY+'/s1_telemetry', (bundle/'bin/s1_telemetry').read_bytes(), 755)
        for p, blob, mode in [(KEY,secret,600), (EXE,program,700), (SCRATCH,patched(base),600)]:
            if files.get(p) != blob:
                usb.install(p,blob,mode)
        info = usb.inspect([BASE,WORK,KEY,EXE,SCRATCH])
        for p,uid,mode in [(BASE,0,0o711), (WORK,29051,0o700), (KEY,0,0o600),
                           (EXE,0,0o700), (SCRATCH,0,0o600)]:
            require(info[p][1:4] == [uid,uid,mode], f'Bad owner or permissions at {p}')
        usb.checked(f'rm -f {STAGE}/payload && rmdir {STAGE} && sync')
        if not usb.running():
            launch = ADB_CHECK.decode() + """
if not s1_adb_ready(): raise RuntimeError("USB ADB unavailable")
import subprocess
with open('/dev/null','r+b') as null:
    subprocess.Popen(['/data/s1-launcher/s1_wifi'],cwd='/data/s1-launcher',stdin=null,
                     stdout=null,stderr=null,close_fds=True,start_new_session=True)"""
            usb.checked(PYTHON+shlex.quote(launch))
            time.sleep(1)
            require(usb.running(), 'Launcher did not stay running. Check S1 and retry setup.')
        elif files.get(EXE) != program:
            print('Updated launcher on disk. Reboot S1 to activate this version.')
        print('Paired S1', (pair/'serial').read_text().strip() if (pair/'serial').exists() else unit_id(secret), address)
        return

    if source != restore_source:
        usb.install(SCRATCH, restore_source, 600)
    require(usb.pull(SCRATCH) == restore_source, 'Scratch verification failed')
    usb.checked('sync')
    if HELPER in usb.inspect([HELPER]):
        # Run only the local, trusted manager. It drops privileges before reading any app data.
        # Android 4.4 adb rejects long shell commands. Transfer the verified
        # manager separately, including when retrying after Scratch was restored.
        shutdown_apps(usb)
    usb.restore_runtime()
    if files.get(DISABLED)==PAUSE_TAG:
        usb.checked(f'rm -f {DISABLED}')
    # Remove only known SDK paths. Never recursively delete user data.
    for p, expected in [(SCRIPT_PATH,SCRIPT),(OLD_PATH,OLD_SCRIPT),(SCRATCH+'.bak',STOCK)]:
        if p in files:
            if digest(files[p]) == expected or (p == SCRIPT_PATH and digest(files[p]) in (LEGACY_SCRIPT, PREVIOUS_SCRIPT)):
                usb.checked(f'rm -f {p}')
            else:
                print('Unrecognized file preserved:', p)
    if LOG in files and files[LOG].splitlines() in ([b'SDK profile ready'], [b'dji_vision stopped', b'dji_camera stopped',
                                                   b'dji_sw_uav stopped', b'SDK profile ready']):
        usb.checked(f'rm -f {LOG}')
    if BASE in meta or source != restore_source:
        if HELPER in usb.inspect([HELPER]):
            usb.checked(f'rm -rf {WORK}/projects {TELEMETRY} && rm -f {HELPER} {UNIT_ID} {BASE}/telemetry.key {WORK}/units.lock {WORK}/camera.calib {WORK}/camera.calib.new {WORK}/telemetry.log {WORK}/camera.log {WORK}/mic.log {WORK}/hw.log')
            usb.shell('rmdir /tmp/s1-zenoh 2>/dev/null')
        usb.checked(f'rm -f {EXE} {KEY} {WORK}/user {WORK}/.stage {STAGE}/payload')
        require(not usb.inspect([EXE, KEY, WORK+'/user', WORK+'/.stage']), 'SDK cleanup incomplete')
        for path in (WORK,STAGE,BASE):
            usb.shell(f'rmdir {path} 2>/dev/null')
        remaining = usb.inspect([BASE])
        if remaining:
            print('Additional files in launcher directory preserved')
    usb.checked('sync')
    print('Scratch SHA-256 verified', digest(restore_source), flush=True)
    for local in ('key','address','deployed.sha256','deployed.name'):
        (pair/local).unlink(missing_ok=True)


def pairing_key(usb):
    meta = usb.inspect([KEY])
    if KEY not in meta:
        return None
    require(meta[KEY][0]==stat.S_IFREG and meta[KEY][1]==0 and meta[KEY][4]==32,
            'Invalid device pairing file')
    secret = usb.pull(KEY)
    require(len(secret)==32, 'Invalid device pairing key length')
    return secret


def remember_serial(pair, serial):
    require(re.fullmatch('[A-Z0-9]{10,32}', serial), 'Invalid S1 serial')
    path = pair/'serial'
    require(not path.exists() or path.read_text().strip() == serial, 'S1 serial changed for this pairing')
    for other in pair.parent.glob('*/serial'):
        if other != path and (other.parent/'key').is_file():
            require(other.read_text().strip() != serial, 'Serial belongs to another pairing')
    save(path, (serial+'\n').encode())


RESTART_NOTICE = 'S1 本体を再起動してから ADB を有効にし、USB で再接続してください。'


def boot_marker(root, usb):
    # The ADB serial is shared by multiple S1s. The kernel UUID is per boot.
    boot = usb.shell('cat /proc/sys/kernel/random/boot_id')
    require(re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', boot),
            '機体の起動 ID を取得できません。ADB 接続を確認してください。')
    return root/('.restored-boot-' + boot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['setup','restore'])
    parser.add_argument('serial')
    parser.add_argument('--id-fd',type=int)
    parser.add_argument('--check-boot', action='store_true')
    args = parser.parse_args()
    require(re.fullmatch(r'[A-Za-z0-9_-]+', args.serial), 'Specify USB serial')
    os.umask(0o077)
    root = PAIRS
    root.mkdir(parents=True,exist_ok=True)
    with (root/'.registry.lock').open('a') as registry:
        fcntl.flock(registry,fcntl.LOCK_EX)
        registered = inventory(root)
        usb = USB(args.serial)
        marker = boot_marker(root, usb)
        if args.action == 'setup':
            require(not marker.exists(), '復元後に再起動していないため、セットアップを中止しました。' + RESTART_NOTICE)
        if args.check_boot:
            return
        secret = pairing_key(usb)
        inspected = None
        if secret is None and args.action == 'restore':
            inspected = read_device_files(usb)
            if already_restored(usb, *inspected):
                if marker.exists():
                    print('再セットアップする場合は、' + RESTART_NOTICE)
                return
        if secret is None and args.action == 'setup':
            secret = secrets.token_bytes(32)
        uid = paired_id(root, registered, secret) if secret else 'unpaired-'+usb.serial
        pair = root/uid
        pair.mkdir(mode=0o700,exist_ok=True)
        pair.chmod(0o700)
        if (pair/'key').exists():
            require((pair/'key').read_bytes()==secret, 'S1 ID collision')
        with (pair/'lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit('Stop the active S1 session before provisioning or restoring.')
            try:
                provision(usb,pair,args.action,secret,inspected=inspected)
            finally:
                # Launcher hashes belong to a paired identity only.
                if secret is None:
                    (pair/'versions.json').unlink(missing_ok=True)
        if args.action == 'restore':
            save(marker, b'')
        # Free the serial for a future pairing without reusing old receipts.
        if args.action == 'restore' and secret and (pair/'serial').is_file():
            archive = Path(tempfile.mkdtemp(prefix='restored-'+uid+'-', dir=root))
            pair.rename(archive/'backup')
            print('Archived previous pairing:', archive/'backup')
        registered = inventory(root)
        if args.action=='setup':
            uid = paired_id(root, registered, secret)
            print('S1 ID list:',root/'devices.txt')
            if args.id_fd is not None:
                os.write(args.id_fd,uid.encode('ascii'))
        elif args.action == 'restore':
            print('復元が完了しました。純正アプリを使う場合は本体の電源を入れ直してください。')
            print('再セットアップする場合は、' + RESTART_NOTICE)
            print('再起動後、純正 RoboMaster アプリで接続とカメラ映像を確認してください。')


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        # The command can include an entire program. Do not print it on failure.
        sys.exit(f'USB 経由の処理に失敗しました（終了コード {exc.returncode}）。直前のエラーと s1 devices の結果を確認してください。')
    except subprocess.TimeoutExpired:
        sys.exit('USB 経由の処理がタイムアウトしました。機体の状態と s1 devices の結果を確認してください。')

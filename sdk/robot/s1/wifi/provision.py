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
    from .units import inventory, unit_id
else:
    from units import inventory, unit_id


SDK_ROOT = Path(__file__).resolve().parents[3]
DEV_ENV = Path('/workspace') if SDK_ROOT == Path('/sdk') else SDK_ROOT.parent / 'dev-env'
ARTIFACTS = DEV_ENV / 'artifacts'
SDK = SDK_ROOT / 'robot/s1'
BINARY = ARTIFACTS / 'cmake/s1wifi/s1_wifi'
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
HOOK = b'\n' + GUARD + b"""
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
for p in %r:
    if os.path.lexists(p):
        s=os.lstat(p)
        out[p]=[stat.S_IFMT(s.st_mode),s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),s.st_size]
print(json.dumps(out))''' % list(paths)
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
        return bool(self.shell('busybox pidof s1_wifi 2>/dev/null'))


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


def snapshot(usb, pair, action, data, metadata):
    saved = Path(tempfile.mkdtemp(prefix=action+'-', dir=pair))
    for p, content in data.items():
        save(saved / p.replace('/', '_'), content)
    manifest = dict(serial=usb.serial, stock_sha256=STOCK, metadata=metadata,
                    sha256={p:digest(v) for p,v in data.items()})
    save(saved/'manifest.json', json.dumps(manifest, indent=2).encode())
    print('Verified USB backup', saved, flush=True)


def provision(usb, pair, action, expected_key=None):
    files, meta = read_device_files(usb)
    if expected_key is not None:
        require(files.get(KEY, expected_key) == expected_key and
                unit_id(expected_key)==pair.name, 'Pairing changed during backup')
    source = files[SCRATCH]
    base = source
    for hook in (HOOK, LEGACY_HOOK):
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
    if action == 'setup':
        # Reconstruct the verified pre-SDK copy even on a new PC.
        original = pair/'original'/'dji_scratch.py.bak'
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
    if action in ('setup', 'resume', 'pause') and SCRIPT_PATH in files:
        require(digest(files[SCRIPT_PATH]) == SCRIPT,
                'Legacy or unknown sdk.sh. Restore before activating the launcher.')
    if action == 'resume':
        require(source == patched(base), 'Update the launcher with setup before resuming')
    if action in ('pause','resume'):
        require(has_launcher and EXE in files and KEY in files,
                'Expected an installed S1 Launcher')
        require(DISABLED not in files or files[DISABLED] == PAUSE_TAG,
                'Existing disable marker preserved')
        if action == 'pause' and DISABLED not in files:
            usb.checked(f'umask 077 && mkdir -p {STAGE} && chmod 700 {STAGE}')
            usb.install(DISABLED, PAUSE_TAG, 600)
            require(usb.pull(DISABLED) == PAUSE_TAG, 'Pause marker verification failed')
        elif action == 'resume' and DISABLED in files:
            usb.checked(f'rm -f {DISABLED}')
            require(not usb.inspect([DISABLED]), 'Resume failed')
        else:
            print('Already in requested state')
            return
        usb.checked('sync')
        print('SDK', action, 'verified. App and key preserved. Rebooting S1.', flush=True)
        usb.run(usb.adb+['reboot'])
        return
    if action == 'restore-check':
        print('Verified restore source SHA-256', digest(restore_source))
        print('No device changes. Current Scratch', digest(source))
        return
    if action == 'setup':
        check = GUARD.decode() + '\nprint(int(s1_safe_boot()))'
        require(usb.shell(PYTHON + shlex.quote(check)) == '0',
                'Recovery marker present or SD check failed. Launcher setup skipped.')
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
        for p, blob, mode in [(KEY,secret,600), (EXE,program,700), (SCRATCH,patched(base),600)]:
            if files.get(p) != blob:
                usb.install(p,blob,mode)
        info = usb.inspect([BASE,WORK,KEY,EXE,SCRATCH])
        for p,uid,mode in [(BASE,0,0o711), (WORK,29051,0o700), (KEY,0,0o600),
                           (EXE,0,0o700), (SCRATCH,0,0o600)]:
            require(info[p][1:4] == [uid,uid,mode], f'Bad owner or permissions at {p}')
        usb.checked(f'rm -f {STAGE}/payload && rmdir {STAGE} && sync')
        if not usb.running():
            launch = """import subprocess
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

    if files.get(DISABLED)==PAUSE_TAG:
        usb.checked(f'rm -f {DISABLED}')
    if source != restore_source:
        usb.install(SCRATCH, restore_source, 600)
    require(usb.pull(SCRATCH) == restore_source, 'Scratch verification failed')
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
        usb.checked(f'rm -f {EXE} {KEY} {WORK}/user {WORK}/.stage {STAGE}/payload')
        require(not usb.inspect([EXE, KEY, WORK+'/user', WORK+'/.stage']), 'SDK cleanup incomplete')
        for path in (WORK,STAGE,BASE):
            usb.shell(f'rmdir {path} 2>/dev/null')
        remaining = usb.inspect([BASE])
        if remaining:
            print('Additional files in launcher directory preserved')
    usb.checked('sync')
    print('Scratch SHA-256 verified', digest(restore_source), 'Rebooting S1.', flush=True)
    usb.run(usb.adb+['reboot'])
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['setup','restore','restore-check','pause','resume'])
    parser.add_argument('serial')
    parser.add_argument('--id-fd',type=int)
    args = parser.parse_args()
    require(re.fullmatch(r'[A-Za-z0-9_-]+', args.serial), 'Specify USB serial')
    os.umask(0o077)
    root = ARTIFACTS/'s1-pair'
    root.mkdir(parents=True,exist_ok=True)
    with (root/'.registry.lock').open('a') as registry:
        fcntl.flock(registry,fcntl.LOCK_EX)
        inventory(root)
        usb = USB(args.serial)
        secret = pairing_key(usb)
        if secret is None and args.action == 'setup':
            secret = secrets.token_bytes(32)
        elif secret is None:
            # Only setup creates an identity. An unpaired restore keeps its USB backup by serial.
            require(args.action not in ('pause','resume'), 'Expected an installed S1 Launcher')
        uid = unit_id(secret) if secret else 'unpaired-'+usb.serial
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
                provision(usb,pair,args.action,secret)
            finally:
                # Launcher hashes belong to a paired identity only.
                if secret is None:
                    (pair/'versions.json').unlink(missing_ok=True)
        inventory(root)
        if args.action=='setup':
            print('S1 ID list:',root/'devices.txt')
            if args.id_fd is not None:
                os.write(args.id_fd,uid.encode('ascii'))


if __name__ == '__main__':
    main()

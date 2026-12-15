"""Local Wi-Fi identities. USB serial numbers are not unique."""
from pathlib import Path
import hashlib
import fcntl
import os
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
    listing = 'S1 ID             Wi-Fi IPv4 (setup)\n' + ''.join(
        f'{uid}   {ip}\n' for uid,ip in result.items())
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
        raise ValueError('Unknown S1 ID. Run ./sdk/s1 list')
    if len(units) == 1:
        return next(iter(units))
    if not units:
        raise ValueError('No paired S1. Run ./sdk/s1 setup')
    raise ValueError('Multiple S1 units. Run ./sdk/s1 list and set S1_ID')


def main():
    os.umask(0o077)
    ROOT.mkdir(parents=True,exist_ok=True)
    with (ROOT/'.registry.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        units = inventory(ROOT)
    if sys.argv[1]=='list':
        print((ROOT/'devices.txt').read_text(),end='')
        print(ROOT/'devices.txt')
    else:
        print(select(units, sys.argv[2] if len(sys.argv)>2 else os.getenv('S1_ID')))


if __name__=='__main__':
    try:
        main()
    except (OSError,ValueError) as exc:
        sys.exit(str(exc))

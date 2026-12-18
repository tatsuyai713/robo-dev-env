"""Software stop over a dedicated TLS-PSK channel. No bench session or project lock."""
import argparse
import subprocess
import sys
from pathlib import Path

import client

def main():
    parser = argparse.ArgumentParser(prog='s1 estop', description=__doc__)
    parser.add_argument('operation', choices=['stop', 'status', 'reset'], nargs='?', default='stop')
    parser.add_argument('--id')
    args = parser.parse_args()
    command = {'stop': 'ESTOP', 'status': 'STOP_STATUS', 'reset': 'RESET_STOP'}[args.operation]
    uid = subprocess.check_output([sys.executable, Path(__file__).with_name('units.py'), 'resolve',
                                   *([args.id] if args.id else [])], text=True).strip()
    with client.connection(uid, safety=True) as channel:
        state = channel.request(command)
    if state not in ('LATCHED', 'CLEAR') or (args.operation == 'stop' and state != 'LATCHED') or (
            args.operation == 'reset' and state != 'CLEAR'):
        raise RuntimeError('Stop channel did not acknowledge request: '+state)
    print(uid, state)

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        sys.exit(f'S1 stop state unconfirmed: {exc}')

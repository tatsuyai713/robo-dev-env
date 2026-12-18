#!/usr/bin/env python3
"""Generate an S1 tracking project locally. Does not deploy or start."""
import argparse

from pathlib import Path
import secrets
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[1]
ROOT = SDK.parent if SDK != Path('/sdk') else Path('/robo-dev-env')
sys.path.insert(0, str(SDK/'tools'))

def check_wheels(log):
    angles = []
    samples = []
    for line in log.splitlines():
        if line.startswith('enc '):
            angles = [float(v) for v in line.split()[1:]]
        elif line.startswith('track ms='):
            ms = int(line.split()[1][3:])
            if len(angles) == 4:
                samples.append((ms, angles))
    for wheel in range(4):
        mid = [a[wheel] for ms, a in samples if 1850 <= ms <= 2350]
        end = [a[wheel] for ms, a in samples if ms >= 3800]
        if not mid or not end or not (min(mid) > .1 and min(mid)-max(end) > .1):
            raise RuntimeError(f'Wheel {wheel+1}: forward/reverse rotation unconfirmed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('training')
    parser.add_argument('--test-pattern',action='store_true',help='Synthetic target moves the robot even with NO ball')
    parser.add_argument('--clear-area',action='store_true',help='Enable motion only on a clear level surface with a stop operator')
    parser.add_argument('--led-only',action='store_true',help='Live camera and LED, without motion')
    parser.add_argument("--extended",action="store_true", help="Run for 30 seconds")
    parser.add_argument("--raised",action="store_true", help="All wheels lifted and secured. Continuous wheel response.")
    parser.add_argument('--seconds',type=int,help='End the session after this many seconds of tracking')
    args=parser.parse_args()
    if args.seconds is not None and (args.seconds<=0 or args.extended or args.test_pattern):
        parser.error("--seconds requires positive whole seconds without --extended or --test-pattern")
    seconds = args.seconds or (30 if args.extended else 6 if args.test_pattern else 0)
    if args.raised and (args.clear_area or args.extended or args.test_pattern or args.led_only):
        parser.error("--raised is a separate live bench test")
    if args.extended and (not args.clear_area or args.test_pattern or args.led_only):
        parser.error("--extended requires --clear-area with live tracking")
    if args.led_only and (args.clear_area or args.test_pattern):
        parser.error('--led-only requires live images and no motion')
    name='follow_'+secrets.token_hex(5)
    mode='test-pattern' if args.test_pattern else 'track'
    if args.extended:
        mode="long-track"
    if args.raised:
        mode="raised"
    elif args.led_only:
        mode='led'
    elif not args.clear_area:
        mode='check-'+mode
    print('S1',mode,'MOTION' if args.clear_area or args.raised else 'NO LEASE',flush=True)
    subprocess.run([HERE/'run',args.training,name,mode,str(seconds)],check=True,cwd=ROOT)
    print(f's1 project deploy {name} --backend native')
    print(f's1 project start {name} --supervised')
    print(f's1 project remove {name}')

if __name__=='__main__':
    main()

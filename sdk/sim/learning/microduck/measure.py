"""Measure how the stock robotd SIM answers velocity intents, for the surrogate engine and engine checks.

Runs the upstream MuJoCo body server and the unmodified `robotd --sim` (sim.microduck.robotd),
sends robot.move steps on robotd's socket exactly as duck_bridge relays microduck/cmd_vel, and
samples the body's true pose (body server, never robotd's odometry) at 50 Hz.

    python3 -m sim.learning.microduck.measure --output FILE.json [--plan default|quick] [--seed N]

Run in the robotd image (dev-env/scripts/workspace --profile robotd run --rm --no-deps robotd ...).
The output holds one record per step: the command, and time, x, y, yaw, z of the trunk.
"""
import argparse
import json
import math
import socket
import threading
import time

from sim.microduck.robotd import ground_truth, simulator

HOLD = 6.0   # s each command is held
REST = 3.0   # s of zero command between steps
STANDING_Z = 0.095  # m trunk height above which the duck stands (seated is about 0.06)
RATE = 50.0  # Hz of truth samples and of robot.move re-sends (duck_bridge relays at most 100 Hz)

# (vx, vy, wz) steps. Forward speeds bracket the stock gait's deadband; the rest map gain, lag and drift.
PLANS = {
    'default': [(v, 0., 0.) for v in (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, -0.10, -0.20, -0.30)]
    + [(0., v, 0.) for v in (0.10, 0.20, 0.30, -0.20)]
    + [(0., 0., w) for w in (0.2, 0.4, 0.7, 1.0, -0.4, -1.0)]
    + [(0.2, 0., 0.5), (0.3, 0., -0.5), (0.25, 0.1, 0.), (0.4, 0., 1.0)],
    # Where the gait wakes up, and steering while walking (the first plan showed no turning in place).
    'fine': [(v, 0., 0.) for v in (0.16, 0.17, 0.18, 0.19, 0.22, 0.35)]
    + [(0.2, 0., w) for w in (-1.0, -0.5, 0.25, 1.0)] + [(0.3, 0., w) for w in (1.0, -1.0)]
    + [(0.4, 0., w) for w in (-1.0, 0.5)] + [(0.2, v, 0.) for v in (0.2, -0.2)] + [(0., 0.25, 0.), (0., -0.3, 0.)],
    'quick': [(0.2, 0., 0.), (0., 0., 0.6)],
}


def yaw_of(q):
    w, x, y, z = q
    return math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))


def settle(read, timeout=30.):
    """robotd starts seated (keyframe SIT) and rises with the sitstand policy: wait until it stands."""
    start = time.monotonic()
    standing = None
    while time.monotonic() - start < timeout:
        if read()['trunk'][2] > STANDING_Z:
            standing = standing or time.monotonic()
            if time.monotonic() - standing > 2.:
                return
        else:
            standing = None
        time.sleep(.05)
    raise RuntimeError('robotd SIM did not stand up within 30 s')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--plan', choices=PLANS, default='default')
    parser.add_argument('--hold', type=float, default=HOLD)
    parser.add_argument('--rest', type=float, default=REST)
    args = parser.parse_args()
    steps = []
    with simulator() as (path, request), ground_truth() as read:
        with socket.socket(socket.AF_UNIX) as control:
            control.connect(path)
            command = [0., 0., 0.]
            stop = threading.Event()

            def mover():
                # robot.move as a notification, the way duck_bridge sends it.
                while not stop.is_set():
                    vx, vy, wz = command
                    packet = dict(jsonrpc='2.0', method='robot.move', params=dict(vx=vx, vy=vy, vyaw=wz))
                    control.sendall(json.dumps(packet).encode() + b'\n')
                    time.sleep(1 / RATE)
            thread = threading.Thread(target=mover, daemon=True)
            thread.start()
            settle(read)
            try:
                for target in PLANS[args.plan]:
                    record = dict(command=list(target), t=[], x=[], y=[], yaw=[], z=[], cmd=[])
                    start = time.monotonic()
                    while (elapsed := time.monotonic() - start) < args.hold + args.rest:
                        active = elapsed < args.hold
                        command[:] = target if active else (0., 0., 0.)
                        body = read()
                        record['t'].append(round(body['sim_time'], 4))
                        x, y, z = body['trunk']
                        record['x'].append(round(x, 5))
                        record['y'].append(round(y, 5))
                        record['z'].append(round(z, 5))
                        record['yaw'].append(round(yaw_of(body['imu']['quat']), 5))
                        record['cmd'].append(int(active))
                        time.sleep(max(0., (len(record['t'])) / RATE - (time.monotonic() - start)))
                    steps.append(record)
                    fallen = min(record['z']) < 0.07
                    print(json.dumps(dict(command=target, samples=len(record['t']), fallen=fallen,
                                          dx=round(record['x'][-1] - record['x'][0], 3),
                                          dy=round(record['y'][-1] - record['y'][0], 3))), flush=True)
                    if fallen:
                        request('robot.enable', on=True)
                        settle(read)
            finally:
                stop.set()
                thread.join()
    with open(args.output, 'w') as out:
        json.dump(dict(version=1, hold=args.hold, rest=args.rest, rate=RATE, steps=steps), out)
    print('saved', args.output)


if __name__ == '__main__':
    main()

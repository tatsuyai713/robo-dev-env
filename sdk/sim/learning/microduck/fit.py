"""Fit the surrogate engine to robotd SIM measurements (measure.py) and report how well it fits.

    python3 sdk/sim/learning/microduck/fit.py MEASUREMENT.json [...] [--write]

1. Steady state of every step (last 3 s of the hold, body frame): forward speed, sideways speed and
   yaw rate against the command. The wake threshold, the linear forward law and the steering law
   (k1 c + k2 c|c|, left and right separately) come from these by least squares.
2. Time constants and start delay: a grid search that replays every measured command sequence through
   the surrogate (the real control.Intents path, 50 Hz) and minimises the error of the trajectory.
3. Report: per step the measured and replayed displacement and heading change, and the RMS error.

--write stores the parameters and the report in surrogate.json, which surrogate.py loads.
Needs numpy and torch (the microduck training container has both).
"""
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import surrogate  # noqa: E402


def steady(step, window=3.0):
    t = np.array(step['t'])
    x, y = np.array(step['x']), np.array(step['y'])
    yaw = np.unwrap(np.array(step['yaw']))
    hold = np.array(step['cmd']) == 1
    idx = np.where(hold)[0]
    w = idx[t[idx] >= t[idx][-1] - window]
    dt = t[w[-1]] - t[w[0]]
    vxw, vyw = (x[w[-1]] - x[w[0]])/dt, (y[w[-1]] - y[w[0]])/dt
    heading = yaw[w].mean()
    c, s = math.cos(heading), math.sin(heading)
    return c*vxw + s*vyw, -s*vxw + c*vyw, (yaw[w[-1]] - yaw[w[0]])/dt


def load(paths):
    steps = []
    for path in paths:
        data = json.loads(Path(path).read_text())
        for step in data['steps']:
            step['steady'] = steady(step)
            steps.append(step)
    return steps


def fit_static(steps):
    """Wake threshold, forward law, steering law and lateral law from the steady states."""
    walking = [s for s in steps if s['command'][0] > 0 and s['steady'][0] > 0.03]
    still = [s for s in steps if s['command'][0] > 0 and abs(s['command'][1]) < 0.25 and s['steady'][0] <= 0.03]
    low = max((s['command'][0] for s in still), default=0.)
    high = min((s['command'][0] for s in walking), default=0.2)
    wake = round((low + high)/2, 3) if high > low else round(high, 3)
    straight = [s for s in walking if abs(s['command'][2]) < 1e-6 and abs(s['command'][1]) < 1e-6]
    a = np.array([[1., s['command'][0]] for s in straight])
    b = np.array([s['steady'][0] for s in straight])
    forward_a, forward_b = np.linalg.lstsq(a, b, rcond=None)[0]
    drift = float(np.mean([s['steady'][2] for s in straight]))
    sides = {}
    for name, sign in (('yaw_left', 1), ('yaw_right', -1)):
        turning = [s for s in walking if sign*s['command'][2] > 1e-6]
        if len(turning) >= 2:
            a = np.array([[s['command'][2], s['command'][2]*abs(s['command'][2])] for s in turning])
            b = np.array([s['steady'][2] - drift for s in turning])
            sides[name] = [float(v) for v in np.linalg.lstsq(a, b, rcond=None)[0]]
        else:
            sides[name] = surrogate.DEFAULTS[name]
    side = [s for s in steps if abs(s['command'][1]) > 0 and s['command'][0] <= 0 and abs(s['steady'][1]) > 0.02]
    still_side = [s for s in steps if abs(s['command'][1]) > 0 and s['command'][0] <= 0 and abs(s['steady'][1]) <= 0.02]
    lateral_wake = min((abs(s['command'][1]) for s in side), default=0.3)
    if still_side:
        lateral_wake = (lateral_wake + max(abs(s['command'][1]) for s in still_side
                                           if abs(s['command'][1]) < lateral_wake))/2 if any(
            abs(s['command'][1]) < lateral_wake for s in still_side) else lateral_wake
    lateral_gain = float(np.mean([s['steady'][1]/s['command'][1] for s in side])) if side else 0.
    return dict(wake=float(wake), forward_a=float(forward_a), forward_b=float(forward_b), yaw_drift=drift,
                **sides, lateral_wake=float(round(lateral_wake, 3)),
                lateral_gain=lateral_gain)


def replay(steps, params):
    """Replay each step's commands through the surrogate. Returns per-step (dx, dy, dyaw) body frame."""
    import torch
    out = []
    n = len(steps)
    bodies = surrogate.SurrogateBodies(n, 'cpu', params)
    zero = torch.zeros(n)
    yaw0 = torch.tensor([s['yaw'][0] for s in steps], dtype=torch.float32)
    bodies.place(zero, zero, yaw0)
    length = max(len(s['t']) for s in steps)
    commands = torch.zeros(length, n, 3)
    for j, s in enumerate(steps):
        for k, active in enumerate(s['cmd']):
            commands[k, j] = torch.tensor(s['command']) if active else 0.
    xs, ys, yaws = [], [], []
    for k in range(length):
        bodies.intents.move(commands[k])
        bodies.tick()
        xs.append(bodies.x.clone())
        ys.append(bodies.y.clone())
        yaws.append(bodies.yaw.clone())
    xs, ys = torch.stack(xs).numpy(), torch.stack(ys).numpy()
    yaws = np.unwrap(torch.stack(yaws).numpy(), axis=0)
    for j, s in enumerate(steps):
        m = len(s['t'])
        out.append(dict(x=xs[:m, j], y=ys[:m, j], yaw=yaws[:m, j]))
    return out


def errors(steps, replays):
    rows = []
    for s, r in zip(steps, replays):
        x0, y0, yaw0 = s['x'][0], s['y'][0], s['yaw'][0]
        mx, my = np.array(s['x']) - x0, np.array(s['y']) - y0
        myaw = np.unwrap(np.array(s['yaw'])) - yaw0
        c, si = math.cos(yaw0), math.sin(yaw0)
        # body frame of the start pose
        mbx, mby = c*mx + si*my, -si*mx + c*my
        rx, ry = r['x'] - r['x'][0], r['y'] - r['y'][0]
        rbx, rby = c*rx + si*ry, -si*rx + c*ry
        ryaw = r['yaw'] - r['yaw'][0]
        position = np.hypot(mbx - rbx, mby - rby)
        rows.append(dict(command=s['command'], measured=[round(float(mbx[-1]), 3), round(float(mby[-1]), 3),
                                                         round(float(myaw[-1]), 3)],
                         surrogate=[round(float(rbx[-1]), 3), round(float(rby[-1]), 3), round(float(ryaw[-1]), 3)],
                         final_position_error=round(float(position[-1]), 3),
                         rms_position_error=round(float(np.sqrt((position**2).mean())), 3),
                         final_yaw_error=round(float(abs(myaw[-1] - ryaw[-1])), 3)))
    return rows


def score(rows):
    return float(np.mean([r['rms_position_error'] for r in rows]) + 0.1*np.mean([r['final_yaw_error'] for r in rows]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('measurements', nargs='+')
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    steps = load(args.measurements)
    params = dict(surrogate.DEFAULTS, **fit_static(steps))
    best = None
    for tau_v in (0.3, 0.5, 0.8, 1.2, 1.6):
        for tau_w in (0.3, 0.6, 1.0, 1.5):
            for delay in (0.0, 0.3, 0.6, 1.0):
                trial = dict(params, tau_v=tau_v, tau_w=tau_w, start_delay=delay)
                value = score(errors(steps, replay(steps, trial)))
                if best is None or value < best[0]:
                    best = (value, trial)
    params = best[1]
    rows = errors(steps, replay(steps, params))
    summary = dict(steps=len(rows), mean_rms_position_error=round(float(np.mean([r['rms_position_error'] for r in rows])), 3),
                   max_final_position_error=round(float(max(r['final_position_error'] for r in rows)), 3),
                   mean_final_yaw_error=round(float(np.mean([r['final_yaw_error'] for r in rows])), 3))
    print(json.dumps(dict(parameters=params, summary=summary), indent=2))
    for r in rows:
        print(json.dumps(r))
    if args.write:
        rounded = lambda v: [round(x, 4) for x in v] if isinstance(v, list) else round(v, 4)
        record = dict(parameters={k: rounded(v) for k, v in params.items()}, summary=summary, steps=rows,
                      measurements=[Path(p).name for p in args.measurements],
                      window=f'{steps[0]["t"][-1] - steps[0]["t"][0]:.1f} s per step (hold + rest)')
        surrogate.PARAMS.write_text(json.dumps(record, indent=1) + '\n')
        print('saved', surrogate.PARAMS)


if __name__ == '__main__':
    main()

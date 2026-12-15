"""Goal-reaching reinforcement learning on the SDK's planar S1 simulator."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2] if (HERE/'engines.py').exists() else Path('/sdk')
sys.path.append(str(SDK/'sim/learning/s1'))
sys.path.insert(0, str(SDK / 'robot/s1/ros2/s1_ros2'))
from s1_ros2.simulation import Simulation

if __package__:
    from . import model_io
else:
    import model_io

SPEED = model_io.SPEED
TOLERANCE = model_io.TOLERANCE
OBS_SCALE = model_io.OBS_SCALE
VERSION = 1
DURATION = 16.
EVAL_SEED = 20261214


def observe(x, y, yaw, goal_x, goal_y):
    dx, dy = goal_x - x, goal_y - y
    d = math.hypot(dx, dy)
    if d <= TOLERANCE or not math.isfinite(d) or not math.isfinite(yaw):
        return np.zeros(2, dtype=np.float32)
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array([c*dx+s*dy, -s*dx+c*dy], dtype=np.float32) / max(OBS_SCALE, d)


def matrices(theta):
    if theta.shape != (32,) or not np.isfinite(theta).all():
        raise ValueError('expected 32 finite weights')
    return theta[:16].reshape(8, 2), theta[16:].reshape(2, 8)


def infer(weights, obs):
    w1, w2 = weights
    return SPEED * np.tanh(w2 @ np.tanh(w1 @ obs))


def tasks(rng, count):
    # A random rotation of evenly spaced bearings avoids missing an axis in a batch.
    phase = rng.uniform(-math.pi, math.pi)
    for i in range(count):
        x, y = rng.uniform(-0.8, 0.8, 2)
        yaw = rng.uniform(-math.pi, math.pi)
        r = rng.uniform(0.15, 0.85)
        angle = yaw + phase + i*math.tau/count
        yield (float(x), float(y), yaw, x+r*math.cos(angle), y+r*math.sin(angle))


def rollout(theta, task, dt=0.25, callback=None, simulator=Simulation):
    sim = simulator()
    sim.x, sim.y, sim.yaw, gx, gy = task
    if simulator is not Simulation:
        sim.data.qpos[:3] = task[:3]
    weights = matrices(theta)
    initial = distance = math.hypot(gx-sim.x, gy-sim.y)
    score = length = 0.
    contact = False
    for step in range(round(DURATION/dt)):
        obs = observe(sim.x, sim.y, sim.yaw, gx, gy)
        vx, vy = map(float, infer(weights, obs))
        sim.apply('drive', vx=vx, vy=vy, wz=0.)
        sample = sim.step(dt)
        prev = distance
        distance = math.hypot(gx-sim.x, gy-sim.y)
        contact = sim.contact is not None
        length += dt * math.hypot(vx, vy)
        # Only state transitions and rewards are used. No target actions are supplied.
        score += (prev-distance)/initial - dt*(distance/initial + 0.05)/DURATION
        if callback:
            callback(sim, sample, gx, gy, distance, vx, vy)
        if contact or distance <= TOLERANCE:
            score += -2.0 if contact else 1.0
            break
    sim.apply('stop')
    if callback:
        callback(sim, sim.step(dt), gx, gy, distance, 0., 0.)
    return dict(score=float(score), distance=float(distance), path=float(length),
                seconds=(step+1)*dt, success=bool(distance <= TOLERANCE and not contact),
                contact=contact)


def evaluate(theta, episodes=64, seed=EVAL_SEED, dt=0.1):
    episodes_data = [rollout(theta, t, dt) for t in tasks(np.random.default_rng(seed), episodes)]
    return dict(episodes=episodes, seed=seed, dt=dt,
                successes=sum(e['success'] for e in episodes_data),
                contacts=sum(e['contact'] for e in episodes_data),
                **{'mean_'+field: float(np.mean([e[field] for e in episodes_data]))
                   for field in ('score', 'distance', 'path', 'seconds')})


def optimize(seed, generations, population, batch, metrics, *, initial=None, backend=None):
    # Cross-entropy policy search. The whole population faces the same batch
    # within a generation. Keep a champion on a separate fixed validation set.
    rng = np.random.default_rng(seed)
    validation = list(tasks(np.random.default_rng(seed + 1), 10 if backend is None else 4))
    mean = np.zeros(32) if initial is None else initial.astype(np.float64)
    sigma = np.full(32, 0.65 if initial is None else 0.12)

    def scores(candidates, scenarios):
        if backend is not None:
            values = backend.score(candidates, scenarios)
            if values.shape != (len(candidates),) or not np.isfinite(values).all():
                raise ValueError("invalid physics scores")
            return values
        return np.array([sum(rollout(theta, t)['score'] for t in scenarios)/len(scenarios)
                         for theta in candidates])
    champion = mean.astype(np.float32)
    best = -math.inf if initial is None else float(scores(champion[None], validation)[0])
    for gen in range(generations):
        batch_tasks = list(tasks(rng, batch))
        population_theta = rng.normal(mean, sigma, (population, 32)).astype(np.float32)
        population_theta[0] = mean
        score = scores(population_theta, batch_tasks)
        elite = population_theta[score.argsort()[-max(2, population//5):]]
        mean = 0.2*mean + 0.8*elite.mean(axis=0)
        sigma = np.maximum(0.02, 0.4*sigma + 0.6*elite.std(axis=0))
        finalists = np.stack((elite[-1], mean.astype(np.float32)))
        for theta, value in zip(finalists, scores(finalists, validation)):
            if value > best:
                best, champion = value, theta.copy()
        row = dict(generation=gen + 1, batch_return=float(score.mean()), best_validation=best)
        row['engine'] = backend.engine if backend else 'planar'
        print(json.dumps(row), file=metrics, flush=True)
        if backend:
            print(json.dumps(row), flush=True)
    return champion


def header_bytes(theta):
    w1, w2 = matrices(theta)
    lines = ['#pragma once', '// Generated by train.py. Float32 weights, output-major order.',
             'namespace s1_policy {']
    for name, matrix in [('W1', w1), ('W2', w2)]:
        lines.append(f'inline constexpr float {name}[{len(matrix)}][{matrix.shape[1]}] = {{')
        for row in matrix:
            lines.append('    {' + ', '.join(f'{v:.9e}f' for v in row) + '},')
        lines.append('};')
    lines.append('} // namespace s1_policy')
    return ('\n'.join(lines)+'\n').encode('ascii')


def export(theta, dest):
    dest.write_bytes(header_bytes(theta))


def load_model(directory):
    metadata = json.loads((directory/'manifest.json').read_text())
    path = directory/'policy.npy'
    data = path.read_bytes()
    if type(metadata['version']) is not int or metadata['version'] != VERSION or sha256(data).hexdigest() != metadata['sha256']:
        raise ValueError('incompatible or altered policy')
    theta = np.load(BytesIO(data), allow_pickle=False)
    if not isinstance(theta, np.ndarray) or theta.dtype != np.float32:
        raise ValueError('expected float32')
    header_sha256 = sha256(header_bytes(theta)).hexdigest()
    spec = model_io.validate(directory, metadata, header_sha256)
    return theta, spec


def load(directory):
    return load_model(directory)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='mode', required=True)
    train = subs.add_parser('train')
    train.add_argument('--output', type=Path, required=True)
    train.add_argument('--seed', type=int, default=42)
    train.add_argument('--generations', type=int, default=20)
    train.add_argument('--population', type=int, default=24)
    train.add_argument('--batch', type=int, default=6)
    train.add_argument('--engine', choices=('planar', 'mujoco', 'isaac'), default='planar')
    train.add_argument('--physics-generations', type=int, default=3)
    for mode in ('evaluate', 'export', 'replay'):
        child = subs.add_parser(mode)
        child.add_argument('directory', type=Path)
        if mode == 'export':
            child.add_argument('--header', type=Path, required=True)
        elif mode == 'evaluate':
            child.add_argument('--episodes', type=int, default=64)
            child.add_argument('--seed', type=int, default=EVAL_SEED)
        else:
            child.add_argument('--bag', type=Path, required=True)
            child.add_argument('--seed', type=int, default=EVAL_SEED)
    args = parser.parse_args()
    if getattr(args, 'seed', 0) < 0:
        parser.error('seed must be nonnegative')
    if args.mode == 'train':
        if args.population < 4 or min(args.generations, args.physics_generations) < 1 or args.batch < 2:
            parser.error('need population >= 4, generations >= 1, batch >= 2')
        d = args.output
        if args.engine != 'isaac' or not d.is_dir() or any(d.iterdir()):
            d.mkdir(parents=True, exist_ok=False)
        with (d/'metrics.jsonl').open('x') as metrics:
            theta = optimize(args.seed, args.generations, args.population, args.batch, metrics)
            physics = {}
            if args.engine != 'planar':
                from engines import make_engine
                # Small physics batches refine a cheap kinematic warm start.
                with make_engine(args.engine) as backend:
                    physics = dict(generations=args.physics_generations, population=8, batch=3,
                                   seed=args.seed + 2, model=backend.model_name)
                    theta = optimize(physics['seed'], args.physics_generations, 8, 3,
                                     metrics, initial=theta, backend=backend)
        np.save(d/'policy.npy', theta)
        export(theta, d/'weights.hpp')
        result = evaluate(theta)
        manifest = dict(version=VERSION, algorithm='cross-entropy method', seed=args.seed,
                        engine=args.engine, physics=physics, evaluation_engine='planar',
                        population=args.population, generations=args.generations, batch=args.batch,
                        training_dt=0.25, obs_scale_m=OBS_SCALE, tolerance_m=TOLERANCE,
                        max_axis_m_s=SPEED, numpy=np.__version__, evaluation=result,
                        sha256=sha256((d/'policy.npy').read_bytes()).hexdigest())
        manifest['model_sha256'] = model_io.write(d, manifest['sha256'])
        (d/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
        print(json.dumps(manifest, indent=2))
    elif args.mode == 'evaluate':
        if args.episodes < 1:
            parser.error('episodes must be positive')
        print(json.dumps(evaluate(load(args.directory), args.episodes, args.seed), indent=2))
    elif args.mode == 'export':
        export(load(args.directory), args.header)
    else:
        from replay import replay
        replay(load(args.directory), rollout, next(tasks(np.random.default_rng(args.seed), 1)), args.bag)


if __name__ == '__main__':
    main()

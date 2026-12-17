"""Env-steps per second of the Microduck training engines, per device and number of ducks.

One env-step is one duck advanced by one robotd tick (20 ms), with the intent path and, for mujoco, the
stock walk policy and 4 physics substeps. The model interface (observe, act) is included at 10 Hz, as in
the goal example. Run in the training image, e.g.

  python bench.py --engine mujoco --device gpu --counts 64 256 1024 --seconds 20

Prints one JSON line per measurement. Used for the numbers in docs/MD/Technical/Environment/06-learning.md and
for duck_learning.AUTO_*.
"""
import argparse
import io
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import duck_learning  # noqa: E402

IO = HERE.parents[2]/'policy/duck_app/examples/goal/io.yaml'


def measure(engine, device, count, seconds, seed=0):
    import torch
    _, model = duck_learning.duck_app_io.require_model(IO)
    args = NS(engine=engine, seed=seed, parallel=count, device=device, randomize=None)
    run = duck_learning.Run(args, model, io.StringIO())
    try:
        made = time.monotonic()
        envs = run.envs(engine, count)
        rng = np.random.default_rng(seed)
        envs.reset(rng.uniform(-1, 1, count), rng.uniform(-1, 1, count), rng.uniform(-3, 3, count))
        envs.set('target', x=rng.uniform(-2, 2, count), y=rng.uniform(-2, 2, count))
        setup = time.monotonic() - made
        y = np.zeros((count, len(model['outputs'])), np.float32)
        y[:, 0] = 0.25
        for _ in range(3):  # warm up (CUDA graph capture, thread pool)
            envs.observe()
            envs.act(y)
            envs.step(0.1)
        if device == 'gpu':
            torch.cuda.synchronize()
        before, start = run.steps, time.monotonic()
        while time.monotonic() - start < seconds:
            envs.observe()
            envs.act(y)
            envs.step(0.1)
        if device == 'gpu':
            torch.cuda.synchronize()
        elapsed = time.monotonic() - start
        steps = run.steps - before
        memory = torch.cuda.max_memory_allocated()/2**20 if device == 'gpu' else None
        return dict(engine=engine, device=device, count=count, env_steps=steps, seconds=round(elapsed, 2),
                    env_steps_per_second=round(steps/elapsed), setup_seconds=round(setup, 1),
                    torch_peak_mib=round(memory) if memory else None, fallen=int(np.asarray(envs.fallen).sum()))
    finally:
        run.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--engine', choices=duck_learning.ENGINES, required=True)
    parser.add_argument('--device', choices=('cpu', 'gpu'), required=True)
    parser.add_argument('--counts', type=int, nargs='+', required=True)
    parser.add_argument('--seconds', type=float, default=15.)
    args = parser.parse_args()
    for count in args.counts:
        print(json.dumps(measure(args.engine, args.device, count, args.seconds)), flush=True)


if __name__ == '__main__':
    main()

"""Print per-core and parallel NEON rates from cpu_probe application logs."""
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

def read(path):
    rows = defaultdict(dict)
    lines = path.read_text().splitlines()
    if 'USER EXIT 0' not in lines:
        raise ValueError(f'Incomplete session: {path}')
    for line in lines:
        if not line.startswith('perf '):
            continue
        parts = dict(word.split('=') for word in line.split()[1:])
        group, cpu = int(parts['mask'],16), int(parts['id'])
        if cpu != int(parts['actual']) or abs(float(parts['result'])-1000) > 0.1:
            raise ValueError(line)
        # Each iteration has 50,000 x four vectors x four FP32 lanes.
        rows[group][cpu] = int(parts['count']), float(parts['ms'])
    result = {}
    for group in [1,2,4,8,16,3,12,28,31]:
        workers = rows[group]
        if sum(1<<i for i in workers)!=group:
            raise ValueError(f'Missing cores in group {group} in {path}')
        result[group] = sum(v[0] for v in workers.values()) * 800 / max(v[1] for v in workers.values())
    return result

if __name__=='__main__':
    runs=[read(Path(p)) for p in sys.argv[1:]]
    print('CPUs   median MMAC/s    individual runs')
    for mask in runs[0]:
        vals = [r[mask] for r in runs]
        print(''.join(str(i) for i in range(5) if mask>>i & 1),round(median(vals),2),
              [round(x,2) for x in vals])

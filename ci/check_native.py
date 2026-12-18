"""Check the desktop Native loopback against configurable CI budgets."""
import argparse
import csv
import json
import math
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('samples', type=Path)
parser.add_argument('report', type=Path)
parser.add_argument('--max-p99-us', type=float, default=1000)
parser.add_argument('--max-miss-rate', type=float, default=.01)
args = parser.parse_args()
if not 0 < args.max_p99_us < math.inf or not 0 <= args.max_miss_rate <= 1:
    parser.error('Invalid latency budget')
with args.samples.open() as stream:
    rows = list(csv.DictReader(stream))
if [int(r['sequence']) for r in rows] != list(range(300)):
    parser.error('Incomplete Native run')
latency = [float(r['latency_us']) for r in rows]
completion = [float(r['completion_us']) for r in rows]
if any(not 0 <= start <= end < math.inf for start, end in zip(latency, completion)):
    parser.error('Invalid timestamps')
period = 20000
misses = sum(us > period for us in completion)
rate = misses / len(rows)
p99 = sorted(latency)[math.ceil(.99*len(rows))-1]
passed = p99 <= args.max_p99_us and rate <= args.max_miss_rate
summary = dict(backend='native', transport='interprocess_round_trip', samples=len(rows),
               period_us=period, deadline_misses=misses, deadline_miss_rate=rate,
               latency_p99_us=p99, latency_max_us=max(latency), max_p99_us=args.max_p99_us,
               max_miss_rate=args.max_miss_rate, passed=passed)
args.report.write_text(json.dumps(summary, indent=2)+'\n')
print(json.dumps(summary))
raise SystemExit(0 if passed else 1)

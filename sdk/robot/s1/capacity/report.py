"""Summarize system snapshots and s1_capacity application output."""
import json
import math
from pathlib import Path
from statistics import median
import sys

def p95(values):
    return sorted(values)[math.ceil(len(values)*.95)-1]

def utilization(a,b):
    keys = ('user','nice','system','idle','iowait','irq','softirq','steal')
    counters = []
    for row in (a,b):
        cpu = (row.get('raw') or {}).get('cpu') or row.get('cpu') or {}
        values = cpu.get('value') or {}
        if any(type(values.get(k)) is not int or values[k] < 0 for k in keys):
            return None
        counters.append([values[k] for k in keys])
    return cpu_delta(*counters)


def cpu_delta(prev, cur):
    if len(prev)!=8 or len(cur)!=8:
        return None
    delta = [y-x for x,y in zip(prev,cur)]
    total = sum(delta)
    if min(delta)<0 or not total:
        return None
    return 100*(total-delta[3]-delta[4])/total


def snapshots(path):
    with path.open() as stream:
        if path.suffix == '.json':
            rows = json.load(stream)
            if not isinstance(rows, list):
                raise ValueError(f'{path}: expected a JSON array')
            yield from rows
        else:
            for line in stream:
                if line.strip():
                    yield json.loads(line)


class Stats:
    def __init__(self):
        self.count = self.total = 0
        self.low = self.high = None

    def add(self, value):
        if type(value) not in (int, float) or not math.isfinite(value):
            return
        self.low = min(self.low, value) if self.count else value
        self.high = max(self.high, value) if self.count else value
        self.total += value
        self.count += 1

    @property
    def average(self):
        return self.total / self.count if self.count else None


def summarize(path):
    # JSONL runs may span hours. Keep only endpoints and running aggregates.
    free, intervals, thermal = Stats(), Stats(), Stats()
    cores = [Stats() for _ in range(5)]
    clocks = [Stats() for _ in range(5)]
    first = anchor = begin = end = None
    valid = count = 0
    previous = {}
    counters = {}
    for row in snapshots(path):
        if first is None:
            first = row
        count += 1
        if valid is not None:
            valid = valid + bool(row['valid']) if row.get('valid') is not None else None
        system = row.get('system') or {}
        mem = system.get('mem_free_kib')
        if type(mem) in (float,int) and mem >= 0:
            free.add(mem/1024)
        temp = (row.get('raw') or {}).get('thermal') or {}
        if temp.get('unit') == 'driver_raw':
            thermal.add((temp.get('value') or {}).get('last'))
        for stats, value in zip(cores, system.get('cpu_core_busy_pct') or []):
            if type(value) in (int,float) and 0 <= value <= 100:
                stats.add(value)
        for stats, value in zip(clocks, system.get('cpu_core_freq_khz') or []):
            if type(value) is int and value>0:
                stats.add(value)
        for direction in ('rx','tx'):
            for kind in ('bytes','packets','errors','dropped'):
                key = f'wlan0_{direction}_{kind}'
                value = system.get(key)
                if value is not None:
                    counters.setdefault(key,0 if count==1 else None)
                if key in counters:
                    old = previous.get(key,value)
                    if type(value) is not int or value<0 or value<old:
                        counters[key] = None
                    elif counters[key] is not None:
                        counters[key] += value-old
                    previous[key] = value if type(value) is int else 0
        stamp = system.get('uptime_s')
        if stamp is None:
            continue
        if end is not None and stamp < end:
            raise ValueError(f'{path}: uptime reset, split recording by boot')
        end = stamp
        if anchor is None:
            begin, anchor = stamp, row
        elif stamp-anchor['system']['uptime_s'] >= 1:
            intervals.add(utilization(anchor,row))
            anchor = row
    if not count:
        raise ValueError(f'{path}: no snapshots')
    result = dict(samples=count, seconds=end-begin if begin is not None else None,
                  mean_cpu_pct=utilization(first,row), min_cpu_pct=intervals.low,
                  max_cpu_pct=intervals.high, free_mib=free.average,
                  min_free_mib=free.low, max_free_mib=free.high, valid=valid,
                  free_samples=free.count, thermal_samples=thermal.count,
                  min_thermal_raw=thermal.low, max_thermal_raw=thermal.high,
                  min_core_freq_khz=[s.low for s in clocks],
                  max_core_freq_khz=[s.high for s in clocks],
                  core_samples=[s.count for s in cores],
                  mean_core_busy_pct=[s.average for s in cores],
                  max_core_busy_pct=[s.high for s in cores])
    for key, delta in counters.items():
        result[key+'_delta'] = delta if count>1 else None
    return result


def dense(path):
    groups={}
    for line in path.read_text().splitlines():
        if line.startswith('dense '):
            _,n,mode,repeats,us,error=line.split()
            assert float(error)<.001
            groups.setdefault((int(n),int(mode)),[]).append(float(us))
    result=[]
    for n in sorted({n for n,m in groups}):
        scalar=groups[n,0]
        neon=groups[n,1]
        assert len(scalar)==len(neon)==100
        result.append(dict(width=n,scalar_us=median(scalar),neon_us=median(neon),
                           p95_us=p95(neon),max_us=max(neon),speedup=median(scalar)/median(neon),
                           mmac_s=n*n/median(neon)))
    return result

def realtime(path):
    lines=path.read_text().splitlines()
    samples=[list(map(float,l.split()[2:])) for l in lines if l.startswith('loop ')]
    if not samples:
        return {}
    if len(samples)!=400 or 'USER EXIT 0' not in lines:
        raise RuntimeError('incomplete 50 Hz test')
    cpu={}
    for line in lines:
        if line.startswith('/proc/stat cpu'):
            _,name,*counters=line.split()
            cpu.setdefault(name,[]).append(list(map(int,counters[:8])))
    result={'steps':len(samples),'late':sum(t>=20000 for _,t in samples)}
    for key,values in zip(('compute_us','finish_from_deadline_start_us'),zip(*samples)):
        result[key]=dict(median=median(values),p95=p95(values),maximum=max(values))
    for k,i in [('sensor_only_with_sleeping_app',0),('inference_50hz',2)]:
        result[k]={name:cpu_delta(rows[i],rows[i+1]) if len(rows)>i+1 else None for name,rows in cpu.items()}
    return result

if __name__=='__main__':
    d=Path(sys.argv[1])
    paths = [d] if d.is_file() else sorted(d.glob('*.jsonl'))
    info = {p.stem:summarize(p) for p in paths}
    if (d/'bench.log').exists():
        info['dense']=dense(d/'bench.log')
        info['loop']=realtime(d/'bench.log')
    print(json.dumps(info,indent=2))

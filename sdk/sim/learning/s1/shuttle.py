"""CEM search over a feedback policy for forward and reverse."""
import math
from pathlib import Path

TARGET = .074
VMAX = .080
AMAX = .10
APEAK = .080
LENGTH = 1.5
RADIUS = .05
MODEL = Path(__file__).resolve().parents[3]/'robot/s1/ros2/s1_ros2/models/s1.xml'


class Shuttle:
    def __init__(self, weights):
        self.smooth=len(weights)==5
        self.braking=None
        if self.smooth:
            self.cruise,self.rise,self.fall,self.offset,self.shape=weights
            if not (.070<=self.cruise<=.076 and 1.3<=self.rise<=1.9 and
                    1.3<=self.fall<=1.9 and 0<=self.offset<=.014 and abs(self.shape)<=.25):
                raise ValueError("invalid smooth policy")
        else:
            self.cruise, self.ramp, self.brake, self.standoff = weights
            if not (.074 <= self.cruise <= .080 and .15 <= self.ramp <= .40 and
                    .04 <= self.brake <= .30 and .001 <= self.standoff <= .016):
                raise ValueError('invalid policy')
        self.stage = 0
        self.origin = 0.
        self.change = 0.
        self.legs = []
        self.speed = 0.

    def step(self, now, position):
        if not math.isfinite(position):
            raise ValueError('invalid wheel estimate')
        if self.stage==4:
            return 0.
        sign = 1 if self.stage<2 else -1
        distance = sign*(position-self.origin)
        remaining = LENGTH-distance
        if self.smooth:
            # Cubic velocity minimizes integrated squared jerk for fixed
            # duration and zero acceleration at the two endpoints.
            if self.braking is None and remaining<=self.cruise*self.fall/2+self.offset:
                self.braking=now
            u=((now-self.change)/self.rise if self.braking is None
               else 1-(now-self.braking)/self.fall)
            u=min(1.,max(0.,u))
            self.speed=self.cruise*(u*u*(3-2*u)+self.shape*u*u*(1-u)**2*(2*u-1))
            if self.braking is None or u>0:
                return sign*self.speed
            self.braking=None
        elif remaining > self.standoff:
            # Short start ramp, learned braking length and coast distance.
            desired = .067+(self.cruise-.067)*min(1.,remaining/self.brake)
            self.speed = min(desired,.024+self.ramp*(now-self.change))
            return sign*self.speed
        self.legs.append(dict(distance_m=distance, end_s=now, error_m=distance-LENGTH))
        self.origin=position
        self.stage+=2
        self.change=now
        self.speed=0.
        return 0.


def rollout(item):
    import numpy as np
    from s1_ros2.physics import Physics
    weights,lag=item
    sim=Physics(MODEL)
    controller=Shuttle(weights)
    queue=[0.]*lag
    trace=[(0.,0.)]*3
    try:
        for i in range(1250):
            x=RADIUS*sum(sim._angles)/4
            speed=controller.step(i*.05,x)
            queue.append(speed)
            sim.apply('drive',vx=float(queue.pop(0)),vy=0.,wz=0.)
            sim.step(.05)
            trace.append((speed,float(sim.data.qvel[0])))
            if sim.contact:
                raise RuntimeError('wall contact')
            if controller.stage==4:
                metrics=[]
                for v in np.array(trace).T:
                    a=np.diff(v)/.05
                    j=np.diff(a)/.05
                    metrics.append(dict(peak_v=float(max(abs(v))),peak_a=float(max(abs(a))),
                        jerk_rms=float(np.sqrt(np.mean(j*j))),jerk_cost=float(.05*j@j),
                        tracking=float(np.sqrt(np.mean((abs(v[abs(v)>.065])-TARGET)**2))),
                        excess=float(np.sum((np.maximum(abs(v)-VMAX,0)/.001)**2)
                                    +np.sum((np.maximum(abs(a)-AMAX,0)/.01)**2))))
                terminal=sum((leg['error_m']/.005)**2 for leg in controller.legs)
                loss=terminal+(sim.x/.005)**2+.2*sim.elapsed
                for m in metrics:
                    loss+=m['jerk_cost']*4+(m['tracking']/.001)**2+((m['peak_a']-APEAK)/.012)**2+100*m['excess']
                return dict(reward=-float(loss),command=metrics[0],actual=metrics[1],
                            legs=controller.legs, end_m=sim.x, duration=sim.elapsed)
        raise RuntimeError('timeout')
    except RuntimeError as exc:
        return dict(reward=-1e9,error=str(exc))
    finally:
        sim.close()


def train(folder):
    import hashlib,json,sys
    import numpy as np
    from concurrent.futures import ProcessPoolExecutor
    sys.path.insert(0,str(MODEL.parents[1]))
    try:
        folder.mkdir(parents=True)
    except FileExistsError:
        path = folder / 'shuttle.json'
        try:
            saved = json.loads(path.read_text())
            policy = Shuttle(saved['weights'])
            if not policy.smooth or saved['xml_sha256'] != hashlib.sha256(MODEL.read_bytes()).hexdigest():
                raise ValueError
            legs = saved['validation']['legs']
            if len(legs) != 2 or not all(abs(leg['error_m']) <= .02 for leg in legs):
                raise ValueError
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            raise SystemExit(f'{path} を再利用できません。学習中なら完了を待ち、再学習する場合は別の実験名を指定してください。') from None
        print(f'学習済みモデルを再利用します。再学習する場合は別の実験名を指定してください。\n{path}')
        return
    rng=np.random.default_rng(43)
    lo=np.array([.070,1.30,1.30,0.,-.25])
    hi=np.array([.076,1.90,1.90,.014,.25])
    mean=(lo+hi)/2
    std=(hi-lo)/3
    best=-math.inf
    with ProcessPoolExecutor(max_workers=16) as pool:
        for gen in range(8):
            candidates=np.clip(rng.normal(mean,std,(12,5)),lo,hi)
            runs=list(pool.map(rollout,[(w,lag) for w in candidates for lag in (0,1)]))
            scores=np.array([r['reward'] for r in runs]).reshape(-1,2).mean(axis=1)
            elite=candidates[np.argsort(scores)[-4:]]
            mean=elite.mean(axis=0)
            std=np.maximum(elite.std(axis=0),(hi-lo)*.03)
            if max(scores)>best:
                best=float(max(scores))
                winner=candidates[scores.argmax()].tolist()
            line=dict(generation=gen+1,best=best,mean=float(scores.mean()),weights=winner)
            print(line,flush=True)
            with (folder/'metrics.jsonl').open('a') as stream: print(json.dumps(line),file=stream)
    evaluation=rollout((winner,2))
    baseline=rollout(([.07709193896553782,.36258445448861454,.1283734411686292,.0049821193974179155],2))
    if best<=-1e8 or any(evaluation[k]['excess'] for k in ('command','actual') if k in evaluation) or 'legs' not in evaluation or max(abs(v['error_m']) for v in evaluation['legs'])>.02:
        raise RuntimeError(evaluation)
    model=dict(weights=winner,seed=43,engine='MuJoCo',algorithm='CEM',episodes=192,
               xml_sha256=hashlib.sha256(MODEL.read_bytes()).hexdigest(),validation=evaluation,baseline=baseline,targets=dict(speed=TARGET,peak_accel=APEAK,vmax=VMAX,amax=AMAX))
    (folder/'shuttle.json').write_text(json.dumps(model,indent=2)+'\n')
    print(model,flush=True)

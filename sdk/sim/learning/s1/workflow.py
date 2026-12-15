"""Train and simulate one immutable S1 policy per experiment."""
import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import runpy
import shutil
import tempfile
import signal
import subprocess as sp
import sys
import time
import yaml

import train
import project_io

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
DEV = Path('/workspace') if SDK == Path('/sdk') else SDK.parent / 'dev-env'
ART = DEV / 'artifacts'
S1 = SDK / 's1'
PY = [sys.executable, '-B']
LB = runpy.run_path(str(SDK / 'tools/s1-lichtblick'))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2, allow_nan=False)+'\n')
    temp.replace(path)


def read(path):
    return json.loads(path.read_text())


def call(*cmd, **kwargs):
    return sp.run(cmd, check=True, **kwargs)


def stage(run):
    # Export through the same template and model checks as project new --from.
    project = run/'project'
    io = run/'io.yaml'
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        call(*PY, SDK/'tools/s1-export-app', run, tmp, *(['--io', io] if io.exists() else []))
        shutil.copytree(tmp, project, dirs_exist_ok=True)
    return project


def build_sil(project, run, target):
    install = Path('/artifacts')/run.relative_to(ART)/'host'
    call(SDK/'build', project, '--target', 'sil', '--', f'-DCMAKE_INSTALL_PREFIX={install}')
    return run/'host'/target


def sources(project):
    return {p.name:digest(p) for p in sorted(project.iterdir()) if p.is_file()}


@contextmanager
def graph(folder, live, mode, remap=None, extra=()):
    remap = remap or {}
    recording_topics = [*remap.values(), *extra]
    port = int(os.environ['S1_ROS_PORT'])
    bag = folder/'recording'
    with ExitStack() as stack:
        if live:
            workers = stack.enter_context(LB['live_session'](port,bag,extra_topics=recording_topics,simulation=True))
        else:
            router = stack.enter_context(LB['child']([S1,'ros2','router']))
            LB['wait_for'](port,router)
            workers = [router,stack.enter_context(LB['recorder'](bag,recording_topics,True))]
        time.sleep(1)
        yield stack
        if any(p.poll() is not None for p in workers):
            raise RuntimeError('Router or MCAP recorder exited early')
    info = yaml.safe_load((bag/'metadata.yaml').read_text())['rosbag2_bagfile_information']
    counts = {v['topic_metadata']['name']:v['message_count'] for v in info['topics_with_message_count']}
    save(folder/'topics.json',counts)
    required = ['/odom','/rl/goal','/rl/cmd_vel','/rl/distance','/joint_states','/tf']
    required.extend(['/sdk/wheels','/sdk/watchdog'])
    if mode == 'sil':
        required.extend(['/imu','/camera/image_color/ffmpeg','/camera/image_color','/markers'])
    if mode == 'app':
        required = ['/sdk/raw','/odom']
    required.append('/clock')
    for topic in required:
        topic = remap.get(topic, topic)
        topic = LB['sim_topic'](topic)
        if not counts.get(topic):
            raise RuntimeError(f'No recorded data for {topic}')
    print('MCAP', next(bag.glob('*.mcap')))


def session(args, run, binary, receipt):
    out = run/datetime.now().strftime('sil-%Y%m%d-%H%M%S-%f')
    out.mkdir()
    report = out/'report.json'
    goal = ['--x',str(args.x),'--y',str(args.y),'--report',report]
    print('Session',out,flush=True)
    remap = {}
    for key, original in project_io.bindings(project_io.DEFAULT).items():
        topic = receipt['topics'][key]
        if topic != original:
            remap[original] = topic
            goal.extend(['--remap', f'/sim{original}:=/sim{topic}'])
    if receipt.get('adapters'):
        goal.extend(['--adapters', json.dumps(receipt['adapters'])])
    with graph(out,args.live,'sil',remap,receipt.get('signal_topics', ())) as stack:
        stack.enter_context(LB['child']([S1,'ros2','sim','router:=false','external_sim_driver:=true']))
        env = os.environ.copy()
        site = ART/'s1-venv/lib'/f'python{sys.version_info.major}.{sys.version_info.minor}'/'site-packages'
        env['PYTHONPATH'] = str(site)+os.pathsep+env.get('PYTHONPATH','')
        call(*PY,HERE/'sil.py',binary,*goal,timeout=30,env=env)
        time.sleep(.35)
    result = read(report)
    if not result['success']:
        raise RuntimeError(f'SIL failed: {report}')
    result.update(receipt, session=out.name)
    save(report,result)
    return result


def project_sim(args):
    project = ART/'s1-projects'/args.run
    run = ART/'s1-sim'/args.run
    run.mkdir(parents=True, exist_ok=True)
    deployed = run/'deployed'
    spec = read(project/'project.json')
    target = spec['target']
    if target in ('run', 'deployment.json') or not re.fullmatch('[a-zA-Z0-9_][a-zA-Z0-9_.-]*', target):
        raise ValueError('Invalid target')
    if spec.get('middleware') != 'lwrcl':
        raise ValueError('Regenerate the app with s1 project new NAME [--from TRAINING]')
    inference = bool(spec.get('training'))
    binary = deployed/target
    if args.mode in ('sim-build','sim-deploy','sim-test'):
        receipt = {}
        if inference:
            model = read(project/'model.json')['weights']
            if digest(project/'weights.hpp') != model['header_sha256'] or (project/'model.sha256').read_text().strip() != model['sha256']:
                raise ValueError('Weights differ from exported model')
            receipt['policy_sha256'] = model['sha256']
            if target != 's1_policy':
                raise ValueError('Expected s1_policy target')
            project_io.verify(project)
            receipt.update(project_io.session_options(project/'io.yaml'))
        built = build_sil(project, run, target)
        print(built)
        if args.mode == 'sim-build':
            return
        deployed.mkdir(exist_ok=True)
        temp = deployed/'s1_policy.tmp'
        shutil.copy2(built,temp)
        temp.replace(binary)
        launcher = (project if inference else project_io.TEMPLATE)/'run'
        shutil.copy2(launcher, deployed/'run')
        receipt['launcher_sha256'] = digest(deployed/'run')
        save(deployed/'deployment.json',dict(binary_sha256=digest(binary),**receipt))
        print('SIM deployed',binary)
        if args.mode == 'sim-deploy':
            sys.path.insert(0, str(SDK/'tools'))
            import s1_sim_units
            return s1_sim_units.operation('deploy', args.run, binary=binary)
    if not (deployed/'deployment.json').is_file():
        raise ValueError(f'Run s1 project deploy {args.run} --sim first')
    receipt = read(deployed/'deployment.json')
    if digest(binary) != receipt['binary_sha256']:
        raise ValueError('Invalid SIM binary, deploy --sim again')
    launcher = deployed/'run'
    if digest(launcher) != receipt.get('launcher_sha256'):
        raise ValueError('Invalid SIM launcher, deploy --sim again')
    if not inference:
        out = run/datetime.now().strftime('app-%Y%m%d-%H%M%S-%f')
        out.mkdir()
        with graph(out,args.live,'app') as stack:
            stack.enter_context(LB['child']([S1,'ros2','sim','router:=false']))
            call(launcher,target,timeout=30)
            time.sleep(.5)
        save(out/'report.json',dict(success=True,binary=str(binary),**receipt))
        print('SIM OK',out/'report.json')
        return
    result = session(args,run,launcher,receipt)
    print('SIM OK',run/result['session']/'report.json')


def execute(args):
    run = ART/'s1-training'/args.run
    if args.mode in ('train','run'):
        if run.exists():
            raise FileExistsError(f'Experiment already exists: {run}')
        options = ['--seed', str(args.seed), '--physics-generations', str(args.physics_generations)]
        entry = '/sdk/sim/learning/s1/train.py'
        if os.environ.get('S1_TRAIN_PROJECT') == args.run:
            base = 's1-training-packages' if (ART/'s1-training-packages'/args.run).is_dir() else 's1-projects'
            entry = f'/workspace/artifacts/{base}/{args.run}/train.py'
        if args.engine == 'isaac':
            call(DEV/'scripts/isaac', 'train-s1', args.run, *options)
        elif args.engine == 'mujoco':
            call(DEV/'scripts/workspace', 'run', '--rm', '--no-deps', '-T',
                 '--pull', 'never', '--entrypoint', '/opt/sim/bin/python', 's1-sim',
                 '-B', entry, 'train', '--engine', 'mujoco',
                 '--output', f'/workspace/artifacts/s1-training/{args.run}', *options, stdin=sp.DEVNULL)
        else:
            call(*PY,HERE/'train.py','train','--output',run,*options)
        train.load(run)
        if read(run/'manifest.json')['engine'] != args.engine:
            raise RuntimeError('Training engine mismatch')
        if args.mode == 'train':
            return
    project = stage(run)
    if args.mode == 'build':
        build_sil(project, run, 's1_policy')
        return
    (run/'sil.json').unlink(missing_ok=True)
    score = train.evaluate(train.load(run),128,123)
    save(run/'evaluation.json',score)
    if score['successes'] != score['episodes'] or score['contacts']:
        raise RuntimeError('Held-out evaluation failed; inspect evaluation.json')
    binary = build_sil(project, run, 's1_policy')
    wrapper = shutil.copy2(project/'run', binary.parent/'run')
    options = project_io.session_options(project/'io.yaml')
    options['policy_sha256'] = digest(run/'policy.npy')
    proof = session(args,run,wrapper,options)
    if not proof['stale_odom_zero'] or not proof['reached']:
        raise RuntimeError('LWRCL SIL checks failed')
    proof.update(inputs=sources(project), host_sha256=digest(binary))
    save(run/'sil.json',proof)


def main():
    parser = argparse.ArgumentParser(prog='s1 policy',description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    for mode in ['sim-build','sim-deploy','sim-run','sim-test','train','build','sil','run']:
        child = modes.add_parser(mode)
        child.add_argument('run',help='experiment name in dev-env/artifacts/s1-training')
        if mode in ('train','run'):
            child.add_argument('--seed',type=int,default=42)
            child.add_argument('--engine', choices=('planar','mujoco','isaac'), default='planar',
                               help='planar only, or planar warm-up followed by physics training')
            child.add_argument('--physics-generations',type=int,default=3,
                               help='physics refinement iterations for mujoco and isaac')
        if mode not in ('train','build','sim-build','sim-deploy'):
            child.add_argument('--live',action='store_true',help='show the shared Lichtblick live view')
            child.add_argument('--x',type=float,default=.2)
            child.add_argument('--y',type=float,default=.1)
    args=parser.parse_args()
    if args.mode in ('train','run') and (args.seed < 0 or args.physics_generations < 1):
        parser.error('seed must be nonnegative and physics-generations must be positive')
    if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',args.run):
        parser.error('invalid experiment name')
    if hasattr(args,'x') and not .05 < math.hypot(args.x,args.y) <= .30:
        parser.error('choose a relative goal between 5 cm (exclusive) and 30 cm')
    base=ART/'s1-training'
    base.mkdir(parents=True,exist_ok=True)
    with (base/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.mode.startswith("sim-"):
            with (ART/'.s1-sim.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_SH)
                return project_sim(args)
        execute(args)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    try:
        main()
    except (OSError,ValueError,KeyError,RuntimeError,sp.SubprocessError) as exc:
        sys.exit(str(exc))

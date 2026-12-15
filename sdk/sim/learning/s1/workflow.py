"""Train, test and deploy one immutable S1 policy per experiment."""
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
import socket
import signal
import subprocess as sp
import sys
import time
import yaml

import train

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
    # Copy just this project's inputs. Never replace the SDK's bundled model.
    model = train.load(run)
    model_id = digest(run/'policy.npy')
    project = run/'project'
    project.mkdir(exist_ok=True)
    for name in ['CMakeLists.txt', 'main.cpp', 'neon.hpp', 'probe.cpp', 'gpu.hpp']:
        shutil.copyfile(HERE/'onboard'/name, project/name)
    shutil.copyfile(HERE/'policy.hpp', project/'policy.hpp')
    for name in ('robot_policy.hpp', 'control.hpp'):
        if (run/'control.hpp').exists():
            shutil.copyfile(run/name if name == 'control.hpp' else SDK/'policy'/name, project/name)
        else:
            (project/name).unlink(missing_ok=True)
    train.export(model, project/'weights.hpp')
    (project/'model.sha256').write_text(model_id)
    return project, model_id


def lwrcl_host(project, run):
    # Compile the same user entry point for a full rclcpp Zenoh node on the PC.
    folder = run/'lwrcl'
    folder.mkdir(exist_ok=True)
    for name in ('main.cpp','CMakeLists.txt','run'):
        shutil.copy2(SDK/'policy/s1_lwrcl'/name,folder/name)
    for name in ('weights.hpp','control.hpp','robot_policy.hpp','policy.hpp'):
        shutil.copyfile(project/name,folder/name)
    call(SDK/'build',folder,'--target','sil')
    shutil.copy2(ART/'bin/yocto/x86_64/s1_goal_policy', folder)
    return folder/'run'


def sources(project):
    return {p.name:digest(p) for p in sorted(project.iterdir()) if p.is_file()}


def host(project, run, target='s1_policy'):
    prefix = ART/('s1-pico-container' if SDK == Path('/sdk') else 's1-pico-host')/'install'
    if not (prefix/'lib/libzenohpico.a').exists():
        call('bash', '-eo', 'pipefail', SDK/'tools/s1-pico-host-build')
    build = run/'host'
    call('cmake','-S',project,'-B',build,f'-DCMAKE_PREFIX_PATH={prefix}')
    call('cmake','--build',build,'--target',target)
    return build/target


@contextmanager
def graph(folder, live, mode):
    port = int(os.environ['S1_ROS_PORT'])
    bag = folder/'recording'
    with ExitStack() as stack:
        if live:
            workers = stack.enter_context(LB['live_session'](port,bag))
        else:
            router = stack.enter_context(LB['child']([S1,'ros2','router']))
            LB['wait_for'](port,router)
            workers = [router,stack.enter_context(LB['recorder'](bag))]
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
        required.extend(['/imu','/camera/image_color/ffmpeg','/camera/image_color','/sim/markers'])
    if mode == 'bench':
        required.extend(['/cmd_vel','/sdk/ack'])
    if mode == 'app':
        required = ['/sdk/raw','/odom']
    for topic in required:
        if not counts.get(topic):
            raise RuntimeError(f'No recorded data for {topic}')
    print('MCAP', next(bag.glob('*.mcap')))


def session(args, run, mode, binary, receipt=None):
    out = run/datetime.now().strftime(mode+'-%Y%m%d-%H%M%S-%f')
    out.mkdir()
    report = out/'report.json'
    goal = ['--x',str(args.x),'--y',str(args.y),'--report',report]
    print('Session',out,flush=True)
    with graph(out,args.live,mode) as stack:
        if mode == 'sil':
            stack.enter_context(LB['child']([S1,'ros2','sim','router:=false','external_sim_driver:=true']))
            env = os.environ.copy()
            site = ART/'s1-venv/lib'/f'python{sys.version_info.major}.{sys.version_info.minor}'/'site-packages'
            env['PYTHONPATH'] = str(site)+os.pathsep+env.get('PYTHONPATH','')
            call(*PY,HERE/'sil.py',binary,*goal,timeout=30,env=env)
        else:
            if mode == 'bench':
                with socket.socket() as probe:
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    probe.bind(('127.0.0.1',7447))
                gateway = stack.enter_context(LB['child'](
                    [S1,'gateway',args.serial,'--sensors','--bench','--seconds','25']))
                LB['wait_for'](7447,gateway)
                stack.enter_context(LB['child'](
                    [S1,'ros2','real','router:=false','enable_drive:=true']))
                stack.enter_context(LB['child']([binary]))
                goal.append('--drive')
            else:
                log = stack.enter_context((out/'device.log').open('w'))
                app = sp.Popen([S1,'app-run',args.serial,'--seconds','32'],
                               stdout=log,stderr=sp.STDOUT,start_new_session=True)
                def stop():
                    if app.poll() is None:
                        app.send_signal(signal.SIGINT)
                        app.wait(timeout=25)
                stack.callback(stop)
            call(*PY,HERE/'observe.py',*goal,timeout=23)
            if mode == 'real':
                if app.wait(timeout=35):
                    raise RuntimeError(f'App failed, see {out}/device.log')
                text = (out/'device.log').read_text()
                if 'policy_sha256='+digest(run/'policy.npy') not in text or 'USER EXIT 0' not in text:
                    raise RuntimeError('Cannot verify running policy')
                print(*[line for line in text.splitlines() if line.startswith(
                    ('policy_sha256=', 'median_ns','backend=', 'USER EXIT'))], sep='\n')
        time.sleep(.35)
    result = read(report)
    if not result['success']:
        raise RuntimeError(f'{mode} failed: {report}')
    result.update(receipt or dict(policy_sha256=digest(run/'policy.npy')), session=out.name)
    save(report,result)
    return result


def project_sim(args):
    project = ART/'s1-projects'/args.run
    run = ART/'s1-sim'/args.run
    run.mkdir(parents=True, exist_ok=True)
    deployed = run/'deployed'
    spec = read(project/'project.json')
    target = spec['target']
    if not re.fullmatch('[a-zA-Z0-9_][a-zA-Z0-9_.-]*',target):
        raise ValueError('Invalid target')
    inference = bool(spec.get('training'))
    binary = deployed/target
    if args.mode in ('sim-build','sim-deploy'):
        receipt = {}
        if inference:
            model = read(project/'model.json')['weights']
            if digest(project/'weights.hpp') != model['header_sha256'] or (project/'model.sha256').read_text().strip() != model['sha256']:
                raise ValueError('Weights differ from exported model')
            receipt['policy_sha256'] = model['sha256']
        built = host(project, run, target)
        print(built)
        if args.mode == 'sim-build':
            return
        deployed.mkdir(exist_ok=True)
        temp = deployed/'s1_policy.tmp'
        shutil.copy2(built,temp)
        temp.replace(binary)
        save(deployed/'deployment.json',dict(binary_sha256=digest(binary),**receipt))
        print('SIM deployed',binary)
        return
    if not (deployed/'deployment.json').is_file():
        raise ValueError(f'Run s1 {args.run} deploy --sim first')
    receipt = read(deployed/'deployment.json')
    if digest(binary) != receipt['binary_sha256']:
        raise ValueError('Invalid SIM binary, deploy --sim again')
    if not inference:
        out = run/datetime.now().strftime('app-%Y%m%d-%H%M%S-%f')
        out.mkdir()
        with graph(out,args.live,'app') as stack:
            stack.enter_context(LB['child']([S1,'ros2','sim','router:=false']))
            call(binary,timeout=30)
            time.sleep(.5)
        save(out/'report.json',dict(success=True,binary=str(binary),**receipt))
        print('SIM OK',out/'report.json')
        return
    result = session(args,run,'sil',binary,receipt)
    print('SIM OK',run/result['session']/'report.json')


def execute(args):
    run = ART/'s1-training'/args.run
    if args.mode in ('train','run'):
        if run.exists():
            raise FileExistsError(f'Experiment already exists: {run}')
        options = ['--seed', str(args.seed), '--physics-generations', str(args.physics_generations)]
        entry = '/sdk/sim/learning/s1/train.py'
        if os.environ.get('S1_TRAIN_PROJECT') == args.run:
            entry = f'/workspace/artifacts/s1-projects/{args.run}/train.py'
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
    binary = run/'host/s1_policy'
    project = run/'project'
    if args.mode=='build':
        project,_ = stage(run)
        host(project,run)
        if (project/'control.hpp').exists():
            lwrcl_host(project,run)
        return
    if args.mode in ('sil','run'):
        (run/'sil.json').unlink(missing_ok=True)
        project, model_id = stage(run)
        score = train.evaluate(train.load(run),128,123)
        save(run/'evaluation.json',score)
        if score['successes'] != score['episodes'] or score['contacts']:
            raise RuntimeError('Held-out evaluation failed; inspect evaluation.json')
        binary = host(project,run)
        if (project/'control.hpp').exists():
            wrapper = lwrcl_host(project,run)
            # Separate recordings and routers; the device-compatible build is
            # verified independently, including actual odometry loss.
            live = args.live
            args.live = False
            try:
                preview = session(args,run,'sil',wrapper)
            finally:
                args.live = live
            if not preview['stale_odom_zero'] or not preview['reached']:
                raise RuntimeError('LWRCL SIL failed')
            save(run/'lwrcl.json',preview)
        proof = session(args,run,'sil',binary)
        if not proof['stale_odom_zero'] or not proof['reached']:
            raise RuntimeError('SIL checks failed')
        proof.update(inputs=sources(project), host_sha256=digest(binary))
        save(run/'sil.json',proof)
        if not args.serial:
            return
    proof = read(run/'sil.json')
    train.load(run)
    model_id = digest(run/'policy.npy')
    if (model_id != proof['policy_sha256'] or sources(project)!=proof['inputs']
            or digest(binary)!=proof['host_sha256'] or not proof['success']):
        raise RuntimeError('Policy or project changed. Repeat sil.')
    if args.mode in ('deploy','run'):
        image = Path(call(S1,'app-build',project,'s1_policy',stdout=sp.PIPE,text=True).stdout.strip())
        if model_id.encode() not in image.read_bytes():
            raise RuntimeError('Android build did not embed the SIL model ID')
        shutil.copy2(image,run/'s1_policy.arm')
        (run/'real.json').unlink(missing_ok=True)
        (run/'deployment.json').unlink(missing_ok=True)
        call(S1,'wifi-deploy',args.serial,run/'s1_policy.arm')
        save(run/'deployment.json',dict(serial=args.serial,policy_sha256=model_id,
             image_sha256=digest(run/'s1_policy.arm'),inputs=proof['inputs']))
        if args.mode=='deploy':
            return
    deployed = read(run/'deployment.json')
    slot = ART/'s1-pair'/args.serial/'deployed.sha256'
    if (deployed['serial']!=args.serial or deployed['policy_sha256']!=model_id
            or deployed['inputs']!=proof['inputs'] or deployed['image_sha256']!=slot.read_text().strip()):
        raise RuntimeError('Different deployment: run deploy first')
    mode = 'bench' if args.mode=='bench' else 'real'
    if mode=='bench':
        previous = read(run/'real.json')
        if previous['deployment'] != deployed or not previous['success']:
            raise RuntimeError('Run real with this policy before bench')
    (run/(mode+'.json')).unlink(missing_ok=True)
    result = session(args,run,mode,binary)
    result['deployment'] = deployed
    save(run/(mode+'.json'),result)


def main():
    parser = argparse.ArgumentParser(prog='sdk/s1 policy',description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    for mode in ['sim-build','sim-deploy','sim-run','train','build','sil','deploy','real','bench','run']:
        child = modes.add_parser(mode)
        child.add_argument('run',help='experiment name in dev-env/artifacts/s1-training')
        if mode in ('deploy','real','bench','run'):
            child.add_argument('serial',nargs='?',metavar='ID',
                               help='paired Wi-Fi ID (default: S1_ID or sole paired S1)')
            if mode=='run':
                child.add_argument('--wifi',action='store_true',
                                   help='deploy after SIL and verify onboard inference')
        else:
            child.set_defaults(serial=None)
        if mode in ('train','run'):
            child.add_argument('--seed',type=int,default=42)
            child.add_argument('--engine', choices=('planar','mujoco','isaac'), default='planar',
                               help='planar only, or planar warm-up followed by physics training')
            child.add_argument('--physics-generations',type=int,default=3,
                               help='physics refinement iterations for mujoco and isaac')
        if mode not in ('train','build','deploy','sim-build','sim-deploy'):
            child.add_argument('--live',action='store_true',help='show the shared Lichtblick live view')
            child.add_argument('--x',type=float,default=.2)
            child.add_argument('--y',type=float,default=0. if mode=='bench' else .1)
        if mode=='bench':
            child.add_argument('--raised',action='store_true',required=True,
                               help='confirm wheels lifted and clear for a short rotation test')
    args=parser.parse_args()
    if args.mode in ('train','run') and (args.seed < 0 or args.physics_generations < 1):
        parser.error('seed must be nonnegative and physics-generations must be positive')
    for token in [args.run,args.serial or 'none']:
        if not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',token):
            parser.error('invalid experiment name or S1 ID')
    if hasattr(args,'x') and not .05 < math.hypot(args.x,args.y) <= .30:
        parser.error('choose a relative goal between 5 cm (exclusive) and 30 cm')
    if args.mode in ('deploy','real','bench') or (args.mode=='run' and (args.wifi or args.serial)):
        env = os.environ.copy()
        if args.serial:
            env['S1_ID'] = args.serial
        args.serial = call(S1,'id',env=env,stdout=sp.PIPE,text=True).stdout.strip()
    base=ART/'s1-training'
    base.mkdir(parents=True,exist_ok=True)
    with (base/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.mode.startswith("sim-"):
            return project_sim(args)
        execute(args)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    try:
        main()
    except (OSError,ValueError,KeyError,RuntimeError,sp.SubprocessError) as exc:
        sys.exit(str(exc))

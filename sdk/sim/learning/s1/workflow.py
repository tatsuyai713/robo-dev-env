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
import goal_session

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
DEV = Path('/robo-dev-env/dev-env') if SDK == Path('/sdk') else SDK.parent / 'dev-env'
ART = DEV / 'artifacts'
WORK = Path('/robo-dev-env/workspace') if SDK == Path('/sdk') else SDK.parent/'workspace'
RESULTS = WORK/'s1/results'
S1 = SDK / 's1'
PY = [sys.executable, '-B']
LB = runpy.run_path(str(SDK / 'tools/s1-lichtblick'))
sys.path.insert(0, str(SDK/'tools'))
import robot_config  # noqa: E402  the defaults of s1 train and s1 config live there
import cli_guard  # noqa: E402  the one-line ending of a failed build
DEVICE_DEFAULT, DEVICES = robot_config.OPTIONS['s1']['train.device'][:2]


@contextmanager
def waiting(path, holder, shared=False):
    """Hold a lock file. When someone else holds it, say so and wait (no error)."""
    mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
    told = False
    while True:
        with path.open('a') as handle:
            try:
                fcntl.flock(handle, mode | fcntl.LOCK_NB)
            except BlockingIOError:
                if not told:
                    print(f'{holder} が実行中です。終わるまで待ちます（ロック {path}）。待たずにやめるには Ctrl+C を押します。',
                          file=sys.stderr, flush=True)
                    told = True
                fcntl.flock(handle, mode)
            try:
                same = os.fstat(handle.fileno()).st_ino == path.stat().st_ino
            except FileNotFoundError:
                same = False
            if not same:  # the previous holder removed the file while we waited: lock the new one
                continue
            if told:
                print('順番が来たので始めます。', file=sys.stderr, flush=True)
            try:
                yield
            finally:
                # An exclusive holder removes its own file while it still holds the lock.
                # The shared file is one fixed file that others lock without this check: keep it.
                if not shared:
                    path.unlink(missing_ok=True)
            return


def pass_criteria(text):
    """The pass section of training.json: {"min": {key: number}, "max": {key: number}}."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError(str(error))
    problem = check_criteria(value)
    if problem:
        raise argparse.ArgumentTypeError(problem)
    return value


def check_criteria(value):
    """None when value is a valid pass section, else what is wrong (in Japanese)."""
    if not isinstance(value, dict) or not value or set(value) - {'min', 'max'} or any(
            not isinstance(group, dict) or not group or any(
                not isinstance(key, str) or isinstance(bound, bool) or not isinstance(bound, (int, float))
                or not math.isfinite(bound) for key, bound in group.items()) for group in value.values()):
        return ('training.json の pass は {"min": {"成績の名前": 下限}, "max": {"成績の名前": 上限}} の形で書きます'
                '（例 {"min": {"success_rate": 0.9}}。成績の名前は evaluate() が返す dict のキー）')
    return None


def judge(evaluation, criteria):
    """Failed conditions of the pass criteria, as Japanese lines. Empty when the evaluation passes."""
    if not isinstance(evaluation, dict):
        return ['evaluate(model, run) が成績の dict を返していません（train.py の evaluate を書いてください）']
    failed = []
    for group, word, ok in (('min', '以上', lambda v, b: v >= b), ('max', '以下', lambda v, b: v <= b)):
        for key, bound in criteria.get(group, {}).items():
            value = evaluation.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                failed.append(f'{key}: evaluate() の結果に数値の {key} がありません（ある成績: '
                              + ('、'.join(evaluation) or 'なし') + '）')
            elif not ok(value, bound):
                failed.append(f'{key} = {value:g}（合格は {bound:g} {word}）')
    return failed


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
    try:
        call(SDK/'build', project, '--target', 'sil', '--', f'-DCMAKE_INSTALL_PREFIX={install}')
    except sp.CalledProcessError as error:
        if error.returncode in (130, -signal.SIGINT):
            raise KeyboardInterrupt from None
        raise SystemExit(cli_guard.build_failed(run.name, 'SIM 用', error.returncode)) from None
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
            raise RuntimeError('ROS 2 の中継（router）か記録（MCAP）が途中で終わりました。上のログで原因を確かめてから、もう一度実行してください')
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
            raise RuntimeError(f'{topic} が 1 件も記録されませんでした。上のログで SIM とアプリが動いていたかを確かめてから、もう一度実行してください')
    print('MCAP', next(bag.glob('*.mcap')))


def session(args, run, binary, receipt, *, temporary=False):
    out = run/datetime.now().strftime('sil-%Y%m%d-%H%M%S-%f')
    out.mkdir()
    report = out/'report.json'
    goal, remap = goal_session.sil_options(args, receipt, report)
    if temporary:
        # The app's ROS node name as on the robot and in the resident SIM: the app's name, '-' replaced by '_'.
        goal += ['--temporary', '--node', (getattr(args, 'name', None) or args.run).replace('-', '_')]
    print('Session',out,flush=True)
    with ExitStack() as outer:
        if temporary:
            # s1 sim APP of an inference app: as for the other io.yaml apps, the SIM, recorder and Lichtblick relay
            # write to out/sim.log (s1 sim --verbose keeps them on the terminal); the app's own log is still shown.
            from s1_session import quiet
            import s1_once
            s1_once.hold_once(outer)  # a note when the resident SIM runs too (both use /sim)
            quiet(outer, out)
        result = _sil_session(args, out, binary, goal, remap, receipt)
    result.update(receipt, session=out.name)
    save(report,result)
    return result


def _sil_session(args, out, binary, goal, remap, receipt):
    report = out/'report.json'
    with graph(out,args.live,'sil',remap,receipt.get('signal_topics', ())) as stack:
        stack.enter_context(LB['child']([S1,'ros2','sim','router:=false','external_sim_driver:=true']))
        env = os.environ.copy()
        if SDK != Path("/sdk"):
            site = ART/'s1-venv/lib'/f'python{sys.version_info.major}.{sys.version_info.minor}'/'site-packages'
            env['PYTHONPATH'] = str(site)+os.pathsep+env.get('PYTHONPATH','')
        call(*PY,HERE/'sil.py',binary,*goal,timeout=30,env=env)
        time.sleep(.35)
    result = read(report)
    if not result['success']:
        raise RuntimeError(f'SIM での動作確認（SIL）が不合格でした。結果は {report} にあります')
    return result


def sim_project(args):
    """The app folder of a SIM build: workspace/s1/app/NAME, or --project for a node registered as PROJECT-NODE."""
    apps = WORK/'s1/app'
    if not getattr(args, 'project', None):
        project = apps/args.run
        if not (project/'project.json').is_file():
            raise ValueError(f'{args.run} というアプリはありません（s1 project list）')
        if 'nodes' in read(project/'project.json'):
            raise ValueError(f'{args.run} はノードを持つプロジェクトです。s1 project {args.mode[4:]} {args.run} --sim を使ってください'
                             '（ノードごとに PROJECT-NODE の名前で SIM に登録します）')
        return project, args.run
    project = Path(args.project).resolve()
    if project.parent.parent != apps.resolve() or not (project/'project.json').is_file():
        raise ValueError(f'--project はプロジェクトのノードのフォルダー（{apps}/PROJECT/NODE）を指定してください')
    spec = read(project/'project.json')
    if f"{spec.get('project')}-{spec.get('node')}" != args.run or project.parent.name != spec.get('project'):
        raise ValueError(f'{project} はノード {args.run} のフォルダーではありません')
    return project, spec['project']


def project_sim(args):
    project, owner = sim_project(args)  # owner: the name to give s1 project deploy (the project of a node)
    run = ART/'s1-sim'/args.run
    run.mkdir(parents=True, exist_ok=True)
    deployed = run/'deployed'
    spec = read(project/'project.json')
    target = spec['target']
    if target in ('run', 'deployment.json') or not re.fullmatch('[a-zA-Z0-9_][a-zA-Z0-9_.-]*', target):
        raise ValueError('project.json の target が正しくありません。s1 project new NAME で作り直してください')
    if spec.get('middleware') != 'lwrcl':
        raise ValueError('以前の形式のアプリです。s1 project new NAME（推論アプリは --from 学習名 も付ける）で作り直してください')
    generated = spec.get('version') == 2
    info = None
    if generated:
        sys.path.insert(0, str(SDK/'policy'))
        import app_io
        info = app_io.generate_app(project, check=True)
        if info['model']:
            import s1_learning
            s1_learning.verify_app(project)
    inference = goal_session.contract(info['model']) if generated else bool(spec.get('training'))
    if args.mode == 'sim-deploy':
        sys.path.insert(0, str(SDK/'tools'))
        import s1_sim_units
        s1_sim_units.require_desktop()
    binary = deployed/target
    if args.mode in ('sim-build','sim-deploy','sim-test'):
        receipt = {}
        if generated:
            if inference:
                receipt.update(goal_session.receipt_v2(info, project))
        elif inference:
            model = read(project/'model.json')['weights']
            if digest(project/'weights.hpp') != model['header_sha256'] or (project/'model.sha256').read_text().strip() != model['sha256']:
                raise ValueError('weights.hpp が書き出したモデルと違います。s1 project new NAME --from 学習名 で作り直してください')
            receipt['policy_sha256'] = model['sha256']
            if target != 's1_policy':
                raise ValueError('project.json の target が s1_policy ではありません。s1 project new NAME --from 学習名 で作り直してください')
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
        launcher = (project if inference and not generated else project_io.TEMPLATE)/'run'
        shutil.copy2(launcher, deployed/'run')
        receipt['launcher_sha256'] = digest(deployed/'run')
        save(deployed/'deployment.json',dict(binary_sha256=digest(binary),**receipt))
        print('SIM deployed',binary)
        if args.mode == 'sim-deploy':
            return s1_sim_units.operation('deploy', args.run, binary=binary)
    if not (deployed/'deployment.json').is_file():
        raise ValueError(f'SIM にまだ配布されていません。先に s1 project deploy {owner} --sim を実行してください')
    receipt = read(deployed/'deployment.json')
    if digest(binary) != receipt['binary_sha256']:
        raise ValueError(f'SIM に配布したプログラムが変わっています。s1 project deploy {owner} --sim で配布し直してください')
    launcher = deployed/'run'
    if digest(launcher) != receipt.get('launcher_sha256'):
        raise ValueError(f'SIM に配布した起動スクリプトが変わっています。s1 project deploy {owner} --sim で配布し直してください')
    if not inference:
        out = run/datetime.now().strftime('app-%Y%m%d-%H%M%S-%f')
        out.mkdir()
        with graph(out,args.live,'app') as stack:
            stack.enter_context(LB['child']([S1,'ros2','sim','router:=false']))
            if generated:
                # A generated app runs until it is stopped, so this test stops it.
                app = sp.Popen([launcher,target])
                try:
                    app.wait(timeout=getattr(args,'seconds',None) or 10)
                    if app.returncode:
                        raise sp.CalledProcessError(app.returncode,target)
                except sp.TimeoutExpired:
                    pass
                finally:
                    app.terminate()
                    app.wait()
            else:
                call(launcher,target,timeout=30,env=dict(os.environ,S1_ONESHOT='1'))
            time.sleep(.5)
        save(out/'report.json',dict(success=True,binary=str(binary),**receipt))
        print('SIM OK',out/'report.json')
        return
    result = session(args,run,launcher,receipt)
    print('SIM OK',run/result['session']/'report.json')


def execute(args):
    run = RESULTS/'training'/args.run
    if args.mode in ('train','run'):
        if run.exists():
            raise FileExistsError(f'学習結果 {run} がすでにあります。学習し直すなら s1 project delete {args.run} --results で'
                                  '学習結果だけを消してから（確認があります）もう一度実行するか、別の名前で学習してください')
        options = ['--seed', str(args.seed), '--physics-generations', str(args.physics_generations)]
        entry = '/sdk/sim/learning/s1/train.py'
        source = WORK/'s1/training'/args.run
        generated = (os.environ.get('S1_TRAIN_PROJECT') == args.run and (source/'project.json').is_file()
                     and read(source/'project.json').get('version') == 2)
        if generated:
            # The project's own model.py and train.py, driven by the training runtime.
            import s1_learning
            runtime = ['/sdk/sim/learning/s1/s1_learning.py', f'/robo-dev-env/workspace/s1/training/{args.run}']
            if args.iterations is not None:
                options += ['--iterations', str(args.iterations)]
            options += ['--parallel', str(args.parallel), '--device', args.device]
            try:
                if args.engine == 'isaac':
                    call(DEV/'scripts/isaac', 'train-s1', args.run, *options)
                elif args.engine in ('mujoco', 'planar'):  # planar: the same image (PyTorch, CUDA when built so)
                    call(DEV/'scripts/workspace', 'run', '--rm', '--no-deps', '-T',
                         '--pull', 'never', '--entrypoint', '/opt/sim/bin/python', 's1-sim',
                         '-B', *runtime, '--engine', args.engine,
                         '--output', f'/robo-dev-env/workspace/s1/results/training/{args.run}', *options, stdin=sp.DEVNULL)
                else:
                    call(*PY, HERE/'s1_learning.py', source, '--output', run, *options)
                if s1_learning.load(run)['engine'] != args.engine:
                    raise RuntimeError('学習結果のシミュレーター（engine）が指定と違います。別の名前でもう一度学習してください')
            except (Exception, KeyboardInterrupt) as error:
                # SIGKILL bypasses the trainer's exception handler. The experiment
                # was absent under the name lock before launch. Keep partial data
                # for inspection without making it look like a finished model.
                if run.is_dir() and not run.is_symlink():
                    if any(run.iterdir()):
                        kept = run.with_name(f'{run.name}.interrupted-{datetime.now():%Y%m%d-%H%M%S-%f}')
                        run.rename(kept)
                        print(f'学習途中の出力を {kept} に移しました。同じ名前でもう一度学習できます。', file=sys.stderr)
                    else:
                        run.rmdir()  # e.g. an empty Isaac mount
                if isinstance(error, sp.CalledProcessError):
                    sys.exit(error.returncode)
                raise
            # Fail here, not at app creation, when the model cannot become C code.
            try:
                error = s1_learning.convert(run)[2]
            except ValueError as problem:
                shutil.rmtree(run)  # not usable for an app. Free the name for the next attempt
                sys.exit(f'{problem}\nmodel.py を直してから、もう一度 s1 train {args.run} を実行してください。')
            print(f'model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 {error:.2g}）')
            if args.pass_criteria:
                failed = judge(s1_learning.load(run).get('evaluation'), args.pass_criteria)
                if failed:
                    # Keep the result for inspection, under a name s1 project new --from does not accept.
                    kept = run.with_name(f'{run.name}.failed-{datetime.now():%Y%m%d-%H%M%S}')
                    run.rename(kept)
                    sys.exit('評価が training.json の pass（合格基準）を満たしませんでした。\n'
                             + ''.join(f'  {line}\n' for line in failed)
                             + f'学習結果は {kept} に移しました（中身を確認できます）。'
                             f'train.py や training.json を直して、もう一度 s1 train {args.run} を実行してください。')
                print('評価は training.json の pass（合格基準）を満たしています。')
            if args.mode != 'train':
                raise ValueError(f'学習が終わりました。アプリにするには s1 project new APP --from {args.run} を実行してください（APP は新しい名前）')
            print(f'学習結果: {run}\n次の手順: s1 project new APP --from {args.run}  （APP は新しい名前）')
            return
        if os.environ.get('S1_TRAIN_PROJECT') == args.run:
            base = 'training' if (WORK/'s1/training'/args.run).is_dir() else 'app'
            entry = f'/robo-dev-env/workspace/s1/{base}/{args.run}/train.py'
        if args.engine == 'isaac':
            call(DEV/'scripts/isaac', 'train-s1', args.run, *options)
        elif args.engine == 'mujoco':
            call(DEV/'scripts/workspace', 'run', '--rm', '--no-deps', '-T',
                 '--pull', 'never', '--entrypoint', '/opt/sim/bin/python', 's1-sim',
                 '-B', entry, 'train', '--engine', 'mujoco',
                 '--output', f'/robo-dev-env/workspace/s1/results/training/{args.run}', *options, stdin=sp.DEVNULL)
        else:
            call(*PY,HERE/'train.py','train','--output',run,*options)
        train.load(run)
        if read(run/'manifest.json')['engine'] != args.engine:
            raise RuntimeError('学習結果のシミュレーター（engine）が指定と違います。別の名前でもう一度学習してください')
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
        raise RuntimeError(f'学習に使わなかった条件での評価が不合格でした。{run}/evaluation.json で結果を確かめてください')
    binary = build_sil(project, run, 's1_policy')
    wrapper = shutil.copy2(project/'run', binary.parent/'run')
    options = project_io.session_options(project/'io.yaml')
    options['policy_sha256'] = digest(run/'policy.npy')
    proof = session(args,run,wrapper,options)
    if not proof['stale_odom_zero'] or not proof['reached']:
        raise RuntimeError('SIM での動作確認（目標への到達と、位置が届かないときの停止）が不合格でした。sil.json と上のログを確かめてください')
    proof.update(inputs=sources(project), host_sha256=digest(binary))
    save(run/'sil.json',proof)


def main():
    parser = argparse.ArgumentParser(prog='s1 policy',description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    for mode in ['sim-build','sim-deploy','sim-run','sim-test','train','build','sil','run']:
        child = modes.add_parser(mode)
        child.add_argument('run',help='experiment name in workspace/s1/results/training')
        if mode.startswith('sim-'):
            child.add_argument('--project', type=Path, help='the folder of a node registered as RUN (PROJECT-NODE)')
        if mode in ('train','run'):
            child.add_argument('--seed',type=int,default=42)
            child.add_argument('--engine', choices=('planar','mujoco','isaac'), default='planar',
                               help='planar only, or planar warm-up followed by physics training')
            child.add_argument('--iterations', type=int)
            child.add_argument('--physics-generations',type=int,default=3,
                               help='physics refinement iterations for mujoco and isaac')
            child.add_argument('--parallel', type=int, default=16,
                               help='chassis advanced together in projects with their own train.py')
            child.add_argument('--device', choices=DEVICES, default=DEVICE_DEFAULT,
                               help='where Isaac runs its physics, in projects with their own train.py')
            child.add_argument('--pass', dest='pass_criteria', type=pass_criteria, default=None,
                               help='JSON {"min": {KEY: VALUE}, "max": {KEY: VALUE}} the evaluation must meet')
        if mode not in ('train','build','sim-build','sim-deploy'):
            child.add_argument('--live',action='store_true',help='show the shared Lichtblick live view')
            child.add_argument('--x',type=float,default=.2)
            child.add_argument('--y',type=float,default=.1)
    args=parser.parse_args()
    if args.mode in ('train','run') and (args.seed < 0 or args.physics_generations < 1):
        parser.error('--seed は 0 以上、--physics-generations は 1 以上で指定してください')
    if args.run == 'all' or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}',args.run):
        parser.error('学習名は英数字で始まる 80 文字以内の英数字、_、.、- で指定してください（all は使えません）')
    if hasattr(args,'x') and not .05 < math.hypot(args.x,args.y) <= .30:
        parser.error('目標点は、今の位置から 5 cm より遠く 30 cm 以内（--x と --y、単位 m）で指定してください')
    if args.mode.startswith('sim-'):
        # One build or test per app at a time. Different apps, and trainings, run side by side.
        folder = ART/'s1-sim'
        folder.mkdir(parents=True, exist_ok=True)
        with waiting(folder/f'.{args.run}.lock', f's1 project build/deploy/run --sim {args.run}'), \
                waiting(ART/'.s1-sim.lock', 's1 sim reset', shared=True):
            return project_sim(args)
    base=RESULTS/'training'
    base.mkdir(parents=True,exist_ok=True)
    # One command per experiment name at a time: the second waits instead of failing.
    with waiting(base/f'.{args.run}.lock', f'同じ名前 {args.run} の s1 train または s1 policy'):
        execute(args)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    try:
        main()
    except KeyboardInterrupt:
        print('\n中断しました', file=sys.stderr)
        sys.exit(130)
    except sp.CalledProcessError as exc:
        # A child that failed has printed its own error. One Japanese line instead of Python's repr of the command.
        name = Path(str(exc.cmd[0] if isinstance(exc.cmd, (list, tuple)) else exc.cmd).split()[0]).name
        sys.exit(f'途中のコマンド（{name}）が失敗しました（終了コード {exc.returncode}）。原因は上の出力にあります')
    except (OSError,ValueError,KeyError,RuntimeError,sp.SubprocessError) as exc:
        sys.exit(str(exc))

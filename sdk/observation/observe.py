"""Local CLI for the workspace's two ROS 2 graphs and MCAP Navigator."""
import argparse
from contextlib import contextmanager, ExitStack
from datetime import datetime
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import runpy
import signal
import subprocess as sp
import sys
import time
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlencode
import webbrowser

SDK = Path(__file__).resolve().parents[1]


def _desktop():
    """True in the KDE desktop container, also when called as /robo-dev-env/sdk/observe (the same folder as /sdk)."""
    try:
        return SDK == Path('/sdk') or (Path('/.dockerenv').exists() and Path('/sdk').samefile(SDK))
    except OSError:
        return False


KDE = _desktop()
DEV = Path('/robo-dev-env/dev-env') if KDE else SDK.parent / 'dev-env'
WS = DEV / 'scripts/workspace'
ART = DEV / 'artifacts'
WORK = Path('/robo-dev-env/workspace') if KDE else SDK.parent / 'workspace'
SAMPLES = SDK.parent / 'samples'
DUCK = """/diagnostics /tf /tf_static /microduck/imu /microduck/clock /microduck/joint_states
/microduck/base_pose /microduck/model /microduck/policy_step /microduck/lwrcl_status
/microduck/robot_state /microduck/ground_truth /microduck/sdk/state
/microduck/sdk/policy /microduck/sdk/cmd_vel /microduck/control/sample
/microduck/control/goal /microduck/control/health /microduck/control/trace
/microduck/joint_targets /microduck/odom /microduck/cmd_vel_applied /microduck/status /microduck/battery
/microduck/cmd_vel /microduck/cmd_head /microduck/cmd_mouth /microduck/cmd_skill /microduck/cmd_enable""".split()
BAG = ['ros2','bag','record','-s','mcap','--storage-config-file','/robo-dev-env/dev-env/config/mcap.yaml',
       '--disable-keyboard-controls']


def output(*cmd):
    return sp.check_output(cmd, text=True).strip()


def service(name):
    ids = output('docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=robot-dev-env',
                 '--filter', f'label=com.docker.compose.service={name}').splitlines()
    if len(ids) != 1:
        if name == 's1-foxglove':
            raise ValueError('S1 のブリッジを 1 つ起動してください。例 ./dev-env/scripts/run-dev s1-sim または policy sil 実行時に --live')
        raise ValueError(f'{name} が見つかりません。先に ./dev-env/scripts/run-dev gui を実行してください。')
    return ids[0]


def domain(robot):
    cid = service('s1-foxglove' if robot == 's1' else 'router')
    env = json.loads(output('docker','inspect','-f','{{json .Config.Env}}',cid))
    return next((item.split('=',1)[1] for item in env if item.startswith('ROS_DOMAIN_ID=')), '0')


def endpoint(port):
    gateway = service('gateway')
    if KDE:
        return f'gateway:{port}'
    return output('docker', 'port', gateway, f'{port}/tcp').splitlines()[0]


def live_url(host, robot, robotd=False, path=None):
    if robotd and robot != 'microduck':
        raise ValueError('--robotd は Microduck 専用です。')
    params = {'robot': robot, 'openIn': 'web', 'ds': 'foxglove-websocket',
              'ds.url': 'wss://' + host + (path or ('/s1-live' if robot == 's1' else '/live'))}
    if robotd:
        params['source'] = 'robotd'
    return f'https://{host}/?' + urlencode(params)


def show(url, open_window):
    print(url, flush=True)
    if open_window:
        if KDE and url.startswith('https://gateway:8080/?robot=s1&'):
            sp.run([SDK/'s1','lichtblick','view'],check=True)
        elif KDE:
            sp.run(['/usr/local/bin/robot-desktop-launch','chrome','--app='+url],check=True)
        elif not webbrowser.open_new_tab(url):
            raise RuntimeError('上の URL をブラウザで開いてください。')


def bag(path):
    """Resolve a recording once for both read-only container access and Navigator."""
    p = Path(path).expanduser().resolve(strict=True)
    if p.is_dir():
        files = sorted(p.glob('*.mcap'))
        if len(files) != 1:
            raise ValueError(f'{p} に MCAP が {len(files)} 件あります。1 ファイルを指定してください。')
        p = files[0].resolve(strict=True)
    if not p.is_file() or p.suffix != '.mcap':
        raise ValueError(f'MCAP ファイルを指定してください。{p}')
    for root, target, nav in [(WORK, '/robo-dev-env/workspace', 'workspace'), (SAMPLES, '/samples', 'samples')]:
        if p.is_relative_to(root.resolve()):
            suffix = p.relative_to(root.resolve())
            return (str(Path(target)/suffix), str(Path(nav)/suffix))
    raise ValueError('ファイルは workspace または samples 配下に置いてください。')


def replay_url(host, nav):
    base = f'https://{host}/'
    return base + '?' + urlencode({'ds':'remote-file','ds.url':base+'api/file/'+quote(nav)})


def has_recording(path):
    """Check the rosbag2 summary, ignoring per-topic and per-file counts."""
    metadata = path / 'metadata.yaml'
    if not metadata.is_file():
        return False
    # rosbag2 Jazzy emits the total at depth one, under rosbag2_bagfile_information.
    total = re.search(r'^  message_count:[ \t]+([0-9]+)[ \t]*$', metadata.read_text(), re.M)
    if total is None or int(total[1]) == 0:
        return False
    return any(f.is_file() and f.stat().st_size > 0 for f in path.glob('*.mcap'))


def inside(path):
    return '/robo-dev-env/workspace/'+str(Path(path).relative_to(WORK))


def counts(path):
    """Messages per topic from the rosbag2 summary. Empty when nothing was saved."""
    import yaml
    if not has_recording(path):
        return {}
    info = yaml.safe_load((path/'metadata.yaml').read_text())['rosbag2_bagfile_information']
    return {t['topic_metadata']['name']:t['message_count'] for t in info['topics_with_message_count']}


@contextmanager
def recorder(path, command, *, name, env=()):
    """Own one recorder container, leaving the graph intact. Yield a check that raises when it stopped."""
    if path.exists():
        raise FileExistsError(path)
    cid = output(WS,'run','--no-deps','-T','--pull','never','-d','--name',name,
                 *(v for item in env for v in ('-e',item)),*command).splitlines()[-1]
    if not re.fullmatch('[0-9a-f]{12,64}',cid):
        raise RuntimeError(f'記録コンテナの ID を取得できません。{name}')

    def check():
        if output('docker','inspect','-f','{{.State.Running}}',cid) != 'true':
            raise RuntimeError('記録が予期せず終了しました。')
    try:
        deadline = time.monotonic()+30
        while not list(path.glob('*.mcap')):
            check()
            if time.monotonic() >= deadline:
                raise RuntimeError('録画を開始できませんでした。')
            time.sleep(.25)
        print('MCAP',path,flush=True)
        yield check
    finally:
        sp.run(['docker','stop','--signal=SIGINT','--timeout=20',cid],check=True,stdout=sp.DEVNULL)
        status = output('docker','inspect','-f','{{.State.ExitCode}}',cid)
        if status != '0' or not (path/'metadata.yaml').is_file():
            sp.run(['docker','logs','--tail','12',cid])
        sp.run(['docker','rm',cid],check=True,stdout=sp.DEVNULL)
    if status != '0':
        raise RuntimeError('記録に失敗しました。')


def recording_path(robot):
    folder = WORK/robot/'results/recordings'
    folder.mkdir(parents=True, exist_ok=True)
    return folder/datetime.now().strftime(robot+'-observe-%Y%m%d-%H%M%S-%f')


def follow(seconds, check, running=lambda: True):
    """Wait for Ctrl+C, the time limit or the end of the observed session."""
    start = time.monotonic()
    try:
        while seconds is None or time.monotonic()-start < seconds:
            check()
            if not running():
                print('SIM が終了しました。',flush=True)
                break
            time.sleep(.5)
    except KeyboardInterrupt:
        pass


def saved(path):
    print('保存完了',path)
    # Runnable from any directory (in KDE the repository is /robo-dev-env).
    print('再生の URL を表示する:', Path('/robo-dev-env/sdk/observe') if KDE else SDK/'observe', 'replay', path)


def s1_sim_container():
    """Router and bridge of a foreground S1 SIM. A physical S1 view has S1_NAMESPACE."""
    ids = output('docker','ps','-q','--filter','label=com.docker.compose.project=robot-dev-env',
                 '--filter','label=com.docker.compose.service=s1-foxglove').splitlines()
    return next((cid for cid in ids if 'S1_NAMESPACE=/s1_' not in
                 output('docker','inspect','-f','{{json .Config.Env}}',cid)),None)


def held(path):
    # flock is shared by the host and every container, unlike process IDs.
    if not path.exists():
        return False
    with path.open() as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def sim_session(robot):
    """The running SIM, or None. 'shared' SIMs use the desktop graph, 'isolated' their own router."""
    if robot == 's1':
        if s1_sim_container():
            return 'isolated'
        return 'shared' if held(ART/'s1-sim-services/driver.lock') else None
    for name in ('robot-dev-duck-managed','robot-dev-robotd-session'):
        cid = output('docker','ps','-q','--filter',f'name=^/{name}$')
        # The same container name serves a physical robotd forwarded over SSH.
        if cid and '--hardware' not in json.loads(output('docker','inspect','-f','{{json .Config.Cmd}}',cid)):
            return 'shared'
    return 'shared' if held(ART/'.microduck.lock') else None


def other_sim_warning(robot):
    """A Japanese warning when the other robot's SIM runs, else None. Both SIMs publish under /sim.

    Only a warning: detection can miss a SIM (for example processes in another container), and it never
    stops anything. Any error while looking is treated as "not running"."""
    other = 'microduck' if robot == 's1' else 's1'
    try:
        running = sim_session(other) is not None or (other == 's1' and held(ART/'.s1-sim.lock'))
    except Exception:
        return None
    if not running:
        return None
    mine, theirs = ('S1', 'Microduck') if robot == 's1' else ('Microduck', 'S1')
    stop = ('duck sim を Ctrl+C で止め、常駐 SIM は duck project stop NAME --sim で止めます' if other == 'microduck'
            else 's1 sim を Ctrl+C で止め、常駐 SIM は s1 project stop NAME --sim で止めます')
    return (f'警告: {theirs} の SIM が動いています。S1 と Microduck の SIM はどちらも /sim の名前空間を使うので、'
            f'同時に動かすと {mine} の記録や Lichtblick に {theirs} のトピック（例 /sim/diagnostics の中身）が混ざります。'
            f'先に {theirs} の SIM を終えてから実行してください（{stop}）。このまま続けます。')


def sim_recorder(robot, path, graph):
    if robot == 'microduck':
        # Every topic under /sim (as duck sim: robotd_session.recording_regex), so the topics an app creates itself
        # (/sim/local/... and others) are recorded too. The S1 SIM's camera images stay out.
        return recorder(path,['dev',*BAG,'--output',inside(path),'--topics','/sim/clock',*DUCK,*('/sim'+t for t in DUCK),
                              '--regex','^/sim/(?!camera/)'],
                        name=path.name,env=['ROS_DOMAIN_ID='+domain(robot)])
    lb = runpy.run_path(str(SDK/'tools/s1-lichtblick'))
    # s1 record --sim also keeps the 640x360 YUY2 image (about 14 MB/s; s1 sim records it only for apps that use it)
    # and the inter-node topics /sim/local/... (--regex below).
    listed = lb['TOPICS'] + ['/camera/image_yuy2']
    topics = list(dict.fromkeys(listed + ['/sim/clock', '/sim/sim/state', '/sim/sim/ack', '/sim/sim/ball'] + list(map(lb['sim_topic'], listed))))
    if graph == 'isolated':
        return recorder(path,['s1-sim','record',path.name,*topics],name=path.name,env=['ROS_DOMAIN_ID='+domain(robot)])
    # Subscribe to the controller's goal input before a one-shot publisher appears.
    # The development image has no S1 message types. Use the same overlay as the bridge.
    if not (ART/'s1-lichtblick/messages/share/fixedsized_msgs').is_dir():  # also an overlay from before image_yuy2
        sp.run([WS,'run','--rm','--no-deps','--pull','never','-T','s1-sim','prepare'],check=True)
    return recorder(path,['dev','bash','-ec',
        's1=/robo-dev-env/dev-env/artifacts/s1-lichtblick/messages; export AMENT_PREFIX_PATH="$s1:$AMENT_PREFIX_PATH" '
        'LD_LIBRARY_PATH="$s1/lib:${LD_LIBRARY_PATH:-}"; exec "$@"','record',
        *BAG,'--include-unpublished-topics','--output',inside(path),'--topics',*topics,'--regex','^/sim/local/'],name=path.name,env=['ROS_DOMAIN_ID=0'])


def record(robot, seconds):
    path = recording_path(robot)
    domain_id = domain(robot)
    with sim_recorder(robot,path,'isolated') as check:
        print('Ctrl+C で保存します。',flush=True)
        follow(seconds,check)
    if not has_recording(path):
        raise RuntimeError(f'受信データがありません。{robot} の実行状態と ROS_DOMAIN_ID={domain_id} を確認してください。')
    saved(path)


def sim_view(robot, graph):
    desktop = output(WS,'ps','-q','desktop')
    sp.run([WS,'up','-d','--no-recreate','--no-build','--pull','never','--wait','gateway','lichtblick',
            *(['foxglove'] if graph == 'shared' else []),*(['browser'] if desktop else [])],check=True)
    if robot == 's1' and graph == 'isolated':
        sp.run([SDK/'s1','lichtblick','view'],check=True)
        return
    view = dict(robotd=robot == 'microduck',path='/live')
    print(live_url(endpoint(8080),robot,**view),flush=True)
    if desktop:
        # One window for the desktop graph: an open one is reused (it reconnects by itself), see tools/lichtblick-window.
        sp.run([WS,'exec','-T','-d','browser','python3','/sdk/tools/lichtblick-window','/live',
                live_url('gateway:8080',robot,**view)],check=True)


def attach_sim(robot, path, show, stack):
    graph = sim_session(robot)
    if not graph:
        cli = 's1' if robot == 's1' else 'duck'
        raise RuntimeError(f'実行中の SIM がありません。{cli} project deploy NAME --sim または {cli} sim NAME で起動してください。')
    check = stack.enter_context(sim_recorder(robot,path,graph)) if path else lambda: None
    if show and robot == 's1' and graph == 'shared':
        s1_shared_view(stack)
    elif show:
        sim_view(robot,graph)
    return check, lambda: sim_session(robot) is not None


def s1_shared_view(stack):
    """s1 live --sim for the managed S1 SIM (s1 project start NAME --sim), which runs on the desktop graph.

    The desktop's Foxglove bridge (/live) has no S1 message types, so it cannot advertise the camera
    (/sim/camera/image_color is foxglove_msgs/CompressedVideo) and the Image panel stayed black. Run the
    S1 bridge (s1-foxglove, with the S1 message overlay) on the desktop graph for this view instead, and show it
    in the S1 window (/s1-live) like s1 sim --live."""
    lb = runpy.run_path(str(SDK/'tools/s1-lichtblick'))
    stack.enter_context(lb['session_lock']())
    log = ART/'s1-lichtblick/shared-view.log'  # the bridge's own output, as s1 sim keeps it in sim.log
    log.write_text('')
    print(f'S1 の中継（s1-foxglove）の出力は {log} に保存します。',flush=True)
    for key, value in (('S1_NAMESPACE', '/sim'), ('S1_SESSION_LOG', str(log)),
                       ('ZENOH_CONFIG_OVERRIDE', 'mode="client";connect/endpoints=["tcp/router:7447"];connect/timeout_ms=5000')):
        if key in os.environ:
            stack.callback(os.environ.__setitem__, key, os.environ[key])
        else:
            stack.callback(os.environ.pop, key, None)
        os.environ[key] = value
    lb['build']()
    desktop = output(WS,'ps','-q','desktop')
    sp.run([WS,'up','-d','--no-recreate','--no-build','--pull','never','--wait','gateway','lichtblick',
            *(['browser'] if desktop else [])],check=True)
    stack.enter_context(lb['bridge'](lb['free_port'](), False))
    if desktop:
        sp.run([SDK/'s1','lichtblick','view'],check=True)


def attach_s1(uid, path, show, stack):
    lb = runpy.run_path(str(SDK/'tools/s1-lichtblick'))
    from robot.s1.wifi import units
    peers = units.robot_endpoints(uid)
    if not units.reachable_endpoints(peers,2):
        raise RuntimeError(f'S1 {uid} に接続できません（{", ".join(peers)}）。電源と Wi-Fi、s1 info を確認してください。')
    lb['direct'](uid)
    if show:
        workers = stack.enter_context(lb['live_session'](lb['free_port'](),path,namespace=lb['namespace'](uid)))
    else:
        lb['build']()
        workers = [stack.enter_context(lb['recorder'](path,namespace=lb['namespace'](uid)))]

    def check():
        if any(w.poll() is not None for w in workers):
            raise RuntimeError('記録または配信が停止しました。')
    deadline = time.monotonic()+30
    while path and not list(path.glob('*.mcap')):
        check()
        if time.monotonic() > deadline:
            raise RuntimeError('録画を開始できませんでした。')
        time.sleep(.1)
    return check, lambda: True


def attach_duck(target, path, show, stack):
    import duck_peers
    peers = duck_peers.running_endpoints(target)
    checks = []
    if path:
        checks.append(stack.enter_context(duck_peers.recorder(path,peers,path.name)))
    if show:
        checks.append(stack.enter_context(duck_peers.live(peers)))
    return (lambda: [check() for check in checks]), lambda: True


def own_topic(robot, topic, sim):
    # The always-on LWRCL observer publishes its own status without any robot.
    if sim:
        return topic.startswith('/sim/') and topic != '/sim/microduck/lwrcl_status'
    return topic.startswith('/s1_' if robot == 's1' else '/duck_')


def attach(robot, argv, resolve):
    """s1|duck live|record. Observe a running SIM or robot without changing its apps."""
    action = argv[0]
    p = argparse.ArgumentParser(prog=f'{"s1" if robot == "s1" else "duck"} {action}',description={
        'live':'稼働中の SIM または実機を Lichtblick で表示します。Ctrl+C で終了します。アプリは変更しません。',
        'record':'稼働中の SIM または実機を MCAP に保存します。Ctrl+C で確定します。アプリは変更しません。'}[action])
    p.add_argument('target',nargs='?',metavar='ID' if robot == 's1' else 'USER@HOST',help='省略すると選択中の実機')
    p.add_argument('--sim',action='store_true',help='稼働中の SIM を対象にする')
    if action == 'record':
        p.add_argument('--seconds',type=int,help='記録秒数。省略すると Ctrl+C まで')
        p.add_argument('--live',action='store_true',help='Lichtblick も開く')
    args = p.parse_args(argv[1:])
    if args.sim and args.target:
        p.error('--sim では実機を指定できません。')
    seconds = getattr(args,'seconds',None)
    if seconds is not None and seconds <= 0:
        p.error('--seconds は正の整数です。')
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    path = recording_path(robot) if action == 'record' else None
    show = action == 'live' or args.live
    try:
        with ExitStack() as stack:
            if args.sim:
                warning = other_sim_warning(robot)
                if warning:
                    print(warning, file=sys.stderr, flush=True)
                check, running = attach_sim(robot,path,show,stack)
            else:
                check, running = (attach_s1 if robot == 's1' else attach_duck)(resolve(args.target),path,show,stack)
            print('Ctrl+C で保存します。' if path else 'Ctrl+C で表示を終了します。',flush=True)
            follow(seconds,check,running)
        if path:
            found = {t:n for t,n in counts(path).items() if n and own_topic(robot,t,args.sim)}
            if not found:
                raise RuntimeError(f'受信データがありません。アプリの実行状態と接続を確認してください。{path}')
            print(f'{len(found)} トピック {sum(found.values())} 件')
            saved(path)
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (OSError,RuntimeError,ValueError,sp.SubprocessError) as exc:
        if path and has_recording(path):
            print('途中までの記録',path,file=sys.stderr)
        p.exit(1,f'{exc}\n')


def s1_target(uid):
    try:
        return output(sys.executable,'-B',SDK/'robot/s1/wifi/units.py','resolve',*([uid] if uid else []))
    except sp.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None  # Its message is already on the terminal.


def compare(args):
    paths = [bag(p)[0] for p in (args.first,args.second)]
    sp.run([WS,'run','--rm','--no-deps','--pull','never','-T','dev',
            '/usr/bin/python3','-B','/sdk/observation/metrics.py',*paths,
            *(['--json'] if args.json else [])],check=True)


def ssh_command(args, socket=None):
    if KDE:
        raise ValueError('SSH 鍵を持つホスト PC の端末で実行してください。')
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*',args.target):
        raise ValueError('user@robot-host を指定してください。')
    cmd = ['ssh','-NT','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=15',
           '-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-p',str(args.port)]
    if os.getenv('MICRODUCK_KEY'):
        cmd += ['-o','IdentitiesOnly=yes','-i',os.environ['MICRODUCK_KEY']]
    if os.getenv('MICRODUCK_KNOWN_HOSTS'):
        cmd += ['-o','UserKnownHostsFile='+os.environ['MICRODUCK_KNOWN_HOSTS']]
    if socket:
        cmd += ['-L',f'{socket}:/run/robotd.sock']
    if not socket or args.zenoh:
        cid = service('router')
        networks = json.loads(output('docker','inspect','-f','{{json .NetworkSettings.Networks}}',cid))
        addr = ipaddress.IPv4Address(networks.get('robot-dev-env_default',{}).get('IPAddress',''))
        cmd += ['-R',f'127.0.0.1:7447:{addr}:7447']
    return [*cmd,args.target]


def tunnel(args):
    cmd = ssh_command(args)
    print('実機の接続先は --router tcp/127.0.0.1:7447 。終了は Ctrl+C。',flush=True)
    os.execvp('ssh',cmd)


def robotd(args):
    """Use the existing read-only subscriber. A fresh private directory avoids stale sockets."""
    service('router')
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    with TemporaryDirectory(prefix='microduck-') as tmp:
        sock = Path(tmp)/'robotd.sock'
        ssh = sp.Popen(ssh_command(args,sock), start_new_session=True)
        try:
            deadline = time.monotonic()+15
            while not sock.is_socket():
                if ssh.poll() is not None or time.monotonic()>deadline:
                    raise RuntimeError('SSH の転送に失敗しました。鍵、known_hosts、接続先とソケット転送の対応を確認してください。')
                time.sleep(.1)
            print('接続後、Connected to と表示されてから別の端末でアプリを開始してください。',flush=True)
            cmd = [DEV/'scripts/run-dev','robotd-live',sock]
            if args.steps:
                cmd += ['--steps',str(args.steps)]
            sp.run(cmd,check=True)
        finally:
            if ssh.poll() is None:
                ssh.terminate()
                try:
                    ssh.wait(timeout=5)
                except sp.TimeoutExpired:
                    ssh.kill()
                    ssh.wait()


def session(args):
    """Own a loopback router and read-only bridge before a standalone SDK launch."""
    if KDE:
        raise ValueError('S1 のユーザーアプリはホスト PC の端末で起動してください。')
    service('gateway')
    service('lichtblick')
    lb = runpy.run_path(str(SDK/'tools/s1-lichtblick'))
    path = WORK/'s1/results/recordings'/datetime.now().strftime('s1-session-%Y%m%d-%H%M%S-%f')
    path.parent.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get('S1_ROS_PORT','7448' if args.sim else '7458'))
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    with lb['live_session'](port,path,show=False) as workers:
        show(live_url(endpoint(8080),'s1'),args.open)
        deadline = time.monotonic()+20
        while not list(path.glob('*.mcap')):
            if time.monotonic() > deadline or any(w.poll() is not None for w in workers):
                raise RuntimeError('MCAP の開始に失敗したためアプリを起動しません。')
            time.sleep(.1)
        with lb['child'](args.command_line) as app:
            while app.poll() is None:
                if any(w.poll() is not None for w in workers):
                    raise RuntimeError('記録または配信が停止しました。')
                time.sleep(.25)
            if app.returncode:
                raise RuntimeError(f'アプリ終了コード {app.returncode}')
    if not has_recording(path):
        raise RuntimeError('MCAP にデータがありません。アプリの ROS_DOMAIN_ID と使用トピックを確認してください。')
    # Runnable from any directory (in KDE the repository is /robo-dev-env).
    print('再生の URL を表示する:', Path('/robo-dev-env/sdk/observe') if KDE else SDK/'observe', 'replay', path)


def main():
    if sys.argv[1:3] in (['s1','live'],['s1','record']):
        return attach('s1',sys.argv[2:],s1_target)
    p = argparse.ArgumentParser(description='Lichtblick ライブ表示、MCAP 記録、再生、2 つの記録の比較')
    subs = p.add_subparsers(dest='command',required=True)
    live = subs.add_parser('live',help='稼働中のセッションの観測 URL を表示')
    record_cmd = subs.add_parser('record',help='稼働中のセッションを別の MCAP に保存')
    for sub in [live,record_cmd]:
        sub.add_argument('robot',choices=['microduck','s1'])
    live.add_argument('--robotd',action='store_true',help='Microduck robotd 用の表示')
    record_cmd.add_argument('--seconds',type=int,help='記録秒数。省略すると Ctrl+C まで')
    wheels = subs.add_parser('wheels',help='S1 直進・後退の浮上試験で取得した MCAP を検査')
    wheels.add_argument('path')
    replay = subs.add_parser('replay',help='MCAP Navigator の再生 URL を表示')
    replay.add_argument('path')
    for sub in [live,replay]:
        sub.add_argument('--open',action='store_true',help='ブラウザも開く')
    run = subs.add_parser('session',help='S1 のアプリ起動と同時にライブ配信・記録を開始',
                          usage='%(prog)s s1 [--sim] [--open] -- s1 sim myapp')
    run.add_argument('robot',choices=['s1'])
    run.add_argument('--sim',action='store_true',help='SIM 用のドメインとポートを使用')
    run.add_argument('--open',action='store_true',help='ブラウザも開く')
    run.add_argument('command_line',nargs='+',metavar='COMMAND')
    diff = subs.add_parser('compare',help='同じ機種の MCAP を比較。差は 2 件目から 1 件目を引いた値')
    diff.add_argument('first')
    diff.add_argument('second')
    diff.add_argument('--json',action='store_true')
    ssh = subs.add_parser('tunnel',help='Microduck Yocto 用に SSH 経由で PC の Zenoh へ接続')
    duck = subs.add_parser('robotd',help='実機 Microduck の robotd を SSH 転送で購読、ライブ表示・記録')
    duck.add_argument('--zenoh',action='store_true',help='Yocto アプリ用に実機の 127.0.0.1:7447 を PC のルーターへ転送')
    duck.add_argument('--steps',type=int,help='受信するサンプル数。省略時は Ctrl+C で終了')
    for sub in [ssh,duck]:
        sub.add_argument('target',metavar='USER@HOST')
        sub.add_argument('--port',type=int,default=os.getenv('MICRODUCK_PORT','22'))
    args = p.parse_args()
    try:
        if args.command == 'live':
            service('s1-foxglove' if args.robot=='s1' else 'foxglove')
            show(live_url(endpoint(8080),args.robot,args.robotd),args.open)
        elif args.command == 'record':
            if args.seconds is not None and args.seconds <= 0:
                p.error('--seconds は正の整数です。')
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            record(args.robot,args.seconds)
        elif args.command == 'wheels':
            sp.run([WS,'run','--rm','--no-deps','--pull','never','-T','dev',
                    '/usr/bin/python3','-B','/sdk/observation/check_wheels.py',bag(args.path)[0]],check=True)
        elif args.command == 'replay':
            _, nav = bag(args.path)
            service('mcap-navigator')
            show(replay_url(endpoint(8081),nav),args.open)
        elif args.command == 'session':
            session(args)
        elif args.command in ('tunnel','robotd'):
            if not 1 <= args.port <= 65535:
                p.error('--port は 1〜65535 です。')
            if args.command == 'robotd':
                if args.steps is not None and args.steps < 1:
                    p.error('--steps は正の整数です。')
                robotd(args)
            else:
                tunnel(args)
        else:
            compare(args)
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (OSError,RuntimeError,ValueError,sp.CalledProcessError) as exc:
        p.exit(1,f'{exc}\n')

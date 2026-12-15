"""Local CLI for the workspace's two ROS 2 graphs and MCAP Navigator."""
import argparse
from datetime import datetime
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
KDE = SDK == Path('/sdk')
DEV = Path('/workspace') if KDE else SDK.parent / 'dev-env'
WS = DEV / 'scripts/workspace'
ART = DEV / 'artifacts'
SAMPLES = SDK.parent / 'samples'
DUCK = """/diagnostics /tf /tf_static /microduck/imu /microduck/clock /microduck/joint_states
/microduck/base_pose /microduck/model /microduck/policy_step /microduck/lwrcl_status
/microduck/robot_state /microduck/ground_truth /microduck/sdk/state
/microduck/sdk/policy /microduck/sdk/cmd_vel /microduck/control/sample
/microduck/control/goal /microduck/control/health /microduck/control/trace""".split()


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
    return next(item.split('=',1)[1] for item in env if item.startswith('ROS_DOMAIN_ID='))


def endpoint(port):
    gateway = service('gateway')
    if KDE:
        return f'gateway:{port}'
    return output('docker', 'port', gateway, f'{port}/tcp').splitlines()[0]


def live_url(host, robot, robotd=False):
    if robotd and robot != 'microduck':
        raise ValueError('--robotd は Microduck 専用です。')
    params = {'robot': robot, 'openIn': 'web', 'ds': 'foxglove-websocket',
              'ds.url': 'wss://' + host + ('/s1-live' if robot == 's1' else '/live')}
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
    for root, target, nav in [(ART, '/workspace/artifacts', 'recordings'), (SAMPLES, '/samples', 'samples')]:
        if p.is_relative_to(root.resolve()):
            suffix = p.relative_to(root.resolve())
            return (str(Path(target)/suffix), str(Path(nav)/suffix))
    raise ValueError('ファイルは dev-env/artifacts または samples 配下に置いてください。')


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


def record(robot, seconds):
    """Use an isolated recorder. Stop only this run's container, leaving the graph intact."""
    domain_id = domain(robot)
    name = datetime.now().strftime(robot+'-observe-%Y%m%d-%H%M%S-%f')
    path = ART/name
    if path.exists():
        raise FileExistsError(path)
    cmd = [WS, 'run', '--no-deps', '-T', '--pull','never', '-d', '--name', name,
           '-e', 'ROS_DOMAIN_ID='+domain_id]
    if robot == 's1':
        lb = runpy.run_path(str(SDK/'tools/s1-lichtblick'))
        topics = list(dict.fromkeys(lb['TOPICS'] + ['/sim/clock'] + list(map(lb['sim_topic'], lb['TOPICS']))))
        cmd += ['s1-sim', 'record', name, *topics]
    else:
        cmd += ['dev','ros2','bag','record','-s','mcap','--storage-config-file',
                '/workspace/config/mcap.yaml','--disable-keyboard-controls',
                '--output','/workspace/artifacts/'+name,'--topics','/sim/clock',*DUCK,*('/sim'+t for t in DUCK)]
    cid = output(*cmd).splitlines()[-1]
    if not re.fullmatch('[0-9a-f]{12,64}',cid):
        raise RuntimeError(f'記録コンテナの ID を取得できません。{name}')
    try:
        deadline = time.monotonic()+30
        while not list(path.glob('*.mcap')):
            if time.monotonic() >= deadline or output('docker','inspect','-f','{{.State.Running}}',cid) != 'true':
                raise RuntimeError('録画を開始できませんでした。')
            time.sleep(.25)
        print('MCAP',path,'(Ctrl+C で保存)',flush=True)
        start = time.monotonic()
        while seconds is None or time.monotonic()-start < seconds:
            if output('docker','inspect','-f','{{.State.Running}}',cid) != 'true':
                raise RuntimeError('記録が予期せず終了しました。')
            time.sleep(.5)
    except KeyboardInterrupt:
        pass
    finally:
        sp.run(['docker','stop','--signal=SIGINT','--timeout=20',cid],check=True,stdout=sp.DEVNULL)
        status = output('docker','inspect','-f','{{.State.ExitCode}}',cid)
        if status != '0' or not (path/'metadata.yaml').is_file():
            sp.run(['docker','logs','--tail','12',cid])
        sp.run(['docker','rm',cid],check=True,stdout=sp.DEVNULL)
    if status != '0':
        raise RuntimeError('記録に失敗しました。')
    if not has_recording(path):
        raise RuntimeError(f'受信データがありません。{robot} の実行状態と ROS_DOMAIN_ID={domain_id} を確認してください。')
    print('保存完了',path)
    print('./sdk/observe replay',path)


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
    path = ART/datetime.now().strftime('s1-session-%Y%m%d-%H%M%S-%f')
    os.environ.setdefault('ROS_DOMAIN_ID','77' if args.sim else '78')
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
    print('./sdk/observe replay',path)


def main():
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

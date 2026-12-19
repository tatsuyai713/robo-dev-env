"""Build, temporarily deploy, observe and clean up one S1 application."""
import argparse
from contextlib import ExitStack
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import time
import yaml
import cli_guard
import s1_once

SDK=Path(__file__).resolve().parents[1]
ART=(Path('/robo-dev-env/dev-env') if SDK==Path('/sdk') else SDK.parent/'dev-env')/'artifacts'
WORK=Path('/robo-dev-env/workspace') if SDK==Path('/sdk') else SDK.parent/'workspace'
lb=runpy.run_path(str(SDK/'tools/s1-lichtblick'))


def sim_prefix(name):
    """CMake option of a SIM build of NAME (an app, or a node's registered name PROJECT-NODE)."""
    return f'-DCMAKE_INSTALL_PREFIX=/artifacts/s1-sim/{name}/host'


def quiet(stack, run):
    """Send the SIM, bridge and recorder output of this session to run/sim.log (s1-lichtblick child()).

    S1_VERBOSE=1 (s1 sim --verbose) keeps it on the terminal. On failure the end of the log is shown."""
    if os.getenv('S1_VERBOSE'):
        return
    log=run/'sim.log'
    previous=os.environ.get('S1_SESSION_LOG')
    os.environ['S1_SESSION_LOG']=str(log)
    print(f'SIM、記録、Lichtblick の中継の出力は {log} に保存します（端末に出すには --verbose）。',flush=True)
    def restore(kind, error, trace):
        if previous is None:
            os.environ.pop('S1_SESSION_LOG',None)
        else:
            os.environ['S1_SESSION_LOG']=previous
        if error is not None and log.is_file():
            tail=log.read_text(errors='replace').splitlines()[-30:]
            print(f'--- {log} の最後の {len(tail)} 行', *tail, '---', sep='\n', file=sys.stderr, flush=True)
    stack.push(restore)


def start_sim(stack, adapters, workers):
    """Start the SIM and the adapters; return when the SIM says it is ready (/sim/connected).

    Apps launched before that receive nothing for the first seconds (or nothing at all in a short session)."""
    s1_once.hold_once(stack)  # a note when the resident SIM runs too (both use /sim)
    sim=stack.enter_context(lb['child']([SDK/'s1','ros2','sim','rviz:=false','router:=false']))
    if adapters:
        workers.append(stack.enter_context(lb['child']([sys.executable,'-B',SDK/'sim/learning/s1/adapters.py',json.dumps(adapters)])))
    print('SIM の準備を待っています（/sim/connected）...',flush=True)
    elapsed=s1_once.wait_sim(lambda: sim.poll() is None and all(w.poll() is None for w in workers))
    print(f'SIM の準備ができました（{elapsed:.1f} 秒）。アプリを起動します。',flush=True)
    # From here the SIM is watched with the other workers: a SIM that ends during the run fails the session.
    workers.append(sim)
    return sim


def node_session(args, source, spec):
    """s1 sim PROJECT for a project with nodes: every node built and launched against one SIM.

    As s1 project start PROJECT --supervised on the robot: the nodes start in order, the last one
    gets S1_ONESHOT=1 (a time-limited run), and they stop in reverse order."""
    project=args.name
    if args.mode=='bench':
        raise SystemExit(f's1 bench は 1 本のアプリ用です。ノードを持つプロジェクト {project} は '
                         f's1 sim {project} で確認し、機体では s1 project deploy {project} → s1 project start {project} --supervised を使ってください')
    if args.x is not None or args.y is not None:
        raise SystemExit('--x と --y は推論アプリの目標到達試験だけで使えます（ノードを持つプロジェクトでは使えません）')
    names=spec['nodes']
    if not names:
        raise SystemExit(f'{project} にはまだノードがありません。s1 project node add {project} ノード名 で追加してください')
    os.environ.pop('S1_NAMESPACE',None)
    sys.path[:0]=[str(SDK/'sim/learning/s1'),str(SDK/'policy')]
    import app_io
    nodes,adapters,signals=[],{},[]  # signals: every node's io.yaml topics, recorded with the SIM's own
    for node in names:
        folder=source/node
        registered=f'{project}-{node}'
        target=json.loads((folder/'project.json').read_text()).get('target')
        if not target or Path(target).name!=target:
            raise SystemExit(f'ノード {node} の project.json の target が正しくありません')
        info=app_io.generate_app(folder,check=True)
        if info['model']:
            import s1_learning
            s1_learning.verify_app(folder)
        adapters.update(info['adapters'])
        signals.extend(info['signal_topics'])
        nodes.append(dict(node=node,registered=registered,folder=folder,target=target,
                          ros_name=registered.replace('-','_'),
                          binary=ART/'s1-sim'/registered/'host'/target))
    seconds=args.seconds or 10
    folder=WORK/'s1/results/sessions'/project
    run=folder/datetime.now().strftime('sim-%Y%m%d-%H%M%S-%f')
    run.mkdir(parents=True)
    result=dict(mode='sim',namespace='/sim',session=run.name,success=False,seconds=seconds,
                nodes={n['node']:dict(registered=n['registered'],ros_name=n['ros_name']) for n in nodes})
    failed=None
    try:
        with ExitStack() as stack:
            lock=stack.enter_context((ART/'.s1-sim.lock').open('a'))
            fcntl.flock(lock,fcntl.LOCK_SH)
            for n in nodes:
                print(f'--- ノード {n["node"]}（{n["registered"]}）をビルドします',flush=True)
                build=subprocess.run([SDK/'build',n['folder'],'--target','sil','--',sim_prefix(n['registered'])],
                                     stdout=subprocess.PIPE,text=True)
                print(build.stdout,flush=True)
                if build.returncode:
                    raise SystemExit(cli_guard.build_failed(f'ノード {n["node"]}（{n["registered"]}）', 'SIM 用', build.returncode))
                result['nodes'][n['node']]['digest']=hashlib.sha256(n['binary'].read_bytes()).hexdigest()
            quiet(stack,run)
            workers=list(stack.enter_context(lb['live_session'](int(os.environ['S1_ROS_PORT']),run/'recording',
                show=args.live,simulation=True,namespace='/sim',record_camera=not args.no_camera,extra_topics=signals)))
            start_sim(stack,adapters,workers)
            apps=ExitStack()
            stack.enter_context(apps)  # leaving it stops the nodes in reverse order
            last=nodes[-1]
            for n in nodes:
                n['log']=run/f'{n["registered"]}.log'
                n['app']=apps.enter_context(s1_once.launch(n['binary'],node=n['ros_name'],oneshot=n is last,log=n['log']))
                print(f'ノード {n["node"]} を起動しました（ROS のノード名 {n["ros_name"]}'
                      +('、S1_ONESHOT=1' if n is last else '')+'）',flush=True)
            deadline=time.monotonic()+seconds
            started=time.monotonic()
            while time.monotonic()<deadline:
                if any(w.poll() is not None for w in workers):
                    raise RuntimeError('SIM か記録（MCAP）が途中で終わりました。上のログで原因を確かめてください')
                for n in nodes:
                    if 'code' not in n and (code:=n['app'].poll()) is not None:
                        n['code']=code
                        n['ended']=round(time.monotonic()-started,1)
                        if code and failed is None:
                            failed=n
                if failed or 'code' in last:
                    break  # an error, or the last node ended its time-limited run (as on the robot)
                time.sleep(.1)
            for n in nodes:
                if 'code' not in n and (code:=n['app'].poll()) is not None:
                    n['code'],n['ended']=code,round(time.monotonic()-started,1)
            result['ran_s']=round(time.monotonic()-started,1)
            apps.close()
        info=yaml.safe_load((run/'recording/metadata.yaml').read_text())['rosbag2_bagfile_information']
        result['counts']={k['topic_metadata']['name']:k['message_count'] for k in info['topics_with_message_count']}
    except BaseException as e:
        result['error']=str(e)
        raise
    finally:
        for n in nodes:
            if 'log' not in n:
                continue
            log=n['log'].read_text(errors='replace') if n['log'].is_file() else ''
            print(f'===== ノード {n["node"]}（{n["registered"]}）のログ =====\n{log.rstrip()}\n===== ここまで（{n["node"]}） =====',flush=True)
            entry=result['nodes'][n['node']]
            entry['log']=str(n['log'])
            if 'code' in n:
                entry.update(code=n['code'],ended_s=n['ended'])
        for n in nodes:
            entry=result['nodes'][n['node']]
            if 'code' not in entry:
                state='起動前に中止' if 'log' not in n else f'{result.get("ran_s",seconds):g} 秒動作し、停止しました'
            elif entry['code']:
                state=f'{entry["ended_s"]:g} 秒で終了コード {entry["code"]} で終わりました（エラー）'
            else:
                state=f'{entry["ended_s"]:g} 秒で正常に終わりました'
            print(f'ノード {n["node"]}: {state}',flush=True)
        if failed is not None and 'error' not in result:
            result['error']=f'ノード {failed["node"]}（{failed["registered"]}）が終了コード {failed["code"]} で終わりました'
        result['success']='error' not in result
        text=json.dumps(result,indent=2,allow_nan=False,ensure_ascii=False)
        (run/'report.json').write_text(text+'\n')
        if result['success']:
            (folder/'sim.json').write_text(text+'\n')
        print(text,flush=True)
        if result['success']:
            print('SIM OK',run/'report.json',flush=True)
    if failed is not None:
        raise SystemExit(f'ノード {failed["node"]}（{failed["registered"]}）が途中でエラー終了しました（終了コード {failed["code"]}）。'
                         f'上の「ノード {failed["node"]}」のログで原因を確かめてください')


def session(args, source, weights=None):
    bench=args.mode=='bench'
    spec=json.loads((source/'project.json').read_text())
    if 'nodes' in spec:
        return node_session(args, source, spec)
    adapters,signals={},[]
    seconds=None  # only generated apps are stopped by this session; older ones end by themselves
    if bench and not args.raised:
        raise SystemExit('Raise and secure all four wheels and specify --raised')
    uid=subprocess.check_output([SDK/'s1','id'],text=True).strip() if bench else None
    ns=lb['namespace'](uid) if bench else '/sim'
    if bench:
        lb['direct'](uid)
        sys.path.append(str(ART/'s1-venv/lib'/('python%d.%d'%sys.version_info[:2])/'site-packages'))
        from robot.s1.wifi.client import connection
    else:
        os.environ.pop('S1_NAMESPACE',None)
    cmd=[SDK/'build',source,'--target','s1-zenoh' if bench else 'sil']
    target=spec.get('target')
    if weights is not None:
        target='smooth_roundtrip'
        cmd.extend(['--','-DPOLICY_WEIGHTS='+','.join(map(str,weights))])
    if not target or Path(target).name!=target:
        raise ValueError('Invalid app target')
    install=None
    if not bench and weights is None:
        # Every app its own install location: apps share the target name s1_app.
        install=ART/'s1-sim'/args.name/'host'
        cmd.extend(['--',sim_prefix(args.name)])
    if spec.get('version')==2:
        sys.path[:0]=[str(SDK/'sim/learning/s1'),str(SDK/'policy')]
        import app_io
        import goal_session
        info=app_io.generate_app(source,check=True)
        if info['model']:
            import s1_learning
            s1_learning.verify_app(source)
        if not bench and goal_session.contract(info['model']):
            goal_session.goal(args)
            return goal_session.simulate(args, source, ART, WORK/'s1/results/sessions', info)
        if not bench:
            if args.x is not None or args.y is not None:
                raise SystemExit('--x と --y は、pose と target を入力、velocity を出力に使うモデルの目標到達試験で使います')
            adapters=info['adapters']
            signals=info['signal_topics']  # the io.yaml topics, also camera ones (camera_yuy2 ...), are recorded
        seconds=args.seconds or 10  # the app runs until stopped, this session stops it
    elif spec.get('training'):
        sys.path.insert(0,str(SDK/'sim/learning/s1'))
        import project_io
        import goal_session
        project_io.verify(source)
        if not bench:
            goal_session.goal(args)
            return goal_session.simulate(args, source, ART, WORK/'s1/results/sessions')
    folder=WORK/'s1/results'/('training' if weights else 'sessions')/args.name
    run=folder/datetime.now().strftime(args.mode+'-%Y%m%d-%H%M%S-%f')
    run.mkdir(parents=True)
    result=dict(mode=args.mode,namespace=ns,session=run.name,success=False,legs=[])
    try:
        with ExitStack() as stack:
            if not bench:
                lock=stack.enter_context((ART/'.s1-sim.lock').open('a'))
                fcntl.flock(lock,fcntl.LOCK_SH)
            built=subprocess.run(cmd,stdout=subprocess.PIPE,text=True)
            out=built.stdout
            print(out,flush=True)
            if built.returncode:
                raise SystemExit(cli_guard.build_failed(args.name,'機体用 Zenoh' if bench else 'SIM 用',built.returncode))
            bundle=Path(out.splitlines()[-1]) if bench else (install or ART/'bin/yocto/x86_64')/target
            binary=bundle/'bin'/target if bench else bundle
            result['digest']=hashlib.sha256(binary.read_bytes()).hexdigest()
            workers=[]
            def observe(port=None, usb=None):
                if port is not None:
                    from robot.s1.wifi.units import peer_config
                    from s1_onboard import observation_address
                    ip=observation_address(usb)
                    result['observation']='USB RNDIS' if ip else 'Wi-Fi'
                    print('S1 onboard observation:',result['observation'],'/ TLS: Wi-Fi',flush=True)
                    os.environ['ZENOH_CONFIG_OVERRIDE']=peer_config([uid],app_port=port,observation_ip=ip)
                workers.extend(stack.enter_context(lb['live_session'](int(os.environ['S1_ROS_PORT']),
                    run/'recording',show=args.live,simulation=not bench,namespace=ns,
                    record_camera=not args.no_camera,extra_topics=signals)))
            if not bench:
                quiet(stack,run)
                observe()
                start_sim(stack, adapters, workers)
            app=stack.enter_context(s1_once.launch(bundle,uid,prepare=observe if bench else None,
                                                   node=None if bench else args.name.replace('-','_')))
            try:
                lease=None
                if bench:
                    lease=getattr(app,'agent',None) or stack.enter_context(connection(uid))
                deadline=time.monotonic()+seconds if seconds else None
                last_keep=None
                while (code:=app.poll()) is None:
                    if deadline and time.monotonic()>=deadline:
                        code=0  # leaving the launch context stops the app
                        break
                    if any(w.poll() is not None for w in workers):
                        raise RuntimeError('SIM か記録（MCAP）が途中で終わりました。上のログで原因を確かめてください')
                    if bench:
                        sent=time.monotonic()
                        if last_keep is not None and sent-last_keep>=.4:
                            raise RuntimeError('S1 bench authorization expired')
                        if lease.request('BENCH_KEEP')!='OK':
                            raise RuntimeError('S1 bench authorization failed')
                        elapsed=time.monotonic()-sent
                        result['max_keep_ms']=round(max(result.get('max_keep_ms',0),elapsed*1000),3)
                        last_keep=sent
                        time.sleep(max(0,.1-elapsed))
                    else:
                        time.sleep(.1)
            finally:
                if hasattr(app,'agent') and app.code is None:
                    app.poll(cancel=True)
                log=app.log()
                (run/'app.log').write_text(log)
                print(log,flush=True)
            if code:
                raise RuntimeError(f'{target} exited with status {code}')
            if weights:
                for line in log.splitlines():
                    if line.startswith('LEG '):
                        _,d,t,x=line.split()
                        result['legs'].append(dict(distance_m=float(d),end_s=float(t),error_m=float(d)-1.5))
                        result.update(duration=float(t),end_m=float(x))
                if len(result['legs'])!=2:
                    raise RuntimeError('Missing round trip report')
        info=yaml.safe_load((run/'recording/metadata.yaml').read_text())['rosbag2_bagfile_information']
        result['counts']={k['topic_metadata']['name']:k['message_count'] for k in info['topics_with_message_count']}
        result['success']=True
    except BaseException as e:
        result['error']=str(e)
        raise
    finally:
        text=json.dumps(result,indent=2,allow_nan=False,ensure_ascii=False)
        (run/'report.json').write_text(text+'\n')
        if result['success']:
            (folder/(args.mode+'.json')).write_text(text+'\n')
        print(text,flush=True)
        if result['success'] and not bench:
            # The same closing line as the inference apps' goal sessions (machine-readable marker).
            print('SIM OK',run/'report.json',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['sim','bench'])
    p.add_argument('name')
    p.add_argument('source',type=Path)
    for opt in ('raised','live','no-camera'):
        p.add_argument('--'+opt,action='store_true')
    for opt in ('x','y','seconds'):
        p.add_argument('--'+opt,type=float)
    args=p.parse_args()
    signal.signal(signal.SIGTERM,signal.default_int_handler)
    interrupted=[]
    def interrupt(*_):
        interrupted.append(True)
        raise KeyboardInterrupt
    signal.signal(signal.SIGINT,interrupt)
    started=time.time()
    try:
        session(args,args.source)
    except BaseException:
        if not interrupted:
            raise
        # Ctrl+C: the children have finalized what they recorded. Say where it is; the caller says it stopped.
        for path in sorted((WORK/'s1/results/sessions'/args.name).glob('*/recording/*.mcap')):
            if path.stat().st_mtime >= started:
                print('MCAP',path,flush=True)
        sys.exit(130)

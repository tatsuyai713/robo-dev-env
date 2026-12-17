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
import s1_once

SDK=Path(__file__).resolve().parents[1]
ART=(Path('/robo-dev-env/dev-env') if SDK==Path('/sdk') else SDK.parent/'dev-env')/'artifacts'
WORK=Path('/robo-dev-env/workspace') if SDK==Path('/sdk') else SDK.parent/'workspace'
lb=runpy.run_path(str(SDK/'tools/s1-lichtblick'))


def session(args, source, weights=None):
    bench=args.mode=='bench'
    adapters={}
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
    spec=json.loads((source/'project.json').read_text())
    target=spec.get('target')
    if weights is not None:
        target='smooth_roundtrip'
        cmd.extend(['--','-DPOLICY_WEIGHTS='+','.join(map(str,weights))])
    if not target or Path(target).name!=target:
        raise ValueError('Invalid app target')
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
            out=subprocess.check_output(cmd,text=True)
            print(out,flush=True)
            bundle=Path(out.splitlines()[-1]) if bench else ART/'bin/yocto/x86_64'/target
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
                    record_camera=not args.no_camera)))
            if not bench:
                observe()
                stack.enter_context(lb['child']([SDK/'s1','ros2','sim','rviz:=false','router:=false']))
                if adapters:
                    stack.enter_context(lb['child']([sys.executable,'-B',SDK/'sim/learning/s1/adapters.py',json.dumps(adapters)]))
            app=stack.enter_context(s1_once.launch(bundle,uid,prepare=observe if bench else None))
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
                        raise RuntimeError('Observation process exited')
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
        text=json.dumps(result,indent=2,allow_nan=False)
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

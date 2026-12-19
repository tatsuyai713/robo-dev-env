"""Microduck SIM app services. Only the robotd container owns app PIDs."""
import fcntl
import hashlib
import io
import json
import os
import re
from pathlib import Path
import shutil
import select
import tempfile
import subprocess
import sys
import time

import s1_project_device as units

SDK = Path(__file__).resolve().parents[1]
DEV = Path('/robo-dev-env/dev-env') if SDK == Path('/sdk') else SDK.parent / 'dev-env'
ART = DEV/'artifacts'
STATE = ART/'duck-sim-services'
ROOT = STATE/'projects'
CONTAINER = 'robot-dev-duck-managed'
LABEL = 'robot-dev.microduck.services'
SOCKET = STATE/'socket'
LOCK = ART/'.duck-services.lock'


def environment(folder):
    env = dict(os.environ, MICRODUCK_BACKEND='robotd', MICRODUCK_SOCKET=SOCKET.read_text(),
               DUCK_NAMESPACE='/sim', LD_LIBRARY_PATH='/tools/native:'+os.getenv('LD_LIBRARY_PATH',''))
    env.pop('ROS_DOMAIN_ID', None)
    try:
        program = os.path.basename(units.executable(str(folder)))
    except Exception:
        program = ''
    if program.startswith('simapp_'):
        # The robot's unit names the node app_NAME (duck-node-unit): the same name here, not the template's duck_app.
        env['DUCK_PROJECT_NODE'] = 'app_' + program[len('simapp_'):].replace('-', '_')
    return env


def registered():
    return units.names(str(ROOT)) if ROOT.is_dir() else []


def read_upload(binary):
    if binary.is_symlink() or not binary.is_file():
        raise ValueError(f'SIM 用のアプリがありません: {binary}（duck project build NAME --sim）')
    data = binary.read_bytes()
    if data[:6] != b'\x7fELF\x02\x01' or data[18:20] != b'\x3e\x00':
        raise ValueError(f'{binary} は SIM 用（Linux x86_64）のアプリではありません')
    digest = hashlib.sha256(data).hexdigest().encode()
    header = json.dumps([['bin/'+binary.name, len(data)], ['lib/sha256', len(digest)]]).encode()
    return io.BytesIO(header+b'\n'+data+digest)


def verify(name):
    folder = ROOT/name
    if name not in registered():
        raise ValueError(f'{name} は SIM に常駐登録されていません（duck project installed --sim）')
    binary = Path(units.executable(str(folder)))
    digest = (folder/'current/lib/sha256').read_text()
    if binary.is_symlink() or not os.access(binary, os.X_OK) or hashlib.sha256(binary.read_bytes()).hexdigest()!=digest:
        raise ValueError(f'SIM に配布した {name} のファイルが変わっています。duck project deploy {name} --sim で配布し直してください')
    return binary


def operate(action, name, now):
    upload = None
    if action == 'deploy':
        upload = read_upload(ART/'bin/yocto/x86_64'/('simapp_'+name))
    if action in ('start','restart') or (action == 'enable' and now):
        verify(name)
    if action == 'boot':
        for key in registered():
            if units.registration(str(ROOT/key))['enabled']:
                verify(key)
                operate('start',key,False)
        return
    print(units.service(str(ROOT),action,name,upload,now=now,runtime=environment))


def container():
    found = subprocess.check_output(['docker','ps','-q','--filter','name=^/'+CONTAINER+'$',
                                     '--filter','label='+LABEL+'='+os.getenv('ROBOT_HOST_WORKSPACE',str(DEV))],
                                    text=True).strip()
    return found or None


def launch():
    STATE.mkdir(parents=True,exist_ok=True)
    SOCKET.unlink(missing_ok=True)
    with (STATE/'driver.log').open('a') as log:
        proc = subprocess.Popen([DEV/'scripts/run-dev','robotd','--managed'], cwd=DEV,
                                env={**os.environ,'ROBOTD_NO_VIEW':'1'}, stdin=subprocess.DEVNULL,
                                start_new_session=True, stdout=log, stderr=log)
    try:
        for _ in range(300):
            if proc.poll() is not None:
                raise RuntimeError('Microduck の SIM が終了しました。ログ: '+str(STATE/'driver.log'))
            if SOCKET.exists():
                cid = container()
                if cid:
                    return cid
            time.sleep(.2)
        raise TimeoutError('Microduck の SIM が時間内に起動しませんでした。ログ: '+str(STATE/'driver.log'))
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
        raise


def in_container(cid, *args, capture=False):
    cmd = ['docker','exec',cid,'python3','-B','/sdk/tools/duck_sim_units.py','service',*args]
    return subprocess.run(cmd,check=True,text=True,stdout=subprocess.PIPE if capture else None).stdout


def operation(action, name='all', *, now=False, lines=100):
    ART.mkdir(parents=True,exist_ok=True)
    with LOCK.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        entries = registered()
        if action=='boot' and not any(units.registration(str(ROOT/k))['enabled'] for k in entries):
            return
        if action=='installed' and not entries:
            print('常駐登録したアプリはありません')
            return
        if action not in ('deploy','boot','installed') and name not in entries:
            raise ValueError(f'{name} は SIM に常駐登録されていません（duck project deploy {name} --sim）')
        if action=='check':
            print('SIM の SHA256 は一致しています:',verify(name))
            return
        if action=='logs':
            text = units.tail(str(ROOT/name), lines)
            if text.strip():
                print(text)
            else:
                print(f'{name} のログはまだありません（アプリが何も出力していないか、まだ起動していません。'
                      f'起動は duck project start {name} --sim、状態は duck project status {name} --sim）')
            return
        cid=container()
        if not cid:
            # Container PIDs must never be interpreted in the host PID namespace.
            for k in entries:
                (ROOT/k/'process').unlink(missing_ok=True)
            if action in ('start','restart','boot') or (action=='enable' and now):
                cid=launch()
            else:
                return operate(action,name,now)
        try:
            in_container(cid,action,name,str(int(now)))
        finally:
            listing=in_container(cid,'installed','all','0',capture=True)
            import duck_bridge
            if not any(' active ' in line for line in listing.splitlines()) and not duck_bridge.keeps_sim(cid):
                print('動いている常駐アプリがなくなったので、Microduck の SIM（常駐用のコンテナ）を止めます',flush=True)
                subprocess.run(['docker','stop','-t','30',cid],check=True,stdout=subprocess.DEVNULL)


def run_shared(binary, live):
    if not SOCKET.is_file():
        return False
    cid = container()
    if not cid:
        return False
    if live:
        # One window for the desktop graph: an open one is reused (tools/lichtblick-window).
        workspace = DEV/'scripts/workspace'
        subprocess.run([workspace,'up','-d','--no-recreate','--no-build','--pull','never','--wait',
                        'gateway','browser','lichtblick','foxglove'],check=True)
        subprocess.run([workspace,'exec','-T','-d','browser','python3','/sdk/tools/lichtblick-window','/live',
                        'https://gateway:8080/?robot=microduck&openIn=web&ds=foxglove-websocket'
                        '&ds.url=wss%3A%2F%2Fgateway%3A8080%2Flive&source=robotd'],check=True)
    # Closing stdin also stops the temporary app on cancellation, even while
    # other services continue to run in this container.
    command=['docker','exec','-i',cid,'python3','-B','/sdk/tools/duck_sim_units.py','once',binary]
    with subprocess.Popen(command,stdin=subprocess.PIPE) as proc:
        try:
            status=proc.wait()
        finally:
            proc.stdin.close()
    if status:
        raise subprocess.CalledProcessError(status,command)
    return True


def once(binary):
    if not re.fullmatch('simapp_[a-z][a-z0-9_-]{0,48}',binary):
        raise ValueError('Expected a Microduck SIM program')
    payload=read_upload(ART/'bin/yocto/x86_64'/binary)
    with tempfile.TemporaryDirectory(prefix='duck-run-') as tmp:
        units.deploy(tmp,payload)
        with subprocess.Popen([units.executable(tmp)],cwd=tmp,env=environment(tmp),
                              stdin=subprocess.DEVNULL) as child:
            try:
                while child.poll() is None:
                    if select.select([sys.stdin],[],[],.15)[0] and not os.read(0,1):
                        return 130
                return child.returncode
            finally:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        child.kill()


WORK = Path('/robo-dev-env/workspace') if SDK == Path('/sdk') else SDK.parent/'workspace'
RESULTS = WORK/'microduck/results'
SIM_RUN = re.compile(r'(robotd|mujoco|isaac)-sil-\d{8}-\d{6}-\d+(\.goal\.json)?')


def cleanup_targets():
    """What duck sim reset deletes: the same categories as s1 sim reset (s1_sim_units.cleanup_targets).

    The SIM services and their state, the SIM builds (simapp_* programs and their CMake folders), the SIM
    recordings (robotd-sil-*, with their goal reports) and SIM runs inside results/training and results/sessions.
    Sources, training results, robot recordings (robotd-hardware-*, microduck-observe-*), bench sessions
    and the robot registrations stay."""
    paths = [STATE]
    programs = ART/'bin/yocto/x86_64'
    if programs.is_dir() and not programs.is_symlink():
        paths += sorted(p for p in programs.glob('simapp_*') if re.fullmatch('simapp_[a-z][a-z0-9_-]*', p.name))
    cache_root = ART/'cmake'
    if cache_root.is_dir() and not cache_root.is_symlink():
        for folder in sorted(cache_root.glob('*')):
            if folder.is_symlink() or not re.fullmatch('[0-9a-f]{16}', folder.name):
                continue
            build = folder/'sil-zenoh'
            cache = build/'CMakeCache.txt'
            if build.is_symlink() or cache.is_symlink() or not cache.is_file():
                continue
            if re.search(r'^DUCK_NAME:[A-Z]+=simapp_[a-z][a-z0-9_-]*$', cache.read_text(errors='replace'), re.M):
                paths.append(build)
    recordings = RESULTS/'recordings'
    if recordings.is_dir() and not recordings.is_symlink():
        paths += sorted(p for p in recordings.iterdir() if SIM_RUN.fullmatch(p.name))
    for family in ('training', 'sessions'):
        parent = RESULTS/family
        if not parent.is_dir() or parent.is_symlink():
            continue
        for project in sorted(parent.glob('*')):
            if project.is_symlink() or not project.is_dir():
                continue
            # sim-DATE-TIME-US.log: the build, SIM and recording output of one duck sim (duck_project.sim);
            # sessions/demo/demo-DATE-TIME-US.log: the same for duck demo (sdk/learn)
            paths += sorted(p for p in project.iterdir()
                            if re.fullmatch(r'(sim|sil)(\.json|-\d{8}-\d{6}-\d+(\.log)?)', p.name)
                            or re.fullmatch(r'demo-\d{8}-\d{6}-\d+\.log', p.name))
    for path in paths:
        if path.is_symlink():
            raise ValueError(f'{path} がシンボリックリンクです。削除しません')
        if path.exists():
            yield path


def reset(dry_run):
    ART.mkdir(parents=True,exist_ok=True)
    with LOCK.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        targets = list(cleanup_targets())
        if not targets:
            print('Microduck の SIM は空です。')
            return
        print('Microduck の SIM の常駐アプリと仮想機体を停止し、以下を削除します。')
        apps = RESULTS.parent/'app'
        for path in targets:
            # A SIM program whose project is gone (deleted, or a name used for a test): only its build is left.
            orphan = path.name.startswith('simapp_') and not (apps/path.name[len('simapp_'):]).is_dir()
            print(f'{path}（プロジェクト {path.name[len("simapp_"):]} はもうありません。以前の SIM 用ビルドの残りです）'
                  if orphan else path)
        print('ソース、学習済みモデル、実機の記録（robotd-hardware-*、microduck-observe-*、bench-*）と実機の登録は残ります。')
        if dry_run:
            print('（--dry-run なので削除していません）')
            return
        try:
            if input('削除するには Yes と入力してください [デフォルト No] > ') != 'Yes':
                print('中止しました。')
                return
        except EOFError:
            print('中止しました。')
            return
        cid=container()
        if cid:
            in_container(cid,'shutdown','all','0')
            subprocess.run(['docker','stop','-t','30',cid],check=True,stdout=subprocess.DEVNULL)
        for path in targets:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        print('Microduck の SIM を初期化しました。')


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='once':
        sys.exit(once(sys.argv[2]))
    elif sys.argv[1:]==['boot']:
        operation('boot')
    elif len(sys.argv)==5 and sys.argv[1]=='service':
        operate(sys.argv[2],sys.argv[3],sys.argv[4]=='1')
    else:
        raise SystemExit('Internal Microduck SIM service tool')

"""duck_bridge: install script and CLI offline, then the C++ bridge itself in Docker.

The offline tests always run. The Docker tests build the x86_64 SIL bridge (its
C++ unit tests run as ctest) and drive it against robotd --sim in a private
container with no network. They are skipped when Docker or the images
robot-dev-lwrcl-native:local and robot-dev-robotd:local are missing.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]
ROOT = Path('/robo-dev-env') if SDK == Path('/sdk') else SDK.parent
# Bind mounts are resolved on the Docker daemon's host, not in the desktop container.
HOST_DEV = Path(os.environ.get('ROBOT_HOST_WORKSPACE') or ROOT/'dev-env')
HOST_SDK = HOST_DEV.parent/'sdk'
sys.path.insert(0, str(SDK / 'tools'))
import duck_bridge


def tar_of(folder):
    return duck_bridge.bundle_tar(folder)


class BridgeBundle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bundle = self.root / 'bundle'
        (self.bundle / 'bin').mkdir(parents=True)
        (self.bundle / 'lib').mkdir()
        # An AArch64 ELF header that is also a shell script for the fixture's self-test.
        binary = self.bundle / 'bin/duck_bridge'
        binary.write_bytes(b'\x7fELF\x02\x01' + b'\0' * 12 + b'\xb7\x00')
        (self.bundle / 'lib/libexample.so').write_bytes(b'lib')
        (self.bundle / 'GLIBC').write_text('2.38\n')
        sums = ''.join(f'{hashlib.sha256((self.bundle / n).read_bytes()).hexdigest()}  {n}\n'
                       for n in ('bin/duck_bridge', 'lib/libexample.so'))
        (self.bundle / 'SHA256SUMS').write_text(sums)

    def test_tar_is_deterministic_and_checked(self):
        first = tar_of(self.bundle)
        os.utime(self.bundle / 'lib/libexample.so', (1, 1))
        self.assertEqual(first, tar_of(self.bundle))
        with tarfile.open(fileobj=io.BytesIO(first)) as tar:
            self.assertEqual(tar.getnames(), ['GLIBC', 'SHA256SUMS', 'bin/duck_bridge', 'lib/libexample.so'])
            self.assertTrue(all(m.uid == 0 and m.mtime == 0 for m in tar.getmembers()))
        (self.bundle / 'lib/link.so').symlink_to('libexample.so')
        with self.assertRaises(ValueError):
            tar_of(self.bundle)
        (self.bundle / 'lib/link.so').unlink()
        (self.bundle / 'bin/duck_bridge').write_bytes(b'\x7fELF\x02\x01' + b'\0' * 12 + b'\x3e\x00')
        with self.assertRaisesRegex(ValueError, 'AArch64'):
            tar_of(self.bundle)

    def test_remote_script_embeds_the_peer_launcher(self):
        script = duck_bridge.remote_script()
        self.assertNotIn('# INSERT_PEER', script)
        self.assertIn('DUCK_NAMESPACE="/duck_$id"', script)
        self.assertIn('# Microduck SDK bridge', script)

    def test_cli_rejects_bad_arguments(self):
        for argv in (['deploy', 'a@b', '--sim'], ['logs', '--sim', '-n', '0'], ['explode']):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                duck_bridge.main(argv, lambda t: t)


class BridgeUnit(unittest.TestCase):
    """sdk/tools/duck-bridge-unit as the robot's login user runs it, with fake systemd."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.sock.close)
        self.sock.bind(str(self.home / 'robotd.sock'))
        tools = self.home / 'tools'
        tools.mkdir()
        for name, body in [('systemctl', 'echo "$*" >>"$HOME/ctl"; case "$*" in *is-active*) exit 0;; '
                                         '*is-enabled*) echo enabled;; *restart*) [ -z "$FAIL_RESTART" ];; esac'),
                           ('loginctl', 'echo Linger=yes'), ('journalctl', 'echo "journal $*"'),
                           ('uname', '[ "$*" = -m ] && echo "${FAKE_ARCH:-aarch64}" || exec /usr/bin/uname "$@"'),
                           ('getconf', 'echo "glibc ${FAKE_GLIBC:-2.41}"')]:
            (tools / name).write_text('#!/bin/sh\n' + body + '\n')
            (tools / name).chmod(0o700)
        self.script = duck_bridge.remote_script().replace('/run/robotd.sock', str(self.home / 'robotd.sock'))
        self.env = dict(HOME=str(self.home), PATH=f'{tools}:{os.environ["PATH"]}')
        # The fixture "binary" proves that run puts the bundled lib/ first.
        bundle = self.home / 'bundle'
        (bundle / 'bin').mkdir(parents=True)
        (bundle / 'lib').mkdir()
        (bundle / 'bin/duck_bridge').write_text('#!/bin/sh\necho "self-test $1 ${LD_LIBRARY_PATH%%:*}"\n')
        (bundle / 'lib/libexample.so').write_text('lib')
        (bundle / 'GLIBC').write_text('2.38\n')
        self.rebuild()

    def rebuild(self):
        bundle = self.home / 'bundle'
        (bundle / 'bin/duck_bridge').chmod(0o755)
        (bundle / 'SHA256SUMS').write_text(''.join(
            f'{hashlib.sha256((bundle / n).read_bytes()).hexdigest()}  {n}\n'
            for n in ('bin/duck_bridge', 'lib/libexample.so')))
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode='w') as tar:
            for n in ('GLIBC', 'SHA256SUMS', 'bin/duck_bridge', 'lib/libexample.so'):
                tar.add(bundle / n, arcname=n)
        self.payload = data.getvalue()

    def run_unit(self, *args, data=b'', ok=True, **env):
        result = subprocess.run(['sh', '-c', self.script, 'duck-bridge', *args], input=data,
                                env={**self.env, **env}, capture_output=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr.decode())
        return result.stdout.decode() + result.stderr.decode()

    def deploy(self, **kwargs):
        return self.run_unit('deploy', hashlib.sha256(self.payload).hexdigest(), '21900', data=self.payload, **kwargs)

    def test_lifecycle(self):
        out = self.deploy()
        # The self-test runs in the staged release, before it replaces anything.
        self.assertRegex(out, r'self-test --self-test \S*/\.upload-\w+/release/bin/\.\./lib')
        unit = (self.home / '.config/systemd/user/microduck-bridge.service').read_text()
        self.assertIn('Environment=DUCK_PORT=21900', unit)
        self.assertIn('ExecStart=%h/.microduck/bridge/current/peer %h/.microduck/bridge/current/bin/run', unit)
        self.assertIn('DUCK_NAMESPACE', (self.home / '.microduck/bridge/current/peer').read_text())
        first = (self.home / '.microduck/bridge/current').resolve()
        self.deploy()  # an update restarts the running unit and drops the old release
        self.assertFalse(first.exists())
        for action in ('stop', 'start', 'restart'):
            self.run_unit(action)
        self.assertIn('journal', self.run_unit('logs', '20'))
        self.run_unit('remove')
        self.assertFalse((self.home / '.microduck/bridge').exists())
        log = (self.home / 'ctl').read_text()
        self.assertEqual(log.count('enable --now microduck-bridge.service'), 1)
        self.assertIn('restart microduck-bridge.service', log)
        self.assertIn('disable --now microduck-bridge.service', log)

    def test_commands_are_robot_only_unless_asked(self):
        self.deploy()
        unit = (self.home / '.config/systemd/user/microduck-bridge.service').read_text()
        self.assertIn('Environment=DUCK_PEER_ROLE=bridge', unit)
        self.assertNotIn('DUCK_REMOTE_COMMANDS', unit)
        self.assertIn('Commands=robot-only', self.run_unit('status'))
        peer = (self.home / '.microduck/bridge/current/peer').read_text()
        self.assertIn('access_control={enabled:true', peer)
        self.run_unit('deploy', hashlib.sha256(self.payload).hexdigest(), '21900', 'network', data=self.payload)
        unit = (self.home / '.config/systemd/user/microduck-bridge.service').read_text()
        self.assertIn('Environment=DUCK_REMOTE_COMMANDS=allow', unit)
        self.assertIn('Commands=network', self.run_unit('status'))
        self.run_unit('deploy', hashlib.sha256(self.payload).hexdigest(), '21900', 'everyone', data=self.payload, ok=False)

    def test_failed_restart_restores_the_previous_release(self):
        self.deploy()
        first = (self.home / '.microduck/bridge/current').resolve()
        self.deploy()  # running unit -> restart, which fails now
        second = (self.home / '.microduck/bridge/current').resolve()
        out = self.deploy(ok=False, FAIL_RESTART='1')
        self.assertIn('previous release was restored', out)
        self.assertEqual((self.home / '.microduck/bridge/current').resolve(), second)
        releases = [p.name for p in (self.home / '.microduck/bridge').iterdir() if p.name.startswith('release-')]
        self.assertEqual(len(releases), 1, releases)  # nothing orphaned
        self.assertFalse(first.exists())

    def test_remove_disables_apps_and_start_brings_them_back(self):
        self.deploy()
        units = self.home / '.config/systemd/user'
        (units / 'microduck-node-demo.service').write_text('# Microduck SDK node\n[Unit]\n')
        (units / 'other.service').write_text('[Unit]\n')
        self.run_unit('restart')
        self.assertIn('start microduck-node-demo.service', (self.home / 'ctl').read_text())
        out = self.run_unit('remove')
        self.assertIn('disabled microduck-node-demo.service', out)
        log = (self.home / 'ctl').read_text()
        self.assertIn('disable --now microduck-node-demo.service', log)
        self.assertNotIn('other.service', log)

    def test_hung_self_test_is_retried(self):
        # Exit status 70 is the bridge's watchdog. The fixture hangs once, then passes.
        tries = self.home / 'tries'
        bundle = self.home / 'bundle'
        (bundle / 'bin/duck_bridge').write_text(
            f'#!/bin/sh\necho x >> {tries}\n[ "$(wc -l < {tries})" -gt 1 ] || exit 70\necho ok\n')
        self.rebuild()
        self.assertIn('self-test hung, retrying', self.deploy())
        tries.write_text('')
        (bundle / 'bin/duck_bridge').write_text('#!/bin/sh\nexit 70\n')
        self.rebuild()
        self.assertIn('self-test failed (70)', self.deploy(ok=False))

    def test_rejects_without_touching_the_install(self):
        self.run_unit('deploy', '0' * 64, '21900', data=self.payload, ok=False)  # wrong digest
        self.assertIn('needs glibc 2.38', self.deploy(ok=False, FAKE_GLIBC='2.36'))
        self.assertIn('Expected aarch64', self.deploy(ok=False, FAKE_ARCH='x86_64'))
        self.assertFalse((self.home / '.microduck/bridge/current').exists())
        self.assertFalse((self.home / '.config/systemd/user/microduck-bridge.service').exists())
        unit = self.home / '.config/systemd/user/microduck-bridge.service'
        unit.parent.mkdir(parents=True, exist_ok=True)
        unit.write_text('[Unit]\n')  # someone else's unit
        self.assertIn('Unmanaged unit', self.deploy(ok=False))


def machine_id_missing():
    try:
        text = Path('/etc/machine-id').read_text()[:12]
    except OSError:
        return 'no /etc/machine-id'
    return None if len(text) == 12 and all(c in '0123456789abcdef' for c in text) else 'invalid /etc/machine-id'


@unittest.skipIf(machine_id_missing(), machine_id_missing())
class PeerConfig(unittest.TestCase):
    """The Zenoh settings duck-peer gives the robot's processes. A malformed ZENOH_CONFIG_OVERRIDE entry only
    produces a warning in Zenoh and the session starts without it, so the access control is parsed here."""

    def peer(self, **env):
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / 'probe'
            probe.write_text('#!/bin/sh\nexec python3 -c "import json, os; print(json.dumps(dict(os.environ)))"\n')
            probe.chmod(0o755)
            base = {k: v for k, v in os.environ.items() if k in ('PATH', 'HOME', 'LANG')}
            out = subprocess.run(['sh', str(SDK / 'tools/duck-peer'), str(probe)], env=dict(base, **env),
                                 capture_output=True, text=True, check=True).stdout
        return json.loads(out.splitlines()[-1])

    @staticmethod
    def entries(override):
        return dict(entry.split('=', 1) for entry in override.split(';'))

    @staticmethod
    def json5(text):
        import re
        return json.loads(re.sub(r'([{,\[])\s*([A-Za-z_]\w*)\s*:', r'\1"\2":', text))

    def test_commands_only_from_loopback(self):
        for role in ('bridge', 'node'):
            env = self.peer(DUCK_PEER_ROLE=role, MICRODUCK_SOCKET='/x', ROBOTD_SOCKET='/x')
            entries = self.entries(env['ZENOH_CONFIG_OVERRIDE'])
            acl = self.json5(entries['access_control'])
            self.assertEqual((acl['enabled'], acl['default_permission']), (True, 'allow'))
            rules = {r['id']: r for r in acl['rules']}
            keys = ['**/microduck/' + k + '/**' for k in ('cmd_vel', 'sdk/cmd_vel', 'cmd_enable', 'cmd_skill',
                                                          'cmd_head', 'cmd_mouth')]
            for rule_id, permission in (('remote_commands', 'deny'), ('local_commands', 'allow')):
                rule = rules[rule_id]
                self.assertEqual((rule['permission'], rule['flows'], sorted(rule['messages'])),
                                 (permission, ['ingress'], ['delete', 'put']))
                self.assertEqual(sorted(rule['key_exprs']), sorted(keys))
            subjects = {s['id']: s for s in acl['subjects']}
            self.assertEqual(subjects['loopback'].get('interfaces'), ['lo'])
            self.assertNotIn('interfaces', subjects['anyone'])
            policies = {tuple(p['rules']): p['subjects'] for p in acl['policies']}
            self.assertEqual(policies, {('remote_commands',): ['anyone'], ('local_commands',): ['loopback']})
            self.assertEqual(entries['scouting/gossip/autoconnect'], '[]')
            if role == 'bridge':
                self.assertEqual(env.get('MICRODUCK_SOCKET'), '/run/robotd.sock')
                self.assertIn('"tcp/127.0.0.1:7449"', entries['listen/endpoints'])
                self.assertEqual(entries['scouting/multicast/enabled'], 'true')
            else:
                self.assertFalse({'MICRODUCK_SOCKET', 'ROBOTD_SOCKET', 'MICRODUCK_BACKEND'} & set(env))
                self.assertEqual(entries['connect/endpoints'], '["tcp/127.0.0.1:7449"]')
                self.assertEqual(entries['scouting/multicast/enabled'], 'false')

    def test_remote_commands_turn_the_access_control_off(self):
        env = self.peer(DUCK_PEER_ROLE='bridge', DUCK_REMOTE_COMMANDS='allow')
        self.assertNotIn('access_control', self.entries(env['ZENOH_CONFIG_OVERRIDE']))


def images(*names):
    if not shutil.which('docker'):
        return 'docker is not installed'
    for name in names:
        if subprocess.run(['docker', 'image', 'inspect', name], capture_output=True).returncode:
            return f'missing Docker image {name}'
    if subprocess.run(['docker', 'volume', 'inspect', 'robot-dev-lwrcl-tools'], capture_output=True).returncode:
        return 'missing Docker volume robot-dev-lwrcl-tools (dev-env/scripts/run-dev setup)'
    return None


SKIP = images('robot-dev-lwrcl-native:local', 'robot-dev-robotd:local')


GOAL_TRIAL = r"""
import json, math, tempfile
from tools.robotd_session import GoalTrial
class Node:
    def create_publisher(self, *args):
        return type('P', (), {'publish': lambda self, msg: None})()
def body(t, x, z=0.12):
    return dict(trunk=[x, 0., z], imu=dict(quat=[1., 0., 0., 0.]), sim_time=t)
out = {}
for hold in (None, 1.0):
    with tempfile.TemporaryDirectory() as tmp:
        trial = GoalTrial(Node(), (1.0, 0.), tmp + '/bag', hold)
        trial.sample(body(0., 0., 0.06), 0)  # still seated: ignored
        ended = None
        for tick in range(1, 400):  # 20 ms ticks: walks in at 0.5 m/s, inside 0.25 m from tick 75, leaves at 140
            t = tick*0.02
            x = min(1.0, 0.01*tick) if tick < 140 else 1.0 + 0.01*(tick - 140)
            trial.sample(body(t, x), tick)
            if trial.done and ended is None:
                ended = round(t, 2)
                break
        trial.finish()
        report = json.load(open(tmp + '/bag.goal.json'))
        out[str(hold)] = dict(ended=ended, success=report['success'], ended_early=report['ended_early'],
                              until_reached=report['until_reached'], reached=round(report['reached_seconds'], 2))
print(json.dumps(out))
"""


class GoalTrialInImage(unittest.TestCase):
    """duck sim --until-reached: the goal trial ends once the duck stayed within 0.25 m for HOLD seconds."""

    @unittest.skipUnless(shutil.which('docker') and subprocess.run(
        ['docker', 'image', 'inspect', 'robot-dev-robotd:local'], capture_output=True).returncode == 0,
        'needs Docker and the robot-dev-robotd:local image')
    def test_until_reached(self):
        run = subprocess.run(['docker', 'run', '--rm', '--network', 'none', '--user', f'{os.getuid()}:{os.getgid()}',
                              '-e', 'HOME=/tmp', '-e', 'PYTHONPATH=/sdk', '-v', f'{HOST_SDK}:/sdk:ro',
                              'robot-dev-robotd:local', 'python3', '-B', '-c', GOAL_TRIAL],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr[-3000:])
        result = json.loads(run.stdout.strip().splitlines()[-1])
        # without --until-reached the trial runs on: the duck leaves again and the verdict is a miss
        self.assertEqual(result['None'], dict(ended=None, success=False, ended_early=False, until_reached=None,
                                              reached=result['None']['reached']))
        # with HOLD 1 s: inside from about 1.5 s (0.75 m), ended 1 s later, judged a success there
        held = result['1.0']
        self.assertTrue(held['ended_early'] and held['success'])
        self.assertAlmostEqual(held['ended'] - held['reached'], 1.0, delta=0.05)
        self.assertEqual(held['until_reached'], 1.0)


@unittest.skipIf(SKIP, SKIP)
class BridgeInSim(unittest.TestCase):
    """The real bridge against robotd --sim. Builds SIL first; about three minutes."""

    @classmethod
    def setUpClass(cls):
        build = subprocess.run([SDK / 'build', SDK / 'robot/microduck/bridge', '--target', 'sil'],
                               capture_output=True, text=True)
        cls.build = build
        cls.binary = ROOT / 'dev-env/artifacts/bin/yocto/x86_64/duck_bridge'

    def bench(self, *args, module='tools.duck_bridge_bench'):
        run = subprocess.run([
            'docker', 'run', '--rm', '--network', 'none', '--user', f'{os.getuid()}:{os.getgid()}',
            '-e', 'HOME=/tmp', '-e', 'PYTHONPATH=/sdk', '-e', 'RMW_IMPLEMENTATION=rmw_zenoh_cpp',
            '-e', 'ZENOH_ROUTER=tcp/127.0.0.1:7447', '-e', 'ROS2CLI_NO_DAEMON=1',
            '-w', '/robo-dev-env/dev-env', '-v', f'{HOST_DEV}:/robo-dev-env/dev-env',
            '-v', f'{HOST_SDK}:/sdk:ro', '-v', 'robot-dev-lwrcl-tools:/tools:ro',
            '--tmpfs', '/robo-dev-env/workspace:rw,mode=1777', '--ulimit', 'memlock=-1', '--shm-size', '512m',
            'robot-dev-robotd:local', 'python3', '-m', module, *args,
            '/robo-dev-env/dev-env/artifacts/bin/yocto/x86_64/duck_bridge'],
            capture_output=True, text=True, timeout=600)
        lines = run.stdout.splitlines()
        result = next((line for line in reversed(lines) if line.startswith('{"passed"')), None)
        self.assertIsNotNone(result, run.stdout[-1500:] + run.stderr[-3000:])
        summary = json.loads(result)
        self.assertEqual((run.returncode, summary['failed']), (0, 0),
                         '\n'.join(line for line in lines if line.startswith(('PASS', 'FAIL'))) + run.stderr[-3000:])
        return summary

    def test_build_and_cpp_unit_tests(self):
        self.assertEqual(self.build.returncode, 0, self.build.stdout[-3000:] + self.build.stderr[-3000:])
        self.assertIn('100% tests passed', self.build.stdout)
        self.assertTrue(self.binary.is_file())

    def test_safety_and_topics(self):
        """enable, walk through cmd_vel, odom advances, silence fires the watchdog, and the other rules."""
        self.assertEqual(self.build.returncode, 0)
        self.assertGreaterEqual(self.bench('check')['passed'], 18)

    def test_safety_rules_against_fake_robotd(self):
        """What reaches robotd: no state, stale state, hold-off and re-arm, pick-up flaps, NaN, head ranges,
        skills, enable while fallen, enable latch, two sources, watchdog, reconnect, API skew, SIGTERM."""
        self.assertEqual(self.build.returncode, 0)
        self.assertEqual(self.bench(module='tools.duck_bridge_rules')['passed'], 29)

    @unittest.skipUnless(os.environ.get('DUCK_NODE_RULES_APP'),
                         'set DUCK_NODE_RULES_APP=simapp_NAME (a built goal app) to check a generated app')
    def test_generated_app_with_fake_robotd(self):
        """A goal app made by duck project new: hold-off re-arm, pick-up, set-down, input timeout, SIGTERM."""
        self.assertEqual(self.build.returncode, 0)
        app = os.environ['DUCK_NODE_RULES_APP']
        self.assertTrue((ROOT / 'dev-env/artifacts/bin/yocto/x86_64' / app).is_file(), app)
        self.assertEqual(self.bench('/robo-dev-env/dev-env/artifacts/bin/yocto/x86_64/' + app,
                                    module='tools.duck_node_rules')['passed'], 5)

    def test_observe_only_never_writes(self):
        """robotd-live runs the bridge with --observe next to a real robot."""
        self.assertEqual(self.build.returncode, 0)
        self.assertEqual(self.bench('observe')['passed'], 4)

    def test_session_records_every_frame(self):
        """robotd_session as duck sim runs it: robot_state samples == ticks, no gaps, demo walks."""
        self.assertEqual(self.build.returncode, 0)
        self.assertEqual(self.bench('session', '--steps', '750')['passed'], 7)


if __name__ == '__main__':
    unittest.main()

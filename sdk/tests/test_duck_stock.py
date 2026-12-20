"""duck stock: argument parsing, ONNX checks, manifest, SIM verdict and the SSH deploy.

Everything except the last class runs with the host python3 alone. FakeRobotDeploy needs Docker
and the images robot-dev-robotd:local and robot-dev-duck-fake-robot:trixie (duck stock fake-robot
up --rebuild builds the second); it is skipped when they are absent or when run inside the KDE
container, whose temporary files the Docker host cannot see.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK / 'tools'))
import duck_stock as stock  # noqa: E402
import duck_stock_verdict as verdict  # noqa: E402

SHIPPED = stock.SHIPPED


# ---- a minimal ONNX writer: only the fields robotd and duck stock read
def varint(n):
    out = b''
    n &= (1 << 64) - 1
    while True:
        byte = n & 0x7f
        n >>= 7
        out += bytes([byte | (0x80 if n else 0)])
        if not n:
            return out


def field(number, payload):
    if isinstance(payload, int):
        return varint(number << 3) + varint(payload)
    if isinstance(payload, str):
        payload = payload.encode()
    return varint(number << 3 | 2) + varint(len(payload)) + payload


def tensor(name, dims, elem=1):
    shape = b''.join(field(1, field(1, d) if isinstance(d, int) else field(2, d)) for d in dims)
    return field(1, name) + field(2, field(1, field(1, elem) + field(2, shape)))


def onnx(path, inputs, outputs, meta=None):
    graph = b''.join(field(11, tensor(*t)) for t in inputs) + b''.join(field(12, tensor(*t)) for t in outputs)
    graph += field(5, field(8, 'w0'))                      # an initializer, not an input
    model = field(1, 8) + field(7, graph)
    for key, value in (meta or {}).items():
        model += field(14, field(1, key) + field(2, value))
    Path(path).write_bytes(model)
    return path


class Arguments(unittest.TestCase):
    def parse(self, *argv):
        return stock.build_parser().parse_args(argv)

    def test_train_defaults(self):
        args = self.parse('train', 'walk1', '--task', 'Mjlab-Velocity-Flat-MicroDuck')
        self.assertEqual((args.envs, args.iterations, args.seed, args.device, args.resume, args.view),
                         (256, 100, 42, 'gpu', False, False))

    def test_train_requires_task_and_name(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (('train', 'walk1'), ('train', 'Walk1', '--task', 'x'), ('train', '1x', '--task', 'x')):
                with self.assertRaises(SystemExit):
                    self.parse(*argv)

    def test_sim_and_deploy(self):
        args = self.parse('sim', 'velstand', '--seconds', '10', '--vx', '0.1', '--live')
        self.assertEqual((args.slot, args.seconds, args.vx, args.live), ('walk', 10., .1, True))
        args = self.parse('deploy', 'walk1', 'microduck@duck.local', '--slot', 'sitstand')
        self.assertEqual((args.target, args.slot), ('microduck@duck.local', 'sitstand'))
        self.assertIsNone(self.parse('reset').slot)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.parse('deploy', 'walk1', '--slot', 'fly')

    def test_ranges_are_checked(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (['sim', 'velstand', '--vx', '0.5'], ['train', 'a', '--task', 't', '--envs', '0']):
                with self.assertRaises(SystemExit):
                    stock.main(argv)

    def test_duck_dispatches_stock(self):
        result = subprocess.run([sys.executable, '-B', str(SDK / 'duck'), 'stock', '--help'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for word in ('train', 'export', 'sim', 'deploy', 'push', 'tasks'):
            self.assertIn(word, result.stdout)

    def test_completion_lists_stock(self):
        text = (SDK / 'tools/robot-completion.bash').read_text()
        self.assertIn('stock', text)
        self.assertIn('fake-robot', text)


class Tasks(unittest.TestCase):
    def setUp(self):
        if not (stock.RL / 'src/mjlab_microduck/tasks/__init__.py').is_file():
            self.skipTest('microduck_rl is not fetched')

    def test_upstream_tasks_and_slots(self):
        found = stock.tasks()
        self.assertIn('Mjlab-Velocity-Flat-MicroDuck', found)
        self.assertIn('Mjlab-VelStand-Flat-MicroDuck', found)
        self.assertEqual(len(found), len(set(found)))
        self.assertEqual(stock.slot_for('Mjlab-VelStand-Flat-MicroDuck'), 'walk')
        self.assertEqual(stock.slot_for('Mjlab-SitStand-Flat-MicroDuck'), 'sitstand')
        self.assertEqual(stock.slot_for('Mjlab-BallKickLeft-Flat-MicroDuck'), 'kick_left')
        self.assertIsNone(stock.slot_for('Mjlab-StandUp-Flat-MicroDuck'))
        self.assertIsNone(stock.slot_for('Mjlab-Velocity-Flat-MicroDuck-Rollers'))


class OnnxChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def make(self, obs=65, act=15, meta=None, extra_out=(), name='obs', elem=1, batch=1):
        return onnx(self.dir / 'p.onnx', [(name, [batch, obs], elem)], [('actions', [batch, act]), *extra_out],
                    meta)

    def test_shipped_policies_are_legacy(self):
        files = sorted(SHIPPED.glob('*.onnx'))
        if not files:
            self.skipTest('shipped policies are not fetched')
        for path in files:
            report = stock.validate_onnx(path)
            self.assertEqual((report['family'], report['obs'], report['actions'], report['mouth']),
                             ('legacy', 61, 14, 'robot'), path.name)

    def test_against_onnxruntime(self):
        try:
            import onnxruntime as ort
        except ModuleNotFoundError:
            self.skipTest('missing module onnxruntime')
        for path in sorted(SHIPPED.glob('*.onnx')):
            session = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
            parsed = stock.read_onnx(path)
            self.assertEqual([i.name for i in session.get_inputs()], [i['name'] for i in parsed['inputs']])
            self.assertEqual(session.get_outputs()[0].shape[1], parsed['outputs'][0]['shape'][1])
            self.assertEqual(session.get_modelmeta().custom_metadata_map, parsed['metadata'])

    def test_mouth_family_with_metadata(self):
        report = stock.validate_onnx(self.make(meta=dict(layout='mouth-v1', mouth='policy', task_id='T',
                                                         checkpoint='4')))
        self.assertEqual((report['family'], report['mouth'], report['task_id'], report['checkpoint']),
                         ('mouth-v1', 'policy', 'T', '4'))
        self.assertEqual(stock.validate_onnx(self.make(batch='batch'))['family'], 'mouth-v1')

    def test_refusals_match_robotd(self):
        cases = {
            'obs[1,65] -> actions[1,14]': dict(obs=65, act=14),
            '入力 obs がありません': dict(name='x'),
            'float32': dict(elem=11),
            'layout': dict(obs=61, act=14, meta=dict(layout='mouth-v1')),
            "mouth='beak'": dict(meta=dict(mouth='beak')),
            'mouth=policy': dict(obs=61, act=14, meta=dict(mouth='policy')),
            '[1 または可変': dict(batch=2),
            '入出力の数': dict(extra_out=[('h_out', [1, 1, 8])]),
        }
        for text, kwargs in cases.items():
            with self.subTest(text), self.assertRaises(ValueError) as caught:
                stock.validate_onnx(self.make(**kwargs))
            self.assertIn(text, str(caught.exception))

    def test_recurrent_contract(self):
        path = onnx(self.dir / 'r.onnx', [('obs', [1, 61]), ('h_in', [1, 1, 8]), ('c_in', [1, 1, 8])],
                    [('actions', [1, 14]), ('h_out', [1, 1, 8]), ('c_out', [1, 1, 8])])
        self.assertTrue(stock.validate_onnx(path)['recurrent'])
        for bad in ([1, 1, 7], [1, 2, 8], [1, 8], [1, 1, 0]):
            onnx(path, [('obs', [1, 65]), ('h_in', [1, 1, 8]), ('c_in', bad)],
                 [('actions', [1, 15]), ('h_out', [1, 1, 8]), ('c_out', [1, 1, 8])])
            with self.assertRaisesRegex(ValueError, '再帰状態'):
                stock.validate_onnx(path)


class Results(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patcher = mock.patch.multiple(stock, RESULTS=self.root / 'results', WORK=self.root,
                                      SHIPPED=self.root / 'shipped')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_progress_parser(self):
        progress = stock.Progress(self.root / 'progress.csv')
        block = ('[INFO] Training with: device=cuda:0, seed=42, rank=0\n'
                 '     "cuda:0"   : "NVIDIA RTX A2000 Laptop GPU" (8 GiB, sm_86, mempool enabled)\n')
        for i, reward in enumerate((0.1, 0.3)):
            block += (f'Learning iteration {i}/2\n Total steps: {1536 * (i + 1)}\n Steps per second: {2000 + i}\n'
                      f' Mean reward: {reward}\n Mean episode length: 30.5\n Iteration time: 0.5{i}s\n')
        for line in block.splitlines():
            progress.feed(line)
        progress.flush()
        summary = progress.summary()
        self.assertEqual((progress.device, progress.gpu), ('cuda:0', 'NVIDIA RTX A2000 Laptop GPU'))
        self.assertEqual((summary['last_iteration'], summary['reward_first'], summary['reward_last']), (1, .1, .3))
        self.assertEqual(len((self.root / 'progress.csv').read_text().splitlines()), 3)

    def test_train_writes_manifest(self):
        lines = ['[INFO] Training with: device=cuda:0, seed=7, rank=0\n', 'Learning iteration 0/1\n',
                 'Mean reward: 0.5\n', 'Iteration time: 1.0s\n']
        def fake_stream(cmd, log, on_line=None, sampler=None):
            self.cmd = cmd
            run = stock.RESULTS / 'w1/logs/rsl_rl/velocity/2026-01-01_00-00-00_w1'
            run.mkdir(parents=True)
            (run / 'model_0.pt').write_bytes(b'x')
            for line in lines:
                on_line(line)
            return 0, 123
        with mock.patch.multiple(stock, need_training_image=mock.DEFAULT, stream=fake_stream,
                                 gpu_free=mock.Mock(return_value=None), docker_image=mock.Mock(return_value='sha'),
                                 tasks=mock.Mock(return_value=['Mjlab-Velocity-Flat-MicroDuck'])), \
                mock.patch('subprocess.run', return_value=mock.Mock(stdout='', returncode=0)), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            stock.main(['train', 'w1', '--task', 'Mjlab-Velocity-Flat-MicroDuck', '--envs', '32',
                        '--iterations', '1', '--seed', '7'])
        self.assertIn("今回 1 反復（最終番号 0）", output.getvalue())
        data = json.loads((stock.RESULTS / 'w1/manifest.json').read_text())
        run = data['runs'][0]
        self.assertEqual((data['task'], data['slot'], run['envs'], run['seed'], run['exit_code']),
                         ('Mjlab-Velocity-Flat-MicroDuck', 'walk', 32, 7, 0))
        self.assertEqual((run['device_reported'], run['gpu_peak_mib']), ('cuda:0', 123))
        self.assertEqual(data['checkpoints'], ['logs/rsl_rl/velocity/2026-01-01_00-00-00_w1/model_0.pt'])
        self.assertIn('microduck_rl', data['upstream'])
        joined = ' '.join(self.cmd)
        for part in ('WANDB_MODE=offline', '--agent.logger tensorboard', '--env.scene.num-envs 32',
                     'train Mjlab-Velocity-Flat-MicroDuck', '-w /robo-dev-env/workspace/'):
            self.assertIn(part, joined)
        with self.assertRaises(RuntimeError), mock.patch.multiple(
                stock, need_training_image=mock.DEFAULT, tasks=mock.Mock(return_value=['Mjlab-Velocity-Flat-MicroDuck'])):
            stock.main(['train', 'w1', '--task', 'Mjlab-Velocity-Flat-MicroDuck'])

    def test_checkpoint_choice_and_shipped_fallback(self):
        run = stock.RESULTS / 'w2/logs/rsl_rl/velocity/r1'
        run.mkdir(parents=True)
        for n in (0, 10, 2):
            (run / f'model_{n}.pt').write_bytes(b'')
        self.assertEqual(stock.checkpoint('w2').name, 'model_10.pt')
        self.assertEqual(stock.checkpoint('w2', 2).name, 'model_2.pt')
        with self.assertRaises(RuntimeError):
            stock.checkpoint('w2', 3)
        stock.SHIPPED.mkdir()
        (stock.SHIPPED / 'velstand.onnx').write_bytes(b'')
        self.assertEqual(stock.policy_file('velstand')[1], 'shipped')
        with self.assertRaises(RuntimeError):
            stock.policy_file('w2')


class Sim(unittest.TestCase):
    def test_sim_report_gate(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        report = Path(temp.name)/'sim.json'
        data = dict(policy_sha256='abc', slot='walk', accepted=True, session_exit=0,
                    recording_ok=True, motion=dict(stayed_up=True, policy_samples=dict(walk=90, sit=20, rise=10)))
        report.write_text(json.dumps(data))
        stock.check_sim_report(report, 'abc', 'walk')
        with self.assertRaises(ValueError):
            stock.check_sim_report(report, 'abc', 'sitstand')
        data['also_sitstand'] = True
        report.write_text(json.dumps(data))
        stock.check_sim_report(report, 'abc', 'sitstand')
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            stock.check_sim_report(report, 'other', 'walk')
        data['motion']['stayed_up'] = False
        report.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            stock.check_sim_report(report, 'abc', 'walk')

    def test_params_replace_one_slot(self):
        base = stock.DEV / 'config/robotd.toml'
        if not base.is_file():
            self.skipTest('no config/robotd.toml')
        text = stock.params_for('/robo-dev-env/workspace/x.onnx', 'walk', base)
        self.assertIn('walk = "/robo-dev-env/workspace/x.onnx"', text)
        self.assertEqual(text.count('walk ='), 1)
        self.assertIn('sitstand = "/robo-dev-env/dev-env/vendor/microduck-policies/alpha_sitstand.onnx"', text)
        self.assertIn('stand = "/robo-dev-env/workspace/x.onnx"', stock.params_for('/robo-dev-env/workspace/x.onnx',
                                                                                    'stand', base))

    def test_params_without_section(self):
        with tempfile.NamedTemporaryFile('w', suffix='.toml') as tmp:
            tmp.write('[other]\na = 1\n')
            tmp.flush()
            self.assertTrue(stock.params_for('/p.onnx', 'walk', Path(tmp.name)).endswith('[policy]\nwalk = "/p.onnx"\n'))

    def test_session_log(self):
        log = ('Connected to /tmp/duck-x/robotd.sock. Recording /robo-dev-env/workspace/microduck/results/recordings/r1\n'
               '\x1b[2m2026\x1b[0m INFO duck_control::policy: policy network loaded path=/robo-dev-env/workspace/a.onnx '
               'family=obs[1,65] -> actions[1,15] layout="mouth-v1" mouth="robot" recurrent=false\n'
               '[rosbag2_recorder]: Recording stopped\nMCAP /robo-dev-env/workspace/microduck/results/recordings/r1/r1_0.mcap\n')
        report = stock.parse_session(log, '/robo-dev-env/workspace/a.onnx')
        self.assertTrue(report['accepted'])
        self.assertEqual((report['loaded_layout'], report['bag']),
                         ('mouth-v1', '/robo-dev-env/workspace/microduck/results/recordings/r1'))
        refused = log + 'ERROR robotd: override will not load; falling back path=/robo-dev-env/workspace/a.onnx\n'
        self.assertFalse(stock.parse_session(refused, '/robo-dev-env/workspace/a.onnx')['accepted'])
        self.assertFalse(stock.parse_session(log, '/other.onnx')['accepted'])

    def test_container_paths(self):
        self.assertEqual(stock.container(stock.WORK / 'microduck/results/stock/a/a.onnx'),
                         '/robo-dev-env/workspace/microduck/results/stock/a/a.onnx')
        self.assertEqual(stock.local('/robo-dev-env/dev-env/config/robotd.toml'), stock.DEV / 'config/robotd.toml')
        with self.assertRaises(ValueError):
            stock.container('/etc/passwd')

    def test_verdict(self):
        def state(t, policy, vx=0., fallen=False):
            return dict(t_ns=int(t * 1e9), policy=policy, safety=dict(fallen=fallen), move=dict(applied=[vx, 0, 0]))
        states = [state(i * .02, 'sit' if i < 100 else 'walk', .2 if i >= 350 else 0.) for i in range(1000)]
        truth = [(i * .02, max(0, i - 350) * .002, 0., .07 if i < 150 else .115) for i in range(1000)]
        result = verdict.summarize(states, truth, 'walk', .2)
        self.assertTrue(result['stayed_up'])
        self.assertEqual(result['slot_samples'], 900)
        states[100]['policy'] = 'rise'
        seated = verdict.summarize(states, truth[:-1], 'sitstand')
        self.assertEqual(seated['slot_samples'], 101)
        self.assertEqual(seated['phases']['rise']['end_z_m'], .07)
        self.assertAlmostEqual(result['commanded_distance_m'], .2 * 649 * .02, places=2)
        self.assertAlmostEqual(result['walked_dx_m'], 1.298, places=2)
        fallen = [dict(s, safety=dict(fallen=i > 500)) for i, s in enumerate(states)]
        low = [(t, x, y, .03 if i > 500 else z) for i, (t, x, y, z) in enumerate(truth)]
        self.assertFalse(verdict.summarize(fallen, low, 'walk', .2)['stayed_up'])

    def test_fake_up_keeps_a_running_fake_robot(self):
        calls = []
        def run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, 'true\n' if cmd[:2] == ['docker', 'inspect'] else '', '')
        with mock.patch.object(stock, 'docker_image', return_value=True), \
                mock.patch.object(stock.subprocess, 'run', side_effect=run):
            with self.assertRaisesRegex(RuntimeError, 'すでに起動'):
                stock.fake_up(mock.Mock(port=0, rebuild=False))
        self.assertFalse([c for c in calls if c[:2] == ['docker', 'rm']], calls)


def fake_robot_unavailable():
    if stock.INSIDE and not os.environ.get('ROBOT_HOST_WORKSPACE'):
        return 'inside a container without a shared Docker host workspace'
    if not shutil.which('docker') or subprocess.run(['docker', 'info'], capture_output=True).returncode:
        return 'Docker is not available'
    for image in (stock.ROBOTD_IMAGE, stock.FAKE_IMAGE):
        if not stock.docker_image(image):
            return f'missing image {image} (duck stock fake-robot up --rebuild)'
    if not SHIPPED.is_dir() or not (stock.RL / 'src').is_dir():
        return 'Microduck sources or policies are not fetched'
    return None


@unittest.skipIf(fake_robot_unavailable(), fake_robot_unavailable())
class FakeRobotDeploy(unittest.TestCase):
    """duck stock deploy/reset over SSH against a throwaway Debian 13 board running robotd --sim."""

    @classmethod
    def setUpClass(cls):
        # Use a directory shared with the daemon for the short-lived board keys.
        host = os.environ.get('ROBOT_HOST_WORKSPACE')
        tmp = tempfile.TemporaryDirectory(dir=stock.DEV/'artifacts' if host else None)
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        # Unique per run so that two concurrent sdk/test runs never share a container or a port.
        suffix = f'{os.getpid()}-{os.urandom(3).hex()}'
        alias = f'duck-test-{suffix}' if host else None
        cls.target = 'microduck@' + (alias or '127.0.0.1')
        def bind(path):
            return str(Path(host) / path.relative_to(stock.DEV)) if host else str(path)
        patch = mock.patch.multiple(stock, host_path=bind, FAKE=f'robot-dev-duck-test-robot-{suffix}',
                                    FAKE_BODY=f'robot-dev-duck-test-body-{suffix}',
                                    FAKE_DIR=cls.root / 'fake', FAKE_ALIAS=alias,
                                    RESULTS=cls.root / 'results', WORK=cls.root)
        patch.start()
        cls.addClassCleanup(patch.stop)
        cls.addClassCleanup(stock.fake_down, None)       # runs before patch.stop, even if setup fails
        with contextlib.redirect_stdout(io.StringIO()):
            cls.port = str(stock.fake_up(mock.Mock(port=0, rebuild=False)))
        if alias:
            cls.port = '22'  # the test board's unique DNS alias on the desktop Compose network
        env = mock.patch.dict(os.environ, MICRODUCK_KEY=str(stock.FAKE_DIR / 'id_ed25519'),
                              MICRODUCK_KNOWN_HOSTS=str(stock.FAKE_DIR / 'known_hosts'), MICRODUCK_PORT=cls.port)
        env.start()
        cls.addClassCleanup(env.stop)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch('sys.stdin', io.StringIO()):
            stock.main(list(argv))
        return out.getvalue()

    def remote(self, command):
        target, port, options = stock.ssh_base(self.target, None)
        return stock.ssh(target, port, options, command, capture=True, check=False)

    def walk_path(self):
        return stock.slot_state(json.loads(self.remote('robotctl policy list --json').stdout), 'walk')['path']

    def test_deploy_then_reset(self):
        self.assertEqual(self.walk_path(), '/opt/robot/policies/current/velstand.onnx')
        out = self.run_cli('deploy', 'velstand', self.target)
        path = '/home/microduck/policies/velstand-'+stock.sha256(SHIPPED / 'velstand.onnx')+'.onnx'
        self.assertIn(path, out)
        self.assertEqual(self.walk_path(), '/opt/robot/policies/current/velstand.onnx')
        self.assertEqual(self.remote('sudo robotctl policy load walk '+path).returncode,0)
        self.assertEqual(self.walk_path(), path)
        # Upstream keeps a robot's own settings in /var/lib/robot/robotd.toml, layered over /etc/robot.
        remote = self.remote('sha256sum '+path+'; cat /var/lib/robot/robotd.toml')
        self.assertIn(stock.sha256(SHIPPED / 'velstand.onnx'), remote.stdout)
        self.assertIn(path, remote.stdout)
        self.run_cli('reset', self.target, '--slot', 'walk')
        self.assertEqual(self.walk_path(), '/opt/robot/policies/current/velstand.onnx')

    def test_file_deploy_is_not_activation(self):
        path = SHIPPED / 'velstand.onnx'
        before = self.walk_path()
        report = self.root/'checked.json'
        report.write_text(json.dumps(dict(policy_sha256=stock.sha256(path), slot='walk',
                              accepted=True, session_exit=0, recording_ok=True,
                              motion=dict(stayed_up=True, policy_samples=dict(walk=50)))))
        with mock.patch.object(stock, 'DEV', self.root):
            out = self.run_cli('deploy', 'custom', self.target, '--onnx', str(path), '--from-sim', str(report))
        self.assertIn('custom-'+stock.sha256(path)+'.onnx', out)
        self.assertEqual(self.walk_path(), before)

    def test_robotd_refuses_a_bad_shape(self):
        # Bypass the local check to show the board's own gate (robotctl -> robotd) answers too:
        # the shipped 61->14 network claiming to drive a mouth it has no output for.
        bad = (SHIPPED / 'velstand.onnx').read_bytes() + field(14, field(1, 'mouth') + field(2, 'policy'))
        with self.assertRaises(ValueError):
            stock.validate_onnx(Path(self.root / 'bad.onnx').write_bytes(bad) and self.root / 'bad.onnx')
        target, port, options = stock.ssh_base(self.target, None)
        stock.ssh(target, port, options, 'cat > bad.onnx', data=bad)
        result = self.remote('sudo -n robotctl policy load walk "$HOME/bad.onnx"')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('mouth', result.stdout + result.stderr)
        self.assertEqual(self.walk_path(), '/opt/robot/policies/current/velstand.onnx')

    def test_push_preconditions_stop_before_sending(self):
        args = stock.build_parser().parse_args(['push', self.target, '--check'])
        with mock.patch.dict(os.environ, DUCK_DEV_SECRET_KEY=str(self.root / 'missing.key')):
            checks, *_ = stock.push_checks(args, None)
        result = {label.split(' ')[0]: ok for ok, label, _ in checks}
        self.assertFalse(result['開発用署名鍵'])
        self.assertTrue(result['SSH'])
        self.assertFalse(result['機体が'])                       # x86_64, not a board
        self.assertFalse(result['開発ボード'])
        with tempfile.TemporaryDirectory() as shims:
            target, port, options = stock.ssh_base(self.target, None)
            stock.ssh_shims(Path(shims), options, port)
            hello = subprocess.run([f'{shims}/ssh', '-T', target, 'cat /etc/duck-fake-robot'],
                                   capture_output=True, text=True)
        self.assertIn('Not a Microduck', hello.stdout)


if __name__ == '__main__':
    unittest.main()

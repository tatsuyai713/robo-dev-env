"""Microduck projects without a simulator: io.yaml checks, model export to C, the app's --self-test, the CMake
template versions, training.json settings, the training launcher and the deploy plumbing.

Host python3 with numpy only. The C checks need gcc/g++ and onnx2c (built on first use by
dev-env/scripts/build-onnx2c); they are skipped when the compiler is missing. testdata/goal is a real
result of `duck train` (goal example, surrogate engine, seed 43), small enough to keep in the tree.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
sys.path[:0] = [str(HERE), str(SDK/'policy'), str(SDK/'tools')]
import duck_app_io  # noqa: E402
import duck_learning  # noqa: E402
import duck_project  # noqa: E402

FIXTURE = HERE/'testdata/goal'
EXAMPLE = SDK/'policy/duck_app/examples/goal'


def io_file(folder, inputs, outputs, extra=''):
    text = duck_app_io.io_template(True)
    for signal in ('odom', 'target', 'velocity', 'head', 'mouth', 'imu'):
        text = text.replace(f'  # {signal}:', f'  {signal}:')
    text = text.replace('inputs: []', f'inputs: [{", ".join(inputs)}]').replace('outputs: []', f'outputs: [{", ".join(outputs)}]')
    (folder/'io.yaml').write_text(text + extra)
    return folder/'io.yaml'


class IoYaml(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def check(self, inputs, outputs):
        duck_app_io.check_training(*duck_app_io.require_model(io_file(self.dir, inputs, outputs)))

    def test_example_is_valid(self):
        selected, model = duck_app_io.require_model(EXAMPLE/'io.yaml')
        duck_app_io.check_training(selected, model)
        self.assertEqual([f.text for f in model['outputs']],
                         ['velocity.linear.x', 'velocity.angular.z', 'head.data.2', 'mouth.data'])

    def test_rejects_what_training_cannot_drive(self):
        self.check(['odom.pose.pose.position.x'], ['velocity.linear.x'])
        for outputs, word in ((['head.data.2'], 'velocity'), (['velocity.linear.z'], 'linear.x'),
                              (['head.data.4'], 'head.data.0'), (['head.data'], 'head.data.0')):
            with self.subTest(outputs=outputs), self.assertRaises(ValueError) as caught:
                self.check(['odom.pose.pose.position.x'], outputs)
            self.assertIn(word, str(caught.exception))

    def test_training_starters(self):
        io_file(self.dir, ['odom.pose.pose.orientation.yaw', 'target.x'], ['velocity.angular.z', 'mouth.data'])
        changed = duck_app_io.generate_training(self.dir)
        self.assertEqual(sorted(changed), ['model.py', 'train.py'])
        model = (self.dir/'model.py').read_text()
        self.assertIn('odom_yaw = x[:, 0]', model)
        self.assertIn('return torch.stack([velocity_z, mouth_data], dim=1)', model)
        self.assertIn("run.envs('surrogate')", (self.dir/'train.py').read_text())
        self.assertIn('duck train', (self.dir/'train.py').read_text())


class Export(unittest.TestCase):
    """The trained model becomes C code that matches PyTorch, checked again by the program's --self-test."""

    @classmethod
    def setUpClass(cls):
        if not shutil.which('gcc') or not shutil.which('g++'):
            raise unittest.SkipTest('gcc and g++ are required')
        try:
            cls.converted = duck_app_io.convert(FIXTURE)
        except ValueError as error:
            if 'onnx2c' in str(error):
                raise unittest.SkipTest(str(error))
            raise

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_convert_matches_pytorch(self):
        source, hpp, reference, error, manifest = self.converted
        self.assertLess(error, duck_app_io.TOLERANCE)
        self.assertEqual(manifest['robot'], 'microduck')
        self.assertIn('#define DUCK_MODEL_REFERENCE 1', reference)
        self.assertNotRegex(reference, r'[ {,]-?\d+f')  # every literal has a decimal point or exponent

    def test_reference_header_self_test(self):
        """model_reference.hpp compiles and its check() passes against model.c (what --self-test runs)."""
        source, hpp, reference, _, _ = self.converted
        (self.dir/'model.c').write_text(source)
        (self.dir/'model.hpp').write_text(hpp)
        (self.dir/'model_reference.hpp').write_text(reference)
        (self.dir/'main.cpp').write_text('#include "model_reference.hpp"\nint main() { return model_reference::check() ? 0 : 1; }\n')
        subprocess.run(['gcc', '-c', '-O2', 'model.c', '-o', 'model.o'], cwd=self.dir, check=True)
        subprocess.run(['g++', '-std=c++17', '-O2', 'main.cpp', 'model.o', '-o', 'check'], cwd=self.dir, check=True)
        run = subprocess.run(['./check'], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('self-test: ok', run.stdout)
        # Reference outputs that the model does not produce fail the check.
        (self.dir/'model_reference.hpp').write_text(reference.replace('inline const float y[rows][model::outputs] = {\n    {',
                                                                      'inline const float y[rows][model::outputs] = {\n    {9+', 1))
        subprocess.run(['g++', '-std=c++17', '-O2', 'main.cpp', 'model.o', '-o', 'check'], cwd=self.dir, check=True)
        run = subprocess.run(['./check'], cwd=self.dir, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1, run.stdout)
        self.assertIn('self-test: FAILED', run.stdout)

    def test_export_app_and_verify(self):
        info = duck_app_io.export_app(FIXTURE, self.dir, out=lambda _: None)
        for name in ('model.c', 'model.hpp', 'model_reference.hpp', 'model.json', 'io.yaml', 'CMakeLists.txt',
                     'main.cpp', 'node.hpp', 'policy.hpp', 'app.hpp', 'signals.cmake'):
            self.assertTrue((self.dir/name).is_file(), name)
        self.assertIn('target', info['topics'] if isinstance(info['topics'], dict) else str(info['topics']))
        record = duck_app_io.verify_app(self.dir)
        self.assertEqual(record['training'], 'goal')
        main = (self.dir/'main.cpp').read_text()
        self.assertIn('--self-test', main)
        self.assertIn('DUCK_NAMESPACE', main)
        self.assertNotIn('MICRODUCK_SOCKET', main + (self.dir/'node.hpp').read_text())  # bridge topics only
        policy = (self.dir/'policy.hpp').read_text()
        self.assertIn('out.head.data.resize(4);', policy)  # duck_bridge takes cmd_head with 4 values only
        with open(self.dir/'model.c', 'a') as f:
            f.write('\n// edited\n')
        with self.assertRaises(ValueError):
            duck_app_io.verify_app(self.dir)

    def test_tampered_result_is_refused(self):
        copy = self.dir/'goal'
        shutil.copytree(FIXTURE, copy)
        duck_learning.load(copy)
        with open(copy/'model.onnx', 'ab') as f:
            f.write(b'x')
        for check in (duck_learning.load, duck_app_io.convert):
            with self.subTest(check=check.__name__), self.assertRaises(ValueError):
                check(copy)

    def test_manifest_records_the_run(self):
        manifest = json.loads((FIXTURE/'manifest.json').read_text())
        for field in ('engine', 'device', 'requested_device', 'device_reason', 'gpu', 'simulation', 'train_seconds',
                      'wall_seconds', 'train_env_steps', 'evaluation', 'sources', 'files'):
            self.assertIn(field, manifest)
        # The fixture predates the per-engine throughput; such manifests keep their one blended rate.
        self.assertTrue('throughput' in manifest or 'env_steps_per_second' in manifest)
        self.assertEqual(sorted(manifest['sources']), ['io.yaml', 'model.py', 'train.py'])


class CMakeTemplate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_states_and_migration(self):
        self.assertEqual(duck_app_io.cmake_state(self.dir)[0], 'missing')
        shutil.copy(duck_app_io.TEMPLATE/'CMakeLists.txt', self.dir)
        self.assertEqual(duck_app_io.cmake_state(self.dir)[0], 'current')
        (self.dir/'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.22)\nproject(mine)\n')
        self.assertEqual(duck_app_io.cmake_state(self.dir)[0], 'manual')
        out = []
        self.assertFalse(duck_app_io.migrate_cmake(self.dir, out=out.append))
        self.assertIn('--replace', out[-1])
        self.assertTrue(duck_app_io.migrate_cmake(self.dir, replace=True, out=out.append))
        self.assertEqual(duck_app_io.cmake_state(self.dir)[0], 'current')
        self.assertIn('project(mine)', next(self.dir.glob('CMakeLists.txt.bak*')).read_text())


class Settings(unittest.TestCase):
    def test_randomization(self):
        self.assertIsNone(duck_learning.randomization(None))
        self.assertIsNone(duck_learning.randomization({}))
        checked = duck_learning.randomization(dict(observation_noise=0.02, command_delay=[0, 2], response_gain=[0.9, 1.1],
                                                   deadband=1.1, push=dict(speed=[0.1, 0.2]),
                                                   odometry_scale=[1.0, 1.1]), inputs=5)
        self.assertEqual(checked['deadband'], [1.1, 1.1])
        self.assertEqual(checked['push']['interval'], 3.0)
        for bad in (dict(noise=1), dict(command_delay=[2, 1]), dict(command_delay=0.5), dict(observation_noise=[1, 2]),
                    dict(push=dict(speed=[0.1, 3])), dict(odometry_scale=[0.1, 1]), 'yes'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                duck_learning.randomization(bad, inputs=5)

    def test_device_choice(self):
        choose = duck_learning.choose_device
        self.assertEqual(choose('cpu', 'mujoco', 4096, True)[0], 'cpu')
        self.assertEqual(choose('gpu', 'mujoco', 1, True)[0], 'gpu')
        self.assertEqual(choose('gpu', 'mujoco', 1, False)[0], 'cpu')  # falls back, with a reason
        self.assertIn('CPU', choose('gpu', 'mujoco', 1, False)[1])
        self.assertEqual(choose('auto', 'mujoco', 384, True)[0], 'gpu')
        self.assertEqual(choose('auto', 'mujoco', 16, True)[0], 'cpu')
        self.assertEqual(choose('auto', 'surrogate', 768, True)[0], 'cpu')
        self.assertEqual(choose('auto', 'surrogate', 768, False)[0], 'cpu')

    def test_device_boundaries_and_explicit_override(self):
        choose = duck_learning.choose_device
        for engine, limit in [('mujoco', 128), ('surrogate', 8192)]:
            self.assertEqual(choose('auto', engine, limit - 1, True)[0], 'cpu')
            self.assertEqual(choose('auto', engine, limit, True)[0], 'gpu')
            self.assertEqual(choose('auto', engine, limit, False)[0], 'cpu')
            self.assertEqual(choose('gpu', engine, limit - 1, True)[0], 'gpu')
            self.assertEqual(choose('cpu', engine, limit, True)[0], 'cpu')

    def test_surrogate_fit_is_recorded(self):
        fitted = json.loads((HERE/'surrogate.json').read_text())
        self.assertEqual(fitted['summary']['steps'], 42)
        self.assertLess(fitted['summary']['mean_rms_position_error'], 0.1)  # m, against robotd SIM measurements

    def test_pass_criteria(self):
        self.assertIsNone(duck_project.check_criteria({'min': {'success_rate': 0.9}}))
        self.assertIsNotNone(duck_project.check_criteria({'min': {'success_rate': True}}))
        self.assertEqual(duck_project.judge({'success_rate': 0.95}, {'min': {'success_rate': 0.9}}), [])
        self.assertEqual(len(duck_project.judge({'success_rate': 0.5}, {'min': {'success_rate': 0.9}})), 1)
        self.assertEqual(len(duck_project.judge(None, {'min': {'success_rate': 0.9}})), 1)


class Launcher(unittest.TestCase):
    def test_interrupted_output_and_waiting_writer(self):
        parser = mock.Mock()
        parser.error.side_effect = ValueError
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(duck_project, 'ART', Path(tmp)):
            final = Path(tmp)/'goal'
            with self.assertRaises(SystemExit):
                with duck_project.training_output(final, parser) as run:
                    run.mkdir()
                    (run/'metrics.jsonl').touch()
                    raise SystemExit(137)
            self.assertFalse(run.parent.exists())
            self.assertFalse(final.exists())
            with duck_project.training_output(final, parser) as run:
                run.mkdir()
                (run/'manifest.json').touch()
                self.assertFalse(final.exists())
            with self.assertRaises(ValueError):
                with duck_project.training_output(final, parser):
                    self.fail('A waiting trainer must not overwrite the completed result')
            self.assertTrue((final/'manifest.json').is_file())

    def test_train_command(self):
        with mock.patch.object(duck_project, 'folder_of', return_value=duck_project.WORK/'microduck/training/g'):
            cmd = duck_project.train_command('g', duck_project.RESULTS/'g',
                                             dict(engine='surrogate', seed=3, parallel=64, device='cpu'), gpu=False)
        self.assertNotIn('--gpus', cmd)
        self.assertIn(duck_project.IMAGE, cmd)
        tail = cmd[cmd.index(duck_project.IMAGE):]
        self.assertIn('/robo-dev-env/workspace/microduck/training/g', tail)
        self.assertEqual(tail[-8:], ['--engine', 'surrogate', '--seed', '3', '--parallel', '64', '--device', 'cpu'])
        self.assertTrue(cmd[cmd.index('--name') + 1].startswith('robot-dev-duck-train-g-'))  # one per run
        with mock.patch.object(duck_project, 'folder_of', return_value=duck_project.WORK/'microduck/training/g'):
            self.assertIn('--gpus', duck_project.train_command('g', duck_project.RESULTS/'g',
                                                               dict(engine='mujoco', seed=3, parallel=64, device='gpu'), True))
        # The driver's JIT cache of Warp's kernels lives under dev-env/artifacts, so later runs start sooner.
        self.assertIn('CUDA_CACHE_PATH=/robo-dev-env/dev-env/artifacts/microduck-training-cache/cuda', cmd)

    def test_ppo_launch(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(duck_project, 'TRAINING', Path(tmp)), \
                mock.patch.object(duck_project.cfg, 'read', return_value={}):
            duck_project.route(['project', 'new', 'ppotest', '--training', '--algorithm', 'ppo'], None)
            folder = Path(tmp)/'ppotest'
            self.assertEqual(duck_project.spec_of('ppotest')['model'], 'compact')
            self.assertIn('HIDDEN = 8', (folder/'model.py').read_text())
            self.assertIn('from duck_ppo import train', (folder/'train.py').read_text())
            self.assertEqual((folder/'io.yaml').read_bytes(), (EXAMPLE/'io.yaml').read_bytes())
            parser = mock.Mock()
            parser.error.side_effect = ValueError
            for engine in ('isaac', 'mujoco'):
                args = argparse.Namespace(engine=engine, iterations=4)
                settings, _ = duck_project.settings_of('ppotest', args, parser)
                self.assertEqual(settings['iterations'], 4)
                with mock.patch.object(duck_project, 'folder_of', return_value=duck_project.WORK/'microduck/training/g'):
                    cmd = duck_project.train_command('g', duck_project.RESULTS/'.g-test/output', settings, True)
                self.assertEqual(cmd[-2:], ['--iterations', '4'])
                self.assertEqual(any('PYTHONPATH=' in arg for arg in cmd), engine == 'mujoco')
            for args in (argparse.Namespace(engine='surrogate'), argparse.Namespace(iterations=0)):
                with self.assertRaises(ValueError):
                    duck_project.settings_of('ppotest', args, parser)

    def test_wide_ppo_model(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(duck_project, 'TRAINING', Path(tmp)):
            args = ['project', 'new', 'wideppo', '--training', '--algorithm', 'ppo', '--model', 'wide']
            duck_project.route(args, None)
            self.assertEqual(duck_project.spec_of('wideppo')['model'], 'wide')
            path = Path(tmp)/'wideppo/model.py'
            self.assertIn('torch.nn.Linear(128, 128)', path.read_text())
            self.assertIn('torch.nn.Linear(128, 3)', path.read_text())
            edited = path.read_text().replace('128', '96')
            path.write_text(edited)
            duck_project.route(['project', 'generate', 'wideppo'], None)
            self.assertEqual(path.read_text(), edited)
            with self.assertRaises(SystemExit):
                duck_project.route([*args[:-1], 'compact'], None)
            with self.assertRaises(SystemExit):
                duck_project.route(['project', 'new', 'notppo', '--training', '--model', 'wide'], None)
            self.assertFalse((Path(tmp)/'notppo').exists())

    def test_wide_steering_and_stop(self):
        import runpy
        try:
            import torch
        except ImportError:
            self.skipTest('PyTorch is required for the actor test')
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(duck_project, 'TRAINING', Path(tmp)):
            duck_project.route(['project', 'new', 'steer', '--training', '--algorithm', 'ppo', '--model', 'wide'], None)
            model = runpy.run_path(str(Path(tmp)/'steer/model.py'))['Model']()
            # Even the largest learned correction cannot reverse a large heading error.
            with torch.no_grad():
                obs = torch.tensor([[0., 0., 0., .5, .3], [0., 0., 0., .5, -.3], [0., 0., 0., .05, 0.]])
                for bias in (-100., 100.):
                    model.out.bias[1] = bias
                    commands = model(obs)
                    self.assertGreater(commands[0, 1].item(), 0.)
                    self.assertLess(commands[1, 1].item(), 0.)
                    self.assertEqual(commands[2, :2].tolist(), [0., 0.])

    def test_isaac_project(self):
        self.assertEqual(duck_learning.choose_device('auto', 'isaac', 8, True)[0], 'gpu')
        self.assertEqual(duck_learning.choose_device('cpu', 'isaac', 8, True)[0], 'cpu')
        with mock.patch.object(duck_project, 'folder_of', return_value=duck_project.WORK/'microduck/training/g'):
            cmd = duck_project.train_command('g', duck_project.RESULTS/'.g-test/output',
                                             dict(engine='isaac', seed=3, parallel=64, device='gpu'), True)
        self.assertIn('/sdk/sim/learning/microduck/isaac_train.py', cmd)
        self.assertIn('/robo-dev-env/workspace/microduck/training/g', cmd)
        self.assertIn('/result/output', cmd)
        self.assertIn('isaac', cmd)
        self.assertNotIn(duck_project.IMAGE, cmd)

    def test_throughput_per_engine(self):
        """One line per engine, never a rate blended over the surrogate and the physics."""
        manifest = {'throughput': {
            'surrogate': dict(env_steps=1200000, settle_steps=0, step_seconds=1.5, env_steps_per_second=800000,
                              devices=['cpu'], counts=[384]),
            'mujoco': dict(env_steps=300000, settle_steps=1000, step_seconds=60.0, env_steps_per_second=5000,
                           devices=['cpu'], counts=[64, 128]),
            'isaac': dict(env_steps=0, settle_steps=0, step_seconds=0.0, env_steps_per_second=None,
                          devices=[], counts=[])}}
        lines = duck_project.throughput_lines(manifest)
        self.assertEqual(len(lines), 2)
        self.assertIn('surrogate: 800,000 env-steps/s', lines[0])
        self.assertIn('mujoco: 5,000 env-steps/s（CPU、64・128 匹', lines[1])
        self.assertEqual(duck_project.throughput_lines({'env_steps_per_second': 1}), [])  # an older manifest

    def test_node_unit_script(self):
        script = duck_project.node_script()
        self.assertNotIn('# INSERT_PEER', script)
        self.assertIn('bridge=microduck-bridge.service', script)
        for line in ('After=$bridge', 'Wants=$bridge', 'PartOf=$bridge'):  # ordered after the bridge, stops with it
            self.assertIn(line, script)
        self.assertIn('unset MICRODUCK_SOCKET MICRODUCK_BACKEND', script)
        self.assertIn('--self-test', script)
        run = subprocess.run(['sh', '-n', '-c', script], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_bundle_script_names(self):
        text = (SDK/'tools/duck-bridge-bundle').read_text()
        self.assertIn('name=${4:-duck_bridge}', text)  # duck_bridge keeps its name, an app node passes its own


@unittest.skipUnless(os.environ.get('DUCK_DOCKER_TESTS') == '1' and shutil.which('docker'),
                     'set DUCK_DOCKER_TESTS=1 to build the app with Docker (x86_64 and aarch64, about a minute)')
class DockerBuild(unittest.TestCase):
    """One source, two programs: the SIM build runs its --self-test as a CTest, the robot build is aarch64."""

    def test_sil_and_yocto(self):
        key = f'selftest{os.getpid()}'
        folder = duck_project.ROOT/key
        folder.mkdir(parents=True)
        binaries = [duck_project.ART/'bin/yocto/x86_64'/f'simapp_{key}', duck_project.ART/'bin/lwrcl/zenoh'/f'app_{key}']
        self.addCleanup(shutil.rmtree, folder, True)
        for path in binaries:
            self.addCleanup(lambda p=path: p.unlink(missing_ok=True))
        duck_app_io.export_app(FIXTURE, folder, out=lambda _: None)
        sil = subprocess.run([SDK/'build', folder, '--target', 'sil', '--', f'-DDUCK_NAME=simapp_{key}'],
                             capture_output=True, text=True)
        self.assertEqual(sil.returncode, 0, sil.stdout[-3000:] + sil.stderr[-3000:])
        self.assertIn('100% tests passed', sil.stdout)  # ctest: self_test
        run = subprocess.run([binaries[0], '--self-test'], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('self-test: ok', run.stdout)
        yocto = subprocess.run([SDK/'build', folder, '--target', 'yocto', '--backend', 'zenoh', '--',
                                f'-DDUCK_NAME=app_{key}'], capture_output=True, text=True)
        self.assertEqual(yocto.returncode, 0, yocto.stdout[-3000:] + yocto.stderr[-3000:])
        header = binaries[1].read_bytes()[:20]
        self.assertEqual((header[:6], header[18:20]), (b'\x7fELF\x02\x01', b'\xb7\x00'))  # AArch64


if __name__ == '__main__':
    unittest.main()

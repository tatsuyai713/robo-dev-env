"""Check both project launchers in a private tree, without Docker or a device."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class AppCommands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = Path(__file__).resolve().parents[1]
        for name in ['s1', 'duck', 'microduck', 'tools/s1-project', 'tools/s1_sim_units.py', 'tools/duck_sim_units.py', 'tools/duck-peer', 'tools/duck_peers.py', 'tools/duck-unit', 'tools/s1_project_device.py', 'tools/robot_config.py', 'policy/signal_io.py', 'policy/signals.yaml', 'policy/s1_lwrcl/io.yaml', 'sim/learning/s1/train.py', 'sim/learning/s1/model_io.py', 'tools/robot-completion.bash']:
            dest = self.root/'sdk'/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source/name, dest)
        for name in ['sdk/robot/s1/template', 'samples/microduck-app', 'sdk/sim/learning/s1/packages']:
            shutil.copytree(source.parent/name, self.root/name)
        for name in ['build', 'tools/s1-policy', 'tools/s1-session-app', '../dev-env/scripts/run-dev', 'learn']:
            path = self.root/'sdk'/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('#!/bin/sh\necho "$@"\n')
            path.chmod(0o755)

    def cli(self, tool, *args, ok=True):
        result = subprocess.run([self.root/'sdk'/tool, *args], cwd=self.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def test_sim_reset_is_scoped(self):
        art = self.root/'dev-env/artifacts'
        work = '../../workspace/'
        results = work+'s1/results/'
        removed = ['s1-sim/demo/host/app','s1-sim-services/driver.log',
                   results+'recordings/s1-sim-20261215-022345-1234/test.mcap',
                   results+'sessions/demo/sim-20261215-022345-567890/test.mcap',
                   results+'training/demo/sim-20261215-022345-567890/test.mcap']
        preserved = [results+'training/demo/model.json',work+'s1/app/demo/main.cpp',work+'settings/s1-pair/demo/key',
                     results+'recordings/s1-real-20261215-022345-1234/test.mcap',
                     results+'sessions/demo/bench-20261215-022345-567890/test.mcap',
                     results+'training/demo/policy.npy',results+'training/demo/bench-20261215-022345-567890/test.mcap']
        for item in removed + preserved:
            path = art/item
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text('test')
        for robot in ('s1-sim','microduck'):
            cache = art/'cmake'/('a'*16 if robot=='s1-sim' else 'b'*16)/'sil-zenoh/CMakeCache.txt'
            cache.parent.mkdir(parents=True)
            cache.write_text(f'CMAKE_INSTALL_PREFIX:PATH=/artifacts/{robot}/demo/host\n')
            (removed if robot=='s1-sim' else preserved).append(str(cache.relative_to(art)))
        cmd = [self.root/'sdk/s1','sim','reset']
        self.assertIn('s1-sim-services',self.cli('s1','sim','reset','--dry-run'))
        for answer in ('','yes','Yes'):
            subprocess.run(cmd,input=answer+'\n',text=True,check=True,capture_output=True)
            for item in removed:
                self.assertEqual((art/item).exists(),answer!='Yes')
            for item in preserved:
                self.assertTrue((art/item).is_file())

    def test_duck_sim_deployment(self):
        self.cli('duck', 'project', 'new', 'localtest')
        state = self.root/'dev-env/artifacts/duck-sim-services'
        folder = state/'projects/localtest/current'
        (folder/'bin').mkdir(parents=True)
        (folder/'lib').mkdir()
        app = folder/'bin/simapp_localtest'
        app.write_bytes(b'original')
        app.chmod(0o700)
        (folder/'lib/sha256').write_text(hashlib.sha256(app.read_bytes()).hexdigest())
        self.cli('duck', 'project', 'check', 'localtest', '--sim')
        self.cli('duck', 'project', 'start', 'localtest', 'user@host', '--sim', ok=False)
        self.cli('duck', 'project', 'run', 'localtest', '--sim', ok=False)
        app.write_bytes(b'changed')
        self.cli('duck', 'project', 'check', 'localtest', '--sim', ok=False)
        self.assertIn('duck-sim-services',self.cli('duck','sim','reset','--dry-run'))
        self.assertTrue(app.exists())
        self.assertIn('restart',self.cli('duck','project','--help'))
        self.assertIn('stage',self.cli('duck','--help'))

    def test_s1_sim_check_and_logs(self):
        folder = self.root/'dev-env/artifacts/s1-sim-services/projects/localtest'
        (folder/'current/bin').mkdir(parents=True)
        (folder/'current/lib').mkdir()
        app = folder/'current/bin/app'
        app.write_bytes(b'original')
        (folder/'current/sha256.json').write_text(json.dumps({'bin/app':hashlib.sha256(b'original').hexdigest()}))
        (folder/'app.log').write_text('one\ntwo\n')
        self.assertIn('localtest SHA256 OK',self.cli('s1','project','check','localtest','--sim'))
        self.assertEqual(self.cli('s1','project','logs','localtest','-n','1','--sim'),'two\n')
        self.cli('s1','project','logs','localtest','-n','501','--sim',ok=False)
        app.write_bytes(b'changed')
        self.cli('s1','project','check','localtest','--sim',ok=False)

    def test_duck_ssh_target(self):
        import os
        import runpy
        import sys
        from unittest.mock import patch
        self.cli('duck', 'shell', ok=False)
        self.cli('duck', 'select', 'invalid', ok=False)
        self.cli('duck', 'select', 'user@robot.local')
        entry = self.root/'sdk/duck'
        with patch.object(sys, 'path', sys.path.copy()), patch.object(sys, 'dont_write_bytecode', True):
            cli = runpy.run_path(str(entry))['main']
        with patch.dict(os.environ, MICRODUCK_KEY=str(entry), MICRODUCK_KNOWN_HOSTS=str(entry),
                        MICRODUCK_PORT='2202'), patch('os.execvp') as execute, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(sys.stdout, 'isatty', return_value=True):
            with patch('subprocess.run') as run:
                cli(['monitor', '--hz', '5', '--json'])
                self.assertEqual(run.call_args.args[0][-1], 'robotctl monitor --hz 5 --json')
                cli(['logs', 'robotd', '--lines', '20'])
                self.assertEqual(run.call_args.args[0][-1], 'robotctl logs robotd --lines 20')
                run.side_effect = subprocess.CalledProcessError(1, 'ssh')
                with self.assertRaises(subprocess.CalledProcessError):
                    cli(['setup', 'user@bad'])
            self.assertEqual(self.cli('duck', 'id').strip(), 'user@robot.local')
            for extra, target in [([], 'user@robot.local'), (['user@other'], 'user@other'), ([], 'user@robot.local')]:
                cli(['shell', *extra])
                cmd = execute.call_args.args[1]
                self.assertEqual(cmd[-1], target)
                self.assertIn('StrictHostKeyChecking=yes', cmd)
                self.assertEqual(cmd[cmd.index('-p') + 1], '2202')

    def test_project_cycle(self):
        for tool, folder, entry in [('duck', 'microduck/app', 'src/behavior.cpp'),
                                     ('s1', 's1/app', 'main.cpp')]:
            with self.subTest(tool=tool):
                self.cli(tool, 'project', 'new', 'myapp')
                path = self.root/'workspace'/folder/'myapp'/entry
                self.assertTrue(path.is_file())
                path.write_text('my edits')
                self.cli(tool, 'project', 'new', 'app', 'myapp', ok=False)
                self.assertEqual(path.read_text(), 'my edits')
                self.assertIn('myapp app', self.cli(tool, 'project', 'list'))
                output = self.cli(tool, 'sim', 'myapp', '--live')
                if tool == 'duck':
                    self.assertIn('--target sil -- -DDUCK_NAME=simapp_myapp', output)
                    self.assertIn('robotd --program simapp_myapp --backend robotd', output)
                else:
                    self.assertIn('workspace/s1/app/myapp --live --sim', output)
                self.assertNotIn('--hardware', output)

    def test_s1_tab_completion(self):
        script = '''
source sdk/tools/robot-completion.bash
COMP_WORDS=(s1 "$@")
COMP_CWORD=$#
_robot_sdk_complete
printf '%s ' "${COMPREPLY[@]}"
'''
        for prefix, expected in [('lis', 'list'), ('set', 'setup'), ('list --u', '--usb'),
                                 ('calib sav', 'save'), ('calib start --he', '--headless'),
                                 ('calib on --size 6', '640x360'), ('project b', 'build'),
                                 ('lichtblick re', 'real record'), ('lichtblick rea', 'real'), ('usb a', 'auto'), ('res', 'restore'),
                                 ('rec', 'record'), ('record --s', '--sim --seconds'), ('live --s', '--sim'),
                                 ('project ch', 'check'), ('project logs myapp --l', '--lines')]:
            with self.subTest(prefix=prefix):
                result = subprocess.check_output(['bash', '-c', script, 'bash', *prefix.split()],
                                                 cwd=self.root, text=True)
                self.assertEqual(result.strip(), expected)

    def test_training_and_app_names(self):
        for tool in ('s1', 'duck'):
            self.cli(tool, 'project', 'new', 'mytrain', '--training')
            self.cli(tool, 'project', 'new', 'myapp')
            self.assertEqual(self.cli(tool, 'project', 'list', '--app').strip(), 'myapp app')
            names = self.cli(tool, 'project', 'list', '--training')
            self.assertIn('mytrain training', names)
            self.assertNotIn('myapp', names)
            self.assertIn('io.yaml' if tool == 'duck' else 'training', self.cli(tool, 'project', 'info', 'mytrain'))
            self.assertIn('mytrain training', self.cli(tool, 'project', 'list'))
            self.cli(tool, 'training', 'info', 'myapp', ok=False)
            self.cli(tool, 'training', 'build', 'mytrain', ok=False)
            self.cli(tool, 'project', 'build', 'mytrain', ok=False)
            self.cli(tool, 'train', 'myapp', ok=False)
            for args, expected in [('project build my', 'myapp'), ('train my', 'mytrain'),
                                   ('config set sim.engine i', 'isaac'), ('project new mytrain --tr', '--training'), ('tra', 'train')]:
                script = ('source sdk/tools/robot-completion.bash; COMP_WORDS=(sdk/' + tool + ' ' + args +
                          '); COMP_CWORD=$((' + str(len(args.split())) + ')); _robot_sdk_complete; echo "${COMPREPLY[*]}"')
                self.assertEqual(subprocess.check_output(['bash', '-c', script], cwd=self.root, text=True).strip(), expected)

    def test_project_action_first(self):
        for tool in ('s1', 'duck'):
            self.cli(tool, 'project', 'new', 'myapp')
            result = self.cli(tool, 'project', 'build', 'myapp', '--sim')
            self.assertIn('sim-build myapp' if tool == 's1' else '-DDUCK_NAME=simapp_myapp', result)
            self.assertNotIn('sim-test', result)
            self.cli(tool, 'project', 'build', '../bad', ok=False)
            self.cli(tool, 'project', 'new', 'training', ok=False)
        self.assertIn('sim-deploy myapp', self.cli('s1', 'project', 'deploy', 'myapp', '--sim'))
        self.cli('s1', 'project', 'run', 'myapp', '--sim', '--live', ok=False)
        self.cli('s1', 'bench', 'myapp', ok=False)
        self.cli('s1', 'bench', 'myapp','--raised','--x','0.1',ok=False)
        self.cli('s1', 'sim', 'myapp','--x','0.1',ok=False)
        self.assertIn('workspace/s1/app/myapp --live --raised', self.cli('s1','bench','myapp','--raised','--live'))
        self.assertIn('sim-build myapp', self.cli('s1', 'myapp', 'build', '--sim'))
        self.cli('s1', 'project', 'build', 'smooth-01', ok=False)
        self.cli('s1', 'project', 'run', 'myapp', '--engine', 'isaac', ok=False)

    def test_refuse_invalid_input(self):
        for tool in ('duck', 's1'):
            self.cli(tool, 'project', 'new', 'app', '../bad', ok=False)
            self.cli(tool, 'sim', 'missing', ok=False)
            self.cli(tool, 'sim', 'missing', '--hardware', ok=False)

    def test_signal_catalogs(self):
        self.assertEqual(self.cli('duck', 'io').strip(), 'io microduck')
        self.assertEqual(self.cli('s1', 'io').strip(), 'io s1')
        self.assertEqual(self.cli('duck', 'learn', 'build', 'test1').strip(), 'build microduck test1')

    def test_config_precedence(self):
        self.cli('duck', 'project', 'new', 'training', 'gait')
        io = self.root/'workspace/microduck/training/gait/io.yaml'
        self.assertTrue(io.is_file())
        self.assertIn('--io ' + str(io), self.cli('duck', 'train', 'gait'))
        self.cli('duck', 'config', 'set', 'train.seed', '88')
        self.cli('duck', 'config', 'set', 'train.engine', 'Isaac')
        self.assertIn('train microduck gait --engine isaac --seed 88', self.cli('duck', 'train', 'gait'))
        self.assertIn('--engine mujoco --seed 0', self.cli('duck', 'train', 'gait', '--seed', '0', '--engine', 'mujoco'))
        self.assertEqual(self.cli('s1', 'config', 'get', 'train.seed').strip(), '43')
        self.cli('duck', 'config', 'reset', 'train.seed')
        self.assertIn('--engine isaac --seed 43', self.cli('duck', 'train', 'gait'))
        self.cli('duck', 'config', 'reset')
        self.assertIn('--engine mujoco --seed 43', self.cli('duck', 'train', 'gait'))

    def test_sim_defaults(self):
        self.cli('s1', 'project', 'new', 'app', 'demoapp')
        self.cli('s1', 'config', 'set', 'sim.live', 'true')
        self.assertIn('--live', self.cli('s1', 'sim', 'demoapp'))
        self.assertNotIn('--live', self.cli('s1', 'sim', 'demoapp', '--no-live'))
        for key, val in [('sim.live', 'maybe'), ('sim.engine', 'real'), ('train.seed', '-1'),
                         ('train.physics_generations', '0'), ('unknown', '1')]:
            self.cli('s1', 'config', 'set', key, val, ok=False)
        self.assertEqual(self.cli('s1', 'config', 'get', 'sim.live').strip(), 'true')

    def test_named_motion_package(self):
        self.assertIn('train smooth-01', self.cli('s1', 'train', 'smooth-01'))
        self.cli('s1', 'project', 'new', 'another', '--training', '--from', 'smooth-01')
        self.assertIn('train another', self.cli('s1', 'train', 'another'))
        for filename in ('main.cpp','CMakeLists.txt'):
            self.assertTrue((self.root/'workspace/s1/training/another'/filename).is_file())
        self.cli('s1', 'train', 'another', '--engine', 'isaac', ok=False)
        self.cli('s1', 'sim', 'another', ok=False)

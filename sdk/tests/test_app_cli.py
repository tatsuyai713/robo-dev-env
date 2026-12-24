"""Check both project launchers in a private tree, without Docker or a device."""
import hashlib
import json
from pathlib import Path
import re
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
        for name in ['s1', 'duck', 'microduck', 'tools/s1-project', 'tools/s1_world_options.py', 'robot/s1/ros2/s1_ros2/s1_ros2/scene.py', 'tools/s1_sim_units.py', 'tools/duck_sim_units.py', 'tools/duck-peer', 'tools/duck_peers.py', 'tools/duck-unit', 'tools/s1_project_device.py', 'tools/robot_config.py', 'policy/signal_io.py', 'policy/app_io.py', 'policy/signals.yaml', 'policy/s1_lwrcl/io.yaml', 'sim/learning/s1/train.py', 'sim/learning/s1/model_io.py', 'tools/robot-completion.bash',
                     'tools/duck_project.py', 'tools/duck_sim_output.py', 'tools/duck_workflow.py', 'tools/build_caches.py', 'tools/cli_guard.py', 'tools/duck-node-unit', 'tools/duck-bridge-bundle', 'policy/duck_app_io.py', 'policy/onnx_c.py',
                     'sim/learning/microduck/duck_learning.py', 'sim/learning/microduck/control.py']:
            dest = self.root/'sdk'/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source/name, dest)
        for name in ['sdk/robot/s1/template', 'sdk/policy/s1_app', 'sdk/policy/duck_app', 'samples/microduck-app',
                     'sdk/sim/learning/s1/packages']:
            shutil.copytree(source.parent/name, self.root/name)
        for name in ['build', 'tools/s1-policy', 'tools/s1-session-app', '../dev-env/scripts/run-dev', 'learn']:
            path = self.root/'sdk'/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('#!/bin/sh\necho "$@"\n')
            path.chmod(0o755)
        # A duck SIM session ends with the path of its recording; duck sim fails without one.
        (self.root/'dev-env/scripts/run-dev').write_text(
            '#!/bin/sh\necho "$@"\ncase "$*" in *robotd*) echo "MCAP /recordings/stand-in.mcap";; esac\n')
        # A reachable stand-in Docker daemon: the CLIs check the daemon before builds (no Docker needed here).
        stub = self.root/'bin'
        stub.mkdir()
        (stub/'docker').write_text('#!/bin/sh\nexit 0\n')
        (stub/'docker').chmod(0o755)
        import os
        from unittest.mock import patch
        path = patch.dict(os.environ, PATH=f'{stub}:{os.environ["PATH"]}', DUCK_ID='')
        path.start()
        self.addCleanup(path.stop)

    def cli(self, tool, *args, ok=True):
        result = subprocess.run([self.root/'sdk'/tool, *args], cwd=self.root,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout

    def test_s1_evaluate_inherits_engine(self):
        import os
        from unittest.mock import patch
        shutil.copy2(self.root/'sdk/build', self.root/'dev-env/scripts/workspace')
        result = self.root/'workspace/s1/results/training/pilot'
        result.mkdir(parents=True)
        (result/'model.onnx').write_bytes(b'model')
        (result/'manifest.json').write_text(json.dumps(dict(engine='isaac')))
        with patch.dict(os.environ, ACCEPT_EULA=''):
            proc = subprocess.run([self.root/'sdk/s1', 'evaluate', 'pilot', '--episodes', '1'],
                                  cwd=self.root, capture_output=True, text=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('ACCEPT_EULA', proc.stderr)
            self.cli('s1', 'evaluate', 'pilot', '--engine', 'mujoco')
            self.cli('s1', 'config', 'set', 'sim.engine', 'mujoco')
            self.cli('s1', 'evaluate', 'pilot')

    def test_duck_isaac_requires_policy(self):
        import os
        from unittest.mock import patch
        self.cli('duck', 'project', 'new', 'pilot', '--training', '--example', 'goal')
        usd = self.root/'dev-env/artifacts/isaac/microduck/microduck.usd'
        usd.parent.mkdir(parents=True)
        usd.write_text('USD')
        with patch.dict(os.environ, ACCEPT_EULA='Y'):
            result = subprocess.run([self.root/'sdk/duck', 'train', 'pilot', '--engine', 'isaac'],
                                    cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('velstand.onnx', result.stderr)

    def test_sim_commands_never_dispatch_to_adb(self):
        for order in (('--sim', 'unknown'), ('unknown', '--sim'), ('unknown', '--typo')):
            result = subprocess.run([self.root/'sdk/s1', 'deploy', *order],
                                    cwd=self.root, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn('usage: s1 deploy', result.stderr)
            self.assertNotIn('s1-adb', result.stderr)
        self.assertEqual(self.cli('s1', 'help', 'evaluate'), self.cli('s1', 'evaluate', '--help'))

    def test_s1_ppo_wide(self):
        new = ('s1', 'project', 'new', 'widepolicy', '--training')
        self.cli(*new, '--model', 'wide', ok=False)
        self.cli(*new, '--example', 'goal', '--model', 'compact', ok=False)
        self.cli(*new, '--algorithm', 'ppo', '--model', 'wide')
        folder = self.root/'workspace/s1/training/widepolicy'
        self.assertEqual(json.loads((folder/'project.json').read_text())['model'], 'wide')
        model = folder/'model.py'
        self.assertIn('HIDDEN = (128, 64)', model.read_text())
        model.write_text(model.read_text().replace('(128, 64)', '(128, 32)'))
        self.cli('s1', 'project', 'generate', 'widepolicy')
        self.cli(*new, '--algorithm', 'ppo', '--model', 'compact', ok=False)
        self.assertIn('HIDDEN = (128, 32)', model.read_text())

    def test_s1_ppo_project(self):
        self.cli('s1', 'project', 'new', 'pilot', '--training', '--algorithm', 'ppo')
        folder = self.root/'workspace/s1/training/pilot'
        self.assertEqual(json.loads((folder/'training.json').read_text())['iterations'], 50)
        self.cli('s1', 'project', 'generate', 'pilot')
        self.assertIn('from ppo_isaac import train', (folder/'train.py').read_text())
        self.assertIn('HIDDEN = (64,)', (folder/'model.py').read_text())
        self.assertEqual(json.loads((folder/'project.json').read_text())['model'], 'compact')
        cli = self.cli('s1', 'train', 'pilot', '--iterations', '7')
        for flag in ('--engine mujoco', '--device auto', '--iterations 7', '--parallel 32'):
            self.assertIn(flag, cli)
        self.assertIn('--engine isaac', self.cli('s1', 'train', 'pilot', '--engine', 'isaac'))
        for args in (('--engine', 'planar'), ('--iterations', '0'), ('--physics-generations', '2')):
            self.cli('s1', 'train', 'pilot', *args, ok=False)
        original = (folder/'io.yaml').read_text()
        for fields in ('target.x, target.y', 'velocity.linear.x, velocity.linear.y'):
            (folder/'io.yaml').write_text(original.replace(fields, ', '.join(reversed(fields.split(', ')))))
            self.cli('s1', 'train', 'pilot', ok=False)
        (folder/'io.yaml').write_text(original)
        (folder/'training.json').write_text('{"engine":"isaac","physics_generations":1}')
        self.cli('s1', 'train', 'pilot', ok=False)
        self.cli('s1', 'project', 'new', 'cem', '--training', '--example', 'goal')
        self.cli('s1', 'train', 'cem', '--iterations', '1', ok=False)
        self.cli('s1', 'evaluate', '../pilot', ok=False)
        self.cli('s1', 'evaluate', 'pilot', '--episodes', '0', ok=False)

    def test_missing_duck_package_suggests_the_package_training_command(self):
        shutil.copy2(Path(__file__).resolve().parents[1]/'learn', self.root/'sdk/learn')
        result = subprocess.run([self.root/'sdk/duck', 'learn', 'build', 'missing'],
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('duck train missing --legacy-package', result.stderr)

    def test_duck_selection(self):
        import os
        from unittest.mock import patch
        one, two = 'u@duck-a', 'u@duck-b'
        with patch.dict(os.environ, DUCK_ID=''):
            self.cli('duck', 'select', one)
            saved = self.root/'workspace/settings/duck-ssh-target'
            saved.unlink()
            self.assertEqual(self.cli('duck', 'id').strip(), one)
            self.cli('duck', 'select', two)
            self.assertEqual(self.cli('duck', 'list', '--ids').splitlines(), [one, two])
            self.assertIn('* ' + two, self.cli('duck', 'list'))
            with patch.dict(os.environ, DUCK_ID=one):
                self.assertEqual(self.cli('duck', 'id').strip(), one)
                self.assertIn('* ' + one, self.cli('duck', 'list'))
                self.cli('duck', 'select', two, ok=False)
            self.assertEqual(self.cli('duck', 'id').strip(), two)
            saved.unlink()
            self.cli('duck', 'id', ok=False)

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
        sessions = self.root/'workspace/microduck/results/sessions/localtest'
        sessions.mkdir(parents=True)
        (sessions/'sim-20261217-005412-008189.log').write_text('duck sim output')
        (sessions/'bench-20261217-005412-008189.log').write_text('bench output')
        listing = self.cli('duck','sim','reset','--dry-run')
        self.assertIn('duck-sim-services',listing)
        self.assertIn('sim-20261217-005412-008189.log',listing)  # the duck sim log goes with the SIM runs
        self.assertNotIn('bench-20261217',listing)
        self.assertTrue(app.exists())
        self.assertIn('restart',self.cli('duck','project','--help'))
        self.assertIn('一時的な Yocto アプリ',self.cli('duck','--help'))  # duck bench

    def test_duck_messages_and_completion(self):
        # duck config without set: a Japanese hint with the right command
        result = subprocess.run([self.root/'sdk/duck', 'config', 'train.device', 'gpu'], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('duck config set train.device gpu', result.stderr)
        # no shell trace lines in normal output
        out = self.cli('duck', 'project', 'new', 'localapp')
        self.assertFalse([line for line in out.splitlines() if line.startswith('+ ')], out)
        # a blank Microduck training project calls the model every DT (0.1 s) of its train.py
        self.cli('duck', 'project', 'new', 'blank', '--training')
        io_yaml = (self.root/'workspace/microduck/training/blank/io.yaml').read_text()
        self.assertIn('  control: 100', io_yaml)
        self.cli('duck', 'project', 'new', 'goal', '--training', '--example', 'goal')
        example = json.loads((self.root/'workspace/microduck/training/goal/training.json').read_text())
        self.assertEqual(example['randomize'], {'odometry_scale': [1.0, 1.1]})
        # completion lists only names each command accepts
        self.assertEqual(self.cli('duck', 'project', 'list', '--complete', 'from').split(), [])  # nothing trained
        self.assertEqual(sorted(self.cli('duck', 'project', 'list', '--complete', 'train').split()), ['blank', 'goal'])
        self.assertEqual(self.cli('duck', 'project', 'list', '--complete', 'sim').split(), ['localapp'])
        script = (f'source {self.root}/sdk/tools/robot-completion.bash; export PATH={self.root}/sdk:$PATH\n'
                  't(){ COMP_WORDS=("$@"); COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 )); _robot_sdk_complete; echo "${COMPREPLY[*]}"; }\n'
                  't duck bridge ""; t duck bridge s; t duck sim ""; t duck project new x --from ""')
        lines = subprocess.run(['bash', '-c', script], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(lines[0].split(), ['deploy', 'start', 'stop', 'restart', 'status', 'logs', 'remove', '--help'])
        self.assertEqual(lines[1].split(), ['start', 'stop', 'status'])
        self.assertEqual(lines[2].split(), ['reset', 'localapp'])  # not the untrained training projects
        self.assertEqual(lines[3].split(), [])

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
        # run_path が読む SDK を一時ツリーに揃え、試験後に元のモジュールを戻す。
        modules = patch.dict(sys.modules)
        modules.start()
        self.addCleanup(modules.stop)
        for name in ('robot_config', 'cli_guard', 'duck_peers', 'duck_project'):
            sys.modules.pop(name, None)
        with patch.object(sys, 'path', sys.path.copy()), patch.object(sys, 'dont_write_bytecode', True):
            cli = runpy.run_path(str(entry))['main']
        with patch.dict(os.environ, MICRODUCK_KEY=str(entry), MICRODUCK_KNOWN_HOSTS=str(entry),
                        MICRODUCK_PORT='2202'), patch('os.execvp') as execute, \
                patch.object(sys.stdin, 'isatty', return_value=True), \
                patch.object(sys.stdout, 'isatty', return_value=True), \
                patch.object(cli.__globals__['cli_guard'], 'ssh_reachable') as probe:
            with patch('subprocess.run') as run:
                cli(['monitor', '--hz', '5', '--json'])
                self.assertEqual(run.call_args.args[0][-1], 'robotctl monitor --hz 5 --json')
                cli(['logs', 'robotd', '--lines', '20'])
                self.assertEqual(run.call_args.args[0][-1], 'robotctl logs robotd --lines 20')
                run.side_effect = subprocess.CalledProcessError(1, 'ssh')
                with self.assertRaises(subprocess.CalledProcessError):
                    cli(['setup', 'user@bad'])
            self.assertEqual(self.cli('duck', 'id').strip(), 'user@robot.local')
            with patch.dict(os.environ, DUCK_ID='user@terminal'):
                cli(['shell'])
                self.assertEqual(execute.call_args.args[1][-1], 'user@terminal')
                cli(['shell', 'user@explicit'])
                self.assertEqual(execute.call_args.args[1][-1], 'user@explicit')
            for extra, target in [([], 'user@robot.local'), (['user@other'], 'user@other'), ([], 'user@robot.local')]:
                cli(['shell', *extra])
                cmd = execute.call_args.args[1]
                self.assertEqual(cmd[-1], target)
                self.assertIn('StrictHostKeyChecking=yes', cmd)
                self.assertEqual(cmd[cmd.index('-p') + 1], '2202')
                self.assertEqual(probe.call_args.args[1], target)  # reachability is checked first, every time

    def test_project_cycle(self):
        # The same command makes the same kind of project on both robots (an io.yaml app).
        for tool, folder in [('duck', 'microduck/app'), ('s1', 's1/app')]:
            with self.subTest(tool=tool):
                self.cli(tool, 'project', 'new', 'myapp')
                path = self.root/'workspace'/folder/'myapp'/'app.hpp'
                self.assertFalse(path.exists())  # code appears only after the signals are chosen
                self.assertIn('generate', self.cli(tool, 'sim', 'myapp', ok=False) or 'generate')
                self.cli(tool, 'project', 'generate', 'myapp')
                self.assertTrue(path.is_file())
                # same name again: generated parts are replaced, user regions stay
                mine = path.read_text().replace('    // USER CODE END control', '    // my edits\n    // USER CODE END control')
                path.write_text(mine)
                self.cli(tool, 'project', 'new', 'app', 'myapp')
                self.assertEqual(path.read_text(), mine)
                self.assertIn('myapp app', self.cli(tool, 'project', 'list'))
                output = self.cli(tool, 'sim', 'myapp', '--live', *(['--verbose'] if tool == 'duck' else []))
                if tool == 'duck':
                    self.assertIn('--target sil -- -DDUCK_NAME=simapp_myapp', output)
                    self.assertIn('robotd --program simapp_myapp --backend robotd', output)
                else:
                    self.assertIn('workspace/s1/app/myapp --live --sim', output)
                self.assertNotIn('--hardware', output)
        # The CMake app of the earlier SDK only with an explicit option, and it is listed as such.
        self.cli('duck', 'project', 'new', 'oldapp', '--cmake')
        entry = self.root/'workspace/microduck/app/oldapp/src/behavior.cpp'
        self.assertTrue(entry.is_file())
        entry.write_text('my edits')
        self.cli('duck', 'project', 'new', 'oldapp', ok=False)  # never regenerated into an io.yaml app
        self.cli('duck', 'project', 'new', 'oldapp', '--cmake', ok=False)
        self.assertEqual(entry.read_text(), 'my edits')
        self.cli('duck', 'project', 'new', 'myapp', '--cmake', ok=False)
        self.assertIn('oldapp app 以前の形式', self.cli('duck', 'project', 'list'))
        self.assertIn('-DDUCK_NAME=simapp_oldapp', self.cli('duck', 'sim', 'oldapp'))

    def test_project_nodes(self):
        # One project, two programs: each node is an ordinary app folder with its own main.cpp,
        # registered on the robot as PROJECT-NODE.
        self.cli('s1', 'project', 'node', 'add', 'ball', 'vision', ok=False)  # the project comes first
        self.assertIn('s1 project node add ball', self.cli('s1', 'project', 'new', 'ball'))
        self.cli('s1', 'project', 'node', 'add', 'ball', 'vision')
        self.cli('s1', 'project', 'node', 'add', 'ball', 'plan')
        self.assertFalse((self.root/'workspace/s1/app/ball/io.yaml').exists())
        project = self.root/'workspace/s1/app/ball'
        self.assertEqual(json.loads((project/'project.json').read_text())['nodes'], ['vision', 'plan'])
        listed = self.cli('s1', 'project', 'node', 'list', 'ball')
        self.assertIn('vision  機体の登録名 ball-vision', listed)
        self.assertIn('plan  機体の登録名 ball-plan', listed)
        for bad in (['ball', 'vision'], ['ball', 'Vision'], ['ball', 'a-b']):
            self.cli('s1', 'project', 'node', 'add', *bad, ok=False)
        self.cli('s1', 'project', 'new', 'single')
        io = self.root/'workspace/s1/app/single/io.yaml'
        io.write_text(io.read_text().replace('  # imu: /imu', '  imu: /imu'))
        self.cli('s1', 'project', 'node', 'add', 'single', 'x', ok=False)  # an app with its own io.yaml gets no nodes
        for node in ('vision', 'plan'):
            io = project/node/'io.yaml'
            self.assertIn('runtime:\n  ipc_group: ball\n', io.read_text())
            io.write_text(io.read_text().replace('  # imu: /imu', '  imu: /imu'))
        # Out of date: the message names the command for the project (not the node folder) and keeps USER CODE.
        stale = subprocess.run([self.root/'sdk/s1', 'project', 'build', 'ball', '--backend', 'zenoh'],
                               cwd=self.root, capture_output=True, text=True)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn('s1 project generate ball を実行してください', stale.stderr)
        self.cli('s1', 'project', 'generate', 'ball')
        main = project/'vision/main.cpp'
        main.write_text(main.read_text().replace('rclcpp::spin', 'rclcpp::spin ', 1))
        stale = subprocess.run([self.root/'sdk/s1', 'project', 'build', 'ball', '--backend', 'zenoh'],
                               cwd=self.root, capture_output=True, text=True)
        self.assertIn('s1 project generate ball を実行してください。USER CODE BEGIN から USER CODE END までの間', stale.stderr)
        self.cli('s1', 'project', 'generate', 'ball')
        for node in ('vision', 'plan'):
            self.assertIn('rclcpp::spin', (project/node/'main.cpp').read_text())
            self.assertIn('set(ROBOT_IPC_GROUP ball)', (project/node/'signals.cmake').read_text())
        built = self.cli('s1', 'project', 'build', 'ball', '--backend', 'zenoh')
        self.assertLess(built.index('workspace/s1/app/ball/vision --target s1-zenoh'),
                        built.index('workspace/s1/app/ball/plan --target s1-zenoh'))
        self.assertIn('ball', self.cli('s1', 'project', 'list'))
        # A training project and a node share the robot's names (PROJECT-NODE): neither may take the other's.
        self.cli('s1', 'project', 'new', 'ball-vision', '--training', ok=False)
        self.cli('s1', 'project', 'new', 'cam-left', '--training')
        self.cli('s1', 'project', 'new', 'cam')
        self.cli('s1', 'project', 'node', 'add', 'cam', 'left', ok=False)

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
                                 ('lichtblick re', 'real record'), ('lichtblick rea', 'real'), ('usb a', 'auto'), ('res', 'results restore'), ('train name --it','--iterations'), ('play name --e','--engine'),
                                 ('rec', 'record'), ('record --s', '--sim --seconds'), ('live --s', '--sim'),
                                 ('project ch', 'check'), ('project logs myapp --l', '--lines')]:
            with self.subTest(prefix=prefix):
                result = subprocess.check_output(['bash', '-c', script, 'bash', *prefix.split()],
                                                 cwd=self.root, text=True)
                self.assertEqual(result.strip(), expected)

    def test_project_nodes_sim(self):
        # The SIM handles a project with nodes as the robot does: every node built and registered as
        # PROJECT-NODE, started in node order, stopped in reverse, the last node supervised.
        self.cli('s1', 'project', 'new', 'ball')
        added = self.cli('s1', 'project', 'node', 'add', 'ball', 'vision')
        self.assertIn('次の手順: SIM で確認: s1 sim ball --live（全ノードを一時実行）\n実機（四輪を浮かせて固定）: s1 project deploy ball → s1 project start ball', added)
        self.cli('s1', 'project', 'node', 'add', 'ball', 'plan')
        project = self.root/'workspace/s1/app/ball'
        self.cli('s1', 'sim', 'ball', ok=False)  # nothing generated yet
        for node in ('vision', 'plan'):
            io = project/node/'io.yaml'
            io.write_text(io.read_text().replace('  # joints:', '  joints:'))
        generated = self.cli('s1', 'project', 'generate', 'ball')
        self.assertIn('次の手順: SIM で確認: s1 sim ball --live（全ノードを一時実行）か s1 project deploy ball --sim', generated)
        # s1 sim: one session for the whole project (s1_session.py reads the nodes from project.json)
        self.assertIn(f'ball {project} --seconds 3.0 --sim', self.cli('s1', 'sim', 'ball', '--seconds', '3'))
        for bad, message in ((('sim', 'ball', '--x', '0.2'), '--x と --y'),
                             (('bench', 'ball', '--raised'), 's1 bench は 1 本のアプリ用です'),
                             (('project', 'build', 'ball-vision'), 'プロジェクト ball のノード vision の登録名'),
                             (('sim', 'ball-plan'), 's1 sim ball'),
                             (('project', 'deploy', 'ball', '--sim', '--backend', 'native'), 'Zenoh')):
            with self.subTest(bad=bad):
                result = subprocess.run([self.root/'sdk/s1', *bad], cwd=self.root, capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
        for action in ('build', 'deploy'):
            output = self.cli('s1', 'project', action, 'ball', '--sim')
            first = output.index(f'sim-{action} ball-vision --project {project}/vision')
            self.assertLess(first, output.index(f'sim-{action} ball-plan --project {project}/plan'))
        # Every node is built before any is deployed: a node that fails to build leaves the others as they were.
        self.assertLess(output.index('sim-build ball-plan'), output.index('sim-deploy ball-vision'))
        # start/stop ... --sim through the SIM registry (a stand-in that prints what it is asked)
        (self.root/'sdk/tools/s1_sim_units.py').write_text(
            'def operation(action, name, now=False, binary=None, lines=100):\n'
            '    print("SIM-OP", action, name)\n'
            'def supervised(name, seconds=None):\n'
            '    print("SIM-SUPERVISED", name)\n')
        steps = lambda *args: [line.split(None, 1)[1] for line in self.cli('s1', 'project', *args).splitlines()
                               if line.startswith('SIM-')]
        self.assertEqual(steps('start', 'ball', '--sim'), ['start ball-vision', 'start ball-plan'])
        self.assertEqual(steps('stop', 'ball', '--sim'), ['stop ball-plan', 'stop ball-vision'])
        self.assertEqual(steps('remove', 'ball', '--sim'), ['remove ball-plan', 'remove ball-vision'])
        self.assertEqual(steps('enable', 'ball', '--sim'), ['enable ball-vision', 'enable ball-plan'])
        self.assertEqual(steps('disable', 'ball', '--sim'), ['disable ball-plan', 'disable ball-vision'])
        self.assertEqual(steps('logs', 'ball', '--sim'), ['logs ball-vision', 'logs ball-plan'])
        self.assertEqual(steps('start', 'ball', '--supervised', '--sim'),
                         ['start ball-vision', 'ball-plan', 'stop ball-vision'])
        self.assertEqual(steps('start', 'single', '--supervised', '--sim'), ['single'])
        self.assertEqual(steps('status', 'ball-vision', '--sim'), ['status ball-vision'])
        # Nodes this command started are stopped again however the supervised start ends: an error, an
        # interrupt or SIGTERM while a later node starts, and one stop that fails does not skip the others.
        self.cli('s1', 'project', 'node', 'add', 'ball', 'drive')
        io = project/'drive/io.yaml'
        io.write_text(io.read_text().replace('  # joints:', '  joints:'))
        self.cli('s1', 'project', 'generate', 'ball')
        (self.root/'sdk/tools/s1_sim_units.py').write_text(
            'import os, signal, time\n'
            'def operation(action, name, now=False, binary=None, lines=100):\n'
            '    print("SIM-OP", action, name, flush=True)\n'
            '    fail = os.environ.get("FAIL_" + action.upper())\n'
            '    if fail == name:\n'
            '        raise RuntimeError("stand-in failure")\n'
            '    if fail == name + ":term":\n'
            '        os.kill(os.getpid(), signal.SIGTERM)\n'
            '        time.sleep(1)\n'
            'def supervised(name, seconds=None):\n'
            '    print("SIM-SUPERVISED", name, flush=True)\n'
            '    if os.environ.get("FAIL_SUPERVISED") == "1":\n'
            '        raise KeyboardInterrupt\n')
        def run(**env):
            result = subprocess.run([self.root/'sdk/s1', 'project', 'start', 'ball', '--supervised', '--sim'],
                                    cwd=self.root, capture_output=True, text=True,
                                    env=dict(__import__('os').environ, **env))
            return result, [line.split(None, 1)[1] for line in result.stdout.splitlines() if line.startswith('SIM-')]
        # A refused start (ball-plan already runs as a resident, say) leaves that node as it was; a failed
        # start stops its own process (s1_project_device.start).
        result, seen = run(FAIL_START='ball-plan')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(seen, ['start ball-vision', 'start ball-plan', 'stop ball-vision'])
        result, seen = run(FAIL_START='ball-plan:term')  # the terminal closed while node 2 of 3 starts
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(seen, ['start ball-vision', 'start ball-plan', 'stop ball-plan', 'stop ball-vision'])
        result, seen = run(FAIL_SUPERVISED='1', FAIL_STOP='ball-plan')
        self.assertEqual(seen, ['start ball-vision', 'start ball-plan', 'ball-drive', 'stop ball-plan', 'stop ball-vision'])
        self.assertIn('ball-plan', result.stderr)
        self.assertIn('s1 project stop ball --sim', result.stderr)

    def test_s1_generate(self):
        app = self.root/'workspace/s1/app/myapp'
        self.cli('s1', 'project', 'new', 'myapp')
        self.assertTrue((app/'README.md').is_file())
        self.cli('s1', 'project', 'build', 'myapp', ok=False)
        io = app/'io.yaml'
        io.write_text(io.read_text().replace('  # imu:', '  imu:').replace('  # cmd_vel:', '  cmd_vel:'))
        self.cli('s1', 'project', 'generate', 'myapp')
        starter = (app/'app.hpp').read_text()
        self.assertIn('imu_age_ms()', starter)
        self.assertIn('cmd_vel->publish', starter)
        self.assertIn('class App : public rclcpp::Node', (app/'node.hpp').read_text())
        # As in STM32CubeMX: user regions survive, everything around them follows io.yaml.
        mine = '    // USER CODE BEGIN control\n    count_++;  // mine\n    // USER CODE END control\n'
        # A new timer region has a commented-out starter that fits the signals (cmd_vel, logging).
        self.assertIn('    // cmd_vel->publish(stop);', starter)
        self.assertIn('RCLCPP_INFO_THROTTLE', starter)
        region = re.compile(r'    // USER CODE BEGIN control\n.*?    // USER CODE END control\n', re.S)
        self.assertEqual(len(region.findall(starter)), 1)
        (app/'app.hpp').write_text(region.sub(lambda _: mine, starter)
                                   .replace('// 自分の処理を書くファイルです。', '// edited outside a region'))
        node = app/'node.hpp'
        node.write_text(node.read_text().replace('    // USER CODE BEGIN members\n',
                                                 '    // USER CODE BEGIN members\n    int count_ = 0;\n'))
        io.write_text(io.read_text().replace('  # battery:', '  battery:'))
        self.cli('s1', 'project', 'build', 'myapp', '--sim', ok=False)  # stale until generated again
        self.cli('s1', 'project', 'generate', 'myapp')
        text = (app/'app.hpp').read_text()
        self.assertIn(mine, text)
        self.assertIn('battery_age_ms()', text)
        self.assertNotIn('edited outside a region', text)
        self.assertIn('    // USER CODE BEGIN members\n    int count_ = 0;\n', node.read_text())
        self.assertIn('battery_sub_', node.read_text())
        # Creating the same project again regenerates it instead of failing or losing user code.
        self.assertIn('作成済み', self.cli('s1', 'project', 'new', 'myapp'))
        self.assertIn(mine, (app/'app.hpp').read_text())
        self.cli('s1', 'project', 'new', 'myapp', '--training', ok=False)
        # A file without regions is kept as .bak, not silently replaced.
        (app/'app.hpp').write_text('old')
        self.cli('s1', 'project', 'build', 'myapp', '--sim', ok=False)
        self.cli('s1', 'project', 'generate', 'myapp')
        self.assertEqual((app/'app.hpp.bak').read_text(), 'old')
        (app/'app.hpp').write_text(text)
        self.assertIn('sim-build myapp', self.cli('s1', 'project', 'build', 'myapp', '--sim'))
        io.write_text(io.read_text().replace('  imu: /imu', '  imu: /sim/imu'))
        self.cli('s1', 'project', 'generate', 'myapp', ok=False)

        train = self.root/'workspace/s1/training/mytrain'
        self.cli('s1', 'project', 'new', 'mytrain', '--training')
        self.assertEqual(sorted(p.name for p in train.iterdir()),
                         ['README.md', 'io.yaml', 'project.json', 'training.json'])
        self.cli('s1', 'project', 'generate', 'mytrain', ok=False)  # the model interface is still empty
        self.cli('s1', 'train', 'mytrain', ok=False)
        io = train/'io.yaml'
        text = io.read_text().replace('  # pose:', '  pose:').replace('  # cmd_vel:', '  cmd_vel:')
        io.write_text(text.replace('inputs: []', 'inputs: [pose.pose.pose.orientation.yaw]')
                          .replace('outputs: []', 'outputs: [cmd_vel.angular.z]'))
        self.assertIn('x[0] pose.pose.pose.orientation.yaw', self.cli('s1', 'project', 'generate', 'mytrain'))
        self.assertIn('        pose_yaw = x[:, 0]\n', (train/'model.py').read_text())
        # Names and signatures the SDK calls are generated, the user fills the regions.
        self.assertIn('class Model(torch.nn.Module):', (train/'model.py').read_text())
        self.assertIn('        cmd_vel_z = torch.zeros_like(x[:, 0])\n        # USER CODE BEGIN compute\n', (train/'model.py').read_text())
        self.assertIn('        return torch.stack([cmd_vel_z], dim=1)\n', (train/'model.py').read_text())
        self.assertFalse((train/'model.hpp').exists())  # the C code comes from the trained model
        self.assertIn('def train(run):', (train/'train.py').read_text())
        self.assertIn('    torch.manual_seed(run.seed)', (train/'train.py').read_text())  # same seed, same weights
        model = train/'model.py'
        model.write_text(model.read_text().replace('# USER CODE BEGIN definitions\n', '# USER CODE BEGIN definitions\nMINE = 7\n'))
        io.write_text(io.read_text().replace('inputs: [pose.pose.pose.orientation.yaw]',
                                             'inputs: [pose.pose.pose.orientation.yaw, pose.pose.pose.position.x]'))
        self.assertIn('作成済み', self.cli('s1', 'project', 'new', 'mytrain', '--training'))
        self.assertIn('MINE = 7', model.read_text())                   # user region kept
        self.assertIn('  x[:, 1] pose.pose.pose.position.x', model.read_text())  # generated header follows io.yaml
        self.assertIn('        pose_x = x[:, 1]\n', model.read_text())         # and so does the signature part
        io.write_text(io.read_text().replace(', pose.pose.pose.position.x]', ']'))
        self.cli('s1', 'project', 'generate', 'mytrain')
        self.assertIn('"device": "auto"', (train/'training.json').read_text())  # chosen by engine and parallel
        self.assertIn('--parallel 16 --device auto', self.cli('s1', 'train', 'mytrain'))
        self.assertIn('--device gpu', self.cli('s1', 'train', 'mytrain', '--device', 'gpu'))
        self.assertIn('--device cpu', self.cli('s1', 'train', 'mytrain', '--device', 'cpu'))
        self.assertIn('--device cpu', self.cli('s1', 'train', 'mytrain', '--device', 'cpu', '--engine', 'isaac'))
        self.cli('s1', 'train', 'mytrain', '--device', 'cuda', ok=False)
        self.cli('s1', 'config', 'set', 'train.device', 'cpu')
        self.assertIn('--device cpu', self.cli('s1', 'train', 'mytrain'))
        self.cli('s1', 'config', 'reset', 'train.device')
        self.assertIn('--device auto', self.cli('s1', 'train', 'mytrain'))
        self.assertIn('--parallel 64', self.cli('s1', 'train', 'mytrain', '--parallel', '64'))
        settings = train/'training.json'
        saved = settings.read_text()
        settings.write_text('{"engine": "mujoco", "parallel": 8}')  # the other settings take their defaults
        self.assertIn('--seed 43 --physics-generations 3 --parallel 8', self.cli('s1', 'train', 'mytrain'))
        self.cli('s1', 'config', 'set', 'train.parallel', '32')
        self.assertIn('--parallel 32', self.cli('s1', 'train', 'mytrain'))
        self.assertIn('--parallel 4', self.cli('s1', 'train', 'mytrain', '--parallel', '4'))
        self.cli('s1', 'config', 'reset', 'train.parallel')
        for bad in ('0', '4097'):  # 4097: above the MuJoCo cap of the default engine
            self.cli('s1', 'train', 'mytrain', '--parallel', bad, ok=False)
        for bad in ('0', '1048577'):
            self.cli('s1', 'config', 'set', 'train.parallel', bad, ok=False)
        # planar has a much higher cap: the GPU pays off with many chassis
        self.assertIn('--engine planar', self.cli('s1', 'train', 'mytrain', '--engine', 'planar', '--parallel', '65536'))
        self.cli('s1', 'train', 'mytrain', '--engine', 'planar', '--parallel', '1048577', ok=False)
        settings.write_text('{"parallel": 8, "threads": 2}')
        self.cli('s1', 'train', 'mytrain', ok=False)
        # An optional pass criterion goes to the training workflow, which checks evaluate() against it.
        settings.write_text('{"pass": {"min": {"success_rate": 0.9}, "max": {"contacts": 0}}}')
        self.assertIn('--pass {"min": {"success_rate": 0.9}, "max": {"contacts": 0}}', self.cli('s1', 'train', 'mytrain'))
        for bad in ('{"pass": {"min": {"success_rate": "high"}}}', '{"pass": {"least": {"a": 1}}}',
                    '{"pass": {}}', '{"pass": {"min": {"a": true}}}', '{"engine": "mujoco",'):
            with self.subTest(training_json=bad):
                settings.write_text(bad)
                self.cli('s1', 'train', 'mytrain', ok=False)
        settings.write_text(saved)
        self.assertNotIn('--pass', self.cli('s1', 'train', 'mytrain'))
        self.assertIn('train mytrain', self.cli('s1', 'train', 'mytrain'))
        io.write_text(io.read_text().replace('cmd_vel.angular.z', 'hello.data'))
        self.cli('s1', 'train', 'mytrain', ok=False)

        self.cli('s1', 'project', 'new', 'sample', '--training', '--example', 'goal')
        self.assertIn('train sample', self.cli('s1', 'train', 'sample'))
        self.cli('s1', 'project', 'new', 'other', '--example', 'goal', ok=False)
        self.cli('s1', 'project', 'new', 'ctl', '--from', 'sample', ok=False)  # not trained yet
        # The same for a node made of a training: the training must exist and be finished.
        self.cli('s1', 'project', 'new', 'pair')
        self.cli('s1', 'project', 'node', 'add', 'pair', 'plan', '--from', 'nothing', ok=False)
        self.cli('s1', 'project', 'node', 'add', 'pair', 'plan', '--from', 'sample', ok=False)
        self.assertFalse((self.root/'workspace/s1/app/pair/plan').exists())

    def test_training_and_app_names(self):
        for tool in ('s1', 'duck'):
            self.cli(tool, 'project', 'new', 'mytrain', '--training', *(['--example', 'goal'] if tool == 's1' else []))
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
            self.cli(tool, 'project', 'generate', 'myapp')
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
        # A training package of the earlier form (io.yaml catalog and training.json with engine and seed, no
        # project.json). duck project new NAME --training now creates an io.yaml project (test_duck_io_projects),
        # packages like this one keep training through sdk/learn.
        io = self.root/'workspace/microduck/training/gait/io.yaml'
        io.parent.mkdir(parents=True)
        io.write_text('robot: microduck\n')
        (io.parent/'training.json').write_text('{"engine": "mujoco", "seed": 43}\n')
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

    def test_duck_io_projects(self):
        """duck project new --training --example goal, duck train, --from, build, sim, migrate (no Docker)."""
        import os
        work = self.root/'workspace/microduck'
        self.assertIn('duck train goal1', self.cli('duck', 'project', 'new', 'goal1', '--training', '--example', 'goal'))
        folder = work/'training/goal1'
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ['README.md', 'io.yaml', 'model.py', 'project.json', 'train.py', 'training.json'])
        self.assertEqual(json.loads((folder/'project.json').read_text())['robot'], 'microduck')
        self.assertIn('goal1 training', self.cli('duck', 'project', 'list', '--training'))
        self.assertIn('作成済み', self.cli('duck', 'project', 'new', 'goal1', '--training'))  # regenerates, keeps code
        # duck train starts the training image with docker run. A stand-in docker prints its arguments.
        stub = self.root/'stub'
        stub.mkdir()
        (stub/'docker').write_text('#!/bin/sh\necho docker "$@"\n')
        (stub/'docker').chmod(0o755)
        venv = self.root/'dev-env/artifacts/microduck-training-env/bin/python'
        venv.parent.mkdir(parents=True)
        venv.touch()
        env = dict(os.environ, PATH=f'{stub}:{os.environ["PATH"]}')

        def train(*args):
            run = subprocess.run([self.root/'sdk/duck', 'train', 'goal1', *args], cwd=self.root, env=env,
                                 capture_output=True, text=True)
            return run.returncode, run.stdout + run.stderr
        status, out = train('--engine', 'surrogate', '--device', 'cpu')
        self.assertIn('--engine surrogate --seed 43 --parallel 384 --device cpu', out)
        self.assertNotIn('--gpus', out)  # device cpu, and this docker has no NVIDIA runtime
        self.assertRegex(out, r'/robo-dev-env/workspace/microduck/training/goal1 --output '
                              r'/robo-dev-env/workspace/microduck/results/training/\.goal1-[a-z0-9_]+/output --engine ')
        results = self.root/'workspace/microduck/results/training'
        self.assertFalse((results/'goal1').exists())
        self.assertEqual(list(results.glob('.goal1-*')), [])
        self.assertNotEqual(status, 0)  # the stand-in docker wrote no manifest.json
        self.cli('duck', 'config', 'set', 'train.parallel', '128')
        self.assertIn('--parallel 128', train()[1])
        self.assertIn('--parallel 8', train('--parallel', '8')[1])
        self.cli('duck', 'config', 'reset', 'train.parallel')
        for args in (('--engine', 'isaac'), ('--parallel', '0'), ('--device', 'cuda')):
            status, out = train(*args)
            self.assertNotEqual(status, 0)
            self.assertNotIn('docker run', out)
        settings = folder/'training.json'
        settings.write_text('{"pass": {"min": {"success_rate": "high"}}}')
        self.assertNotIn('docker run', train()[1])
        settings.write_text('{"engine": "surrogate", "randomize": {"push": {"speed": [0.1, 0.2]}}}')
        self.assertIn('--engine surrogate --seed 43 --parallel 384 --device auto', train()[1])
        # An app from the trained result: the model becomes C code (onnx2c), the node is generated from io.yaml.
        onnx2c = Path(__file__).resolve().parents[2]/'dev-env/artifacts/onnx2c/onnx2c'
        if not onnx2c.is_file() or not shutil.which('gcc'):
            return
        os.environ['ONNX2C'] = str(onnx2c)
        self.addCleanup(os.environ.pop, 'ONNX2C', None)
        shutil.copytree(Path(__file__).resolve().parents[1]/'sim/learning/microduck/testdata/goal',
                        work/'results/training/goal1')
        self.cli('duck', 'project', 'new', 'app1', '--from', 'nothing', ok=False)
        self.assertIn('onnx2c', self.cli('duck', 'project', 'new', 'app1', '--from', 'goal1'))
        app = work/'app/app1'
        for name in ('model.c', 'model_reference.hpp', 'app.hpp', 'node.hpp', 'policy.hpp', 'CMakeLists.txt'):
            self.assertTrue((app/name).is_file(), name)
        self.assertIn('app1 inference', self.cli('duck', 'project', 'list', '--app'))  # as s1 project list
        # the robot by default, as s1 project build; --sim for SIM; --yocto is the former spelling of the default
        # (--verbose: the robot build is compact like duck sim; its full output, with this command line, is in the log)
        self.assertIn('--target yocto --backend zenoh -- -DDUCK_NAME=app_app1', self.cli('duck', 'project', 'build', 'app1', '--verbose'))
        compact = self.cli('duck', 'project', 'build', 'app1')
        self.assertNotIn('-DDUCK_NAME=app_app1', compact)
        self.assertIn('-DDUCK_NAME=app_app1', Path(re.search(r'全部の出力: (\S+\.log)', compact)[1]).read_text())
        self.assertIn('--target sil -- -DDUCK_NAME=simapp_app1', self.cli('duck', 'project', 'build', 'app1', '--sim'))
        self.assertIn('--target yocto --backend zenoh -- -DDUCK_NAME=app_app1',
                      self.cli('duck', 'project', 'build', 'app1', '--yocto', '--verbose'))
        out = self.cli('duck', 'sim', 'app1', '--x', '1', '--y', '0.5', '--seconds', '30')
        self.assertIn('robotd --program simapp_app1 --backend robotd --steps 1500 --goal 1.0 0.5', out)
        self.cli('duck', 'sim', 'app1', '--seconds', '0', ok=False)
        self.cli('duck', 'sim', 'goal1', ok=False)  # a training project has no node
        self.assertIn('最新', self.cli('duck', 'project', 'migrate', 'app1'))
        self.assertIn('変更はありません', self.cli('duck', 'project', 'generate', 'app1'))
        (app/'model.c').write_text('changed')
        self.cli('duck', 'project', 'build', 'app1', ok=False)  # the model must stay the trained one

    def test_duck_evaluate_reads_the_sim_result(self):
        """duck evaluate / play / workflow run the real duck sim (compact terminal output) and read its result
        from DUCK_SIM_RESULT, never from the text meant for people (a parse of the text broke once already)."""
        self.cli('duck', 'project', 'new', 'eval1')
        io_file = self.root/'workspace/microduck/app/eval1/io.yaml'
        io_file.write_text(io_file.read_text().replace('inputs:\n', 'inputs:\n  target: /microduck/goal\n', 1))
        self.cli('duck', 'project', 'generate', 'eval1')
        binary = self.root/'dev-env/artifacts/bin/yocto/x86_64/simapp_eval1'
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text('program')
        recording = self.root/'workspace/microduck/results/recordings/robotd-sil-20261219-131334-000001'
        for success in (True, False):
            with self.subTest(success=success):
                # The stand-in session records like robotd_session.py: an MCAP folder and its .goal.json.
                (self.root/'dev-env/scripts/run-dev').write_text(
                    '#!/bin/sh\necho "$@"\ncase "$*" in *robotd*)\n'
                    f'mkdir -p {recording} && echo x > {recording}/a.mcap\n'
                    f"""echo '{{"goal": [0.8, 0.0], "success": {str(success).lower()}, "ended_early": {str(success).lower()}, """
                    f""""fallen": false, "final_distance": 0.1}}' > {recording}.goal.json\n"""
                    f'echo "MCAP {recording}/a.mcap";; esac\n')
                code = ('import argparse, sys; sys.path.insert(0, "sdk/tools"); import duck_workflow as w\n'
                        'w.trial(argparse.Namespace(name="eval1", engine="mujoco", x=0.8, y=0.0, seconds=5.0, live=False), '
                        'dict(training="eval1", app="eval1", action="evaluate", onnx_sha256="0"))')
                run = subprocess.run(['python3', '-c', code], cwd=self.root, capture_output=True, text=True)
                self.assertEqual(run.returncode == 0, success, run.stdout + run.stderr)
                self.assertIn('SIM OK', run.stdout)  # the compact output of today's duck sim
                receipts = sorted((self.root/'workspace/microduck/results/evaluation/eval1').glob('*.json'))
                receipt = json.loads(receipts[-1].read_text())
                self.assertIs(receipt['success'], success, receipt)
                self.assertEqual(receipt['mcap'], [str(recording/'a.mcap')])
                self.assertEqual(receipt['report'], str(recording) + '.goal.json')
                self.assertEqual(receipt['final_distance'], 0.1)

    def test_duck_sim_engine_never_falls_back(self):
        import os
        from unittest.mock import patch
        self.cli('duck', 'project', 'new', 'duckapp')
        self.cli('duck', 'project', 'generate', 'duckapp')
        self.cli('duck', 'config', 'set', 'sim.engine', 'isaac')
        with patch.dict(os.environ, ACCEPT_EULA='N'):
            out = self.cli('duck', 'sim', 'duckapp', ok=False)
            self.assertIn('isaac SIM', out)
            self.assertNotIn('--backend robotd', out)
            out = self.cli('duck', 'sim', 'duckapp', '--engine', 'mujoco')
            self.assertIn('robotd --program simapp_duckapp --backend robotd', out)

    def test_duck_sim_compact_output(self):
        """duck sim APP: the SIM's own output goes to a log file whose path is printed; --verbose shows it."""
        self.cli('duck', 'project', 'new', 'quiet1')
        self.cli('duck', 'project', 'generate', 'quiet1')
        out = self.cli('duck', 'sim', 'quiet1', '--seconds', '2')
        log = re.search(r'全部の出力: (\S+\.log)', out)
        self.assertTrue(log, out)
        self.assertIn('/workspace/microduck/results/sessions/quiet1/sim-', log[1])
        self.assertIn('ビルドしました', out)
        self.assertNotIn('-DDUCK_NAME=simapp_quiet1', out)  # the build's own lines are in the log
        self.assertIn('-DDUCK_NAME=simapp_quiet1', Path(log[1]).read_text())
        self.assertIn('robotd --program simapp_quiet1', out)  # an unknown line stays on the terminal
        verbose = self.cli('duck', 'sim', 'quiet1', '--seconds', '2', '--verbose')
        self.assertIn('-DDUCK_NAME=simapp_quiet1', verbose)
        self.cli('duck', 'sim', 'oldname', '--verbose', ok=False)
        # A session that printed no recording is not a success.
        (self.root/'dev-env/scripts/run-dev').write_text('#!/bin/sh\necho "$@"\n')
        result = subprocess.run([self.root/'sdk/duck', 'sim', 'quiet1', '--seconds', '2'], cwd=self.root,
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('記録（MCAP）ができませんでした', result.stderr)
        self.assertNotIn('SIM OK', result.stdout)

    def test_project_delete(self):
        """duck/s1 project delete: confirmation, refusals, and the CMake build folders of the app only."""
        art = self.root/'dev-env/artifacts'

        def cache(key, build, line):
            folder = art/'cmake'/key/build
            (folder/'CMakeFiles').mkdir(parents=True)
            (folder/'CMakeCache.txt').write_text(f'CMAKE_HOME_DIRECTORY:INTERNAL=/project\n{line}\n')
            return folder

        def delete(tool, name, answer, ok=True):
            run = subprocess.run([self.root/'sdk'/tool, 'project', 'delete', name], cwd=self.root,
                                 input=answer + '\n', capture_output=True, text=True)
            self.assertEqual(run.returncode == 0, ok, run.stdout + run.stderr)
            return run.stdout + run.stderr

        for tool, folder, mine, other, extra in (
                ('duck', 'microduck/app', 'DUCK_NAME:UNINITIALIZED=simapp_gone1',
                 'DUCK_NAME:UNINITIALIZED=simapp_gone10', None),
                ('s1', 's1/app', 'CMAKE_INSTALL_PREFIX:PATH=/artifacts/s1-sim/gone1/host',
                 'CMAKE_INSTALL_PREFIX:PATH=/artifacts/s1-sim/gone10/host', art/'s1-sim/gone1/host')):
            with self.subTest(tool=tool):
                self.cli(tool, 'project', 'new', 'gone1')
                ours = cache('a' * 15 + ('1' if tool == 'duck' else '2'), 'sil-zenoh', mine)
                theirs = cache('b' * 15 + ('1' if tool == 'duck' else '2'), 'sil-zenoh', other)
                if extra:
                    extra.mkdir(parents=True)
                    (extra.parent/'sil-20261215-000000-000000').mkdir()  # an earlier run's record stays
                # A training result of the same name is not the app's: neither listed nor removed.
                result = self.root/'workspace'/folder.split('/')[0]/'results/training/gone1'
                result.mkdir(parents=True)
                out = delete(tool, 'gone1', 'No')
                self.assertNotIn('results/training/gone1', out)
                self.assertIn('（ビルドの途中のファイル）', out)
                self.assertIn('中止しました', out)
                self.assertTrue(ours.is_dir())
                self.assertIn('gone1 を消しました', delete(tool, 'gone1', 'Yes'))
                self.assertFalse((self.root/'workspace'/folder/'gone1').exists())
                self.assertFalse(ours.parent.exists())  # the empty KEY folder too
                self.assertTrue(theirs.is_dir())  # another project's build stays
                self.assertTrue(result.is_dir())
                if extra:
                    self.assertFalse(extra.exists())
                    self.assertTrue((extra.parent/'sil-20261215-000000-000000').is_dir())
                delete(tool, 'gone1', 'Yes', ok=False)  # no such project any more
        # A SIM registration is refused, as duck refuses it (the robot's registrations are not on this PC for S1).
        self.cli('s1', 'project', 'new', 'kept1')
        (art/'s1-sim-services/projects/kept1/current').mkdir(parents=True)
        self.assertIn('s1 project remove kept1 --sim', delete('s1', 'kept1', 'Yes', ok=False))
        self.assertTrue((self.root/'workspace/s1/app/kept1').is_dir())
        self.assertIn('SDK に入っている', delete('s1', 'smooth-01', 'Yes', ok=False))
        self.assertIn('--results は学習用', subprocess.run([self.root/'sdk/s1', 'project', 'delete', 'kept1', '--results'],
                                                         cwd=self.root, capture_output=True, text=True).stderr)
        # The training lock stays held from the check through the confirmation and the removal.
        import fcntl
        import time
        self.cli('s1', 'project', 'new', 'learn1', '--training')
        (self.root/'workspace/s1/results/training/learn1').mkdir(parents=True)
        lock = self.root/'workspace/s1/results/training/.learn1.lock'
        proc = subprocess.Popen([self.root/'sdk/s1', 'project', 'delete', 'learn1', '--results'], cwd=self.root,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(100):  # until the command waits at its prompt
                if lock.is_file():
                    with lock.open('a') as handle:
                        try:
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            fcntl.flock(handle, fcntl.LOCK_UN)
                        except BlockingIOError:
                            break
                time.sleep(.05)
            else:
                self.fail('s1 project delete did not hold the training lock at its prompt')
        finally:
            out, _ = proc.communicate('Yes\n', timeout=30)
        self.assertEqual(proc.returncode, 0, out)
        self.assertFalse((self.root/'workspace/s1/results/training/learn1').exists())
        with lock.open('a') as handle:  # released at the end
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn('s1 train learn1 が実行中です', delete('s1', 'learn1', 'Yes', ok=False))

    def test_duck_learn_pointer(self):
        run = subprocess.run([self.root/'sdk/duck', 'learn', 'train', 'old'], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(run.stdout.strip(), 'train microduck old')  # still runs the earlier trainer
        self.assertIn('duck project new NAME --training', run.stderr)

    def test_duck_matches_s1(self):
        """The parity decisions of round 4: same meaning of the same command on both robots."""
        def run(*args):
            return subprocess.run([self.root/'sdk/duck', *args], cwd=self.root, capture_output=True, text=True)
        # a typo never starts a training run (s1 train: no such project)
        for tool in ('duck', 's1'):
            result = subprocess.run([self.root/'sdk'/tool, 'train', 'typo'], cwd=self.root, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('typo というプロジェクトはありません', result.stderr)
        self.assertFalse((self.root/'workspace/microduck/training/typo').exists())
        self.assertFalse((self.root/'workspace/microduck/app/typo').exists())
        self.assertIn('train microduck old --engine mujoco --seed 43', self.cli('duck', 'train', 'old', '--legacy-package'))
        self.cli('duck', 'sim', 'typo', ok=False)
        # legacy commands keep working and point at the current command; --help never creates anything
        result = run('new', '--help')
        self.assertEqual(result.returncode, 0)
        self.assertIn('duck project new NAME', result.stderr)
        self.assertNotIn(str(self.root), result.stdout)  # usage names duck, not the host path
        self.assertFalse((self.root/'--help').exists())
        # an io.yaml app: export, bench refusal, status of an unknown name, host after the options
        self.cli('duck', 'project', 'new', 'iapp')
        result = run('bench', 'iapp', 'user@host')
        self.assertEqual(result.returncode, 2)
        self.assertIn('duck project deploy iapp', result.stderr)
        result = run('project', 'status', 'nothere', '--sim')
        self.assertIn('nothere というプロジェクトはありません', result.stderr)
        result = run('project', 'logs', 'iapp', '-n', '0', 'user@host')
        self.assertIn('行数は 1〜500', result.stderr)
        result = run('project', 'export', 'untrained', 'xapp')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('untrained は io.yaml から作った学習用プロジェクトではありません', result.stderr)
        # sim reset: the same categories as s1 sim reset (services, SIM builds, SIM recordings, SIM runs)
        art, results = self.root/'dev-env/artifacts', self.root/'workspace/microduck/results'
        removed = [art/'duck-sim-services/projects/x', art/'bin/yocto/x86_64/simapp_iapp',
                   results/'recordings/robotd-sil-20261217-063108-736632/a.mcap',
                   results/'recordings/robotd-sil-20261217-063108-736632.goal.json']
        kept = [art/'bin/yocto/x86_64/duck_bridge', results/'recordings/robotd-hardware-20261217-063108-736632/a.mcap',
                results/'recordings/microduck-observe-20261217-050813-909276/a.mcap',
                results/'sessions/old/bench-20261217-063108-736632/a.mcap', results/'training/goal/model.onnx']
        cache = art/'cmake/cccccccccccccccc/sil-zenoh/CMakeCache.txt'
        for path in removed + kept + [cache]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('DUCK_NAME:UNINITIALIZED=simapp_iapp\n' if path == cache else 'x')
        listing = self.cli('duck', 'sim', 'reset', '--dry-run')
        for path in removed[1:] + [cache.parent]:
            self.assertIn(str(path.parent if path.suffix == '.mcap' else path), listing)
        for path in kept:
            self.assertNotIn(str(path.parent if path.suffix == '.mcap' else path), listing)
        subprocess.run([self.root/'sdk/duck', 'sim', 'reset'], input='Yes\n', text=True, cwd=self.root,
                       capture_output=True, check=True)
        for path in removed + [cache]:
            self.assertFalse(path.exists(), path)
        for path in kept:
            self.assertTrue(path.exists(), path)
        # completion: duck bench offers only CMake apps of the earlier SDK; duck learn is listed
        self.cli('duck', 'project', 'new', 'oldapp', '--cmake')
        script = (f'source {self.root}/sdk/tools/robot-completion.bash; export PATH={self.root}/sdk:$PATH\n'
                  't(){ COMP_WORDS=("$@"); COMP_CWORD=$(( ${#COMP_WORDS[@]} - 1 )); _robot_sdk_complete; echo "${COMPREPLY[*]}"; }\n'
                  't duck bench ""; t duck l; t duck project build iapp ""; t duck project new x ""')
        lines = subprocess.run(['bash', '-c', script], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(lines[0].split(), ['oldapp'])
        self.assertIn('learn', lines[1].split())
        self.assertEqual(lines[2].split(), ['--sim', '--backend'])
        self.assertEqual(sorted(lines[3].split()), ['--algorithm', '--cmake', '--example', '--from', '--model', '--training'])

    def test_s1_ball_worlds(self):
        self.cli('s1', 'project', 'new', 'app', 'arenaapp')
        self.cli('s1', 'project', 'generate', 'arenaapp')
        (self.root/'sdk/tools/s1-session-app').write_text(
            '#!/bin/sh\necho "$S1_SIM_WORLD $S1_SIM_BALL $S1_SIM_BALL_AT $S1_SIM_BALL_COLOR"\n')
        for world in ('ball', 'ball-panels', 'ball-dark', 'ball-court'):
            out = self.cli('s1', 'sim', 'arenaapp', '--world', world, '--ball', 'line',
                           '--ball-at', '0.8,-0.2', '--ball-color', 'cyan')
            self.assertIn(world + ' line 0.8,-0.2 cyan', out)
        self.cli('s1', 'sim', 'arenaapp', '--world', 'arena', '--ball', 'static', ok=False)
        self.cli('s1', 'sim', 'arenaapp', '--world', 'ball-panels', '--ball-at', 'bad', ok=False)

        scene = self.root / 'multi.json'
        scene.write_text('{"background":"ball-dark","objects":[]}')
        (self.root/'sdk/tools/s1-session-app').write_text(
            '#!/bin/sh\necho "$S1_SIM_WORLD $S1_SIM_OBJECTS"\n')
        self.assertIn('ball-dark []', self.cli('s1','sim','arenaapp','--world-file',scene))
        self.cli('s1','sim','arenaapp','--world-file',scene,'--world','arena',ok=False)
        scene.write_text('{"objects":[{"type":"sphere"}]}')
        self.cli('s1','sim','arenaapp','--world-file',scene,ok=False)

    def test_sim_defaults(self):
        self.cli('s1', 'project', 'new', 'app', 'demoapp')
        self.cli('s1', 'project', 'generate', 'demoapp')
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

    def run_s1(self, *args):
        return subprocess.run([self.root/'sdk/s1', *args], cwd=self.root, capture_output=True, text=True)

    def old_template(self, version):
        """CMakeLists.txt as s1 project new copied it before the version line, rebuilt from today's template."""
        import sys
        # 一時ツリー削除後にも参照されるモジュールはリポジトリ側から読む。
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'policy'))
        try:
            import app_io
        finally:
            sys.path.pop(0)
        text = app_io.cmake_template().split('\n', 1)[1]  # without the version line
        for step in range(app_io.CMAKE_VERSION, version, -1):
            for old, new, _ in app_io.CMAKE_STEPS.get(step, ()):
                text = text.replace(new, old)
        # The same bytes as in git (72d4f16 and b2175a6), checked by the digest the SDK recognises.
        self.assertEqual(app_io.CMAKE_KNOWN.get(hashlib.sha256(text.encode()).hexdigest()), version)
        return text

    def test_cmake_migration(self):
        app = self.root/'workspace/s1/app/myapp'
        cmake, template = app/'CMakeLists.txt', (self.root/'sdk/policy/s1_app/CMakeLists.txt').read_text()
        self.cli('s1', 'project', 'new', 'myapp')
        self.assertEqual(cmake.read_text(), template)
        self.assertTrue(template.startswith('# s1-app-template 3 '))
        self.cli('s1', 'project', 'generate', 'myapp')
        old = self.old_template(1)  # the template before b2175a6: no robomaster_msgs under ROS 2
        self.assertNotIn('ROBOT_ROS2_PACKAGES', old)

        # Unedited old template: replaced at generate, build and new, with a backup.
        for command in (('project', 'generate', 'myapp'), ('project', 'build', 'myapp', '--sim'),
                        ('project', 'new', 'myapp')):
            with self.subTest(command=command):
                for backup in app.glob('CMakeLists.txt.bak*'):
                    backup.unlink()
                cmake.write_text(old)
                result = self.run_s1(*command)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('古いひな形（版 1）', result.stderr)
                self.assertEqual(cmake.read_text(), template)
                self.assertEqual((app/'CMakeLists.txt.bak').read_text(), old)
        # The b2175a6 template had today's content without the version line.
        cmake.write_text(self.old_template(2))
        self.cli('s1', 'project', 'build', 'myapp', '--sim')
        self.assertEqual(cmake.read_text(), template)

        # Edited old template: never changed behind the user's back, only reported.
        for backup in app.glob('CMakeLists.txt.bak*'):
            backup.unlink()
        mine = old.replace('add_executable(s1_app main.cpp', 'add_executable(s1_app main.cpp extra.cpp')
        cmake.write_text(mine)
        for command in (('project', 'build', 'myapp', '--sim'), ('project', 'generate', 'myapp'),
                        ('project', 'new', 'myapp'), ('sim', 'myapp')):
            with self.subTest(command=command):
                result = self.run_s1(*command)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('s1 project migrate myapp', result.stderr)
                self.assertIn('robomaster_msgs', result.stderr)
                self.assertEqual(cmake.read_text(), mine)
        self.assertFalse(list(app.glob('CMakeLists.txt.bak*')))
        diff = self.cli('s1', 'project', 'migrate', 'myapp', '--dry-run')
        self.assertIn('+  foreach(package ${ROBOT_SIGNAL_LIBS} ${ROBOT_ROS2_PACKAGES})', diff)
        self.assertEqual(cmake.read_text(), mine)
        self.assertIn('自分で書き足した部分はそのまま', self.cli('s1', 'project', 'migrate', 'myapp'))
        migrated = cmake.read_text()
        self.assertIn('main.cpp extra.cpp', migrated)                     # the user's edit stays
        self.assertIn('${ROBOT_SIGNAL_LIBS} ${ROBOT_ROS2_PACKAGES}', migrated)
        self.assertTrue(migrated.startswith('# s1-app-template 3'))
        self.assertEqual(migrated.replace('main.cpp extra.cpp', 'main.cpp'), template)
        self.assertEqual((app/'CMakeLists.txt.bak').read_text(), mine)
        self.assertIn('最新', self.cli('s1', 'project', 'migrate', 'myapp'))
        result = self.run_s1('project', 'build', 'myapp', '--sim')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('migrate', result.stderr)

        # The lines the update changes were rewritten: only an explicit --replace, keeping both backups.
        manual = old.replace('foreach(package ${ROBOT_SIGNAL_LIBS})', 'foreach(pkg ${ROBOT_SIGNAL_LIBS})')
        cmake.write_text(manual)
        result = self.run_s1('project', 'migrate', 'myapp')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--replace', result.stdout)
        self.assertEqual(cmake.read_text(), manual)
        self.cli('s1', 'project', 'migrate', 'myapp', '--replace')
        self.assertEqual(cmake.read_text(), template)
        self.assertEqual((app/'CMakeLists.txt.bak').read_text(), mine)
        self.assertEqual((app/'CMakeLists.txt.bak2').read_text(), manual)

        # A missing file is written again. Training projects have no CMakeLists.txt.
        cmake.unlink()
        self.cli('s1', 'project', 'generate', 'myapp')
        self.assertEqual(cmake.read_text(), template)
        self.cli('s1', 'project', 'new', 'mytrain', '--training')
        self.cli('s1', 'project', 'migrate', 'mytrain', ok=False)
        self.cli('s1', 'project', 'migrate', 'missing', ok=False)

    def test_s1_completion_of_new_options(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
        try:
            import robot_config
        finally:
            sys.path.pop(0)
        devices = ' '.join(robot_config.OPTIONS['s1']['train.device'][1])  # the one list of devices
        self.cli('s1', 'project', 'new', 'myapp')
        script = ('source sdk/tools/robot-completion.bash; COMP_WORDS=(sdk/s1 "$@"); COMP_CWORD=$#; '
                  '_robot_sdk_complete; printf "%s " "${COMPREPLY[@]}"')
        for words, expected in [('project mig', 'migrate'), ('project migrate my', 'myapp'),
                                ('project migrate myapp --d', '--dry-run'), ('project migrate myapp --r', '--replace'),
                                ('train x --device ', devices), ('config set train.device ', devices),
                                ('sim myapp --se', '--seconds')]:
            with self.subTest(words=words):
                argv = words.split() + ([''] if words.endswith(' ') else [])
                result = subprocess.check_output(['bash', '-c', script, 'bash', *argv], cwd=self.root, text=True)
                self.assertEqual(result.strip(), expected)
        usage = self.cli('s1', 'help')
        self.assertIn('s1 project migrate NAME', usage)
        self.assertIn('[--parallel N] [--device auto|cpu|gpu]', usage)

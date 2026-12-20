"""S1 command line on the paths that go wrong: Japanese messages, no tracebacks, Ctrl-C, Docker, broken files.

Runs the real sdk/s1 and s1-project in a private tree with stubs for Docker, the build and the training
workflow (no Docker daemon, device or ROS 2 needed)."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

FILES = ['s1', 'tools/s1-project', 'tools/s1_world_options.py', 'tools/cli_guard.py', 'tools/robot_config.py', 'tools/s1_sim_units.py',
         'tools/s1_project_device.py', 'policy/signal_io.py', 'policy/app_io.py', 'policy/signals.yaml',
         'policy/s1_lwrcl/io.yaml', 'sim/learning/s1/train.py', 'sim/learning/s1/model_io.py']
TREES = ['sdk/policy/s1_app', 'sdk/sim/learning/s1/packages']

# The fake training workflow behind `s1 policy train` (sdk/tools/s1-policy). STUB says what it does.
POLICY = r'''#!/usr/bin/env python3
import os, sys, time
mode = os.environ.get('STUB', 'ok')
if mode == 'user-error':
    sys.stderr.write('Traceback (most recent call last):\n'
                     '  File "/sdk/sim/learning/s1/s1_learning.py", line 793, in main\n'
                     '    net = user_train.train(run)\n'
                     '  File "/robo-dev-env/workspace/s1/training/mytrain/train.py", line 140, in train\n'
                     '    scale = 1 / 0\n'
                     'ZeroDivisionError: division by zero\n')
    sys.exit(1)
if mode == 'slow':
    print('training', flush=True)
    try:
        time.sleep(60)
    except KeyboardInterrupt:
        sys.stderr.write('Traceback (most recent call last):\n  File "/sdk/x.py", line 1, in <module>\n'
                         'KeyboardInterrupt\n')
        sys.exit(130)
print('stub', *sys.argv[1:])
'''

# docker: `info` fails with DOCKER=down, `image inspect` fails with DOCKER=no-image.
DOCKER = r'''#!/bin/sh
case "$1" in
  info) [ "$DOCKER" = down ] && { echo 'Cannot connect to the Docker daemon at unix:///nonexistent.sock. Is the docker daemon running?' >&2; exit 1; }
        echo 27.0 ;;
  image) [ "$DOCKER" = no-image ] && { echo 'Error: No such image' >&2; exit 1; } ;;
esac
exit 0
'''


class S1Failures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = Path(__file__).resolve().parents[1]
        for name in FILES:
            dest = self.root/'sdk'/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source/name, dest)
        for name in TREES:
            shutil.copytree(source.parent/name, self.root/name)
        stubs = {'build': '#!/bin/sh\necho "$@"\n', 'learn': '#!/bin/sh\necho "$@"\n',
                 'tools/s1-session-app': '#!/bin/sh\necho "$@"\n', 'tools/s1-policy': POLICY}
        for name, text in stubs.items():
            path = self.root/'sdk'/name
            path.write_text(text)
            path.chmod(0o755)
        self.bin = self.root/'bin'
        self.bin.mkdir()
        (self.bin/'docker').write_text(DOCKER)
        (self.bin/'docker').chmod(0o755)
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}', PYTHONDONTWRITEBYTECODE='1')
        self.env.pop('S1_ID', None)

    def s1(self, *args, code=0, **env):
        result = subprocess.run([self.root/'sdk/s1', *args], cwd=self.root, capture_output=True, text=True,
                                env=dict(self.env, **env))
        text = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, text)
        self.assertNotIn('Traceback', text)
        return text

    def training(self, key='mytrain'):
        self.s1('project', 'new', key, '--training', '--example', 'goal')
        return self.root/'workspace/s1/training'/key

    def inference_app(self, key='myinf'):
        folder = self.root/'workspace/s1/app'/key
        folder.mkdir(parents=True)
        (folder/'project.json').write_text(json.dumps(dict(type='app', version=2, template='inference', target='s1_app',
                                                           middleware='lwrcl', training='mytrain', runtime='zenoh-peer')))
        return folder

    def test_goal_range_is_checked_up_front(self):  # G7
        self.inference_app()
        text = self.s1('sim', 'myinf', '--x', '0.5', '--y', '0', code=2)
        self.assertIn('5 cm より遠く 30 cm 以内', text)
        self.assertIn('50.0 cm', text)
        self.s1('sim', 'myinf', '--x', '0.01', '--y', '0', code=2)
        self.assertIn('0.30 m 以内', self.s1('sim', '--help'))
        self.assertIn('±4 rad/s', self.s1('train', '--help'))  # G8: the wheel limit in the user's units

    def test_docker_daemon_and_image_are_told_apart(self):  # G11
        self.training()
        self.assertIn('Docker デーモンに接続できません', self.s1('train', 'mytrain', code=1, DOCKER='down'))
        self.assertIn('学習イメージ robot-dev-s1-sim:jazzy がありません', self.s1('train', 'mytrain', code=1, DOCKER='no-image'))
        self.inference_app()
        self.assertIn('Docker デーモンに接続できません', self.s1('sim', 'myinf', '--x', '0.2', code=1, DOCKER='down'))
        self.s1('project', 'new', 'myapp')
        self.s1('project', 'generate', 'myapp')
        self.assertIn('Docker デーモンに接続できません', self.s1('project', 'build', 'myapp', '--sim', code=1, DOCKER='down'))

    def test_existing_names_and_unknown_projects(self):  # G15, G26
        self.training()
        results = self.root/'workspace/s1/results/training/mytrain'
        results.mkdir(parents=True)
        (results/'manifest.json').write_text('{}')
        self.assertIn('がすでにあります', self.s1('train', 'mytrain', code=2))
        self.s1('project', 'new', 'myapp')
        self.assertIn('myapp はすでにあり、学習済みモデルのないアプリです', self.s1('project', 'new', 'myapp', '--from', 'mytrain', code=1))
        self.assertIn('というコマンドもプロジェクトもありません', self.s1('nosuch', code=1))
        self.assertIn('nosuch というプロジェクトはありません', self.s1('train', 'nosuch', code=1))
        self.assertIn('nosuch というプロジェクトはありません', self.s1('project', 'status', 'nosuch', '--sim', code=1))
        self.assertIn('--io のファイル', self.s1('project', 'new', 'x', '--from', 'mytrain', '--io', 'missing.yaml', code=2))

    def test_host_cannot_manage_desktop_processes(self):
        self.s1('project', 'new', 'myapp')
        self.s1('project', 'generate', 'myapp')
        self.assertIn('開発デスクトップ', self.s1('project', 'start', 'myapp', '--sim', code=1))

    def test_broken_project_json(self):  # G16
        self.training()
        self.s1('project', 'new', 'myapp')
        broken = self.root/'workspace/s1/app/myapp/project.json'
        broken.write_text('{bad')
        text = self.s1('project', 'info', 'myapp', code=1)
        self.assertIn(f'{broken} を JSON として読めません', text)
        text = self.s1('project', 'list', code=1)
        self.assertIn('mytrain', text)  # the other projects are still listed
        self.assertIn(str(broken), text)

    def test_broken_io_yaml_names_the_file(self):  # G15
        self.s1('project', 'new', 'myapp')
        io = self.root/'workspace/s1/app/myapp/io.yaml'
        io.write_text('outputs: [\n')
        text = self.s1('project', 'generate', 'myapp', code=1)
        self.assertIn(f'{io} を YAML として読めません（2 行', text)
        io.unlink()
        self.assertIn(f'{io} がありません', self.s1('project', 'generate', 'myapp', code=1))

    def test_help_is_japanese(self):  # G14, G22
        self.assertIn('アプリの作成', self.s1('help'))
        self.assertIn('s1 demo', self.s1('demo', '--help'))
        self.assertIn('s1 io', self.s1('io', '--help'))
        text = self.s1('project', '--help')
        self.assertIn('アプリを機体用にビルド', text)
        self.assertIn('停止状態で登録する', text)

    def test_completion_lists(self):  # G24
        self.training('trained')
        self.training('fresh')
        (self.root/'workspace/s1/results/training/trained').mkdir(parents=True)
        (self.root/'workspace/s1/results/training/trained/manifest.json').write_text('{}')
        self.s1('project', 'new', 'myapp')
        names = self.s1('project', 'list', '--complete', 'train').split()
        self.assertIn('fresh', names)
        self.assertNotIn('trained', names)  # already trained: s1 train would refuse it
        self.assertEqual(self.s1('project', 'list', '--complete', 'from').split(), ['trained'])
        self.assertIn('myapp', self.s1('project', 'list', '--complete', 'sim').split())

    def test_stale_input_timeout_is_on(self):  # G30
        io = (self.training_blank()/'io.yaml').read_text()
        self.assertIn('\n  timeout_ms: {default: 200}', io)

    def training_blank(self):
        self.s1('project', 'new', 'blank', '--training')
        return self.root/'workspace/s1/training/blank'

    def test_user_code_traceback_is_kept_with_a_summary(self):  # G20
        self.training()
        result = subprocess.run([self.root/'sdk/s1', 'train', 'mytrain'], cwd=self.root, capture_output=True, text=True,
                                env=dict(self.env, STUB='user-error'))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('ZeroDivisionError', result.stderr)  # their own traceback stays
        self.assertIn('train.py の 140 行目（自分のコード）でエラーになりました', result.stderr)
        self.assertIn('s1 train mytrain', result.stderr.splitlines()[-1])

    def test_ctrl_c(self):  # G17
        self.training()
        proc = subprocess.Popen([self.root/'sdk/s1', 'train', 'mytrain'], cwd=self.root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=dict(self.env, STUB='slow'),
                                start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        deadline = time.monotonic() + 30
        while 'training' not in proc.stdout.readline():
            self.assertLess(time.monotonic(), deadline)
        os.killpg(proc.pid, signal.SIGINT)  # what the terminal does on Ctrl-C
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 130, err)
        self.assertNotIn('Traceback', err)
        self.assertIn('中断しました', err)


if __name__ == '__main__':
    unittest.main()

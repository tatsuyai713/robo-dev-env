"""Test the SIM-only training pipeline in a private workspace without Docker or hardware."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class Pipeline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        sdk = base/'sdk'
        for name in ('duck', 'tools/duck_project.py', 'tools/duck_peers.py', 'tools/cli_guard.py',
                     'tools/robot_config.py', 'tools/duck_pipeline.py', 'tools/duck_workflow.py'):
            (sdk/name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copy(Path(__file__).resolve().parents[1]/name, sdk/name)
        self.cli = sdk/'test_cli'
        shutil.copy(sdk/'duck', self.cli)
        (sdk/'duck').write_text('#!/bin/sh\nexit 93\n')
        self.source = base/'workspace/microduck/training/demo'
        self.result = base/'workspace/microduck/results/training/demo'

    def command(self, *args, status=0):
        run = subprocess.run([sys.executable, self.cli, 'workflow', 'demo', *args],
                             text=True, capture_output=True)
        self.assertEqual(run.returncode, status, run.stderr)
        return run.stdout

    def trained(self):
        self.source.mkdir(parents=True)
        self.result.mkdir(parents=True)
        (self.source/'project.json').write_text(json.dumps(dict(robot='microduck', type='training',
                                                               version=2, example='ppo', model='wide')))
        names = ('train.py', 'task.py', 'reward.py', 'model.py', 'io.yaml')
        for key in names:
            (self.source/key).write_text(key)
        files = {}
        for key in (*names, 'model.onnx', 'model.pt', 'reference.npz'):
            (self.result/key).write_text(key)
            files[key] = sha256(key.encode()).hexdigest()
        (self.result/'manifest.json').write_text(json.dumps(dict(version=1, robot='microduck', algorithm='ppo',
            iterations=2, engine='mujoco', requested_device='cpu', files=files)))

    def test_direct_joint_workflow(self):
        text = self.command('--algorithm', 'joints', '--dry-run')
        self.assertIn('duck project new demo --training --example joints', text)
        self.assertIn('duck train demo --engine mujoco', text)
        for stage in ('zero', 'walk'):
            self.assertIn(f'duck sim demo --stage {stage} --seconds 10.0', text)
        self.assertNotIn('--from', text)
        self.assertNotIn('duck verify', text)

    def test_joint_resume_requires_same_world(self):
        self.trained()
        (self.source/'project.json').write_text(json.dumps(dict(example='joints')))
        (self.result/'manifest.json').write_text(json.dumps(dict(algorithm='joints')))
        for folder in (self.source, self.result):
            (folder/'training.json').write_text('{}')
        self.command('--resume', '--dry-run')
        (self.source/'world.json').write_text('{"objects":[]}')
        self.command('--resume', '--dry-run')
        (self.source/'world.json').write_text('{"blocks":[]}')
        self.command('--resume', '--dry-run')
        step = dict(blocks=[dict(position=[.35, 0., .01], size=[.2, .6, .02])])
        (self.source/'world.json').write_text(json.dumps(step))
        self.command('--resume', '--dry-run', status=1)
        (self.result/'world.json').write_text(json.dumps(step, indent=2))
        self.command('--resume', '--dry-run')

    def test_dry_run(self):
        text = self.command('--dry-run', '--model', 'wide', '--parallel', '8', '--iterations', '2')
        self.assertIn('--algorithm ppo --model wide', text)
        self.assertIn('duck train demo', text)
        # MuJoCo by default, as duck project new --training and duck train (Isaac needs ACCEPT_EULA=Y)
        self.assertRegex(text, r'duck train demo .*--engine mujoco')
        self.assertIn('duck verify demo --sim', text)
        self.assertIn('duck evaluate demo --engine mujoco', text)
        self.assertIn('duck review demo', text)
        self.assertNotIn('deploy', text)
        self.assertFalse(self.source.exists())
        self.command('--deploy', status=2)
        self.command('--dry-run', '--x', 'nan', status=2)

    def test_isaac_workflow(self):
        from unittest.mock import patch
        with patch.dict(os.environ, ACCEPT_EULA='Y'):
            text = self.command('--dry-run', '--engine', 'isaac')
        self.assertIn('duck evaluate demo --engine isaac', text)
        self.assertNotIn('--engine mujoco', text)

    def test_resume(self):
        self.trained()
        text = self.command('--resume', '--dry-run', '--until', 'verify', '--iterations', '2')
        self.assertNotIn('duck train', text)
        self.assertNotIn('duck evaluate', text)
        from unittest.mock import patch
        with patch.dict(os.environ):
            os.environ.pop('ACCEPT_EULA', None)
            self.command('--resume', '--engine', 'isaac', status=2)  # stops before anything runs
            os.environ['ACCEPT_EULA'] = 'Y'
            self.command('--resume', '--engine', 'isaac', status=1)  # the saved result was trained with MuJoCo
        self.command('--resume', '--model', 'compact', status=1)
        self.command('--resume', '--iterations', '3', status=1)
        self.command('--resume', '--device', 'gpu', status=1)
        self.command('--resume', '--algorithm', 'cem', status=1)
        self.command('--dry-run', status=1)

    def test_hooks(self):
        self.trained()
        for root in (self.source, self.result):
            for key in ('task.py', 'reward.py'):
                (root/key).write_text('changed')
                self.command('--resume', '--dry-run', status=1)
                (root/key).write_text(key)


if __name__ == '__main__':
    unittest.main()

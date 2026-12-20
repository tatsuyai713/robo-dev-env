"""Exercise Microduck trained-name commands against a fake project CLI, without hardware."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.sdk = root/'sdk'
        self.work = root/'workspace/microduck'
        source = Path(__file__).resolve().parents[1]
        for name in ('duck', 'tools/duck_project.py', 'tools/cli_guard.py', 'tools/robot_config.py',
                     'tools/duck_peers.py', 'tools/duck_workflow.py'):
            target = self.sdk/name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source/name, target)
        self.app = self.work/'app/demo-app'
        self.app.mkdir(parents=True)
        folder = self.work/'results/training/demo'
        folder.mkdir(parents=True)
        def files(base, names):
            for name in names:
                (base/name).write_bytes(b'test')
            return {name: sha256(b'test').hexdigest() for name in names}
        trained = files(folder, ('model.py', 'train.py', 'model.onnx', 'model.pt', 'reference.npz', 'io.yaml'))
        (folder/'manifest.json').write_text(json.dumps(dict(robot='microduck', version=1, engine='isaac',
                                                           seed=1, files=trained)))
        (self.app/'project.json').write_text(json.dumps(dict(type='app', training='demo', version=2)))
        self.model = dict(training='demo', onnx_sha256=trained['model.onnx'],
                          files=files(self.app, ('model.c', 'model.hpp', 'model_reference.hpp')))
        (self.app/'model.json').write_text(json.dumps(self.model))
        self.binary = root/'dev-env/artifacts/bin/yocto/x86_64/simapp_demo-app'
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text('test')
        # Exercise actual dispatcher, replace only nested duck calls.
        (self.sdk/'test_cli').write_text((self.sdk/'duck').read_text())
        (self.sdk/'duck').write_text('#!/bin/sh\necho "$@"\n')

    def cli(self, *args, status=0):
        p = subprocess.run([sys.executable, self.sdk/'test_cli', *args], capture_output=True, text=True)
        self.assertEqual(p.returncode, status, p.stderr)
        return p.stdout

    def test_sim_only(self):
        self.assertEqual(self.cli('build', 'demo', '--sim').strip(), 'project build demo-app --sim')
        self.assertEqual(self.cli('deploy', 'demo', '--sim').strip(), 'project deploy demo-app --sim')
        self.cli('deploy', 'demo', '--sim', 'user@example', status=2)
        self.cli('verify', 'demo', status=2)
        self.cli('verify', 'demo', '--sim', status=1)
        (self.sdk/'duck').write_text('#!/bin/sh\necho "1/1 Test #1: self_test .... Passed"\n')
        self.cli('verify', 'demo', '--sim')
        run = json.loads(self.cli('review', 'demo', '--json'))['runs'][-1]
        self.assertTrue(run['success'])
        self.assertEqual(run['binary_sha256'], sha256(b'test').hexdigest())

    def test_mismatch_and_empty_trial(self):
        self.assertIn('sim demo-app --engine isaac', self.cli('play', 'demo', '--engine', 'isaac', status=1))
        self.assertIn('sim demo-app --engine mujoco', self.cli('play', 'demo', '--engine', 'mujoco', status=1))
        self.cli('evaluate', 'demo', '--x', 'nan', status=2)
        self.cli('evaluate', 'demo', status=1)
        self.assertFalse(json.loads(self.cli('review', 'demo', '--json'))['runs'][0]['success'])
        self.model['onnx_sha256'] = 'other'
        (self.app/'model.json').write_text(json.dumps(self.model))
        self.assertEqual(self.cli('build', 'demo', '--sim', status=1), '')

    def test_first_hit_does_not_imply_hold(self):
        results = self.work/'results/recordings'
        bag = results/'robotd-sil-123'
        bag.mkdir(parents=True)
        (bag/'data.mcap').write_bytes(b'recording')
        # A stand-in duck sim hands its result over as duck_project.sim_result does (DUCK_SIM_RESULT), and prints
        # only text for people: evaluate must not depend on that text (test_app_cli runs the real duck sim).
        (self.sdk/'duck').write_text(
            '#!/bin/sh\necho "SIM OK  duck sim demo-app: 終わりました。記録（MCAP）: ' f'{bag}/data.mcap"\n'
            f'''printf '{{"version": 1, "exit_code": 0, "mcap": "{bag}/data.mcap", "recording": "{bag}"}}' '''
            '> "$DUCK_SIM_RESULT"\n')
        for held in [False, True]:
            bag.with_suffix('.goal.json').write_text(json.dumps(dict(goal=[.8, 0], fallen=False,
                                                                     ended_early=held, success=True)))
            self.cli('evaluate', 'demo', status=0 if held else 1)
            receipt = json.loads(self.cli('review', 'demo', '--json'))['runs'][-1]
            self.assertEqual(receipt['success'], held)
            self.assertEqual(receipt['engine'], 'isaac')


if __name__ == '__main__':
    unittest.main()

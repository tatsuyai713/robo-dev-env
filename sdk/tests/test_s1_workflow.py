"""S1 training workflow: pass criteria, waiting for a busy experiment, and the onnx2c build lock."""
import argparse
import fcntl
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest.mock import patch

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'sim/learning/s1'))
sys.path.insert(0, str(SDK/'tools'))
import workflow  # noqa: E402
import robot_config  # noqa: E402


class PassCriteria(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(workflow.pass_criteria('{"min": {"success_rate": 0.9}}'), {'min': {'success_rate': 0.9}})
        for bad in ('[]', '{}', '{"min": {}}', '{"min": {"a": "1"}}', '{"min": {"a": true}}',
                    '{"least": {"a": 1}}', '{"min": {"a": NaN}}', 'not json'):
            with self.subTest(bad=bad), self.assertRaises(argparse.ArgumentTypeError):
                workflow.pass_criteria(bad)

    def test_judge(self):
        criteria = {'min': {'success_rate': 0.9}, 'max': {'contacts': 0}}
        self.assertEqual(workflow.judge({'success_rate': 0.95, 'contacts': 0}, criteria), [])
        self.assertEqual(workflow.judge({'success_rate': 0.9, 'contacts': 0}, criteria), [])  # bounds included
        failed = workflow.judge({'success_rate': 0.5, 'contacts': 2}, criteria)
        self.assertEqual(len(failed), 2)
        self.assertIn('success_rate = 0.5（合格は 0.9 以上）', failed[0])
        self.assertIn('contacts = 2（合格は 0 以下）', failed[1])
        self.assertIn('ある成績: contacts', workflow.judge({'contacts': 0}, criteria)[0])
        self.assertIn('evaluate', workflow.judge(None, criteria)[0])  # evaluate() returned nothing

    def test_device_default_has_one_source(self):
        # s1 policy train, s1 train and s1 config agree on the default device.
        default, choices = robot_config.OPTIONS['s1']['train.device'][:2]
        self.assertEqual((workflow.DEVICE_DEFAULT, workflow.DEVICES), (default, choices))


class Gate(unittest.TestCase):
    """execute() of a generated project, with the training itself replaced."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        source = self.root/'work/s1/training/demo'
        source.mkdir(parents=True)
        (source/'project.json').write_text(json.dumps({'type': 'training', 'version': 2}))
        self.results = self.root/'results'
        self.evaluation = None
        fake = types.SimpleNamespace(load=lambda run: {'engine': 'planar', 'evaluation': self.evaluation},
                                     convert=lambda run: ('', '', 0.0, {}))
        for patcher in (patch.object(workflow, 'WORK', self.root/'work'),
                        patch.object(workflow, 'RESULTS', self.results),
                        patch.object(workflow, 'call', lambda *a, **k: (self.results/'training/demo').mkdir(parents=True)),
                        patch.dict(sys.modules, s1_learning=fake),
                        patch.dict(os.environ, S1_TRAIN_PROJECT='demo')):
            patcher.start()
            self.addCleanup(patcher.stop)

    def train(self, criteria):
        args = argparse.Namespace(run='demo', mode='train', seed=1, physics_generations=1, parallel=1, device='cpu',
                                  engine='planar', iterations=None, pass_criteria=criteria)
        out = io.StringIO()
        with patch('sys.stdout', out):
            workflow.execute(args)
        return out.getvalue()

    def test_missing_manifest_allows_retry(self):
        run = self.results/'training/demo'
        for partial in (False, True):
            def interrupted(path):
                if partial:
                    (path/'metrics.jsonl').write_text('{}')
                raise FileNotFoundError('manifest.json')
            with patch.object(sys.modules['s1_learning'], 'load', interrupted), self.assertRaises(FileNotFoundError):
                self.train(None)
            self.assertFalse(run.exists())
            self.assertEqual(len(list(run.parent.glob('demo.interrupted-*/metrics.jsonl'))), int(partial))
        self.train(None)
        self.assertTrue(run.exists())

    def test_killed_container_preserves_partial_metrics_and_allows_retry(self):
        run = self.results/'training/demo'

        def killed(*args, **kwargs):
            run.mkdir(parents=True)
            (run/'metrics.jsonl').write_text('{"epoch": 1}\n')
            raise subprocess.CalledProcessError(137, 'docker')

        with patch.object(workflow, 'call', killed), patch('sys.stderr', io.StringIO()) as err:
            with self.assertRaises(SystemExit) as stopped:
                self.train(None)
        self.assertEqual(stopped.exception.code, 137)
        self.assertFalse(run.exists())
        kept, = run.parent.glob('demo.interrupted-*')
        self.assertIn(str(kept), err.getvalue())
        self.train(None)
        self.assertTrue(run.is_dir())
        self.assertEqual((kept/'metrics.jsonl').read_text(), '{"epoch": 1}\n')
        with self.assertRaises(FileExistsError):
            self.train(None)

    def test_passes(self):
        self.evaluation = {'success_rate': 1.0}
        self.assertIn('満たしています', self.train({'min': {'success_rate': 0.9}}))
        self.assertTrue((self.results/'training/demo').is_dir())

    def test_without_criteria(self):
        self.evaluation = {'success_rate': 0.0}
        self.assertNotIn('合格', self.train(None))

    def test_fails(self):
        self.evaluation = {'success_rate': 0.25}
        with self.assertRaises(SystemExit) as failure:
            self.train({'min': {'success_rate': 0.9}})
        self.assertIn('success_rate = 0.25（合格は 0.9 以上）', str(failure.exception.code))
        # The name is free for the next attempt and the result stays for inspection.
        self.assertFalse((self.results/'training/demo').exists())
        kept = list((self.results/'training').glob('demo.failed-*'))
        self.assertEqual(len(kept), 1)
        self.assertIn(str(kept[0]), str(failure.exception.code))


class Waiting(unittest.TestCase):
    def test_second_command_waits(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock = Path(tmp)/'.demo.lock'
            holder = subprocess.Popen([sys.executable, '-c', 'import fcntl,sys,time\n'
                                       'f=open(sys.argv[1],"a"); fcntl.flock(f,fcntl.LOCK_EX); print("held",flush=True)\n'
                                       'sys.stdin.read()', str(lock)],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            self.addCleanup(holder.wait)
            self.addCleanup(holder.stdout.close)
            self.addCleanup(holder.stdin.close)
            self.assertEqual(holder.stdout.readline().strip(), 'held')
            entered, err = threading.Event(), io.StringIO()

            def second():
                with workflow.waiting(lock, 's1 train demo'):
                    entered.set()
            with patch('sys.stderr', err):
                thread = threading.Thread(target=second)
                thread.start()
                time.sleep(.3)
                self.assertFalse(entered.is_set())  # waits instead of failing with EAGAIN
                holder.stdin.close()
                thread.join(30)
            self.assertTrue(entered.is_set())
            self.assertFalse(lock.exists())
            self.assertIn('s1 train demo が実行中です。終わるまで待ちます', err.getvalue())
            self.assertIn('順番が来たので始めます', err.getvalue())

    def test_free_lock_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp, patch('sys.stderr', io.StringIO()) as err:
            with workflow.waiting(Path(tmp)/'.x.lock', 'x'), workflow.waiting(Path(tmp)/'.y.lock', 'y', shared=True):
                pass
            self.assertEqual(err.getvalue(), '')


class Onnx2cLock(unittest.TestCase):
    """dev-env/scripts/build-onnx2c: a second caller waits for the first build and uses its result."""
    def test_waits_for_running_build(self):
        if not shutil.which('flock'):
            self.skipTest('flock(1) is required')
        with tempfile.TemporaryDirectory() as tmp:
            dev = Path(tmp)/'dev-env'
            (dev/'scripts').mkdir(parents=True)
            (dev/'config').mkdir()
            shutil.copy2(SDK.parent/'dev-env/scripts/build-onnx2c', dev/'scripts')
            (dev/'config/sources.lock').write_text('onnx2c x y 0123abcd\n')
            # A build would fetch sources: make that fail loudly if the waiting caller ever tries.
            (dev/'scripts/fetch-sources').write_text('#!/bin/sh\necho fetch-called >&2\nexit 9\n')
            (dev/'scripts/fetch-sources').chmod(0o755)
            out = dev/'artifacts/onnx2c'
            out.mkdir(parents=True)
            with open(str(out)+'.lock', 'a') as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                waiter = subprocess.Popen([dev/'scripts/build-onnx2c'], stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True)
                time.sleep(.5)
                self.assertIsNone(waiter.poll())
                # The first build finishes while the second waits.
                (out/'onnx2c').write_text('#!/bin/sh\n')
                (out/'onnx2c').chmod(0o755)
                revision = subprocess.run("echo 0123abcd | sha256sum | cut -c1-16", shell=True,
                                          capture_output=True, text=True, check=True).stdout.strip()
                (out/'revision').write_text(revision)
            stdout, stderr = waiter.communicate(timeout=30)
            self.assertEqual(waiter.returncode, 0, stderr)
            self.assertEqual(stdout.strip(), str(out/'onnx2c'))
            self.assertIn('待ちます', stderr)
            self.assertNotIn('fetch-called', stderr)


if __name__ == '__main__':
    unittest.main()


class WorkflowEngine(unittest.TestCase):
    """s1 workflow trains PPO/SAC/BC with MuJoCo by default, as s1 project new --training and s1 train."""

    def run_workflow(self, *args, eula=None):
        env = {k: v for k, v in os.environ.items() if k != 'ACCEPT_EULA'}
        if eula:
            env['ACCEPT_EULA'] = eula
        return subprocess.run([sys.executable, '-B', SDK/'tools/s1_workflow.py', 'zzwfcheck', *args],
                              capture_output=True, text=True, env=env)

    def test_default_and_isaac(self):
        if (SDK.parent/'workspace/s1/training/zzwfcheck').exists():
            self.skipTest('zzwfcheck exists in the workspace')
        for algorithm in ('ppo', 'sac'):
            run = self.run_workflow('--dry-run', '--algorithm', algorithm)
            self.assertEqual(run.returncode, 0, run.stderr)
            for action in ('train zzwfcheck', 'evaluate zzwfcheck', 'sim zzwfcheck-app'):
                self.assertIn(f's1 {action} --engine mujoco', run.stdout)
        run = self.run_workflow('--engine', 'isaac')
        self.assertEqual(run.returncode, 2)
        self.assertIn('ACCEPT_EULA=Y', run.stderr)
        run = self.run_workflow('--dry-run', '--engine', 'isaac')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn('--engine mujoco', run.stdout)
        for action in ('train zzwfcheck', 'evaluate zzwfcheck', 'sim zzwfcheck-app'):
            self.assertIn(f's1 {action} --engine isaac', run.stdout)
        self.assertFalse((SDK.parent/'workspace/s1/training/zzwfcheck').exists())

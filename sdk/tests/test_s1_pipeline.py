import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import s1_workflow as flow


class Pipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        swap = patch.object(flow, 'WORK', self.root)
        swap.start()
        self.addCleanup(swap.stop)

    def run_flow(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            flow.workflow(flow.parse(['pilot', *args]))
        return output.getvalue()

    def trained(self):
        project = self.root/'training/pilot'
        project.mkdir(parents=True)
        (project/'project.json').write_text('{"example":"ppo"}')
        run = self.root/'results/training/pilot'
        run.mkdir(parents=True)
        files = {}
        for name in ('model.onnx', 'model.pt', 'reference.npz', 'train.py', 'model.py', 'io.yaml'):
            if name in ('model.py', 'train.py', 'io.yaml'):
                (project/name).write_bytes(b'test')
            (run/name).write_bytes(b'test')
            files[name] = hashlib.sha256(b'test').hexdigest()
        (run/'manifest.json').write_text(json.dumps(dict(version=3, engine='isaac', files=files, parallel=8)))
        return run

    def test_preview(self):
        text = self.run_flow('--dry-run', '--iterations', '12')
        self.assertIn('--iterations 12', text)
        self.assertIn('s1 sim pilot-app --engine mujoco', text)
        self.assertNotIn('deploy', text)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_model_selection(self):
        preview = self.run_flow('--dry-run', '--model', 'wide')
        self.assertIn('--algorithm ppo --model wide', preview)
        self.trained()
        with self.assertRaisesRegex(ValueError, '--model'):
            self.run_flow('--resume', '--model', 'wide')

    def test_rejects_swapped_model_on_resume(self):
        self.trained()
        project = self.root/'training/pilot'
        (project/'project.json').write_text('{"example":"ppo","model":"wide"}')
        (project/'model.py').write_bytes(b'wide')
        with self.assertRaisesRegex(ValueError, 'model.py'):
            self.run_flow('--resume', '--model', 'wide', '--until', 'train')

    def test_reuse_rejects_corrupt_or_missing_model(self):
        path = self.trained()/'model.onnx'
        self.run_flow('--resume', '--until', 'train')
        path.write_bytes(b'corrupt')
        with self.assertRaises(ValueError):
            self.run_flow('--resume', '--until', 'train')
        self.assertEqual(path.read_bytes(), b'corrupt')
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_flow('--resume', '--until', 'train')

    def test_resume_checks_isaac_scene(self):
        result = self.trained()
        source = self.root/'training/pilot/isaac_scene.py'
        args = ('--resume', '--until', 'train')
        source.write_bytes(b'scene')
        with self.assertRaisesRegex(ValueError, 'isaac_scene.py'):
            self.run_flow(*args)
        snapshot = result/'isaac_scene.py'
        snapshot.write_bytes(source.read_bytes())
        manifest = flow.read(result/'manifest.json')
        manifest['files'][snapshot.name] = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        (result/'manifest.json').write_text(json.dumps(manifest))
        self.run_flow(*args)
        source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'isaac_scene.py'):
            self.run_flow(*args)
        source.unlink()
        with self.assertRaisesRegex(ValueError, 'isaac_scene.py'):
            self.run_flow(*args)
        source.write_bytes(b'scene')
        snapshot.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'isaac_scene.py'):
            self.run_flow(*args)

    def test_resume_rejects_new_training_settings(self):
        self.trained()
        with self.assertRaises(ValueError):
            self.run_flow('--resume', '--parallel', '64')

    def test_rejects_missing_generated_c(self):
        run = self.trained()
        digest = flow.read(run/'manifest.json')['files']['model.onnx']
        app = self.root/'app/pilot-app'
        app.mkdir(parents=True)
        (app/'project.json').write_text('{"training":"pilot"}')
        (app/'model.json').write_text(json.dumps(dict(version=3, training='pilot', onnx_sha256=digest,
            files={'model.c': digest, 'model.hpp': digest})))
        score = dict(success_rate=1.)
        with patch.object(flow.subprocess, 'run') as execute:
            execute.return_value.stdout = json.dumps(dict(model_sha256=digest, nominal=score, stress=score))
            with self.assertRaisesRegex(ValueError, 'model.c'):
                self.run_flow('--resume', '--until', 'export')

    def test_gate_blocks_export(self):
        run = self.trained()
        summary = dict(model_sha256=flow.read(run/'manifest.json')['files']['model.onnx'],
                       nominal=dict(success_rate=1), stress=dict(success_rate=.5))
        with patch.object(flow.subprocess, 'run') as execute:
            execute.return_value.stdout = json.dumps(summary)
            with self.assertRaisesRegex(ValueError, 'stress'):
                self.run_flow('--resume', '--min-success', '.95')
            self.assertEqual(execute.call_count, 1)
            self.assertEqual(execute.call_args.args[0][1], 'evaluate')

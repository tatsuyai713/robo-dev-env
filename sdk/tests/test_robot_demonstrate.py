"""Synthetic goal demonstration datasets. Use only disposable students and tiny ONNX fixtures."""
from hashlib import sha256
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
import robot_demonstrate as demo


@unittest.skipUnless(all(find_spec(k) for k in ('numpy', 'onnx', 'onnxruntime', 'yaml')), 'desktop Python required')
class Demonstrations(unittest.TestCase):
    def setup_project(self, robot):
        import app_io
        from onnx import TensorProto, helper

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        student = root/'training/student'
        source = root/'results/training/teacher'
        source.mkdir(parents=True)
        student.mkdir(parents=True)
        template = 's1_app' if robot == 's1' else 'duck_app'
        shutil.copyfile(SDK/'policy'/template/'examples/goal/io.yaml', source/'io.yaml')
        shutil.copyfile(source/'io.yaml', student/'io.yaml')
        (student/'project.json').write_text(json.dumps(dict(robot=robot, type='training', version=2)))
        (source/'model.py').write_text('raise AssertionError("must not import")')
        io = app_io.describe(app_io.require_model(source/'io.yaml', robot)[1])
        n = len(io['outputs'])
        graph = helper.make_graph(
            [helper.make_node('Gather', ['x', 'indices'], ['y'], axis=1)], 'teacher',
            [helper.make_tensor_value_info('x', TensorProto.FLOAT, [1, 5])],
            [helper.make_tensor_value_info('y', TensorProto.FLOAT, [1, n])],
            initializer=[helper.make_tensor('indices', TensorProto.INT64, [n], list(range(n)))])
        model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 17)], ir_version=8)
        (source/'model.onnx').write_bytes(model.SerializeToString())
        files = {name: sha256((source/name).read_bytes()).hexdigest() for name in ['model.onnx', 'io.yaml']}
        (source/'manifest.json').write_text(json.dumps(dict(robot=robot, version=3 if robot == 's1' else 1,
                                                           io=io, files=files)))
        return root, source, student

    def test_deterministic_inference_and_no_overwrite(self):
        import numpy as np
        for robot, n in [('s1', 2), ('microduck', 4)]:
            with self.subTest(robot=robot):
                root, source, student = self.setup_project(robot)
                output, digest = demo.generate(root, robot, 'teacher', 'student', 128, 22)
                with np.load(output, allow_pickle=False) as data:
                    self.assertEqual(data['x'].shape, (128, 5))
                    self.assertEqual(data['x'].dtype, np.float32)
                    self.assertEqual(data['y'].dtype, np.float32)
                    np.testing.assert_array_equal(data['x'], demo.observations(robot, 128, 22))
                    np.testing.assert_array_equal(data['y'], data['x'][:, :n])
                    self.assertEqual(data['teacher_sha256'].item(), digest)
                    self.assertEqual(data['seed'].item(), 22)
                before = output.read_bytes()
                with self.assertRaises(ValueError):
                    demo.generate(root, robot, 'teacher', 'student', 90, 1)
                self.assertEqual(output.read_bytes(), before)

    def test_mismatch_and_tamper(self):
        root, source, student = self.setup_project('s1')
        interface = student/'io.yaml'
        interface.write_text(interface.read_text().replace('target.x, target.y', 'target.y, target.x'))
        with self.assertRaisesRegex(ValueError, '入出力'):
            demo.generate(root, 's1', 'teacher', 'student', 8, 42)
        (source/'model.onnx').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'manifest.json'):
            demo.generate(root, 's1', 'teacher', 'student', 8, 42)
        self.assertFalse((student/'demonstrations.npz').exists())


if __name__ == '__main__':
    unittest.main()

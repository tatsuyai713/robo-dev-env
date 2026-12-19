"""s1 project new --example ball-follow|ball-drive --from TRAINING uses only results that passed the export
gate (sdk/training/ball-follow/run) and were trained with the current camera model (optics.py). The nodes get
their networks the way every inference app does (io.yaml model:, onnx2c's model.c, model.hpp, model.json), and
the camera numbers of the floor check come from optics.py, not from hand copies."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

SDK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SDK/'tools'), str(SDK/'policy'), str(Path(__file__).resolve().parent)]
import ball_pair as pair  # noqa: E402

optics = pair.optics_module()
EXAMPLE = SDK/'examples/s1-ball-follow'
TRAINING = SDK/'training/ball-follow'


def tiny_networks(folder):
    """vision.onnx and plan.onnx with the signatures of the trained networks (image uint8 [1,360,1280] -> 7 values,
    9 values -> 7 values), small enough for a unit test. onnx2c converts them like the real ones."""
    import numpy as np
    import onnx
    from onnx import TensorProto, helper, numpy_helper
    vision = helper.make_graph(
        [helper.make_node('Cast', ['yuy2'], ['f'], to=TensorProto.FLOAT),
         helper.make_node('ReduceMean', ['f'], ['m'], axes=[1, 2], keepdims=0),
         helper.make_node('Reshape', ['m', 'shape'], ['r']),
         helper.make_node('Mul', ['r', 'scale'], ['detection'])], 'vision',
        [helper.make_tensor_value_info('yuy2', TensorProto.UINT8, [1, 360, 1280])],
        [helper.make_tensor_value_info('detection', TensorProto.FLOAT, [1, 7])],
        [numpy_helper.from_array(np.array([1, 1], dtype=np.int64), 'shape'),
         numpy_helper.from_array(np.arange(1, 8, dtype=np.float32)[None] / 100, 'scale')])
    plan = helper.make_graph(
        [helper.make_node('MatMul', ['inputs', 'w'], ['commands'])], 'plan',
        [helper.make_tensor_value_info('inputs', TensorProto.FLOAT, [1, 9])],
        [helper.make_tensor_value_info('commands', TensorProto.FLOAT, [1, 7])],
        [numpy_helper.from_array(np.arange(63, dtype=np.float32).reshape(9, 7) / 100, 'w')])
    for name, graph in (('vision', vision), ('plan', plan)):
        onnx.save(helper.make_model(graph, opset_imports=[helper.make_opsetid('', 13)]), folder/f'{name}.onnx')


def make_result(folder, record=optics.OPTICS, vision_schema=optics.ENCODER_SCHEMA, plan_schema=optics.PLAN_SCHEMA):
    """A small result folder with the files of train-vision, train-plan and the gate's export (stand-in networks)."""
    folder.mkdir(parents=True, exist_ok=True)
    vision = dict(schema=vision_schema, seed=43, weights={'cnn.0.weight': [[[[1.]]]]})
    if record is not None:
        vision['optics'] = record
    raw = json.dumps(vision).encode()
    (folder/'vision.json').write_bytes(raw)
    plan = dict(schema=plan_schema, encoder_sha256=hashlib.sha256(raw).hexdigest(), weights={'net.0.bias': [2.]})
    (folder/'plan.json').write_text(json.dumps(plan))
    tiny_networks(folder)
    return folder


def pass_gate(folder):
    """What run writes after every check passed (tests only: the real receipt comes from run)."""
    (folder/pair.RECEIPT).write_text(json.dumps(pair.receipt(folder)))


def setUpModule():
    # onnx2c as the SDK finds it (built once by dev-env/scripts/build-onnx2c), also for the private SDK copies.
    import onnx_c
    os.environ.setdefault('ONNX2C', onnx_c.tool())


class Receipt(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.result = make_result(Path(tmp.name)/'mine')

    def test_refuses_a_result_that_never_passed_the_gate(self):
        with self.assertRaisesRegex(ValueError, r'まだ確認.*sdk/training/ball-follow/run mine'):
            pair.state(self.result)

    def test_refuses_a_result_without_the_networks(self):
        (self.result/'plan.onnx').unlink()
        with self.assertRaisesRegex(ValueError, r'vision.onnx と plan.onnx がありません.*run mine'):
            pair.state(self.result)

    def test_accepts_a_matching_receipt(self):
        pass_gate(self.result)
        self.assertEqual(pair.state(self.result), json.loads((self.result/'plan.json').read_text())['encoder_sha256'])

    def test_refuses_a_receipt_of_an_earlier_gate(self):
        pass_gate(self.result)
        old = json.loads((self.result/pair.RECEIPT).read_text())
        old['gate'] = 'ball-follow-gate-5'
        (self.result/pair.RECEIPT).write_text(json.dumps(old))
        with self.assertRaisesRegex(ValueError, r'古い版の確認.*sdk/training/ball-follow/run mine'):
            pair.state(self.result)

    def test_refuses_files_changed_after_the_gate(self):
        pass_gate(self.result)
        for name in ('plan.json', 'vision.onnx'):
            original = (self.result/name).read_bytes()
            (self.result/name).write_bytes(original + b' ')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, r'確認の後で.*変わりました.*run mine'):
                pair.state(self.result)
            (self.result/name).write_bytes(original)

    def test_refuses_a_receipt_without_source_digests(self):
        pass_gate(self.result)
        old = json.loads((self.result/pair.RECEIPT).read_text())
        del old['sources']
        (self.result/pair.RECEIPT).write_text(json.dumps(old))
        with self.assertRaisesRegex(ValueError, r'ソースが変わりました.*run mine'):
            pair.state(self.result)

    def test_refuses_an_earlier_schema(self):
        old = make_result(self.result.parent/'old', vision_schema='s1-ball-vision-detection-v2')
        pass_gate(old)
        with self.assertRaisesRegex(ValueError, r'形式 s1-ball-vision-detection-v2 は今の SDK では使えません.*学習し直して'):
            pair.state(old)

    def test_receipt_covers_the_gate_and_the_example_sources(self):
        sources = pair.receipt(self.result)['sources']
        for name in ('training/ball-follow/run', 'training/ball-follow/export.py', 'training/ball-follow/gate.cpp',
                     'training/ball-follow/image_actor.py', 'policy/onnx_c.py', 'tools/ball_pair.py',
                     'examples/s1-ball-follow/vision/vision.hpp', 'examples/s1-ball-follow/vision/app.hpp',
                     'examples/s1-ball-follow/plan/plan.hpp', 'examples/s1-ball-follow/plan/floor.hpp'):
            with self.subTest(name=name):
                self.assertEqual(sources[name], hashlib.sha256((SDK/name).read_bytes()).hexdigest())
        self.assertNotIn('examples/s1-ball-follow/plan/README.md', sources)


def private_sdk(root):
    """A copy of the SDK parts the gate and s1 project new use."""
    ignore = shutil.ignore_patterns('__pycache__')
    shutil.copytree(TRAINING, root/'sdk/training/ball-follow', ignore=ignore)
    shutil.copytree(EXAMPLE, root/'sdk/examples/s1-ball-follow', ignore=ignore)
    for name in ('tools/ball_pair.py', 'tools/robot_config.py', 'policy/onnx_c.py', 'policy/app_io.py',
                 'policy/signal_io.py', 'policy/signals.yaml', 'sim/learning/s1/s1_learning.py'):
        (root/'sdk'/name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(SDK/name, root/'sdk'/name)
    shutil.copytree(SDK/'policy/s1_app', root/'sdk/policy/s1_app', ignore=ignore)
    return root/'sdk'


class SourceDigests(unittest.TestCase):
    """The receipt is tied to the sources: editing the gate or the example's code asks for run again."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.sdk = private_sdk(root)
        for name, value in (('SDK', self.sdk), ('EXAMPLE', self.sdk/'examples/s1-ball-follow')):
            patcher = mock.patch.object(pair, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.result = make_result(root/'mine')
        pass_gate(self.result)
        pair.state(self.result)

    def test_an_edited_example_source_is_refused(self):
        for name in ('examples/s1-ball-follow/plan/plan.hpp', 'examples/s1-ball-follow/vision/vision.hpp',
                     'examples/s1-ball-follow/plan/floor.hpp'):
            path = self.sdk/name
            original = path.read_bytes()
            path.write_bytes(original + b'\n')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, rf'ソースが変わりました.*{name}.*run mine'):
                pair.state(self.result)
            path.write_bytes(original)
        pair.state(self.result)

    def test_an_edited_gate_is_refused(self):
        for name in ('training/ball-follow/run', 'training/ball-follow/gate.cpp', 'training/ball-follow/export.py',
                     'policy/onnx_c.py'):
            path = self.sdk/name
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, rf'ソースが変わりました.*{name}.*run mine'):
                pair.state(self.result)
            path.write_bytes(original)

    def test_a_new_example_source_is_refused(self):
        (self.sdk/'examples/s1-ball-follow/plan/extra.hpp').write_text('#pragma once\n')
        with self.assertRaisesRegex(ValueError, r'ソースが変わりました.*plan/extra.hpp'):
            pair.state(self.result)

    def test_fill_writes_the_verified_bytes(self):
        # Files changed between state() and fill() are not what gets installed (no second read).
        model = pair.state(self.result)
        plan = self.sdk/'examples/s1-ball-follow/plan/plan.hpp'
        verified = plan.read_bytes()
        plan.write_bytes(b'// changed after the check\n')
        verified_onnx = (self.result/'plan.onnx').read_bytes()
        shutil.copy(self.result/'vision.onnx', self.result/'plan.onnx')  # another network after the check
        app = self.result.parent/'app'
        app.mkdir()
        pair.fill(app, self.result, 'p', 'plan', model, 30)
        self.assertEqual((app/'plan.hpp').read_bytes(), verified)
        self.assertIn('tensor_inputs[1][9]', (app/'model.c').read_text())  # the verified plan network
        record = json.loads((app/'model.json').read_text())
        self.assertEqual(record['onnx_sha256'], hashlib.sha256(verified_onnx).hexdigest())
        self.assertTrue((app/'README.md').is_file() and (app/'floor.hpp').is_file() and (app/'pair_model.hpp').is_file())
        self.assertFalse((app/'main.cpp').exists())
        # A plain model ID is verified first: the edits above are refused.
        with self.assertRaisesRegex(ValueError, r'確認の後で'):
            pair.fill(app, self.result, 'p', 'plan', str(model), 30)


class Fill(unittest.TestCase):
    """What a node folder gets: the example's code and the network as an inference app has it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.result = make_result(self.tmp/'mine')
        pass_gate(self.result)

    def test_nodes_are_inference_apps(self):
        sys.path.insert(0, str(SDK/'sim/learning/s1'))
        import app_io
        import s1_learning
        model = pair.state(self.result)
        for node, drive in (('vision', False), ('plan', False), ('plan', True)):
            app = self.tmp/f'{node}{int(drive)}'
            app.mkdir()
            shutil.copy(app_io.TEMPLATE/'CMakeLists.txt', app/'CMakeLists.txt')
            pair.fill(app, self.result, 'grp', node, model, 30 if drive else 0)
            info = app_io.generate_app(app)
            with self.subTest(node=node, drive=drive):
                self.assertEqual([f.text for f in info['model']['inputs']], pair.MODELS[node]['inputs'])
                self.assertEqual(info['trigger'], pair.MODELS[node]['trigger'])
                s1_learning.verify_app(app)  # what s1 project build checks
                policy = (app/'policy.hpp').read_text()
                self.assertIn('model::forward', policy)
                self.assertIn('ipc_group: grp', (app/'io.yaml').read_text())
                if node == 'vision':
                    self.assertIn('const auto& values = app.camera_yuy2->data;', policy)
                    self.assertIn('using Input = uint8_t;', (app/'model.hpp').read_text())
                    self.assertFalse((app/'pair_model.hpp').exists())
                else:
                    self.assertEqual('#define PAIR_DRIVE 1' in (app/'pair_model.hpp').read_text(), drive)
                    self.assertEqual('native_to_zenoh' in (app/'io.yaml').read_text(), drive)
            # The trained interface may not be changed (s1 project build refuses it).
            text = (app/'io.yaml').read_text()
            (app/'io.yaml').write_text(text.replace('    - ball.scale\n', '', 1))
            if 'ball.scale' in text:
                with self.assertRaisesRegex(ValueError, '学習時と違います'):
                    s1_learning.verify_app(app)


class GateSourceList(unittest.TestCase):
    """GATE_SOURCES names everything the passing gate executes."""

    def test_files_run_names_before_writing(self):
        run = (TRAINING/'run').read_text()
        checks = run[:run.index('cp "$tmp/vision.onnx"')]
        named = {name for name in re.findall(r'\$here/([\w.]+)', checks) if (TRAINING/name).is_file()}
        named -= {'advice.py'}  # only after a failed check
        self.assertIn('export.py', named)
        for name in named:
            self.assertIn('training/ball-follow/'+name, pair.GATE_SOURCES)

    def test_python_imports_of_the_export(self):
        import modulefinder
        finder = modulefinder.ModuleFinder(path=[str(TRAINING), str(SDK/'tools'), str(SDK/'policy')],
                                           excludes=['torch', 'numpy', 'onnxruntime', 'onnx'])
        finder.run_script(str(TRAINING/'export.py'))
        local = {Path(m.__file__).resolve() for m in finder.modules.values() if m.__file__}
        self.assertIn(SDK/'policy/onnx_c.py', local)
        for path in local:
            self.assertIn(str(path.relative_to(SDK)), pair.GATE_SOURCES)

    def test_cpp_includes_of_the_checks(self):
        compiler = shutil.which('c++')
        if not compiler:
            self.skipTest('c++ がありません')
        deps = subprocess.run([compiler, '-std=c++17', '-MM', '-MG', '-I'+str(EXAMPLE/'plan'), str(TRAINING/'gate.cpp')],
                              capture_output=True, text=True, check=True).stdout
        files = {Path(f).resolve() for f in deps.replace('\\\n', ' ').split()[1:]}
        sources = {*pair.GATE_SOURCES, *pair.example_sources()}
        self.assertIn(EXAMPLE/'plan/floor.hpp', files)
        for path in files:
            if path.name == 'pair_model.hpp':
                continue  # written by export.py from the result
            with self.subTest(header=str(path)):
                self.assertIn(str(path.relative_to(SDK)), sources)


class RunWritesTheReceiptOnlyAfterTheChecks(unittest.TestCase):
    """The real run script with a stand-in export.py: the receipt and the networks reach the result folder only when
    every check passed; a failure also removes an earlier receipt; --check writes nothing. The real checks need a
    trained result and run on the kept results (test_kept_results_in_this_workspace)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        sdk = private_sdk(self.root)
        here = sdk/'training/ball-follow'
        (here/'export.py').write_text(
            'import os, pathlib, sys\n'
            'result, tmp = map(pathlib.Path, sys.argv[1:])\n'
            "(tmp/'gate.json').write_text('{\"stand-in\": 1}')\n"
            "(tmp/'vision.onnx').write_bytes(b'v')\n"
            "(tmp/'plan.onnx').write_bytes(b'p')\n"
            "sys.exit(1 if os.environ.get('FAIL') else 0)\n")
        self.run_script = here/'run'
        self.result = make_result(self.root/'workspace/s1/results/ball-follow/mine')
        for name in ('vision.onnx', 'plan.onnx'):
            (self.result/name).unlink()

    def run_gate(self, fail='', *args):
        return subprocess.run(['bash', str(self.run_script), 'mine', *args], cwd=self.root, capture_output=True,
                              text=True, env={**os.environ, 'FAIL': fail})

    def test_receipt_after_every_check(self):
        done = self.run_gate()
        self.assertEqual(done.returncode, 0, done.stdout+done.stderr)
        self.assertEqual((self.result/pair.RECEIPT).read_text(), '{"stand-in": 1}')
        self.assertEqual((self.result/'plan.onnx').read_bytes(), b'p')
        done = self.run_gate('export')
        self.assertNotEqual(done.returncode, 0, done.stdout+done.stderr)
        self.assertFalse((self.result/pair.RECEIPT).exists())  # the earlier receipt is gone too
        self.assertIn('この学習結果は書き出しません', done.stdout)

    def test_check_writes_nothing(self):
        (self.result/pair.RECEIPT).write_text('earlier')
        for fail in ('', 'export'):
            done = self.run_gate(fail, '--check')
            self.assertEqual(done.returncode == 0, not fail, done.stdout+done.stderr)
            self.assertEqual((self.result/pair.RECEIPT).read_text(), 'earlier')
            self.assertFalse((self.result/'vision.onnx').exists())


class CameraModel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_refuses_a_result_without_optics(self):
        result = make_result(self.tmp/'old', record=None)
        pass_gate(result)  # even with a receipt
        with self.assertRaisesRegex(ValueError, r'カメラの模型.*optics'):
            pair.state(result)
        with self.assertRaisesRegex(ValueError, r'今の SDK で学習し直して'):
            pair.camera_model(None)

    def test_refuses_another_camera_model(self):
        result = make_result(self.tmp/'f480', record={**optics.OPTICS, 'focal_px_at_640': 480.})
        pass_gate(result)
        with self.assertRaisesRegex(ValueError, r'focal_px_at_640.*480'):
            pair.state(result)

    def test_fill_refuses_before_writing(self):
        result = make_result(self.tmp/'old', record=None)
        app = self.tmp/'app'
        app.mkdir()
        with self.assertRaises(ValueError):
            pair.fill(app, result, 'p', 'plan', '0'*16)
        self.assertEqual(list(app.iterdir()), [])

    def test_kept_results_in_this_workspace(self):
        # The results kept in this workspace: ballv2 (Isaac) and ballv2m (MuJoCo) passed the current gate; the
        # earlier ones are refused with the retrain message. Not in CI (no results there).
        results = pair.WORK/'results/ball-follow'
        for name, current in (('ballv2', True), ('ballv2m', True), ('audcam3', False), ('duo01', False)):
            with self.subTest(name=name):
                if not (results/name/'vision.json').is_file():
                    self.skipTest(f'この作業領域に学習結果 {results/name} がありません（CI では学習結果を持たない）')
                if current:
                    pair.state(results/name)
                else:
                    with self.assertRaisesRegex(ValueError, '学習し直して|学習が終わっていません'):
                        pair.state(results/name)


class Constants(unittest.TestCase):
    """optics.py <-> generated pair_model.hpp <-> floor.hpp <-> robot-side gimbal limits <-> models/s1.xml."""

    def defines(self, text):
        return {k: v for k, v in re.findall(r'#define (PAIR_\w+) ([-\w.]+)', text)}

    def test_pair_model_has_the_exact_optics_values(self):
        values = self.defines(pair.model_hpp(False, optics.OPTICS))
        for key, value in (('PAIR_FOCAL_PX', optics.FOCAL), ('PAIR_PIVOT_HEIGHT_M', optics.PAN_HEIGHT),
                           ('PAIR_CAMERA_AHEAD_M', optics.CAM_FORWARD), ('PAIR_CAMERA_ABOVE_M', optics.CAM_UP),
                           ('PAIR_CAMERA_UPTILT_RAD', optics.CAM_UPTILT), ('PAIR_BALL_RADIUS_M', optics.BALL_RADIUS)):
            with self.subTest(key=key):
                self.assertTrue(values[key].endswith('f'))
                self.assertEqual(float(values[key][:-1]), value)  # no rounded intermediate (0.2056 for 0.20555)

    def test_floor_check_takes_the_camera_from_pair_model(self):
        floor = (EXAMPLE/'plan/floor.hpp').read_text()
        for name in ('PAIR_FOCAL_PX', 'PAIR_PIVOT_HEIGHT_M', 'PAIR_CAMERA_AHEAD_M', 'PAIR_CAMERA_ABOVE_M',
                     'PAIR_CAMERA_UPTILT_RAD', 'PAIR_BALL_RADIUS_M'):
            self.assertIn(name, floor)
        for value in ('.20555', '.07453', '.0295', '.04161'):
            self.assertNotIn(value, floor)  # no hand copy of the camera
        self.assertIn('pair_model.hpp', (TRAINING/'export.py').read_text())

    def test_robot_gimbal_limits_match_the_training(self):
        travel = (SDK/'robot/s1/gimbal_travel.hpp').read_text()
        value = {name: float(v) for name, v in re.findall(r'(gimbal_\w+) = ([\d.]+);', travel)}
        self.assertAlmostEqual(value['gimbal_pan_limit'], optics.PAN_LIMIT, places=7)
        self.assertAlmostEqual(value['gimbal_tilt_down'], optics.TILT_DOWN, places=7)
        self.assertAlmostEqual(value['gimbal_tilt_up'], optics.TILT_UP, places=7)

    def test_sim_model_matches(self):
        model = ET.parse(SDK/'robot/s1/ros2/s1_ros2/models/s1.xml').getroot()
        joints = {j.get('name'): j for j in model.iter('joint')}
        low, high = map(float, joints['tilt'].get('range').split())
        self.assertAlmostEqual(low, -optics.TILT_UP, places=5)
        self.assertAlmostEqual(high, optics.TILT_DOWN, places=5)
        self.assertAlmostEqual(float(joints['pan'].get('range').split()[1]), optics.PAN_LIMIT, places=5)
        base = next(b for b in model.iter('body') if b.get('name') == 'base')
        pan_body = next(b for b in base.iter('body') if b.find('joint') is not None and b.find('joint').get('name') == 'pan')
        height = float(base.get('pos').split()[2])+float(pan_body.get('pos').split()[2])
        self.assertAlmostEqual(height, optics.PAN_HEIGHT, places=6)
        camera = next(model.iter('camera'))
        x, _, z = map(float, camera.get('pos').split())
        self.assertAlmostEqual(x, optics.CAM_FORWARD, places=6)
        self.assertAlmostEqual(z, optics.CAM_UP, places=6)
        axes = list(map(float, camera.get('xyaxes').split()))
        self.assertAlmostEqual(math.asin(-axes[3]), optics.CAM_UPTILT, places=4)
        focal = optics.HEIGHT/2/math.tan(math.radians(float(camera.get('fovy')))/2)
        self.assertAlmostEqual(focal, optics.FOCAL, delta=.5)


class ExampleIsLight(unittest.TestCase):
    """The example shows how to build nodes around trained networks: no network math of its own."""

    def test_no_network_math_in_the_example(self):
        for path in sorted(EXAMPLE.rglob('*.hpp')):
            text = path.read_text()
            with self.subTest(path=path.name):
                for word in ('arm_neon', 'weights::', 'relu', 'conv', 'tanh'):
                    self.assertNotIn(word, text.lower())
        self.assertLessEqual(len((EXAMPLE/'vision/vision.hpp').read_text().splitlines()), 70)
        self.assertLessEqual(len((EXAMPLE/'plan/plan.hpp').read_text().splitlines()), 90)

    def test_example_matches_what_fill_writes(self):
        for node in ('vision', 'plan'):
            io = (EXAMPLE/node/'io.yaml').read_text()
            self.assertEqual(io, pair.io_yaml(node == 'vision', 'duo01', False))


class StaleOutputs(unittest.TestCase):
    def test_example_folders_have_no_generated_files(self):
        self.assertEqual(pair.stale_outputs(), [])

    def test_a_stale_file_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            example = Path(directory)/'example'
            shutil.copytree(EXAMPLE, example)
            (example/'plan/pair_model.hpp').write_text('// stale\n')
            result = make_result(Path(directory)/'r')
            app = Path(directory)/'app'
            app.mkdir()
            with mock.patch.object(pair, 'EXAMPLE', example):
                self.assertEqual(pair.stale_outputs(), [example/'plan/pair_model.hpp'])
                with self.assertRaisesRegex(ValueError, '残っています'):
                    pair.fill(app, result, 'p', 'plan', '0'*16)
        self.assertIn('stale_outputs()', (TRAINING/'export.py').read_text())


class ProjectNewRefusal(unittest.TestCase):
    """s1 project new NAME --example ball-drive --from TRAINING in a private tree (no Docker, no device)."""

    def setUp(self):
        import test_app_cli
        test_app_cli.AppCommands.setUp(self)
        # The same bytes as this SDK, so that the receipt pass_gate writes (from this SDK) matches.
        ignore = shutil.ignore_patterns('__pycache__')
        shutil.copytree(TRAINING, self.root/'sdk/training/ball-follow', ignore=ignore, dirs_exist_ok=True)
        shutil.copytree(EXAMPLE, self.root/'sdk/examples/s1-ball-follow', ignore=ignore, dirs_exist_ok=True)
        for name in ('tools/ball_pair.py', 'sim/learning/s1/s1_learning.py'):
            shutil.copy2(SDK/name, self.root/'sdk'/name)
        self.results = self.root/'workspace/s1/results/ball-follow'

    def new(self, source, ok):
        result = subprocess.run([self.root/'sdk/s1', 'project', 'new', 'audxball', '--example', 'ball-drive',
                                 '--from', source], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stdout+result.stderr)
        self.assertEqual((self.root/'workspace/s1/app/audxball').exists(), ok)  # nothing half-made
        return result.stdout+result.stderr

    def test_refuses_without_receipt_and_without_optics(self):
        make_result(self.results/'fresh')
        self.assertIn('sdk/training/ball-follow/run fresh', self.new('fresh', False))
        make_result(self.results/'old', record=None)
        pass_gate(self.results/'old')
        self.assertIn('学習し直してください', self.new('old', False))
        pass_gate(self.results/'fresh')
        self.new('fresh', True)
        project = self.root/'workspace/s1/app/audxball'
        self.assertIn('#define PAIR_PIVOT_HEIGHT_M 0.20555f', (project/'plan/pair_model.hpp').read_text())
        for node in ('vision', 'plan'):
            self.assertTrue((project/node/'model.c').is_file() and (project/node/'policy.hpp').is_file())


if __name__ == '__main__':
    unittest.main()

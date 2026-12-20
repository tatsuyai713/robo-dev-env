"""搭載カメラの学習用ラベルを、遮蔽を含むシーンで検証し、保存結果の完全性を確認する。"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'examples'))
from capture_scene import capture


class TestCapture(TestCase):
    def test_occlusion_and_background(self):
        # 同色の球と箱でも、遮蔽されている球を誤って正解に含めない。
        ball = dict(id='a', type='sphere', radius=.05, position=[.9, 0, .05], color=[210, 30, 30])
        box = dict(id='b', type='box', size=[.1, .3, .3], position=[.5, 0, .15], color=ball['color'])
        with TemporaryDirectory() as tmp:
            config = Path(tmp)/'scene.json'
            for i, objects in enumerate(([ball, box], [ball], [])):
                config.write_text(json.dumps(dict(objects=objects)))
                output = Path(tmp)/f'frame{i}.npz'
                capture(config, output, 1)
                with np.load(output) as data:
                    self.assertEqual(data['rgb'].shape, (1, 360, 640, 3))
                    self.assertEqual(data['positions_m'].shape, (1, len(objects), 3))
                    self.assertEqual(list(data['ids']), [obj['id'] for obj in objects])
                    self.assertEqual(json.loads(data['world_json'].item()),
                                     dict(background='ball', objects=objects))
                    visible = np.unique(data['object_index']).tolist()
                    self.assertEqual(visible, ([-1, 1], [-1, 0], [-1])[i])

    def test_interrupted_save_and_existing_output(self):
        with TemporaryDirectory() as tmp:
            config = Path(tmp)/'scene.json'
            config.write_text('{"objects":[]}')
            output = Path(tmp)/'frame.npz'

            def fail_during_write(path, **arrays):
                path.write_bytes(b'partial')
                self.assertFalse(output.exists())
                raise OSError('空き容量不足')

            with patch.object(np, 'savez_compressed', fail_during_write):
                with self.assertRaisesRegex(OSError, '空き容量不足'):
                    capture(config, output, 1)
            self.assertEqual(list(Path(tmp).iterdir()), [config])

            output.write_bytes(b'original')
            with self.assertRaises(FileExistsError):
                capture(config, output, 1)
            self.assertEqual(output.read_bytes(), b'original')

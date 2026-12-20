"""物理エンジンを起動せずに再生時の撮影タイミングを確認します。"""
import numpy as np

import control
import joint_camera
import joint_train
import physics


def test_capture_matches_control_ticks(tmp_path):
    class Camera(joint_camera.Capture):
        def pose(self, tick):
            return np.array([tick, 0, 0]), np.eye(3)

        def render(self, position, rotation):
            return position.astype(np.uint8).reshape(1, 1, 3)

    assert physics.TIMESTEP * physics.SUBSTEPS == control.TICK == .02
    assert joint_train.CONTROL_HZ == 50
    camera = Camera()
    # 最後の 4 周期は次の撮影時刻に達しません。
    for tick in range(54):
        camera.sample(tick, tick)
    path = tmp_path/'camera.npz'
    camera.save(path)
    with np.load(path) as frames:
        ticks = np.arange(4, 50, 5)
        np.testing.assert_array_equal(frames['position_m'][:, 0], ticks)
        np.testing.assert_array_equal(frames['rgb'][:, 0, 0, 0], ticks)
        np.testing.assert_array_equal(frames['time_s'], np.arange(1, 11) / 10.)

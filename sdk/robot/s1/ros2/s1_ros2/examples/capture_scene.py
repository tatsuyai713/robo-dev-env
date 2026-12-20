"""S1 の MuJoCo カメラで、時刻と物体の中心座標を付けた学習用 RGB 画像を記録する。

python3 capture_scene.py --world-file world.json --output capture.npz --frames 30

np.load("capture.npz") で読み、rgb[i] の撮影時刻を time_s[i]、物体 ids[j] の
中心座標を positions_m[i, j] で取り出す。座標は odom 系のメートル単位。
object_index[i] == j がその物体の可視画素マスク。背景は -1。positions_m は
画角の外や他の物体に隠れた物体も含むため、画像上の検出結果とは区別する。
world_json.item() は背景名と物体設定を含み、再撮影用の world-file として使える。
"""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np

# ROS を起動せずにリポジトリ内の S1 モデルを直接使う。
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from s1_ros2 import scene
from s1_ros2.physics import Physics
import mujoco as mj


def capture(world_file, output, frames):
    if frames < 1:
        raise ValueError("--frames は 1 以上を指定してください")
    background, data = scene.parse_world(world_file.read_text(encoding='utf-8'))
    objects = scene.parse_objects(data)
    sim = Physics(path=ROOT/'models/s1.xml', world=background, objects=objects)
    try:
        rgb = np.empty((frames, 360, 640, 3), dtype=np.uint8)
        # シーンの追加物体には登録順に mocap ID が割り当てられる。
        # 床・壁・車体の ID は -1。物体の色や名前をラベル推定に使わない。
        indices = sim.model.body_mocapid[sim.model.geom_bodyid]
        object_index = np.full((frames, 360, 640), -1, dtype=np.int32)
        time_s = np.empty(frames)
        positions_m = np.empty((frames, len(objects), 3))
        # 30 Hz の各撮影時刻を最も近い物理ステップに合わせる。丸め誤差を累積させない。
        dt = sim.model.opt.timestep
        previous = 0
        for i in range(frames):
            step = round(i / 30 / dt)
            if step > previous:
                sim.step((step - previous) * dt)
            previous = step
            rgb[i] = sim.render(640, 360)
            # 物理時刻・視点を固定したまま、遮蔽を含む可視面の ID も取得する。
            sim.renderer.enable_segmentation_rendering()
            segmentation = sim.renderer.render()
            sim.renderer.disable_segmentation_rendering()
            visible = segmentation[:, :, 1] == mj.mjtObj.mjOBJ_GEOM
            object_index[i, visible] = indices[segmentation[:, :, 0][visible]]
            time_s[i] = sim.data.time
            positions_m[i] = sim.data.mocap_pos
    finally:
        sim.close()
    ids = np.asarray([obj.id for obj in objects], dtype=str)
    # 既定値で決まった背景も明記し、撮影後に元ファイルが変わっても設定を復元できるようにする。
    world_json = json.dumps(dict(background=background, objects=json.loads(data)))
    # 圧縮が完了してから同じファイルシステム内で公開する。競合しても既存の撮影結果を上書きしない。
    with TemporaryDirectory(dir=output.parent) as tmp:
        archive = Path(tmp)/'capture.npz'
        np.savez_compressed(archive, rgb=rgb, time_s=time_s, ids=ids, positions_m=positions_m,
                            object_index=object_index, world_json=world_json)
        os.link(archive, output)
    print(f'{output} に RGB 画像 {frames} 枚、時刻、物体 {len(objects)} 個の位置を保存しました。')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--world-file', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--frames', type=int, default=30)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('出力先が既にあります。別のファイル名を指定してください')
    try:
        capture(args.world_file, args.output, args.frames)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

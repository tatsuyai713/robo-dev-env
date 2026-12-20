"""学習後に重みを C++ の定数へ変換し、SIM と実機に組み込むソースを直接検査する。"""
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
import torch

import image_actor as actor
import optics

HERE = Path(__file__).resolve().parent


def generate(folder, model, frames, angles=None):
    # 形が変わったモデルを以前の C++ の配列長で読まないようにする。
    fused = angles is not None
    reference = actor.Vision()
    if fused:
        from fused import Actor
        reference = Actor(reference)
    reference.load_state_dict(model.state_dict(), strict=True)
    with (folder/'weights.hpp').open('w') as h:
        for name, tensor in model.state_dict().items():
            if not torch.isfinite(tensor).all():
                raise ValueError(f'{name} に有限でない値があります')
            key = name.removeprefix('encoder.').replace('.', '_')
            print('constexpr float', key+'[] = {', file=h)
            values = tensor.flatten().tolist()
            for i in range(0, len(values), 8):
                print(','.join(f'{float(x)}f' for x in values[i:i+8])+',', file=h)
            print('};', file=h)
        if fused:
            print('#define FUSED_POLICY 1', file=h)
            for name, value in dict(PAIR_PIVOT_HEIGHT_M=optics.PAN_HEIGHT, PAIR_CAMERA_ABOVE_M=optics.CAM_UP,
                                    PAIR_CAMERA_AHEAD_M=optics.CAM_FORWARD, PAIR_CAMERA_UPTILT_RAD=optics.CAM_UPTILT,
                                    PAIR_FOCAL_PX=optics.FOCAL, PAIR_BALL_RADIUS_M=optics.BALL_RADIUS,
                                    stop_px=optics.STOP_DIAMETER, speed=optics.SPEED, omega=optics.OMEGA).items():
                print(f'constexpr float {name}={float(value)}f;', file=h)
            # 分離版と床の判定を共有する。距離推定では角度の余裕をゼロにする。
            floor = (HERE.parents[1]/'examples/s1-ball-follow/plan/floor.hpp').read_text()
            print(floor.replace('#include "pair_model.hpp"', '')
                  .replace('float u, float v, float tilt)', 'float u, float v, float tilt, float margin=floor_angle_margin)')
                  .replace('+ floor_angle_margin;', '+ margin;'), file=h)
    shutil.copyfile(HERE/'inference.cpp', folder/'infer.cpp')
    with tempfile.TemporaryDirectory() as temp, torch.no_grad():
        main = Path(temp)/'check.cpp'
        main.write_text('''#include "infer.cpp"
#include <cstdio>
int main() {
    static uint8_t data[460800];
    float angles[2], out[7];
    while (std::fread(data, sizeof(data), 1, stdin)) {
#ifdef FUSED_POLICY
        if (!std::fread(angles, sizeof(angles), 1, stdin)) return 1;
        action(data,angles[0],angles[1],out);
#else
        recognize(data,out);
#endif
        if (!std::fwrite(out,sizeof(out),1,stdout)) return 2;
    }
}
''')
        exe = Path(temp)/'check'
        subprocess.run(['c++', '-std=c++17', '-O2', '-I', folder, main, '-o', exe], check=True)
        raw = b''.join(x.numpy().tobytes() + (angles[i].numpy().tobytes() if fused else b'')
                       for i, x in enumerate(frames))
        actual = np.frombuffer(subprocess.check_output([exe], input=raw), np.float32).reshape(-1, 7)
        expected = (model(frames, angles) if fused else model(frames)).numpy()
        if not (np.isfinite(expected).all() and np.isfinite(actual).all()):
            raise ValueError('推論結果に有限でない値があります')
        if not fused:
            np.testing.assert_array_equal(actual[:, 0] > 0, expected[:, 0] > 0)
        np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=1e-4 if fused else 2e-3, equal_nan=False)
        print('PyTorch と C++ の最大差', np.max(np.abs(actual-expected)))

# RoboMaster S1 の目標到達と強化学習

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 実機なしでプロジェクトを作る

[02 の手順](../../../../docs/MD/User/RoboMaster-S1/02-project.md) に従い、desktop コンテナの VS Code の統合ターミナルで実行します。

```bash
s1 project new mytraining --training --example goal
s1 train mytraining
s1 project new mycontroller --from mytraining
s1 project build mycontroller --sim
s1 sim mycontroller --live
```

`project build --sim` でコンパイルを確認し、`s1 sim` で PC 用に一時配置して実行します。終了すると一時コピーを撤去します。結果は /robo-dev-env/workspace/s1/results/sessions/mycontroller/ に保存されます。

## MuJoCo で PPO を学習する

```bash
s1 workflow navcpu --engine mujoco --model compact --device cpu --parallel 32 --iterations 16
s1 verify navcpu --sim
s1 review navcpu
```

`--model wide` は隠れ層の幅が 128、64 のモデルを作ります。比較には別の学習名を指定します。

## Isaac Lab で PPO を学習する

[Isaac の準備と利用条件](../../../../docs/MD/User/RoboMaster-S1/04-isaac.md) を確認し、同意する場合のみ実行してください。

```bash
s1 project new navigation --training --algorithm ppo
ACCEPT_EULA=Y s1 train navigation --engine isaac --parallel 64 --iterations 50
s1 evaluate navigation --engine mujoco --episodes 64
```

[Isaac Lab と PPO](../../../../docs/MD/Technical/Isaac-PPO.md) に学習条件と評価方法があります。出力したモデルは `s1 project new navapp --from navigation` で C++ アプリに組み込めます。

## 自分のモデルを学習する

`--example goal` を付けずに作ると、空のひな形になります。io.yaml で信号とモデルの入出力を決め、`s1 project generate mytraining` でひな形を作り、model.py にモデル（PyTorch の torch.nn.Module）、train.py に課題と報酬を書きます。使える API と制約は、プロジェクトの README.md にあります。[学習の実行部](s1_learning.py) は、io.yaml に従ってシミュレーターの値をモデルに渡し、train.py が返した学習済みのモデルを model.onnx に書き出して保存します。

学習は複数の車体を同時に進めます。train.py の `run.envs()` が、並列数ぶんの車体を 1 つの環境として返します。並列数は training.json の `parallel`（既定 16、MuJoCo と Isaac は 1〜4096、平面は 1〜1048576）で、`s1 train mytraining --parallel 64` や `s1 config set train.parallel 64` でも指定できます。同時に進める方法は [batch.py](batch.py) にあり、シミュレーターごとに違います。

| シミュレーター | 同時に進める方法 | 向く並列数 |
| --- | --- | --- |
| 平面（`run.envs('planar')`） | NumPy 配列または PyTorch テンソルでまとめて計算 | 数千以上 |
| MuJoCo | CPU のコアごとの別プロセスに車体を分ける | CPU のコア数の数倍まで |
| Isaac | 1 つの PhysX シーンに全部の車体を置く | 数百〜数千 |

通常の目標点サンプルでは training.json の `device`（`auto`、`gpu`、`cpu`）で計算装置を選べます。`auto` は Isaac と MuJoCo では CPU、平面では 16384 台以上かつ CUDA を利用可能な場合に GPU を選びます。MuJoCo の物理計算は CPU です。Isaac は CPU で物理計算する場合も起動に NVIDIA GPU が必要です。実測は [04](../../../../docs/MD/User/RoboMaster-S1/04-isaac.md) にあります。

学習用のシミュレーターが扱う信号は、入力が `pose`、`imu`、`joints`（`position.4` と `position.5` がジンバルのヨー角とピッチ角）、出力が車体を動かす `velocity`、`cmd_vel`、`wheel_rates`（どれか 1 つ）と、`gimbal`（ジンバルの角速度）、`led_color`（LED の色）です。ジンバルと LED は、どのシミュレーターでも同じ計算で動き、train.py から `envs.gimbal_yaw`、`envs.gimbal_pitch`、`envs.led` で読めます。

## 学習結果から推論プロジェクトを作る

学習後に `s1 project new mycontroller --from mytraining` を実行します。学習結果の model.onnx を [onnx2c](https://github.com/kraiskil/onnx2c) で C のコード（model.c）に変換し（[変換処理](../../../policy/onnx_c.py)）、学習時の PyTorch と出力が一致するかを検査してから、学習時の io.yaml に合わせた C++（node.hpp、app.hpp、policy.hpp、main.cpp）を生成します。自分のコードは、app.hpp と node.hpp の `USER CODE BEGIN` から `USER CODE END` までの間に書きます。同じ名前でもう一度実行すると、この間を残して、model.c、model.hpp と自動生成の部分だけが作り直されます。コードは rclcpp の API だけを使い、SIM と実機では同じソースを LWRCL でビルドします。

```bash
s1 project build mycontroller --sim
s1 sim mycontroller
s1 project build mycontroller
```

機体では推論コードと重みを組み込んだ ARMv7 の実行ファイルが動きます。配布先の `current/bin/`、アプリ専用の `current/lib/`、一時実行時の撤去については [Wi-Fi 配布と機体内実行](../../../../docs/MD/Technical/RoboMaster-S1/12-s1-deployment.md) を参照してください。

[機体への配布と停止](../../../../docs/MD/User/RoboMaster-S1/02-project.md) と [Zenoh の接続設定](../../../robot/s1/ros2/README.md) を参照してください。

## 目標点サンプルの学習

[goal の学習コード](../../../policy/s1_app/examples/goal/train.py) は、車体から目標への変位を使って前後・左右の速度を出すモデルを交差エントロピー法で調整します。通常条件と乱れのある条件での結果は `manifest.json` の `evaluation` で確認できます。障害物のない平面を対象にしているため、実機のスリップや測位誤差、通信遅延、障害物回避の性能はこの評価からは分かりません。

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

## 自分のモデルを学習する

`--example goal` を付けずに作ると、空のひな形になります。io.yaml で信号とモデルの入出力を決め、`s1 project generate mytraining` でひな形を作り、model.py にモデル（PyTorch の torch.nn.Module）、train.py に課題と報酬を書きます。使える API と制約は、プロジェクトの README.md にあります。[学習の実行部](s1_learning.py) は、io.yaml に従ってシミュレーターの値をモデルに渡し、train.py が返した学習済みのモデルを model.onnx に書き出して保存します。

学習は複数の車体を同時に進めます。train.py の `run.envs()` が、並列数ぶんの車体を 1 つの環境として返します。並列数は training.json の `parallel`（既定 16、1〜4096）で、`s1 train mytraining --parallel 64` や `s1 config set train.parallel 64` でも指定できます。同時に進める方法は [batch.py](batch.py) にあり、シミュレーターごとに違います。

| シミュレーター | 同時に進める方法 | 向く並列数 |
| --- | --- | --- |
| 平面（`run.envs('planar')`） | numpy の配列でまとめて計算 | 数千まで |
| MuJoCo | CPU のコアごとの別プロセスに車体を分ける | CPU のコア数の数倍まで |
| Isaac | 1 つの PhysX シーンに全部の車体を置く | 数百〜数千 |

計算に使う装置は、training.json の `device`（`--device gpu|cpu`、既定 gpu）で NVIDIA GPU と CPU を選べます。gpu のときは、Isaac の物理計算（PhysX）を GPU で行い、train.py の `run.torch_device` が GPU を指すので、`Model().to(run.torch_device)` と書いたモデルの計算も GPU になります。WSL2 でも GPU を使えます。GPU が使えない環境（NVIDIA GPU がない、PyTorch が CPU 版）では、その旨を表示して自動で CPU に切り替わります。MuJoCo の物理計算は常に CPU で、MuJoCo 用のイメージの PyTorch も CPU 版なので、MuJoCo での学習は CPU になります。既定を gpu にしているのは、大きなモデルや多い台数に備えるためです。この車体は軽く、サンプルのモデルも小さいので、いまのサンプルでは `--device cpu` のほうが速く終わります。実測は [04](../../../../docs/MD/User/RoboMaster-S1/04-isaac.md) にあります。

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

## サンプル（goal）の学習の仕組み

```text
目標と自己位置（odom）
        ↓ 車体座標に変換
     観測 2 要素 → 全結合 8 → 全結合 2 → 前後・左右の速度
        ↑                                      ↓
        └──── S1 Simulation ← 四輪への速度配分 ───┘
                      ↓ エピソード報酬
             上位個体から次世代の分布を更新
```

学習と 128 条件の評価には軽量な `s1_ros2.simulation.Simulation` を使います。環境は 4 m 四方の室内で、初期位置は各軸 ±0.8 m、目標までの距離は 0.15～0.85 m の範囲とし、初期方位と目標方向を変えます。1 試行は最長 16 秒で、目標から 5 cm 以内に入れば成功、壁に接触すれば失敗として終了します。

- 観測は、車体から目標への変位を、距離と 0.20 m のうち大きいほうの値で割ったベクトルです。前方を +x、左を +y とします。
- 活性化関数は 2 層とも tanh で、バイアスはありません。各軸の速度上限は 0.08 m/s、ヨー角速度はゼロです。目標の範囲内に入ると停止します。
- 各ステップの報酬は `(直前距離 − 現在距離) / 初期距離 − (Δt / 16) × (現在距離 / 初期距離 + 0.05)` です。到達時に 1 を加え、接触時に 2 を引きます。
- 方策は交差エントロピー法で探索します。既定では 20 世代で、各世代の 24 個体が共通の 6 課題を走り、上位 4 個体から重みの平均と標準偏差を更新します。保存するのは、固定の検証用 10 課題で最良だった重みです。規模は `--generations`、`--population`、`--batch` で変えられます。

時間の刻みは、学習が 0.25 秒、評価が 0.10 秒です。次の表は、`s1 policy` が使う同梱モデル（同じ課題と報酬で学習）のシミュレーション結果です。シード 42 で 2 回学習したところ、両方の policy.npy の SHA-256 が一致しました。

| 評価シード | 成功 | 壁接触 | 平均所要時間 | 終了時の平均残距離 |
| --- | ---: | ---: | ---: | ---: |
| 20261214 | 64 / 64 | 0 | 5.23 秒 | 4.71 cm |
| 123 | 128 / 128 | 0 | 5.01 秒 | 4.74 cm |

この課題は、障害物のない平面上の短距離移動に限っています。そのため、実機のスリップ、測位誤差、通信遅延や、障害物回避の性能は、この評価では分かりません。`test_policy.py` は、同梱モデルについて CPU の Python と C++ の出力を 150 組の入力で比べるほか、学習の再現性、到達率、停止、破損データの拒否も検査します。`test_s1_learning.py` は、プロジェクトの io.yaml の検査、学習、アプリの生成、model.py と model.hpp の一致検査、生成コードの ROS 2 でのビルドを検査します。

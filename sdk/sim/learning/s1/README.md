# RoboMaster S1 の目標到達と強化学習

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 実機なしでプロジェクトを作る

[02 の手順](../../../../dev-env/docs/MD/User/RoboMaster-S1/02-project.md) に従い、desktop コンテナの VS Code の統合ターミナルで実行します。

```bash
s1 project new mytraining --training
s1 train mytraining
s1 project new mycontroller --from mytraining
s1 project build mycontroller --sim
s1 project deploy mycontroller --sim
s1 project run mycontroller --sim --live
```

--sim を付けると、ビルド、配置、実行を PC の上で行います。結果は /workspace/artifacts/s1-sim/mycontroller/ に保存されます。

## 学習結果から推論プロジェクトを作る

学習用プロジェクトの io.yaml で必要な信号を選び、学習後に `s1 project new mycontroller --from mytraining` を実行して C++ コードを生成します。学習済みのモデルと入出力は推論プロジェクトに保存されます。SIM と実機では同じ LWRCL ノードをビルドします。

```bash
s1 project build mycontroller --sim
s1 sim mycontroller
s1 project build mycontroller
```

[機体への配布と停止](../../../../dev-env/docs/MD/User/RoboMaster-S1/02-project.md) と [Zenoh の接続設定](../../../robot/s1/ros2/README.md) を参照してください。

## 学習の仕組み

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

時間の刻みは、学習が 0.25 秒、評価が 0.10 秒です。シード 42 で 2 回学習したところ、両方の policy.npy の SHA-256 が一致しました。次の表は、同梱モデルのシミュレーション結果です。

| 評価シード | 成功 | 壁接触 | 平均所要時間 | 終了時の平均残距離 |
| --- | ---: | ---: | ---: | ---: |
| 20261214 | 64 / 64 | 0 | 5.23 秒 | 4.71 cm |
| 123 | 128 / 128 | 0 | 5.01 秒 | 4.74 cm |

この課題は、障害物のない平面上の短距離移動に限っています。そのため、実機のスリップ、測位誤差、通信遅延や、障害物回避の性能は、この評価では分かりません。`test_policy.py` は、CPU の Python と C++ の出力を 150 組の入力で比べるほか、学習の再現性、到達率、停止、破損データの拒否も検査します。

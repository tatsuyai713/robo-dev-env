# サンプル

[RoboMaster S1 の C++ アプリ開発](../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md)

- [microduck-app](microduck-app) は制御、機体接続、Zenoh 通信、単体テストを分離した CMake プロジェクトです。
- [lwrcl](lwrcl) は Cyclone DDS、Fast DDS、Zenoh のどれにも共通で使える CMake プロジェクトです。

[公開 MCAP 4 件の内容と出典](../dev-env/docs/MD/Technical/Environment/07-public-mcap.md)は別のページにまとめています。取得し直すときは、リポジトリ直下で `./dev-env/scripts/prepare-assets public-mcap` を実行します。

[MCAP Navigator](https://127.0.0.1:8081/) の `samples/` からは、公開データと、Microduck と S1 の走行例を開けます。新しく記録したものは `recordings/` に表示されます。

`verify-policy/` と `verify-policy-final/` には、検証用のポリシーとマニフェストが入っています。

## RoboMaster S1 の MuJoCo 記録

[表示の準備](../dev-env/docs/MD/Technical/RoboMaster-S1/05-s1-lichtblick.md) を済ませてから、MCAP Navigator の **samples → s1** を開きます。最初に tour を選ぶと、3D 表示、カメラ、車輪速度、IMU を一度に見られます。ここにある記録は、すべて PC で生成したシミュレーションのものです。

| 記録 | 確認する動き |
|---|---|
| [tour](s1/tour.mcap) | 前進、横移動、旋回しながらの前進、後退。カメラの向きと LED も変化 |
| [forward](s1/forward.mcap) | 直進約 42 cm。加速と減速で IMU の X 軸の符号が反転 |
| [strafe](s1/strafe.mcap) | 左へ約 39 cm。対角の車輪が同じ向きに回転 |
| [turn](s1/turn.mcap) | 左旋回約 62 度。角速度と車輪の符号を比較 |
| [camera-sweep](s1/camera-sweep.mcap) | 車体の位置を保ち、カメラを左右・上下に回す |
| [light-show](s1/light-show.mcap) | 車体 4 面と上部左右各 8 灯で点灯、明滅、点滅、流れる表示を比較 |

![Microduck](microduck-render.png)

## Microduck のセンサー記録

MCAP Navigator の **samples → microduck** を開いてファイルを選びます。[純正 robotd の歩行記録](microduck/robotd-walk-forward.mcap) には、着座から起立、前進までの 800 周期（約 16 秒）が入っています。[検証方法](../dev-env/docs/MD/Technical/Microduck/04-robotd.md) の手順で、実測位置と推定位置を比べられます。

次の表にある SDK の記録は、どれも MuJoCo のシミュレーション 8 秒分で、実機の計測値とは異なります。

| ファイル | 指令 (前後 m/s, 左右 m/s, 旋回 rad/s) | 動作 |
|---|---|---|
| [stand](microduck/stand.mcap) | 0, 0, 0 | 静止姿勢 |
| [walk-forward](microduck/walk-forward.mcap) | 0.22, 0, 0 | 前方へ約 93 cm |
| [sidestep](microduck/sidestep.mcap) | 0, 0.28, 0 | 左へ約 60 cm |
| [turn-left](microduck/turn-left.mcap) | 0, 0, 1.25 | 左旋回 |
| [arc-right](microduck/arc-right.mcap) | 0.15, 0, −0.5 | 右へ弧を描いて前進 |
| [reverse-command](microduck/reverse-command.mcap) | −0.28, 0, 0 | 後退指令に対してほぼ静止 |

各ファイルには 50 Hz で IMU、TF、関節、機体姿勢、時刻、制御出力を各 400 件、RViz 用のメッシュ参照を 9 件収録しています。3D 表示には、開発環境が配信する URDF と STL を使います。標準バイナリをビルド済みの環境であれば、`dev-env/scripts/record-microduck-samples` を実行すると、足りないファイルだけを生成し直せます。

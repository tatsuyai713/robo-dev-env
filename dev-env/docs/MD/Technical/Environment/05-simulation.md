# 05　SIL、デスクトップ、MCAP

[Microduck アプリの SIL と実機転送](../Microduck/06-microduck-app.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../Microduck/04-robotd.md)

## Lockstep SIL

Lockstep SIL では、`sdk/sim/sil.py` が MuJoCo の `InvertedPendulum-v5` を進め、選択した C++ 実行ファイル（既定は `artifacts/bin/pendulum/balance`）と標準入出力でやり取りして step ID を照合します。制御側が応答するまでの期限は、実時間で 2 秒です。シミュレーション時刻は整数の ns で進み、物理モデルを reset すると episode ID が増えます。既定では、描画なしで 500 ステップ実行します。記録するときは既定で毎秒 100 ステップまでに抑え、停止したあとで、step ID が連続しているかと、必須トピックそれぞれの件数を検証します。

```bash
./scripts/workspace exec dev ./scripts/run-sil artifacts/sil-seed42 --steps 200 --seed 42 --realtime
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info artifacts/sil-seed42
./scripts/workspace exec dev ./scripts/replay artifacts/sil-seed42
```

| ROS 2 トピック | 型 | 内容 |
|---|---|---|
| `/sil/joint_states` | `sensor_msgs/msg/JointState` | シミュレーション時刻付き関節位置・速度 |
| `/sil/clock` | `rosgraph_msgs/msg/Clock` | シミュレーション時刻 |
| `/sil/step` | `std_msgs/msg/String` | JSON v1 の step、episode、seed、結果状態、requested/applied action、reward、終了理由 |
| `/sil/lwrcl_status` | `std_msgs/msg/String` | lwrcl 診断ノード起動時の heartbeat |

記録は、`rosbag2_storage_mcap` が ROS 2 の CDR を Zstd のチャンク圧縮で保存します。bag の受信時刻と、`JointState.header.stamp` や `sim_time_ns` とでは用途が違います。欠損がないかを調べるには、`/sil/step` の step ID を使ってください。ディレクトリは、一度の実行につき一つ作られます。再生するときは、トピックを `/replay/*` にリマップします。別のプロセスで記録している場合は、Ctrl+C で止めたあと、`metadata.yaml` ができるまで待ちます。

## lwrcl と ROS 2 の疎通

```bash
./scripts/workspace --profile lwrcl up -d --build lwrcl
./scripts/workspace logs -f lwrcl
# 別の端末
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 topic echo --once /sil/lwrcl_status std_msgs/msg/String
```

KDE のターミナルから診断ノードを起動する場合は、`./scripts/run-lwrcl-diagnostic` を使います。
lwrcl と ROS 2 は、起動時に同じ router と ROS ドメインを使います。`lwrcl` のプロファイルでは、Zenoh、CDR、lwrcl をソースから構築します。

## Lichtblick で SIL をライブ観測

1. [Lichtblick](https://127.0.0.1:8080/) を開きます。Lichtblick は、同じホストとポートの `/live` を通して Foxglove WebSocket に接続します。
2. KDE のアプリメニューから **MuJoCo SIL** を起動します。ホストの端末で `./scripts/run-dev sil` を実行しても起動できます。既定では MuJoCo のウィンドウを開き、1,500 ステップ実行して MCAP を記録します。
3. **Topics** に `/sil/joint_states`、`/sil/clock`、`/sil/step` が出ていることを確かめます。**Plot** パネルでは、たとえば `/sil/joint_states.position[1]` で倒立振子の角度を表示できます。

Lichtblick Desktop から直接接続する場合は、**Foxglove WebSocket** を選んで `wss://127.0.0.1:8765` を指定します。ポートを変えている場合は、`.env` の `FOXGLOVE_PORT` に合わせてください。リアルタイムモードでは、壁時計に合わせてステップを進めます。描画や計算が周期に収まらないときは、シミュレーションが遅くなります。

## Lichtblick で MCAP を閲覧

[MCAP Navigator](https://127.0.0.1:8081/) の左ペインから、保存済みの `.mcap` を選びます。ライブ画面を開いたままでも使えます。`artifacts/` は読み取り専用でマウントされています。別のポートを使うときは、`.env` の `LICHTBLICK_PORT` と `MCAP_NAVIGATOR_PORT` を変更します。外部の公開データで試したいときは、[公開 MCAP サンプル](07-public-mcap.md) を見てください。

## KDE / Selkies GUI

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

ブラウザで [KDE デスクトップ](https://127.0.0.1:6443/) を開き、ホストのユーザー名と、セットアップのときに入力したパスワードでログインします。HTTPS には開発用 CA が署名した証明書を使います。ログインしたら、KDE のターミナルで次を実行します。

```bash
cd /workspace
./scripts/run-sil artifacts/gui-01 --gui --realtime
ros2 launch /sdk/sim/view.launch.py
```

RViz を先に起動しておく場合は、別のターミナルを使います。RViz では、Fixed Frame を `world` に設定し、RobotModel を追加して `/robot_description` を選ぶと、倒立振子が表示されます。KDE の GUI は Selkies WebRTC で配信しています。

Webtop のソースは [containers/webtop/](../../../../containers/webtop/README.md) に取り込んであり、直接編集できます。ROS 2 と開発ツールは、ローカルのユーザー Dockerfile が同じイメージに導入し、あわせて KDE のアプリメニューに `Robot Development Terminal`、`MuJoCo SIL`、`Microduck SIL` を追加します。Compose の開発用 Zenoh router は内部ネットワークを使い、GUI、Lichtblick、Foxglove はホストの loopback に公開されます。

Lichtblick、Isaac Lab、ROS 2 の各コンテナは、同じワークスペースの `artifacts/` を見ています。Isaac Lab の GPU コンテナは、ホストから `scripts/isaac` で実行します。同じ PC で複数の SIL を同時に動かす場合は、実行ごとに別の `ROS_DOMAIN_ID` を設定してください。

## コンテナ内で手動実行

```bash
./scripts/run-dev start
./scripts/run-dev shell
# 以降は dev コンテナのシェル内
./scripts/run-sil artifacts/sil-run
```


### KDE の画面配信と NVENC

Linux では、初回の `./scripts/run-dev setup` が NVIDIA Container Toolkit と NVIDIA ドライバーの DRM レンダーノードを検出し、[Desktop 用 Compose 設定](../../../../compose.desktop-nvidia.yaml) を選びます。KDE イメージを作ったあとには、同じ GPU 設定の一時コンテナで、H.264 を 1440×900、30 フレーム実際にエンコードして試します。ヘッドレス専用のセットアップは、この対象に入りません。通常の `gui` は再ビルドも試験も行わず、自動選択したエンコーダーを初回から使って配信します。また、Xvfb 上の KWin の画面合成を止めて、透過やウィンドウのアニメーションによる CPU 負荷を抑えています。

```bash
# 初回テストだけを再実行
./scripts/workspace check-encoder
# KDE にブラウザで接続してから実際の配信方式を確認
./scripts/workspace logs --no-color desktop | grep 'Stream settings active' | tail -1
```

配信ログに `Encoder: NVENC` と出ていれば、NVENC が有効になっています。NVIDIA のデバイスがない場合は、CPU の x264 を使います。NVENC を検出したのに圧縮試験に失敗した場合は、セットアップがエラーで終了します。自動判定に任せず自分で指定するときは、ホストで `export ROBOT_DESKTOP_ENCODER=software` または `export ROBOT_DESKTOP_ENCODER=nvenc` を設定してから、セットアップと起動を行ってください。後者を指定すると、NVIDIA のデバイスが見つからない場合に停止します。`unset ROBOT_DESKTOP_ENCODER` で自動判定に戻ります。設定を変えると Desktop コンテナが作り直されるので、先に作業を保存しておいてください。

### Chrome の WebGL

ホストの Docker が NVIDIA GPU を CDI または NVIDIA ランタイムとして公開している場合、`scripts/workspace` は `compose.browser-nvidia.yaml` を追加します。このときブラウザは ANGLE と Vulkan で WebGL を処理し、仮想 X11 への合成は CPU が受け持ちます。KDE 全体や MuJoCo のネイティブウィンドウを GPU で動かす設定とは別のものです。

KDE で Microduck の 3D パネルを開いた状態で、ホストの `dev-env` から `./scripts/check-browser-gpu` を実行すると、Chrome の GPU プロセスと NVIDIA デバイスの接続、GPU 全体の使用状況が分かります。GPU を明示的に指定するには `ROBOT_BROWSER_GPU=nvidia ./scripts/run-dev gui`、ソフトウェア描画にするには `ROBOT_BROWSER_GPU=software ./scripts/run-dev gui` で起動します。切り替えるとブラウザが作り直されるので、作業を保存してから実行してください。

# 05　SIL、デスクトップ、MCAP

[Microduck アプリの SIL と実機転送](../Microduck/06-microduck-app.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../Microduck/04-robotd.md)

## 機種別の SIL

- Microduck のビルド済みアプリを選ぶには、KDE の **Robot Control Center → Microduck → App SIL** を開きます。[SIL での動作確認](../../User/Microduck/05-sil.md)
- RoboMaster S1 で SIM を起動して収録するには、**RoboMaster S1 → S1 SIM + Record MCAP** を選びます。Ctrl+C で収録を終了します。[S1 の操作と観測](../RoboMaster-S1/05-s1-lichtblick.md)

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

デスクトップの機種別フォルダで **Microduck Live** または **S1 Live** を開きます。SIM のトピックは `/sim` 配下にあります。Microduck の関節状態は `/sim/microduck/joint_states`、S1 の位置と速度は `/sim/odom` で確認できます。

## Lichtblick で MCAP を閲覧

[MCAP Navigator](https://127.0.0.1:8081/) の左ペインから、保存済みの `.mcap` を選びます。ライブ画面を開いたままでも使えます。`artifacts/` は読み取り専用でマウントされています。別のポートを使うときは、`.env` の `LICHTBLICK_PORT` と `MCAP_NAVIGATOR_PORT` を変更します。外部の公開データで試したいときは、[公開 MCAP サンプル](07-public-mcap.md) を見てください。

## KDE / Selkies GUI

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

ブラウザで [KDE デスクトップ](https://127.0.0.1:6443/) を開き、ホストのユーザー名と、セットアップのときに入力したパスワードでログインします。HTTPS には開発用 CA が署名した証明書を使います。機種ごとの起動手順はこの章の冒頭を参照してください。

[Webtop の公開ベースイメージ](../../../../containers/webtop/README.md) に開発用の設定を追加します。ROS 2 と開発ツールは、ローカルのユーザー Dockerfile が同じイメージに導入し、あわせて KDE のアプリメニューに `Robot Development Terminal`、`Microduck SIL` を追加します。Compose の開発用 Zenoh router は内部ネットワークを使い、GUI、Lichtblick、Foxglove はホストの loopback に公開されます。

Lichtblick、Isaac Lab、ROS 2 の各コンテナは、同じワークスペースの `artifacts/` を見ています。Isaac Lab の GPU コンテナは、ホストから `scripts/isaac` で実行します。同じ PC で複数の SIL を同時に動かす場合は、実行ごとに別の `ROS_DOMAIN_ID` を設定してください。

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

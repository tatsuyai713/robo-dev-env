# 05　RoboMaster S1 ｜ Lichtblick で見る・記録する

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

SIM と実機の ROS 2 トピックを同じ画面で表示し、MCAP に記録します。ライブには「RoboMaster S1 • Live」、記録の再生には「RoboMaster S1 • MCAP」を使います。用途ごとのレイアウト選択は不要です。RViz は起動しません。実機のカメラとマイクは指定した場合にだけ取得します。

![S1 SIM のライブ画面。左に 3D モデルと四輪速度、右に映像、診断、IMU](s1-lichtblick.png)

## 1. コンテナで試す

リポジトリ直下で初回は `./dev-env/scripts/run-dev setup`、起動時は `./dev-env/scripts/run-dev gui` を実行します。表示された URL で KDE にログインし、デスクトップの **RoboMaster S1** フォルダを開きます。この方法ではホストに ROS 2 や Python の追加パッケージを用意する必要はありません。

| アイコン | 動作 |
|---|---|
| S1 Tour | 保存済みの走行例を開きます。初回確認に使います |
| S1 MuJoCo SIM | 実機なしでシミュレーションとライブ表示を開始します。指令を受けるまで車体は静止します |
| S1 SIM + Record MCAP | 同じ SIM を記録付きで開始し、保存場所を端末に表示します |
| S1 Live | 実行中の S1 セッションの観測画面を開き直します |
| S1 MCAP Navigator | 保存済みのファイルを選びます |

### 自分で保存した MCAP を確認する

1. **S1 SIM + Record MCAP** を選択します。ホストから起動する場合は `./dev-env/scripts/run-dev s1-sim --record` を使います。どちらか一方で起動します。
2. 端末に表示される保存先 `dev-env/artifacts/s1-sim-日時-PID` を確認します。数秒待ち、起動した端末で **Ctrl+C** を押します。保存処理が終わるまで端末を閉じずに待ちます。
3. **S1 MCAP Navigator** またはホストの [MCAP Navigator](https://127.0.0.1:8081/) を開きます。左上の **Refresh** を押し、**bags → recordings → 手順 2 のフォルダ** を展開して `_0.mcap` で終わるファイルを選びます。
4. **SELECTED** に目的のパスが表示されたことを確認します。下部の ▶ で再生、Ⅱ で一時停止、横長のバーで時刻を移動できます。映像が出るまで最初のキーフレームを待ちます。
5. **Topics** で `/camera/image_color/ffmpeg`、`/camera/image_color`、`/imu`、`/sdk/wheels` を確認します。指令を送っていない記録では、車輪速度がゼロでも映像と静止時の加速度が届きます。

同梱サンプルは **samples**、自分の記録は **recordings** です。高頻度トピックに関する Alerts は 60 Hz を超えるトピックがある場合の負荷に関するお知らせです。表示が重い場合は不要なパネルを閉じてください。

### ホストの ROS 2 CLI を使う場合の追加準備

Ubuntu 24.04 の PC で、リポジトリ直下から実行します。[ROS 2 の準備](07-s1-api.md) に従い、Jazzy、colcon、rmw_zenoh_cpp、ros-jazzy-ffmpeg-image-transport と S1 用の Python 環境を用意してください。Docker Engine、Compose v2 と ros-jazzy-rosbag2-storage-mcap も使用します。

```bash
# 開発環境をまだ導入していない場合のみ
./dev-env/scripts/run-dev setup

# 既存環境を更新する場合は上の setup の代わりに実行
./dev-env/scripts/workspace build gateway router lichtblick

# 新規と更新のどちらでも実行
./sdk/s1 ros2 build
./sdk/s1 lichtblick prepare
./dev-env/scripts/run-dev gui
```

`prepare` は ROS 2 で使用する S1 の Xacro を展開し、URDF、メッシュ、テクスチャ、ROS 2 メッセージ定義を dev-env/artifacts/s1-lichtblick に用意します。導入済みの GUI を更新するときは、作業中のファイルを保存してから GUI を再起動してください。

## 同梱の MCAP を再生する

[MCAP Navigator](https://127.0.0.1:8081/) で **samples → s1 → tour.mcap** を開きます。実機、ADB、SIM の起動は不要です。[全 6 件の比較](../../../../../samples/README.md) から目的の動きを選べます。以前のレイアウトを保存済みの場合、3D パネルのトピック設定で `/sim/markers` を表示すると LED が見えます。

![tour.mcap の再生中。左がファイル一覧、中央が S1 と四輪速度、右がカメラと IMU、下が時間軸](s1-navigator.png)

- **Wheels** で前進中の四輪と、横移動中の対角の車輪を比較します。
- **Image** は H.264 を復号した画像です。camera-sweep で車輪が静止していても、画面上の壁の目印と床の位置が変わることを確認します。
- **IMU** の加速度は m/s²、角速度は rad/s です。水平静止時の Z 軸には重力に相当する約 9.81 m/s² が現れます。

### 自分で生成して確認する

リポジトリ直下で実行します。生成は専用のローカル Zenoh ルーターと名前空間を使い、同名のサンプルを置き換えます。検査だけなら最後のコマンドを実行します。

```bash
./sdk/s1 ros2 samples tour
./sdk/s1 ros2 samples
./sdk/s1 ros2 check-samples
```

検査では各記録を読み直し、H.264 の復号結果と保存済みの画像を比較します。記録には指令も含まれます。閲覧には Navigator を使い、実機に接続した ROS グラフで全トピックを再送しないでください。

## 2. 実機を使わずに確認する

```bash
# 端末 A
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 lichtblick sim
```

KDE のブラウザーが起動中なら S1 専用画面が開きます。ホスト PC のブラウザーでは端末に表示される URL を開きます。[既定のライブ画面](https://127.0.0.1:8080/?robot=s1&openIn=web&ds=foxglove-websocket&ds.url=wss%3A%2F%2F127.0.0.1%3A8080%2Fs1-live) は SIM 起動中に利用できます。`--no-view` で自動表示を省き、`./sdk/s1 lichtblick view` で後から開けます。

```bash
# 端末 B。端末 A と同じ SIM の接続先を使用
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic echo /diagnostics --once
./sdk/s1 ros2 topic pub -r 20 -t 20 /cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
./sdk/s1 ros2 topic echo /odom --once
```

前進中は四輪速度が正になり、3D モデルに対して床のグリッドが移動します。端末 A の Ctrl+C で記録を確定し、SIM と専用ブリッジを終了します。`--seconds 60` のように時間を指定しても終了できます。表示だけが必要な場合は `--no-record` を付けます。

## 3. Wi-Fi の実機を表示する

[初回セットアップ](04-robomaster-s1.md) 後に、ほかの S1 ゲートウェイ、ユーザーアプリと SIM を終了します。登録が複数なら ./sdk/s1 list で確認し、S1_ID を設定します。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 lichtblick real --seconds 60
```

この起動方法では車輪への実出力は無効です。既定で実映像を配信します。音声も必要なら、周囲の撮影・録音の許可と、純正 dji_camera の停止、dji_hdvt_uav の稼働を確認し、先のコマンドの代わりに次を使います。

```bash
./sdk/s1 lichtblick real --seconds 60 \
  --camera 90 --mic-seconds 10
```

映像の連続配信は `--camera live`、枚数指定は 1〜300 枚、録音は 1〜600 秒です。配信は ROS 2 ブリッジの購読開始時に始まり、指定した分だけで終了します。映像は `/camera/image_color/ffmpeg` の H.264 を `ros-jazzy-ffmpeg-image-transport` で復号して Image パネルに渡します。ブラウザーを開く前に配信が終わっても記録を確認できます。

### 最後の画像で止まった場合

実行中なら Topics で /camera/image_color の受信数を確認します。旧版 Launcher では live 指定時に 300 枚ごとに再取得するため、切り替え時に短い途切れがあります。新版はセッション中に同じカメラを開いたまま配信します。実機の観測時間は既定 300 秒、最大 3500 秒です。録画不要なら `--no-record` を指定します。

KDE の S1 ライブ画面は 1 枚です。実行中に `./sdk/s1 lichtblick view` で再表示できます。配信終了後は MCAP Navigator に切り替えます。

### 解像度の選択

標準は 1280×720 のまま Hantro H1 で H.264 に圧縮します。縮小時は GC320 の 2D 処理で 640×360 にし、同じ H1 に渡します。推論は CPU の NEON を使用できます。下の 2 行は別々の起動例です。

```bash
./sdk/s1 lichtblick real --camera 120 --seconds 40
./sdk/s1 lichtblick real --camera 120 --camera-size 640x360 --seconds 40
```

## 4. PC と機体の役割

```mermaid
flowchart TD
  A["S1 Launcher"] -->|Wi-Fi TLS| B["PC の SDK ゲートウェイ"]
  B -->|Zenoh 7447| C["S1 ROS 2 ブリッジ"]
  D["S1 SIM"] --> E["ROS 2 Jazzy と専用の Zenoh ルーター"]
  C --> E
  E --> F["Foxglove Bridge"]
  F -->|WSS /s1-live| G["Lichtblick と S1 レイアウト"]
  E --> H["rosbag2 と MCAP"]
  H --> I["MCAP Navigator"]
  J["同じ S1 URDF とテクスチャ"] --> G
  J --> I
```

既定の ROS 2 接続先は SIM が 127.0.0.1 の 7448 番、実機が 7458 番です。専用の s1-foxglove コンテナがルーターを起動します。通常の Microduck 用 `/live` と別経路で、ブラウザーには ROS 2 への指令送信権限を付けていません。別の `ros2 sim` や `ros2 real` は同時に起動しません。

| パネル | 使用するデータ |
|---|---|
| 3D | /tf、/tf_static と /models/s1/s1.urdf。追従フレームは base_link、床は odom |
| 車輪 | /sdk/wheel_speeds の前左、前右、後左、後右。単位は m/s |
| Image | /camera/image_color。実機では --camera が必要 |
| DiagnosticSummary | /diagnostics の通信、監視状態、入力 |
| IMU | /imu の角速度 rad/s と加速度 m/s² |
| Goal と Velocity | /rl/goal、/rl/distance、/odom と /rl/cmd_vel。別途学習ノードを起動 |
| Vision と Latency | /vision/bright_region、/vision/confidence と /vision/inference_us |
| App | /s1/value の値 |

3D モデル下のタブで、Wheels、Goal、Velocity、Vision、Latency、App のグラフを切り替えます。未配信のトピックには値が表示されません。

## 5. 記録を再生する

記録は dev-env/artifacts/s1-sim-日時-PID または s1-real-日時-PID に作成されます。[MCAP Navigator](https://127.0.0.1:8081/) で recordings から対象フォルダーの .mcap を開きます。S1 の計測、画像処理、学習のどの記録でも同じ MCAP レイアウトが開きます。学習記録のみを開く場合も `prepare` で 3D モデルを用意してください。

既存の ROS 2 セッションを記録するだけなら、同じ ROS_DOMAIN_ID と S1_ROS_PORT を設定し、別端末で `./sdk/s1 lichtblick record --seconds 30` を実行します。記録フォルダー名は s1-record-日時-PID です。Zstd 圧縮を使い、カメラは H.264 と表示用の復号画像の両方を保存します。長時間の収録前に空き容量を確認してください。

## 6. 切り分け

- `./sdk/s1 lichtblick test` は機体と GUI を使わず、一時ポートで SIM とブリッジを起動します。Node.js 22 以降を使用します。静的 TF、動的 TF、IMU、四輪速度、診断、H.264、復号画像の 7 種を WebSocket から受信し、記録結果を表示します。
- 映像が届かない場合は `./sdk/s1 ros2 topic hz /camera/image_color` と `./sdk/s1 ros2 topic hz /camera/image_color/ffmpeg` を順に確認します。両方とも止まった場合は撮影枚数とゲートウェイのログを確認します。
- 3D が出ない場合は `prepare` の成功と /tf_static の有無を確認します。60 Hz を超えるトピックの警告は、複数ノードから送られる TF などでも表示されます。
- `/s1-live` が 502 のときは専用ブリッジが稼働中か、古い GUI イメージが残っていないかを確認します。自作レイアウトの変更は保存されます。初期配置に戻す場合は別名でバックアップし、S1 用レイアウトを削除して画面を開き直します。

## 7. 縮小画像を機体で推論する

```bash
./sdk/s1 lichtblick real --camera 180 --camera-size 640x360 --vision bright --seconds 40 --no-record
```

Image に映像、Vision タブに明るい領域の重心と平均スコア、Latency タブに推論時間を表示します。座標は左上が原点で、右端と下端が 1 です。スコア 0 の座標は使いません。720p 映像を配信する場合は `--camera-size 640x360` を省きます。どちらも機体上では 640×360 の縮小結果を直接 NEON で読みます。`--no-record` を外すと 4 種の /vision トピックも MCAP に記録します。[モデルとトピックの仕様](07-s1-api.md) を参照してください。

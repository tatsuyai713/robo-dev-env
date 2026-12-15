# 05　Lichtblick による観測と記録

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

Lichtblick で、SIM と実機の ROS 2 トピックを同じ画面に表示し、MCAP に記録します。ライブ表示は「RoboMaster S1 • Live」、記録の再生は「RoboMaster S1 • MCAP」を開きます。RViz は起動しません。実機のカメラとマイクは、指定したときだけ取得します。

![S1 SIM のライブ画面。左に 3D モデルと四輪速度、右に映像、診断、IMU](s1-lichtblick.png)

## 1. コンテナで試す

リポジトリ直下で、初回は `./dev-env/scripts/run-dev setup`、起動時は `./dev-env/scripts/run-dev gui` を実行します。KDE にログインして、デスクトップの **RoboMaster S1** フォルダを開きます。ROS 2 と Python の依存パッケージはコンテナに入っています。

| アイコン | 動作 |
|---|---|
| S1 Tour | 保存済みの走行例を開きます。初回確認に使います |
| S1 MuJoCo SIM | 実機なしでシミュレーションとライブ表示を開始します。指令を受けるまで車体は静止します |
| S1 SIM + Record MCAP | 同じ SIM を記録付きで開始し、保存場所を端末に表示します |
| S1 Live | 実行中の S1 セッションの観測画面を開き直します |
| S1 MCAP Navigator | 保存済みのファイルを選びます |

### 自分で保存した MCAP を確認する

1. **S1 SIM + Record MCAP** を選びます。ホストから起動する場合は `./dev-env/scripts/run-dev s1-sim --record` を使います。起動するのは、どちらか一方だけです。
2. 端末に表示される保存先 `dev-env/artifacts/s1-sim-日時-PID` を見ておきます。数秒待ってから、起動した端末で **Ctrl+C** を押し、保存処理が終わるまで端末を閉じずに待ちます。
3. **S1 MCAP Navigator** またはホストの [MCAP Navigator](https://127.0.0.1:8081/) を開きます。左上の **Refresh** を押し、**bags → recordings → 手順 2 のフォルダ** を展開して `_0.mcap` で終わるファイルを選びます。
4. **SELECTED** に目的のパスが表示されていれば、ファイルを選べています。下部の ▶ で再生、Ⅱ で一時停止、横長のバーで時刻の移動ができます。映像は、最初のキーフレームが来るまで待つと出ます。
5. **Topics** で `/camera/image_color/ffmpeg`、`/camera/image_color`、`/imu`、`/sdk/wheels` があることを確かめます。指令を送っていない記録では車輪速度はゼロですが、映像と静止時の加速度は届いています。

同梱のサンプルは **samples** に、自分の記録は **recordings** に入っています。高頻度トピックについての Alerts は、60 Hz を超えるトピックがあるときに出る、負荷のお知らせです。表示が重いときは、使わないパネルを閉じてください。

### ホストの ROS 2 CLI を使う場合の追加準備

Ubuntu 24.04 の PC で、リポジトリ直下から実行します。[ROS 2 の準備](07-s1-api.md) に従い、Jazzy、colcon、rmw_zenoh_cpp、ros-jazzy-ffmpeg-image-transport と S1 用の Python 環境を用意してください。Docker Engine、Compose v2 と ros-jazzy-rosbag2-storage-mcap も使います。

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

`prepare` は ROS 2 で使う S1 の Xacro を展開し、URDF、メッシュ、テクスチャ、ROS 2 メッセージ定義を dev-env/artifacts/s1-lichtblick に用意します。導入済みの GUI を更新するときは、作業中のファイルを保存してから GUI を再起動してください。

Compose の `s1-foxglove` は、起動元で export した `ROS_DOMAIN_ID` を使います。未設定時は 77 です。S1 の配信元と同じ値を指定してください。

## 同梱の MCAP を再生する

[MCAP Navigator](https://127.0.0.1:8081/) で **samples → s1 → tour.mcap** を開きます。実機、ADB、SIM はどれも起動しなくて構いません。ほかの動きを見たいときは、[全 6 件の比較](../../../../../samples/README.md) から選べます。LED が見えない場合は、3D パネルのトピック設定で `/sim/markers` を表示にします。

![tour.mcap の再生中。左がファイル一覧、中央が S1 と四輪速度、右がカメラと IMU、下が時間軸](s1-navigator.png)

- **Wheels** では、前進中の四輪と、横移動中の対角の車輪を見比べます。
- **Image** には H.264 を復号した画像が出ます。camera-sweep では、車輪が止まったままでも、画面上の壁の目印と床の位置が変わっていきます。
- **IMU** の加速度は m/s²、角速度は rad/s です。水平静止時の Z 軸には重力に相当する約 9.81 m/s² が現れます。

### 自分で生成して確認する

リポジトリ直下で実行します。生成には専用のローカル Zenoh ルーターと名前空間を使い、できたファイルで同名のサンプルを置き換えます。検査だけでよければ、最後のコマンドだけを実行します。

```bash
./sdk/s1 ros2 samples tour
./sdk/s1 ros2 samples
./sdk/s1 ros2 check-samples
```

検査では各記録を読み直し、H.264 の復号結果を保存済みの画像と比べます。記録には指令も含まれているので、見るときは Navigator を使い、実機につながった ROS グラフで全トピックを再送しないでください。

## 2. 実機を使わずに確認する

```bash
# 端末 A
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 lichtblick sim
```

KDE のブラウザが起動していれば、S1 専用の画面が開きます。ホスト PC のブラウザで見る場合は、端末に表示される URL を開いてください。[既定のライブ画面](https://127.0.0.1:8080/?robot=s1&openIn=web&ds=foxglove-websocket&ds.url=wss%3A%2F%2F127.0.0.1%3A8080%2Fs1-live) は、SIM が起動している間に使えます。`--no-view` を付けると自動表示を省け、後から `./sdk/s1 lichtblick view` で開けます。

```bash
# 端末 B。端末 A と同じ SIM の接続先を使用
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic echo /diagnostics --once
./sdk/s1 ros2 topic pub -r 20 -t 20 /cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
./sdk/s1 ros2 topic echo /odom --once
```

前進している間は四輪速度が正になり、3D モデルに対して床のグリッドが動いて見えます。端末 A で Ctrl+C を押すと、記録が確定し、SIM と専用ブリッジが終了します。`--seconds 60` のように時間を指定して終わらせることもできます。表示だけでよい場合は `--no-record` を付けます。

## 3. Wi-Fi の実機を表示する

[初回セットアップ](04-robomaster-s1.md) を済ませたうえで、ほかの S1 ゲートウェイ、ユーザーアプリ、SIM を終了しておきます。機体を複数登録している場合は、./sdk/s1 list で ID を調べて S1_ID に設定します。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 lichtblick real --seconds 60
```

この起動方法では、車輪への実出力は無効になっています。実映像は既定で配信されます。音声も必要な場合は、周囲の撮影と録音の許可があること、純正 dji_camera が止まっていること、dji_hdvt_uav が動いていることを確かめたうえで、先のコマンドの代わりに次を使います。

```bash
./sdk/s1 lichtblick real --seconds 60 \
  --camera 90 --mic-seconds 10
```

映像を連続で配信するには `--camera live` を指定します。枚数で指定する場合は 1〜300 枚、録音は 1〜600 秒の範囲です。配信は ROS 2 ブリッジが購読を始めた時点で始まり、指定した分を送ると終わります。映像は、`/camera/image_color/ffmpeg` の H.264 を `ros-jazzy-ffmpeg-image-transport` で復号してから Image パネルに渡しています。ブラウザを開く前に配信が終わってしまっても、記録のほうで見られます。

### 最後の画像で止まった場合

実行中であれば、Topics で /camera/image_color の受信数を見ます。live を指定すると、Launcher はセッションの間ずっと同じカメラを開いたまま配信します。ゲートウェイが起動時に Legacy camera と表示した場合は、300 枚ごとに取得し直すので、切り替わるときに短い途切れが出ます。これを避けるには、`./sdk/s1 setup` で Launcher を更新してください。実機の観測時間は既定で 300 秒、最大 3500 秒です。録画が要らなければ `--no-record` を指定します。

KDE で開く S1 ライブ画面は 1 枚だけです。実行中であれば `./sdk/s1 lichtblick view` で表示し直せます。配信が終わった後は、MCAP Navigator に切り替えて見ます。

### 解像度の選択

標準では、1280×720 のまま Hantro H1 で H.264 に圧縮します。縮小を指定すると、GC320 の 2D 処理で 640×360 にしてから同じ H1 に渡します。推論には CPU の NEON を使えます。下の 2 行は、それぞれ別の起動例です。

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

既定の ROS 2 接続先は、SIM が 127.0.0.1 の 7448 番、実機が 7458 番です。ルーターは専用の s1-foxglove コンテナが起動します。この経路は通常の Microduck 用 `/live` とは別で、ブラウザには ROS 2 へ指令を送る権限を付けていません。別の `ros2 sim` や `ros2 real` は同時に起動しません。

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

3D モデル下のタブで、Wheels、Goal、Velocity、Vision、Latency、App のグラフを切り替えます。配信されていないトピックのグラフには、値が出ません。

## 5. 記録を再生する

記録は dev-env/artifacts/s1-sim-日時-PID または s1-real-日時-PID に作られます。[MCAP Navigator](https://127.0.0.1:8081/) の recordings から対象のフォルダをたどり、.mcap を開きます。S1 の計測、画像処理、学習のどの記録を開いても、同じ MCAP レイアウトになります。学習の記録だけを開く場合も、`prepare` で 3D モデルを用意しておいてください。

すでに動いている ROS 2 セッションを記録するだけなら、別の端末で同じ ROS_DOMAIN_ID と S1_ROS_PORT を設定し、`./sdk/s1 lichtblick record --seconds 30` を実行します。記録フォルダの名前は s1-record-日時-PID です。記録は Zstd で圧縮し、カメラは H.264 と表示用の復号画像の両方を保存します。長時間収録する前に、空き容量を確かめてください。

## 6. 切り分け

- `./sdk/s1 lichtblick test` は、機体も GUI も使わずに、一時ポートで SIM とブリッジを起動します。実行には Node.js 22 以降を使います。静的 TF、動的 TF、IMU、四輪速度、診断、H.264、復号画像の 7 種を WebSocket から受信し、記録の結果を表示します。
- 映像が届かないときは、`./sdk/s1 ros2 topic hz /camera/image_color` と `./sdk/s1 ros2 topic hz /camera/image_color/ffmpeg` を順に実行して、どちらが止まっているかを調べます。両方とも止まっていたら、撮影枚数とゲートウェイのログを見直します。
- 3D が出ないときは、`prepare` が成功しているか、/tf_static があるかを調べます。60 Hz を超えるトピックの警告は、複数のノードから送られる TF などでも出ます。
- `/s1-live` が 502 のときは、専用ブリッジが動いているか、古い GUI イメージが残っていないかを調べます。レイアウトに自分で加えた変更は保存されます。初期配置に戻したいときは、別名でバックアップを取ってから S1 用レイアウトを削除し、画面を開き直します。

## 7. 縮小画像を機体で推論する

```bash
./sdk/s1 lichtblick real --camera 180 --camera-size 640x360 --vision bright --seconds 40 --no-record
```

Image に映像、Vision タブに明るい領域の重心と平均スコア、Latency タブに推論時間が表示されます。座標は左上が原点で、右端と下端が 1 です。スコアが 0 のときの座標は使いません。720p の映像を配信したい場合は `--camera-size 640x360` を省きます。どちらの場合も、機体上では 640×360 に縮小した結果を NEON で直接読みます。`--no-record` を外すと、4 種の /vision トピックも MCAP に記録されます。詳しくは [モデルとトピックの仕様](07-s1-api.md) を見てください。

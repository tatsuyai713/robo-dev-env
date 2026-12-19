# 05　Lichtblick による観測と記録

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

Lichtblick で、SIM と実機の ROS 2 トピックを同じ画面に表示し、MCAP に記録します。ライブ表示は「RoboMaster S1 • Live」、記録の再生は「RoboMaster S1 • MCAP」を開きます。RViz は起動しません。映像、車輪、IMU、オドメトリなどの主要なトピックは、SIM と実機で名前と型が共通です。差は [トピック一覧](06-s1-topics.md) にまとめています。

![S1 SIM のライブ画面。左に 3D モデルと四輪速度、右に映像、診断、IMU](s1-lichtblick.png)

## 1　コンテナで試す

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
2. 端末に表示される保存先 `workspace/s1/results/recordings/s1-sim-日時-PID` を見ておきます。数秒待ってから、起動した端末で **Ctrl+C** を押し、保存処理が終わるまで端末を閉じずに待ちます。
3. **S1 MCAP Navigator** またはホストの [MCAP Navigator](https://127.0.0.1:8081/) を開きます。左上の **Refresh** を押し、**bags → workspace → s1 → results → recordings → 手順 2 のフォルダ** を展開して `_0.mcap` で終わるファイルを選びます。
4. **SELECTED** に目的のパスが表示されていれば、ファイルを選べています。下部の ▶ で再生、Ⅱ で一時停止、横長のバーで時刻の移動ができます。映像は、最初のキーフレームが来るまで待つと出ます。
5. **Topics** で `/sim/camera/image_color`、`/sim/imu`、`/sim/sdk/wheels` があることを確かめます。指令を送っていない記録では車輪速度はゼロですが、映像と静止時の加速度は届いています。

同梱のサンプルは **samples** に、自分の記録は **recordings** に入っています。高頻度トピックについての Alerts は、60 Hz を超えるトピックがあるときに出る、負荷のお知らせです。表示が重いときは、使わないパネルを閉じてください。

### コンテナで表示用ファイルを準備する

```bash
s1 ros2 build
s1 lichtblick prepare
```

`prepare` は ROS 2 で使う S1 の Xacro を展開し、URDF、メッシュ、テクスチャ、メッセージ定義を `/robo-dev-env/dev-env/artifacts/s1-lichtblick` に用意します。通常はライブ表示の起動時に自動実行されます。

### 同梱の MCAP を再生する

[MCAP Navigator](https://127.0.0.1:8081/) で **samples → s1 → tour.mcap** を開きます。実機、ADB、SIM はどれも起動しなくて構いません。ほかの動きを見たいときは、[全 6 件の比較](../../../../samples/README.md) から選べます。LED が見えない場合は、3D パネルのトピック設定で `/sim/markers` を表示にします。

![tour.mcap の再生中。左がファイル一覧、中央が S1 と四輪速度、右がカメラと IMU、下が時間軸](s1-navigator.png)

- **Wheels** では、前進中の四輪と、横移動中の対角の車輪を見比べます。
- **Gimbal** では、ジンバルの左右と上下の角度（rad）と角速度（rad/s）を確認できます。角速度は [角度の差から計算した値](06-s1-topics.md#ジンバルの角度) です。3D モデルの砲身も同じ角度で動きます。**Gimbal** タブがない場合は、以前に保存されたレイアウトを使っています。Lichtblick のレイアウト一覧で、名前に「RoboMaster S1」が入ったものを削除し、ページを再読み込みしてください。独自に変更した配置も消えるため、必要なら先に書き出します。
- **Image** には `camera/image_color` の映像が出ます。同梱の 6 件は復号済みの画像、新しく生成した記録は実機と同じ H.264 で、どちらも同じパネルで表示できます。camera-sweep では、車輪が止まったままでも、画面上の壁の目印と床の位置が変わっていきます。
- 同梱の 6 件は、今の SIM とは周期と名前空間が違う設定で記録したものです。映像は 640×360 で約 10 Hz（ファイルを小さくするため、生成時に `S1_SIM_CAMERA=640x360@10` を指定）、`/joint_states` は 100 Hz、`/odom` と `/imu` は 50 Hz です。今の SIM（`s1 demo`、`s1 sim`）は、`/joint_states`、`/odom`、`/imu` が 50 Hz、映像が 1280×720 の 30 Hz です。トピック名にも `/sim` が付いていません。今の周期で見比べたいときは、次の手順で生成し直すか、`s1 demo` の記録を使います。
- **IMU** の加速度は m/s²、角速度は rad/s です。水平静止時の Z 軸には重力に相当する約 9.81 m/s² が現れます。

#### 自分で生成して確認する

ホスト PC の端末で、リポジトリ直下から実行します（KDE と開発コンテナでは `samples/` が読み取り専用なので、生成したファイルを書き込めません）。生成には専用のローカル Zenoh ルーターと名前空間を使い、できたファイルで同名のサンプルを置き換えます。検査だけでよければ、最後のコマンドだけを実行します。

```bash
s1 ros2 samples tour
s1 ros2 samples
s1 ros2 check-samples
```

検査では各記録を読み直して H.264 を全フレーム復号し、三つの映像トピックのデータが一致することを確かめます。復号済みの画像を含む以前の記録では、復号結果をその画像と比べます。記録には指令も含まれているので、見るときは Navigator を使い、実機につながった ROS グラフで全トピックを再送しないでください。

## 2　実機を使わずに確認する

```bash
# 端末 A
s1 lichtblick sim
```

KDE のブラウザが起動していれば、S1 専用の画面が開きます。ホスト PC のブラウザで見る場合は、端末に表示される URL を開いてください。[既定のライブ画面](https://127.0.0.1:8080/?robot=s1&openIn=web&ds=foxglove-websocket&ds.url=wss%3A%2F%2F127.0.0.1%3A8080%2Fs1-live) は、SIM が起動している間に使えます。`--no-view` を付けると自動表示を省け、後から `s1 lichtblick view` で開けます。

```bash
# 端末 B。端末 A と同じ SIM の接続先を使用
s1 ros2 topic echo /sim/diagnostics --once
s1 ros2 topic pub -r 20 -t 20 /sim/cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
s1 ros2 topic echo /sim/odom --once
```

前進している間は四輪速度が正になり、3D モデルに対して床のグリッドが動いて見えます。端末 A で Ctrl+C を押すと、記録が確定し、SIM と専用ブリッジが終了します。`--seconds 60` のように時間を指定して終わらせることもできます。表示だけでよい場合は `--no-record` を付けます。

## 3　Wi-Fi の実機を表示する

[初回セットアップ](04-robomaster-s1.md) を済ませます。観測と試験に USB は不要です。別の Lichtblick セッションを終了し、KDE のターミナルで実行します。

```bash
s1 list
s1 id
s1 wifi-status
s1 topic list -t
s1 lichtblick real --seconds 60
```

別の機体を選ぶには `s1 select シリアル番号` を実行します。`real` は選択した S1 の ROS 2 トピックを直接購読して表示と記録を行います。車輪指令は送りません。映像は購読に応じて機体内で配信を開始します。表示時間を省略すると 300 秒です。記録を省くには `--no-record`、画面を省くには `--no-view` を加えます。

**Topics** で対象機の `/s1_シリアル番号/sdk/wheels` と `/s1_シリアル番号/imu` を選び、受信件数と値を確認します。四輪の速度は `velocity[0..3]` が左前、右前、左後、右後の順で、単位は rad/s です。ジンバルの角度は `/s1_シリアル番号/joint_states` の `gimbal_joint` と `blaster_joint`、または **Gimbal** タブで確認します。IMU、電池、指令の応答（`sdk/ack`）と TF も確認できます。車輪が静止している間も、時刻が更新されていれば受信中です。Image パネルの購読先は `/s1_シリアル番号/camera/image_color` です。車輪のデータは `s1_telemetry`、画像は `s1_camera` が配信します。Topics で型が `foxglove_msgs/msg/CompressedVideo` であることを確認してください。Lichtblick が H.264 を直接復号します。3D モデルのフレーム名にも同じ機体識別子を付けています。

## 4　実行と観測の関係

```mermaid
flowchart TD
  subgraph S["S1 本体"]
    I["s1_camera"]
    T["s1_telemetry"] <-->|Zenoh| A["C++ アプリ"]
  end
  subgraph P["開発 PC"]
    D["s1 コマンド"]
    B["読み取り専用 Foxglove ブリッジ"]
    L["Lichtblick"]
    M["MCAP レコーダー"]
    B -->|WebSocket| L
  end
  D -. Wi-Fi 配布・撤去 .-> A
  T & I -->|Wi-Fi Zenoh| B
  T & I -->|Wi-Fi Zenoh| M
```

[実機の往復試験](../../User/RoboMaster-S1/09-shuttle.md) では、C++ アプリは機体内で車輪の回転量を読み、速度を決めます。PC は転送、実行管理、観測と記録を担当します。試験の終了処理が終わるまで Wi-Fi 接続を維持してください。SIM の場合は同じソースを PC 向けにビルドして仮想機体に接続します。

## 5　記録と問題の切り分け

| 症状 | 確認すること |
|---|---|
| 実機が一覧にない | `s1 id`、機体の IP、Wi-Fi の端末間通信、`s1 topic list -t` |
| 一覧にあるが値が出ない | `s1 topic info /s1_シリアル番号/imu --verbose` で配信元を確認。指令専用トピックは購読者しかいない場合があります |
| SIM しか見えない | SIM は `/sim/`、実機は `/s1_シリアル番号/`。対象セッションとパネルのトピック名を照合 |
| 実験後に表示が止まった | 正常終了した場合は [記録の再生](../../User/RoboMaster-S1/08-review.md) へ |

`s1 lichtblick real` の記録先は `/robo-dev-env/workspace/s1/results/recordings/s1-real-日時-PID/`、往復試験は `/robo-dev-env/workspace/s1/results/training/実験名/bench-日時/recording/` です。

## 6　fixedsized_msgs の表示

Topics で対象を選び、下表のパネルに割り当てます。ROS 1 の `fixedsized_msgs/型名` と ROS 2 の `fixedsized_msgs/msg/型名` を認識します。機体の通常のテレメトリーがない場合は、各分類の先頭のトピックを自動で開きます。

| 分類 | パネル | 表示内容 |
|---|---|---|
| FixedImage 21 型 | Image | VGA、HD、Full HD、QHD、UHD 4K の RGB8・BGR8・Mono8・16UC1 と 640 × 360 の yuv422_yuy2。encoding と step を確認します。 |
| PointCloud 11 型 | 3D | Hesai、Ouster、Velodyne の point_count 個の点を表示。座標変換がない場合は固定フレームを header.frame_id に合わせます。 |
| 補助型 7 型 | Raw Messages | FixedString16・32・64・128 の有効な文字列、FixedTime、FixedHeader、FixedPointXYZIRT の値 |

ライブ表示には配信元が公開したトピック、記録再生にはスキーマとメッセージを含む MCAP が必要です。S1 の機体内 Native トピックは PC へ自動転送されません。

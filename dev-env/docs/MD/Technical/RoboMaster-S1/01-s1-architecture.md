# 01　RoboMaster S1 のシステム構成と通信

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 01　純正 OS と追加ソフトウェアの境界

アプリは S1 の Android 上で一般ユーザーとして動作します。PC は USB でアプリを管理します。機体上のプロジェクトは独立した LWRCL ノードとして Zenoh で通信し、PC を切断した後も動作します。

## 02　PC と機体の通信経路

### 新規プロジェクトの機体内通信

```mermaid
flowchart LR
  subgraph S["S1 本体・Android API 19"]
    A["プロジェクト A<br/>LWRCL"]
    B["プロジェクト B<br/>LWRCL"]
    A <-->|Zenoh TCP 127.0.0.1| B
  end
  PC["開発 PC"] -. USB で配布・起動・停止 .-> S
  PC <-->|Wi-Fi 探索・Zenoh TCP| A
  PC <-->|Wi-Fi 探索・Zenoh TCP| B
```

`s1 project new NAME` と `--from` の新規アプリは LWRCL 標準の Zenoh を使います。後から起動したプロジェクトが稼働中の各プロジェクトに直接接続します。起動後に USB を外しても通信できます。Wi-Fi ではマルチキャストで探索し、TCP で通信します。純正センサー・指令系との接続はありません。例えば `/sdk/raw` を購読する場合、同じ型で配信するプロジェクトが必要です。SIM では `/sim/sdk/raw` をシミュレータが配信します。

初回はホストで `dev-env/scripts/setup-s1-lwrcl --api 19` を実行し、[GHCR の Android 版 LWRCL](../Environment/04-cross.md) を取得します。以降は取得済みの固定版を再利用します。次は作成済みの myapp と USB 登録済みの S1 を使う例です。配布・起動・停止の際には選択した 1 台を USB 接続します。

```bash
s1 project build myapp
s1 project deploy myapp
s1 project run myapp
s1 project stop myapp
```

機体では `/data/s1-launcher/work/projects/NAME/` に実行ファイル、ライブラリ、app.log を配置します。再起動後の自動起動はありません。復旧前に各プロジェクトを停止してください。restore 後もこのディレクトリは残ります。

### 標準の ROS 2 コマンドで確認する

ROS 2 Jazzy の `rmw_zenoh_cpp` からも、LWRCL が ROS 2 互換の型で配信するトピックを検出・購読できます。バックエンドの選択だけでは、マルチキャスト探索が無効な設定や、異なるドメインのノードには接続できません。

開発コンテナの新しい Bash で次を実行します。最初の 1 行は ROS 2 環境、Zenoh の peer モード、マルチキャスト探索、実機のドメインを設定します。設定はその端末だけで有効です。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
ros2 topic echo /diagnostics --once
```

Microduck では 1 行目を `source /sdk/tools/peer-ros2.bash duck` に変更します。S1 はドメイン 78、Microduck は 0 を使います。`--no-daemon` は別の通信設定で起動済みの ROS 2 デーモンを使わずに探索します。SIM には別の端末を使ってください。

Wi-Fi のマルチキャストが WSL や Docker の境界を越えない場合、S1 の起動時に表示された Wi-Fi 側のアドレスを `export ROBOT_ZENOH_PEER=192.168.1.23:17678` のように設定し、再度 source します。自動探索に戻すには `unset ROBOT_ZENOH_PEER` を実行して再度 source します。機体の選択操作は通信を分離しないため、同じネットワーク・ドメインの他機体も探索対象になります。

#### peer-ros2.bash が変更する設定

`source` は現在の Bash に設定を読み込みます。機体への書き込みやルーターの起動は行いません。設定はその端末と、そこから起動するプロセスに引き継がれます。通常の SIM 用設定に戻すには新しい端末を開きます。

S1 を ROS 2 Jazzy で自動探索する場合、スクリプトを使わず次のコマンドを実行しても同じ接続設定になります。Microduck ではドメイン番号を 0 に変更します。

```bash
source /opt/ros/jazzy/setup.bash
export ROS_DOMAIN_ID=78
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export ZENOH_ROUTER_CHECK_ATTEMPTS=-1
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=true;scouting/multicast/interface="auto";listen/endpoints=["tcp/0.0.0.0:0"];connect/endpoints=[]'
```

| 設定 | 動作 |
|---|---|
| ROS 2 の setup.bash | ROS 2 のコマンドとライブラリを読み込みます。スクリプトは ROS_DISTRO が設定済みならそのディストリビューションを使い、未設定なら jazzy を使います。 |
| ROS_DOMAIN_ID | S1 は 78、Microduck は 0。機体のノードと同じ ROS 2 ドメインを使います。 |
| RMW_IMPLEMENTATION | ROS 2 の通信に rmw_zenoh_cpp を選びます。 |
| ZENOH_ROUTER_CHECK_ATTEMPTS | −1 にして ROS 2 起動時のルーター確認を省きます。 |
| unset | 別の端末設定から引き継いだ固定ルーターやセッション設定ファイルの指定を解除します。 |
| mode と scouting | peer として参加し、自動選択したネットワークインターフェースでマルチキャスト探索を有効にします。 |
| listen/endpoints | PC 側の全 IPv4 インターフェースで TCP 接続を受け付けます。末尾の 0 は OS が空きポートを選ぶ指定です。信頼できるネットワークで使ってください。 |
| connect/endpoints | 自動探索時は接続先を固定しません。 |

**接続先を直接指定する場合**　スクリプトは `ROBOT_ZENOH_PEER` にホスト名または IPv4 アドレスとポートが設定されていると、自動探索用の設定を次の内容に置き換えます。マルチキャスト探索と PC 側の待ち受けを無効にし、PC から指定先へ TCP で接続します。次のアドレスは例です。

```bash
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=false;listen/endpoints=[];connect/endpoints=["tcp/192.168.1.23:17678"]'
```

**設定を確認するには**　次のコマンドで現在の値を表示できます。

```bash
printenv ROS_DOMAIN_ID RMW_IMPLEMENTATION ZENOH_ROUTER_CHECK_ATTEMPTS ZENOH_CONFIG_OVERRIDE
```

## 03　起動と停止

配布時に選択中の機体と USB 接続した機体の登録鍵を照合し、実行ファイルと共有ライブラリをプロジェクト別に配置します。起動時に一般権限へ切り替え、起動済みのプロジェクトとの接続先を設定します。停止時はプロセス ID、開始時刻、実行ファイルを照合します。

## 04　機体管理と障害の切り分け

機体のシリアル番号を一覧表示と選択に使います。登録済みの機体は USB に 1 台だけ接続し、`s1 list --usb` で更新します。取得できないときは従来の ID を維持します。USB デバイスの識別子や SSID からの推測は行いません。認証には機体ごとのペアリング鍵を使い、選択状態と配布記録は鍵に基づく内部 ID で保持します。

```bash
s1 list
# 2 台以上の場合。値は一覧から転記
s1 select SERIAL
s1 id
s1 wifi-status
s1 info
```

| dev-env/artifacts/s1-pair 内 | 用途 |
|---|---|
| devices.txt | 登録 ID とセットアップ時の IP。一覧は自動生成 |
| 機体ID/address | 登録先。DHCP 変更時の一時指定は S1_IP |
| 機体ID/key | 秘密鍵。配布やログへの貼り付けは禁止 |
| 機体ID/original/dji_scratch.py.bak | SDK 導入前の検証済みファイル。変更済みの機体からも再生成可能 |
| 機体ID/setup-*/manifest.json（既知の SDK 変更済み機体では省略） | 導入前のファイル属性とハッシュ |

### 問題が起きたら

1. ID が一覧にないときは、登録したときと同じワークスペース、同じ PC で実行しているかを見直します。list はネットワークを探索しないので、機体の電源を入れただけでは行は増えません。
2. 接続できないときは、登録 IP と現在の IP、Wi-Fi の端末間通信、既存の接続の三つを調べます。鍵を別の機体のフォルダへコピーしないでください。
3. アプリが動かないときは機体の app.log と、PC のネットワーク・ドメイン設定を確認します。
4. 純正へ戻すときは、USB の対象を S1_ID では選ばないので、対象の S1 だけを USB でつなぎます。`restore-check --usb` で状態を確かめてから `restore --usb` を実行してください。microSD で一時的に止める方法は導入ガイド第 5 節に、復旧できる範囲は [初回導入ガイド](04-robomaster-s1.md) にあります。

## 05　ユーザーアプリの計算量

この L1860 では、CPU 0～4 で一般権限のアプリが動くことを確かめています。SDK でビルドしたアプリは、既定で CPU 2・3 を使います。NEON は各 CPU が持つベクトル演算機能なので、NEON で計算した時間も CPU の使用時間に含まれます。

| 設計項目 | まず試す構成 |
|---|---|
| 制御周期 | 50 Hz なら 1 周期 20 ms。推論を 5 ms 程度に収め、残りを入出力や遅延に確保 |
| モデル | 単一スレッド、バッチ 1、FP32 全結合と ReLU なら約 100 万 MAC 以下から開始 |
| メモリ | まず重み 4 MiB 程度。入力、作業領域、ライブラリも含めて RSS を測る |
| 通信 | 取得した観測の時刻を記録。受信待ち、前処理、推論、出力の時間を別々に集計 |
| 検証 | 期限超過の件数と最大遅延、センサーの欠落、継続時のメモリ増加を確認 |

### 重みと演算の見積もり

全結合層の入力幅を I、出力幅を O とすると、1 サンプルの積和回数は I × O、FP32 の重みは I × O × 4 バイトです。バイアスの分は別に加えます。たとえば 512 × 512 を 4 層使うと、1,048,576 MAC、重みは 4 MiB になります。

畳み込み、画像の変換やリサイズ、モデル実行ライブラリでは、キャッシュや作業領域の使い方が変わるので、積和回数が同じでも所要時間は変わります。上の目安は、カメラとマイクを使わない短時間の試験から決めた出発点です。実際に使うモデルと配信条件で測り直してください。

### メモリ使用量の見方

この機体では MemAvailable が得られません。MemFree はいま使われていないページの量であって、その分を追加で確保できると保証する値ではありません。そこで、重みを読み込む前、読み込んだ直後、連続実行中のそれぞれで、RSS と機体全体の MemFree を合わせて記録します。フレームや履歴を上限なくキューへ積まないようにしてください。

## 06　PC 上の MuJoCo と SIL

```mermaid
flowchart TB
 A["ROS 2 アプリ / 記録シナリオ"] -->|速度・カメラ・LED| D["S1 Driver"]
 P["学習済み C++ アプリ"] -->|速度候補| S["SIL の目標到達試験"]
 S --> D
 D --> M["MuJoCo 500 Hz"]
 M --> I["加速度・角速度・関節角・接触"]
 M --> C["カメラ 640×360 / 10 fps"]
 C --> H["PyAV / libx264"]
 H --> F["ffmpeg_image_transport"]
 I --> T["実機と共通のセンサー変換"]
 T --> R["ROS 2 Jazzy / rmw_zenoh"]
 D -->|表示灯| R
 H -->|H.264| R
 F -->|BGR8| R
 R --> L["Lichtblick / MCAP"]
 R -->|オドメトリ| P
```

## 07　物理モデルと実機の差

物理モデルは `sdk/robot/s1/ros2/s1_ros2/models/s1.xml` にあります。自由度は、平面上の X・Y・方位、四輪、カメラの左右・上下を合わせた 9 です。駆動力と反力トルクは、各輪の周速と、車体速度をローラー方向に投影した速度との差から、上限付きで求めます。表示用の形状と座標系は、S1 の URDF から取っています。

| 経路 | 出力と確認箇所 |
|---|---|
| MuJoCo の accelerometer と gyro | `/imu`。SDK の生値表現を経て ROS の前・左・上の軸へ変換 |
| 四輪の角度と速度 | 1 回転 32768 カウントの ESC 表現。実機と同じ EncoderTracker を通して `/sdk/encoders` に出力 |
| カメラの姿勢 | `/joint_states` と `/tf`。同じ関節姿勢で MuJoCo が描画 |
| 映像 | `/camera/image_color/ffmpeg` と `/camera/image_h264`。復号後は `/camera/image_color` |
| 表示灯 | `/sdk/display` は要求、`/sim/markers` は各時刻の色と表示状態 |
| 診断 | `/sdk/watchdog` と `/diagnostics`。通常の SIM は走行指令が 180 ms 途切れると停止要求を発行 |

センサーの取付誤差やノイズ、通信障害、マイク音声はモデル化していません。ボタンは、押されていない状態の固定値を返します。物理パラメーターはシミュレーション用に決めた値で、実機との誤差は校正していません。


起動時の依存関係と終了時の復元は、次の [02　S1 のサービス構成と映像処理](02-s1-services.md) で説明します。

# 01　RoboMaster S1｜全体構成と通信境界

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

## 01　純正 OS と追加ソフトウェアの境界

青は開発 PC、緑は機体に追加する SDK、橙は純正サービスです。起動処理だけを純正 Scratch に追加し、Launcher とアプリは別プロセスで動かします。

![機体外の PC、機体内 SDK、純正サービス間の接続](figures/architecture.svg)

初回登録後は USB を外せます。機体外のスマホは Wi-Fi の UDP 10607 で純正 dji_sw_uav に直接接続します。Launcher が dji_camera と dji_vision を停止するため、スマホが接続中でも純正映像や認識が使えない場合があります。

## 02　PC と機体の通信経路

実機の計測値は次の順序で PC に届きます。機体の TLS 接続と PC 側の Zenoh 接続はゲートウェイで終端します。

```mermaid
sequenceDiagram
    participant D as 純正 HDVT
    participant L as 機体内 SDK
    participant G as PC ゲートウェイ
    participant B as PC ブリッジ
    participant R as ROS 2
    D->>L: DUSS / Unix データグラム
    L->>G: Wi-Fi / TLS / TCP 38652
    G->>B: Zenoh / PC 内 TCP 7447
    B->>R: rmw_zenoh / ROS 2 トピック
```

| 接続 | 役割 | 設定場所 |
|---|---|---|
| 機体 TCP 38652 | ペアリング済みの TLS 接続 | PC 側の address と key |
| PC 127.0.0.1:7447 | SDK 内部の Zenoh とブリッジ | ゲートウェイ |
| PC 7458 | launch と app-run の ROS 2 通信 | S1_ROS_PORT、ドメイン 78 |
| PC 7448 | 通常の SIM で使うルーターの既定ポート | zenoh.bash |
| 機体内の一時接続 | アプリの ROS 2 トピックを中継 | Launcher が ZENOH_CONNECT を設定 |

policy は実行ごとに PC の空きポートを使い、ドメインは環境指定がなければ 93 です。観測には同じセッションで起動する --live を使います。

## 03　起動から終了までの責務

| 段階 | 実行場所と処理 | 確認方法 |
|---|---|---|
| 導入 | PC が USB でバックアップ、機体の鍵と Launcher を照合 | Paired S1 行、一覧、TLS 応答 |
| 起動 | 機体の Scratch 起動処理から SDK が起動。HDVT を維持 | [サービス構成](02-s1-services.md) |
| 待機 | Launcher が接続待ち。アプリは実行要求まで待機 | wifi-status |
| 配布 | PC が ARMv7 ELF を送信し、機体と SHA-256 を照合 | DEPLOYED とハッシュ |
| 実行 | 計測とブリッジの準備後に一般権限でアプリを起動 | SDK READY、USER START |
| 終了 | アプリのログと終了コードを返す | USER EXIT、記録ファイル |

特権が必要な処理は機体の s1_hw が UID 0 で担当します。Launcher とユーザーアプリは UID 29051 です。アプリの標準入力は /dev/null、標準出力と標準エラーはログ用です。ユーザーデータは ROS 2 トピックを使います。

### 修正箇所を特定する

リポジトリの sdk ディレクトリを起点にします。

| パス | 変更するときに確認すること |
|---|---|
| s1、robot/s1/wifi/units.py | 機体選択、一覧、旧登録の移行 |
| robot/s1/wifi/provision.py | USB 導入、照合、バックアップ、純正復旧 |
| robot/s1/wifi/client.py | TLS、アプリ枠、配布、実行結果 |
| tools/s1-zenoh-gateway | 機体と PC 内部のデータ変換 |
| robot/s1/ros2/s1_ros2/s1_ros2 | bridge、telemetry、commands、media、diagnostics |
| sim/learning/s1 | train、sil、observe、workflow と onboard |
| observation | Live と MCAP のレイアウト |

## 04　機体管理と障害の切り分け

初回に機体ごとにランダムな 32 バイトのペアリング鍵を生成します。公開用の ID は用途を示す固定文字列と鍵の SHA-256 から先頭 12 桁を取り、s1- を付けたものです。認証には元の鍵を使います。USB シリアルが同じ機体や、登録時の IP が重複する機体でも別の鍵なら個別に選べます。

```bash
./sdk/s1 list
# 2 台以上の場合。値は一覧から転記
export S1_ID=s1-xxxxxxxxxxxx
./sdk/s1 id
./sdk/s1 wifi-status
unset S1_ID
```

| dev-env/artifacts/s1-pair 内 | 用途 |
|---|---|
| devices.txt | 登録 ID とセットアップ時の IP。一覧は自動生成 |
| 機体ID/address | 登録先。DHCP 変更時の一時指定は S1_IP |
| 機体ID/key | 秘密鍵。配布やログへの貼り付けは禁止 |
| 機体ID/deployed.sha256 | 配布済みアプリ枠と照合する値 |
| 機体ID/setup-*/manifest.json | 導入前のファイル属性とハッシュ |

### 問題が起きたら

1. **ID がない**　同じワークスペースと PC か確認します。list はネットワーク探索をしないので、電源を入れるだけでは行は増えません。
2. **接続できない**　登録 IP と現在の IP、Wi-Fi の端末間通信、既存の接続を確認します。鍵を別の機体のフォルダーへコピーしないでください。
3. **アプリが動かない**　wifi-status、配布ハッシュ、SDK READY、USER EXIT の順に確認します。別アプリを配布した場合は対象の実験を再配布します。
4. **純正へ戻す**　対象の S1 だけを USB 接続し、`restore-check --usb` で確認してから `restore --usb` を実行します。microSD での一時停止は導入ガイド第 5 節を参照してください。USB の対象は S1_ID では選択しません。復旧の範囲は [初回導入ガイド](04-robomaster-s1.md) を参照してください。

## 05　ユーザーアプリの計算量を決める

この L1860 は CPU 0～4 で一般権限アプリの実行を確認しています。新規 SDK ビルドの既定は CPU 2・3 です。NEON は各 CPU のベクトル演算機能です。NEON の実行時間は CPU の使用時間に含まれます。

| 設計項目 | まず試す構成 |
|---|---|
| 制御周期 | 50 Hz なら 1 周期 20 ms。推論を 5 ms 程度に収め、残りを入出力や遅延に確保 |
| モデル | 単一スレッド、バッチ 1、FP32 全結合と ReLU なら約 100 万 MAC 以下から開始 |
| メモリ | まず重み 4 MiB 程度。入力、作業領域、ライブラリも含めて RSS を測る |
| 通信 | 取得した観測の時刻を記録。受信待ち、前処理、推論、出力の時間を別々に集計 |
| 検証 | 期限超過の件数と最大遅延、センサーの欠落、継続時のメモリ増加を確認 |

### 重みと演算の見積もり

全結合層の入力幅を I、出力幅を O とすると、1 サンプルの積和回数は I × O、FP32 の重みは I × O × 4 バイトです。バイアスは別に加算します。512 × 512 を 4 層使うと 1,048,576 MAC、重みは 4 MiB です。

畳み込み、画像の変換やリサイズ、モデル実行ライブラリではキャッシュや作業領域の使い方が変わります。同じ積和回数でも所要時間は変わります。上記はカメラとマイクを使わない短時間試験に基づく開始点です。実際のモデルと使用する配信条件で再測定してください。

### メモリの読み方

この機体では MemAvailable が提供されません。MemFree は現在使われていないページの量で、追加確保を保証する値ではありません。重みを読み込む前、読み込んだ直後、連続実行中の RSS と機体全体の MemFree を合わせて記録します。フレームや履歴を無制限にキューへ追加しないようにしてください。

## 06　セットアップで有効になる CPU 配置

setup が用意する Launcher は、一般権限アプリの起動先を CPU 2・3、読み取り補助プロセス s1_hw の実行先を CPU 4 に設定します。通常の配布と起動に CPU 指定は不要です。純正サービス、カメラとマイクの配置は変更しません。

wifi-status の CPU app=2,3 s1_hw=4 (automatic) は、一般権限での起動時テストと s1_hw の実測マスクが両方一致したことを示します。アプリ自身が配置を変更した場合の現在値はアプリのログで確認します。

app-build、app-deploy、launch、policy deploy が作る ARMv7 実行ファイルに、CPU を選ぶ初期化処理を組み込みます。実行権限は一般ユーザーのままです。既存バイナリにも更新後の Launcher が CPU 2・3 を割り当てます。スレッド単位の自動分散には SDK での再ビルドと再配布が必要です。app-run は配布済みファイルを実行するだけです。

```bash
# 通常の推論と ROS 2 通信
./sdk/s1 launch ./my_s1_app my_app --seconds 60

# 以下は個別に調整する場合のみ。CPU 4 は s1_hw と共有
./sdk/s1 launch ./my_s1_app my_app --seconds 60 -- -DS1_APP_CPUS=2,3,4

# スレッド配置をアプリ自身で管理する場合
./sdk/s1 app-deploy ./my_s1_app my_app -- -DS1_APP_DISTRIBUTE=OFF
```

| 指定 | 向いている処理 |
|---|---|
| 2,3（既定） | 同じ処理量の並列演算、単一スレッド推論と通信の分離 |
| 2,3,4 | 追加の軽い処理。CPU 4 は CPU 2・3 より処理量が小さいため均等分割に注意 |
| 0,1,2,3,4 | 全 CPU の比較試験。純正サービスと CPU を共有するので通信遅延を確認 |
| inherit | ビルド時の配置処理を省略。起動元の設定を使用 |

通常のビルドでは main の前に通常スケジューリングを要求します。ログの policy=0 は SCHED_OTHER、actual=0xc は CPU 2・3、0x1c は CPU 2・3・4 です。実際のマスクが要求と違う場合は実行環境と起動ログを確認してください。

### 並列化の範囲

この S1 では許可 CPU の指定だけで複数のスレッドが同じコアに集中することがあります。既定では実行ファイルにリンクされた pthread_create の呼び出しに対し、生成順に選択した CPU を割り当てます。CPU 2・3 の場合、最初のワーカーは 3、次は 2 です。通信ライブラリのスレッドも対象になり得ます。

すでに個別配置された親スレッド、共有ライブラリ内で完結するスレッド生成、独自の実行系は自動分散の対象外です。単一スレッドの演算は分割されません。並列ライブラリ側で配置する場合は S1_APP_DISTRIBUTE=OFF を指定してください。ビルドごとに指定を省略すると既定に戻ります。

## 07　PC 上の MuJoCo と SIL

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

## 08　物理モデルと実機の差

物理モデルは `sdk/robot/s1/ros2/s1_ros2/models/s1.xml` にあります。平面上の X・Y・方位、四輪、カメラの左右・上下の 9 自由度です。各輪の周速と車体速度をローラー方向に投影した速度との差から、上限付きの駆動力と反力トルクを求めます。表示用の形状と座標系は従来の S1 URDF から取得します。

| 経路 | 出力と確認箇所 |
|---|---|
| MuJoCo の accelerometer と gyro | `/imu`。SDK の生値表現を経て ROS の前・左・上の軸へ変換 |
| 四輪の角度と速度 | 1 回転 32768 カウントの ESC 表現。実機と同じ EncoderTracker を通して `/sdk/encoders` に出力 |
| カメラの姿勢 | `/joint_states` と `/tf`。同じ関節姿勢で MuJoCo が描画 |
| 映像 | `/camera/image_color/ffmpeg` と `/camera/image_h264`。復号後は `/camera/image_color` |
| 表示灯 | `/sdk/display` は要求、`/sim/markers` は各時刻の色と表示状態 |
| 診断 | `/sdk/watchdog` と `/diagnostics`。通常の SIM は走行指令が 180 ms 途切れると停止要求を発行 |

センサーの取付誤差やノイズ、通信障害、マイク音声はモデル化していません。ボタンは未押下の固定値です。物理パラメーターはシミュレーション用の設定で、実機との誤差は未校正です。


次は [02　サービス構成と映像処理](02-s1-services.md) で起動時の依存関係と終了時の復元を確認します。

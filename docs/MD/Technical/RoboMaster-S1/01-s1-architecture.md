# 01　RoboMaster S1 のシステム構成と通信

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 01　全体像と各部の役割

この文書では、S1 の SDK を構成するプログラムがどこで動き、どの経路で通信し、どの安全機構で走行を止めるかを説明します。対象は S1 のアプリを作る開発者と SDK の保守担当者です。操作手順は [User の S1 ガイド](../../User/RoboMaster-S1/00-start.md) にあります。

ボール追従では、S1 内で GPU が縮小したカラー画像を `s1_camera` が共有メモリでアプリに渡し、ARM 上のアプリが CNN 推論と制御判断を行います。PC は学習、Wi-Fi 配布、実行管理とログ取得を担当します。[画像トピックと性能計測](06-s1-topics.md) に各区間の仕様があります。

対象の機体は L1860（Android 4.4.4、API 19、ARMv7）です。アプリは S1 の Android 上で一般ユーザー（UID 29051）として動きます。PC でクロスコンパイルした C++17 の実行ファイル（[クロスビルド環境](../Environment/04-cross.md)）を Wi-Fi で配布し、SIM では同じソースを x86_64 用にビルドします。

| 構成要素 | 場所 | 役割 |
|---|---|---|
| 純正サービス | S1 | 車体の駆動と、姿勢・車輪・電池の計測。`dji_hdvt_uav` が SDK に計測値を供給 |
| Launcher（`s1_wifi`） | S1 | 起動処理、純正の画像認識とカメラの停止・復元、Wi-Fi の TLS 接続、走行許可と停止の管理 |
| アプリ管理（`units.py`） | S1 | 配布データの展開、アプリの起動・停止・自動起動 |
| 配信ノード 4 つ | S1 | `s1_hw`、`s1_camera`、`s1_mic`、`s1_telemetry`。計測・映像・音声の配信と指令の受信 |
| ユーザーアプリ | S1 | `io.yaml` から生成した C++ の ROS 2 ノード。常駐登録または一時実行 |
| 機体内中継（`onboard_relay`） | S1 | `io.yaml` に `relay` を書いた Native アプリだけに付属。指定した信号だけを Zenoh と LWRCL Native の間で中継 |
| `s1` コマンドと開発コンテナ | PC | ビルド、配布、観測、記録、SIM、学習 |

用語: LWRCL は rclcpp 互換の API を持つ軽量な ROS 2 実装で、機体のノードとアプリはこれで書かれています。Zenoh はピア同士が TCP で直接つながる通信方式で、PC 側の ROS 2 は rmw_zenoh で参加します。

| 知りたいこと | 参照先 |
|---|---|
| 起動順序、権限、カメラと映像の処理 | [02　サービス構成と映像処理](02-s1-services.md) |
| コマンドの一覧 | [03　s1 コマンド](03-s1-development.md) |
| 機体の登録、純正状態への復旧 | [04　機体の登録と復旧](04-robomaster-s1.md) |
| 観測と記録 | [05　Lichtblick での観測](05-s1-lichtblick.md) |
| トピックの名前・型・指令の上限 | [06　ROS 2 トピック](06-s1-topics.md) |
| アプリの API | [07　ネイティブ SDK の API](07-s1-api.md) |
| 配布データの形式、展開先、起動条件 | [12　Wi-Fi 配布と機体内実行](12-s1-deployment.md) |

## 02　PC と機体の通信経路

```mermaid
flowchart TB
  subgraph S["S1 本体 Android API 19"]
    subgraph F["DJI 純正"]
      D["車体サービス dji_hdvt_uav"]
      X["Scratch 起動処理"]
    end
    subgraph K["この SDK"]
      L["Launcher s1_wifi"]
      B["カメラのブローカーとワーカー"]
      U["units.py"]
      T["s1_telemetry"]
      H["s1_hw"]
      I["s1_camera"]
      M["s1_mic"]
      A["Zenoh アプリ"]
      subgraph NG["Native アプリ（IPC ディレクトリごと）"]
        N["Native アプリ"]
        Y["中継 onboard_relay"]
      end
    end
    X -->|導入時に追加した呼び出し| L
    L -->|起動・管理要求| U
    L -->|起動時に fork| B
    B -->|"フレーム（ashmem と同期ソケット）"| I
    U -->|起動| T & H & I & M
    U -->|配布・起動| A & N
    N -->|子プロセスとして起動| Y
    L -->|走行許可| T
    D <--> T
    T & H & I & M <-->|"Zenoh（共有メモリ）"| A & Y
    Y <-->|"LWRCL Native"| N
    I -->|"camera/image_yuy2（IPC グループへ直接）"| N
  end
  subgraph P["開発 PC"]
    C["s1 コマンド"]
    R["ROS 2・記録・Lichtblick"]
  end
  C -. USB で導入と復元 .-> K
  C <-->|"TLS 38652 管理 / 38653 停止"| L
  T & H & I & M <-->|"Zenoh TCP（Wi-Fi）"| R
  A & Y <-->|アプリ別ポート| R
```

- USB を使うのは、SDK を導入・更新する `s1 setup` と、純正の起動状態に戻す `s1 restore` だけです。登録後は、アプリの配布・起動・停止・観測を Wi-Fi で行います。
- アプリの管理は Launcher の TLS 接続を通り、機体ごとの鍵で認証します。計測・映像・指令などのトピックは、PC が機体の各ノードへ Zenoh で直接接続して受け渡します。PC に制御用の中継プロセスはありません。
- Zenoh のピアになるのは、配信ノード、Zenoh アプリ、Native アプリの中継です。Native アプリ自身は Zenoh に参加せず、LWRCL Native（機体内のプロセス間通信）だけを使います。中継を持たない Native アプリ（第 5 節の `runtime.ipc_group` で、グループ内だけで通信するもの）は、PC からは見えません。
- カメラの画素は、Launcher が起動時に作るカメラのブローカー（取得セッションを管理するプロセス）とワーカー（純正 HAL から画像を読み、GPU で縮小するプロセス）から、共有メモリで `s1_camera` に渡ります。`s1_camera` はカラー画像 `camera/image_yuy2` を Zenoh で配信するとともに、IPC グループの Native アプリへ中継なしで直接渡します。処理の流れは [02 のカメラの処理経路](02-s1-services.md) にあります。
- 常駐登録したアプリは PC を切断した後も動き続けます。一時実行のアプリは TLS 接続が切れると停止し、機体から撤去されます。
- `sdk/raw` やカメラなどの機体トピックは、SIM でも同じソースの配信ノードが配信します。SIM では機体のバスとカメラ HAL の代わりをシミュレーターが務めます（第 8 節）。

## 03　ポートと通信方式

| TCP ポート | 待ち受け | 用途 |
|---|---|---|
| 38652 | Launcher（`wlan0` のアドレス） | TLS。アプリ管理（`APP1`）、走行許可の更新（`BENCH_KEEP`）、機体情報、校正、スピーカー、再起動 |
| 38653 | Launcher（`wlan0` のアドレス） | TLS。ソフトウェア停止（`s1 estop`）専用。管理接続の処理を待たない |
| 17674 | `s1_hw` | Zenoh。機体情報・負荷 |
| 17675 | `s1_camera` | Zenoh。映像 |
| 17676 | `s1_mic` | Zenoh。音声 |
| 17677 | `s1_telemetry` | Zenoh。車輪・姿勢・電池・指令 |
| 17678 以降 | ユーザーアプリ | Zenoh。空いている番号をアプリごとに割り当て |

- TLS は 1.2、暗号スイートは `TLS-PSK-WITH-AES-128-GCM-SHA256`、鍵は登録時に作る機体ごとの 32 バイトの事前共有鍵です。証明書は使いません。
- 配信ノードは全インターフェースで待ち受け、マルチキャスト探索を使いません。アプリは機体内のループバックと、Wi-Fi の IPv4 アドレスが取れればそのアドレスで待ち受け、4 つの配信ノードと起動済みのアプリへループバックで接続します。
- 機体内の Zenoh は共有メモリ（`/tmp/s1-zenoh`）でペイロードを渡します。領域は `s1_camera` が 6 MiB、ほかの配信ノードが 256 KiB、各アプリが 1 MiB で、機体の 32 MiB の tmpfs を共有します。接続直後や領域不足のときは TCP 転送に戻る場合があります。
- PC は `peer-ros2.bash` などで、登録済みの全機体の 17674～17677 と、管理応答で受け取ったアプリのポート（`app-ports.json`）へ接続します。
- **Zenoh のトピック通信は暗号化も認証もされていません。** 信頼できるネットワークで使ってください。IMU とオドメトリだけは、署名付きのトピックを Native アプリで検証できます（[Robot SDK の認証付きテレメトリ](../Robot-SDK.md)）。

## 04　ROS 2 の名前空間と PC からの参加

- S1、Microduck、SIM はいずれも ROS 2 の既定ドメイン（0）を使います。`ROS_DOMAIN_ID` は設定しません。
- 実機の名前空間は `/s1_機体ID`、S1 の SIM は `/sim` です。機体 ID は登録時に決まり、ハイフンはアンダースコアに変わります。アプリには環境変数 `S1_NAMESPACE` で渡されます。
- 同じドメインでも、Zenoh の接続先が異なるノード同士は互いを見つけられません。PC の端末は、機体の接続先を設定してから ROS 2 を使います。

| PC での参加方法 | 内容 |
|---|---|
| `s1 topic`、`s1 node` | 確認用コマンド。実機は `topic` の `list`、`info`、`echo` と `node` の `list`、`info`。`--sim` を付けると SIM（`/sim`）が対象で、`topic hz` も使える |
| `s1 live`、`s1 record`、`s1 lichtblick real` | 観測と記録（[05](05-s1-lichtblick.md)） |
| `source /sdk/tools/peer-ros2.bash s1` | 標準の `ros2` コマンドを使う端末の設定。`RMW_IMPLEMENTATION=rmw_zenoh_cpp` を選び、`ROS_DOMAIN_ID` を消し、登録済みの機体とアプリのポートを接続先にする |
| `ROBOT_ZENOH_PEER=HOST:PORT` | Docker や WSL の NAT でマルチキャストが通らないときの接続先の明示 |

標準の ROS 2 CLI で機体を確認する例です。新しい Bash 端末で実行します。Microduck では引数を `duck` に替えます。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 topic list --no-daemon -t
```

コンテナを古い設定で起動していて `ROS_DOMAIN_ID` が残っている場合は、現在の Compose 設定でコンテナを作り直してください。

## 05　アプリの通信方式（Zenoh と Native）

機体用のアプリは、ビルド時に通信方式を選びます。既定は `zenoh` で、`--backend` または `s1 config set lwrcl.backend native` で変えられます。

| 項目 | `zenoh`（既定） | `native` |
|---|---|---|
| アプリの通信 | アプリ自身が Zenoh のピア。配信ノードと PC に直接つながる | アプリは LWRCL Native（機体内のプロセス間通信）だけを使う。同梱の中継 `lib/onboard_relay` が Zenoh との間をつなぐ |
| `io.yaml` | `relay` は不要 | `relay` に中継する信号名を書く。`runtime.ipc_group` のアプリでグループ内だけで通信する場合は不要で、中継も同梱しない |
| Zenoh から受け取れる入力 | すべてのトピック | 中継を通る `pose`（`odom`）、`imu`、`joints`（`joint_states`）、カメラ画像（`camera_yuy2`、`camera_gray`、`camera_patches`、`camera_small`）、`ball` だけ。形式と時刻（200 ms 以内、逆行・重複なし）を検査 |
| カラー画像 `camera_yuy2` | `s1_camera` が Zenoh の共有メモリで直接配信 | IPC グループのアプリには `s1_camera` が直接渡す（`relay` に書くと拒否）。グループ外のアプリは `relay.zenoh_to_native` に書く |
| 輝度画像 `camera_gray`・`camera_patches`・`camera_small` | 使えない（ビルドで拒否） | `relay.zenoh_to_native` に書いて中継から受け取る |
| ノード間の検出結果 `ball` | Zenoh で直接 | IPC グループ内で直接。グループ外とは中継を通す |
| 時刻付き指令 `follow_rates` | `s1_telemetry` が直接購読する。常駐登録で起動したアプリの指令は無視する（下の第 6 節） | 中継が `cmd_vel` と `cmd_gimbal` に変換する。`follow_rates` を中継するアプリは、一時実行（`S1_ONESHOT=1`）でないと中継が起動を拒否し、アプリも起動しない |
| 署名検証 `relay_auth` | 使えない（ビルドで拒否） | 使える |
| SIM | `--sim` で使える | 機体内専用。SIM への配布はできない |

アプリのソースと `io.yaml` は、どちらの方式でも同じです。`camera_yuy2` は両方式とも `fixedsized_msgs::msg::FixedImage360pYuy2` 型、トピック `camera/image_yuy2` で届きます。PC や中継に向けた `camera/gal_yuy2`（`sensor_msgs/msg/Image`）も引き続き配信します。**今の Native と Zenoh の画像・指令の経路は、実機で動かしていません。** `s1_camera` が Zenoh で `camera/image_yuy2` を配信する処理、`s1_telemetry` による `follow_rates` の直接購読、Native の IPC グループ（[ipc_group.cpp](../../../../sdk/robot/relay/ipc_group.cpp)）、`follow_rates` の変換（[follow_rates.hpp](../../../../sdk/robot/s1/follow_rates.hpp)）、中継のクレームロック（下の「中継 onboard_relay の起動と排他」）、`s1_camera` から IPC グループへの直接配信（`NativeCamera`）は、ソースを機種共通にまとめ直した後、実機で実行していません。反映には `s1 setup` と機体の再起動が必要です。IPC グループへの直接配信を実機で測った記録（[15](15-ball-pair.md)）は、まとめ直す前のソースでのものです。`follow_rates` の検査は第 6 節と [06 の第 6 節](06-s1-topics.md) にあります。

Native アプリの実行ファイルは起動時に `lib/onboard_relay` を子プロセスとして起動し、`io.yaml` から計算した契約値が一致することを確かめてから本体を動かします。中継が起動できなければ本体は起動せず、中継が途中で終了すれば本体も止まります。プロセス間通信の場所は、アプリのディレクトリ内の `$HOME/ipc-0` です（起動監視が `LWRCL_IPC_DIR` に `$HOME/ipc` を設定し、LWRCL が末尾にドメイン番号 `-0` を付けます）。中継は 5 秒ごとに、信号ごとの転送数、破棄数、最大遅延をアプリのログへ書きます。

```bash
s1 project deploy myapp --backend native
s1 project start myapp
```

### ノードを持つプロジェクト（`s1 project node`）

1 つのプロジェクトに複数のノード（プログラム）を持たせられます。`s1 project new PROJECT` でプロジェクトを作ってから、`s1 project node add PROJECT NODE` でノードを追加します。`node add` は `workspace/s1/app/PROJECT/NODE/` に、ふつうのアプリと同じ中身のフォルダを作ります。各ノードは自分の `main.cpp` を持つ別々のプログラムとしてビルドされ、機体には `PROJECT-NODE` の名前で 1 本ずつ登録されます。機体側の Launcher から見ると、ふつうのアプリが並んでいるだけです。

| 操作 | 動作 |
|---|---|
| `s1 project node add PROJECT NODE` | `s1 project new PROJECT` で作ったプロジェクトにノードを追加する。`io.yaml` に `runtime: ipc_group: PROJECT` が入る。`io.yaml` を編集済みの 1 本のアプリには追加できない |
| `s1 project node add PROJECT NODE --from 学習名` | `s1 train 学習名` の結果を組み込んだノードを追加する。`io.yaml` は学習用プロジェクトのもので、`model.c` と `model.hpp` を生成する。別々に学習したモデルを 1 つのプロジェクトで動かすときに使う |
| `s1 project node list PROJECT` | ノードと登録名の一覧 |
| `s1 project generate PROJECT` | 全ノードを生成する |
| `s1 project build`、`deploy PROJECT` | 全ノードを順にビルドし、`PROJECT-NODE` として登録する |
| `s1 project start`、`status`、`logs`、`check`、`enable PROJECT` | 全ノード。追加した順 |
| `s1 project stop`、`remove`、`disable PROJECT` | 全ノード。追加した逆の順 |

次の図は、ノード `vision` と `plan` を持つプロジェクト `P` を `--backend native` で配布したときの機体内の様子です。`plan` だけが `relay` を書いた場合の例です。

```mermaid
flowchart TD
  subgraph PC["PC の workspace/s1/app/P/"]
    V["vision/（io.yaml、main.cpp ほか）"]
    PL["plan/（io.yaml、main.cpp ほか）"]
  end
  subgraph S1["S1 の work/projects/"]
    RV["P-vision（登録名）"]
    RP["P-plan（登録名）"]
  end
  V -->|"s1 project deploy P"| RV
  PL -->|"s1 project deploy P"| RP
  subgraph G["IPC グループ /tmp/s1-native-P-0"]
    AV["P-vision のプロセス（中継なし）"]
    AP["P-plan のプロセス"]
    RL["P-plan の中継 onboard_relay"]
  end
  RV -->|起動| AV
  RP -->|起動| AP
  AP -->|子プロセス| RL
  CAM["s1_camera"] -->|"camera/image_yuy2"| AV
  AV -->|"local/ball（直接）"| AP
  RL <-->|"Zenoh（joint_states など）"| T["s1_telemetry など"]
  RL <-->|"LWRCL Native"| AP
```

ノード名は英小文字で始まる 16 文字以内（英小文字、数字、`_`）、ノードを持つプロジェクトの名前は 32 文字以内です。機体の登録名 `P-NODE` は 49 文字以内です。アプリに渡す ROS ノード名 `S1_PROJECT_NODE` は、登録名の `-` を `_` に置き換えた `P_NODE` です（[12 の第 5 節](12-s1-deployment.md)）。例は [sdk/examples/s1-ball-follow](../../../../sdk/examples/s1-ball-follow/) です。

ノードを持つプロジェクトは SIM でも動かせます。SIM では通信方式が常に Zenoh なので、IPC グループと中継は使わず、ノード同士も Zenoh でつながります（`--sim` と `--backend native` を同時に指定すると拒否します）。

| 操作 | SIM での動作 |
|---|---|
| `s1 sim P` | 一時実行（[s1_session.py](../../../../sdk/tools/s1_session.py) の `node_session`）。各ノードを `dev-env/artifacts/s1-sim/P-NODE/host` に別々にビルドし、SIM を 1 つ起動します。SIM が `/sim/connected` に true を出してから、ノードを追加した順に ROS ノード名 `P_NODE` で起動します。最後のノードにだけ `S1_ONESHOT=1`（時間を区切った実行）を渡します。最後のノードが終わるか、`--seconds`（既定 10 秒）が過ぎるか、どれかのノードがエラーで終わると、逆の順に止めます。記録（MCAP）は 1 つで、ノードごとのログ `P-NODE.log` は `workspace/s1/results/sessions/P/sim-日時/` に残り、終了時に画面にも表示します |
| `s1 project build`、`deploy P --sim` | 全ノードを順に PC 用にビルドし、`deploy` は `P-NODE` の名前で SIM の常駐サービスに登録します（[s1-project](../../../../sdk/tools/s1-project) の `execute_nodes`） |
| `s1 project start`、`status`、`logs`、`enable P --sim` | 全ノード。追加した順 |
| `s1 project stop`、`remove`、`disable P --sim` | 全ノード。追加した逆の順 |

1 本のアプリも、SIM 用のビルドは `dev-env/artifacts/s1-sim/APP/host` に置かれます。アプリの起動は、どの経路でも SIM の準備ができた後です（[s1_once.py](../../../../sdk/tools/s1_once.py) の `wait_sim`）。先に起動すると SIM の最初のデータを受け取れないためです。

### Native アプリ同士の直接通信（`runtime.ipc_group`）

既定では Native アプリごとにプロセス間通信の場所が分かれており、アプリ同士は互いの中継と Zenoh を経由します。同じ機体の Native アプリを直接つなぐには、各アプリの `io.yaml` に同じグループ名を書きます。

```yaml
runtime:
  ipc_group: ball-pair
```

- 同じグループのアプリは `/tmp/s1-native-グループ名-0` を共有し（`ipc_group.cpp` が `/tmp/s1-native-グループ名` を指定し、LWRCL が末尾にドメイン番号 `-0` を付けます）、`relay` に書いていないトピックを LWRCL Native で直接送受信します。アプリのソースは `create_publisher` と `create_subscription` のままです。
- 中継は従来どおり `relay` を書いたアプリごとに 1 個で、アプリの子プロセスです。共有の中継はありません。グループでは複数の中継が同じディレクトリを使えますが、1 つのトピックを扱える中継は 1 つだけです。
- 同じトピックを 2 個の中継が扱うと、二重配信や無限ループになります。このため、グループ内で `relay` に書けるのは 1 トピックにつき 1 アプリだけです。2 個目の中継は起動に失敗し、`app.log` に `IPC group ...: another app already relays ...` を出します。
- 経路は LWRCL が選びます。4096 バイト以下のメッセージは UDS、それより大きいメッセージは共有メモリです。受信側は `rclcpp::MessageInfo` の `delivery_path` で確認できます。
- 中継を通らないトピックには、中継の検査（型、時刻、サイズ）がかかりません。受信側のアプリで検査してください。
- カメラのカラー画像（`camera_yuy2`、`/camera/image_yuy2`）は、`s1_camera` が各グループの共有メモリに直接書きます。グループのアプリでは `relay.zenoh_to_native` に `camera_yuy2` を書かないでください（書くと `io.yaml` の検査で拒否します）。`s1_camera` は 500 ms ごとに `/tmp/s1-native-*` を探し、購読者がいるグループにだけ書きます。この直接配信を確かめる自動試験はありません。実機で確かめたのはソースをまとめ直す前のビルドで、今のコードは実機で動かしていません。
- 中継する信号が 1 つもないグループのアプリは、中継と監視プロセスなしでビルドされます。`/tmp/s1-native-グループ名` の指定は、アプリに組み込まれる [ipc_group.cpp](../../../../sdk/robot/relay/ipc_group.cpp) が `main` の前に行います。
- グループ名は英小文字で始まる 32 文字以内（英小文字、数字、`_`、`-`）です。`io.yaml` を変えたら `s1 project generate` と再配布が必要です。

中継の生成は [relay/build](../../../../sdk/robot/relay/build)、入力の検査は [guard.hpp](../../../../sdk/robot/relay/guard.hpp)、起動の監視は [supervise.cpp](../../../../sdk/robot/relay/supervise.cpp) にあります。画像入力の仕様は [06 の第 5 節](06-s1-topics.md) を見てください。

### 中継 onboard_relay の起動と排他

ここでは、`relay` を書いた Native アプリが機体内でどう起動し、中継がどの順で準備し、何を排他するかを説明します。**この節のコード（クレームロックを含む）は、今のソースでは実機で動かしていません**（第 5 節の冒頭の注意を参照）。

```mermaid
flowchart TD
  subgraph APPP["Native アプリのプロセス"]
    W["__wrap_main（supervise.cpp）"]
    MAIN["アプリの main"]
  end
  subgraph RP["中継 lib/onboard_relay"]
    LOC["local ノード（LWRCL Native）"]
    PEER["peer ノード onboard_relay（Zenoh）"]
  end
  DIR["IPC ディレクトリ"]
  Z["s1_telemetry、s1_camera など"]
  W -->|"fork と exec、準備の通知を待つ"| RP
  W -->|"一致したら呼ぶ"| MAIN
  MAIN <-->|"LWRCL Native"| DIR
  LOC <--> DIR
  PEER <-->|"Zenoh（共有メモリ）"| Z
  LOC <-->|"io.yaml の relay の信号だけ"| PEER
```

起動の順序は次のとおりです。

```mermaid
sequenceDiagram
  participant L as Launcher（units.py）
  participant A as Native アプリ
  participant R as onboard_relay
  L->>A: 起動（S1_NAMESPACE、ZENOH_CONFIG_OVERRIDE、一時実行なら S1_ONESHOT=1）
  A->>A: LWRCL_IPC_DIR を決める
  A->>R: fork と exec（--ready-fd、FIFO）
  R->>R: IPC ディレクトリ、中継のロック、各経路のクレーム
  R->>A: R1: と契約値を 1 回書く
  A->>A: 15 秒以内に届き、自分の契約値と一致したら main を実行
  Note over A,R: 不一致、時間切れ、中継の異常終了ではアプリは終了コード 70 で終わる
```

| 項目 | 仕様（実装） |
|---|---|
| 中継の起動 | アプリは `-Wl,--wrap=main` でリンクされ、`main` の前に `__wrap_main` が動きます。中継の実行ファイル `lib/onboard_relay` を `O_NOFOLLOW` で開き、同じ所有者の通常ファイルでハードリンクが 1 本であることを確かめてから、開いたファイルを `/proc/self/fd` 経由で実行します（確かめたファイルと実行するファイルが同じになります）。中継には親の終了で SIGKILL が届く設定（`PR_SET_PDEATHSIG`）をします（[supervise.cpp](../../../../sdk/robot/relay/supervise.cpp)） |
| 契約値 | `native-build` が `io.yaml`、信号の一覧、`policy/signal_io.py`、`policy/app_io.py`、`robot/relay/build` の SHA-256 をまとめた SHA-256 を計算し、中継のビルド（`--contract`）とアプリのビルド（`ROBOT_RELAY_CONTRACT`）の両方に渡します。ビルドの後に計算し直して変わっていればビルドを中止します（[native-build](../../../../sdk/tools/native-build)）。中継は準備ができると `R1:` と契約値（[contract.hpp](../../../../sdk/robot/relay/contract.hpp)）を通知用の FIFO に書きます |
| 起動の失敗 | アプリは `onboard_relay: startup failed, Native app not started` を出し、終了コード 70 で終わります。アプリの `main` は動きません |
| 動作中 | 中継が途中で終わると、アプリに SIGTERM を送り、2 秒後に終了コード 70 で終わらせます。アプリが終わると、中継に SIGTERM、2 秒後に SIGKILL を送ります |
| 統計 | 中継は 5 秒ごとに、信号ごとの転送数、破棄数、最大遅延、無音の時間を標準エラー（アプリのログ）に書きます |

IPC ディレクトリ（LWRCL Native の通信場所）は、次の規則で決まります。LWRCL は `LWRCL_IPC_DIR`（なければ `/tmp/lwrcl-実効UID`）の末尾にドメイン番号（既定 `-0`）を付け、所有者が自分でモード 0700 のディレクトリだけを使います。Android では UNIX ソケットを抽象名前空間に作り、同名の 0600 の印のファイルをディレクトリに置きます。

| アプリ | `LWRCL_IPC_DIR` | ディレクトリ |
|---|---|---|
| `relay` あり、グループなし | 起動監視が `$HOME/ipc` を設定（HOME はアプリのフォルダ） | `work/projects/アプリ名/ipc-0` |
| `runtime.ipc_group` あり | [ipc_group.cpp](../../../../sdk/robot/relay/ipc_group.cpp) が `main` の前に `/tmp/s1-native-グループ名` を設定（`LWRCL_NATIVE_CONFIG` があれば設定しない）。中継は親の設定を引き継ぐ | `/tmp/s1-native-グループ名-0` |

中継のロックは `fcntl` のレコードロック（`F_SETLK`、待たずに失敗）で、ファイルはモード 0600 です（[relay.cpp](../../../../sdk/robot/relay/relay.cpp) の `lock_relay`、`claim`）。ロックは保持するプロセスが終わるとカーネルが外すので、古いロックの掃除は要りません。ファイル自体は残ります。

| ロック | ファイル | 種類 | 排他するもの |
|---|---|---|---|
| 中継のロック | IPC ディレクトリの `.onboard_relay_名前空間` | グループ外の中継は書き込みロック、グループの中継は読み取りロック | グループ外では 1 つのディレクトリに中継 1 つ。グループの中継同士は共有でき、グループ外の中継とグループの中継は同じディレクトリを使えない。失敗時は `relay lock already held or unavailable` |
| 経路のクレーム（グループだけ） | IPC ディレクトリの `.relay_route` と Native のトピック名（`/` を `.` に置換） | 書き込みロック | グループ内で同じトピックを中継する 2 本目のアプリ（向きを問わない）。失敗時は `IPC group グループ名: another app already relays トピック` |

- ロックが取れないと、中継は準備の通知を書く前に終わるので、アプリも起動しません（終了コード 70）。
- クレームを取るのは中継だけです。グループ内の中継なしのアプリが、中継と同じ Native のトピックに配信することは止めません。
- 1 つの `io.yaml` の中で同じトピックを 2 回、または両方向に書くと、生成時に拒否します（[signal_io.py](../../../../sdk/policy/signal_io.py)）。

中継が起動を拒否するほかの場合は、引数の誤り、`S1_NAMESPACE` が機体の形式でない、Android で IPC ディレクトリが決まらない、IPC ディレクトリの所有者やモードが違う、`follow_rates` の経路があるのに `S1_ONESHOT=1` でない、画像の固定長メッセージの共有メモリを借りられない、`relay_auth` の鍵ファイルがない、です。

#### 署名付きテレメトリの検証（`relay_auth`）

`io.yaml` の最上位に `relay_auth: hmac-sha256` を書くと、中継は `pose`（`odom`）と `imu` を署名付きのトピックからだけ受け取ります。S1 の Native だけで使え、`relay` と一緒に書く必要があり、`relay.zenoh_to_native` の入力は `pose` か `imu` だけにします（`--backend zenoh` では拒否）。

```mermaid
flowchart LR
  T["s1_telemetry"] -->|"sdk/auth/imu、sdk/auth/odom"| V["中継の検証"]
  K["/data/s1-launcher/telemetry.key 32 バイト"] --> V
  V -->|"HMAC が一致し、時刻と形式の検査に通ったものだけ"| N["Native の imu、odom"]
```

- `s1_telemetry` は購読者がいるときだけ、`[1, 信号番号, 0, 0]` + CDR + HMAC-SHA256（ヘッダーと CDR に対するタグ）を `std_msgs/msg/ByteMultiArray` で配信します（[telemetry_auth.hpp](../../../../sdk/robot/s1/telemetry_auth.hpp)）。
- 中継は大きさ（40〜4096 バイト）、ヘッダー、タグ（定数時間で比較）を確かめてから復元し、さらに時刻（単調増加、未来でない、200 ms 以内）と形式を検査します。
- 鍵は `s1 setup` が作る 32 バイトのファイル（所有者 `0:29051`、モード 0440）です。ちょうど 32 バイトでなければ中継は起動しません。
- 鍵ファイルはグループ 29051 が読めます。ユーザーアプリも UID・GID 29051 で動くので、ファイルの権限だけではアプリから鍵を隠せません。この署名は、機体の外のネットワークからの偽装を防ぐものとして扱ってください。
- 署名付きのトピックは実機だけにあるので、`relay_auth` は SIM では使えません。

## 06　走行許可とソフトウェア停止

車輪とジンバルの指令が実行されるのは、次のどちらかの場合です。

- **常駐アプリ**：`s1 project start 名前` で起動したアプリの指令は、`s1 project stop` まで実行されます。PC との接続は要りません。**PC を閉じても、Wi-Fi が切れても、アプリが指令を送る限り機体は動き続けます。** `s1 project enable` で自動起動にしたアプリは、機体の電源を入れたときから動きます。
- **セッション**：ペアリング済みの PC が `s1 bench` か `s1 teleop` で許可を更新している間は、そのセッションの指令だけが実行されます。常駐アプリの指令は、その間は捨てます。

ペアリングしていない PC などが直接送った指令は、どちらの場合も実行しません。

| 段階 | 仕様 |
|---|---|
| PC → Launcher | ベンチ試験中の PC（`s1 bench` など）が、TLS 接続で約 100 ms ごとに `BENCH_KEEP` を送る。Launcher は受信のたびに期限を 400 ms 後に延ばす。期限切れ後の `BENCH_KEEP` では復活しない |
| Launcher → `s1_telemetry` | Launcher が 100 ms ごとに、だれの指令を実行してよいかを通知する（`BENCH`：セッション、`RESIDENT`：常駐アプリ、`IDLE`：なし）。`s1_telemetry` は最後の通知から 400 ms だけ指令を実行し、`IDLE` で直ちに止める |
| `s1_telemetry` の監視 | 車輪の指令が 200 ms、ジンバルの指令が 300 ms 途切れると停止。許可がない指令には `bench session required`（常駐アプリには `resident app: motion stopped or another session is driving`）を返す |
| ソフトウェア停止 | `s1 estop stop` が TCP 38653 の別接続で停止を要求する。Launcher は許可を無効にし（`IDLE`。常駐アプリも止まる）、管理接続を切断し、`s1 estop reset` まで新しい管理接続と許可の更新を拒否する |

- 実行状態の照会（`POLL`）だけでは許可は延びません。TLS 接続が切れると、許可の失効、一時アプリの終了、ファイルの撤去が順に起こります。時点はそれぞれ異なります。
- ソフトウェア停止は車輪とジンバルを止めますが、常駐アプリのプロセスは止めません。`s1 estop reset` で解除しても、常駐アプリの指令は、次に `s1 project start`、`restart`、`enable --now` のどれかが成功するまで実行されません。どれか 1 つを起動すると、動いたままのほかの常駐アプリの指令も再び実行されるので、解除したら先に `s1 project stop all` を実行してください。停止の状態はメモリ内だけに保持し、再起動で消えます。Wi-Fi、電源、Launcher は通常の経路と共有するので、独立したハードウェア非常停止の代わりにはなりません。詳細は [Robot SDK のソフトウェア停止](../Robot-SDK.md) にあります。
- SIM でも走行許可の仕組みは同じです。SIM の `s1_telemetry` は実機と同じコードで、許可がない指令には `{"applied":false,"error":"bench session required"}` を返します。通知を出すのは Launcher ではなく [onboard.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/onboard.py) の `_authorize` で、次の規則に従います。
  - `s1 sim` の一時実行は、実機の `s1 bench` と同じくセッションなので、常に `BENCH` を出します。
  - `s1 project start --sim` などで動かす共有の SIM（常駐サービス）は、ふだんは `RESIDENT` を出し、常駐アプリの指令を実行します。`s1 teleop --sim` のセッションが開いている間は `BENCH` に替わり、常駐アプリの指令は捨てます。セッションは `dev-env/artifacts/s1-sim-services/leases/` にプロセス番号の名前のファイル（リース。許可を持っていることを示す印）を置き、生きている間 `flock(LOCK_EX)` を持ち続けて、0.1 秒ごとに `CLOCK_MONOTONIC` の時刻を書き込みます。SIM は 0.1 秒ごとに `leases/` を見て、ロックされていて、書き込まれた時刻が 0.4 秒以内のファイルだけを数えます（実機のベンチ許可と同じ 0.4 秒。プロセス番号が生きているかは見ません）（[s1_sim_units.py](../../../../sdk/tools/s1_sim_units.py) の `LEASES`、環境変数 `S1_SIM_LEASE_DIR`）。
- 指令の上限は [06 の第 3 節](06-s1-topics.md) を見てください。SIM には Launcher がないので、`s1 estop` は実機だけが対象です。

```bash
s1 estop status
```

### 走行を止める仕組みの連鎖（実機）

車輪とジンバルの指令が実機で実行されるまでに通る段階と、それぞれの期限です。どの段階でも、条件を満たさなければ止まる側に倒れます。

```mermaid
flowchart TB
  PC["PC の s1 bench、s1 teleop（約 100 ms ごと）"] -->|"BENCH_KEEP（TLS 38652）"| L["Launcher s1_wifi：期限を 400 ms 後に延ばす"]
  E["s1 estop stop（TLS 38653）"] -->|"許可を 0 にし、管理接続を切る"| L
  L -->|"100 ms ごとに BENCH、RESIDENT、IDLE のどれか"| T["s1_telemetry：最後の通知から 400 ms だけ許可。IDLE で直ちに停止"]
  APP["アプリ（常駐は RESIDENT、一時実行は BENCH の間）"] -->|"cmd_vel、sdk/cmd_wheels"| T
  APP -->|"local/follow_rates：80 ms 以内、時刻の単調増加、有限値"| FR["follow_rates の検査"]
  FR --> T
  T -->|"指令が 200 ms 途切れると停止"| BD["BenchDrive（車輪）"]
  T -->|"範囲の端で外向きを 0"| GT["ジンバルの範囲"]
  GT -->|"指令が 300 ms 途切れると停止"| G["ジンバル"]
```

| 段階 | 期限・条件 | 実装 |
|---|---|---|
| 走行許可の更新 | `BENCH_KEEP` ごとに 400 ms 後まで。期限が切れた後の `BENCH_KEEP` では復活しない。`s1 bench` は約 100 ms ごとに送り、0.4 秒以上あくと自分で中止する | [projects.hpp](../../../../sdk/robot/s1/wifi/projects.hpp)、[s1_session.py](../../../../sdk/tools/s1_session.py) |
| Launcher から `s1_telemetry` | 100 ms ごとに、許可の期限内なら `BENCH`、ソフトウェア停止中と、解除してからアプリを起動するまでは `IDLE`、それ以外は `RESIDENT` を標準入力に書く | [onboard.hpp](../../../../sdk/robot/s1/wifi/onboard.hpp) |
| `s1_telemetry` の許可 | `BENCH` か `RESIDENT` を受けるたびに 400 ms 後まで許可。`IDLE` のとき、または `BENCH` と `RESIDENT` が切り替わったときは、直ちに車輪を止め、ジンバルの制御を外す。知らない通知は `IDLE` と同じ。許可がない車輪の指令には `bench session required` を返す。LED（`leds/color`）は許可と関係なく受け付ける | [controls.hpp](../../../../sdk/robot/s1/onboard/controls.hpp) の `authorize`、`apply` |
| 常駐アプリの動作指令 | Launcher は常駐登録の起動（`start`）で、アプリの Zenoh セッション ID の下位 4 バイトを目印 `S1RA` にする（`ZENOH_CONFIG_OVERRIDE` の `id`、残りは乱数）。LWRCL の送信者 ID（gid）はこの ID の 12〜15 バイト目だけを変えたものなので、`s1_telemetry` は `cmd_vel`、`local/follow_rates`、`sdk/cmd_wheels`、`cmd_gimbal` の `MessageInfo` の gid の目印で常駐アプリを見分け、最後の通知が `RESIDENT` の間だけ実行する。`BENCH` か `IDLE` の間は捨て（停止としても扱わない）、1 秒に 1 回まで `resident app: motion stopped or another session is driving` を `sdk/ack` に返す。常駐アプリの指令が 1 秒ないと、車体とジンバルの SDK 制御を純正に返す。一時実行のアプリは普通の乱数の ID のまま。LED は対象外。認証ではなく、目印の付いた ID を自分で付けた送信者は常駐アプリとして扱われる。PC の試験は [test_motion_source.py](../../../../sdk/tests/test_motion_source.py) と [test_contract.py](../../../../sdk/robot/s1/ros2/s1_ros2/test/test_contract.py) の `test_resident_app`。実機では未確認 | [motion_source.hpp](../../../../sdk/robot/s1/motion_source.hpp)、[robot_units.py](../../../../sdk/tools/robot_units.py) の `resident_id`、[controls.hpp](../../../../sdk/robot/s1/onboard/controls.hpp) の `refused` |
| `follow_rates` の検査 | 時刻が前回より新しく、0〜80 ms 前で、全成分が有限、`linear.z` が 0 のものだけ受け付け、それ以外は全成分 0（停止）。並進は合成 1.5 m/s、旋回とジンバルは各 90°/s に縮小・制限。拒否した指令は、1 秒に 1 行まで `local/follow_rates refused (理由), N since the last report; stopping` を標準エラーに出す（理由は `stale (older than 80 ms)`、`stamp in the future`、`duplicate or out-of-order stamp`、`non-finite value`、`nonzero linear.z`、`nanosec out of range`）。機体の時計が戻った（NTP など）ときは、前回の時刻を忘れて新しい指令をすぐ受け付ける（`FollowRejectLog`、`follow_rates` の `now_ns<last`）。PC の単体試験は [test_follow_rates.py](../../../../sdk/tests/test_follow_rates.py)。実機では未確認 | [follow_rates.hpp](../../../../sdk/robot/s1/follow_rates.hpp) |
| 車輪の監視 | 受け付けた指令から 200 ms で期限切れ。10 ms ごとの監視で、期限切れか ESC の値が古ければ停止 | [bench_drive.hpp](../../../../sdk/robot/s1/bench_drive.hpp) |
| ジンバルの範囲 | `cmd_gimbal` と `follow_rates` のジンバルの角速度（どちらの経路でも `turn()` を通る）に、左右 ±250°、下 20°、上 35° の端の 1° 手前から外へ向かう成分を 0 にする。200 ms より新しい角度がなければ何もしない（ファームウェアの端は残る）。PC の単体試験は [test_gimbal_travel.py](../../../../sdk/tests/test_gimbal_travel.py)。実機では未確認 | [gimbal_travel.hpp](../../../../sdk/robot/s1/gimbal_travel.hpp)、[controls.hpp](../../../../sdk/robot/s1/onboard/controls.hpp) の `turn` |
| ジンバルの監視 | 速度指令は 300 ms 有効。くり返さなければ停止 | [turret.hpp](../../../../sdk/robot/s1/turret.hpp) |
| ソフトウェア停止 | `ESTOP` で許可を 0 にし、管理接続を切る。解除（`RESET_STOP`）まで `BENCH_KEEP` は失敗する。管理接続中の解除は拒否 | [stop_latch.hpp](../../../../sdk/robot/s1/wifi/stop_latch.hpp)、[stop_channel.hpp](../../../../sdk/robot/s1/wifi/stop_channel.hpp) |

**一度に動かせるのは、常駐アプリかセッションのどちらか一方です。** `s1 bench` や `s1 teleop` が許可を持つ間は、常駐アプリの指令を捨てます。セッションが終わると、動いている常駐アプリの指令が再び実行されます。

- 常駐アプリどうし、一時実行のアプリどうしは区別しません。車体を動かすアプリが 2 つ同時に動いていると、両方の指令が実行されます。ノードを持つプロジェクトでは、動作指令を出すノードを 1 つにしてください。
- 試験で車輪を動かすときは、指令を送るアプリが他に動いていないことを `s1 project installed` で確かめてください。
- 共有の SIM（常駐サービス）も同じです。`leases/` にロックされていて 0.4 秒以内に更新されたファイルが 1 つでもあれば、セッションの指令だけを実行します。Ctrl+Z で止めたセッションは更新が止まるので 0.4 秒で、SIGKILL されたセッションはロックが外れるので次の確認で、許可を失います。
- この小節の表と上の注意は、コードから読み取ったものです。今の `follow_rates` の経路は実機で動かしていません（第 5 節）。

### キーボード操縦（`s1 teleop`）と走行許可

`s1 teleop` は、PC のキーボードで車輪とジンバルを動かすコマンドです（[robot_teleop.py](../../../../sdk/tools/robot_teleop.py)、[teleop_core.py](../../../../sdk/tools/teleop_core.py)）。使い方は利用者向けの [01-drive の第 6 節](../../User/RoboMaster-S1/01-drive.md#6キーボードで手動操縦する) にあります。新しい許可の仕組みは作らず、上の連鎖をそのまま使います。

| 項目 | 仕様 |
|---|---|
| 許可 | 実機では `s1 bench` と同じベンチセッションを開き、約 100 ms ごとに `BENCH_KEEP` を送ります。最後の成功から 0.35 秒たつと自分で終わります。SIM では `leases/` に自分のリースを置きます。どちらも teleop が動いている間だけ持ち、終了時に返します |
| 指令 | 機体の名前空間の `cmd_vel`（Twist）と `cmd_gimbal`（GimbalCommand）に、20 Hz の一定周期で配信します。上限は機体の上限（並進 1.5 m/s、旋回 90°/s、ジンバル 180°/s）を超えません。既定は 0.3 m/s、旋回 60°/s です |
| 押している間だけ動く | 端末はキーを離したことを知らせないので、キーのくり返し入力が 0.2 秒途切れたら 0 にします。最初の押下だけは、くり返しが始まるまで 0.6 秒待ちます（くり返しの間隔を学習し、0.3〜0.8 秒に収めます） |
| 終了 | q、Ctrl+C、SIGTERM、SIGHUP、端末を閉じたときは、0 を 3 回送り、許可を返し、端末の設定を戻します。SIGKILL では何も送れないので、SIM ではリースのロックが外れて次の確認で、実機では `BENCH_KEEP` が止まって 400 ms で、許可が切れます。それより先に車輪の 200 ms の監視が止めます |
| 拒否 | 端末がないとき、SIM が動いていないとき、一時実行の SIM（`s1 sim`）のとき、別の teleop・別のセッションのリース・`cmd_vel`、`sdk/cmd_wheels`、`cmd_gimbal`、`local/follow_rates` の別の配信元があるとき、Microduck の SIM が `/sim` にあるときは、動かさずに理由を出します。名前空間は機体ごとに分かれているので、確かめるのは操縦する機体の名前空間だけです |
| PC 側の終了の追従 | ホストから実行すると、デスクトップのコンテナの中で動く teleop がホスト側のロックを 0.2 秒ごとに確かめ、ホスト側のプロセスが消えたら止まります |

SIM で測った値（`sdk/tests/teleop_sim/run.sh s1`）は、W を 2 秒押して約 0.62 m、最後のキー入力から約 0.33 秒で停止、走行中の SIGKILL から約 0.13 秒で停止です。実機では未確認です。

## 07　CPU 配置と計算量の目安

純正の `dji_scratch.py` は CPU 0 と 1 を使います。SDK のプロセスは Zenoh のスレッドを作る前に CPU を指定します（[cpu_placement.h](../../../../sdk/robot/s1/cpu_placement.h)）。

| プロセス | 指定する CPU |
|---|---|
| `s1_hw`、`s1_camera`、`s1_mic`、カメラ取得の処理 | CPU 3 |
| `s1_telemetry` | CPU 4 |
| 機体情報の照会処理（`s1_hw_query`） | CPU 4。ビルド設定 `S1_HW_CPU4` で決まり、既定は有効（ON）。OFF でビルドすると Launcher から継承した配置のまま |
| ユーザーアプリ | SDK は指定しない。Launcher が起動時に CPU 2・3 への配置を試した結果を `s1 wifi-status` の `app_probe` で表示 |

NEON（各 CPU が持つベクトル演算機能）で計算した時間も CPU の使用時間に含まれます。各プロセスが実際に使える CPU の範囲は、プロセスごとに異なります。

| 設計項目 | まず試す構成 |
|---|---|
| 制御周期 | 50 Hz なら 1 周期 20 ms。推論を 5 ms 程度に収め、残りを入出力と遅延に確保 |
| モデル | 単一スレッド、バッチ 1、FP32 の全結合と ReLU で、約 100 万 MAC 以下から開始 |
| メモリ | 重みは 4 MiB 程度から。入力、作業領域、ライブラリを含めた RSS を測る |
| 通信 | 観測の時刻を記録し、受信待ち、前処理、推論、出力の時間を別々に集計 |
| 検証 | 期限超過の件数と最大遅延、センサーの欠落、連続運転中のメモリ増加 |

- 全結合層の入力幅を I、出力幅を O とすると、1 サンプルの積和は I × O 回、FP32 の重みは I × O × 4 バイトです。512 × 512 を 4 層使うと 1,048,576 MAC、重みは 4 MiB です。畳み込みや画像の変換では、積和回数が同じでも時間が変わります。
- この機体では MemAvailable が得られません。MemFree は追加で確保できる量の保証ではないので、重みの読み込み前後と連続実行中に RSS と MemFree を記録します。フレームや履歴を上限なくキューに積まないでください。
- 上の目安は、カメラとマイクを使わない短時間の実測から決めた出発点です。測定条件と結果は [Research の CPU・メモリ・NEON 処理量](../../Research/RoboMaster-S1/capacity.md) にあります。実際のモデルと配信条件で測り直してください。

## 08　PC 上の MuJoCo と SIL

SIL（Software in the Loop）は、機体用と同じアプリのソースを PC でビルドし、SIM の S1 につないで動かす試験です。

```mermaid
flowchart TB
 A["ROS 2 アプリ / 記録シナリオ"] -->|"cmd_vel・cmd_gimbal・leds/color"| T
 A -->|"SIM だけの指令 cmd_wheels など"| D["S1 Driver"]
 P["学習済み C++ アプリ"] -->|速度候補| S["SIL の目標到達試験"]
 S --> D
 D --> M["MuJoCo 500 Hz"]
 M --> I["加速度・角速度・関節角・接触"]
 M --> C["カメラ 1280×720 / 30 fps"]
 C --> H["PyAV / libx264"]
 C -->|"NV12・YUY2（カメラ HAL の代役）"| T
 H -->|"H.264（カメラ HAL の代役）"| T
 H --> F["ffmpeg_image_transport 購読中だけ復号（SIM だけ）"]
 I -->|機体と同じ 151 バイトの通知| T["s1_onboard 実機の配信プログラム（s1_camera を含む）を PC 用にビルド"]
 T --> R["ROS 2 Jazzy / rmw_zenoh"]
 T -->|車輪・ジンバル・LED の指令| D
 D -->|表示灯| R
 F -->|BGR8| R
 R --> L["Lichtblick / MCAP"]
 R -->|オドメトリ| P
```

- `s1_onboard` は、実機の `s1_telemetry`、`s1_hw`、`s1_mic`、`s1_camera` と同じソースから PC 用に（rclcpp で）ビルドしたプログラムです。`robomaster_driver` が機体のバスの代わりに応答し、起動時に 4 つのプロセスを開始して、終了時に止めます（[onboard.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/onboard.py)）。実機側のソースを変更すると、次に SIM をビルドしたときに反映されます。
- カメラも実機のプログラムです。`s1_camera`（[preview.hpp](../../../../sdk/robot/s1/onboard/preview.hpp) の `onboard::preview`）は、実機ではカメラ HAL のブローカー（取得セッションを管理するプロセス）からフレームを受け取ります。SIM では [sim_camera.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/sim_camera.py) の `Broker` がブローカーの役を演じ、MuJoCo で描画した画像を同じ形式で渡します。詳しくは次の小節にあります。
- SIM の操作は [06　SIL での動作確認](../../User/RoboMaster-S1/06-sil.md)、トピックごとの違いは [06 の第 4 節](06-s1-topics.md) にあります。

### SIM のプロセス構成

`s1 sim` や `s1 lichtblick sim` で動く SIM の S1（名前空間 `/sim`）のプロセスです。`s1_onboard` の 4 つのノードは実機と同じソースです。

```mermaid
flowchart TB
  subgraph DRV["robomaster_driver（bridge.py）"]
    MJ["MuJoCo 500 Hz（physics.py、scene.py）"]
    BUS["機体のバスの代役（duss.py）"]
    HAL["カメラ HAL の代役（sim_camera.py の Broker）"]
    LEASE["走行許可（onboard.py の _authorize）"]
    ONLY["SIM だけのトピック（sim/ball、sim/state、sdk/encoders など）"]
  end
  subgraph ON["s1_onboard（実機と同じソースを PC 用にビルド）"]
    T["s1_telemetry"]
    H["s1_hw"]
    MI["s1_mic"]
    CA["s1_camera（preview.hpp）"]
  end
  APP["アプリ（s1 sim の一時実行、--sim の常駐登録）"]
  REC["記録（MCAP）と Lichtblick"]
  MJ <--> BUS
  BUS -->|"151 バイトの通知"| T
  T -->|"wheel_output などのバス指令"| BUS
  LEASE -->|"標準入力に BENCH か IDLE"| T
  MJ -->|"要求があるときだけ描画"| HAL
  HAL <-->|"制御ソケット（V）、同期ソケット（要求バイト、F）、memfd"| CA
  T & H & MI & CA <-->|"Zenoh（rmw_zenoh）"| APP
  T & H & MI & CA & ONLY --> REC
```

カメラ HAL の受け渡しは、実機の [capture.hpp](../../../../sdk/robot/s1/wifi/capture.hpp) と同じ手順です。

1. `s1_camera` は購読者がいる間、500 ms ごとに制御ソケット（環境変数 `S1_PREVIEW_FD` で受け取る）へ `V` を送ります。
2. 最初の `V` でセッションが始まります。`Broker` は同期用のソケット（SOCK_SEQPACKET）とフレームのメモリを、SCM_RIGHTS（UNIX ソケットでファイル記述子を渡す仕組み）で `s1_camera` に渡します。メモリは実機では ashmem、SIM では memfd です。
3. `s1_camera` はフレームごとに 1 バイトの要求（H.264、NV12、輝度、カラーのどれが要るか）を送ります。`Broker` は要求された部分だけを描画して `s1::camera::Frame`（[camera_frame.hpp](../../../../sdk/robot/s1/camera_frame.hpp)）に書き、`F` で渡します。各項目の位置と大きさは、C++ でビルドした補助プログラム `s1_camera_layout` が出力した値を使うので、構造体と食い違いません。
4. `V` が 2 秒途切れるか、`s1_camera` がソケットを閉じるとセッションが終わります。購読者がいないときは何も描画しません。

SIM 用の `s1_camera` はマクロ `S1_ZENOH_CAMERA` を付けてビルドし、`camera/image_yuy2` を Zenoh で配信します。実機用ビルド（ターゲット `s1-zenoh`）の `s1_telemetry` 実行ファイルだけに付ける `S1_NATIVE_CAMERA`（IPC グループへの直接配信）は、`S1_ZENOH_CAMERA` を含みますが、SIM では使いません。同じ実行ファイルの 4 つの役割のうち、この処理を通るのは `s1_camera` だけです。アプリと中継には関係しません。`camera/image_yuy2` の型 `fixedsized_msgs/msg/FixedImage360pYuy2` は、SIM 用の rosidl パッケージ [fixedsized_msgs](../../../../sdk/robot/s1/ros2/fixedsized_msgs/) で定義しています。型ハッシュが LWRCL と一致することは、[lwrcl_contract.sh](../../../../sdk/robot/s1/ros2/s1_ros2/test/lwrcl_contract.sh) が `fixedsized_hash.cpp` で確かめます。

### 一時実行の SIM と常駐の SIM

S1 の SIM には、コマンドが終わると消える一時実行（`s1 sim NAME`）と、デスクトップで動き続ける常駐の SIM（`s1 project … --sim`）の 2 つの動かし方があります。どちらも上の図の `robomaster_driver` と `s1_onboard` を使いますが、Zenoh のグラフ、走行許可、寿命が違います。

```mermaid
flowchart TB
  subgraph ONE["一時実行 s1 sim NAME（s1_session.py）"]
    O1["s1-project が --target sil でビルド"]
    O2["s1-foxglove コンテナ：専用の rmw_zenohd（空きポート S1_ROS_PORT）と foxglove_bridge"]
    O3["ros2 bag record（MCAP）"]
    O4["s1 ros2 sim：robomaster_driver と s1_onboard"]
    O5["アプリ（一時フォルダは once_ と 24 桁の 16 進。ROS ノード名は常駐・実機と同じ NAME の - を _ に、ノードは PROJECT_NODE）"]
    O1 --> O2 --> O3 --> O4 -->|"/sim/connected が true"| O5
  end
  subgraph RES["常駐の SIM（s1_sim_units.py）"]
    R1["s1_sim_units.py driver（driver.lock を保持）"]
    R2["s1 ros2 sim：robomaster_driver と s1_onboard（S1_SIM_LEASE_DIR=leases）"]
    R3["登録したアプリ（projects の下。S1_PROJECT_NODE は登録名の - を _ に）"]
    R1 --> R2
    R2 -->|"デスクトップの Zenoh ルーター router:7447"| R3
  end
```

| 項目 | 一時実行（`s1 sim NAME`） | 常駐の SIM（`s1 project … --sim`） |
|---|---|---|
| Zenoh のグラフ | 実行ごとの専用ルーター（空きポート）。ピアはそのポートだけに接続し、マルチキャスト探索は使わない | デスクトップの共有ルーター（`tcp/router:7447`） |
| 記録と表示 | MCAP の記録と中継を必ず起動。`--live` で Lichtblick | 起動しない。`s1 record --sim`、`s1 live --sim` を別に使う |
| 走行許可 | 常にセッション（`BENCH`。`S1_SIM_LEASE_DIR` なし） | 常駐アプリ（`RESIDENT`）。`s1 teleop --sim` の間はそのセッションだけ（`BENCH`） |
| `S1_ONESHOT` | 最後のノード（1 本のアプリではそのアプリ）に付ける | 付けない |
| 常駐アプリの動作指令 | 対象外（常駐の起動がない） | `start --sim` のアプリは目印付きの Zenoh ID で起動し、SIM の `s1_telemetry` が動作指令を実行する（第 6 節） |
| 寿命 | コマンドの終了とともに、アプリ、SIM、記録、中継を逆順に止める | 動いている登録アプリか待機中の起動（hold）がある間 |
| 実行できる場所 | ホストとデスクトップ | デスクトップだけ |
| 出力 | `workspace/s1/results/sessions/NAME/sim-日時/` に `sim.log`、`recording/`、`app.log` かノードごとの `NAME-NODE.log`、`report.json` | `dev-env/artifacts/s1-sim-services/driver.log` と、登録ごとの `projects/NAME/app.log` |

常駐の SIM のファイルとロックは、すべて `dev-env/artifacts/` の下にあります（[s1_sim_units.py](../../../../sdk/tools/s1_sim_units.py)）。

| ファイル | ロックの種類と持ち主 | 役割 |
|---|---|---|
| `.s1-sim.lock` | 共有ロック（`LOCK_SH`、待つ）：一時実行の `s1 sim`、`s1 project … --sim` の操作、`s1 lichtblick sim`、`s1 policy sim-build`・`sim-deploy` など。排他ロック（`LOCK_EX`、待たない）：`s1 sim reset` だけ | 使用中の SIM がある間、`s1 sim reset` を拒否する。SIM 同士は排他しない |
| `s1-sim-services/driver.lock` | 排他ロック（待たない）：常駐の SIM のドライバー（`s1_sim_units.py driver`）が生きている間ずっと持つ | ドライバーを 1 つに保つ。2 つ目は何もせずに終わる |
| `s1-sim-services/registry.lock` | 排他ロック：登録の操作。共有ロック：ドライバーが動作中の登録を数えるとき | 登録の一覧を同時に書き換えない |
| `s1-sim-services/holds/PID` | ロックなし。中身は期限（今の時刻 + 待ち時間 300 秒 + 30 秒） | 起動を待っている間、ドライバーを止めさせない印。プロセスが生きていて期限内のものだけを数える。持ち主が起動後に消す。消えずに残ったものは数えないだけで、`s1 sim reset` まで残る |
| `s1-sim-services/leases/PID` | セッションが生きている間 `flock(LOCK_EX)`。中身は 0.1 秒ごとに書き直す `CLOCK_MONOTONIC` の時刻 | 走行許可。`s1 teleop --sim` のセッションが作り、終了時に消す。SIM は 0.1 秒ごとに、ロックされていて時刻が 0.4 秒以内のファイルだけを数える。ロックの外れたファイル（強制終了したセッション）は次のセッションが作られるときに消す（`Lease.sweep`） |

ドライバーは、`s1 project start`（`restart`、`enable --now` を含む）が hold を書いてから起動します。起動を頼んだ側は `/sim/connected` が true になるまで（最大 300 秒）待ってからアプリを起動し、hold を消します。ドライバーは 2 秒ごとに、生きている hold か動いている登録アプリがあるかを確かめ、どちらもなくなると SIM を止めて（SIGINT を 2 回、SIGTERM、SIGKILL の順）終わります。

**一時実行と常駐の SIM は同時に動かせます。コードには、これを拒否する処理がありません。**

- どちらも `.s1-sim.lock` を共有ロックで取るので、互いに待ちません。
- 一時実行は `driver.lock`、`holds/`、`leases/`、`registry.lock` を使わず、自分の `s1 ros2 sim` を起動します。このため、名前空間 `/sim` に `robomaster_driver` が 2 つ動きます。それぞれ別の Zenoh グラフ（専用ルーターと共有ルーター）にいるので、この設定どおりなら互いのトピックは届きません。両方のグラフが実行中に本当に分かれているかは確かめていません。
- 一時実行どうし（と `s1 lichtblick` のライブ表示）は、`dev-env/artifacts/s1-lichtblick/session.lock` の排他ロックで 1 つに制限されます。
- 機体内のバスの代役（抽象ソケットの名前にプロセス番号を含む）とカメラのメモリ（プロセスごとの memfd）は、SIM ごとに別です。
- `robot_config.py` の警告は S1 と Microduck の SIM の同時実行だけを扱い、S1 の 2 つの SIM の同時実行は知らせません。

### Isaac を使う SIM（`s1 sim --engine isaac`）

Isaac では PhysX が車体の並進、旋回、壁との接触を計算します。4 輪の速度とローラーの滑りから平面剛体に力を加え、ジンバルは速度と角度を制限した簡略モデルで動かします。カメラは同じシーンの姿勢から NVIDIA Warp で生成します。MuJoCo の XML やレンダラーは使用しません。

- [robot_config.py](../../../../sdk/tools/robot_config.py) の `simulate` が、`dev-env/artifacts/ipc-*` に一時フォルダを作り、`isaac` コンテナで [isaac_session.py](../../../../sdk/sim/learning/isaac_session.py) を起動します。フォルダに `ready` ができるまで最大 180 秒待ってから SIM を始めます。
- [isaac_physics.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/isaac_physics.py) が `ROBOT_ISAAC_SOCKET` の UNIX ソケットに車輪とジンバルの指令を送ります。Isaac 側は 5 ms 刻みで物理状態を更新し、姿勢、速度、車輪、接触を返します。映像要求には RGB 画像を返します。切断時はエラーで停止します。
- Isaac Sim の使用条件への同意（`ACCEPT_EULA=Y`）が必要です。SIM が終わると `isaac` コンテナを停止します。

## 09　物理モデルと実機の差（MuJoCo）

物理モデルは [s1.xml](../../../../sdk/robot/s1/ros2/s1_ros2/models/s1.xml) です。時間刻みは 2 ms（500 Hz）です。自由度は、平面上の X・Y・方位、四輪、カメラの左右・上下を合わせた 9 です。駆動力と反力トルクは、各輪の周速と、車体速度をローラー方向に投影した速度との差から、上限付きで求めます。表示用の形状と座標系は S1 の URDF から取っています。

| 経路 | 出力と確認箇所 |
|---|---|
| MuJoCo の accelerometer と gyro | `/imu`。SDK の生値表現を経て ROS の前・左・上の軸へ変換 |
| 四輪の角度と速度 | 1 回転 32768 カウントの ESC 表現。実機と同じ EncoderTracker を通して `/sdk/encoders` に出力 |
| カメラの姿勢 | `/joint_states` の `gimbal_joint` と `blaster_joint`。`robot_state_publisher` がこの値から TF を計算し、MuJoCo は同じ関節姿勢で描画 |
| 実機・SIM 共通の映像 | `camera/image_color` は H.264（CompressedVideo）、`camera/image_raw` は NV12 |
| SIM だけの映像 | `camera/image_color/ffmpeg` と `camera/image_h264` は同じ H.264 を別の型で配信。`camera/image_decoded` は復号した BGR8 で、画素を使う表示向け |
| 表示灯 | `/sdk/display` は要求、`/sim/markers` は各時刻の色と表示状態 |
| 診断 | `/sdk/watchdog` と `/diagnostics`。走行指令が 200 ms 途切れると、実機と同じ処理で停止 |

- センサーの取付誤差やノイズ、通信障害はモデル化していません。
- マイクの音声は、モーターの回転と `cmd_sound` から合成した音です。ボタンは押されていない状態の固定値を返します。
- 物理パラメーターはシミュレーション用に決めた値で、実機との誤差は校正していません。

### 実機と SIM で共通のもの、違うもの

SIM は機体の処理をできるだけ実機のソースのまま動かします。違いは、機体のバス、カメラ HAL、Launcher の代わりをする部分と、物理モデルから来ます。

| 信号・機能 | 実機 | SIM | 違い |
|---|---|---|---|
| カメラのトピック（`camera/image_raw`、`camera/image_color`、`camera/gal_yuy2`、`camera/gal_gray`、`camera/image_yuy2`） | `s1_camera` が、カメラのブローカーとワーカー（GPU の GC320 で縮小）から共有メモリでフレームを受けて配信 | 同じ `s1_camera` が、`sim_camera.py` の描画を同じ形式で受けて配信。名前、型、QoS、`frame_id`、購読者がいるときだけ描画することは同じ | 640×360 YUY2 への縮小方法：GC320 の縮小フィルターは非公開なので、SIM は輝度を 2×2 画素の平均、色差を横に並んだ 2 個の平均で近似。時刻：実機は HAL の FIFO からフレームを読み終えた時刻、SIM は描画した時刻（PC の時計）。H.264：実機はハードウェア、SIM は libx264。`S1_SIM_CAMERA` を既定（`1280x720@30`）以外にすると `s1_camera` は動かず、Python が `camera/image_raw` と `camera/image_color` だけを出し、ほかの 3 つはない |
| 走行の上限 | `cmd_vel` と `local/follow_rates` は `s1_onboard` が四輪の角速度に変換し、バスの車体指令（`wheel_output`）で最大 `drive_wheel_rad_s`（[mecanum.hpp](../../../../sdk/robot/s1/mecanum.hpp)、49 rad/s）まで送る。`sdk/cmd_wheels` は各輪 ±4 rad/s | 同じコードを通り、SIM のファームウェア役が `wheel_output` を 49 rad/s（RPM への丸め分を含む）まで受け付ける。`sdk/cmd_wheels` も ±4 rad/s | 範囲外や形式違いのバス指令を受けると、SIM はその駆動部（車体またはジンバル）を止め、警告をログに出して動き続ける（SIM は終了しない） |
| 走行許可 | 常駐アプリは `start` から `stop` まで。Launcher が `BENCH_KEEP` を受けている間（`s1 bench`、`s1 teleop`）はそのセッションだけ | `s1 sim` は常に許可。共有の SIM は実機と同じで、セッションは `s1 teleop --sim`（第 6 節） | 許可がない指令への応答は同じ（`bench session required`）。SIM の許可は TLS ではなく、プロセスの標準入力で `s1_telemetry` に渡す |
| リース（許可を持つセッションの印） | Launcher が `BENCH_KEEP` ごとに期限を 400 ms 延ばす | `s1 teleop --sim` のセッションが `leases/PID` をロックし、0.1 秒ごとに時刻を書き直す。SIM はロックされていて 0.4 秒以内に更新されたファイルがある間をセッションとして扱う | SIM のリースも実機と同じく 0.4 秒で切れる（[onboard.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/onboard.py) の `_session_open`）。更新が止まるか、ファイルが消えるかロックが外れると、次の確認（0.1 秒ごと）で `RESIDENT` に戻り、`s1_telemetry` はセッションの動作を直ちに止める |
| `odom` | 純正ファームウェアが推定した位置（推測航法） | MuJoCo の正解の位置を同じ 151 バイトの通知に詰める | SIM は滑りや積算誤差がなく、ずれない |
| `imu` | 実機のセンサー | MuJoCo の加速度計と角速度計 | 雑音、バイアス、取付誤差がない |
| `battery`、`sdk/raw`、`sdk/system`、`sdk/services` | 実測値 | 電池は簡易な負荷モデル。温度（45 ℃）、無線、シリアル通信、純正サービスの状態は固定値。CPU、メモリは PC の値 | 実機の変化を反映しない |
| `sdk/ack` | `s1_onboard` が純正のバスの応答を返す | 同じ `s1_onboard` の応答。SIM のバスは常に 0（受け付けた）を返す | 純正ファームウェアの拒否は再現しない |
| `sdk/auth/imu`、`sdk/auth/odom` | 配信（署名付き） | なし | 実機だけ。`relay_auth` は SIM で使えない |
| SIM だけのトピック | なし | `sim/state`、`sim/ack`、`sim/ball`、`camera/image_decoded` など（[06 の第 4 節](06-s1-topics.md)） | SIM だけ。実機用ビルドでは、SIM だけで届く信号を選んだアプリを拒否する（[Robot SDK](../Robot-SDK.md)） |
| 通信方式、Native、中継 | Zenoh か Native（`onboard_relay`、IPC グループ） | 常に Zenoh（`--target sil`） | Native アプリと中継は実機だけ |
| 物理とカメラの光学 | 実機 | MuJoCo の 2 ms 刻みのモデル。カメラの位置と向きは URDF の `camera_optical_link`（光軸は砲身より 2.38° 上）。`sim.camera` が `robot`（既定）で選択中の機体に校正値があれば、その K と D でレンズの歪みを付ける。なければ理想ピンホールで焦点距離 640 px（1280×720、水平画角 90°） | 物理パラメーターは実機で校正していない。根拠と仮定は [ROS 2 と SIM の README](../../../../sdk/robot/s1/ros2/README.md) にある |
| レンズの歪み | 実機のレンズのまま。`s1 calib on` の補正は H.264 の `camera/image_color` だけ | 歪みを付けるときは、`camera/image_raw`、`camera/gal_yuy2`、`camera/gal_gray`、`camera/image_yuy2`（アプリの `camera_yuy2`）が歪み、H.264 の映像は補正して符号化する | `sim.camera` が `pinhole`、`S1_SIM_LENS=pinhole`、校正値なしのときは、どの画像も歪みなし（[06 の第 4 節](06-s1-topics.md)） |
| 車輪の駆動 | 純正ファームウェアの制御 | 滑りのない理想的なメカナム車輪。車輪の指令が 200 ms 途切れると停止 | 床との滑り、モーターの応答は再現しない |
| ジンバル | 純正の制御。可動範囲はファームウェアが決める | 速度指令（最大 180°/s）を 300 ms 保持。左右 ±250°、上下 −20°〜+35° で止まる | ジンバルのモーター特性と実機の符号は未確認 |
| SIM ドライバーと診断 | `robomaster_driver` はない。`/diagnostics` はアプリが配信したものだけ | `robomaster_driver`（SIM だけのノード）が、監視、通信、ボタン、アプリとのつながり（`s1_app`、`s1_policy`、`s1_goal_policy` の名前のノードだけ）を `/diagnostics` に配信 | 実機でドライバーの診断を前提にしない |
| SIM だけの信号（`state` など） | なし。実機用ビルドは、`io.yaml` で SIM だけの信号（`state`、`chassis`、`speeds`、`camera`、`video`、`h264`、`audio`、`camera_decoded`、`cmd_wheels`、`led_effect`、`sound` など）を選んだアプリを生成の検査で拒否する | SIM のアダプター（`adapters.py`）が `s1/io/信号名` の JSON 文字列に変換して渡す | SIM で動いたアプリでも、これらを使うと実機用にビルドできない |
| SIM だけの指令の走行許可 | — | `cmd_wheels`（WheelSpeeds）、`leds/effect`、`cmd_sound`、`blaster_*` はドライバーが直接処理し、走行許可を確かめない | 常駐の SIM でも許可なしで動く（コードから読み取った動作で、実行しての確認はしていない） |

SIM のカメラの歪み（`sim.camera` が `robot` のとき）は、`camera/image_raw` だけでなく、アプリが受け取る `camera/gal_yuy2`、`camera/gal_gray`、`camera/image_yuy2` にもかかります（[06 の第 4 節](06-s1-topics.md)）。ボール追従の学習（[visual.py](../../../../sdk/training/ball-follow/visual.py)）は歪みのない理想ピンホールで画像を作るので、SIM のカメラと学習のカメラが一致するのは、`sim.camera` を `pinhole` にしたときか、選択中の機体に校正値がないときだけです。

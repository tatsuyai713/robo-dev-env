# 01　Microduck のシステム構成

この文書では、Microduck の開発環境が PC と機体のどこで何を動かし、データがどう流れるかを説明します。対象は、SDK で自作アプリや学習モデルを作る人と、構成を保守する人です。操作手順は [User 00](../../User/Microduck/00-start.md) から始まる章にあります。

## 01　全体構成と用語

Microduck の歩行は、純正 OS の `robotd`（機体のセンサーとサーボを扱う Rust 製の常駐プロセス）が制御します。この SDK は robotd を改造せず、その隣で `duck_bridge`（robotd の状態を ROS 2 互換のトピックに変換し、速度指令を安全規則つきで robotd に渡す C++ プロセス）を動かします。自作アプリは LWRCL（ROS 2 互換の軽量 C++ 通信ライブラリ）の Zenoh（Pub/Sub 通信方式）で duck_bridge とだけ通信します。

```text
アプリ → cmd_vel → duck_bridge → robotd → 歩行ポリシー → サーボ
アプリ ← odom    ← duck_bridge ← robotd ← センサー
                        ↓
                 Wi-Fi で PC に配信（表示・MCAP 記録）
```

| 要素 | 動く場所 | 役割 |
|---|---|---|
| robotd | 機体（SIM では PC のコンテナ） | センサー読出し、指令の調停、歩行モデルの推論、サーボ出力 |
| duck_bridge | robotd の隣 | 状態の配信、指令の検査と中継（[03 の 05 節](03-robotd-internals.md#05zenoh-に接続する二つの経路)） |
| 自作アプリ | robotd の隣（SIM は PC） | io.yaml で選んだトピックを読み、速度などを送る（[06](06-microduck-app.md)） |
| 開発 PC | ホストの Docker | ビルド、学習、SIM、表示、記録 |

- 指令を受け付けるのは、既定では機体の上のプロセスだけです。Wi-Fi の PC は状態を読めますが、指令は捨てられます（[03 の信頼モデル](03-robotd-internals.md#指令を受け付ける相手信頼モデル)）。
- 機体に何も置かずに見るだけなら、SSH で robotd のソケットを PC に転送し、PC 上の duck_bridge を読み取り専用で動かします（[04](04-robotd.md)）。
- 制御の組み方は 3 通りあります（robotd の上でアプリを動かす、robotd の歩行モデルを差し替える、LWRCL で関節を直接制御する）。比較は [05](05-microduck-control-workflows.md) にあります。

純正 OS の中身は [02](02-microduck-internals.md)、robotd と duck_bridge の通信仕様は [03](03-robotd-internals.md) で説明します。

## 02　開発 PC と機体の役割

制御ロジックを機体との通信から切り離しているので、同じ C++ ソースを PC の SIM と機体の両方で使えます。PC では robotd SIM（純正 robotd を `--sim` で動かし、MuJoCo の模擬機体につないだもの）がセンサーを再現します。共有するのはソースとデータ形式で、実行ファイルは CPU ごとに作ります。

開発者はブラウザで KDE（開発用のリモートデスクトップ）に接続して作業します。KDE のターミナルから起動したビルドや SIM は、ホストの Docker デーモンが実行します。KDE のコンテナは Docker ソケットとホストのホームを共有するので、デスクトップは信頼できる利用者だけに公開してください。

| 場所 | 管理する内容 | 主なパス |
|---|---|---|
| SDK | CLI（`duck`）、CMake 設定、機体別コード、学習 | `sdk/` |
| 開発環境 | コンテナ、通信設定、可視化、記録 | `dev-env/` |
| 自作プロジェクト | io.yaml、生成コード、自作コード、学習の設定 | `workspace/microduck/app/`、`workspace/microduck/training/` |
| 成果物 | ビルドキャッシュ、実行ファイル | `dev-env/artifacts/` |
| 結果 | 学習結果、MCAP 記録 | `workspace/microduck/results/` |

コマンドの実行場所（ホストの端末か KDE の端末か）と初回の準備は、[User 00](../../User/Microduck/00-start.md) と [User 01](../../User/Microduck/01-drive.md) を見てください。

## 03　同じソースから SIM 用と機体用をビルドする

| ビルド | コマンド | 実行ファイル | 通信 |
|---|---|---|---|
| SIM 用 | `duck project build 名前 --sim` | x86_64 の `simapp_名前` | LWRCL Zenoh |
| 機体用（既定） | `duck project build 名前` | aarch64 の `app_名前` | LWRCL Zenoh |
| 機体用 Native | `duck project build 名前 --backend native` | aarch64 の `app_名前` と `lib/onboard_relay` | LWRCL Native ＋機体内中継 |

- 通信に必要な型とヘッダーは、io.yaml に書いた入出力から生成します。学習済みモデルを使うアプリは、ONNX から onnx2c で生成した C の関数を組み込みます。生成ファイルの一覧は [06](06-microduck-app.md) にあります。
- Native の中継は io.yaml の `relay` で指定した信号だけを転送します。仕様は [機体プロファイルと共通 CLI](../Robot-SDK.md) にあります。
- `duck sim` と `duck project deploy --sim` は SIM 用を自分でビルドします。`duck project deploy`（機体）は機体用をビルドしてから配ります。

## 04　Yocto SDK と ARM64 実行イメージ

機体用のビルドには、GHCR で配布している 2 つのイメージを使います。SDK イメージは x86_64 上で ARM64 のコードを作り、実行イメージ（rootfs）はそのコードが必要とするローダーと共有ライブラリを持ちます。両方を同じタグで取得するので、ビルド時と実行時の依存関係が一致します。

![図1　コンテナレジストリから実行まで](figures/duck-images.svg)

- 既定のタグは `wrynose-642286e` です（`LWRCL_YOCTO_TAG` で変更）。取得したイメージの ID とダイジェストは `dev-env/artifacts/lwrcl-images.txt` に残ります。
- ARM64 の実行確認は QEMU（CPU は Cortex-A57）で行います。動的リンクと通信の初期化は PC で確かめられますが、実機のドライバー、センサーの応答時間、モーターの挙動は確かめられません。

取得の仕組み、CMake での使い方、通信方式ごとの制約は [11　lwrcl の Yocto SDK](11-lwrcl-yocto.md) にあります。イメージを作り直して公開する手順は [16　LWRCL のイメージ](../Environment/16-lwrcl-images.md) にあります。

## 05　センサーを読んでから指令を出すまで

1. robotd が 50 Hz でセンサーを読み、`robot.state` 通知を出します。
2. duck_bridge がそれを `microduck/odom`、`microduck/imu` などのトピックに変換して配信します。
3. 目標追従アプリでは、受信した位置と目標を io.yaml の順に並べてモデルに入れ、モデルが速度や頭の向きを計算します。メッセージを作るのは [推論 API](../Environment/17-policy-api.md) の `policy::step` です。
4. アプリが `microduck/cmd_vel` を送ると、duck_bridge が検査してから `robot.move` で robotd に渡します。

| duck_bridge の主な制限 | 値 |
|---|---|
| 速度・頭・口の適用範囲 | robotd が管理。SDK は上限を設定しない |
| 指令が途絶えたとき | 300 ms で速度 0 を 1 回送る（robotd 自身は 500 ms） |
| 状態が古いとき | 200 ms より新しい状態がない間は動作指令を転送しない |
| 持ち上げ・転倒・脱力 | その間は動作指令を転送しない。解除後 2 秒待ってから再開を許す |

robotd が実際に指令を適用したかは、`microduck/cmd_vel_applied` と `microduck/status` で確かめます。規則の全文は [03 の 07 節](03-robotd-internals.md#07duck_bridge-の安全規則) にあります。

## 06　学習と SIM の構成

| 段階 | 使うもの | 説明 |
|---|---|---|
| 目標追従モデルの学習 | `duck train`（MuJoCo、Isaac Lab、surrogate） | 純正の歩行ポリシーはそのまま使い、「どこへ歩くか」を学習する。手順は [User 02](../../User/Microduck/02-mujoco.md)、[User 03](../../User/Microduck/03-isaac.md) |
| 歩行モデルそのものの学習 | `duck stock train`（microduck_rl、GPU） | robotd の walk スロットに入れる ONNX を作る。構成は [08](08-microduck-robotd-workflow.md) |
| アプリの SIM | `duck sim`（robotd SIM） | MuJoCo の body_server、`robotd --sim`、duck_bridge、自作アプリを同時に動かす |

`duck sim` では、純正の指令調停、歩行ポリシー、duck_bridge の安全規則、生成した推論ノードを一緒に検証します。`duck train` の中で動くコンテナ、結果の検査と公開の仕組みは [12](12-microduck-training.md)、`duck sim` のプロセス構成と SIM と機体の違いは [04](04-robotd.md#duck-sim-のプロセス構成) にあります。各学習環境の物理モデルと周期は [強化学習](../Environment/06-learning.md) にあります。

## 07　ライブ表示と MCAP 記録

ライブ表示と記録は、同じトピックを別々に購読します。Lichtblick（ブラウザーで動く可視化ツール）は WebSocket で受け取った現在の状態を描画し、MCAP Navigator は保存済みの MCAP（ROS 2 の記録ファイル形式）を開きます。録画中もライブ表示を開けます。

![図2　観測ブリッジ・通信・記録の関係](figures/duck-data.svg)

トピック名の前には名前空間が付きます。robotd SIM は `/sim`、機体は `/duck_機体ID`（`/etc/machine-id` の先頭 12 桁）、SSH 転送で読む `robotd-live` は付きません。

| トピック（名前空間の下） | 型 | 内容 |
|---|---|---|
| `microduck/robot_state` | std_msgs/String | robotd の状態通知の params（JSON） |
| `microduck/joint_states`、`microduck/imu` | JointState、Imu | 関節角・速度・電流（A）、姿勢と角速度。加速度はない |
| `microduck/joint_targets`、`microduck/odom` | JointState、Odometry | robotd の目標関節角とオドメトリ |
| `microduck/status`、`microduck/cmd_vel_applied` | String、Twist | duck_bridge の状態 JSON と、robotd が適用した速度 |
| `microduck/cmd_vel`、`microduck/battery` | Twist、BatteryState | 速度指令と 1 Hz の電池状態 |
| `microduck/ground_truth`（SIM のみ） | PoseStamped | MuJoCo の真値。`microduck/base_pose`（推定）と比べる |

ROS のヘッダー時刻には、robotd がセンサーを読んだ時刻 `t_ns` を実時間に換算した値を入れます。換算できないときは受信時刻を使い、`status` の `bridge.stamp` が `receipt` になります。MCAP は rosbag2 が Zstd 圧縮で書きます（[mcap.yaml](../../../../dev-env/config/mcap.yaml)）。開発 PC の入口は、HTTPS 8080 が Lichtblick、8081 が MCAP Navigator、WSS 8765 がライブ接続です。Compose 内の Zenoh ルーターは TCP 7447 を使い、機体のネットワークには公開しません。

## 08　記録例　速度指令と IMU の関係

次の図は、直接 MuJoCo の SIL（robotd を使わず、SDK の Python ランタイムで MuJoCo を動かす経路。[10](10-microduck.md)）で取得した MCAP から描いたものです。上段は IMU の z 軸角速度、下段はアプリに送った前進速度の指令です。横軸は最初の IMU の記録時刻を 0 秒とした経過時間で、下段の点は受信記録を 1 件ずつ示します。

![図3　MCAP の記録から描いた角速度と前進指令](figures/duck-record.svg)

- 最初の速度指令は約 1.37 秒後に記録されています。指令は全 20 件とも 0.05 m/s です。
- ジャイロのピークは指令より前に現れているので、このピークを前進指令への応答とは解釈できません。
- この試験は出力を無効にした状態で受信経路を確かめたものです。指令を受信したことと機体が前進したことは、別々に確かめる必要があります。前進距離は、出力を有効にした SIL で `ground_truth` の前後の位置を比べて求めます。

| 記録条件 | 記録時間 | SDK 状態 | IMU | 速度指令 |
|---|---:|---:|---:|---:|
| 純正 robotd の SIL | 2.999 秒 | 150 | 151 | 記録なし |
| 直接 MuJoCo | 2.979 秒 | 150 | 150 | 記録なし |
| 直接 MuJoCo ＋指令入力 | 3.268 秒 | 150 | 150 | 20 |

表の値は、各セッションの metadata.yaml にある収録時間とメッセージ件数です。アプリとブリッジは購読の開始と終了の時刻がそれぞれ独立しているので、件数の差だけで欠落とは判定できません。図は表の 3 行目の記録から描いています。いずれも PC 上の SIL で収録したものです（収録日 2026-12-13）。

## 09　検証の段階

| 段階 | 確かめること | 確かめられないこと | 関連 |
|---|---|---|---|
| robotd SIM | 指令と真値の移動量、安全規則、生成した推論コード | 実機のセンサー、モーター、Wi-Fi の遅れ | [User 05](../../User/Microduck/05-sil.md) |
| 機体の代わりの環境 | arm64 の Debian 13 と systemd での配布、常駐、停止、指令の受け付け先 | 実機のボード、udev とグループの設定、実機の IMU とモーター | [User 09](../../User/Microduck/09-robot.md) |
| 実機 | サービスの状態、ログ、速度の適用、実際の移動 | （機体ごとに記録する） | [User 06](../../User/Microduck/06-deploy.md) |

機体の代わりの環境は、PC の上で qemu の arm64 ボード（Debian 13 と systemd）と robotd SIM を組み合わせたものです（[duck_standin.py](../../../../sdk/tools/duck_standin.py)）。名前付きプロジェクトの配布と常駐は、この環境で確かめています。実機での確認は機体ごとに記録してください。

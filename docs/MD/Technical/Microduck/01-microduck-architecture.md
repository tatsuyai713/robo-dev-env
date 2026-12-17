# 01　Microduck のシステム構成と通信

## 01　純正 OS に自作アプリを追加する構成

センサーの読み取りと歩行制御は、純正の robotd が担います。図の緑の領域が追加するアプリで、stock 版と lwrcl 版を用途に応じて選びます。

![機体外の PC、機体内 SDK、純正サービス間の接続](figures/architecture.svg)

robotd の状態を ROS 2 と Zenoh に出すのは C++ の duck_bridge です。機体上では `duck bridge deploy` で常駐させ、PC の `duck live` と `duck record` が Wi-Fi で受け取ります。ROS 2 ノードからの速度指令も duck_bridge が robotd の安全層に渡します。指令を受け付けるのは既定では機体の上のプロセスだけで、Wi-Fi の PC は状態を読むだけです（`--remote-commands` で配布すると PC からも受け付けます。暗号化と認証はありません。詳しくは [03 の信頼モデル](03-robotd-internals.md#指令を受け付ける相手信頼モデル)）。機体に何も置かずに見るだけなら、SSH で純正ソケットを PC に転送し、PC 上の duck_bridge を読み取り専用で動かします。

機体から配信するのは lwrcl 版で、Zenoh に接続します。stock 版は機体内で処理が完結します。純正 OS の詳細は [02](02-microduck-internals.md)、通信契約は [03](03-robotd-internals.md) で説明します。

名前付きプロジェクトの [一時実行と起動登録](06-microduck-app.md) は、SIM と実機の両方を対象にしています。実機への配布は、実機ではなく、PC の上の代わりの環境（qemu の arm64 ボードと robotd SIM。[User 09](../../User/Microduck/09-robot.md)）で確かめています。

## 02　開発 PC と実機の役割

同じ C++ プロジェクトを開発 PC と実機の両方で使えるように、制御ロジックを機体との通信から切り離しています。PC ではセンサーをシミュレーションで再現し、実機では機体上で動くアプリがセンサーを読みます。両者で共有するのはソースコードとデータの形式で、実行ファイルは CPU ごとに作ります。

![図1　開発 PC と実機をつなぐ構成](figures/duck-system.svg)

### 開発者の操作が届く先

開発者はブラウザで KDE に接続し、エディターでソースを変更します。KDE のターミナルからビルドを起動すると、実際に処理するのはホストの Docker デーモンです。ビルド用コンテナと SIL は KDE と並んで動き、終了したあともホストに成果物が残ります。この構成では Docker ソケットとホストのホームを共有するので、デスクトップは信頼できる利用者だけに公開してください。

| 場所 | 管理する内容 | 開発者が触るもの |
|---|---|---|
| ハードウェアと共通の SDK | CMake 設定、機体接続、実行コマンド | `sdk/` |
| 開発環境 | コンテナ、通信設定、可視化、記録 | `dev-env/` |
| 自作プロジェクト | 制御関数、通信処理、テスト | `samples/microduck-app/` から複製 |
| ホストの成果物 | ビルドキャッシュ、実行ファイル、MCAP | `dev-env/artifacts/` |

### 最初の一巡

> **以前の形式**　この章の `duck new`、`duck sil`、`duck deploy`、`duck check`、`duck run` は以前の形式の CMake アプリの手順です。新しく作るアプリは `duck project new 名前` で作ります（[クイックスタート](../../User/quickstart.md)）。

セットアップ済みのリポジトリ直下で、次のコマンドを実行します。初期設定では機体への出力が無効になっているので、確かめられるのは速度を計算して表示するところまでです。

```bash
duck new my_duck
./sdk/build my_duck --target sil
duck sil duck_node --backend robotd
```

このあとは、03〜04 でビルドと依存関係、05〜06 で制御とシミュレーション、07〜08 で観測と実測例、09 で実機への配布を扱います。

## 03　同じ CMake プロジェクトから三つの実行環境へ

ビルド時の `--target` で、CPU と依存ライブラリの組み合わせが決まります。純正機で動かす場合は `stock` を選びます。OS が Yocto で構築されていても、実機に lwrcl 一式が入っているとは限りません。

![図2　ターゲットごとのビルド経路](figures/duck-build.svg)

### 依存関係を CMake のターゲットにまとめる

`sdk/build` はプロジェクトのディレクトリを受け取り、ソースと SDK をコンテナ内の `/project` と `/sdk` に読み取り専用でマウントします。CMake は `RobotSDK_DIR=/sdk/cmake` から設定を読み込みます。次のコードは、テンプレートの依存関係を抜粋したものです。

```cmake
find_package(RobotSDK CONFIG REQUIRED)
target_link_libraries(duck_node PRIVATE behavior RobotSDK::microduck)
if(DUCK_MESSAGING AND TARGET RobotSDK::lwrcl)
  target_sources(duck_node PRIVATE src/transport.cpp)
  target_link_libraries(duck_node PRIVATE RobotSDK::lwrcl geometry_msgs)
else()
  target_sources(duck_node PRIVATE src/local.cpp)
endif()
```

`RobotSDK::microduck` は機体 API と JSON ヘッダーを提供します。`stock` では通信ミドルウェアをリンクせず、`local.cpp` がゼロ速度を返します。純正機だけで自律動作させる処理は `behavior.cpp` に実装します。同じ分岐を PC で試すには、`--target sil -- -DDUCK_MESSAGING=OFF` を指定します。

### ビルドの再利用と上書き

キャッシュキーはプロジェクトのパスとイメージ ID から作り、ビルド先は対象と通信方式で分けます。Ninja でビルドしたあと、sil では CTest に成功した場合にインストールします。出力先は対象ごとに分かれていて、同じ名前のアプリは上書きされます。並べて残しておきたい場合は、`-- -DDUCK_NAME=trial_a` のように名前を変えてください。CMake オプションもキャッシュに残ります。

インストール先は `dev-env/artifacts/bin/` 以下で、`yocto/x86_64/` が sil、`yocto/arm64/` が stock、`lwrcl/zenoh/` が yocto の既定値です。stock はディレクトリ名に yocto が入りますが、実際に選ぶのは GNU の静的リンク用ツールチェーンです。

実装は [sdk/tools/build-project](../../../../sdk/tools/build-project)、[RobotSDKConfig.cmake](../../../../sdk/cmake/RobotSDKConfig.cmake)、[CMakeLists.txt](../../../../samples/microduck-app/CMakeLists.txt) にあります。

## 04　GHCR の SDK と実行用 rootfs を使い分ける

SDK イメージは x86_64 上で ARM64 のコードを生成します。rootfs は ARM64 のファイルシステムで、そのコードが起動時に必要とするローダーと共有ライブラリを備えています。両方を同じリリースから取得すれば、ビルド時と実行時の依存関係を対応付けられます。

![図3　コンテナレジストリから実行まで](figures/duck-images.svg)

### セットアップで行う処理

```bash
./dev-env/scripts/run-dev lwrcl-yocto setup
./dev-env/scripts/run-dev lwrcl-yocto test
```

1. `ghcr.io/tatsuyai713/` から図の 2 イメージを Pull し、ダイジェストを `artifacts/lwrcl-images.txt` に残します。既定のタグは wrynose-10c7496 です。最新のイメージを使うときは、`LWRCL_YOCTO_TAG=latest` のように指定します。
2. C++ ヘッダーが足りない場合は、Zenoh C のバージョンが一致するかを検査したうえで補います。CDR はメッセージのバイト表現を決めるもので、スタンドアロン CDR がない場合は SDK 内の Cyclone DDS C++ ソースから ARM64 向けに生成します。
3. Yocto の環境設定が、クロスコンパイラと対象機用のヘッダー・ライブラリ群（sysroot）を CMake に渡します。通常のビルドでは、準備済みのイメージを再利用します。

### QEMU が検証する範囲

ARM64 の起動確認では、QEMU に Cortex-A57 を指定します。動的リンクや通信の初期化は PC 上で確かめられますが、物理センサーの応答時間、実機のドライバー、モーターの挙動は検証の範囲外です。

Cyclone DDS の場合は共有メモリを 512 MiB 確保し、同じコンテナの中で RouDi の準備が終わるのを待ちます。QEMU 上の制約があるため、この経路ではマルチキャストを無効にしています。Fast DDS と Zenoh では RouDi を起動しません。

### 通信方式と用途

ビルド時の `--backend` で、リンクする通信ライブラリが決まります。yocto では native、zenoh、cyclonedds、fastdds から選べます。実機に配布するときは、--transport で zenoh か native を指定します。

実装は [setup-lwrcl-yocto](../../../../dev-env/scripts/setup-lwrcl-yocto)、[LwrclYocto.Dockerfile](../../../../dev-env/containers/LwrclYocto.Dockerfile)、[run-lwrcl-yocto](../../../../dev-env/scripts/run-lwrcl-yocto) にあります。

## 05　センサーを読んでから指令を出すまで

`duck_node` のループは、機体の状態が届くたびに進みます。ソケット実装は 50 Hz で購読を要求します。ただし 20 ms は要求した周期であって、通信や推論を含む各処理の完了期限を保証するものではありません。

![図4　Zenoh を使う構成の 1 周期](figures/duck-cycle.svg)

| 処理 | 実装の役割と判断 |
|---|---|
| ① 機体入力 | `Body::read()` が次の状態を待つ。15 関節の角度とジャイロ 3 軸を取り出す。 |
| ②〜③ 通信 | `spin_some()` が受信処理を進め、状態全体を JSON で配信する。最後のコールバックから 250 ms 以上たつと要求速度をゼロにする。 |
| ④〜⑤ 制御 | `control()` が状態と指令の有限性を検査し、前後 ±0.10 m/s、左右 ±0.05 m/s、旋回 ±0.30 rad/s に制限する。 |
| ⑥ 出力 | `DUCK_COMMANDS=ON` のビルドだけが `Body::move()` を呼ぶ。標準の robotd 経路では歩行速度を渡し、各サーボの制御は robotd が担う。 |

### 指令が途絶えたときの注意

250 ms の判定が働くのは、状態を受信してループが回ったときです。状態の受信そのものが止まると、判定も止まります。ソケット実装の受信タイムアウトは 5 秒です。また、正常終了時に送るゼロ指令は、例外終了時には保証されません。自作ドライバーでは、通信断と異常終了を機体側でも検出して、指令を失効させる必要があります。

### 速度が表示されても機体が動かない場合

たとえば前進要求 0.15 m/s を受信し、状態が正常であれば、ログに出る vx は制限後の 0.10 m/s になります。この値は制御関数の戻り値で、実測した速度ではありません。出力を有効にするときは、まず SIL 専用のビルドで試してください。

```bash
./sdk/build my_duck --target sil -- -DDUCK_COMMANDS=ON -DDUCK_FRAMES=0
```

実装は [main.cpp](../../../../samples/microduck-app/src/main.cpp)、[transport.cpp](../../../../samples/microduck-app/src/transport.cpp)、[behavior.cpp](../../../../samples/microduck-app/src/behavior.cpp)、[client.hpp](../../../../sdk/robot/microduck/client.hpp) にあります。

## 06　純正制御を残す SIL と直接 MuJoCo の違い

SIL（Software-in-the-Loop）では、開発 PC 上のアプリがシミュレーターから状態を読み、計算した指令を返します。二つの経路は、どちらも同じ x86_64 実行ファイルを使います。図では、センサーの値が右から左へ、動作指令が左から右へ流れます。

![図5　二つの SIL 経路](figures/duck-sil.svg)

SIL 実行時の `--backend` で、センサーと指令の接続先が決まります。実機の check と run で同じオプションを使う場合は、robotd、jsonl、direct のいずれかを指定します。

### 純正制御の挙動を調べる

```bash
duck sil duck_node --backend robotd
```

セッションはまず MuJoCo の body_server を起動し、TCP 接続の準備ができるのを待ってから `robotd --sim` を起動します。専用ソケットの準備が終わると、シミュレーション内で動作を有効にします。アプリは JSON-RPC の `robot.subscribe` を送り、`robot.state` の通知を受け取ります。この経路では、純正の指令調停と推論を含めた動作を調べられます。

### 推論と物理モデルの挙動を調べる

```bash
duck sil duck_node --backend mujoco
```

`direct.py` は Unix ソケットを開き、1 行 1 JSON の購読要求を待ちます。そのうえで ONNX による推論と MuJoCo の物理ステップを進め、関節角、速度、姿勢、角速度を返します。指令が入力されたあと 0.5 秒以上更新がなければ、シミュレーターの側でも速度をゼロにします。この経路は、純正 robotd 固有の指令調停や保護処理を通りません。

### 独自機体へ移す場合の変更点

| 目的 | 置き換える部分 |
|---|---|
| 制御則だけを変える | `src/behavior.cpp` と `tests/behavior.cpp` を変更する。 |
| 独自サービスへ接続する | 実機で `--backend jsonl --socket /run/microduck.sock` を指定する。 |
| バスを直接扱う | `open_body()`、`read()`、`move()` を実装し、CMake の `DUCK_BODY_SOURCE` に指定する。バスの所有者は一つに限定する。 |

実装は [robotd.py](../../../../sdk/sim/microduck/robotd.py)、[direct.py](../../../../sdk/sim/microduck/direct.py)、[Body の定義](../../../../sdk/robot/microduck/body.hpp) にあります。

## 07　Zenoh のメッセージが画面と MCAP に届くまで

ライブ表示と記録は、同じトピックを別々に購読します。Lichtblick は WebSocket から受け取った現在の状態を描画し、MCAP Navigator は保存済みのファイルを開きます。録画中もライブ表示を開けます。

![図6　観測ブリッジ・通信・記録の関係](figures/duck-data.svg)

### 観測トピックと用途

| トピック（/microduck 以下） | 型 | 何を確かめるか |
|---|---|---|
| `sdk/cmd_vel` | geometry_msgs/Twist | アプリに届く前の速度要求。制限後の出力とは別。 |
| `sdk/state` | std_msgs/String | アプリが読み、配信した状態 JSON。 |
| `robot_state` | std_msgs/String | duck_bridge が受け取った状態 JSON。 |
| `joint_states`、`imu` | JointState、Imu | 関節名と角度、姿勢、角速度。effort は電流 A。加速度はこの経路では未提供。 |
| `joint_targets`、`odom` | JointState、Odometry | robotd の目標関節角とオドメトリ。 |
| `status`、`cmd_vel_applied` | String、Twist | 姿勢・安全状態の JSON と、robotd が適用した速度。 |
| `cmd_vel`、`battery` | Twist、BatteryState | duck_bridge への速度指令と、1 Hz の電池状態。 |
| `base_pose`、`sim/ground_truth` | PoseStamped | 推定姿勢とシミュレーターの姿勢を比較する。 |

### 観測時刻と記録時刻

duck_bridge は、robotd がセンサーを読んだ時刻 `t_ns` を実時間に換算して ROS のヘッダーに入れます。換算できないときは受信時刻を使い、`status` の `bridge.stamp` が `receipt` になります。元の `t_ns` は状態 JSON に残ります。全トピックと安全規則は [03 の 05 節](03-robotd-internals.md#05zenoh-に接続する二つの経路) にあります。MCAP の書き込みには rosbag2 と Zstd 圧縮を使います。入力と出力の遅延を調べるときは、それぞれの時刻が何を基準にしているかと、同じフレームどうしを比べているかを確かめてください。

開発 PC の既定の入口は、HTTPS の 8080 番が Lichtblick、8081 番が Navigator、WSS の 8765 番がライブ接続です。Compose 内の Zenoh ルーターは TCP 7447 番を使い、既定では機体のネットワークに公開しません。

切り分けの例を一つ挙げます。IMU が更新されているのに `sdk/state` が現れない場合、ブリッジから観測経路までは動いています。この場合は、アプリの起動ログ、通信設定、`DUCK_MESSAGING` の値を調べます。なお、local.cpp を選んだビルドは状態を配信しません。

実装は [duck_bridge](../../../../sdk/robot/microduck/bridge/bridge.cpp)、[表示用メッシュ bridge.py](../../../../sdk/robot/microduck/bridge.py)、[robotd_session.py](../../../../sdk/tools/robotd_session.py)、[MCAP 設定](../../../../dev-env/config/mcap.yaml) にあります。

## 08　記録例から速度指令と IMU の関係を読む

次の図は、直接 MuJoCo の SIL で取得した MCAP から描いたものです。上段は IMU の z 軸角速度、下段はアプリに送った前進速度の指令です。横軸は最初の IMU の記録時刻を 0 秒とした経過時間で、下段の点は受信記録を 1 件ずつ示しています。

![図7　MCAP の記録から描いた角速度と前進指令](figures/duck-record.svg)

### この記録から分かること

最初の速度指令は約 1.37 秒後に記録されています。指令は全 20 件とも 0.05 m/s です。ジャイロのピークは指令より前に現れているので、このピークを前進指令への応答とは解釈できません。最初の点より前の区間には、指令の記録がありません。

速度要求を受信したことと、機体が前進したことは、別々に確かめる必要があります。この試験は、出力が無効な状態で受信経路を検証したものです。前進距離を測るには、出力を有効にした SIL で `sim/ground_truth` の前後の位置を比べます。z 軸角速度だけからは、前進距離を求められません。

| 記録条件 | 記録時間 | SDK 状態 | IMU | 速度指令 |
|---|---:|---:|---:|---:|
| 純正 robotd の SIL | 2.999 秒 | 150 | 151 | 記録なし |
| 直接 MuJoCo | 2.979 秒 | 150 | 150 | 記録なし |
| 直接 MuJoCo ＋指令入力 | 3.268 秒 | 150 | 150 | 20 |

表の値は、各セッションの metadata.yaml にある収録時間とメッセージ件数です。アプリとブリッジは購読の開始時刻と終了時刻がそれぞれ独立しているので、件数の差だけで欠落とは判定できません。

図は、表の 3 行目（直接 MuJoCo ＋指令入力）の記録から描いています。図と表の記録は、いずれも PC 上の SIL で収録したものです（収録日 2026-12-13）。

## 09　実機に転送する前後で何を確認するか

純正機向けの `stock` では、静的 ARM64 実行ファイルを作ります。独自構成の `yocto` では、対象機の共有ライブラリを使います。転送コマンドの既定は stock で、yocto への転送は Zenoh 版が対象です。二つの配置先は独立しています。

![図8　転送・検査・実行を分けた手順](figures/duck-deploy.svg)

### 純正機の例

```bash
target=user@192.0.2.10
./sdk/build my_duck --target stock
duck deploy duck_node "$target" --target stock
duck check duck_node "$target" --target stock
duck run duck_node "$target" --target stock
```

ユーザー名とアドレスは実機に合わせてください。SSH は登録済みのホスト鍵を検証し、非対話の公開鍵認証で接続します。コマンドは、機体の CPU が aarch64 であることと、転送したファイルが手元のビルドと一致することを調べます。run は標準出力と終了コードを端末に返します。

| 確認点 | stock | yocto ＋ Zenoh |
|---|---|---|
| 配置先 | `~/.microduck/bin/` | `~/.microduck/zenoh/bin/` |
| 主な前提 | 純正 robotd のソケット利用権限 | 互換 ABI、lwrcl と zenohc、選択した機体接続先 |
| 実機での確認 | IMU・関節値、終了動作 | 左記に加え、通信相手との送受信、指令途絶時の挙動 |

### 検証済みの範囲

CTest、両 SIL、MCAP 記録、ARM64 エミュレーションと模擬ソケットを用いた SSH 転送・起動は、PC 上で確認済みです。実機固有のセンサー、サーボ、周期精度と機体上の権限は未確認です。check が調べるのはソケットがあるかどうかまでで、センサーが正常かどうかは run の出力で判断します。

詳しい手順は [実機接続と独自ドライバー](06-microduck-app.md)、[GHCR と Yocto](11-lwrcl-yocto.md)、[配布スクリプト](../../../../sdk/microduck) を見てください。

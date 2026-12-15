# 01　Microduck｜全体構成と通信境界

## 01　純正 OS に自作アプリを追加する構成

純正の robotd がセンサーの読み取りと歩行制御を担います。緑の領域は追加アプリです。stock 版と lwrcl 版は用途に応じて選びます。

![機体外の PC、機体内 SDK、純正サービス間の接続](figures/architecture.svg)

**PC からの観測**　SSH で純正ソケットを PC に転送すると、PC の Python ブリッジから robotd を直接購読できます。この経路には機体上の自作アプリは不要です。

**機体からの配信**　lwrcl 版が Zenoh に接続します。stock 版は機体内で処理を完結します。純正 OS の詳細は [02](02-microduck-internals.md)、通信契約は [03](03-robotd-internals.md) で説明します。

## 02　開発 PC と実機の役割

同じ C++ プロジェクトを開発 PC と実機で使うために、制御ロジックを機体との通信から切り離す。PC ではセンサーをシミュレーションで再現し、実機では機体上で動くアプリがセンサーを読む。両者で共有するものはソースコードとデータの形式で、CPU ごとに実行ファイルを作る。

![図1　開発 PC と実機をつなぐ構成](figures/duck-system.svg)

### 開発者の操作が届く先

ブラウザーで KDE に接続し、エディターでソースを変更する。KDE の端末から起動したビルドはホストの Docker デーモンが処理する。ビルド用コンテナと SIL は KDE と並んで動き、終了後もホストに成果物が残る。Docker ソケットとホストのホームを共有するため、信頼できる利用者だけにデスクトップを公開する。

| 場所 | 管理する内容 | 開発者が触るもの |
|---|---|---|
| ハードウェアと共通の SDK | CMake 設定、機体接続、実行コマンド | `sdk/` |
| 開発環境 | コンテナ、通信設定、可視化、記録 | `dev-env/` |
| 自作プロジェクト | 制御関数、通信処理、テスト | `samples/microduck-app/` から複製 |
| ホストの成果物 | ビルドキャッシュ、実行ファイル、MCAP | `dev-env/artifacts/` |

### 最初の一巡

セットアップ済みのリポジトリ直下で実行する。初期設定では速度を計算して表示するところまでを確認できる。機体への出力は無効になっている。

```bash
./sdk/microduck new my_duck
./sdk/build my_duck --target sil
./sdk/microduck sil duck_node --backend robotd
```

**読み進め方**　02〜03 はビルドと依存関係、04〜05 は制御とシミュレーション、06〜07 は観測と実測例、08 は実機への配布を扱う。

## 03　同じ CMake プロジェクトから三つの実行環境へ

ビルド時の `--target` は CPU と依存ライブラリの組み合わせを決める。純正機で動かす場合は `stock` を選ぶ。OS が Yocto で構築されていても、実機に lwrcl 一式が入っているとは限らない。

![図2　ターゲットごとのビルド経路](figures/duck-build.svg)

### 依存関係を CMake のターゲットにまとめる

`sdk/build` はプロジェクトのディレクトリを受け取り、コンテナ内の `/project` と `/sdk` にソースと SDK を読み取り専用でマウントする。CMake は `RobotSDK_DIR=/sdk/cmake` から設定を読み込む。次はテンプレートの依存関係を抜粋したもの。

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

`RobotSDK::microduck` は機体 API と JSON ヘッダーを提供する。`stock` では通信ミドルウェアをリンクせず、`local.cpp` はゼロ速度を返す。純正機単独での自律動作は `behavior.cpp` に実装する。PC で同じ分岐を試すには `--target sil -- -DDUCK_MESSAGING=OFF` を指定する。

### ビルドの再利用と上書き

プロジェクトのパスとイメージ ID からキャッシュキーを作り、対象と通信方式でビルド先を分ける。Ninja の後、sil では CTest に成功するとインストールする。出力先は対象別で、同名のアプリは上書きされる。並べて保管する場合は `-- -DDUCK_NAME=trial_a` のように名前を変える。CMake オプションもキャッシュされる。

**インストール先**　`dev-env/artifacts/bin/` 以下の `yocto/x86_64/` が sil、`yocto/arm64/` が stock、`lwrcl/zenoh/` が yocto の既定値。ディレクトリ名に yocto が入る stock の場合も、実際に選ぶのは GNU の静的リンク用ツールチェーンである。

実装　[sdk/tools/build-project](../../../../../sdk/tools/build-project) ・ [RobotSDKConfig.cmake](../../../../../sdk/cmake/RobotSDKConfig.cmake) ・ [CMakeLists.txt](../../../../../samples/microduck-app/CMakeLists.txt)

## 04　GHCR の SDK と実行用 rootfs を使い分ける

SDK イメージは x86_64 上で ARM64 のコードを生成する。rootfs は、そのコードが起動時に必要とするローダーと共有ライブラリを備えた ARM64 のファイルシステムである。両方を同じリリースから取得すると、ビルド時と実行時の依存関係を対応付けられる。

![図3　コンテナレジストリから実行まで](figures/duck-images.svg)

### セットアップで行う処理

```bash
./dev-env/scripts/run-dev lwrcl-yocto setup
./dev-env/scripts/run-dev lwrcl-yocto test
```

1. `ghcr.io/tatsuyai713/` から図の 2 イメージを Pull し、ダイジェストを `artifacts/lwrcl-images.txt` に残す。既定のタグは latest。版を固定する例は `LWRCL_YOCTO_TAG=wrynose-10c7496`。
2. C++ ヘッダーが不足する場合は Zenoh C のバージョン一致を検査して補完する。CDR はメッセージのバイト表現を決める。スタンドアロン CDR がない場合は SDK 内の Cyclone DDS C++ ソースから ARM64 向けに生成する。
3. Yocto の環境設定が CMake にクロスコンパイラと対象機用のヘッダー・ライブラリ群（sysroot）を渡す。通常のビルドでは準備済みイメージを再利用する。

### QEMU が検証する範囲

ARM64 の起動確認では QEMU に Cortex-A57 を指定する。動的リンクや通信の初期化を PC 上で確認できる。物理センサーの応答時間、実機のドライバー、モーターの挙動は検証範囲外となる。

Cyclone DDS の場合は共有メモリを 512 MiB 確保し、同一コンテナで RouDi の準備完了を待つ。QEMU 上の制約からこの経路ではマルチキャストを無効化する。Fast DDS と Zenoh は RouDi を起動しない。

### 通信方式を選ぶ場面

ビルド時の `--backend` はリンクする通信ライブラリを決める。yocto では native、zenoh、cyclonedds、fastdds を選べる。実機配布では --transport で zenoh または native を指定する。

実装　[setup-lwrcl-yocto](../../../../scripts/setup-lwrcl-yocto) ・ [LwrclYocto.Dockerfile](../../../../containers/LwrclYocto.Dockerfile) ・ [run-lwrcl-yocto](../../../../scripts/run-lwrcl-yocto)

## 05　センサーを読んでから指令を出すまで

`duck_node` のループは機体の状態が届くたびに進む。ソケット実装は 50 Hz で購読を要求する。20 ms は要求した周期であり、通信や推論を含む各処理の完了期限を保証するものではない。

![図4　Zenoh を使う構成の 1 周期](figures/duck-cycle.svg)

| 処理 | 実装の役割と判断 |
|---|---|
| ① 機体入力 | `Body::read()` が次の状態を待つ。15 関節の角度とジャイロ 3 軸を取り出す。 |
| ②〜③ 通信 | `spin_some()` が受信処理を進め、状態全体を JSON で配信する。最後のコールバックから 250 ms 以上たつと要求速度をゼロにする。 |
| ④〜⑤ 制御 | `control()` が状態と指令の有限性を検査し、前後 ±0.10 m/s、左右 ±0.05 m/s、旋回 ±0.30 rad/s に制限する。 |
| ⑥ 出力 | `DUCK_COMMANDS=ON` のビルドだけが `Body::move()` を呼ぶ。標準の robotd 経路では歩行速度を渡し、各サーボの制御は robotd が担う。 |

### 指令が途絶えたときの注意

250 ms の判定は、状態を受信してループが回ったときに働く。状態受信そのものが止まると判定も止まる。ソケット実装の受信タイムアウトは 5 秒。正常終了時のゼロ指令は例外終了時には保証されない。自作ドライバーでは通信断と異常終了を機体側でも検出し、指令を失効させる必要がある。

### 速度が表示されても機体が動かない場合

たとえば前進要求 0.15 m/s を受信し、状態が正常なら、ログに出る vx は制限後の 0.10 m/s になる。これは制御関数の戻り値であり、実測速度ではない。出力の有効化は、まず SIL 専用のビルドで確認する。

```bash
./sdk/build my_duck --target sil -- -DDUCK_COMMANDS=ON -DDUCK_FRAMES=0
```

実装　[main.cpp](../../../../../samples/microduck-app/src/main.cpp) ・ [transport.cpp](../../../../../samples/microduck-app/src/transport.cpp) ・ [behavior.cpp](../../../../../samples/microduck-app/src/behavior.cpp) ・ [client.hpp](../../../../../sdk/robot/microduck/client.hpp)

## 06　純正制御を残す SIL と直接 MuJoCo の違い

SIL（Software-in-the-Loop）では開発 PC 上のアプリがシミュレーターから状態を読み、計算した指令を返す。両経路は同じ x86_64 実行ファイルを使う。センサーの値は右から左へ、動作指令は左から右へ流れる。

![図5　二つの SIL 経路](figures/duck-sil.svg)

SIL 実行時の `--backend` はセンサーと指令の接続先を決める。実機の check と run で同じオプションを使う場合は、robotd、jsonl、direct のいずれかを指定する。

### 純正制御の挙動を調べる

```bash
./sdk/microduck sil duck_node --backend robotd
```

セッションが MuJoCo の body_server を起動し、TCP 接続の準備を待って `robotd --sim` を起動する。専用ソケットの準備後にシミュレーション内で動作を有効化する。アプリは JSON-RPC の `robot.subscribe` を送り、`robot.state` の通知を受け取る。純正の指令調停と推論を含む動作を確認できる。

### 推論と物理モデルの挙動を調べる

```bash
./sdk/microduck sil duck_node --backend mujoco
```

`direct.py` が Unix ソケットを開き、1 行 1 JSON の購読要求を待つ。ONNX による推論と MuJoCo の物理ステップを進め、関節角・速度・姿勢・角速度を返す。指令入力後に 0.5 秒以上更新がなければシミュレーターも速度をゼロにする。純正 robotd 固有の指令調停や保護処理は通らない。

### 独自機体へ移す場合の変更点

| 目的 | 置き換える部分 |
|---|---|
| 制御則だけを変える | `src/behavior.cpp` と `tests/behavior.cpp` を変更する。 |
| 独自サービスへ接続する | 実機で `--backend jsonl --socket /run/microduck.sock` を指定する。 |
| バスを直接扱う | `open_body()`、`read()`、`move()` を実装し、CMake の `DUCK_BODY_SOURCE` に指定する。バスの所有者は一つに限定する。 |

実装　[robotd.py](../../../../../sdk/sim/microduck/robotd.py) ・ [direct.py](../../../../../sdk/sim/microduck/direct.py) ・ [Body の定義](../../../../../sdk/robot/microduck/body.hpp)

## 07　Zenoh のメッセージが画面と MCAP に届くまで

ライブ表示と記録は同じトピックを別々に購読する。Lichtblick は WebSocket から現在の状態を描画し、MCAP Navigator は保存済みファイルを開く。録画を終了するまでライブ表示を待つ必要はない。

![図6　観測ブリッジ・通信・記録の関係](figures/duck-data.svg)

### トピックをどのように読み分けるか

| トピック（/microduck 以下） | 型 | 何を確かめるか |
|---|---|---|
| `sdk/cmd_vel` | geometry_msgs/Twist | アプリに届く前の速度要求。制限後の出力とは別。 |
| `sdk/state` | std_msgs/String | アプリが読み、配信した状態 JSON。 |
| `robot_state` | std_msgs/String | 観測ブリッジが受け取った状態 JSON。 |
| `joint_states`、`imu` | JointState、Imu | 関節名と角度、姿勢、角速度。加速度はこの経路では未提供。 |
| `base_pose`、`sim/ground_truth` | PoseStamped | 推定姿勢とシミュレーターの姿勢を比較する。 |

### 観測時刻と記録時刻

ブリッジはホストで状態を受け取った時刻を ROS のヘッダーに入れる。元の `t_ns` は状態 JSON に残る。MCAP 書き込みには rosbag2 と Zstd 圧縮を使う。入力と出力の遅延を調べるときは、各時刻の基準と、同じフレームを比較しているかを確認する。

開発 PC の既定の入口は HTTPS の 8080 番が Lichtblick、8081 番が Navigator、WSS の 8765 番がライブ接続。Compose 内の Zenoh ルーターは TCP 7447 番を使用し、既定では機体のネットワークに公開しない。

**切り分けの例**　IMU が更新され、`sdk/state` が現れない場合は、ブリッジから観測経路までは動作している。次にアプリの起動ログ、通信設定、`DUCK_MESSAGING` の値を確認する。local.cpp を選んだビルドは状態を配信しない。

実装　[bridge.py](../../../../../sdk/robot/microduck/bridge.py) ・ [robotd_session.py](../../../../../sdk/tools/robotd_session.py) ・ [MCAP 設定](../../../../config/mcap.yaml)

## 08　記録例から速度指令と IMU の関係を読む

直接 MuJoCo の SIL で取得した MCAP を読み出した。上段は IMU の z 軸角速度、下段はアプリに送った前進速度の指令。横軸は最初の IMU の記録時刻を 0 秒とした経過時間で、下段の点は 1 件ずつの受信記録を示す。

![図7　MCAP の記録から描いた角速度と前進指令](figures/duck-record.svg)

### この記録から分かること

最初の速度指令は約 1.37 秒後に記録された。指令は全 20 件とも 0.05 m/s。ジャイロのピークは指令より前に現れており、このピークを前進指令への応答とは解釈できない。最初の点より前の区間は指令の記録がない。

**速度要求の受信と、機体が前進したことは別々に確認する。** この試験は出力が無効な状態で受信経路を検証した。前進距離を測るには、出力を有効化した SIL で `sim/ground_truth` の前後の位置を比較する。z 軸角速度だけから前進距離は求められない。

| 記録条件 | 記録時間 | SDK 状態 | IMU | 速度指令 |
|---|---:|---:|---:|---:|
| 純正 robotd の SIL | 2.999 秒 | 150 | 151 | 記録なし |
| 直接 MuJoCo | 2.979 秒 | 150 | 150 | 記録なし |
| 直接 MuJoCo ＋指令入力 | 3.268 秒 | 150 | 150 | 20 |

表は各セッションの metadata.yaml にある収録時間とメッセージ件数。アプリとブリッジの購読開始・終了時刻は独立している。件数差だけで欠落とは判定できない。

出典　2026-12-13 のローカル記録。図は `mujoco-sil-20261213-060839-473881`、表の上 2 行は `robotd-sil-20261213-060727-123400` と `mujoco-sil-20261213-060640-255961`。

## 09　実機に転送する前後で何を確認するか

純正機向けの `stock` は静的 ARM64 実行ファイルを作る。独自構成の `yocto` は対象機の共有ライブラリを使う。転送コマンドの既定は stock。yocto への転送は Zenoh 版を対象とする。二つの配置先は独立している。

![図8　転送・検査・実行を分けた手順](figures/duck-deploy.svg)

### 純正機の例

```bash
target=user@192.0.2.10
./sdk/build my_duck --target stock
./sdk/microduck deploy duck_node "$target" --target stock
./sdk/microduck check duck_node "$target" --target stock
./sdk/microduck run duck_node "$target" --target stock
```

ユーザー名とアドレスは実機に合わせる。SSH は登録済みのホスト鍵を検証し、非対話の公開鍵認証で接続する。機体の CPU が aarch64 であることと、転送したファイルが手元のビルドと一致することを確認する。run は標準出力と終了コードを端末に返す。

| 確認点 | stock | yocto ＋ Zenoh |
|---|---|---|
| 配置先 | `~/.microduck/bin/` | `~/.microduck/zenoh/bin/` |
| 主な前提 | 純正 robotd のソケット利用権限 | 互換 ABI、lwrcl と zenohc、選択した機体接続先 |
| 実機での確認 | IMU・関節値、終了動作 | 左記に加え、通信相手との送受信、指令途絶時の挙動 |

### 検証済みの範囲

PC 上で CTest、両 SIL、MCAP 記録、ARM64 エミュレーションと模擬ソケットを用いた SSH 転送・起動を確認した。実機固有のセンサー、サーボ、周期精度と機体上の権限は未確認。check はソケットの存在を調べる段階で、センサーの正常性は run の出力で判断する。

詳しい手順　[実機接続と独自ドライバー](06-microduck-app.md) ・ [GHCR と Yocto](11-lwrcl-yocto.md) ・ [配布スクリプト](../../../../../sdk/microduck)

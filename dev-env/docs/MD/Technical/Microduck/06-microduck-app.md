# 06　Microduck の CMake アプリ開発

[Microduck の制御方式を選ぶ　robotd による計測 ／ LWRCL による独自制御](05-microduck-control-workflows.md)

**robotd の通信・サーボ・IMU・Zenoh 接続**　[図解と仕様](03-robotd-internals.md) ｜ [PDF](../../../PDF/Technical/Microduck/03-robotd-internals.pdf)

リポジトリ直下で実行します。KDE の端末では `./sdk/` を `/sdk/` に読み替え、プロジェクトを `~/host_home/repos/my_duck` や `/host/shared/my_duck` に置きます。KDE とホストで同じソースを編集できます。

## 1. プロジェクトを作成する

```bash
./sdk/microduck new my_duck
./sdk/build my_duck --target sil
./sdk/microduck sil duck_node --backend robotd
```

[テンプレート](../../../../../samples/microduck-app)を新しいディレクトリに複製します。既存ディレクトリは上書きしません。既定では 50 Hz で 150 フレームを読み、25 フレームごとに関節数、角速度と指令値を表示します。アプリから速度指令は送りません。

| 対象 | 実行環境 | 出力先（dev-env/artifacts/bin/ 以下） |
|---|---|---|
| `sil`（既定） | x86_64、CTest、Zenoh＋lwrcl、MuJoCo | `yocto/x86_64/duck_node` |
| `stock` | 純正の ARM64 Linux と robotd。C++ ランタイムを静的リンク | `yocto/arm64/duck_node` |
| `yocto` | GHCR の ARM64 rootfs または互換ライブラリを導入した実機 | `lwrcl/zenoh/duck_node` |

ビルドはプロジェクト、イメージ、対象、通信方式ごとに CMake と Ninja のキャッシュを分けます。出力名が同じ場合は最後にインストールしたものを使用します。複数のアプリを保管するには各対象で `-- -DDUCK_NAME=my_duck` を指定します。CMake オプションは再設定するまでキャッシュされます。

## 2. 制御と通信を変更して SIL で確認する

```mermaid
flowchart LR
  sensors["純正 robotd / 自前ドライバー / MuJoCo"] --> body["body.cpp"]
  body --> state["State・15 関節と IMU"]
  state --> behavior["behavior.cpp"]
  state --> tx["transport.cpp"]
  tx -->|"/microduck/sdk/state"| zenoh["Zenoh + lwrcl"]
  zenoh -->|"/microduck/sdk/cmd_vel"| tx
  tx --> behavior
  behavior -->|DUCK_COMMANDS| body
  zenoh --> log["ROS 2 ・ MCAP ・ Lichtblick"]
```

- `src/behavior.cpp` の `control()` に状態に応じた処理を書き、`tests/behavior.cpp` に判定条件を追加します。`sil` ビルドは CTest 成功後にインストールします。
- `src/transport.cpp` は `std_msgs/msg/String` で状態 JSON を配信し、`geometry_msgs/msg/Twist` で速度を受信します。250 ms 更新されない指令はゼロになります。アプリの MCAP 記録先は `dev-env/artifacts/*-sil-日時/` です。
- `src/local.cpp` は純正環境の通信層です。純正に近い条件を PC で試すには `./sdk/build my_duck --target sil -- -DDUCK_MESSAGING=OFF` を使います。Zenoh の復帰には ON を指定します。
- `src/body.cpp` は純正の `/run/robotd.sock` または自前の Unix ソケットに接続します。受信処理、制御、通信は別ファイルです。`DUCK_FRAMES=0` で連続実行できます。

Robot Control Center の **Microduck App SIL** からもアプリ名とシミュレーション方式を選べます。KDE 起動時は Lichtblick を開きます。純正デーモンを通さず MuJoCo と ONNX に直接接続する場合は次を実行します。

```bash
./sdk/microduck sil duck_node --backend mujoco
```

速度指令の適用を試すときは SIL だけを `-- -DDUCK_COMMANDS=ON -DDUCK_FRAMES=0` でビルドします。純正サービスの有効化やモーターの初期化は実機用アプリでは行いません。初回は出力を無効にしたまま確認してください。

## 3. 純正ファームウェアのまま実機で動かす

```bash
target=user@192.0.2.10
./sdk/build my_duck --target stock
./sdk/microduck deploy duck_node "$target" --target stock
./sdk/microduck check duck_node "$target" --target stock
./sdk/microduck run duck_node "$target" --target stock
```

ユーザー名と IP は実機に合わせます。実機には SSH 公開鍵認証、確認済みのホスト鍵、書き込みと実行が可能なホーム、POSIX シェル、mktemp、sha256sum、robotd ソケットの利用権限が必要です。ホストの `~/.ssh/id_ed25519` と `~/.ssh/known_hosts` を転送コンテナに読み取り専用で渡します。変更時は `MICRODUCK_KEY`、`MICRODUCK_KNOWN_HOSTS` にホスト上の絶対パス、`MICRODUCK_PORT` に SSH ポートを指定します。非対話認証なので鍵のパスフレーズ入力はできません。

stock は ARM64 と静的リンクを検査し、転送した一時ファイルの SHA-256 が一致した場合にだけ `~/.microduck/bin/duck_node` を更新します。check はローカル成果物との一致、実行権限とソケットの存在を検査します。run は再度照合してフォアグラウンドで起動し、標準出力と終了コードを返します。OS や純正サービスの置き換えは行いません。

## 4. 独自の Zenoh＋lwrcl 構成を使う

```bash
./sdk/build my_duck --target yocto
./dev-env/scripts/run-dev lwrcl-yocto zenoh duck_node --self-test
./sdk/microduck deploy duck_node "$target" --target yocto
./sdk/microduck check duck_node "$target" --target yocto --backend jsonl
./sdk/microduck run duck_node "$target" --target yocto --backend jsonl --router tcp/192.0.2.20:7447
```

`--self-test` は ARM64 コンテナ内で通信を初期化し、実機接続前に終了します。転送先は `~/.microduck/zenoh/bin/` です。対象機に [互換の Yocto ランタイム](11-lwrcl-yocto.md)が必要です。ルーターは機体から到達できるアドレスを指定します。開発用 Compose のルーターは既定で外部公開していません。

機体側の構成に合わせて次のいずれかを選択します。

- **純正サービスと連携**する場合は check と run で `--backend robotd` を指定します。
- **自前サービスと連携**する場合は `--backend jsonl --socket /run/microduck.sock` を指定します。[直接 MuJoCo の実装](../../../../../sdk/sim/microduck/direct.py)と同じ Unix ストリーム上の 1 行 1 JSON です。`{"method":"subscribe","params":{"hz":50}}` に対し、[関節順序](../../../../../sdk/robot/microduck/robotd.py)に沿った `joints` と `imu.gyro` を送ります。指令は `{"method":"move","params":{"vx":0,"vy":0,"vyaw":0}}` で、単位は m/s、m/s、rad/s です。
- **デバイスを直接扱う**場合は [Body](../../../../../sdk/robot/microduck/body.hpp) の `read()`、`move()` と `open_body()` を実装します。`./sdk/build my_duck --target yocto -- -DDUCK_BODY_SOURCE=src/my_body.cpp` で組み込み、check と run には `--backend direct` を指定します。これはソケット確認を省く指定です。機種別バスドライバーは利用者が用意します。モーターのバス所有者を一つに限定し、指令上限、途絶・異常時の停止をドライバー側でも実装してください。

## 5. 同一機体内で Native を使う

```bash
./sdk/build my_duck --target sil --backend native -- -DDUCK_NAME=duck_native
./sdk/microduck sil duck_native --backend mujoco --steps 50
./sdk/build my_duck --target yocto --backend native -- -DDUCK_NAME=duck_native
./dev-env/scripts/run-dev lwrcl-yocto native duck_native --self-test
./sdk/microduck deploy duck_native "$target" --target yocto --transport native
./sdk/microduck check duck_native "$target" --target yocto --transport native --backend robotd
./sdk/microduck run duck_native "$target" --target yocto --transport native --backend robotd
```

転送先は `~/.microduck/native/bin/` です。機体側に [Yocto Native ランタイム（/opt/native-libs）](11-lwrcl-yocto.md) が必要です。Native では `--router` を指定できません。SIL の機体状態は従来どおり記録できます。Native のアプリ内トピックは ROS 2 の MCAP 記録や Lichtblick には直接流れません。

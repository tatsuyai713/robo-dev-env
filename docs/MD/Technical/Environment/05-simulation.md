# 05　SIL、デスクトップ、MCAP

[Microduck アプリの SIL と実機転送](../Microduck/06-microduck-app.md)

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../Microduck/04-robotd.md)

## SIM のプロセス構成（両機種の概要）

`s1 sim` と `duck sim` は、どちらもアプリを `--target sil`（PC の x86_64）でビルドし、仮想機体と同じ ROS 2 の名前空間 `/sim` で動かして、MCAP に記録します。アプリのソースは実機用と同じで、名前空間は起動側が環境変数（S1 は `S1_NAMESPACE`、Microduck は `DUCK_NAMESPACE`）で渡します。次の 2 つの図は、どのコンテナで何が動くかの概要です。機種ごとの詳細は、S1 は [S1 のシステム構成と通信](../RoboMaster-S1/01-s1-architecture.md)、Microduck は [robotd の起動と観測](../Microduck/04-robotd.md) と [CMake アプリ開発](../Microduck/06-microduck-app.md) にあります。

S1 の SIM：

```mermaid
flowchart TD
  CLI["s1 sim、s1 project start --sim"]
  Build["ビルド用コンテナ（--target sil）"]
  Drv["S1 の SIM ドライバー（MuJoCo と s1_ros2）"]
  App["S1 のアプリ（/sim）"]
  Router["Zenoh ルーター"]
  View["s1-foxglove と Lichtblick"]
  Rec[("results と recordings")]
  CLI --> Build
  CLI --> Drv
  CLI --> App
  App <-->|"/sim の Zenoh"| Drv
  Drv --- Router
  Router --- View
  CLI --> Rec
```

Microduck の SIM：

```mermaid
flowchart TD
  CLI["duck sim"]
  Build["ビルド用コンテナ（--target sil）"]
  subgraph Rd["robotd コンテナ"]
    App["アプリ simapp_名前（/sim）"]
    Bridge["duck_bridge"]
    Body["MuJoCo の機体と robotd --sim"]
  end
  Router["Zenoh ルーター"]
  View["duck-foxglove と Lichtblick"]
  Rec[("results と recordings")]
  CLI --> Build
  CLI -->|"docker exec"| App
  App <-->|"/sim/microduck/..."| Bridge
  Bridge <-->|"robotd のソケット"| Body
  Bridge --- Router
  Router --- View
  CLI --> Rec
```

S1 の CLI、SIM ドライバー、アプリは desktop コンテナ（KDE の端末）の中で動きます。ビルド用コンテナは `robot-dev-lwrcl-native:local` です。同じコンテナの中の Zenoh は共有メモリを使います。

- S1 の常駐 SIM（`s1 project deploy --sim` と `start --sim`）は、1 つの SIM ドライバーを登録済みのアプリで共有し、desktop コンテナがプロセスを持ちます（[s1_sim_units.py](../../../../sdk/tools/s1_sim_units.py) の `require_desktop`、`driver`）。時間を区切った `s1 sim アプリ名` は、実行のたびに自分の SIM ドライバーを起動します（[s1_session.py](../../../../sdk/tools/s1_session.py) の `start_sim`）。
- Microduck のアプリは robotd コンテナの中で動き、PID もそのコンテナが持ちます（[duck_sim_units.py](../../../../sdk/tools/duck_sim_units.py)）。

### 2 つの機種の SIM は `/sim` を共有する

S1 と Microduck の SIM は、どちらも同じ Zenoh ルーターにつながり、どちらも `/sim` の名前空間を使います。同時に動かすと、同じトピック名に 2 つの SIM が配信します。たとえば `/sim/clock` は、S1 の SIM（[bridge.py](../../../../sdk/robot/s1/ros2/s1_ros2/s1_ros2/bridge.py) の `clock`）と Microduck の robotd SIM（[robotd_session.py](../../../../sdk/tools/robotd_session.py) の `clock`）の両方が配信し、記録と Lichtblick には相手のトピックも入ります。同時に動かさないでください。相手の SIM を見つけると警告を出すのは、`duck sim`（[robot_config.py](../../../../sdk/tools/robot_config.py) の `simulate`）、S1 の学習パッケージの `s1 sim`（同じ `simulate` を通るもの）、`s1`／`duck` の `record`・`live --sim` です（[observe.py](../../../../sdk/observation/observe.py) の `other_sim_warning`）。警告だけで実行は止めず、見つけられないこともあります。io.yaml のアプリを動かす `s1 sim PROJECT`（`s1_session.py`・`s1_once.py`）は確かめません。

S1 の中でも、常駐 SIM と時間を区切った `s1 sim` は、どちらも `dev-env/artifacts/.s1-sim.lock` を共有ロック（`LOCK_SH`）で取るので、互いを止めません。両方を同時に動かすと、名前空間 `/sim` の SIM ドライバーが 2 つ動きますが、Zenoh のグラフは別です。常駐 SIM は共有のルーターにつながり、`s1 sim` は実行ごとに自分の `s1-foxglove` コンテナ（中にルーターを持つ）を起動して、そのポートにだけつなぎます（[s1-lichtblick](../../../../sdk/tools/s1-lichtblick) の `bridge`、`live_session`）。このため、設定上はトピックが混ざらず、`s1 sim` の記録に常駐アプリの出力は入りません。`s1 sim` も起動時にこの説明を表示します（[s1_once.py](../../../../sdk/tools/s1_once.py) の `SHARED`）。共有するのは CPU と GPU なので、両方が動く間はどちらも周期が遅れることがあります。実行中に 2 つのグラフが分かれていることを確かめる自動試験はありません。排他ロック（`LOCK_EX`）を取るのは、SIM の状態を消す操作（`s1_sim_units.py` の `reset`）だけです。

### 端末の出力と全部の出力のファイル

- `s1 sim` は、SIM ドライバー、記録、Lichtblick の中継の出力を、実行ごとのフォルダ `workspace/s1/results/sessions/名前/sim-日時/sim.log` に保存し、端末にはアプリと CLI の行だけを出します。最初にファイルの場所を表示します。失敗したときは、`sim.log` の最後の 30 行を端末に出します。`--verbose`（環境変数 `S1_VERBOSE=1`）では全部を端末に出し、`sim.log` は作りません（[s1_session.py](../../../../sdk/tools/s1_session.py) の `quiet`）。
- `duck sim APP` は、全部の出力を `workspace/microduck/results/sessions/APP/sim-日時.log` に保存します。端末に出すのは、CLI の日本語の行、アプリのログ（`[app_名前]`）、エラー、既知の定常的なもの以外の WARN、結果の 1 行（MCAP の場所）です。失敗したときはログの最後を端末に出します。`--verbose` は io.yaml から作ったアプリだけで使え、全部を端末に出します（[duck_sim_output.py](../../../../sdk/tools/duck_sim_output.py)、[duck_project.py](../../../../sdk/tools/duck_project.py) の `simulate`）。MCAP ができなかったときは、終了コード 1 で終わります。
- 記録に入るトピックの範囲は [S1 のトピック: 記録するトピック](../RoboMaster-S1/06-s1-topics.md#記録するトピック) にまとめています。

### S1 の常駐 SIM の走行許可

常駐 SIM は、`s1 project start NAME --sim` で起動したアプリの車輪とジンバルの指令を実行します。`s1 teleop --sim` のセッションが開いている間は、そのセッションの指令だけを実行します。セッションは `dev-env/artifacts/s1-sim-services/leases/PID` をロックして 0.1 秒ごとに時刻を書き直し、SIM はロックされていて 0.4 秒以内に更新されたファイルがある間をセッションとして扱います。仕組みの詳細は [S1 の構成: 走行許可とソフトウェア停止](../RoboMaster-S1/01-s1-architecture.md#06走行許可とソフトウェア停止) を参照してください。

## 機種別の SIL

- Microduck のビルド済みアプリを選ぶには、KDE の **Robot Control Center → Microduck → App SIL** を開きます。[SIL での動作確認](../../User/Microduck/05-sil.md)
- RoboMaster S1 で SIM を起動して収録するには、**RoboMaster S1 → S1 SIM + Record MCAP** を選びます。Ctrl+C で収録を終了します。[S1 の操作と観測](../RoboMaster-S1/05-s1-lichtblick.md)

## lwrcl と ROS 2 の疎通

```bash
./scripts/workspace --profile lwrcl up -d --build lwrcl
./scripts/workspace logs -f lwrcl
# 別の端末
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 topic echo --once /sil/lwrcl_status std_msgs/msg/String
```

KDE のターミナルから診断ノードを起動する場合は、`./scripts/run-lwrcl-diagnostic` を使います。
lwrcl と ROS 2 は、起動時に同じ router と ROS ドメインを使います。`lwrcl` のプロファイルでは、Zenoh、CDR、lwrcl をソースから構築します。

## Lichtblick で SIL をライブ観測

デスクトップの機種別フォルダで **Microduck Live** または **S1 Live** を開きます。SIM のトピックは `/sim` 配下にあります。Microduck の関節状態は `/sim/microduck/joint_states`、S1 の位置と速度は `/sim/odom` で確認できます。

## Lichtblick で MCAP を閲覧

[MCAP Navigator](https://127.0.0.1:8081/) の左ペインから、保存済みの `.mcap` を選びます。ライブ画面を開いたままでも使えます。mcap-navigator に見えるのは、作業領域の `workspace/s1/` と `workspace/microduck/`、リポジトリの `samples/` だけで、どれも読み取り専用です（コンテナ内では `/bags/workspace/s1`、`/bags/workspace/microduck`、`/bags/samples`）。`dev-env/artifacts/` と、ペアリングの鍵がある `workspace/settings/` はマウントしていません。別のポートを使うときは、`.env` の `LICHTBLICK_PORT` と `MCAP_NAVIGATOR_PORT` を変更します。ストレージの追加は [MCAP Navigator で記録を見る](07-mcap-navigator.md) を見てください。

## KDE / Selkies GUI

```bash
./scripts/run-dev setup
./scripts/run-dev gui
```

ブラウザで [KDE デスクトップ](https://127.0.0.1:6443/) を開き、ホストのユーザー名と、セットアップのときに入力したパスワードでログインします。HTTPS には開発用 CA が署名した証明書を使います。機種ごとの起動手順はこの章の冒頭を参照してください。

[Webtop の公開ベースイメージ](../../../../dev-env/containers/webtop/README.md) に開発用の設定を追加します。ROS 2 と開発ツールは、ローカルのユーザー Dockerfile が同じイメージに導入し、あわせて KDE のアプリメニューに `Robot Development Terminal`、`Microduck SIL` を追加します。Compose の開発用 Zenoh router は内部ネットワークを使い、GUI、Lichtblick、Foxglove はホストの loopback に公開されます。

`dev-env/` 全体（`artifacts/` を含む）と作業領域 `workspace/` をマウントするのは、dev、desktop、s1-sim、robotd などの開発系のサービスです。lichtblick は `artifacts/` をマウントせず、表示に使う S1 のモデル（`artifacts/s1-lichtblick/model`）と Microduck の URDF とメッシュだけを読み取り専用で見ています。Isaac Lab の `isaac` コンテナは `artifacts/isaac/` だけを `/workspace/isaaclab/logs` としてマウントし、`sdk/sim/learning` などを読み取り専用で見ます（[compose.yaml](../../../../dev-env/compose.yaml)）。Isaac Lab の GPU コンテナは、ホストから `scripts/isaac` で実行します。

### KDE の画面配信と NVENC

Linux では、初回の `./scripts/run-dev setup` が NVIDIA Container Toolkit と NVIDIA ドライバーの DRM レンダーノードを検出し、[Desktop 用 Compose 設定](../../../../dev-env/compose.desktop-nvidia.yaml) を選びます。KDE イメージを作ったあとには、同じ GPU 設定の一時コンテナで、H.264 を 1440×900、30 フレーム実際にエンコードして試します。ヘッドレス専用のセットアップは、この対象に入りません。通常の `gui` は再ビルドも試験も行わず、自動選択したエンコーダーを初回から使って配信します。また、Xvfb 上の KWin の画面合成を止めて、透過やウィンドウのアニメーションによる CPU 負荷を抑えています。

```bash
# 初回テストだけを再実行
./scripts/workspace check-encoder
# KDE にブラウザで接続してから実際の配信方式を確認
./scripts/workspace logs --no-color desktop | grep 'Stream settings active' | tail -1
```

配信ログに `Encoder: NVENC` と出ていれば、NVENC が有効になっています。NVIDIA のデバイスがない場合は、CPU の x264 を使います。NVENC を検出したのに圧縮試験に失敗した場合は、セットアップがエラーで終了します。自動判定に任せず自分で指定するときは、ホストで `export ROBOT_DESKTOP_ENCODER=software` または `export ROBOT_DESKTOP_ENCODER=nvenc` を設定してから、セットアップと起動を行ってください。後者を指定すると、NVIDIA のデバイスが見つからない場合に停止します。`unset ROBOT_DESKTOP_ENCODER` で自動判定に戻ります。設定を変えると Desktop コンテナが作り直されるので、先に作業を保存しておいてください。

### Chrome の WebGL

ホストの Docker が NVIDIA GPU を CDI または NVIDIA ランタイムとして公開している場合、`scripts/workspace` は `compose.browser-nvidia.yaml` を追加します。このときブラウザは ANGLE と Vulkan で WebGL を処理し、仮想 X11 への合成は CPU が受け持ちます。KDE 全体や MuJoCo のネイティブウィンドウを GPU で動かす設定とは別のものです。

KDE で Microduck の 3D パネルを開いた状態で、ホストの `dev-env` から `./scripts/check-browser-gpu` を実行すると、Chrome の GPU プロセスと NVIDIA デバイスの接続、GPU 全体の使用状況が分かります。GPU を明示的に指定するには `ROBOT_BROWSER_GPU=nvidia ./scripts/run-dev gui`、ソフトウェア描画にするには `ROBOT_BROWSER_GPU=software ./scripts/run-dev gui` で起動します。切り替えるとブラウザが作り直されるので、作業を保存してから実行してください。

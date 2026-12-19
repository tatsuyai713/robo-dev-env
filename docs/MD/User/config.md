# 機種別の設定と学習パッケージ

KDE の開発端末または [VS Code の統合ターミナル](../../../dev-env/VSCode-WSL.md) で実行します。

## 設定を確認・変更する

```bash
duck config
s1 config
duck config set sim.live true
s1 config set train.seed 42
s1 config get train.seed
s1 config reset train.seed
duck config reset
```

一覧の * が保存済みの設定です。`reset KEY` は指定項目だけ、`reset` はその機種の全項目を初期化します。`config path` でファイルの場所を表示できます。保存先は `/robo-dev-env/workspace/settings/duck.json` と `s1.json` です。WSL とコンテナは同じファイルを読みます。

| キー | 初期値 | 用途 |
|---|---|---|
| lwrcl.backend | zenoh | 機体の build と deploy で使用する通信方式。zenoh はアプリが機体の Zenoh で直接通信、native は機体内の共有メモリで通信（io.yaml に relay による中継か runtime の ipc_group、またはその両方を書く）。コマンドの --backend が優先。詳細は [共通 CLI](../Technical/Robot-SDK.md) を参照 |
| sim.engine | mujoco | 名前を指定した SIM に mujoco または isaac を使う。Microduck の io.yaml から作ったアプリ（`duck project new 名前` と `--from`）は duck_bridge が robotd につながるので robotd SIM（MuJoCo）だけで動きます。isaac を保存していると、`duck sim` はその旨を表示して MuJoCo で動かします。`--engine isaac` はエラーになります |
| sim.live | false | true で Lichtblick を開く。false でも MCAP は保存 |
| sim.camera | robot | S1 の SIM カメラ。robot は選択中の機体の [レンズの測定値](RoboMaster-S1/01-drive.md) で歪ませる。pinhole は歪みなし |
| train.engine | mujoco | S1 は mujoco、isaac、planar。PPO・SAC・BC は isaac、mujoco。Microduck は mujoco、isaac、surrogate（robotd SIM に合わせた近似モデル） |
| train.seed | 43 | 目標追従の乱数シード。0 から 4294967295 |
| train.physics_generations | 3 | S1 だけ。train.py に `run.physics_generations` として渡る、物理シミュレーターで仕上げる世代数。1 から 10000。Microduck にはありません（下の説明） |
| train.parallel | S1 は 16、Microduck は 384 | 学習で同時に進める車体の数（`run.envs()`）。S1 は mujoco と isaac で 1 から 4096、planar で 1 から 1048576。Microduck は 1 から 8192。 |
| train.device | auto | S1 の学習で計算に使う装置。auto、cpu、gpu（NVIDIA GPU）のどれか。auto はエンジンと並列数を目安に装置を選びます。S1 では、PyTorch から CUDA を使えるとき、planar で並列数 16384 以上なら GPU、それ以外は CPU です（s1-sim イメージの PyTorch が CPU 版のときは、`S1_SIM_TORCH=cu128` で作り直す方法を表示します）。gpu のときは、Isaac の物理計算と train.py のモデルの計算を GPU で行います。GPU が使えない環境では自動で CPU に切り替わります。MuJoCo の物理計算は常に CPU です。選んだ装置と理由は `s1 train` が表示します。Microduck の io.yaml から作った学習でも同じキーを使います。auto は、Isaac では CUDA が使えるとき、MuJoCo で並列数 128 以上、surrogate で 8192 以上のとき GPU を選びます（auto で GPU を選んだときも、NumPy を使う 8192 匹未満の surrogate は CPU で計算します）。Microduck の MuJoCo は GPU では mujoco_warp で全部の機体をまとめて計算します。選んだ装置は manifest.json の `device` と `device_reason` に残ります。WSL2 の上の Docker で GPU を見つけられるか（auto と gpu の判定）は試していません |
| sim.backend | robotd | Microduck の MuJoCo 接続。robotd または直接接続の mujoco |

優先順位は **その回のオプション → 保存した設定 → パッケージの training.json → 初期値** です。たとえば `s1 sim smooth-01 --engine mujoco --no-live` は設定を変えずに実行できます。設定は次回の `train` と `sim` から有効です。デモや実機の設定には影響しません。SIM は /sim 名前空間を使います。

どちらの機種も、学習用プロジェクトの training.json には、このほかに合格基準 `pass` を書けます（例 S1 は `"pass": {"min": {"successes": 60}}`、Microduck は `"pass": {"min": {"success_rate": 0.9}}`）。`pass` はプロジェクトごとの設定で、オプションと保存した設定にはありません。学習後の `evaluate()` の成績が基準を満たさないと、`s1 train` と `duck train` はエラーで終わり、その学習結果は `名前.failed-日時` に移ります。そこからは推論アプリを作れません（`--from` が断ります）。書き方は学習用プロジェクトの README.md にあります。

S1 の目標点サンプルで CEM の物理環境での世代数は `physics_generations` で指定します。PPO・SAC・BC の反復数は `training.json` の `iterations` または `--iterations` で指定します。

## 名前を付けて学習し、動かす

```bash
duck project new walk01 --training --example goal
duck train walk01
duck project new walkapp01 --from walk01
duck sim walkapp01 --x 1.0 --y 0.5 --live

s1 project new goal01 --training --example goal
s1 train goal01
s1 project new drive01 --from goal01
s1 sim drive01 --live
```

推論アプリは学習結果から作成します。[入出力 YAML](signals.md) でモデルとトピックの対応を確認できます。作成済みの名前は `duck project list` と `s1 project list` で調べられます。

S1 の組み込み往復パッケージは `s1 train smooth-01` のあと `s1 sim smooth-01` で動きます。学習は MuJoCo と固定条件を使い、train.* は適用しません。有効な学習結果がある場合は再利用します。別名で学習する場合は、先に `s1 project new smooth-02 --training --from smooth-01` を実行します。

## Isaac Sim を選ぶ

[Microduck の準備と USD 変換](Microduck/03-isaac.md) または [S1 の準備](RoboMaster-S1/04-isaac.md) を済ませます。NVIDIA の利用条件に同意している場合のみ、実行するコマンドに ACCEPT_EULA=Y を付けてください。SDK の設定には同意を保存しません。

```bash
duck project new physxgoal --training --example goal
ACCEPT_EULA=Y duck train physxgoal --engine isaac --parallel 64
s1 config set sim.engine isaac
ACCEPT_EULA=Y s1 sim smooth-01

s1 config reset sim.engine
```

Microduck の学習では USD の関節と接地を PhysX で計算し、歩行用 ONNX と接続します。生成した C++ アプリの SIM は MuJoCo を使います。

- S1 の SIM（`s1 sim --engine isaac`）は PhysX で車体の平面並進を計算し、車輪、旋回、壁との接触、センサーと映像には MuJoCo を併用します。MuJoCo の依存パッケージも必要です。
- S1 の再生はヘッドレスの Isaac Lab を使います。映像や信号の確認には `--live` を指定します。
- S1 と Microduck の PPO は Isaac Lab または MuJoCo で学習します。[PPO の設定と評価](../Technical/Isaac-PPO.md) を参照してください。

## SIM 時刻で推論する

LWRCL 推論テンプレートでは、MuJoCo と Isaac のどちらでも物理ステップの時刻を `/sim/clock` に配信します。S1 と Microduck の robotd 接続では LWRCL がこのトピックを購読します。Microduck の直接接続では受信順によるずれを防ぐため、状態に含まれる同じ時刻を LWRCL に渡します。グローバルな `/clock` は使いません。追加設定は不要です。

- S1 は SIM 時刻で 50 ms ごとに推論します。SIM 時刻が止まると推論タイマーも止まります。実行後の report.json では、seconds が実時間、sim_seconds が SIM 内の経過時間です。往復パッケージの速度曲線にも SIM 時刻を使います。

- io.yaml から作ったアプリは、`duck sim 名前 --x X --y Y` で立ち上がってから目標を配信し、`--seconds` の間動かします。判定には MuJoCo の真値を使い、終了時に目標から 0.25 m 以内で、転んでいなければ成功（`GOAL REPORT` の `"success": true`）です。途中で 0.25 m 以内に入っても、終了時に離れていれば失敗です。0.25 m は、学習のサンプル（train.py の `SUCCESS`）と同じ値です。`--until-reached [HOLD]` を付けると、0.25 m 以内に HOLD 秒（既定 3 秒）続けていた時点で、`--seconds` を待たずに終えます（その時点で成功と判定し、`.goal.json` の `ended_early` が true になります）。
- 機器との通信監視、処理のタイムアウト、実機は実時間を使います。長い停止では監視が試験を終了する場合があります。MCAP の記録時刻はホスト時刻です。物理時間は記録された `/sim/clock` で確認します。

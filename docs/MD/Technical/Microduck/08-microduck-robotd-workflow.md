# 08　robotd を使った歩行モデルの評価

学習した歩行モデルどうしの違いを測るために、純正の制御プログラム robotd と機体の設定は固定しておきます。モデルを交換しても、センサーの読出し、起立、関節目標の出力、転倒時の処理は robotd が受け持ちます。学習から実機までの各段階は `duck stock` にまとめてあり、どの段階も upstream の道具（microduck_rl の学習器と書き出し処理、robotd、robotctl、scripts/dev-push.sh）をそのまま呼び出します。手順だけを知りたい場合は [ユーザーガイド 08](../../User/Microduck/08-stock.md) を見てください。

## 制御と計測のアーキテクチャ

![図1　緑が機体を動かす経路、青が計測経路。下の矢印は SIL でだけ取得できる真値です。](figures/a-loop.svg)

この図では、robotd が直前の機体状態から次の目標角を計算し、計測側はその結果を購読します。シミュレーションでは、robotd が推定した移動量と、MuJoCo が持っている実際の移動量を別々に記録できるので、推定がどれだけずれているかを調べられます。

| 手元にあるもの | 開始位置 | 得られるもの |
|---|---|---|
| 学習タスク名だけ | A1 `duck stock train` | チェックポイント、学習ログ、manifest.json |
| チェックポイント | A2 `duck stock export` | 正規化を含み、robotd の規則で検査済みの ONNX |
| 歩行用 ONNX | A3 `duck stock sim` | robotd SIM の MCAP と判定 JSON |
| robotd の MCAP | A4 | 関節・姿勢・動作周期の比較 |
| 検証済みモデルと実機 | A5 `duck stock deploy` | 実機のスロットへの導入と復旧 |
| 変更した robotd | A6 `duck stock push` | 開発ボードへのデーモン全体の導入 |

## システム構成とファイルの置き場所

![図2　上段で作った ONNX を中段の SIL で評価し、実機の観測は下段の経路で行います。](figures/a-system.svg)

| 場所 | プロセスと役割 | 読み書きするデータ |
|---|---|---|
| 開発 PC・GPU | `microduck-train` コンテナ（`robot-dev-microduck:cuda12.9`）で mjlab の PPO 学習と書き出し | `workspace/microduck/results/stock/NAME/` の logs、model_N.pt、NAME.onnx |
| robotd コンテナ | upstream の body_server（MuJoCo）と robotd `--sim` が TCP で接続。状態は Unix ソケットで購読 | 試行ごとの robotd.toml、機体状態、真値 |
| 実機 Linux | 純正 robotd が機体バスを所有。robotctl で設定を変更 | /run/robotd.sock、`~/policies/`、/var/lib/robot/robotd.toml |
| 観測 PC | ROS 2 Jazzy、Zenoh、rosbag2、Lichtblick | MCAP、判定 JSON |

学習の作業ディレクトリは `workspace/microduck/results/stock/NAME/` です。upstream の学習器は作業ディレクトリの下に `logs/rsl_rl/<実験名>/<日時>_NAME/` を作るので、`dev-env/vendor/` は変更しません。

| ファイル | 内容 |
|---|---|
| `manifest.json` | タスク、upstream のコミット（microduck_rl、microduck）、イメージ ID、実行ごとの引数、GPU 名、学習器が報告した装置、GPU メモリの最大値、経過時間、報酬の推移の要約 |
| `train.log` ／ `progress.csv` | 学習器の出力そのまま ／ 反復ごとの報酬、エピソード長、steps/s、反復時間 |
| `NAME.onnx` ／ `export.json` | 書き出した ONNX ／ 形、layout、mouth、元のチェックポイントと SHA-256 |
| `sims/sim-*.json` | SIM2SIM の判定（受け入れ、転倒、指令距離と真値の距離、MCAP の場所） |
| `deploys/*.json` | 実機に入れたファイル、SHA-256、入れる前後のスロットの状態 |

`duck` はホストの端末でも KDE の端末でも動きます。KDE の中から実行したときは、Compose に渡すホスト側のパスを `ROBOT_HOST_WORKSPACE` から求めます。

## A1. 学習する

```bash
duck stock setup
duck stock tasks
duck stock train walk01 --task Mjlab-Velocity-Flat-MicroDuck --envs 64 --iterations 5
```

`setup` はイメージを作り、`uv sync --locked` で microduck_rl の `uv.lock` どおりの環境（mjlab 1.3.0、warp-lang 1.12.0、torch 2.9.1）を `dev-env/artifacts/microduck-training-env` に用意します。`train` が実際に実行するのは次のコマンドで、manifest.json の `command` にも残ります。

```bash
uv run --project /robo-dev-env/dev-env/vendor/microduck_rl --locked train Mjlab-Velocity-Flat-MicroDuck \
  --env.scene.num-envs 64 --agent.max-iterations 5 --agent.seed 42 --agent.run-name walk01 \
  --agent.logger tensorboard --agent.save-interval 1
```

`WANDB_MODE=offline` を設定し、記録は TensorBoard 形式にするので、W&B のアカウントは要りません（`--wandb` で W&B 形式も選べます）。Warp のカーネルは `dev-env/artifacts/microduck-training-cache/warp` に保存され、2 回目からはコンパイルを省きます。Warp が保存するのは PTX で、GPU 用の機械語への変換は CUDA ドライバーがプロセスの起動ごとに行います。その結果を `dev-env/artifacts/microduck-training-cache/cuda`（`CUDA_CACHE_PATH`、上限 1 GiB）に残すので、2 回目からは変換も省きます（`duck train` の MuJoCo の GPU で、起動から最初の 1 周期までが 7.6 秒から 2.8 秒になりました。キャッシュは約 60 MB です）。`--resume` は同じ名前の最新チェックポイントを `--agent.resume True --agent.load-run … --agent.load-checkpoint …` で読み込みます。`--device cpu` は `CUDA_VISIBLE_DEVICES=` と `--gpu-ids None` を渡します。この PC では 8 環境・1 反復で約 72 steps/s（1 反復 2.6 s）で、動作確認にしか使えない速さです。

GPU で動いていることは、学習器自身の `[INFO] Training with: device=cuda:0` と Warp の `"cuda:0" : "NVIDIA RTX A2000 Laptop GPU"` の行で確かめます。どちらも manifest.json の `device_reported` と `gpu` に記録されます。GPU メモリは、学習コンテナのプロセスについて nvidia-smi が報告する値を 3 秒ごとに読んだ最大値です。

### この PC での実測

RTX A2000 Laptop（8 GB、そのうち約 4.3 GB は他の作業が使用中）で、`Mjlab-Velocity-Flat-MicroDuck` を 15 反復ずつ実行した値です（`duck stock train bench-N --envs N --iterations 15`）。1 反復は 24 ステップ × 並列環境数です。steps/s と 1 反復の時間は、初回の反復を除いた中央値です。

| 並列環境数 | GPU メモリの最大値 | 1 反復 | steps/s | 15 反復の経過時間（起動を含む） |
|---:|---:|---:|---:|---:|
| 64 | 0.33 GB | 0.89 s | 1,720 | 42 s（5 反復） |
| 256 | 0.50 GB | 1.10 s | 5,620 | 63 s |
| 1024 | 1.07 GB | 1.99 s | 12,380 | 83 s |
| 2048 | 1.89 GB | 2.81 s | 17,480 | 96 s |

長めの学習として、2048 環境で 500 反復を実行しました（`duck stock train walk-long --task Mjlab-Velocity-Flat-MicroDuck --envs 2048 --iterations 500 --save-every 50`）。経過時間は 1,563 秒（約 26 分）、steps/s の中央値は 15,755、1 反復の中央値は 3.12 秒、GPU メモリの最大値は 1.89 GB でした。他の作業と GPU を共有していたため、1 反復は 2.4〜4.1 秒の間で変動しています。報酬とエピソード長（最大 1,000 ステップ = 20 秒）は次のように伸びました。

| 反復 | 0 | 50 | 100 | 150 | 200 | 300 | 400 | 499 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 平均報酬 | −0.05 | 3.56 | 17.95 | 65.17 | 75.45 | 93.10 | 99.46 | 103.93 |
| 平均エピソード長 | 24 | 59 | 239 | 753 | 787 | 867 | 894 | 919 |

報酬は 350 反復あたりから伸びが鈍っています。upstream の既定の反復上限は 50,000 で、これは学習のごく初期にあたります。

## A2. ONNX に書き出して検査する

```bash
duck stock export walk01
duck stock check walk01
```

`export` は upstream の [scripts/export.py](../../../../dev-env/vendor/microduck_rl/scripts/export.py) を `--checkpoint-file`（ローカルのチェックポイント）で呼び出します。W&B の実行パスは使いません。正規化は [export.py](../../../../dev-env/vendor/microduck_rl/src/mjlab_microduck/export.py) が ONNX グラフに組み込むので、推論時にもう一度正規化してはいけません。メタデータには `task_id`、`layout`、`mouth`（既定 `robot`）、`checkpoint`、`checkpoint_sha256` が入ります。

書き出した後、`duck stock check` と同じ検査を Python の標準ライブラリだけで行います（ONNX の protobuf を直接読みます）。規則は robotd の [policy.rs](../../../../dev-env/vendor/microduck/duck-control/src/policy.rs) の `open()` と同じです。

| 検査 | 受け入れる条件 |
|---|---|
| 入力 | `obs` が float32 の `[1 または可変, 61 または 65]` |
| 入出力の数 | 1/1（順伝播）、または `obs/h_in/c_in → actions/h_out/c_out`（再帰） |
| 形の組 | 61→14（legacy）か 65→15（mouth-v1）。65→14 のような組合せは拒否 |
| `layout` | ないか、形から決まる名前と一致 |
| `mouth` | ないか `robot` か `policy`。`policy` は 65→15 だけ |

| 形式 | 観測 → 行動 | 口の扱い |
|---|---|---|
| legacy | 61 → 14 | 同梱の 6 モデルはすべてこれ |
| mouth-v1 | 65 → 15 | 現在の microduck_rl の書き出し。既定の `mouth=robot` では口の目標は robotd が決める |

入出力の幅が合うことは互換の必要条件にすぎません。[学習側の配置](../../../../dev-env/vendor/microduck_rl/src/mjlab_microduck/layout.py) と [robotd 側の配置](../../../../dev-env/vendor/microduck/duck-control/src/obs.rs) を見比べ、軸順、基準角、指令、前回行動を照合します。次元を切り詰めたり、ゼロで埋めたりして合わせないでください。

## A3. robotd SIM で SIM2SIM を行う

```bash
duck stock sim velstand
duck stock sim walk01 --seconds 20 --vx 0.2 --live
```

`duck stock sim` は [config/robotd.toml](../../../../dev-env/config/robotd.toml) を複製し、指定したスロット（既定 `walk`）の行だけを ONNX のパスに書き換えた試行用の TOML を `dev-env/artifacts/duck-stock/NAME-日時/robotd.toml` に作ります。そのうえで `ROBOTD_PARAMS` にこのファイルを指定して `./dev-env/scripts/run-dev robotd --vx V --steps N` を実行します。run-dev はこのファイルを robotd コンテナの `config/robotd.toml` に読み取り専用で重ねるので、セッション（`tools.robotd_session`）、状態の配信、MCAP の記録は `duck sim` とまったく同じです。`N` は秒数 × 50 Hz です。速度指令は最初の約 7 秒はゼロで、その後は状態 5 件ごとに送られます。`--vx` は −0.2〜0.2 m/s です。

判定は 3 つです。

| 判定 | 根拠 |
|---|---|
| robotd の受け入れ | robotd のログに、そのファイルの `policy network loaded` があり、`override will not load` がないこと |
| 転倒 | `/microduck/robot_state` の `safety.fallen` が一度も立たず、最後の胴体の高さ（真値）が最大値の 60 % 以上 |
| 前進 | 指令が `walk` に適用されていた区間の、MuJoCo の真値 `/sim/microduck/ground_truth` の変位と、指令速度 × 区間の秒数 |

MCAP の集計は robotd イメージの中で [duck_stock_verdict.py](../../../../sdk/tools/duck_stock_verdict.py) が行います。状態の配信の実装には依存せず、robot_state の JSON と真値だけを読みます。

### SIM2SIM の実測

いずれも 20 秒（1,000 件）、`--vx 0.2` です。

| モデル | 受け入れ | policy 別の件数 | 転倒 | 指令距離 | 真値の前進 x |
|---|---|---|---|---:|---:|
| 同梱 velstand.onnx（基準） | OK（legacy） | homing 101、sit 100、rise 50、walk 749 | なし | 2.60 m | 1.30 m |
| smoke（5 反復、64 環境） | OK（mouth-v1） | walk 598、limp_fall 29、limp_pose 123 | あり | 2.62 m | −0.01 m |
| walk-long（500 反復、2048 環境） | OK（mouth-v1） | homing 84、sit 100、rise 50、walk 746 | なし | 2.58 m | 1.59 m |
| walk-long（2 回目） | OK（mouth-v1） | homing 88、sit 100、rise 50、walk 747 | なし | 2.58 m | 1.60 m |
| 同梱 velstand.onnx（2 回目） | OK（legacy） | homing 100、sit 100、rise 50、walk 747 | なし | 2.58 m | 1.26 m |

walk-long は、この条件（直進 0.2 m/s、20 秒、平地、MuJoCo の機体）では転倒せずに同梱モデルより長く進みました。ただし、旋回、横移動、停止、押されたときの回復、BAM での推論、実機は試していません。実機で使える歩行かどうかは、まだわかりません。2 回目の記録は、状態の配信を C++ に置き換えた後のセッションで取ったもので、状態の件数が 1,000 件に少し届いていません。

同梱モデルでは、指令距離の約半分しか進みません。robotd の速度の追従と、その歩行モデルの性質によるもので、学習したモデルの合格基準には使えません。比べるときは同じ指令、同じ秒数で、基準と候補を複数回ずつ記録します。

## A4. 記録を検査して比較する

```bash
bag=workspace/microduck/results/recordings/robotd-sil-YYYYMMDD-HHMMSS-ffffff
./dev-env/scripts/workspace run --rm --no-deps -T dev python3 -m tools.check_robotd \
  "/robo-dev-env/$bag" --forward
./dev-env/scripts/workspace run --rm --no-deps -T dev python3 -m tools.measure_robotd \
  "/robo-dev-env/$bag" --joint left_knee
```

`bag` には判定に表示された MCAP のフォルダを指定します。[check_robotd](../../../../sdk/tools/check_robotd.py) の前進判定は、真値が全件そろっていること、全区間の真値 x 変位が 5 cm 以上あること、最後に転倒していないこと、最終適用速度が正であることを見ます。[measure_robotd](../../../../sdk/tools/measure_robotd.py) は通知間隔、関節の目標と実測の差、電流、オドメトリと真値の差を全区間で集計します。

### 記録から前進量の差を読む

![図3　同じ試行のオドメトリと MuJoCo の真値。横軸は状態通知の経過時間です。](figures/a-trace.svg)

[MCAP Navigator](https://127.0.0.1:8081/) で記録を開き、次の順に見ていきます。

1. `/microduck/robot_state` の JSON から、`policy == "walk"` かつ `move.applied[0] > 0` が続く区間を切り出し、`move.requested` と比べます。
2. 同じ区間で、`/sim/microduck/ground_truth` と `/sim/microduck/base_pose` の x、y、z を比べます。
3. `joints[3]`、`targets[3]`、`currents_ma[3]` と `imu.gyro` を重ね、指令の開始、目標の変化、実測の遅れ、電流の増加の順を見ます。
4. 同じ初期姿勢、指令、件数で、基準版と候補版を複数回ずつ試し、失敗した試行も残します。

## A5. 実機に入れて、戻す

**ここから先は実機では試していません。** 確認できているのは、疑似機体（下記）を相手にした SSH と robotctl の経路までです。

```bash
duck setup microduck@robot-host
duck policies microduck@robot-host
duck stock deploy walk01 microduck@robot-host --slot walk
duck stock reset microduck@robot-host --slot walk
```

SSH の鍵、known_hosts、ポートは `duck status` などと同じく `MICRODUCK_KEY`、`MICRODUCK_KNOWN_HOSTS`、`MICRODUCK_PORT` で指定します。`deploy` の処理は次のとおりです。

1. 手元で A2 と同じ検査をします。
2. ONNX を標準入力で送り、機体の `~/policies/NAME.onnx` に置きます。機体側で SHA-256 を照合し、一致したときだけ置き換えます。ファイルは 644、フォルダは 755 にして、robotd（root、グループ robot）から読めるようにします。
3. 変更前のスロットを `robotctl policy list --json` で控えます。
4. `sudo robotctl policy load SLOT /home/…/policies/NAME.onnx` を実行します。端末があれば sudo のパスワードを入力できます。端末がなければ `sudo -n` を使い、パスワードが必要な機体では手順を表示して止まります。
5. もう一度 `robotctl policy list --json` を読み、スロットのパスが一致して `error` がないことを確かめ、`deploys/日時.json` に記録します。

robotctl は、robotd がファイルを開いて形を検査し、受け入れた後で設定を書き込みます。固定版の upstream（microduck 7ebe9ae2）では、機体ごとの設定は `/var/lib/robot/robotd.toml` に書かれ、`/etc/robot/robotd.toml` の上に重ねられます。`reset` は `sudo robotctl policy reset [SLOT]` で、その設定を取り除きます。

機体を支持し、駆動を停止し、電源を切れる状態にしてから入れ替えます。入れた後は [SSH ソケット転送と robotd-live](04-robotd.md#実機の読み取り) で記録しながら、姿勢保持、静止、短い直進、停止を別々に試します。実機では真値が取れないので、床で測った距離を別に残します。

### 疑似機体での確認

```bash
duck stock fake-robot up
export MICRODUCK_KEY=$PWD/dev-env/artifacts/duck-fake-robot/id_ed25519
export MICRODUCK_KNOWN_HOSTS=$PWD/dev-env/artifacts/duck-fake-robot/known_hosts MICRODUCK_PORT=2222
duck stock deploy walk01 microduck@127.0.0.1
duck stock fake-robot down
```

疑似機体は 2 つのコンテナです。1 つは robotd イメージで upstream の body_server（MuJoCo）を動かし、もう 1 つは Debian 13 に sshd、ユーザー microduck（グループ robot、パスワードなしの sudo）、robotd イメージから取り出した robotd と robotctl を入れたものです。robotd は機体のユニットと同じく root・グループ robot で `/run/robotd.sock` を開き、upstream の [deploy/robotd.toml](../../../../dev-env/vendor/microduck/deploy/robotd.toml) と `/opt/robot/policies/current/` の同梱モデルで起動します。2 つ目のコンテナは 1 つ目のネットワーク名前空間を共有し、`robotd --sim 127.0.0.1:7801` で機体につながります。KDE の中からは `microduck@duck-fake-robot`、ポート 22 で接続できます。

| 疑似機体で確かめたこと | 確かめていないこと |
|---|---|
| SSH での転送と SHA-256 の照合、`robotctl policy load` と `reset`、`/var/lib/robot/robotd.toml` への書き込み、`duck policies` の表示 | aarch64 の機体、実機の sudo の設定、モーター、updaterd、configd、OS の更新 |
| 形の合わない ONNX（61→14 で `mouth=policy`）を robotd が拒否し、元のモデルが残ること | 実機での歩行 |

疑似機体のアーキテクチャは x86_64 なので、`deploy` は `/etc/duck-fake-robot` があるときだけ aarch64 の確認を省きます。

## A6. デーモン全体を開発ボードに入れる

```bash
duck stock push microduck@robot-host --check
duck stock push microduck@robot-host
```

upstream の [scripts/dev-push.sh](../../../../dev-env/vendor/microduck/scripts/dev-push.sh) を呼び出します（手順は [docs/robot/dev-push.md](../../../../dev-env/vendor/microduck/docs/robot/dev-push.md)）。送る前に次の条件を一覧で確かめ、満たしていない項目があれば理由と対処を表示して、ビルドも転送もせずに止まります。

| 条件 | 確かめ方 |
|---|---|
| 開発用署名鍵 | `~/.duck-keys/team.dev.key` または `DUCK_DEV_SECRET_KEY`。Pollen のチームから受け取る秘密鍵 |
| ビルド環境 | `cargo`、および `cargo-zigbuild` と `zig`（`--docker` のときは Docker と arm64 エミュレーション、かつホストの端末） |
| 機体 | SSH で接続でき、aarch64 で、`robotctl update apply --from` がある |
| 開発ボード | updater.toml の `state_dir` に `allow-dev-builds` があるか `allow_dev_keys = true`。ない場合は機体で `sudo robotctl configure --allow-dev-daemon on` |

ビルドは `dev-env/artifacts/microduck-dev-push/microduck/` に複製したソースで行うので、`vendor/` に target/ や dist/ はできません。自分で変更したデーモンは `--source DIR` で指定します。dev-push.sh は素の `ssh` と `scp` を呼ぶため、`duck` と同じ鍵、ポート、known_hosts を付ける小さなラッパーを PATH の先頭に置いて実行します。

この PC には開発用署名鍵も Microduck のボードもないため、確かめたのは疑似機体に対する `--check` までです（鍵なし、x86_64、開発ボードでない、の 3 項目が NG になり、何も送らずに止まることを確認）。ビルド、署名、`robotctl update apply --from` は実行していません。

## 試験結果の残し方

試行ごとに次の項目をまとめておくと、挙動の違いがモデルの変更によるものか、制御実装の変更によるものかを切り分けられます。manifest.json、export.json、sims/、deploys/ に多くが自動で残ります。

- 構成として、試行 ID、基準版か候補版か、SIL か実機か、upstream のコミット、イメージ ID を書きます。
- 入力として、モデルの SHA-256、タスク、観測レイアウト、起動姿勢、指令の時系列、試行時間を書きます。実機の場合は、床面と電源の条件も加えます。
- MCAP、歩行区間、前進と横ずれ、転倒と停止の理由、通知間隔、関節別の目標差、電流を残します。計測していない項目には「未計測」と書きます。
- 次の判断として、モデルだけを変える、制御コードだけを変える、試験条件を見直す、変更前の構成に戻す、のどれにするかを記録します。

関連資料　[robotd の通信と機体 I/O](03-robotd-internals.md) ／ [アプリの作成と転送](06-microduck-app.md) ／ [開発コンテナ](10-microduck.md) ／ [純正機の内部構成](02-microduck-internals.md)

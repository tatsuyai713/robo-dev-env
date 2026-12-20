# はじめての Microduck　目標まで歩くモデルを作る

既存の歩行モデルを使わずに脚の関節角を直接学習する場合は、[座位から立ち上がって歩く動作を学ぶ](10-direct-joints.md) に進んでください。

PC の中で Microduck を前方 60 cm の目標へ歩かせ、半径 25 cm 以内に 2 秒間とどまれるか調べます。実機は使いません。必要な操作を上から順に説明します。

学習するのは、現在位置と目標を見て前後の速度、旋回、頭、口の指令を決めるモデルです。歩行用の既存モデル **velstand** が指令を関節の動きに変換します。学習して作ったモデルは C++ アプリ（APP）に組み込みます。

| 使いたい環境 | 進め方 |
|---|---|
| MuJoCo | 1 で共通準備と MuJoCo の準備を行い、2 で `firstmj` を選びます |
| Isaac Sim | 1 で共通準備と Isaac の準備を行い、2 で `firstix` を選びます |
| 両方 | 1 で両方を準備し、2〜6 を各エンジンで 1 回ずつ進めます。7 では同じ APP でも比較します |

## 1　PC と開発画面を準備する

Ubuntu 24.04（x86_64）に Docker Engine、Docker Compose v2、Python 3 を用意します。初回はインターネットに接続します。ダウンロードしたプロジェクトで `dev-env` と `sdk` が並ぶフォルダーを開き、そこで端末を起動します。以下のコマンドはホスト PC の Bash で実行します。

```bash
ls dev-env/scripts/run-dev sdk/duck
docker info
docker compose version
python3 --version
export PATH="$PWD/sdk:$PATH"
```

ファイルが見つからなければ今いるフォルダーを確認します。`docker info` でサーバー接続エラーが出る場合は Docker の起動状態と現在のユーザーの実行権限を確認してください。

初回のセットアップは次の **どちらか 1 行** を実行します。開発画面（KDE）のパスワードを聞かれたら、自分で決めたものを 2 回入力します。

- MuJoCo だけ使う場合は `./dev-env/scripts/run-dev setup --without-isaac`
- Isaac も使う場合は `./dev-env/scripts/run-dev setup`

セットアップ後、開発画面を起動します。

```bash
./dev-env/scripts/run-dev gui
./dev-env/scripts/run-dev urls
```

表示された KDE の URL（通常は [https://127.0.0.1:6443/](https://127.0.0.1:6443/)）をブラウザで開き、端末に表示されたユーザー名と先ほどのパスワードでログインします。この画面は 5 で使います。新しい端末を使う場合は、同じフォルダーで `export PATH="$PWD/sdk:$PATH"` をもう一度実行してください。

### MuJoCo で学習する場合

次のコマンドで学習用イメージと Python 環境を初回だけ準備します。CPU で進められます。

```bash
duck stock setup
```

### Isaac で学習または実行する場合

NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。`nvidia-smi` で GPU 名が表示されることを確認します。セットアップで Isaac を省いた場合のみ、先に `./dev-env/scripts/isaac build` を実行します。

[NVIDIA Isaac Sim の利用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) に同意した場合だけ、次を実行します。以降の Isaac コマンドも同じ端末で実行します。

```bash
export ACCEPT_EULA=Y
./dev-env/scripts/isaac import-microduck
ls dev-env/artifacts/isaac/microduck/microduck.usd
```

USD は Isaac が読み込む機体の形状と関節のデータです。すでに作成済みなら変換を省けます。Isaac を指定すると物理計算には PhysX を使います。起動できない場合はエラーで止まります。

## 2　PPO のひな形を作る

PPO は、試行を重ねて報酬の合計が大きくなるようモデルを更新する強化学習の方法です。まず、以下の **どちらか一方** を実行します。変数の `TRAIN` は学習名、`ENGINE` は物理エンジン、`DEVICE` は計算に使う装置です。

**MuJoCo で進める場合**

```bash
TRAIN=firstmj
ENGINE=mujoco
DEVICE=cpu
```

**Isaac で進める場合**

```bash
TRAIN=firstix
ENGINE=isaac
DEVICE=auto
```

以降の手順は共通です。同じ端末で次を実行します。やり直すときは学習名を `firstmj2` など未使用の名前に変えます。

```bash
APP="${TRAIN}-app"
duck project new "$TRAIN" --training --algorithm ppo
ls "workspace/microduck/training/$TRAIN"
```

| ファイル | 変更できる内容 |
|---|---|
| `task.py` | 目標を置く範囲、試行の長さ、成功の条件 |
| `reward.py` | 近づいたときの加点や転倒の減点 |
| `model.py` | 入力から指令を求めるニューラルネットワーク |
| `io.yaml` | 位置や目標などの入力と、指令の出力 |
| `training.json` | 並列数、反復数などの既定値 |

## 3　転倒の減点を変えて学習する

ひな形の `reward.py` では、目標へ 5 cm 近づけば 0.05 点、成功なら 1 点を加え、転倒時は 1 点を引きます。ここでは転倒時の減点を 2 点に増やします。転倒を避けやすくなるか、慎重になって目標に届きにくくなるかを調べるための変更です。元の条件を比較用に残すなら、別の学習名でこの編集だけ省いて進めてください。

次をまとめて貼り付けると、自分の学習フォルダーの `reward.py` だけを編集できます。

```bash
python3 - "$TRAIN" <<'PY'
from pathlib import Path
import sys
path = Path("workspace/microduck/training") / sys.argv[1] / "reward.py"
source = path.read_text()
before = "    return progress - fall + bonus\n"
after = "    return progress - 2.0 * fall + bonus\n"
if source.count(before) != 1:
    raise SystemExit("すでに変更したか、ひな形が異なります。reward.py を確認してください")
path.write_text(source.replace(before, after))
print(path, after.strip())
PY
```

学習を開始します。64 匹を並列に動かし、50 回モデルを更新します。乱数の初期値を 43 にそろえています。

```bash
duck train "$TRAIN" --engine "$ENGINE" --device "$DEVICE" --parallel 64 --iterations 50 --seed 43
ls "workspace/microduck/results/training/$TRAIN"
duck review "$TRAIN"
```

`model.pt` は学習した重み、`model.onnx` は APP に変換するためのモデル、`manifest.json` は学習条件と測定結果です。学習後の評価には SDK の標準課題と報酬を使うため、報酬を変えた実験同士でも比較できます。例題の標準評価では、前方 0.4〜0.8 m、左右 ±0.25 m の目標に対し、3.2 秒後に転倒せず半径 0.25 m 以内なら成功です。目標にとどまれるかは 5 で別に調べます。

## 4　学習したモデルを C++ APP にする

```bash
duck project new "$APP" --from "$TRAIN"
duck project build "$APP" --sim
duck verify "$TRAIN" --sim
```

1 行目で `workspace/microduck/app/学習名-app/` に推論コードを生成し、2 行目で PC 用にビルドします。3 行目は学習時の入力例を使って C++ の出力を照合します。`self_test` が `Passed` になったら次へ進みます。この照合では物理エンジンは起動しません。

## 5　歩かせながら観察する

ブラウザで KDE を開いておきます。S1 や別の Microduck の SIM を実行中なら先に終了します。同時に動かすと `/sim` の記録が混ざることがあります。

```bash
duck sim "$APP" --engine "$ENGINE" --x 0.6 --y 0 --seconds 30 --until-reached 2 --live
```

出発点から前方 0.6 m が目標です。`--y` の正は左、負は右です。半径 0.25 m 以内に 2 秒連続でとどまると早く終了し、最長 30 秒で止まります。MuJoCo では着座状態から立ち上がり、Isaac では立位から始まります。

`--live` で KDE に Lichtblick が開きます。機体の動きと目標の位置を見ながら、トピック一覧で次の信号を選びます。数値を追うには Raw Messages、時間変化を比べるには Plot パネルを使います。

| 観察したいこと | トピックと見る値 |
|---|---|
| 目標はどこか | `/sim/microduck/goal` の `x`、`y` |
| APP が前進、旋回を指示したか | `/sim/microduck/cmd_vel` の `linear.x`、`angular.z` |
| 実際に使われた指令はどう変わったか | `/sim/microduck/cmd_vel_applied` の同じ項目 |
| どこまで歩いたか | `/sim/microduck/ground_truth` の `pose.position.x`、`pose.position.y` |
| 歩行が止まった理由は何か | `/sim/microduck/status` の `data` にある JSON の `fallen`、`motion_blocked` |

MuJoCo の robotd は脚の動きから位置を推定し、Isaac の APP には PhysX の位置が渡ります。到達判定はどちらも SIM が持つ実位置を使います。Isaac での歩行、頭、口の操作に対応しています。robotd 固有のスキル呼び出しと常駐サービスの `duck deploy --sim` は MuJoCo 側の機能です。

## 6　到達時間、誤差、転倒を調べる

端末の `GOAL REPORT` に表示された `.goal.json` が今回の判定結果です。次のコマンドは選択中のエンジンで最後に保存された目標試験を表示します。実行直後に使い、表示されたファイル名を `GOAL REPORT` と照合してください。

```bash
python3 - "$ENGINE" <<'PY'
import json, sys
from pathlib import Path
folder = Path("workspace/microduck/results/recordings")
prefix = {"isaac": "isaac", "mujoco": "robotd"}[sys.argv[1]]
path = max(folder.glob(prefix + "-sil-*.goal.json"), key=lambda p: p.stat().st_mtime)
r = json.loads(path.read_text())
print(path, "目標 (m)", r["goal"])
print("初めて範囲に入った時刻 (秒)", r["reached_seconds"])
print("最終誤差 (cm)", round(100 * r["final_distance"], 2))
print("転倒", r["fallen"], "指定秒数", r["until_reached"], "指定時間の保持", r["ended_early"])
print("2 秒保持の合格", r["until_reached"] == 2 and r["success"] and r["ended_early"] and not r["fallen"])
PY
```

到達時間が `None` なら一度も範囲に入っていません。時刻は SIM 上の秒数です。最後の瞬間だけ近くにいた場合と区別するため、今回は `ended_early` も確認します。

学習名で評価履歴を残すには、次のコマンドを順に実行します。`evaluate` と `play` はそれぞれ新しい試験を実行し、保持条件は **1 秒** です。`review` には学習時間、学習時の評価、推論照合とこの 2 回の試験が表示されます。5 の `duck sim` の結果は個別の `.goal.json` で確認します。

```bash
duck evaluate "$TRAIN" --engine "$ENGINE" --x 0.6 --y 0 --seconds 30
duck play "$TRAIN" --engine "$ENGINE" --x 0.6 --y 0 --seconds 30 --live
duck review "$TRAIN" --json
```

もう一度見たいときは [MCAP Navigator](https://127.0.0.1:8081/) を開き、**Refresh → bags → workspace → microduck → results → recordings** から、同じ日時のフォルダー内の `_0.mcap` を選びます。▶ を押し、5 で観察した指令と位置を見比べます。詳細は [記録の再生と比較](07-review.md) にあります。

## 7　同じ APP を両方の SIM で比べる

両方を準備した場合だけ実行します。現在の `$APP` を使い、目標、制限時間、保持条件を同じにします。各行の終了を待ち、2 つの `GOAL REPORT` を控えてください。

```bash
duck sim "$APP" --engine mujoco --x 0.6 --y 0 --seconds 30 --until-reached 2 --live
duck sim "$APP" --engine isaac --x 0.6 --y 0 --seconds 30 --until-reached 2 --live
```

**既存 APP での記録例**。接続と計測の確認に使った `walkixapp20` は交差エントロピー法で学習した別の APP です。目標を前方 1.0 m、左 0.5 m に置き、制限 45 秒、保持 2 秒で各 1 回実行しました。今回の PPO モデルの成績は、手元の試験で確認してください。

| SIM | 初回到達 | 最終誤差 | 転倒 | 2 秒保持 |
|---|---:|---:|---|---|
| MuJoCo | 8.04 秒 | 17.69 cm | なし | 成功 |
| Isaac | 7.50 秒 | 7.14 cm | なし | 成功 |

初期姿勢や位置推定も異なるため、この 1 回だけでエンジンの優劣は決められません。報酬の効果を調べるなら、同じエンジンで編集前後のモデルを使い、同じ目標を何回か試してください。例えば `--y 0`、`--y 0.15`、`--y -0.15` で、保持成功数と転倒数を数えます。

## 困ったとき

- **コマンドが見つからない**　プロジェクト直下で `export PATH="$PWD/sdk:$PATH"` を再実行し、`command -v duck` を確認します。
- **途中で端末を閉じた**　2 の変数と `APP="${TRAIN}-app"` を再設定します。Isaac は利用条件に同意済みの場合に限り `export ACCEPT_EULA=Y` も再設定します。作成済みのプロジェクトはそのまま使えます。
- **学習がメモリ不足で止まる**　並列数を `--parallel 16` に下げます。保存済みの結果がある場合は新しい学習名で 2 から進めます。
- **画面が出ない**　`./dev-env/scripts/run-dev doctor` と `./dev-env/scripts/run-dev urls` を確認します。`--no-live` でも記録は残せます。
- **歩くが到達しない**　まず `--x 0.4 --y 0` で短い距離を試し、指令、転倒、最終位置の順に確認します。報酬をさらに調整する例は [学習の詳細](02-mujoco.md) にあります。

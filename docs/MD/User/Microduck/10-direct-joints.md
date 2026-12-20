# 10　Microduck が座位から立ち上がって歩く動作を学ぶ

起立のみ、歩行のみ、起立から歩行までをそれぞれ作る場合は [14　3 種類の関節 PPO](14-motion.md) に進んでください。

立位から 15 関節を制御し、前後・左右・旋回の速度追従と機体用 ONNX の照合を行う場合は [13　全身 PPO](13-locomotion.md) に進みます。

初めは両膝を曲げて座り、各関節に同じ角度を送り続けます。歩行用の重みは読み込みません。物理 SIM の中で姿勢と関節の動かし方を試し、胴体を持ち上げ、姿勢を保ち、左右の脚を交互に動かして前進する方法を学習します。

| 項目 | [目標点まで歩く入門](00-beginner.md) | この章 |
|---|---|---|
| 学習すること | 目標までの進み方 | 起立と歩行そのもの |
| モデルの出力 | 前進速度、旋回、頭、口の指令 | 15 関節の目標角を rad で出力 |
| 脚の動きを決めるもの | 既存の velstand | PPO で学ぶニューラルネットワーク |
| 動作確認 | C++ APP と robotd または Isaac | 学習した関節モデルを SIM で直接実行 |

この章の動作確認は SIM 上で行います。目標角を計算するコードは機体側と共通です。 通常の duck_bridge で速度を指令する APP とは入出力が異なります。実機への配布や `duck project new APP --from` には対応していません。

## 1　PC と物理エンジンを準備する

最初に [入門の手順 1](00-beginner.md) に従ってホスト PC に Docker と開発環境を用意します。以下はリポジトリ直下の Bash で実行します。端末を開き直したら変数を設定し直します。

```bash
export PATH="$PWD/sdk:$PATH"
T=workspace/microduck/training
R=workspace/microduck/results
```

**MuJoCo** は CPU で実行できます。初回のみ `duck stock setup` を実行します。

```bash
NAME=firstlegs
ENGINE=mujoco
```

**Isaac** は [Isaac のセットアップ](03-isaac.md) が必要です。対応 GPU を用意し、NVIDIA の利用条件に同意した場合だけ次を実行します。USD を作成済みなら import は省けます。

```bash
export ACCEPT_EULA=Y
./dev-env/scripts/isaac import-microduck
NAME=firstlegsix
ENGINE=isaac
```

両方を試す場合は、まず片方の変数で手順 2〜5 を終えてからもう一方で繰り返します。MuJoCo は MJCF の関節を、Isaac は USD と PhysX の位置サーボを使います。サーボの剛性や接触計算が違うため、各エンジンで独立に学習します。Isaac の `--device cpu` は PhysX の計算先を指定します。Isaac の起動に必要な GPU 環境は用意してください。

### 一括実行する場合

手順 2〜5 をまとめて試す場合は、次のコマンドを使います。プロジェクトを作り、学習後に zero と walk を同じ条件で 10 秒ずつ SIM で実行します。それぞれの評価とグラフの保存先が表示されます。最後の review は学習直後の 4.6 秒の評価です。

```bash
duck workflow "$NAME" --example joints --algorithm ppo --engine "$ENGINE" --device cpu --parallel 96 --seed 50 --iterations 18 --seconds 10
```

実行予定だけを見るには末尾に `--dry-run` を追加します。一括実行した場合は手順 2〜3 を繰り返す必要はありません。作成したファイルを編集してから学習したい場合は次の手順で進めます。

## 2　新しい学習プロジェクトを作る

```bash
duck project new "$NAME" --training --example joints --algorithm ppo
ls "$T/$NAME"
duck project info "$NAME"
```

作成済みなら未使用の学習名を使います。この例はモデルと SIM が関節角を直接やり取りします。編集するファイルは最初から揃っているので `duck project generate` は不要です。

| ファイル | 自分で変える場所 |
|---|---|
| model.py | `Policy` の actor、critic、角度変換 `smooth` を定義する |
| reward.py | `score` で 各 20 ms に 1 台につき 1 個の点数を決める |
| train.py | `train` で各段階の長さ、目標速度、学習率を決める |
| world.json | [第11章](11-worlds.md) で床に配置する静的な球や箱を定義する |
| training.json | エンジン、計算装置、並列数、乱数の初期値、反復回数を指定する |

### どの関節を動かすか

モデルが 20 ms ごとに出す 1 台分の配列は次の順です。制御 1 回につき物理を 5 ms ずつ 4 回進めます。SIM に送る値は位置の目標角です。トルクや実測角は含みません。

| 添字 | 関節 | 学習するか |
|---|---|---|
| 0〜4 | 左の股関節 yaw、roll、pitch、膝、足首 | 学習する |
| 5〜9 | 首 pitch、頭 pitch、yaw、roll、口 | 学習する |
| 10〜14 | 右の股関節 yaw、roll、pitch、膝、足首 | 学習する |

`model.py` の `SIT` は初期姿勢です。胴体の初期高さは 6 cm、左右の膝はそれぞれ +1.35 rad、−1.35 rad です。初期方策は actor の最終層がゼロなので、探索を切ると全関節が座位のままです。

## 3　座位から PPO で学習する

```bash
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 96 --seed 50 --iterations 18
head -n 2 "$R/training/$NAME/progress.jsonl"
duck review "$NAME" --json
```

`--iterations` は各段階の更新回数です。96 台がそれぞれ異なる行動を試します。毎回座位に戻し、rise 48、balance 110、steps 140、stride 230、walk 500 制御周期の順に試行を延ばします。合格を待たずに段階が進みます。walk は保存時点の名前で、歩行成功を表しません。

1. `model.py` の actor は目標前進速度、胴体姿勢、前傾角速度、時刻と位相、実測角、前回の補正角の計 39 入力を受けます。中間層は 64 ユニットです。学習時は 15 次元の正規分布から行動を取り、再生時は平均を使います。補正角を平滑化して座位角に足し、角度を制限して SIM に送ります。
2. 起立と姿勢保持では目標速度をゼロにします。steps 以降は台ごとに 0〜0.15 m/s の目標を抽選し、高さ、傾き、横ずれ、指令の急変、速度誤差、脚の交代を採点します。
3. `train.py` は critic が予測する価値から GAE（割引率 0.99、λ 0.95）を計算し、採取時の行動確率に対する比を 0.8〜1.2 でクリップした PPO 目的関数を使います。4 分割、4 エポックで更新します。ログの `reward` は全台・全時刻の平均、`policy_loss`、`value_loss`、`entropy`、`clip_fraction` は更新時の統計です。

`zero.npz` から `walk.npz` までの 6 ファイルに方策・価値関数・探索幅を保存します。これらは学習チェックポイントです。SIM 再生時には実機と共通の `sdk/robot/microduck/nodes/policy.py` の `Policy.step` が各段階の ONNX を使います。最終段階では `joint_policy.onnx`、途中の段階では `rise.onnx` などを読み込みます。`joint_policy.onnx` は平滑化後の 15 個の補正角を出力します。入力の並びと検証は[第12章](12-joint-transfer.md)を参照してください。

## 4　途中のモデルと完成したモデルを比較する

```bash
duck sim "$NAME" --stage zero
duck sim "$NAME" --stage rise
duck sim "$NAME" --stage balance --seconds 2.2
duck sim "$NAME" --stage steps --seconds 2.8
duck sim "$NAME" --stage stride
duck sim "$NAME" --stage walk --seconds 10 --speed 0.05
```

どのモデルも座位から始まります。省略時は 4.6 秒です。rise は訓練より長く動かすため、一度立ち上がっても途中で倒れることがあります。次の 2 試行で長時間の転倒と横ずれを調べます。60 秒は両エンジンとも学習時の最長試行を超えます。

```bash
duck sim "$NAME" --stage walk --seconds 30 --capture-camera
duck sim "$NAME" --stage walk --seconds 60 --capture-camera
```

## 5　歩いたかを判定する

終了時に表示された `trajectory.svg` をブラウザで開きます。上から胴体の高さ、前進位置、左右の足首の高さです。`trajectory.csv` の各行には時刻、胴体の xyz と姿勢、左右の足首の xyz、15 関節の目標角があります。再実行ごとの保存先は `workspace/microduck/results/sessions/学習名/joints-日時/` です。

```bash
ls -td "$R/sessions/$NAME"/joints-*
head -n 3 "$R/training/$NAME/trajectory.csv"
```

- `standing` は最初の 1 秒を除く全サンプルで胴体の高さが 9.7 cm を超え、鉛直からの傾きが約 23 度未満なら true です。
- `forward_m` は 1.02 秒時点から終了までの前進距離です。座位から立つときに移動した分を除きます。
- `ankle_alternations` は左右の足首の高低差が 4 mm を超えた側が入れ替わった回数です。接地センサーによる歩数とは異なり、すべりは判別できません。
- `sustained_ankle_alternations` は同じ側が 3 標本続けて 4 mm 超高いときに確定した交代数です。`alternating_forward_m` は最初の確定から最後の交代までの前進距離、`max_ankle_gap_m` は足首の最大高低差です。
- `walking` は standing が true で、全体と交代区間の前進がどちらも 10 cm 超、通常と確定の交代数がどちらも 4 回以上のときに true です。学習コマンドが正常終了しても歩行に成功したとは限りません。

- `target_speed_m_s` は指定した前進速度、`mean_speed_m_s` は 1.02 秒以降の平均速度です。`speed_rmse_m_s` は同じ区間で最大 0.5 秒の移動窓から求めた速度の二乗平均平方根誤差です。転倒後の滑りも含むため、必ず standing と併せて判断します。

## 6　報酬を自分で調整する

別名で手順 2 を実行して `reward.py` を開きます。たとえば速度の許容幅を広げたいときは `tracking` の式の 0.04 を 0.06 にします。0.06 m/s の速度誤差があるときの加点が約 0.11 から 0.37 に増えます。起立に集中する場合は `stable` の係数を 0.6 から 1.0 に増やして比較します。戻り値の形は `[台数, 制御周期数]` を保ちます。

同じエンジン、乱数シード、並列台数、反復回数で手順 3 を実行し、次の試験で目標速度に対する変化を記録してください。

```bash
for speed in 0 0.05 0.10; do
  duck sim "$NAME" --stage walk --speed "$speed" --seconds 10
done
```

## 7　旧モデルを引き継ぐ場合

以前の関節教材で学習した 25 係数の `walk.npy` がある場合に限り、その角度を基準に PPO で微調整できます。ゼロからの学習とは別の実験です。エンジンをそろえ、旧モデルの学習名を OLD に指定します。

```bash
OLD=previouslegs
NAME=adjustlegs
duck project new "$NAME" --training --example joints --algorithm ppo
cp "$R/training/$OLD/walk.npy" "$T/$NAME/prior.npy"
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 16 --iterations 2 --seed 50
duck sim "$NAME" --stage walk --speed 0.05 --seconds 10
```

旧歩容は小さな変化で転倒するため、補正幅を最大 0.0001 rad に抑えています。歩行の大部分を旧モデルが担い、速度変更にも限界があります。結果の `initialization` は通常が `zero`、微調整が `prior` です。作成済みの旧プロジェクトは手元の train.py を維持します。新しい PPO で学習する場合は新規名を使ってください。

## 8　検証結果の区別

以下は ONNX 再生への切り替え前の参考値です。平地で上記の微調整を行い、目標速度 0.05 m/s で 10 秒間再生しました。旧モデルはエンジンごとに別々に学習したものです。

| エンジン | 初期値 | 起立後の前進 | 確定した足の交代 | 速度 RMSE | walking |
|---|---|---:|---:|---:|---|
| MuJoCo | 旧モデル + PPO | 0.49900 m | 39 | 0.01424 m/s | true |
| Isaac Lab | 旧モデル + PPO | 0.48329 m | 40 | 0.01352 m/s | true |

ゼロ初期化の PPO は両方で学習と再生を確認しましたが、安定した起立・歩行は未達です。上の成績はゼロからの学習結果として扱えません。

[第11章　学習用の世界を作り、頭部カメラで撮影する](11-worlds.md)

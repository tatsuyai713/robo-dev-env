# 10　Microduck が座位から立ち上がって歩く動作を学ぶ

初めは両膝を曲げて座り、各関節に同じ角度を送り続けます。歩行用の重みは読み込みません。物理 SIM の中で姿勢と関節の動かし方を試し、胴体を持ち上げ、姿勢を保ち、左右の脚を交互に動かして前進する方法を学習します。

| 項目 | [目標点まで歩く入門](00-beginner.md) | この章 |
|---|---|---|
| 学習すること | 目標までの進み方 | 起立と歩行そのもの |
| モデルの出力 | 前進速度、旋回、頭、口の指令 | 15 関節の目標角を rad で出力 |
| 脚の動きを決めるもの | 既存の velstand | 今回探索する 25 個の係数 |
| 動作確認 | C++ APP と robotd または Isaac | 学習した関節モデルを SIM で直接実行 |

**この章は SIM 専用です。** 通常の duck_bridge で速度を指令する APP とは入出力が異なります。実機への配布や `duck project new APP --from` には対応していません。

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
duck workflow "$NAME" --algorithm joints --engine "$ENGINE" --device cpu --parallel 96 --seed 50 --iterations 18 --seconds 10
```

実行予定だけを見るには末尾に `--dry-run` を追加します。一括実行した場合は手順 2〜3 を繰り返す必要はありません。作成したファイルを編集してから学習したい場合は次の手順で進めます。

## 2　新しい学習プロジェクトを作る

```bash
duck project new "$NAME" --training --example joints
ls "$T/$NAME"
duck project info "$NAME"
```

作成済みなら未使用の学習名を使います。この例はモデルと SIM が関節角を直接やり取りします。編集するファイルは最初から揃っているので `duck project generate` は不要です。

| ファイル | 自分で変える場所 |
|---|---|
| model.py | `targets` で 15 個の角度を計算し、`balance` で胴体の傾きと角速度に応じて足首を補正する |
| reward.py | `score` で 1 台につき 1 個の点数を決める |
| train.py | `train` で各段階の長さ、探索範囲、候補の選び方を決める |
| world.json | [第11章](11-worlds.md) で床に配置する静的な球や箱を定義する |
| training.json | エンジン、計算装置、並列数、乱数の初期値、反復回数を指定する |

### どの関節を動かすか

モデルが 20 ms ごとに出す 1 台分の配列は次の順です。制御 1 回につき物理を 5 ms ずつ 4 回進めます。SIM に送る値は位置の目標角です。トルクや実測角は含みません。

| 添字 | 関節 | 学習するか |
|---|---|---|
| 0〜4 | 左の股関節 yaw、roll、pitch、膝、足首 | 学習する |
| 5〜9 | 首 pitch、頭 pitch、yaw、roll、口 | 座位と同じ角度を保つ |
| 10〜14 | 右の股関節 yaw、roll、pitch、膝、足首 | 学習する |

`model.py` の `SIT` は初期姿勢です。胴体の初期高さは 6 cm、左右の膝はそれぞれ +1.35 rad、−1.35 rad です。`train.py` の `best = np.zeros(22)` で始めます。係数がゼロのときは姿勢補正も脚の振りもゼロです。

人が決めているのは、起立途中と起立後の角度を補間する仕組み、左右の対称性、0.44 秒周期、左右の半周期のずれ、探索の初期範囲です。モデルは片脚 5 関節の起立途中・起立後の角度差で 10 個、周期運動の sin・cos 係数で 10 個、前傾と角速度に対する補正で 2 個を学習します。最後の長時間試行で、歩行中の目標前傾角と角度・角速度の補正係数を 3 個追加します。周期や左右の順序を発見する課題、転倒した状態から起き直す課題は含みません。

## 3　座った状態から学習する

```bash
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 96 --seed 50 --iterations 18
```

この設定では毎回 96 台を座位に戻し、異なる係数で動かします。最初は交差エントロピー法で成績上位の候補から次の探索範囲を更新します。最後は最も良い候補の近くを小刻みに試します。次の段階に移る時刻は決まっているため、前段階で失敗していても先へ進みます。

| 段階 | MuJoCo の時間 × 回数 | Isaac の時間 × 回数 | 確認すること |
|---|---|---|---|
| zero | 比較用 | 比較用 | 初期の角度だけでは自力で歩かない |
| rise | 0.96 秒 × 18 | 0.96 秒 × 18 | 胴体を持ち上げる |
| balance | 2.20 秒 × 18 | 2.20 秒 × 18 | 起立後も姿勢を保つ |
| steps | 2.80 秒 × 20 | 2.20 秒 × 7、3.10 秒 × 6 | 左右に荷重を移し、足を交互に上げる |
| stride | 4.60 秒 × 18 | 4.60 秒 × 5 | 速さと姿勢を両立する |
| walk | 10 秒 × 4、30 秒 × 1 | 10 秒 × 4、31 秒 × 2 | 前傾を補正しながら歩き続ける |

Isaac の平地・CPU の関節学習では、並列の各機体がほかの機体と衝突しないように分離した上で、単体再生と同じ原点に置きます。少しの座標の丸め差でも、繰り返し足が床に触れると結果が変わるためです。障害物を置く場合は各環境の配置を保ちます。GPU 物理、別シード、別の並列数で同じ歩行が得られる保証はありません。

ログの `stage` は段階、`iteration` は反復番号、`reward` はその回の最高点、`x_m` と `z_m` はその候補の終了位置と胴体の高さです。歩行段階で採点項目が増えるため、異なる段階の reward を直接比較しません。

```bash
ls "$R/training/$NAME"
duck review "$NAME" --json
tail "$R/training/$NAME/progress.jsonl"
```

各段階の重みは `zero.npy` から `walk.npy` までの 6 ファイルです。学習時の Python コードも結果に保存します。再実行時は保存した model.py を使うので、学習フォルダーを編集しても過去の結果の計算式は変わりません。

## 4　途中のモデルと完成したモデルを比較する

```bash
duck sim "$NAME" --stage zero
duck sim "$NAME" --stage rise
duck sim "$NAME" --stage balance --seconds 2.2
duck sim "$NAME" --stage steps --seconds 2.8
duck sim "$NAME" --stage stride
duck sim "$NAME" --stage walk --seconds 10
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

## 6　自分で報酬を変える

`reward.py` の `score` に来る body は `[台数, 時刻, 7]` の xyz と四元数 wxyz、feet は `[台数, 時刻, 左右, 3]` の座標です。既定では高さと直立を加点し、傾きや横ずれを減点します。歩行時は前進距離、安定していた時間、両足の高さの差の変化も使います。起立と立位は両方とも `score` を使います。歩き始め以降はエンジンごとに次の関数を使います。

- MuJoCo は `score` の walking 分岐で歩容を探し、`endurance` で 10 秒間を採点します。最後に `long_walk` で 30 秒間の立位、両側の足の持ち上げ、前進と横ずれを採点します。
- Isaac は `gait` で足首の交代を明示的に評価します。単に速く移動する候補が有利にならないように速度点に上限を設けています。最後に `sustained_gait` で起立 1 秒とその後の 30 秒を試し、転倒した場合は姿勢を保った時間だけを得点にします。

例えば横に流れるのを抑えるには、新しい学習名で別の実験を作ります。

```bash
ALT="${NAME}_straight"
duck project new "$ALT" --training --example joints
```

Isaac の場合は `reward.py` の `gait` にある `abs(y).mean(1) * 14` の 14 を 18 に変えて横ずれの重みを上げます。MuJoCo の場合は `workspace/microduck/training/新しい学習名/reward.py` の `if walking:` の中に、次を追加します。既存の return の直前に 8 文字分の空白で字下げして入れます。

```python
        # 終了時だけでなく、歩いている間の横ずれも減点します。
        result -= 2.0 * np.abs(y[:, 50:]).mean(axis=1)
```

```bash
duck train "$ALT" --engine "$ENGINE" --device cpu --parallel 96 --seed 50 --iterations 18
duck sim "$ALT" --stage walk --seconds 10
```

両方の manifest.json で `walking`、`forward_m`、`lateral_m` を見比べます。係数を一度に複数変えず、横ずれが小さくなった代わりに停止していないかを確認します。


## 7　結果の読み方と実測例

### 座位からの学習をやり直した結果

平地で各エンジンを別々に学習しました。設定は CPU 物理、並列 96、シード 50、反復 18 です。4.6 秒は学習直後の評価、残りは保存した walk.npy を 1 台で再生した試験です。前進は起立後の 1.02 秒時点から、横位置は出発点から測定します。横位置のマイナスは右側です。

| エンジン | 時間 | 前進 | 確定した足の交代 | 終了時の横位置 |
|---|---:|---:|---:|---:|
| MuJoCo | 4.6 秒 | 0.212 m | 15 回 | -0.008 m |
| MuJoCo | 10 秒 | 0.504 m | 39 回 | -0.022 m |
| MuJoCo | 30 秒 | 1.484 m | 122 回 | -0.257 m |
| MuJoCo | 60 秒 | 2.773 m | 249 回 | -1.029 m |
| Isaac | 4.6 秒 | 0.218 m | 15 回 | -0.036 m |
| Isaac | 10 秒 | 0.513 m | 40 回 | -0.079 m |
| Isaac | 30 秒 | 1.581 m | 130 回 | -0.071 m |
| Isaac | 60 秒 | 3.152 m | 267 回 | -0.162 m |

全試行で standing と walking が true でした。改善前は MuJoCo が 30 秒以内に転倒し、Isaac は 10 秒で 0.344 m 進んでも確定した足の交代が 0 回でした。歩行判定を保ったまま学習の採点方法と時間を変えました。特に MuJoCo では長く歩くと右へそれます。平地を一定方向に歩き続ける試験で、目標点に向き直す制御は含みません。

各条件 1 回の測定です。60 秒の結果も開発中の候補比較に使っています。別の初期姿勢、床材、乱数シードでの成功率は未測定です。足首の位置からは足裏が接地しているか、滑りが完全に解消したかまでは判定できません。

- 立てない場合は rise の高さと前傾を見ます。最初の 1 秒でほとんど高さが変わらない場合、歩行の得点を増やす前に起立時の探索範囲を調整します。
- 前進しても足の交代がない場合は、足が床を滑っていないか `lx`、`rx` と `lz`、`rz` を照合します。
- 途中で転ぶ場合は、胴体高さが落ちる前後の `qy`、左右の ankle 指令を見ます。最後に姿勢を戻しても途中で倒れていれば standing は false です。

[第11章　学習用の世界を作り、頭部カメラで撮影する](11-worlds.md) では、平地を段差や球のある環境に変えます。

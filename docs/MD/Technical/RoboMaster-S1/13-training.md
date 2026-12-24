# 13　S1 の学習 API と停止課題の実装例

画像入力で動く球を追う課題は [S1 開発ガイド](../../User/RoboMaster-S1/00-start.md) で扱います。`sdk/training/ball-follow/` のスクリプトで学習し、[画像入力 CNN と PPO の実装](06-s1-topics.md) を機体内で実行する構成です。学習のカメラ、ジンバル、ボールの寸法は [optics.py](../../../../sdk/training/ball-follow/optics.py) の 1 か所にまとめてあり、SIM のカメラの理想ピンホールと同じ値です（焦点距離 320 px、レンズは未校正。SIM が選択中の機体の校正値で歪みを付けているときは一致しません。詳しくは [15 のカメラの模型](15-ball-pair.md#カメラの模型)）。

`mystop` は車輪、ジンバル、LED を制御して 1.5 m 先で停止する課題です。[初回の操作](../../User/RoboMaster-S1/02-project.md) の `mytraining` とは別のプロジェクトです。モデルの入出力、学習ループ、報酬、評価条件を変更する際の参照用に、ファイルごとの実装を掲載します。

## 学習プロジェクトの構成


どんなモデルを、どう学習させるかは、学習用プロジェクトのファイルに自分で書きます。モデルは PyTorch で書きます。SDK が受け持つのは、シミュレーターとの接続、学習したモデルの保存、ロボットで動く C のコードへの変換、C++ アプリへの組み込みです。C++ のモデルを自分で書く必要はありません。ここからの操作に、実機は要りません。

```text
学習（PC）
  io.yaml      モデルの入出力を決める
  model.py     モデル（PyTorch）。x（入力）から y（出力）を計算する Model
  train.py     課題、報酬、重みの探し方
    ↓ s1 train
  model.onnx   学習したモデル（計算と重みを 1 つにまとめた ONNX 形式のファイル）

アプリ（SIM と実機）
  s1 project new mystopapp --from mystop
    ↓ model.onnx を onnx2c で C のコードに変換し、PyTorch と出力が一致するか検査してから生成
  node.hpp     io.yaml の信号を購読・配信するノード
  policy.hpp   受信した値 → x → model::forward() → y → 送信
  model.c      モデルの計算と重み（onnx2c が生成した C のコード）
  model.hpp    model.c を C++ から呼ぶ model::forward()
```

S1 の上では Python も PyTorch も動きません。そこで、学習したモデルを ONNX（モデルの計算と重みを 1 つのファイルにまとめる標準形式）に書き出し、PC の上で OSS の [onnx2c](https://github.com/kraiskil/onnx2c) を使って C のコードに変換します。変換後のコードが使うのは C の数学関数だけなので、ロボットに追加のライブラリは要りません。

この手順では、空のひな形から始めて、次のモデルを自分で書き、学習し、C++ アプリにして SIM で動かすところまでを通します。車輪、ジンバル、LED の 3 つを 1 つのモデルで同時に動かす例です。書くコードはすべてこの手順に載せてあるので、そのまま写せば最後まで進めます。途中でうまくいかなかった点と、その直し方も「うまくいかなかった点と直し方」にまとめてあります。

| 項目 | この手順で作るもの |
|---|---|
| 課題 | 出発点の 1.5 m 前まで走って止まる。その間、ジンバルは止まる位置（ゴール）の床に向け続ける。LED は、動き出しは緑、走っている間は青、止まったら赤にする |
| モデルの入力（5 個） | 車体の位置 x、y と向き（`/odom`）、ジンバルのヨー角とピッチ角（`/joint_states` の 5 番目と 6 番目） |
| モデルの出力（9 個） | 車輪 4 個の角速度（`/sdk/cmd_wheels`）、ジンバルのヨーとピッチの角速度（`/cmd_gimbal`）、LED の赤・緑・青（`/leds/color`） |
| モデルの形 | 特徴 8 → 隠れ層 24（tanh）→ 隠れ層 24（tanh）→ 車輪 4、ジンバル 2、LED 3 の 3 つの出力層。重みは 1,041 個 |
| 学習の方法 | PPO（勾配を使う強化学習の方法）。平面シミュレーターで 300 回、続けて物理シミュレーターで仕上げ |
| 名前 | 学習用プロジェクト `mystop`、C++ アプリ `mystopapp` |

LED の規則は、ゴールまでの距離で決めています。出発点はゴールから 1.5 m なので、1.3 m より遠い間（最初の 0.2 m）が「動き出し」、0.05 m 以内が「止まった」です。

自分の課題に取り組むときは、同じ順で、入出力、モデル、報酬を自分のものに置き換えます。

### ひな形を作る

```bash
s1 project new mystop --training
```

```text
/robo-dev-env/workspace/s1/training/mystop/
├── README.md        このフォルダの使い方と制約
├── io.yaml          使う信号と、モデルの入出力
├── training.json    学習の設定
└── project.json     種類の記録
```

この時点では、モデルや学習のコードはまだありません。動くサンプル一式から始めたい場合は、`s1 project new 名前 --training --example goal` で作ると、目標点へ向かう小さなモデルの io.yaml、model.py、train.py が入っていて、そのまま `s1 train` できます。

### モデルの入出力を決める

VS Code で **workspace → s1 → training → mystop → io.yaml** を開き、3 か所を編集して保存します。

1. `inputs:` の下の `pose` と `joints` の行から、行頭の `# ` を外します（字下げの空白 2 個は残します）。
2. `outputs:` の下の `wheel_rates`、`gimbal`、`led_color` の行から、行頭の `# ` を外します。
3. 末尾の `model:` を、下のとおりに書き換えます。

編集後は、`# ` で始まらない行が次のようになります（行の右側の説明は省いています）。

```yaml
robot: s1

inputs:
  pose: /odom
  joints: /joint_states

outputs:
  wheel_rates: /sdk/cmd_wheels
  gimbal: /cmd_gimbal
  led_color: /leds/color

timers:
  control: 50

model:
  inputs:
    - pose.pose.pose.position.x
    - pose.pose.pose.position.y
    - pose.pose.pose.orientation.yaw
    - joints.position.4
    - joints.position.5
  outputs:
    - wheel_rates.data.0
    - wheel_rates.data.1
    - wheel_rates.data.2
    - wheel_rates.data.3
    - gimbal.yaw_speed
    - gimbal.pitch_speed
    - led_color.r
    - led_color.g
    - led_color.b
  timeout_ms: {pose: 200, joints: 200}
```

| 項目 | 書き方 |
|---|---|
| `model.inputs`、`model.outputs` | 「信号名.メッセージのフィールド」。ここに書いた順が、モデルの入力 `x` と出力 `y` の並びになります。1 行に `[a, b]` と並べても、この例のように 1 個ずつ `- ` で書いても同じです |
| 配列 | 最後に `.番号` を付けます（例 `wheel_rates.data.0`） |
| `orientation.yaw` | 四元数からヨー角 rad を SDK が計算して渡します（入力だけ） |
| `timeout_ms` | 書いた入力がこの時間より古いか未受信の間、S1 のアプリは推論をやめ、呼ばれるたびに全出力 0 を送り続けます（[app_io.py](../../../../sdk/policy/app_io.py) の S1 用 `step`。モデルの出力が数値でないときも 0 を送ります）。`default` はほかの入力すべての既定値です。`s1 project new 名前 --training` のひな形は `timeout_ms: {default: 200}` で、どの入力も 200 ms より古いか未受信なら止まります。200 ms なのは、S1 の SIM の目標到達試験（`s1 sim`）が、オドメトリが止まってから 300 ms 以内に速度 0 になることを求めるためです（500 ms では不合格）。目標（`target`）などの入力も同じ時間で止まるので、配信元はくり返し送ります（試験側は SIM の 1 ステップ 20 ms ごと、50 Hz で送ります。[sil.py](../../../../sdk/sim/learning/s1/sil.py)）。`timeout_ms` を書かなかった入力（`default` もない場合）は、最後に届いた値を使い続けます。Microduck のひな形は `default: 500` で、Microduck のアプリは速度 0 を 1 回だけ送ってから送信をやめます（S1 とは動作が違います）。出力に `ball.action` がある S1 のモデル（球の検出）だけは例外で、全出力 0 の代わりに `ball.action` を 1（写っていない）にして送り、最初の入力が届くまでは何も送りません（`action` 0 は「写っている」の意味のため） |
| `timers` | アプリのタイマー。「関数名: 周期 ms」。学習済みモデルを使うアプリでは、最初の行の関数がモデルを呼び、その周期（ここでは 50 ms）がモデルを呼ぶ最短の間隔になります。学習には使いません。変更は不要です |
| `model.trigger` | モデルを呼ぶきっかけ（省略可）。省略すると `model.inputs` の最初の `pose` か `odom` を受信したときに呼びます。受信が周期より短い間隔で届くときは間引き、受信が周期の 1.5 倍より遅れている間はタイマーが呼びます（`timeout_ms` の判定はそのままです）。`trigger: timer` と書くと、タイマーだけで呼びます |

学習用のシミュレーターで使える信号は、次のとおりです。それ以外の入力（たとえば目標点 `target`）は、train.py から `envs.set()` で与えます。

| 向き | 信号 | 学習用のシミュレーターでの扱い |
|---|---|---|
| 入力 | `pose` | 車体の位置 m、向き、速度 |
| 入力 | `imu` | 角速度 rad/s、加速度 |
| 入力 | `joints` | `position.4` がジンバルのヨー角 rad（左が正）、`position.5` がピッチ角 rad（下が正）。`velocity.4`、`velocity.5` はその角速度。0〜3 番（車輪）は使えません |
| 出力 | `velocity`、`cmd_vel`、`wheel_rates` | 車体を動かします。使えるのはどれか 1 つです。S1 の車輪は ±4 rad/s まで（車輪の半径 0.05 m、車体の前後の長さの半分と左右の幅の半分の和 k = 0.20 m）です。`velocity` と `cmd_vel` では、単独なら `linear.x` と `linear.y` は ±0.2 m/s、`angular.z` は ±1.0 rad/s、組み合わせると \|linear.x\| + \|linear.y\| + 0.2×\|angular.z\| ≤ 0.2 です。`wheel_rates` は ±4 rad/s です。これを超える出力では学習が止まる（`expected four wheel rates in [-4, 4] rad/s`）ので、model.py の区画 `compute` で出力を範囲に収めます（例 `torch.tanh(…) * 0.2`） |
| 出力 | `gimbal` | `yaw_speed`、`pitch_speed`（rad/s）。実機と同じく、合成した速さは 180 度/s まで、ヨーは ±250 度、ピッチは上 35 度から下 20 度までで止まり、指令が 0.3 秒届かないと止まります |
| 出力 | `led_color` | `r`、`g`、`b`（0〜1）。最後に指令した色を `envs.led` で読めます。実機と同じく、0〜1 の外の値を含む指令は無視されます |

### コードを生成する

```bash
s1 project generate mystop
```

```text
  x[0] pose.pose.pose.position.x
  x[1] pose.pose.pose.position.y
  x[2] pose.pose.pose.orientation.yaw
  x[3] joints.position.4
  x[4] joints.position.5
  y[0] wheel_rates.data.0
  y[1] wheel_rates.data.1
  y[2] wheel_rates.data.2
  y[3] wheel_rates.data.3
  y[4] gimbal.yaw_speed
  y[5] gimbal.pitch_speed
  y[6] led_color.r
  y[7] led_color.g
  y[8] led_color.b
更新: model.py train.py
```

io.yaml を検査して `x` と `y` の並びを表示し、model.py と train.py を作ります。SDK が使うクラスと関数の名前と引数、入力を変数に取り出す行、出力を返す行は、io.yaml から自動生成されます。自分で書くのは、`USER CODE BEGIN` から `USER CODE END` までの区画の中だけです。

| ファイル | 自動生成される部分 | 自分で書く区画 |
|---|---|---|
| model.py | `class Model(torch.nn.Module)` と `forward(self, x)` の定義、`x` を変数に取り出す行、出力の変数をまとめて返す行 | `definitions`（import、定数）、`layers`（層を作る）、`compute`（計算の中身） |
| train.py | `train(run)` と `evaluate(model, run)` の定義 | `definitions`（課題、報酬、重みの探し方）、`train`、`evaluate`（それぞれの中身） |

入力と出力の変数名は、io.yaml の書き方から決まります。この例では、入力が `pose_x`、`pose_y`、`pose_yaw`、`joints_position_4`、`joints_position_5`、出力が `wheel_rates_data_0`〜`wheel_rates_data_3`、`gimbal_yaw_speed`、`gimbal_pitch_speed`、`led_color_r`、`led_color_g`、`led_color_b` です。各ファイルの先頭に一覧が入ります。あとで io.yaml を変えて実行し直すと、自動生成の部分だけが作り直され、区画の中は残ります。

### モデルを書く

モデルは **model.py** に、PyTorch の `torch.nn.Module` として書きます。前処理、ネットワーク、後処理をすべて区画 `compute` に書き、層の数や形は自由です。ここに書いた計算が、そのままロボットで動きます。

**model.py** を開き、3 つの区画を次の内容に置き換えて保存します。区画の外（`class Model(torch.nn.Module):` の行など）は、そのままにします。

```python
# USER CODE BEGIN definitions
import math

HIDDEN = 24                 # 隠れ層の大きさ
GOAL_X, GOAL_Y = 1.5, 0.0   # 止まる位置 m。odom 座標（出発点の 1.5 m 前）
START = 1.3                 # ゴールまでの距離がこれより遠い間を「動き出し」とする m
STOP = 0.05                 # ゴールからこの距離 m 以内に入ったら車輪を止める
CAMERA = 0.25               # ジンバルの高さ m。床のゴールを見下ろす角度に使う
PITCH_MAX = math.radians(20)  # ジンバルを下に向けられる限界 rad
WHEEL_RATE = 4.0            # 車輪の角速度の上限 rad/s
GIMBAL_RATE = 1.0           # ジンバルの角速度の上限 rad/s
# USER CODE END definitions
```

```python
        # USER CODE BEGIN layers
        self.hidden1 = torch.nn.Linear(8, HIDDEN)       # 特徴 8 → 隠れ層
        self.hidden2 = torch.nn.Linear(HIDDEN, HIDDEN)  # 隠れ層 → 隠れ層
        self.wheels = torch.nn.Linear(HIDDEN, 4)        # 車輪 4 個の角速度
        self.gimbal = torch.nn.Linear(HIDDEN, 2)        # ジンバルのヨーとピッチの角速度
        self.led = torch.nn.Linear(HIDDEN, 3)           # LED の赤・緑・青
        # USER CODE END layers
```

```python
        # USER CODE BEGIN compute
        gimbal_yaw, gimbal_pitch = joints_position_4, joints_position_5
        # 前処理。ゴールを車体から見た位置（前が bx、左が by）と距離にする
        dx, dy = GOAL_X - pose_x, GOAL_Y - pose_y
        c, s = torch.cos(pose_yaw), torch.sin(pose_yaw)
        bx, by = c*dx + s*dy, c*dy - s*dx
        distance = torch.sqrt(bx*bx + by*by + 1e-12)
        scale = torch.clamp(distance, min=0.2)
        look = torch.atan2(by, bx) - gimbal_yaw  # ジンバルから見たゴールの方向 rad（ヨー）
        zero = torch.zeros_like(distance)
        down = torch.clamp(torch.atan2(zero + CAMERA, distance), max=PITCH_MAX)  # 床のゴールを見下ろす角度 rad
        aim = down - gimbal_pitch                # ジンバルのピッチをあとどれだけ下げるか rad
        starting = distance > START  # 動き出し。LED の緑と青の境目
        moving = distance > STOP     # ゴールに着いたら車輪を止める。LED の青と赤の境目
        feature = torch.stack([bx/scale, by/scale, distance/1.5, torch.sin(look), torch.cos(look), aim/PITCH_MAX,
                               torch.where(starting, zero + 1., zero), torch.where(moving, zero + 1., zero)],
                              dim=1)  # 形 (N, 8)
        # ネットワーク。隠れ層 2 段を 3 つの出力の層が共有する
        h = torch.tanh(self.hidden2(torch.tanh(self.hidden1(feature))))
        # 後処理。出力を使える範囲に収める
        wheels = WHEEL_RATE*torch.tanh(self.wheels(h))    # 形 (N, 4)。±4 rad/s
        gimbal = GIMBAL_RATE*torch.tanh(self.gimbal(h))   # 形 (N, 2)。±1 rad/s
        led = torch.sigmoid(self.led(h))                  # 形 (N, 3)。0〜1
        wheel_rates_data_0 = torch.where(moving, wheels[:, 0], zero)
        wheel_rates_data_1 = torch.where(moving, wheels[:, 1], zero)
        wheel_rates_data_2 = torch.where(moving, wheels[:, 2], zero)
        wheel_rates_data_3 = torch.where(moving, wheels[:, 3], zero)
        gimbal_yaw_speed, gimbal_pitch_speed = gimbal[:, 0], gimbal[:, 1]
        led_color_r, led_color_g, led_color_b = led[:, 0], led[:, 1], led[:, 2]
        # USER CODE END compute
```

書き終えると、`Model` は次の形になります。区画の前後の行が自動生成の部分です。

```text
class Model(torch.nn.Module):
    def __init__(self):
        super().__init__()
        # USER CODE BEGIN layers
        （自分の層）
        # USER CODE END layers

    def forward(self, x):                           ← x は形 (N, 5) のテンソル
        pose_x = x[:, 0]                            ← 自動生成。入力を変数に取り出す。形 (N,)
        （残りの入力 4 個も同じ）
        wheel_rates_data_0 = torch.zeros_like(x[:, 0])   ← 自動生成。出力の変数
        （残りの出力 8 個も同じ）
        # USER CODE BEGIN compute
        （自分の計算。出力の変数に結果を入れる）
        # USER CODE END compute
        return torch.stack([wheel_rates_data_0, ...], dim=1)   ← 自動生成。出力をまとめて返す。形 (N, 9)
```

- N は、同時に計算する車体の数です（学習中は並列数、ロボットでは 1）。入力の変数と出力の変数は、形 `(N,)` のテンソルです。層に渡すときは `torch.stack([...], dim=1)` で形 `(N, 個数)` にまとめ、層の出力からは `[:, 番号]` で取り出します。
- 学習する重みは、区画 `layers` で作った層が持っています。この例では 8×24+24、24×24+24、24×4+4、24×2+2、24×3+3 の合計 1,041 個です。隠れ層 2 段は 3 つの出力層が共有しているので、「ゴールまでの距離」のような途中の計算を、車輪、ジンバル、LED のどれもが使えます。

この例のモデルで工夫している点は、次の 4 つです。どれも、ネットワークが学ぶことを減らすためのものです。

| 工夫 | 内容と理由 |
|---|---|
| 前処理で、課題に合った特徴にする | 位置と向きをそのまま入れず、「車体から見たゴールの方向と距離」「ジンバルから見たゴールの方向」に直してから入れています。座標の変換はネットワークに学ばせるより、式で書くほうが確実です。角度は `sin` と `cos` にして、-π と π の境目で値が飛ばないようにしています |
| 規則の境目を特徴に入れる | LED の色は「動き出しの間」「止まったら」という条件で変わります。動き出しかどうか（`starting`）と、止まったかどうか（`moving`）を 0 か 1 の特徴として入れておくと、ネットワークは距離の細かい値から境目を探さなくて済みます |
| 目標との差を特徴に入れる | ジンバルは、ヨーは `look`（ゴールの方向との差）、ピッチは `aim`（見下ろす角度との差）を特徴にしています。差が入力にあれば、ネットワークは「差に応じた速さで動かす」ことだけを学べば済みます |
| 確実に守らせたいことは後処理に書く | 「ゴールに着いたら車輪を止める」は、`torch.where(moving, ..., zero)` で後処理に書いています。学習に任せると、止まる位置の近くで小さく動き続けることがあります。必ず守らせたい決まりは式で書き、学習には「どう近づくか」だけを任せます。出力の範囲（車輪 ±4 rad/s、ジンバル ±1 rad/s、LED 0〜1）も、`tanh` と `sigmoid` で後処理として収めています |

ロボットで動く C のコードは、このファイルから自動で作られます。そのために、区画 `compute` には次の決まりがあります。

| 決まり | 理由と書き方 |
|---|---|
| テンソルの値による `if` を書かない | ONNX への書き出しは `forward()` を 1 回実行して、通った計算だけを記録します。`if distance > 0.05:` と書くと、その 1 回で通った側だけがロボットで動きます。値による分岐は `torch.where(条件, 真のときの値, 偽のときの値)` で書きます |
| 計算は `torch` の関数で書く | テンソルを `float()` や numpy に直すと、その値が定数として記録されます。`math.pi` のような定数は使えます |
| 前回の値を覚えない | 入力だけから出力が決まる計算にします（RNN などは使えません）。覚えたい値は入力に加えます。この例の LED の規則を「時間」ではなく「ゴールまでの距離」で決めているのは、このためです |
| ONNX と onnx2c が扱える演算を使う | `Linear`、`tanh`、`relu`、`sigmoid`、`sin`、`cos`、`atan2`、`sqrt`、`abs`、`exp`、`clamp`、`where`、四則演算、`stack`、`cat` などは使えます。確認済みの一覧はプロジェクトの README.md にあります。使えない演算があると、`s1 train` の最後にエラーで知らされます |

### 学習の方法を書く

**train.py** に、課題（試行の条件）、報酬、重みの探し方を書きます。`s1 train` は `train(run)` を呼び、返された学習済みの `Model` を保存します。その前に `evaluate(model, run)` を呼び、返された成績を記録します。この 2 つの関数の定義は自動生成されていて、自分で書くのは中身と、そこから使う関数です。

学習は、複数の車体を同時に進めて行います。`run.envs()` が返す `envs` は、並列数（training.json の `parallel`。初期値は 16）ぶんの車体をまとめて扱う環境で、値はどれも「車体ごとに 1 行」の numpy の配列です。たとえば `envs.observe()` は形 (16, 5)、`envs.x` は長さ 16 の配列、`envs.led` は形 (16, 3) になります。報酬も、車体ごとの値を配列で計算します。`run.envs(tensors=True)` で作ると、同じ値が PyTorch のテンソル（`run.torch_device` の上）になります（使い分けはこの章の「[GPU と CPU を選ぶ](#gpu-と-cpu-を選ぶ)」。この章の例とサンプルは numpy の配列で書いています）。

生成された train.py には、重みの数が少ないモデル向けの探し方（交差エントロピー法）が入っています。この例のモデルは重みが約 1,000 個あり、その方法では学習しきれなかったので、勾配を使う PPO に書き換えます（経緯は「うまくいかなかった点と直し方」にあります）。**train.py** を開き、3 つの区画を、生成された内容ごと次の内容に置き換えて保存します。

```python
# USER CODE BEGIN definitions
from model import GOAL_X, GOAL_Y, START, STOP, CAMERA, PITCH_MAX, WHEEL_RATE, GIMBAL_RATE

DT = 0.2         # モデルを呼ぶ間隔 s
DURATION = 14.0  # 1 試行の最長時間 s
STEPS = round(DURATION/DT)
TURN = 2.0       # 車体が 1 rad 回るごとの減点
AIM = 2.0        # 評価では、出発からこの時間まではジンバルを向ける時間として誤差を数えない s
MARGIN = 0.05    # 学習では、ジンバルのずれがこの値 rad（合格の 0.1 rad の半分）を超えたぶんを重く減点する
EVALUATION_ENGINE = None  # 評価に使うシミュレーター。None は学習したもの（training.json の engine）、'planar' は平面
GREEN, BLUE, RED = np.array([0., 1., 0.]), np.array([0., 0., 1.]), np.array([1., 0., 0.])
# 出力 9 個（車輪 4、ジンバル 2、LED 3）の大きさを ±1 程度にそろえる係数と、機体に渡せる範囲
SCALE = np.array([WHEEL_RATE]*4 + [GIMBAL_RATE]*2 + [1.]*3, dtype=np.float32)
LOW = np.array([-WHEEL_RATE]*4 + [-GIMBAL_RATE]*2 + [0.]*3, dtype=np.float32)
HIGH = np.array([WHEEL_RATE]*4 + [GIMBAL_RATE]*2 + [1.]*3, dtype=np.float32)
torch.set_num_threads(1)  # CPU で計算するとき、小さなモデルは 1 スレッドのほうが速い

def tasks(rng, count):
    """count 台ぶんの試行の条件。出発点を少しずらし、車体の向きも変える。
    半分の車体は道の途中から始めて、ゴールの近くと止まったあとの場面を増やす。"""
    x = np.where(rng.random(count) < 0.5, rng.uniform(-0.1, 0.1, count), rng.uniform(0.1, 1.4, count))
    return dict(x=x, y=rng.uniform(-0.1, 0.1, count), yaw=rng.uniform(-0.6, 0.6, count))

def distance(envs):
    """ゴールまでの距離 m。"""
    return np.hypot(GOAL_X - envs.x, GOAL_Y - envs.y)

def led_target(d):
    """LED の規則。動き出しは緑、走っている間は青、止まったら赤。形 (車体の数, 3)。"""
    d = d[:, None]
    return np.where(d > START, GREEN, np.where(d > STOP, BLUE, RED))

def gimbal_error(envs):
    """ジンバルがゴールを向く角度からのずれ rad（ヨーとピッチの合計）。"""
    d = distance(envs)
    bearing = np.arctan2(GOAL_Y - envs.y, GOAL_X - envs.x) - envs.yaw   # 車体から見たゴールの方向
    yaw = bearing - envs.gimbal_yaw
    yaw = np.abs(np.arctan2(np.sin(yaw), np.cos(yaw)))*(d > 0.1)        # ゴールの上では方向が決まらない
    pitch = np.minimum(np.arctan2(CAMERA, d), PITCH_MAX)          # 床のゴールを見下ろす角度（下が正）
    return yaw + np.abs(pitch - envs.gimbal_pitch)

def turned(envs, conditions):
    """車体の向きが、出発のときからどれだけ変わったか rad。"""
    turn = envs.yaw - conditions['yaw']
    return np.abs(np.arctan2(np.sin(turn), np.cos(turn)))

def reward(envs, previous, previous_yaw):
    """1 ステップの報酬。previous は 1 ステップ前のゴールまでの距離、previous_yaw は 1 ステップ前の車体の向き。"""
    d = distance(envs)
    step = DT/DURATION
    move = (previous - d)/1.5 - step*np.minimum(d/1.5, 1.)          # 近づいたぶん。遠いままなら減点
    error = gimbal_error(envs)
    look = -2.*step*(error + 4.*np.maximum(error - MARGIN, 0.))      # ジンバルのずれを減点。MARGIN を超えたぶんは 5 倍
    light = -4.*step*np.abs(envs.led - led_target(d)).mean(axis=1)  # LED の色が規則と違うと減点
    turn = envs.yaw - previous_yaw
    turn = -TURN*np.abs(np.arctan2(np.sin(turn), np.cos(turn)))        # このステップで車体が回ったぶんを減点
    return move + look + light + turn

class Critic(torch.nn.Module):
    """学習のときだけ使う。いまの状態から、このあと得られる報酬の合計を予想する（ロボットには載らない）。"""
    def __init__(self):
        super().__init__()
        self.net = torch.nn.Sequential(torch.nn.Linear(7, 64), torch.nn.Tanh(), torch.nn.Linear(64, 64),
                                       torch.nn.Tanh(), torch.nn.Linear(64, 1))

    def forward(self, x, time):
        # モデルの入力 5 個（位置は m、角度は rad）に、sin と cos に直した向きと経過時間を足す
        feature = torch.stack([x[:, 0], x[:, 1], torch.sin(x[:, 2]), torch.cos(x[:, 2]), x[:, 3], x[:, 4], time], dim=1)
        return self.net(feature)[:, 0]

def rollout(model, envs, conditions, noise=None, rng=None):
    """全部の車体で同時に 1 試行ずつ走らせ、記録を返します。
    noise（出力ごとの標準偏差）を渡すと、モデルの出力にばらつきを足して、いろいろな動きを試します。"""
    envs.reset(conditions['x'], conditions['y'], conditions['yaw'])
    count = envs.count
    device = next(model.parameters()).device   # モデルが置かれている装置（CPU か GPU）
    active = np.ones(count, dtype=bool)    # 壁に当たっていない車体
    arrived = np.zeros(count, dtype=bool)
    xs, actions, rewards, alive = [], [], [], []
    light, look = np.zeros(count), np.zeros(count)
    first, first_steps = 0., 0   # 動き出しの間だけの LED の色の差
    previous, previous_yaw = distance(envs), envs.yaw.copy()
    for index in range(STEPS):
        x = envs.observe()
        with torch.no_grad():
            action = model(torch.from_numpy(x).to(device)).cpu().numpy()/SCALE   # ±1 程度にそろえた出力
        if noise is not None:
            action = action + noise*rng.standard_normal(action.shape).astype(np.float32)
            action[:, :4] *= (previous > STOP)[:, None]         # 止まったあとの車輪は揺らさない
        command = np.clip(action*SCALE, LOW, HIGH)              # 機体に渡せる範囲に収める
        command[~active] = 0.
        envs.act(command)
        envs.step(DT)
        d = distance(envs)
        r = reward(envs, previous, previous_yaw)
        r += 1.*(~arrived & (d <= STOP))   # 到着の加点（1 回だけ）
        r -= 2.*envs.contact               # 壁に当たったら減点して、その車体の試行を終える
        xs.append(x); actions.append(action); rewards.append(r*active); alive.append(active.copy())
        arrived |= active & (d <= STOP)
        active &= ~envs.contact
        wrong = np.abs(envs.led - led_target(d)).mean(axis=1)
        light += wrong
        first, first_steps = first + wrong[d > START].sum(), first_steps + int((d > START).sum())
        if index*DT >= AIM:
            look += gimbal_error(envs)
        previous, previous_yaw = d, envs.yaw.copy()
    envs.stop()
    return dict(x=np.stack(xs), action=np.stack(actions), reward=np.stack(rewards).astype(np.float32),
                alive=np.stack(alive), arrived=arrived & active, distance=distance(envs),
                light=light/STEPS, look=look/(STEPS - round(AIM/DT)),
                turn=turned(envs, conditions), first=first/max(1, first_steps))

def improve(model, critic, optimizer, data, noise, rng, epochs=8, batch=512, gamma=0.99, lam=0.95, clip=0.2, limit=0.02):
    """PPO。rollout の記録から、よかった動きの確率を上げる向きにモデルの重みを少し動かします。"""
    steps, count = data['reward'].shape
    device = next(model.parameters()).device                # 記録を、モデルと同じ装置（CPU か GPU）に置く
    x = torch.from_numpy(data['x']).to(device)              # 形 (ステップ数, 車体の数, 入力数)
    action = torch.from_numpy(data['action']).to(device)
    alive = torch.from_numpy(data['alive']).to(device)
    time = (torch.arange(steps, dtype=torch.float32, device=device)/steps)[:, None].expand(steps, count)
    scale = torch.from_numpy(SCALE).to(device)
    with torch.no_grad():
        value = critic(x.reshape(-1, x.shape[-1]), time.reshape(-1)).reshape(steps, count)
        old = torch.distributions.Normal(model(x.reshape(-1, x.shape[-1]))/scale, noise)
        old_logp = old.log_prob(action.reshape(-1, action.shape[-1])).sum(dim=1)
    # 実際に得た報酬が critic の予想よりどれだけよかったか（advantage）を、後ろのステップから求める（GAE）
    reward = torch.from_numpy(data['reward']).to(device)
    advantage = torch.zeros(steps, count, device=device)
    following, next_value = torch.zeros(count, device=device), torch.zeros(count, device=device)
    for t in reversed(range(steps)):
        delta = reward[t] + gamma*next_value - value[t]
        following = delta + gamma*lam*following
        following, next_value = following*alive[t], value[t]*alive[t]   # 試行が終わった車体は 0
        advantage[t] = following
    target = (advantage + value).reshape(-1)
    keep = alive.reshape(-1).nonzero()[:, 0]                # 試行が続いていたステップだけを使う
    flat_x, flat_time, flat_action = x.reshape(-1, x.shape[-1]), time.reshape(-1), action.reshape(-1, action.shape[-1])
    advantage = advantage.reshape(-1)
    advantage = (advantage - advantage[keep].mean())/(advantage[keep].std() + 1e-8)
    for _ in range(epochs):
        order = keep[torch.from_numpy(rng.permutation(len(keep))).to(device)]
        for start in range(0, len(order), batch):
            rows = order[start:start+batch]
            now = torch.distributions.Normal(model(flat_x[rows])/scale, noise)
            # モデルの出力が、ばらつきの幅に比べて大きく変わったら、この回の更新を終える（変えすぎを防ぐ）
            if ((now.mean - old.mean[rows])**2).sum(dim=1).mean()/(2*noise**2) > limit:
                return
            ratio = (now.log_prob(flat_action[rows]).sum(dim=1) - old_logp[rows]).exp()
            gain = torch.minimum(ratio*advantage[rows], ratio.clamp(1-clip, 1+clip)*advantage[rows]).mean()
            error = (critic(flat_x[rows], flat_time[rows]) - target[rows]).pow(2).mean()
            optimizer.zero_grad()
            (-gain + 0.5*error).backward()
            optimizer.step()

def learn(run, model, critic, envs, iterations, rate, noise, rng):
    """rollout と improve をくり返します。1 回ごとに、条件の違う試行を envs.count 台で同時に走らせます。
    noise は出力に足すばらつきの大きさ（最初, 最後）。はじめは大きく試し、だんだん小さくします。"""
    optimizer = torch.optim.Adam([*model.parameters(), *critic.parameters()], lr=rate)
    for iteration in range(iterations):
        spread = noise[0] + (noise[1] - noise[0])*iteration/max(1, iterations - 1)
        for group in optimizer.param_groups:
            group['lr'] = rate*spread/noise[0]  # ばらつきを小さくするのに合わせて、重みを動かす幅も小さくする
        data = rollout(model, envs, tasks(rng, envs.count), noise=spread, rng=rng)
        improve(model, critic, optimizer, data, spread, rng)
        run.log(iteration=iteration+1, engine=envs.engine, parallel=envs.count,
                mean_return=float(data['reward'].sum(axis=0).mean()), arrived=int(data['arrived'].sum()),
                noise=round(spread, 3), led_error=float(data['light'].mean()), gimbal_error=float(data['look'].mean()))
# USER CODE END definitions
```

```python
    # USER CODE BEGIN train
    torch.manual_seed(run.seed)
    rng = np.random.default_rng(run.seed)
    model, critic = Model().to(run.torch_device), Critic().to(run.torch_device)  # device が gpu なら GPU に置く
    learn(run, model, critic, run.envs('planar', 64), iterations=300, rate=1e-3, noise=(0.3, 0.05), rng=rng)
    if run.engine != 'planar':  # 物理シミュレーターで仕上げる
        learn(run, model, critic, run.envs(), run.physics_generations, rate=2e-4, noise=(0.05, 0.05), rng=rng)
    return model
    # USER CODE END train
```

```python
    # USER CODE BEGIN evaluate
    engine = EVALUATION_ENGINE or run.engine   # 学習したシミュレーターの車体 32 台で試す
    envs = run.envs(engine, 32)
    result = rollout(model, envs, tasks(np.random.default_rng(20261216), envs.count))
    good = result['arrived'] & (result['light'] < 0.1) & (result['look'] < 0.1)
    return dict(engine=engine, episodes=envs.count, successes=int(good.sum()), arrived=int(result['arrived'].sum()),
                mean_distance_m=float(result['distance'].mean()), mean_led_error=float(result['light'].mean()),
                start_led_error=float(result['first']),
                mean_gimbal_error_rad=float(result['look'].mean()),
                mean_turn_rad=float(result['turn'].mean()))
    # USER CODE END evaluate
```

`import numpy as np`、`import torch`、`from model import Model` は、区画の外に自動生成されています。

| 関数 | 内容 |
|---|---|
| `tasks()` | 車体の台数ぶんの試行の条件。出発点と最初の向きを乱数で決めます。半分の車体は道の途中から始めます |
| `led_target()`、`gimbal_error()`、`turned()` | 報酬と評価に使う量。LED の規則どおりの色、ジンバルの向きのずれ、車体の向きの変化 |
| `reward()` | 1 ステップごとの報酬（車体ごとの配列）。決め方は次の「報酬を設計する」で説明します |
| `Critic` | 学習のときだけ使う、もう 1 つの小さなネットワーク。いまの状態から、このあと得られる報酬の合計を予想します。ロボットには載りません |
| `rollout()` | 全部の車体で同時に 1 試行ずつ走らせて、入力、出力、報酬を記録します。`noise` を渡すと、モデルの出力にばらつきを足して、少しずつ違う動きを試します |
| `improve()` | PPO の計算。`rollout()` の記録から、モデルと `Critic` の重みを少し動かします |
| `learn()` | `rollout()` と `improve()` を決めた回数くり返します |
| `train()` | `Model` と `Critic` を作って `run.torch_device`（training.json の device で決まる装置）に置き、まず軽い平面シミュレーターの 64 台で 300 回、続けて物理シミュレーターで `physics_generations` 回学習して、その `Model` を返します |
| `evaluate()` | 学習したシミュレーター（training.json の engine）の車体 32 台で、ばらつきを足さずに 1 回ずつ試し、成功の条件を満たした台数を数えます。`EVALUATION_ENGINE = 'planar'` にすると、速い平面シミュレーターで数えます |

PPO は、次の考え方で重みを動かします。

1. モデルの出力にばらつき（正規分布の乱数）を足して走らせます。同じ状態でも、少しずつ違う動きが試されます。
2. `Critic` の予想より報酬が多かった動きは「よかった動き」、少なかった動きは「悪かった動き」です。この差を advantage と呼びます。
3. よかった動きが出やすく、悪かった動きが出にくくなる向きに、モデルの重みを勾配で動かします。同時に、`Critic` の予想を実際の報酬に近づけます。
4. 1 回の更新でモデルを変えすぎると、せっかく覚えた動きが壊れます。PPO は、更新の前後で動きの出やすさの比が 0.8〜1.2 倍を超えるぶんを、得として数えません（`clip=0.2`）。この例ではさらに、モデルの出力がばらつきの幅に比べて大きく変わったら、その回の更新を打ち切ります（`limit=0.02`）。

ばらつきの大きさ（`noise`）は、学習の初めは 0.3、終わりは 0.05 と、回を追って小さくしています。初めは大きく試して良い動きを探し、終わりは小さくして動きを仕上げます。重みを動かす幅（学習率）も、ばらつきに合わせて小さくしています。値は、出力を ±1 の範囲にそろえた単位（`SCALE` で割った値）です。車輪なら 0.3 は 1.2 rad/s に当たります。

train.py から使えるものは次のとおりです。`envs` の値は、どれも車体ごとに 1 行の配列です。

| 使えるもの | 内容 |
|---|---|
| `run.envs()`、`run.envs('planar')` | 選んだ物理シミュレーターの車体を並列数ぶん同時に進める環境、軽い平面シミュレーターの環境。`run.envs('planar', 64)` のように台数を指定することもできます |
| `run.parallel` | 並列数（training.json の `parallel`） |
| `envs.count` | 車体の数 |
| `envs.reset(x, y, yaw)` | 試行の開始位置 m と向き rad。数値 1 個か、長さ `envs.count` の配列。ジンバルは正面に戻り、LED は起動時の色に戻ります |
| `envs.set('target', x=..., y=...)` | 学習用のシミュレーターが作らない入力を与える（この例では使いません） |
| `run.envs('mujoco', world='ball')`、`envs.ball(x, y)` | 赤い球が 1 個ある世界の環境と、球を置く位置 m。モデルの入力が `camera_yuy2.data.*` のとき、`envs.observe()` は MuJoCo で描画したカメラ画像です（形 (車体の数, 460800)）。位置は `envs.ball_x`、`envs.ball_y` で読めます |
| `envs.marker()` | 同じ環境で、球がカメラにどう写っているか（形 (車体の数, 4)。`ball` の `action`、`position.x`、`position.y`、`scale`）。MuJoCo のセグメンテーション描画から求めます。出力が `ball.*` の検出モデルの正解に使います。モデルの入力に `ball.action` などを選ぶと、同じ値が `envs.observe()` に入ります |
| `envs.observe()`、`envs.act(y)`、`envs.step(dt)` | モデルの入力 `x`（形 (車体の数, 入力数)）を得る、出力 `y`（形 (車体の数, 出力数)）を機体に与える、全部の車体を `dt` 秒進める |
| `envs.x`、`envs.y`、`envs.yaw` | 車体の位置 m と向き rad（長さ `envs.count` の配列）。報酬に使えます |
| `envs.gimbal_yaw`、`envs.gimbal_pitch` | ジンバルのヨー角（左が正）とピッチ角（下が正）rad |
| `envs.led` | 最後に指令した LED の色。形 (車体の数, 3)。赤・緑・青の順で 0〜1 |
| `envs.contact` | このステップで壁に当たった車体が `True` の配列 |
| `run.envs(tensors=True)` | 値が PyTorch のテンソル（`run.torch_device` の上）の環境。`envs.observe()` が float32 のテンソルを返し、`envs.act()` はテンソルを受け取り、`envs.x` などもテンソルです。`envs.device` が装置です |
| `run.randomize(...)`、`run.envs(randomize=...)` | 観測の雑音、出力の遅れ、摩擦・質量・駆動力のばらつきを入れる（「ばらつきを入れて学習する」）。`randomize=False` の環境には入りません |
| `run.torch_device` | モデルを置く装置（`torch.device`）。`Model().to(run.torch_device)` のように使います。実際に使う装置（`run.device`）が gpu のとき GPU、cpu のとき CPU です |
| `run.seed`、`run.physics_generations` | 乱数の初期値、training.json の値 |
| `run.log(...)` | metrics.jsonl に 1 行記録 |

ジンバルと LED は、どのシミュレーターでも同じ計算（指令された角速度を足していく、指令された色を覚える）で動きます。車体を 1 台だけ動かす `run.env()` もありますが、ジンバルと LED を使うモデルは `run.envs()` で学習します。

### 報酬を設計する

報酬は、「どの動きが良いか」を比べるための点数です。PPO は、報酬の合計が増える向きにモデルを変えるだけなので、モデルは報酬に書いたことしか学びません。次の順で決めます。

**1　成功の条件を先に数値で決める**　報酬より先に、「できた」と言える条件を決めて `evaluate()` に書きます。この例では、次の 3 つをすべて満たすことです。報酬の合計は目安でしかないので、学習がうまくいったかどうかは、この成功数で判断します。

| 条件 | 数値 |
|---|---|
| ゴールに着いて止まる | 壁に当たらず、ゴールから 0.05 m 以内に入る |
| LED が規則どおり | 規則の色との差（赤・緑・青の差の平均）の、1 試行の平均が 0.1 未満。動き出しの間だけの差（`start_led_error`）も別に記録します |
| ジンバルがゴールを向く | 向きのずれ（ヨーとピッチの合計）の平均が 0.1 rad 未満。出発から 2 秒は、ジンバルを向ける時間として数えません |

**2　報酬に使える量を確かめる**　報酬は、モデルの入力に限らず、シミュレーターが知っている値を使って構いません。

| 量 | 書き方 |
|---|---|
| 車体の位置 m、向き rad | `envs.x`、`envs.y`、`envs.yaw` |
| ジンバルの角度 rad | `envs.gimbal_yaw`、`envs.gimbal_pitch` |
| LED の色 | `envs.led` |
| このステップで壁に当たったか | `envs.contact` |
| モデルが見ている入力 | `envs.observe()`（列は io.yaml の `model.inputs` の順） |
| モデルが出した指令 | `rollout()` の中の `command` |
| 経過時間 | `rollout()` のループの回数 × `DT` |

どれも車体ごとの配列なので、`if` の代わりに `np.where(条件, 真のときの値, 偽のときの値)` を使います。

**3　主目的は、毎ステップの「近づいたぶん」で与える**　成功したときだけ加点する報酬（疎な報酬）にすると、学習の初めはどの動きも 0 点で差が付かず、学習が進みません。目的にどれだけ近づいたかを毎ステップ点数にします（密な報酬）。この例の `move` がそれで、1 ステップでゴールに近づいた距離を 1.5 m で割って足します。出発点からゴールまで進むと、合計がちょうど 1 になります。さらに、ゴールから遠い間は毎ステップ少し減点しているので、速く着くほど合計が高くなります。

**4　ほかの目的は、同じ物差しにそろえて足す**　この例の報酬は、4 つの項の合計です。どの項も、係数を掛ける前の 1 試行の合計が ±1 程度になるようにしてあります。毎ステップ引く項には `step = DT/DURATION` を掛けて、「1 試行のあいだずっと最悪だったら −1」にしています。物差しがそろっていると、係数がそのまま「どれを重く見るか」になります。

| 項 | 式 | 1 試行の合計の目安 | 係数と理由 |
|---|---|---|---|
| `move` | 近づいた距離 / 1.5 − `step` × 残りの距離 / 1.5 | ゴールまで進むと +1 | 1。主目的 |
| `look` | −`step` ×（ジンバルの向きのずれ rad ＋ 4 × `MARGIN` を超えたぶん） | ずっと 1 rad ずれていると約 −4.8 | 2。1 では、乱数によってジンバルの精度が揃わなかったため。`MARGIN`（0.05 rad）を超えたぶんを重くするのは、合格の基準 0.1 rad より厳しい目標で学習させるため（「うまくいかなかった点と直し方」の 9） |
| `light` | −`step` × LED の色の差（0〜1） | ずっと違う色だと −1 | 4。色の差は、灰色のような中間の色でも 0.5 程度にしかならず、他の項より小さくなりやすいため |
| `turn` | −このステップで車体が回った角度 rad | 合計 1 rad 回ると −1 | 2（`TURN`）。回ったぶんだけ、その場で減点します |

**5　報酬は、そのステップの状態と動きだけで決まる量にする**　`turn` は「出発のときの向きからの変化」ではなく、「このステップで回った角度」で減点しています。モデルも `Critic` も、入力に出発のときの向きを持っていません。出発のときの向きで報酬を決めると、同じ入力でも車体によって報酬が違うことになり、`Critic` が予想を立てられず、学習が不安定になります（「うまくいかなかった点と直し方」の 6）。1 ステップ前の値との差は、`rollout()` で覚えておいて `reward()` に渡します。

**6　1 回きりの出来事は、その場で加点・減点する**　ゴールに初めて入ったステップで +1、壁に当たったステップで −2 を足し、壁に当たった車体の試行はそこで打ち切ります。毎ステップの報酬が負のときは、早く打ち切られたほうが合計が高くなるので、打ち切りに減点がないと「わざと壁に当たる」動きを覚えてしまいます。減点は、進まずに最後まで過ごした場合の `move` の合計（−1）より大きくします。

**7　試行の条件を広く取る**　`tasks()` が作る条件の範囲でしか、モデルは試されません。この例では、出発点を ±0.1 m、最初の向きを ±0.6 rad の範囲でずらしています。また、半分の車体は道の途中（ゴールの 0.1〜1.4 m 手前）から始めます。出発点からだけ始めると、ゴールの近くや止まったあとの場面は 1 試行の最後にしか現れず、そこでの動き（LED を赤にする、ジンバルを真下近くに向ける）を学ぶ機会が少なくなるためです。

**8　報酬に書いていないことは、守られないと考える**　学習のあとは、成功数だけでなく、実際の動きを見ます。この例では、最初は `turn` の項がなく、成功数は 32 台すべてでしたが、車体が走りながら平均 1.8 rad（約 100 度）回っていました。ゴールに着くこと、ジンバルを向けること、LED の色は報酬にあっても、「まっすぐ走る」はどこにも書いていなかったからです。気になった点は、1 つずつ項を足して直します。

学習のあと、次の 3 つを見ます。

| 見るもの | 場所 | 読み方 |
|---|---|---|
| 学習の推移 | `metrics.jsonl` の `mean_return`、`arrived`、`led_error`、`gimbal_error` | `mean_return`（報酬の合計の平均）が回を追って上がり、`arrived`（着いた台数）が車体の数に近づけば進んでいます。途中で `arrived` が大きく減るときは、ばらつき（`noise`）が大きすぎます |
| 成功数 | `manifest.json` の `evaluation` | 報酬は上がるのに成功数が増えないときは、報酬が目的とずれています。どの条件で落ちているかを `mean_led_error` などで確かめ、その項の係数を上げます |
| 実際の動き | `s1 sim アプリ名 --live` | 回る、振動する、遠回りする、といった成功数に表れない問題を見つけて、項を足します |

学習は乱数を使うので、`--seed` を変えて 3 回以上試し、どの回でも成功数が揃うことを必ず確かめてください。この例も、最初に試した乱数ではすべて成功していたのに、乱数を変えると成功数が 8 台まで落ちました。報酬を変えたら、新しい名前のプロジェクトにファイルをコピーして学習し直します。

### 学習する

**training.json** は、初回は初期値のまま進めてください。

| 設定 | 意味 | コマンドで指定する場合 |
|---|---|---|
| engine | 物理シミュレーター。mujoco、isaac、または planar（平面シミュレーターだけで学習） | `--engine mujoco` |
| seed | 乱数の初期値。0 以上の整数 | `--seed 43` |
| physics_generations | train.py に `run.physics_generations` として渡る整数。この例では物理シミュレーターで学習する回数 | `--physics-generations 3` |
| parallel | 並列数。`run.envs()` が同時に進める車体の数。mujoco と isaac は 1〜4096、planar は 1〜1048576 の整数 | `--parallel 16` |
| device | 計算に使う装置。auto（初期値）、cpu、gpu（NVIDIA GPU）。auto は、シミュレーターと並列数から速いほうを選び、選んだ装置と理由を最初に表示します（測った結果、いまの例題ではほぼ CPU になります）。gpu のときは、Isaac の物理計算と、`run.torch_device` に置いたモデルの計算を GPU で行います。GPU が使えない環境では自動で CPU に切り替わり、その旨が表示されます。MuJoCo の物理計算は常に CPU です。詳しくは [04](../../User/RoboMaster-S1/04-isaac.md) にあります | `--device cpu` |
| randomize | 省略可。学習の環境に入れるばらつき（次の「ばらつきを入れて学習する」）。書かなければ、ばらつきのない今までどおりの学習です | なし（training.json に書く） |
| pass | 省略可。合格の条件。`evaluate()` が返す dict のキーと、その下限 `min` または上限 `max`（例 `{"min": {"successes": 30}}`）。満たさない学習結果は `.failed-日時` を付けた名前（`mystop.failed-日時`）に移され、そこからはアプリを作れません（`--from` が断ります）。中身を確かめてから、同じ名前で学習し直せます | なし（training.json に書く） |

```bash
s1 train mystop
```

優先順位はコマンドのオプション、[s1 config の保存値](../../User/config.md)、training.json の順です。選んだシミュレーターのコンテナの中で、このプロジェクトの train.py が実行されます。Isaac でも同じ train.py がそのまま動きます。Isaac を使う場合は、先に [04 の GPU と利用条件](../../User/RoboMaster-S1/04-isaac.md) を読んでください。この例を Isaac で学習する手順も 04 にあります。

並列数を増やすと、1 回の更新に使う試行が増えて学習が安定し、そのぶん計算は増えます。同時に進める方法は、シミュレーターごとに違います。

| シミュレーター | 同時に進める方法 | 並列数の目安 |
|---|---|---|
| 平面（`run.envs('planar')`） | 全部の車体を numpy の配列でまとめて計算。device が gpu で、`tensors=True` か 16384 台以上のときは、PyTorch で GPU の上でまとめて計算 | 数千台でも軽い。GPU なら 100 万台まで |
| MuJoCo | CPU のコアごとに別のプロセスで車体を進める | CPU のコア数まではほぼ台数に比例して速くなる。それより多いと、台数に比例して時間が延びる |
| Isaac | 1 つのシーンに全部の車体を置き、1 回の物理計算でまとめて進める（CPU または GPU） | 数百〜数千台 |

Intel Core i7-14700K の PC では、この例の学習は約 52 秒で終わりました（平面シミュレーターでの 300 回の更新のあと、MuJoCo の 16 台での仕上げと保存）。最初に「計算に使う装置: cpu（device: auto。…）」のように、使う装置とその理由が表示されます。最後に結果の内容と保存先が表示されます。`evaluation` の `successes` が `episodes` と同じ 32 になっていれば、すべての試行で 3 つの条件を満たしています。

```text
  "evaluation": {
    "episodes": 32,
    "successes": 32,
    "arrived": 32,
    "mean_distance_m": 0.039,
    "mean_led_error": 0.020,
    "start_led_error": 0.058,
    "mean_gimbal_error_rad": 0.011,
    "mean_turn_rad": 0.036
  },
  ...
model.onnx を保存しました。onnx2c で C に変換でき、PyTorch の出力と一致します（最大差 ...）
学習結果: /robo-dev-env/workspace/s1/results/training/mystop
```

数値は実行のたびに少し変わります。最後の 2 行は、学習したモデルを ONNX に書き出し、C のコードに変換できることまで確かめた、という表示です。初めて実行したときは、onnx2c のビルドに 1〜2 分かかります（インターネット接続が必要です）。model.py に ONNX や onnx2c が扱えない演算があると、ここでエラーになります。その場合は、表示に従って model.py を直し、もう一度 `s1 train mystop` を実行してください。train.py や model.py の誤りで止まったときは、自分のコードの Traceback のあとに「train.py の N 行目（自分のコード）でエラーになりました: …」と表示されるので、その行を直してから、もう一度 `s1 train mystop` を実行します。Ctrl+C で止めると「中断しました」と表示し（終了コード 130）、学習のコンテナも止まります。Docker そのものに接続できないときは「Docker デーモンに接続できません（…）」と表示されます。

```bash
ls /robo-dev-env/workspace/s1/results/training/mystop
s1 project info mystop
```

`metrics.jsonl` に進捗、`manifest.json` に学習条件と成績が残ります。学習したモデルは `model.onnx`（アプリを作るときに使う ONNX 形式）と `model.pt`（PyTorch の重み。Python で読み直すときに使えます）に保存されます。`reference.npz` は検査用の入力 64 組と、そのときの PyTorch の出力です。学習時の io.yaml、model.py、train.py の写しも一緒に保存されます。同じ名前では学習し直せないので、やり直すときは新しい名前でプロジェクトを作り、ファイルをコピーします。コードの誤りなどで学習が途中で失敗した場合は、直してから同じ名前でもう一度実行できます。

### ばらつきを入れて学習する

シミュレーターの車体は、実機より素直です。実機では、床で車輪が滑り、指令は少し遅れて届き、自己位置には誤差があります。学習のときに、こうしたばらつきを車体ごとに乱数で入れておくと、乱れに強いモデルになりやすくなります（ドメインランダム化）。初期設定では何も入れません。

training.json に `randomize` を書くと、`run.envs()` で作るすべての環境に入ります。

```json
{
  "engine": "mujoco",
  "randomize": {
    "observation_noise": 0.02,
    "action_delay": [0, 3],
    "friction": [0.3, 1.0],
    "mass": [0.8, 1.5],
    "drive_force": [0.3, 1.0]
  }
}
```

| 項目 | 意味 | 書き方 |
|---|---|---|
| `observation_noise` | モデルの入力 `x` に足す正規分布の雑音の標準偏差（入力の単位。m や rad）。報酬に使う `envs.x` などには入りません | 0 以上の数値 1 個か、入力ごとのリスト |
| `action_delay` | `envs.act()` で渡した出力が機体に届くまでの遅れ（`envs.act()` の回数）。最初の指令が届くまで、車体とジンバルは止まり、LED は元の色のままです | 0〜50 の整数か `[最小, 最大]` |
| `friction` | 車輪の滑りにくさの倍率。小さいほど、同じ力を出すのに車輪が多く滑ります | 0 より大きく 10 以下の数値か `[最小, 最大]` |
| `mass` | 車体の質量と慣性モーメントの倍率 | 同上 |
| `drive_force` | 車輪 1 個が出せる力（4 N）の倍率 | 同上 |

`[最小, 最大]` は、`envs.reset()` のたびに車体ごとに一様乱数で選びます。乱数は `run.seed` から決まるので、同じ seed なら同じ学習になります。train.py の中で変えることもできます。

| 書き方 | 意味 |
|---|---|
| `run.randomize(friction=[0.5, 1.0])` | これから作る環境のばらつきを、training.json の代わりにこの内容にする。引数なしで呼ぶと、ばらつきなし |
| `run.envs(randomize=False)` | この環境だけ、ばらつきなし（評価などに） |
| `run.envs(randomize=dict(action_delay=2))` | この環境だけ、この内容 |

| シミュレーター | 雑音と遅れ | 摩擦・質量・駆動力 |
|---|---|---|
| 平面 | 使える | 使える。このどれかを書くと、平面シミュレーターは理想の動き（指令した速度にすぐなる）をやめ、Isaac と同じ車輪の力の式（100 ms で指令に近づき、1 輪 4 N まで）で動きます。計算は 0.025 秒刻みになり、学習は数倍遅くなります |
| MuJoCo | 使える | 使える。車輪の滑りの式（滑り 1 m/s あたり 80 N、1 輪 4 N まで）と、全部の部品の質量に倍率を掛けます |
| Isaac | 使える | 使える。車輪の力の式に倍率を掛けます |

目標点のサンプル（`--example goal`）の `evaluate()` は、ばらつきのない機体での成績（`successes`）と、乱れのある機体（train.py の `STRESS`。上の training.json と同じ内容）での成績（`stress_successes`）を記録します。ばらつきなしと、上の `randomize` ありで学習し、さらに強い乱れ（雑音 0.05、遅れ 0〜5 回、`friction`・`drive_force` 0.1〜1.0、`mass` 0.8〜2.0）で 64 回ずつ試した成功数です。1 台の PC で各 seed 1 回ずつ学習して測った値で、目安です。

| 学習 | 評価の乱れ | ばらつきなしで学習 | ばらつきありで学習 |
|---|---|---:|---:|
| 平面、seed 1〜4 | なし | 256 / 256 | 256 / 256 |
| 平面、seed 1〜4 | 雑音だけ、遅れだけ | 256 / 256 | 256 / 256 |
| 平面、seed 1〜4 | 摩擦・質量・駆動力だけ | 244 / 256 | 247 / 256 |
| 平面、seed 1〜4 | 全部 | 247 / 256 | 249 / 256 |
| MuJoCo、seed 1、2 | なし | 128 / 128 | 128 / 128 |
| MuJoCo、seed 1、2 | 雑音だけ | 128 / 128 | 127 / 128 |
| MuJoCo、seed 1、2 | 摩擦・質量・駆動力だけ | 128 / 128 | 128 / 128 |
| MuJoCo、seed 1、2 | 全部 | 127 / 128 | 124 / 128 |

平面では、ばらつきありで学習したモデルのほうがわずかに多く着きましたが、MuJoCo では逆になり、どちらも試行の数から見て差と言えるほどではありません。このサンプルの課題は時間に余裕があり（16 秒で最長 0.85 m）、ばらつきなしで学習したモデルでも乱れに強いので、差が出にくくなっています。`evaluate()` の `stress_successes`（上の training.json と同じ乱れ）は、どのモデルも 64 / 64 でした。ばらつきありの学習は、平面で約 3 倍（約 8 秒が約 25 秒）、MuJoCo で約 2 倍（約 38 秒が約 81 秒）の時間がかかりました（どちらも 8 本または 4 本を同時に学習したときの時間）。Isaac でのばらつきありの学習と、その成績は測っていません。

### うまくいかなかった点と直し方

上のコードは、一度で出来たものではありません。この例を作ったときに実際に起きた問題と、原因の調べ方、直し方を、起きた順に記録します。自分の課題で同じ症状が出たときの手がかりにしてください。数値は、16 コアの PC で測った値で、目安です。

**1　交差エントロピー法では、LED の規則を学習しきれなかった**

| | |
|---|---|
| やったこと | 生成された train.py の `search()`（交差エントロピー法）のまま、候補 48 個、60 世代で学習 |
| 結果 | 125 秒。到着は 32 台すべて、ジンバルのずれは 0.06 rad。LED の色の差が 0.155 で、成功は 32 台中 10 台 |
| 調べたこと | 世代を増やしても、止まったかどうかの特徴を入力に足しても、LED の色の差は下がらなかった（0.176） |
| 原因 | 交差エントロピー法は、重みを乱数で変えた候補を試して良いものを残す方法で、重みが数十個までのモデルに向いています。約 1,000 個の重みを同時に良くするには、試す候補が足りません |
| 直し方 | 勾配を使う PPO に書き換えた。1 回の `rollout()` の記録から、すべての重みについて「どちらへ動かせばよいか」が分かるので、重みが多くても進みます |

**2　ばらつきの大きさを学習させたら、途中で崩れた**

| | |
|---|---|
| やったこと | PPO の一般的な書き方に従って、出力に足すばらつきの大きさも、学習する値にした |
| 結果 | 80 回（18 秒）で到着は 32 台すべてになったが、LED の色の差は 0.276（止まったあとが赤にならない）。200 回に延ばすと、学習中に着く車体が 7 割ほどに減った。条件を変えて試すと、64 台中 5 台前後まで落ち、報酬の合計も下がり続けた |
| 調べたこと | ばらつきの大きさを毎回 `run.log()` で記録すると、回を追って大きくなっていた |
| 原因 | ばらつきが学習中に大きくなっていました。この課題は、ゴールから壁まで 0.25 m しかなく、ばらつきが大きいと壁に当たって −2 点になります。当たる車体が増えると、「進まないほうが得」という向きに学習が進みます |
| 直し方 | ばらつきは学習させず、0.3 から 0.05 まで回を追って下げる予定表にした（`learn()` の `noise`）。学習中も 64 台すべてが着くようになった |

**3　止まったあとの LED が、赤になりきらなかった**

| | |
|---|---|
| 結果 | 2 の直しのあと、200 回の学習で LED の色の差は 0.13。止まったあとの色が (0.78, 0.02, 0.31) で、赤に青が混ざっていた |
| 原因 | 学習の終わりまでばらつきが大きく、色を仕上げる時間が足りなかった。また、止まったあとの場面は 1 試行の最後にしか現れず、学ぶ機会が少なかった |
| 直し方 | 学習を 300 回にした（色の差 0.13 → 0.03）。さらに、半分の車体を道の途中から出発させ、`light` の係数を 2 から 4 にした（0.034 → 0.026） |

**4　成功数は満点なのに、車体が回りながら走っていた**

| | |
|---|---|
| 結果 | 成功は 32 台すべて。ところが、車体の向きの変化を数えると、平均 1.8 rad（約 100 度）、最大 2.4 rad 回っていた |
| 調べたこと | 学習結果を読み込み、1 試行ぶん走らせて、出発のときと終わりの `envs.yaw` の差を出した |
| 原因 | メカナムホイールの車体は、回りながらでもゴールへ進めます。「まっすぐ走る」は、成功の条件にも報酬にも書いていませんでした |
| 直し方 | 報酬に、車体の向きが出発のときから変わったぶんを毎ステップ減点する項を足した。係数 1 では平均 0.49 rad 残り、3 で 0.03 rad になった。評価にも `mean_turn_rad` を足して、数字で見えるようにした（この項は 6 で書き直します） |

**5　車体が回らなくなったら、ジンバルの条件で落ちる車体が出た**

| | |
|---|---|
| 結果 | 4 の直しのあと、成功が 32 台中 27 台に減った。落ちた理由は、どれもジンバルのずれ（平均 0.1 rad 以上） |
| 調べたこと | 落ちた車体は、すべて出発のときの向きが 0.4 rad 以上ずれていた。ずれを時間ごとに見ると、最初の 1〜2 秒に集中していた |
| 原因 | 車体が回らなくなったぶん、ジンバルが自分で回す角度が増えました。ジンバルの速さには上限（このモデルでは 1 rad/s）があるので、向き終わるまでのずれは、どう学習しても残ります |
| 直し方 | 報酬ではなく、成功の条件のほうを直した。「出発から 2 秒は、ジンバルを向ける時間として数えない」とした（`AIM`）。成功は 32 台すべてに戻った |

5 のように成功の条件をゆるめる直しは、「機体の制約で、どう動いても満たせない」と説明できるときに限ります。学習が足りないだけのときに条件をゆるめると、できていないことを見逃します。

**6　乱数を変えたら、成功数が揃わなかった**

ここまでは、乱数の初期値を training.json の初期値（43）のまま試していました。`--seed` を 1、2、3 に変えて学習し直すと、成功は 32 台中 8 台、13 台、28 台でした。うまくいっていたのは、たまたまでした。原因は 3 つ重なっていて、1 つずつ直しました。

| | |
|---|---|
| 調べたこと | 成功 8 台だった回の `metrics.jsonl` を見ると、`mean_return` は 100 回目あたりの 0.31 が最高で、そのあと −0.68 まで下がり続けていた。`arrived` は 64 台のままで、`gimbal_error` が 0.07 から 0.19 に増え、車体の回転も 0.63 rad に戻っていた。学習が進むほど悪くなっている |
| 原因 1 | 学習の終わりは、ばらつきが小さい。ばらつきが小さいと、重みを同じ幅だけ動かしても、動きの出やすさは大きく変わる。終盤の更新が、PPO が想定している範囲を超えて大きくなっていた |
| 直し方 1 | 学習率をばらつきに合わせて下げた。これだけでは足りず（成功 4、26、8、32 台）、モデルの出力がばらつきの幅に比べて大きく変わったら更新を打ち切る処理を足した（`improve()` の `limit`）。成功は 13、32、32、32 台 |
| 原因 2 | 残った 1 回は、まだ `mean_return` が下がり続け、車体が 1.0 rad 回っていた。4 で足した項は「出発のときの向きからの変化」で減点していたが、モデルも `Critic` も、出発のときの向きを入力に持っていない。同じ入力なのに報酬が違うので、`Critic` の予想が当たらず、どの動きがよかったのかを正しく判断できなかった |
| 直し方 2 | 「このステップで回った角度」を減点する式に書き直した（`reward()` の `turn`）。どの乱数でも、車体の回転は 0.02〜0.06 rad になり、`mean_return` は最後まで上がり続けるようになった |
| 原因 3 | それでも成功は 3〜32 台とばらついた。落ちた理由は、どれもジンバルのずれ（0.04〜0.25 rad）。300 回の時点で `mean_return` はまだ上がっている途中で、ジンバルの学習が終わっていなかった |
| 直し方 3 | `look` の係数を 1 から 2 にした |

この 3 つを入れた設定では、`--seed` を 1、2、3、4、5、43 に変えた 6 回すべてで、成功は 32 台中 32 台でした（平面シミュレーターでの学習。LED の色の差 0.031〜0.039、ジンバルのずれ 0.013〜0.030 rad、車体の回転 0.02〜0.05 rad）。

**7　SIM で動かしたら、動き出しの LED が緑ではなく水色だった**

| | |
|---|---|
| 結果 | 6 のモデルをアプリにして `s1 sim` で動かし、記録を見ると、動き出しの LED が (0.00, 0.76, 0.68) だった。緑と青が混ざっている |
| 原因 | 動き出しの区間は最初の 0.2 m だけで、1 試行の 1 割にも満たない。色の差を 1 試行で平均した `mean_led_error` には、ほとんど表れていなかった。また、緑と青の境目（ゴールまで 1.3 m）を、ネットワークが距離の値から探す必要があった |
| 直し方 | モデルの特徴に、動き出しかどうか（`starting`）を足した。評価に、動き出しの間だけの色の差（`start_led_error`）を足した。直したあとは 0.015〜0.034 で、SIM でも (0.00, 0.98, 0.10) になった |

平均の成績に表れない短い場面は、その場面だけの成績を別に記録します。

**8　回数を増やしても、ときどきジンバルの条件で落ちた**

| | |
|---|---|
| 結果 | 7 のあと、6 回のうち 1 回は成功が 30 台だった。学習を 400 回に増やすと、その回は 32 台になったが、別の回が 21 台に落ちた |
| 調べたこと | 落ちた回のジンバルのずれを、ヨーとピッチに分け、時間ごとに見た。止まったあともピッチが約 0.1 rad ずれたままだった |
| 原因 | 見下ろす角度は、ゴールまでの距離から `atan2` で決まり、近づくと下向きの限界（20 度）で頭打ちになる。ネットワークは、この式を距離の値から自分で作る必要があった |
| 直し方 | 見下ろす角度との差（`aim`）を前処理で計算し、特徴として入れた。ヨーで `look` を入れているのと同じ考え方 |

直したあと、`--seed` を 1〜7 と 43 に変えた 8 回のうち、7 回は成功が 32 台中 32 台、1 回は 30 台でした（ジンバルのずれは 0.012〜0.051 rad）。回数を増やして直らない問題は、学習の量ではなく、モデルに渡している情報が足りないことを疑います。

**9　合格の基準ぎりぎりで学習が止まっていた**

| | |
|---|---|
| 結果 | 8 のあと、`--seed` を 1〜7 と 43 に変えた 8 回のうち 1 回（seed 5）は成功が 30 台。落ちた 2 台は、どちらもジンバルのずれの平均が 0.1 rad をわずかに超えていた。さらに seed 8〜15 で試すと 8 回とも 32 台だったが、seed 9 のずれの平均は 0.076 rad で、基準に近かった |
| 原因 | `look` はずれに比例して減点するだけなので、ずれが 0.1 rad 未満でも 0.1 rad を少し超えても、報酬はほとんど変わらない。学習には、合格の基準を越えないようにする理由がなかった |
| 直し方 | 学習の目標を合格の基準より厳しくした。ずれが `MARGIN`（0.05 rad。基準の半分）を超えたぶんは 5 倍に減点する（`reward()` の `look`）。合格の基準（`evaluate()` の 0.1 rad）は変えていない |

この減点を入れた設定では、`--seed` を 1〜15 と 43 に変えた 16 回すべてで、成功は 32 台中 32 台でした（平面シミュレーターでの学習。ジンバルのずれの平均は 0.004〜0.010 rad、LED の色の差 0.018〜0.028、車体の回転 0.015〜0.044 rad）。この減点がない設定の同じ 16 回では、15 回が 32 台、1 回が 30 台でした。学習の目標は、合格の基準より厳しくしておきます。基準ちょうどを目標にすると、乱数によっては基準のすぐ外で止まります。

ここまでの直しを、原因の種類で分けると次のようになります。自分の課題でも、この順に疑うと早く見つかります。

| 原因の種類 | この例での直し |
|---|---|
| 探し方がモデルの大きさに合っていない | 1（交差エントロピー法から PPO へ） |
| 更新が大きすぎる、ばらつきが大きすぎる | 2、6 の原因 1 |
| 報酬に書いていない、係数が足りない | 3、4、6 の原因 3 |
| 報酬が、モデルの入力から予想できない量で決まっている | 6 の原因 2 |
| モデルに渡している特徴が足りない | 7、8 |
| 成功の条件が、機体の制約と合っていない | 5 |
| 学習の目標が、合格の基準と同じで余裕がない | 9 |
| 平均に隠れて見えていない | 4、7 |

### 学習したモデルを C++ アプリにする

```bash
s1 project new mystopapp --from mystop
```

```text
model.onnx を onnx2c で model.c に変換しました。学習時の PyTorch の出力と一致しています（最大差 ...）
/robo-dev-env/workspace/s1/app/mystopapp
```

SDK は、学習結果の `model.onnx` を onnx2c で C のコード `model.c` に変換します。次に、それを PC でコンパイルして、学習時に保存した入力 64 組を与え、PyTorch の出力との差が 1e-4 以内であることを確かめます。一致したら、学習時の io.yaml に合わせた C++ アプリを作ります。入出力は io.yaml で決まっているので、通信とモデル呼び出しのコードは生成済みで、何も書かなくても動きます。

| ファイル | 内容 |
|---|---|
| model.c | モデルの計算と重み。onnx2c が生成した C のコード。編集しません |
| model.hpp | model.c を C++ から呼ぶ `model::forward(x, y)`。自動生成。編集しません |
| policy.hpp | 受信した値を `x` に入れ、`model::forward()` を呼び、`y` を送信する。自動生成 |
| app.hpp | 自分の処理を書くファイル |

アプリは 50 ms ごと（io.yaml の `timers`）にモデルを呼び、`/sdk/cmd_wheels`、`/cmd_gimbal`、`/leds/color` の 3 つを毎回送信します。学習のときは 0.2 秒ごとに呼んでいましたが、このモデルは前回の値を覚えず、いまの入力だけから出力を決めるので、呼ぶ間隔が変わっても同じように動きます。

### SIM で動かす

ブラウザで KDE を開いてから実行します。

```bash
s1 sim mystopapp --live --seconds 16
```

仮想機体は原点から前へ走り、1.5 m 先で止まります。ジンバルはゴールの床を見下ろし続け、LED は緑、青、赤の順に変わります。アプリは 16 秒動いたところで `s1` コマンドに止められ、記録が `workspace/s1/results/sessions/mystopapp/sim-日時/` に残ります。記録の見方は [08](../../User/RoboMaster-S1/08-review.md) にあります。

この例を MuJoCo の SIM で動かしたときの記録は、次のとおりでした。時刻は、アプリが最初の指令を送ってからの秒数です。

| 時刻 s | 車体の位置 x m | ジンバルのピッチ rad | LED（赤, 緑, 青） | 状態 |
|---|---|---|---|---|
| 1.0 | 0.00 | 0.05 | (0.00, 0.98, 0.10) | 動き出し。緑 |
| 2.0 | 0.17 | 0.19 | (0.00, 0.99, 0.15) | 動き出し。緑（ゴールまで 1.33 m） |
| 3.0 | 0.37 | 0.25 | (0.00, 0.00, 1.00) | 走行中。青 |
| 6.0 | 0.96 | 0.35 | (0.00, 0.00, 1.00) | 走行中。ジンバルは下向きの限界（20 度） |
| 8.0 | 1.36 | 0.35 | (0.00, 0.01, 0.99) | ゴールの手前 |
| 9.0 以降 | 1.47 | 0.35 | (1.00, 0.00, 0.00) | 停止。赤。ゴールとの差は 0.03 m |

最初の 0.7 秒ほどは、アプリが `/odom` と `/joint_states` を受信するまで出力 0 を送るので、機体は動かず、LED も変わりません。

### アプリに自分の処理を足す

モデルの出力をそのまま送る代わりに、アプリの側で加工できます。**workspace → s1 → app → mystopapp → app.hpp** を開き、2 つの区画を次のように書いて保存します。車輪の角速度を ±2 rad/s に制限して、半分の速さで走らせる例です。

```cpp
// USER CODE BEGIN includes
#include <algorithm>
// USER CODE END includes
```

```cpp
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);  // 入力が揃わなければ y は 0 のまま
    for (int i = 0; i < 4; ++i)
        y[i] = std::clamp(y[i], -2.0f, 2.0f);             // y[0]〜y[3] は車輪の角速度 rad/s
    policy::publish(*this, policy::command(y));
    // USER CODE END control
```

```bash
s1 sim mystopapp --live --seconds 30
```

車輪が半分の速さになり、約 16 秒かけて同じ位置に止まります（MuJoCo の SIM での記録では、ゴールとの差は 0.04 m）。モデルは毎回、いまの位置から出力を決めるので、速さを変えても止まる位置は変わりません。LED とジンバルの動きも同じです。ここまでで、入出力の設定、コードの生成、モデルと学習の実装、学習、アプリへの組み込み、SIM での実行が一通り済みました。実機で動かすときは、[自作アプリを実機で一度だけ動かす](../../User/RoboMaster-S1/02-project.md#自作アプリを実機で一度だけ動かす) のアプリ名を mystopapp に置き換えます。この例の出力 `wheel_rates` は車輪を直接動かすので、先に四輪を浮かせて `s1 bench mystopapp --raised` で試してください。床で走らせるときは、前方に 2 m 以上の空きを取ります。

[S1 のプロジェクト作成](../../User/RoboMaster-S1/02-project.md) の第 5〜7 節では、その章の「実機なしで一度通して試す」で作ったサンプル（mytraining と mycontroller）を例に、アプリの中身と目標到達試験を説明します。

## Isaac Lab と平面環境の比較

[Isaac Lab での実行条件](../../User/RoboMaster-S1/04-isaac.md) に従って `mystop-isaac` を作成したときの計測例です。数値は同じ条件で結果を比較するための参考値です。

### Isaac の車体での成績と、平面シミュレーターでの成績

この章の例（mystop）の `evaluate()` は、学習したシミュレーターの車体 32 台で成績を数えます。`--engine isaac` では Isaac の車体です。Isaac のシーンには、並列数と 64 の大きいほうの台数の車体を置くので、並列数が 16 でも 32 台で試せます。速い平面シミュレーターでも同じ試験をして並べて記録したいときは、mystop-isaac の **train.py** の区画 `evaluate` を、学習の前に次の内容に置き換えます。

```python
    # USER CODE BEGIN evaluate
    rng = np.random.default_rng(20261216)

    def score(envs):
        """envs の車体で 1 回ずつ試して、成功の条件を満たした台数などを返す。"""
        result = rollout(model, envs, tasks(rng, envs.count))
        good = result['arrived'] & (result['light'] < 0.1) & (result['look'] < 0.1)
        return dict(episodes=envs.count, successes=int(good.sum()), arrived=int(result['arrived'].sum()),
                    mean_distance_m=float(result['distance'].mean()), mean_led_error=float(result['light'].mean()),
                    start_led_error=float(result['first']),
                    mean_gimbal_error_rad=float(result['look'].mean()),
                    mean_turn_rad=float(result['turn'].mean()))

    result = score(run.envs(run.engine, 32))  # 学習したシミュレーター（ここでは Isaac）の車体 32 台
    result.update({'planar_' + name: value for name, value in score(run.envs('planar', 32)).items()})
    return result
    # USER CODE END evaluate
```

`manifest.json` の `evaluation` に、`planar_` で始まる項目が加わります。`successes` と `planar_successes` がどちらも 32 なら、Isaac の車体でも平面シミュレーターの車体でも、すべての試行で 3 つの条件を満たしています。

### 並列数を増やす

Isaac は、1 つのシーンに並列数ぶんの車体を置き、1 回の物理計算でまとめて進めます。条件を変えて再び学習するときは、結果が重ならないように別の名前でプロジェクトを作成し、同じモデルと学習コードをコピーします。

```bash
s1 project new mystop-isaac-256 --training
cp workspace/s1/training/mystop-isaac/{io.yaml,model.py,train.py} workspace/s1/training/mystop-isaac-256/
ACCEPT_EULA=Y s1 train mystop-isaac-256 --engine isaac --parallel 256
```

毎回この台数にするときは、training.json の `parallel` を書き換えます。

### GPU と CPU を選ぶ

計算に使う装置は、training.json の `device` で決まります。初期設定は `auto` です。

| device | Isaac の物理計算（PhysX） | train.py のモデルの計算（PyTorch） |
|---|---|---|
| auto（初期設定） | CPU | Isaac と MuJoCo では CPU。平面（`--engine planar`）では並列数 16384 以上で CUDA が使えるときに GPU、それ以外は CPU |
| gpu | NVIDIA GPU | `run.torch_device` が GPU を指します。`Model().to(run.torch_device)` と書いたモデルは GPU で計算されます |
| cpu | CPU | CPU |

選んだ装置と理由は、学習の最初に表示されます。

```text
計算に使う装置: cpu（device: auto。isaac で並列数 16 では、測った範囲で CPU のほうが速いので CPU（上限の 4096 台まで CPU のほうが速い））
```

GPU で計算するときは `--device gpu` を付けます。

```bash
s1 project new mystop-isaac-gpu --training
cp workspace/s1/training/mystop-isaac/{io.yaml,model.py,train.py} workspace/s1/training/mystop-isaac-gpu/
ACCEPT_EULA=Y s1 train mystop-isaac-gpu --engine isaac --device gpu
```

毎回 GPU にするときは、training.json の `device` を `"gpu"` に書き換えるか、`s1 config set train.device gpu` を実行します。train.py は変えずにそのまま動きます（`envs` の値は、どの装置でも numpy の配列です）。

`gpu` を選んでいても、GPU が使えない環境では、次の表示が出て自動で CPU に切り替わります。Isaac の物理計算（Kit の起動時の装置）も CPU になります。学習結果の `manifest.json` の `device` には実際に使った装置が、`requested_device` には指定した装置が記録されます。

```text
device: gpu ですが、この環境の PyTorch から NVIDIA GPU（CUDA）を使えないので、CPU で計算します。
```

MuJoCo で学習するとき（`--engine mujoco`。平面シミュレーターも同じ）は、s1-sim コンテナで動きます。このイメージの PyTorch は、既定では CPU 版です。CUDA 12.8 版にするには、`S1_SIM_TORCH=cu128 ./dev-env/scripts/workspace build s1-sim` を実行します。`./dev-env/scripts/workspace` は、NVIDIA GPU を見つけたとき（Linux の `/dev/nvidiactl`、または WSL2 の `/dev/dxg` と `/usr/lib/wsl/lib/libcuda.so.1`）にコンテナへ GPU を渡します。CUDA 版のイメージは約 14.8 GB で、CPU 版（約 4.7 GB）より約 10 GB 大きくなります。この章の例題の大きさ（MuJoCo、Isaac、平面の数千台まで）では CPU のほうが速いので、CUDA 版は既定にしていません。MuJoCo の物理計算は、どちらでも CPU です。CUDA 版が役に立つのは、平面シミュレーターで 16384 台以上を進めるときです（下の「平面シミュレーターで多い台数を進める」）。CPU 版のまま `device: gpu` を指定したときや、auto で GPU のほうが速い並列数のときは、上のコマンドが表示されます。

#### 測った時間

NVIDIA RTX A2000 Laptop GPU（8 GB）と Intel Core i7-14700K で、目標点のサンプル（`--example goal`）を学習したときの、学習の開始から結果の保存までの時間です（Isaac の起動、約 7 秒は含みません）。1 台の PC で測った値で、目安です。成績は、どの回も 64 / 64 でした。

| シミュレーター | 並列数 | cpu | gpu |
|---|---:|---:|---:|
| 平面 | 16 | 6.9 秒 | 12.1 秒 |
| 平面 | 256 | 9.6 秒 | 14.8 秒 |
| 平面 | 4096 | 32.6 秒 | 36.8 秒 |
| MuJoCo | 16 | 14.9〜15.3 秒 | 19.2〜19.7 秒 |
| MuJoCo | 64 | 24.0〜24.9 秒 | 29.9〜30.7 秒 |
| MuJoCo | 256 | 64.8 秒 | 69.8〜70.0 秒 |
| Isaac | 16 | 13.6 秒 | 26.9 秒 |
| Isaac | 256 | 16.2 秒 | 31.4 秒 |
| Isaac | 1024 | 27.9 秒 | 40.9 秒 |
| Isaac | 4096 | 60.4 秒 | 64.3 秒 |

この章の例題（mystop）では、Isaac の 16 台で cpu が約 51 秒、gpu が約 75 秒、256 台で約 51 秒と約 74 秒でした（どれも 32 / 32）。

MuJoCo は seed 43、physics_generations 3 で、16 台と 64 台は各 3 回、256 台は各 2 回測りました。物理計算はどちらも CPU です。各回とも通常条件の目標到達は 64 回中 64 回でした。

Isaac では CPU のほうがはっきり速いので、`auto` は CPU を選びます。この S1 の車体は剛体 1 個の軽いモデルで、例題のモデルも重みが 32 個（2 入力 × 8、8 × 2 出力）と小さいので、GPU に送って戻す時間のほうが計算そのものより長くなります。台数が増えると差は縮み、Isaac の 4096 台でほぼ並びます。どの回も、PhysX が CPU に切り替わったことを示すログ（`switching to software`）は出ていません。

#### 平面シミュレーターで多い台数を進める

平面シミュレーター（`--engine planar`、または train.py の `run.envs('planar', N)`）は、全部の車体を 1 回の配列計算で進めるので、台数を大きく増やせます。並列数の上限は、mujoco と isaac が 4096、planar が 1048576 です。次は、目標点のサンプルのモデルで、入力の取得、モデルの計算、出力、物理の 1 ステップにかかった時間です（3 回の中央値。1 台の PC で測った目安です）。

| 台数 | cpu（numpy） | gpu（numpy の値） | gpu（`tensors=True`） |
|---:|---:|---:|---:|
| 4,096 | 1.12 ms | 1.19 ms | 1.18 ms |
| 8,192 | 1.96 ms | 1.91 ms | 1.17 ms |
| 16,384 | 3.68 ms | 2.35 ms | 1.20 ms |
| 65,536 | 15.7 ms | 7.0 ms | 2.66 ms |
| 262,144 | 73.9 ms | 30.4 ms | 10.2 ms |
| 1,048,576 | 402 ms | 135 ms | 40.9 ms |

numpy の値のままでも、8192 台で並び、16384 台から GPU のほうが速くなるので、`auto` は planar の 16384 台から GPU を選びます（PyTorch が CUDA 版のとき）。この測定で PyTorch が GPU に割り当てたメモリの最大値は、65,536 台で numpy の値を使うと 24 MiB、`tensors=True` で 35 MiB、1,048,576 台ではそれぞれ 237 MiB、434 MiB でした。CUDA の初期化や画面表示などに必要なメモリは別にかかります。しきい値と上限は `sdk/tools/robot_config.py` の `S1_AUTO_GPU` と `S1_PARALLEL` にだけ書いてあり、`s1 train` と `s1 config` はどちらもそこを読みます。

平面シミュレーターで 65,536 台を進めるには、目標点の学習プロジェクトで `s1 train 学習名 --engine planar --parallel 65536 --device auto` を実行します。最初の「計算に使う装置」で GPU が選ばれたか確認してください。モデルと平面の物理計算が GPU で動いても、サンプルの報酬計算は numpy を使うので CPU で動きます。

この PC で目標点のサンプルを 65,536 台、seed 43 で各 1 回学習したとき、学習時間（`train_seconds`）は `cpu` で 428.9 秒、`auto`（GPU）で 218.2 秒でした。通常と乱れありの評価では、どちらも各 64 回すべてで目標に届きました。

観測と報酬を GPU の上に置いたまま計算するときは、`tensors=True` で環境を作ります。値は `run.torch_device` の上の PyTorch のテンソルになり、numpy への変換と GPU との転送が減ります。

```python
envs = run.envs(tensors=True)       # 値は torch.Tensor（run.torch_device の上）
x = envs.observe()                  # 形 (N, 入力の数) のテンソル
envs.act(model(x))                  # テンソルをそのまま渡せる
```

ただし、この例題の 16 台では、テンソルで書いても速くなりませんでした（目標点のサンプルを書き換えて測った結果、平面の 16 台で cpu 8.6 秒、gpu 32.2 秒。Isaac の 16 台で cpu 16.5 秒、gpu 47.7 秒）。平面シミュレーターの数万台以上では、上の表のとおり numpy の値より 2〜3 倍速くなります。

CPU と GPU では、計算の順序の違いから、結果がわずかに変わります。同じ条件で 200 ステップ進めたときの差は、位置で約 0.0002 m、向きで約 0.0002 rad でした。学習結果の重みも同じにはなりませんが、成績（成功数）は変わりませんでした。

WSL2 では、NVIDIA のドライバーが `libcuda.so.1` だけを提供し、PhysX が開く `libcuda.so` がありません。そのままでは PhysX が GPU を使えず、CPU に切り替わります（ログに `GPU solver pipeline failed, switching to software` と出ます）。この SDK は、Isaac のコンテナを起動するときに `libcuda.so` のリンクを自動で作るので、追加の作業は要りません。

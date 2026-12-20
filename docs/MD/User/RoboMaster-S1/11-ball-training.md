# 11　空の学習プロジェクトから自分で書く VISION・PLAN・VISION＋PLAN

最初に使うコマンドは `s1 project new myvision --training` です。ここから自分で入出力、モデルの式、教師データ、報酬、重みの更新を書き、`s1 train` と `s1 project new APP名 --from 学習名` で C++ APP にします。実機や学習済みファイルは必要ありません。

| 作るもの | 入力 → 出力 | 学習するもの | 実行時の確認 |
|---|---|---|---|
| [VISION](#vision) | カメラ画像 → 検出の有無、中心 x・y、直径 | 赤みを判別する傾きとバイアス | 球を見つけてログとトピックに出す |
| [PLAN](#plan) | 検出の有無、中心 x、直径 → 前進速度と旋回速度 | 前進と旋回の強さ | 模擬入力で予測する。車体は動かさない |
| [VISION＋PLAN](#one) | カメラ画像 → 前進速度と旋回速度 | 上の 4 つのパラメーターを 1 個のモデルで学習 | SIM 内で球を追う |

入門用に **無地の背景、赤い球 1 個、ジンバル固定** に絞ります。赤い物体が複数あると区別できません。ここでは合成した色のサンプルと簡単な運動の式で学習し、物理 SIM は完成した APP の試験に使います。多色の球を扱う CNN、PPO、ジンバルと LED を含む [応用例](10-ball-pair.md) とは別のモデルです。

## 1　環境を準備する

初回だけ [S1 の PC セットアップ](01-drive.md) に従い、Ubuntu 24.04 x86_64 と Docker Engine、Compose v2 を用意します。ホスト PC のリポジトリ直下で、MuJoCo のみ使う場合は `./dev-env/scripts/run-dev setup --without-isaac`、Isaac も使う場合は `./dev-env/scripts/run-dev setup` を実行します。次に `./dev-env/scripts/run-dev gui` で起動し、表示された URL から KDE を開きます。

以下は **KDE 内の Bash 端末**で実行します。新しい端末を開いたらこの設定をやり直します。

```bash
cd /robo-dev-env
T=workspace/s1/training
S=workspace/s1/results/sessions
ENGINE=mujoco
```

Isaac を選ぶ場合は [GPU と Isaac の準備](04-isaac.md) を済ませ、NVIDIA の利用条件に同意済みのときだけ次も実行します。

```bash
ENGINE=isaac
export ACCEPT_EULA=Y
```

学習名と APP 名には未使用の名前を選びます。以下で使う `myvision`、`myplan`、`myone` が既にある場合は、同じ名前を使う箇所をすべて別名に変更してください。

## 2　どのパターンでも共通の編集手順

1. `s1 project new 名前 --training` で空のプロジェクトを作ります。ここでは `--example` と `--algorithm` を付けません。最初にあるのは `io.yaml`、`project.json`、`training.json`、`README.md` です。
2. `io.yaml` を書きます。下の YAML は**ファイル全体**です。元のコメント付き一覧で使う信号だけを有効にしても構いません。`model.inputs` と `model.outputs` の順番が Python と C++ に共通のデータの並びになります。
3. `s1 project generate 名前` を実行します。ここで初めて `model.py` と `train.py` ができます。以降は **USER CODE BEGIN と END の間だけを置き換えます**。区画の開始・終了行は残し、区画内の TODO、`raise NotImplementedError`、元の探索サンプルは置き換えます。下の Python 例は各区画に入れる字下げを含みます。
4. `s1 train 名前 --engine "$ENGINE"` は `train.py` の `train(run)` を呼びます。返したモデルは `workspace/s1/results/training/名前/` に保存されます。ONNX と生成 C の検査が通ったら APP を作ります。
5. `s1 project new APP名 --from 名前` で `workspace/s1/app/APP名/` に推論 APP ができます。必要に応じて `app.hpp` の USER CODE を編集して、ビルドと SIM 実行へ進みます。

| ファイルと区画 | 自分で書く内容 |
|---|---|
| model.py の definitions | 定数や補助関数。今回は空のまま |
| model.py の layers | 学習するパラメーターと固定データ |
| model.py の compute | 1 回の推論。生成済みの変数に結果を代入する。末尾の return は SDK が用意する |
| train.py の definitions | 教師データ、損失、報酬。この章では報酬もここに自分で定義する |
| train.py の train | モデルを作って更新し、最後に返す |
| train.py の evaluate | 任意の評価。今回は生成された `return None` を残し、APP の記録で評価する |

入出力を変更したら再度 `s1 project generate` を実行します。USER CODE 内の古い変数名や数式は自動では変わらないため、新しい `model.py` の冒頭の入出力表を確認します。

<a id="vision"></a>
## 3　VISION を自分で書く

### 3.1　空のプロジェクトと入出力

```bash
s1 project new myvision --training
ls "$T/myvision"
```

`workspace/s1/training/myvision/io.yaml` を次の内容にします。

```yaml
robot: s1
inputs:
  camera_yuy2: /camera/image_yuy2
outputs:
  ball: /local/ball
timers:
  detect: 50
model:
  inputs: [camera_yuy2.data.*]
  outputs: [ball.action, ball.position.x, ball.position.y, ball.scale]
  timeout_ms: {camera_yuy2: 200}
  trigger: camera_yuy2
```

`camera_yuy2.data.*` の星印は画像全体です。640 × 360 × 2 = 460800 個の値が 1 行で渡されます。`ball.action` は 0 で検出、1 で未検出です。入力が 200 ms より古ければ使いません。

```bash
s1 project generate myvision
grep -n 'USER CODE' "$T/myvision"/{model,train}.py
```

### 3.2　model.py に認識処理を書く

**layers 区画**。赤みを表す色差 V に対し、どの値から赤球とみなすかを学びます。座標は学習対象に含めません。

```python
        # 赤みを表す V 値から、球の一部である確率を学ぶ重みとバイアスです。
        self.slope = torch.nn.Parameter(torch.tensor(1.0))
        self.bias = torch.nn.Parameter(torch.tensor(0.0))
        # 8×8 画素の各マスの中心座標。固定値なので学習しません。
        self.register_buffer("cols", torch.arange(80).float() * 8 + 3.5)
        self.register_buffer("rows", torch.arange(45).float() * 8 + 3.5)
```

**compute 区画**。生成された `camera_yuy2_data` に画像が入ります。YUY2 の並びを戻し、8×8 画素ずつ平均します。球と判定したマスの中心位置を平均すると重心が求まります。面積がゼロでも割り算ができるようにします。

```python
        # YUY2 は 2 画素で Y0, U, Y1, V の 4 バイトです。
        pairs = camera_yuy2_data.reshape(-1, 360, 320, 4).permute(0, 3, 1, 2)
        v = torch.nn.functional.avg_pool2d(pairs, (8, 4))[:, 3]
        # 学習した確率が高いマスだけを残し、重心と面積を求めます。
        prob = torch.sigmoid(self.slope * ((v - 176) / 16) + self.bias)
        mask = (prob > 0.5).float()
        # 全マスの平均にマス数を掛けて合計を求めます。
        def total(grid):
            return torch.nn.functional.avg_pool2d(grid[:, None], (45, 80)).reshape(-1) * 3600

        area = total(mask)
        denom = area.clamp_min(1)
        ball_x = total(mask * self.cols) / denom
        ball_y = total(mask * self.rows[:, None]) / denom
        # 各マスは 64 画素。円の面積から見かけの直径を逆算します。
        ball_scale = 16 * torch.sqrt(area / 3.141593)
        ball_action = (area < 4).float()  # ImageMarker は 0 が検出、1 が未検出
```

### 3.3　train.py に教師と更新処理を書く

**definitions 区画**。背景と球の V 値を自分で作り、それぞれ 0 と 1 の正解を与えます。モデルが計算した確率と教師の違いを小さくします。推論中の 0.5 判定を通す前の値を使うので、傾きとバイアスに勾配が伝わります。

```python
def vision_loss(net):
    # 前半は背景、後半は赤球の V 値を合成します。実画像の色が変わればここを調整します。
    u = torch.rand(128)
    v = torch.cat((110 + 50 * u, 192 + 40 * u))
    label = torch.cat((torch.zeros_like(u), torch.ones_like(u)))
    logits = net.slope * ((v - 176) / 16) + net.bias
    return torch.nn.functional.binary_cross_entropy_with_logits(logits, label)
```

**train 区画**。各ステップで損失を計算します。`zero_grad` で前回の勾配を消し、`backward` で今回の勾配を求め、`step` で重みを変えます。最後に `return net` で学習したモデルを返します。

```python
    torch.manual_seed(run.seed)
    net = Model()
    opt = torch.optim.Adam(net.parameters(), lr=0.05)
    for step in range(200):
        loss = vision_loss(net)
        opt.zero_grad()
        loss.backward()
        opt.step()
        if step % 50 == 0:
            run.log(step=step, loss=loss.item())
    return net
```

### 3.4　学習して APP にする

```bash
s1 train myvision --engine "$ENGINE"
s1 project new myeye --from myvision
```

検出値を読みやすくするため、`workspace/s1/app/myeye/app.hpp` の **includes 区画**に `#include <cstdio>` を書き、**detect 区画**の `policy::step(*this);` を次に置き換えます。撮影時刻は秒とナノ秒をそれぞれコピーします。

```cpp
    // 画像をスタックに置かず、前回のバッファを再利用します。
    static model::Input x[policy::inputs];
    float y[policy::outputs] = {};
    if (!policy::observe(*this, x)) return;
    model::forward(x, y);
    auto out = policy::command(y);
    out.ball.header.stamp.sec = camera_yuy2->header.stamp.sec;
    out.ball.header.stamp.nanosec = camera_yuy2->header.stamp.nanosec;
    policy::publish(*this, out);
    std::fprintf(stderr, "VISION action=%.0f x=%.0f y=%.0f d=%.1f\n", y[0], y[1], y[2], y[3]);
```

```bash
s1 project build myeye --sim
s1 sim myeye --engine "$ENGINE" --world ball --ball-at 0.9,0.15 --seconds 8 --live
grep 'VISION action=' "$S/myeye"/sim-*/app.log | head
```

前方 0.9 m、左 0.15 m に赤球を置いた例です。`action=0` かつ `x < 320`、`y > 180` なら、左下に球を検出しています。車体には指令を送りません。

<a id="plan"></a>
## 4　PLAN を自分で書く

### 4.1　入出力とモデル

```bash
s1 project new myplan --training
```

`workspace/s1/training/myplan/io.yaml` に書きます。左右に向きを変えて前後に動くため、今回は検出の有無、横位置、直径の 3 値を使います。縦位置は使いません。

```yaml
robot: s1
inputs:
  ball: /local/ball
outputs:
  cmd_vel: /cmd_vel
timers:
  control: 50
model:
  inputs: [ball.action, ball.position.x, ball.scale]
  outputs: [cmd_vel.linear.x, cmd_vel.angular.z]
  timeout_ms: {ball: 200}
  trigger: ball
```

```bash
s1 project generate myplan
```

**model.py の layers 区画**。

```python
        # 前進と旋回の強さを別々に学習します。初期値はどちらも 0 です。
        self.gain = torch.nn.Parameter(torch.zeros(2))
```

**model.py の compute 区画**。画面中心は x = 320 px、目標距離 0.75 m の見かけの直径は約 46.5 px です。前進を最大 0.30 m/s、旋回を最大 0.80 rad/s に制限します。

```python
        # 直径が小さいほど遠く、画像の左にあるほど左旋回が必要です。
        seen = (ball_action < 0.5).float()
        cmd_vel_x = seen * 0.30 * torch.tanh(self.gain[0] * ((46.5 - ball_scale) / 46.5))
        cmd_vel_z = seen * 0.80 * torch.tanh(self.gain[1] * ((320 - ball_x) / 320))
```

### 4.2　train.py に報酬を書く

**definitions 区画**。正規化した距離と方位の誤差をランダムに作ります。行動前後で二乗誤差が減った分を加点し、大きな指令を減点します。これは 1 ステップの近似式を直接微分する例です。PPO のロールアウトやカメラからの検出はこの学習では行いません。手順 3 の学習結果がなくても実行できます。

```python
def reward(net):
    # 誤差を正規化し、遠い・近い、左・右を同じ確率で出題します。
    error = torch.rand(256, 2) * 2 - 1
    action = torch.tanh(error * net.gain)
    # 指令で誤差が半分の尺度だけ減る簡略モデル。各行が 1 回の試行です。
    after = error - 0.5 * action
    progress = error.square() - after.square()
    # 大きな指令にコストを課します。0.10 を上げると指令が控えめになります。
    return (progress - 0.10 * action.square()).sum(1).mean()
```

例えば誤差が 0.6 で指令が 0.4 なら、次の誤差は 0.4 です。1 軸の報酬は 0.6² − 0.4² − 0.10 × 0.4² = 0.184 です。指令ゼロなら改善量も報酬もゼロです。

**train 区画**。最適化では損失を小さくするので、大きくしたい報酬にはマイナスを付けます。

```python
    torch.manual_seed(run.seed)
    net = Model()
    opt = torch.optim.Adam(net.parameters(), lr=0.05)
    for step in range(200):
        loss = -reward(net)
        opt.zero_grad()
        loss.backward()
        opt.step()
        if step % 50 == 0:
            run.log(step=step, loss=loss.item())
    return net
```

### 4.3　模擬入力で APP を試す

```bash
s1 train myplan --engine "$ENGINE"
s1 project new myplanner --from myplan
```

単独で実行すると `/local/ball` の送信元がありません。そこで `workspace/s1/app/myplanner/app.hpp` の **includes 区画**に `#include <cstdio>` を書き、**control 区画**を次に置き換えます。カメラや別のノードを起動せずに予測を確認できます。

```cpp
    // 0 は検出、1 は未検出。中心 x [px] と直径 [px] を変えて順に試します。
    static const float cases[][3] = {{0, 220, 28}, {0, 320, 46.5}, {0, 420, 60}, {1, 220, 28}};
    static unsigned index = 0;
    const auto& input = cases[(index++ / 10) % 4];
    float y[2] = {};
    model::forward(input, y);
    // 単体試験ではログだけを残します。cmd_vel は送信しません。
    std::fprintf(stderr, "PLAN x=%.0f d=%.1f v=%.3f yaw=%.3f\n", input[1], input[2], y[0], y[1]);
```

```bash
s1 project build myplanner --sim
s1 sim myplanner --engine "$ENGINE" --seconds 5 --no-live
grep -h 'PLAN x=' "$S/myplanner"/sim-*/app.log | sort -u
```

| 模擬入力 | 期待する予測 |
|---|---|
| 左、直径 28 px | 前進が正、旋回が正 |
| 中央、46.5 px | 両方ほぼ 0 |
| 右、60 px | 前進が負、旋回が負 |
| 未検出 | x と直径に値が残っていても両方 0 |

自分の報酬を試すときは、別名の学習プロジェクトを作って同じ手順で書き、`reward` 内の係数 0.10 だけを 0.30 に変えます。同じ 4 入力の速度と旋回を比較します。採点式が異なるので、ログの損失値だけで優劣を決めないようにします。

<a id="one"></a>
## 5　VISION＋PLAN を 1 モデルとして自分で書く

[第12章](12-vision-plan.md) では一体型だけを作る場合の全コードを、参照先を行き来せずに読めます。

### 5.1　画像を入力、速度を出力とする

```bash
s1 project new myone --training
```

`workspace/s1/training/myone/io.yaml` を次の内容にします。中間結果の ball はモデル内部で使うため、トピックには出しません。

```yaml
robot: s1
inputs:
  camera_yuy2: /camera/image_yuy2
outputs:
  cmd_vel: /cmd_vel
timers:
  control: 50
model:
  inputs: [camera_yuy2.data.*]
  outputs: [cmd_vel.linear.x, cmd_vel.angular.z]
  timeout_ms: {camera_yuy2: 200}
  trigger: camera_yuy2
```

```bash
s1 project generate myone
```

### 5.2　同じ Model の中で処理をつなぐ

1. **model.py の layers** に、手順 3.2 の layers、続けて手順 4.1 の layers を同じ字下げで書きます。`self.slope`、`self.bias`、`self.gain` の 3 変数に計 4 個の学習値があります。
2. **model.py の compute** に、手順 3.2 の compute、続けて手順 4.1 の compute を書きます。前半で求めた `ball_action`、`ball_x`、`ball_scale` を後半でそのまま使います。生成済みの最後の `return torch.stack([cmd_vel_x, cmd_vel_z], dim=1)` は残します。
3. **train.py の definitions** に、手順 3.3 の `vision_loss` と手順 4.2 の `reward` の両方を書きます。
4. **train.py の train** は次の内容です。画像認識の損失と運動の負の報酬を足します。認識と制御のパラメーターは別々の教師で更新され、推論時は 1 回の呼び出しで両方を実行します。手順 3、4 の学習済み重みは使いません。

```python
    torch.manual_seed(run.seed)
    net = Model()
    opt = torch.optim.Adam(net.parameters(), lr=0.05)
    for step in range(200):
        loss = vision_loss(net) - reward(net)
        opt.zero_grad()
        loss.backward()
        opt.step()
        if step % 50 == 0:
            run.log(step=step, loss=loss.item())
    return net
```

### 5.3　APP で実際に追う

生成された `app.hpp` の `policy::step(*this);` をそのまま使います。手順 4.3 の模擬入力コードは入れません。

```bash
s1 train myone --engine "$ENGINE"
s1 project new myfollow --from myone
s1 project build myfollow --sim
s1 sim myfollow --engine "$ENGINE" --world ball --ball-at 0.9,0.15 --seconds 8 --live
s1 sim myfollow --engine "$ENGINE" --world ball --ball-at 1.0,0 --ball circle --seconds 30 --live
s1 sim myfollow --engine "$ENGINE" --world ball --ball-at=-1.0,0 --seconds 8 --no-live
```

静止球に向いて距離が 0.75 m 付近に落ち着くか、円運動で距離がどう変わるか、赤球が真後ろで視野外のときに停止するかを順に調べます。床に赤い物があれば誤反応し得るので、実機での使用は想定していません。

## 6　ライブ表示と測定

`--live` で表示された Lichtblick の URL を開きます。短い試験では `--seconds 60` に伸ばせます。VISION の検出は `/sim/local/ball`、一体型の指令は `/sim/cmd_vel`、車体位置は `/sim/odom` です。PLAN 単体は `app.log` で確認します。終了後は [MCAP の再生方法](08-review.md) も参照してください。

```bash
source /opt/ros/jazzy/setup.bash
python3 sdk/training/ball-follow/measure.py "$S/myeye"/sim-*
python3 sdk/training/ball-follow/measure.py "$S/myplanner"/sim-*
python3 sdk/training/ball-follow/measure.py "$S/myfollow"/sim-*
```

- `detections / observations` は検出した件数と検出メッセージの総数です。正解率を求めるには球が実際に見えたかも照合します。
- `plan_predictions` は模擬入力への予測件数です。指令を送らないので `commands` は 0 です。
- `command_hz` は受信時刻から求めた指令の頻度、`final_distance_m` は球との最終距離です。`mean_absolute_error_m` と `p95_absolute_error_m` は開始 3 秒後からの目標距離に対する絶対誤差の平均と 95 パーセンタイルです。

同じ APP を両方で比べるときは、手順 1 で `ENGINE` を切り替え、各 `s1 sim` 行だけを再実行します。学習や APP 作成を繰り返す必要はありません。Isaac の場合は PhysX と Warp、MuJoCo の場合は MuJoCo の物理と描画で実行します。

### 測定例

VISION と一体型は前方 0.9 m、左 0.15 m の静止球で 8 秒間実行しました。各列は別々の APP で測定しています。処理件数は PC の負荷や起動のタイミングでも変化します。

| SIM | VISION の検出件数 / 観測件数 | PLAN の模擬入力 4 種類 | 一体型の最終距離 | 一体型の指令頻度 |
|---|---|---|---|---|
| MuJoCo | 141 / 141 | 全パターンで予測の符号が一致 | 0.7607 m | 19.48 Hz |
| Isaac | 142 / 142 | 全パターンで予測の符号が一致 | 0.7600 m | 19.98 Hz |

PLAN のログで x=220、d=28.0 が 2 回現れるのは、同じ座標で検出と未検出を試しているためです。検出時は v=0.201、yaw=0.450、未検出時は両方 0 でした。

複数の球や箱を置いて試す手順は [第13章　3D の世界を作り、搭載カメラで撮影して学習する](13-worlds.md) にあります。

## SIM と実機に同じ APP を使う

この章の VISION、PLAN、一体型はいずれも `s1 project new --from` で作った 1 個の APP を両方の環境に使います。学習後に ONNX から生成した `model.c`、入出力を扱う `node.hpp`、自分で編集する `app.hpp` は共通です。SIM と実機で変わるのはビルド先と接続先です。SIM では `/sim`、機体では機体別の名前空間が付くため、コードに `/sim` を直接書かないでください。

```bash
for app in myeye myplanner myfollow; do
    s1 project build "$app" --sim
    s1 project build "$app"
done
```

この操作はコンパイルのみです。PLAN 単体で模擬入力を与える教材は実機向けにも模擬入力のままです。実際のカメラからの検出を渡すには [第10章の分離型](10-ball-pair.md) を使います。

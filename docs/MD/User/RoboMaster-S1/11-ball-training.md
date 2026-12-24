# 11　VISION と PLAN を別々に学習し、1 つのプロジェクトで結合して動かす

赤い球を見つけるモデル（VISION）と、見つけた球に対してどう動くかを決めるモデル（PLAN）を、別々の学習プロジェクトで学習します。そのあと 2 つを 1 つのプロジェクトのノードとして結合し、SIM で球を追わせます。

```text
学習（別々）   ballvision: カメラ画像 → 球の有無、中心 x・y、直径      教師あり学習（CNN）
               ballplan:   球の有無、中心 x、直径 → 前進速度、旋回速度  強化学習（PPO、MLP）

実行（結合）   カメラ → [vision ノード] → local/ball → [plan ノード] → cmd_vel → 車体
```

| 作るもの | 入力 → 出力 | モデル | 学習方法 | 正解や報酬の出どころ |
|---|---|---|---|---|
| [VISION](#vision) `ballvision` | カメラ画像 → 検出の有無、中心 x・y、直径 | CNN（重み 約 14 万個） | 教師あり学習 | SIM が知っている球の写り方 `envs.marker()` |
| [PLAN](#plan) `ballplan` | 検出の有無、中心 x、直径 → 前進速度、旋回速度 | MLP（重み 1250 個） | 強化学習（PPO） | 物理 SIM の中で走らせた結果に付ける報酬 `reward()` |
| [結合](#pair) `ballpair` | カメラ画像 → 車体の動き | 上の 2 つをノードとしてつなぐ | 学習しない | — |

「赤い画素を探す」「球が大きく写ったら止まる」といった式は、どちらのモデルにも書きません。VISION は画像と正解の組から、PLAN は報酬から、それぞれ重みを学習します。

2 つのモデルは、互いの学習済みファイルを使わずに学習します。PLAN の学習中、入力の「球の写り方」は SIM が直接計算します。結合して初めて、VISION の出力が PLAN の入力になります。

**試験条件**は市松模様の床と灰色の壁、赤球 1 個、ジンバル固定です。学習もこの世界だけで行うため、別の背景や別の色の球では動作を確認していません。SIM 専用の練習として進めてください。1 個のモデルでカメラ画像から速度までを学習する方法は [第12章](12-vision-plan.md) にあります。

## 1　環境を準備する

初回だけ [S1 の PC セットアップ](01-drive.md) に従い、Ubuntu 24.04 x86_64 と Docker Engine、Compose v2 を用意します。ホスト PC のリポジトリ直下で、MuJoCo のみ使う場合は `./dev-env/scripts/run-dev setup --without-isaac`、Isaac も使う場合は `./dev-env/scripts/run-dev setup` を実行します。次に `./dev-env/scripts/run-dev gui` で起動し、表示された URL から KDE を開きます。

以下は **KDE 内の Bash 端末**で実行します。新しい端末を開いたらこの設定をやり直します。

```bash
cd /robo-dev-env
T=workspace/s1/training
S=workspace/s1/results/sessions
ENGINE=mujoco
```

学習は MuJoCo で行います。カメラ画像と球の写り方を作れる学習環境が MuJoCo だけだからです。`ENGINE` は完成した APP を試す SIM の選択です。Isaac で試す場合は [GPU と Isaac の準備](04-isaac.md) を済ませ、NVIDIA の利用条件に同意済みのときだけ次も実行します。

```bash
ENGINE=isaac
export ACCEPT_EULA=Y
```

学習名は `ballvision` と `ballplan`、結合するプロジェクト名は `ballpair` にします。どれも未使用の名前を選んでください。

## 2　共通の編集手順

1. `s1 project new 名前 --training` で空の学習プロジェクトを作ります。
2. `io.yaml` を書きます。`model.inputs` と `model.outputs` の順番が、Python の変数、ONNX、生成 C、APP の配列の順番になります。
3. `s1 project generate 名前` を実行します。ここで `model.py` と `train.py` ができます。以降は **USER CODE BEGIN と END の間だけを置き換えます**。区画名の行は残し、最初から入っている TODO や探索のサンプルは消します。各例には字下げを含めてあります。
4. `s1 train 名前 --engine mujoco` は `train.py` の `train(run)` を呼びます。返したモデルは `workspace/s1/results/training/名前/` に保存され、ONNX と生成 C の出力が PyTorch と一致するかも検査されます。

| ファイルと区画 | 自分で書く内容 |
|---|---|
| model.py の definitions | 定数や補助関数 |
| model.py の layers | 学習する層 |
| model.py の compute | 1 回の推論。生成済みの変数に結果を代入する。末尾の return は SDK が用意する |
| train.py の definitions | 場面の作り方、損失、報酬、学習の手順 |
| train.py の train | モデルを作って学習し、最後に返す |
| train.py の evaluate | 学習に使っていない場面での評価 |

<a id="vision"></a>
## 3　VISION を教師あり学習で作る

### 3.1　プロジェクトと入出力

```bash
s1 project new ballvision --training
```

`workspace/s1/training/ballvision/io.yaml` を次の内容に置き換えます。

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

| 項目 | 意味 |
|---|---|
| camera_yuy2.data.* | 640 × 360 画素、1 画素平均 2 バイト。1 枚分の 460800 値を float32 で受け取る |
| ball | ノード間の信号 `local/ball`。型は `visualization_msgs/msg/ImageMarker` |
| ball.action | 0 なら球が写っている、1 なら写っていない |
| ball.position.x、ball.position.y | 画像上の球の中心。単位は画素で、左上が (0, 0) |
| ball.scale | 画像上の球の直径。単位は画素 |

```bash
s1 project generate ballvision
```

### 3.2　model.py に CNN を書く

`workspace/s1/training/ballvision/model.py` を開きます。definitions 区画には、出力の尺度と、画像を縮める関数を書きます。460800 個の値をそのまま CNN に入れると重いので、8 × 8 画素ごとの平均にします。この関数に学習する重みはありません。

```python
SIZE = (640.0, 360.0, 100.0)  # 中心 x、中心 y、直径をこの値で割って、CNN には 0〜1 前後の値で覚えさせます


def shrink(yuy2):
    """YUY2 の画像を 8×8 画素ごとの平均に縮めます。形は (N, 4, 45, 80)、値は 0〜1 です。学習する重みはありません。"""
    # YUY2 は 2 画素で Y0, U, Y1, V の 4 バイト。U が青み、V が赤みを表します。
    pairs = yuy2.reshape(-1, 360, 320, 4).permute(0, 3, 1, 2)
    return torch.nn.functional.avg_pool2d(pairs, (8, 4)) / 255
```

layers 区画です。

```python
        # 畳み込み 3 層で画像を 6×10 まで縮め、全結合 2 層で 4 個の値にします。
        # 4 個は「球が写っている見込み」「中心 x」「中心 y」「直径」です。赤い画素を探す式は書きません。
        self.cnn = torch.nn.Sequential(
            torch.nn.Conv2d(4, 16, 5, stride=2, padding=2), torch.nn.ReLU(),
            torch.nn.Conv2d(16, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Conv2d(32, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Flatten(),
            torch.nn.Linear(32 * 6 * 10, 64), torch.nn.ReLU(),
            torch.nn.Linear(64, 4))
```

| 層 | 出力の形 | 重みの数 |
|---|---|---:|
| Conv2d(4, 16, 5) | 16 × 23 × 40 | 1616 |
| Conv2d(16, 32, 3) | 32 × 12 × 20 | 4640 |
| Conv2d(32, 32, 3) | 32 × 6 × 10 | 9248 |
| Linear(1920, 64) | 64 | 122944 |
| Linear(64, 4) | 4 | 260 |

合計 138708 個です。学習後のログの `parameters` と一致します。

compute 区画です。CNN の 4 個の出力を、ImageMarker の値に直します。

```python
        out = self.cnn(shrink(camera_yuy2_data))
        # 1 個目が 0 より大きければ「写っている」と判定します。ImageMarker の action は 0 が検出、1 が未検出です。
        seen = (out[:, 0] > 0).float()
        ball_action = 1 - seen
        # 写っていないときは、位置と直径を 0 にします。
        ball_x = seen * SIZE[0] * out[:, 1]
        ball_y = seen * SIZE[1] * out[:, 2]
        ball_scale = seen * SIZE[2] * out[:, 3]
```

### 3.3　train.py に正解と損失を書く

`workspace/s1/training/ballvision/train.py` の definitions 区画です。

```python
from model import SIZE, shrink

torch.set_num_threads(4)  # 小さな CNN は、スレッドを増やしすぎるとかえって遅くなります


def scenes(rng, count):
    """車体と球の置き方を count 通り作ります。球は視野の外や画像の端にも置きます。"""
    x, y = rng.uniform(-0.5, 0.5, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    distance = rng.uniform(0.3, 1.4, count)
    # 車体の正面から見た球の向き rad。カメラに写るのは左右 45 度（約 0.79 rad）までなので、一部は写りません。
    bearing = rng.uniform(-1.2, 1.2, count)
    return dict(x=x, y=y, yaw=yaw, ball_x=x + distance * np.cos(yaw + bearing), ball_y=y + distance * np.sin(yaw + bearing))


def samples(envs, rng, images):
    """カメラ画像と正解の組を集めます。正解は SIM が知っている球の写り方で、[未検出なら 1, 中心 x, 中心 y, 直径] です。"""
    xs, ys = [], []
    for _ in range(images // envs.count):
        scene = scenes(rng, envs.count)
        envs.reset(scene['x'], scene['y'], scene['yaw'])
        envs.ball(scene['ball_x'], scene['ball_y'])
        xs.append(shrink(torch.from_numpy(envs.observe())))
        ys.append(torch.from_numpy(envs.marker()).float())
    return torch.cat(xs), torch.cat(ys)


def loss_of(out, label):
    """写っているかどうかの分類の誤差と、写っているときの位置と直径の誤差を足します。"""
    seen = 1 - label[:, 0]
    found = torch.nn.functional.binary_cross_entropy_with_logits(out[:, 0], seen)
    where = (out[:, 1:] - label[:, 1:] / torch.tensor(SIZE)).square().sum(1)
    return found + 10 * (where * seen).sum() / seen.sum().clamp_min(1)
```

| 関数 | 役割 |
|---|---|
| scenes | 車体と球の置き方を乱数で決める。球は 0.3〜1.4 m、正面から左右 1.2 rad 以内。視野の外や画像の端に来る場面も混ぜる |
| samples | 場面を SIM に反映し、カメラ画像 `envs.observe()` と正解 `envs.marker()` の組を集める |
| loss_of | 「写っているか」の分類誤差と、写っているときの位置・直径の二乗誤差 |

`envs.marker()` は、MuJoCo が「どの画素にどの物体が写ったか」を描画した結果から、球の画素の重心と面積を求めた値です。球の画素が 12 個未満なら「写っていない」になります。正解は SIM が作るので、画像に手で印を付ける作業はありません。

train 区画です。

```python
    torch.manual_seed(run.seed)  # 同じ seed なら同じ結果になります
    rng = np.random.default_rng(run.seed)
    net = Model()
    # カメラ画像は MuJoCo で描画します。world='ball' は s1 sim --world ball と同じ、赤い球が 1 個ある世界です。
    envs = run.envs('mujoco', world='ball')
    xs, ys = samples(envs, rng, images=12000)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    epochs = 40
    # 学習率を少しずつ 0 まで下げます。終盤の細かい調整で、位置と直径の誤差が小さくなります。
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    for epoch in range(epochs):
        for rows in torch.randperm(len(xs)).split(64):
            loss = loss_of(net.cnn(xs[rows]), ys[rows])
            opt.zero_grad()
            loss.backward()
            opt.step()
        schedule.step()
        run.log(epoch=epoch + 1, loss=loss.item())
    return net
```

evaluate 区画の `return None` を次に置き換えます。

```python
    # 学習に使っていない画像で、判定の正解率と、位置・直径の誤差（画素）を調べます。
    xs, ys = samples(run.envs('mujoco', world='ball'), np.random.default_rng(run.seed + 1), images=1600)
    with torch.no_grad():
        out = model.cnn(xs)
    seen = ys[:, 0] < 0.5
    error = (out[:, 1:] * torch.tensor(SIZE) - ys[:, 1:]).abs()[seen].mean(0)
    return dict(seen_accuracy=float(((out[:, 0] > 0) == seen).float().mean()), balls_in_view=int(seen.sum()),
                x_error_px=float(error[0]), y_error_px=float(error[1]), scale_error_px=float(error[2]))
```

### 3.4　学習する

```bash
s1 train ballvision --engine mujoco
```

学習中は 1 周（epoch）ごとに損失が出ます。

```text
{"epoch": 1, "loss": 1.6409}
{"epoch": 5, "loss": 0.3966}
{"epoch": 20, "loss": 0.1438}
{"epoch": 40, "loss": 0.0310}
```

最後に、学習に使っていない 1600 枚での評価が `evaluation` に出ます。

| evaluation の項目 | 意味 | 測定例 |
|---|---|---:|
| seen_accuracy | 「写っている / いない」の判定が正解と一致した割合 | 0.994 |
| balls_in_view | 1600 枚のうち、球が写っていた枚数 | 949 |
| x_error_px、y_error_px | 写っていた画像での、中心の誤差の平均 | 8.9 画素、2.7 画素 |
| scale_error_px | 同じく、直径の誤差の平均 | 0.6 画素 |

測定例は 16 コアの CPU、GPU なし、`seed` 43 の値で、学習にかかった時間は約 1 分 40 秒でした。評価には、球が画像の端で一部だけ写っている場面も含みます。ログの最後で `parameters` が 138708、PyTorch と生成 C の出力が一致したことを確認します。

<a id="plan"></a>
## 4　PLAN を強化学習で作る

### 4.1　プロジェクトと入出力

```bash
s1 project new ballplan --training
```

`workspace/s1/training/ballplan/io.yaml` を次の内容に置き換えます。入力は VISION の出力と同じ信号 `ball` です。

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
```

| 項目 | 意味 |
|---|---|
| ball.action、ball.position.x、ball.scale | VISION が送る検出の有無、中心 x、直径。中心 y は使わない |
| cmd_vel.linear.x | 前進が正の速度。単位は m/s |
| cmd_vel.angular.z | 左旋回が正の角速度。単位は rad/s |
| timeout_ms | 200 ms より古い検出は使わず、速度 0 を送る |

```bash
s1 project generate ballplan
```

### 4.2　model.py に MLP を書く

`workspace/s1/training/ballplan/model.py` の definitions 区画です。

```python
SPEED = (0.30, 0.80)  # 出力 1 のときの前進速度 m/s と旋回速度 rad/s


def features(action, x, scale):
    """VISION の出力を、MLP に入れる 3 個の値にします。[写っていれば 1, 中心の左右のずれ（-1〜1）, 直径 / 100]"""
    seen = 1 - action
    return torch.stack([seen, seen * (x - 320) / 320, seen * scale / 100], dim=1)
```

layers 区画です。

```python
        # 入力 3 個、隠れ層 32 個 × 2、出力 2 個の小さな MLP です。「球が大きく写ったら止まる」といった式は書きません。
        self.mlp = torch.nn.Sequential(
            torch.nn.Linear(3, 32), torch.nn.Tanh(),
            torch.nn.Linear(32, 32), torch.nn.Tanh(),
            torch.nn.Linear(32, 2), torch.nn.Tanh())
```

compute 区画です。

```python
        out = self.mlp(features(ball_action, ball_x, ball_scale))
        cmd_vel_x = SPEED[0] * out[:, 0]
        cmd_vel_z = SPEED[1] * out[:, 1]
```

重みは 3×32+32、32×32+32、32×2+2 の合計 1250 個です。

### 4.3　train.py に課題、報酬、PPO を書く

`workspace/s1/training/ballplan/train.py` の definitions 区画です。

```python
from model import SPEED, features

DT = 0.1      # 学習中に指令を出す間隔 s
STEPS = 40    # 1 試行の長さ。40 回で 4 秒
GOAL = 0.75   # 報酬が目指す距離 m（車体の中心から球の中心まで）。変えると、止まる距離が変わります
torch.set_num_threads(4)  # 小さなモデルは、スレッドを増やしすぎるとかえって遅くなります


def scenes(rng, count, hidden=0.2):
    """車体と球の置き方を count 通り作ります。hidden の割合で、球を車体の後ろ（画像に写らない位置）に置きます。"""
    x, y = rng.uniform(-0.5, 0.5, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    distance = rng.uniform(0.45, 1.4, count)
    seen = rng.random(count) >= hidden
    # 車体の正面から見た球の向き rad。左が正。カメラに写るのは左右 45 度までです。
    bearing = rng.uniform(-0.5, 0.5, count) + np.where(seen, 0, np.pi)
    return dict(x=x, y=y, yaw=yaw, seen=seen,
                ball_x=x + distance * np.cos(yaw + bearing), ball_y=y + distance * np.sin(yaw + bearing))


def place(envs, scene):
    envs.reset(scene['x'], scene['y'], scene['yaw'])
    envs.ball(scene['ball_x'], scene['ball_y'])


def look(envs):
    """SIM が計算した「球の写り方」（VISION の出力と同じ ball の 3 個の値）を、MLP に入れる形にして返します。"""
    ball = torch.from_numpy(envs.observe()).float()
    return features(ball[:, 0], ball[:, 1], ball[:, 2])


def errors(envs, target):
    """球までの距離と target の差 m、球の向き rad。SIM が知っている本当の位置から計算し、モデルには渡しません。"""
    dx, dy = envs.ball_x - envs.x, envs.ball_y - envs.y
    bearing = (np.arctan2(dy, dx) - envs.yaw + np.pi) % (2 * np.pi) - np.pi
    return np.hypot(dx, dy) - target, bearing


def reward(before, after, action, seen):
    """1 ステップの報酬。before と after は、指令の前後の (距離の差, 向き)。車体ごとの値を返します。"""
    # 目標の距離と正面に近づいた分が得点です。最高速度で進める量で割るので、全速でまっすぐ近づくと 1 点です。
    progress = ((np.abs(before[0]) - np.abs(after[0])) / (SPEED[0] * DT)
                + (np.abs(before[1]) - np.abs(after[1])) / (SPEED[1] * DT))
    # 球が写っていないときは、動かないのが正解です。出した指令の大きさの 10 倍を減点します。
    score = np.where(seen, progress, -10 * np.abs(action).sum(axis=1))
    # 大きな指令には常に少し減点します。0.10 を上げると、動きが控えめになります。
    return score - 0.10 * np.square(action).sum(axis=1)


def rollout(net, critic, noise, envs, rng):
    """全部の車体で 1 試行ずつ走らせ、PPO の更新に使う記録を返します。"""
    scene = scenes(rng, envs.count)
    place(envs, scene)
    seen = scene['seen']
    state = lambda: torch.from_numpy(np.stack([*errors(envs, GOAL), seen], axis=1)).float()
    rows = []
    for _ in range(STEPS):
        before = errors(envs, GOAL)
        seen_ball, privileged = look(envs), state()
        with torch.no_grad():
            mean = net.mlp(seen_ball)
            action = mean + noise.exp() * torch.randn_like(mean)  # 試しに少しずらした指令を出します
            log_prob = torch.distributions.Normal(mean, noise.exp()).log_prob(action).sum(1)
            value = critic(privileged)[:, 0]
        command = action.clamp(-1, 1)
        envs.act(command.numpy() * SPEED)
        envs.step(DT)
        score = reward(before, errors(envs, GOAL), command.numpy(), seen)
        rows.append((seen_ball, privileged, action, log_prob, value, torch.from_numpy(score).float()))
    with torch.no_grad():
        future = critic(state())[:, 0]  # 試行を打ち切った先の得点の見込み
    envs.stop()
    return rows, future


def advantages(rows, future, discount=0.97, trace=0.95):
    """GAE。各ステップの指令が、採点役の見込みよりどれだけ良い結果につながったかを求めます。"""
    gain, result = torch.zeros_like(future), []
    for *_, value, score in reversed(rows):
        delta = score + discount * future - value
        gain = delta + discount * trace * gain
        result.append(gain)
        future = value
    return torch.stack(result[::-1])


def improve(run, net, envs, rng, iterations=200):
    """強化学習（PPO）。物理 SIM の中で走らせ、reward() の合計が増える向きに MLP の重みを直します。"""
    # 採点役（critic）は学習中しか使わないので、球の写り方ではなく本当の位置を入力にします。
    critic = torch.nn.Sequential(torch.nn.Linear(3, 64), torch.nn.Tanh(), torch.nn.Linear(64, 1))
    noise = torch.nn.Parameter(torch.full((2,), -1.0))  # 指令に加えるばらつきの対数。exp(-1.0) は約 0.37
    opt = torch.optim.Adam([dict(params=net.parameters(), lr=1e-3), dict(params=[noise], lr=1e-3),
                            dict(params=critic.parameters(), lr=3e-3)])
    # 学習率を少しずつ 0 まで下げます。終盤は小さな修正だけになり、止まる位置が落ち着きます。
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, iterations)
    for iteration in range(iterations):
        rows, future = rollout(net, critic, noise, envs, rng)
        gain = advantages(rows, future)
        inputs, privileged, action, old_log_prob, value, score = (torch.stack(column).flatten(0, 1) for column in zip(*rows))
        target = gain.flatten() + value
        gain = (gain.flatten() - gain.mean()) / (gain.std() + 1e-6)
        for _ in range(4):
            for i in torch.randperm(len(inputs)).split(128):
                policy = torch.distributions.Normal(net.mlp(inputs[i]), noise.exp())
                ratio = (policy.log_prob(action[i]).sum(1) - old_log_prob[i]).exp()
                # 良かった指令の確率を上げます。ただし 1 回の更新で元の方策から 2 割以上は離しません。
                actor_loss = -torch.min(ratio * gain[i], ratio.clamp(0.8, 1.2) * gain[i]).mean()
                critic_loss = torch.nn.functional.mse_loss(critic(privileged[i])[:, 0], target[i])
                # 最初の 5 回は採点役だけを学習させ、見込みが当たるようになってから MLP を動かします。
                loss = critic_loss + (actor_loss if iteration >= 5 else 0)
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 0.5)
                opt.step()
        schedule.step()
        # 球が写っている試行の、1 試行あたりの報酬の平均。ばらつきを加えた指令での点数です。
        run.log(stage='ppo', iteration=iteration + 1, mean_reward=score[privileged[:, 2] > 0].mean().item() * STEPS)


def trial(net, envs, rng):
    """ばらつきを加えずに 1 試行ずつ走らせ、最後に残った距離の差 m と向き rad、球が写っていないときに動いた量を返します。"""
    scene = scenes(rng, envs.count)
    place(envs, scene)
    moved = np.zeros(envs.count)
    for _ in range(STEPS):
        with torch.no_grad():
            command = net.mlp(look(envs)).numpy()
        envs.act(command * SPEED)
        envs.step(DT)
        moved += np.abs(command).sum(axis=1) / STEPS
    envs.stop()
    gap, bearing = errors(envs, GOAL)
    return np.abs(gap)[scene['seen']], np.abs(bearing)[scene['seen']], moved[~scene['seen']]
```

| 関数 | 役割 |
|---|---|
| scenes、place | 車体と球の置き方を乱数で決めて SIM に反映する。球は 0.45〜1.4 m、正面から左右 0.5 rad 以内。5 回に 1 回は車体の後ろ |
| look | `envs.observe()` が返す球の写り方（`ball.action`、`ball.position.x`、`ball.scale`）を MLP の入力にする |
| errors | 球までの距離と目標の差、球の向き。報酬と評価で使う。モデルには渡さない |
| reward | 採点。1 ステップごとに呼ぶ |
| rollout、advantages、improve | PPO。走らせて記録し、良かった指令が出やすくなるよう重みを直す |
| trial | 学習後の評価。ばらつきを加えずに走らせる |

**入力は SIM が作る**　io.yaml の入力に `ball` を選び、`run.envs('mujoco', world='ball')` の環境を使うと、`envs.observe()` は `envs.marker()` と同じ値を返します。誤差のない検出器の出力です。VISION の学習結果は使いません。

**報酬の読み方**　車体が全速でまっすぐ目標の距離に近づくと 1 ステップ 1 点、遠ざかるとマイナスです。向きも同じ尺度で足します。例えば 1 ステップで距離の差が 0.30 m から 0.28 m に縮み、向きが変わらず、前進の指令が 0.7 なら、0.02 ÷ (0.30 × 0.1) − 0.10 × 0.7² ≈ 0.62 点です。球が写らない場面では、動くほど減点されます。

**PPO の読み方**　`rollout` では MLP の出力にばらつきを加えた指令を出します。`advantages` は、その指令が採点役（critic）の見込みより良い結果につながったかを求めます。`improve` は、良かった指令の確率が上がる向きに MLP の重みを動かします。採点役は学習中しか使わないので、球の本当の位置を入力にしています。APP には入りません。お手本の指令はどこにもありません。重みは乱数の初期値から、報酬だけで決まります。

train 区画です。

```python
    torch.manual_seed(run.seed)  # 同じ seed なら同じ結果になります
    rng = np.random.default_rng(run.seed)
    net = Model()
    # world='ball' は s1 sim --world ball と同じ、赤い球が 1 個ある世界です。
    # 入力の ball は、SIM が球の本当の写り方から計算します。VISION のモデルは、この学習では使いません。
    envs = run.envs('mujoco', world='ball')
    improve(run, net, envs, rng)
    return net
```

evaluate 区画の `return None` を次に置き換えます。

```python
    # 学習に使っていない乱数で場面を作り、止まった位置を調べます。結果は manifest.json の evaluation に残ります。
    rng = np.random.default_rng(run.seed + 1)
    envs = run.envs('mujoco', world='ball')
    gaps, bearings, moved = (np.concatenate(column) for column in zip(*(trial(model, envs, rng) for _ in range(4))))
    return dict(distance_error_m=float(gaps.mean()), bearing_error_rad=float(bearings.mean()),
                command_without_ball=float(moved.mean()) if len(moved) else 0.0)
```

### 4.4　学習する

```bash
s1 train ballplan --engine mujoco
```

学習中は反復ごとに `mean_reward` が出ます。球が写っている試行の、1 試行あたりの報酬の平均です。

```text
{"stage": "ppo", "iteration": 1, "mean_reward": -9.2}
{"stage": "ppo", "iteration": 25, "mean_reward": -4.2}
{"stage": "ppo", "iteration": 50, "mean_reward": 5.6}
{"stage": "ppo", "iteration": 100, "mean_reward": 9.6}
{"stage": "ppo", "iteration": 200, "mean_reward": 10.3}
```

最初は乱数の重みなので、でたらめに動いて減点されます。50 回目あたりから球に近づけるようになります。`mean_reward` は場面を毎回作り直し、ばらつきを加えた指令で走らせた点数なので上下します。学習の良し悪しは、最後に出る `evaluation` で判断します。

| evaluation の項目 | 意味 | 測定例 |
|---|---|---:|
| distance_error_m | 4 秒走らせたあとの、球との距離と `GOAL` の差の平均 | 0.0080 m |
| bearing_error_rad | 同じく、球の向きのずれの平均 | 0.0105 rad |
| command_without_ball | 球が写っていない試行で出した指令の大きさの平均。上限を 1 とした前進と旋回の和 | 0.015 |

測定例は同じ PC、`seed` 43 の値で、学習にかかった時間は約 3 分半でした。ログの最後で `parameters` が 1250、PyTorch と生成 C の出力が一致したことを確認します。

<a id="pair"></a>
## 5　2 つのモデルを 1 つのプロジェクトに結合する

```bash
s1 project new ballpair
s1 project node add ballpair vision --from ballvision
s1 project node add ballpair plan --from ballplan
s1 project node list ballpair
s1 project build ballpair --sim
```

`node add --from 学習名` は、学習結果を組み込んだノードを作ります。`workspace/s1/app/ballpair/` の下に `vision/` と `plan/` ができ、それぞれが自分の `main.cpp` と `model.c` を持つ別々のプログラムになります。

| ノード | 中身 | 受け取る | 送る |
|---|---|---|---|
| vision | `ballvision` の CNN を変換した model.c | `camera/image_yuy2` | `local/ball` |
| plan | `ballplan` の MLP を変換した model.c | `local/ball` | `cmd_vel` |

2 つをつなぐコードは書きません。両方の io.yaml が同じ信号 `ball`（トピック `local/ball`）を、vision は outputs、plan は inputs に選んでいるからです。各ノードの app.hpp にある `policy::step(*this);` が、入力の取得、モデルの実行、出力の配信を行います。

vision は、最初のカメラ画像が届くまで何も送りません。そのあいだ plan は `timeout_ms` により「入力なし」と判断して速度 0 を送ります。

学習をやり直したときは、`s1 train` のあとで `s1 project generate ballpair` を実行すると、両方のノードの model.c が新しい学習結果から作り直されます。片方だけ学習し直しても構いません。

## 6　静止球、移動球、視野外で試す

```bash
s1 sim ballpair --engine "$ENGINE" --world ball --ball-at 0.9,0.15 --seconds 8 --live
s1 sim ballpair --engine "$ENGINE" --world ball --ball-at 1.0,0 --ball circle --seconds 12 --live
s1 sim ballpair --engine "$ENGINE" --world ball --ball-at=-1.0,0 --seconds 8 --no-live
```

`s1 sim ballpair` は 2 つのノードを同時に起動します。表示された Lichtblick の URL を開き、カメラ `/sim/camera/image_color`、検出 `/sim/local/ball`、指令 `/sim/cmd_vel`、車体位置 `/sim/odom` を確認します。ゆっくり観察するには `--seconds 60` に変更します。

```bash
source /opt/ros/jazzy/setup.bash
python3 sdk/training/ball-follow/measure.py "$S/ballpair"/sim-*
```

- `detections / observations` は、vision が「写っている」と送った件数と、検出メッセージの総数です。
- `command_hz` は受信時刻から求めた指令の頻度、`final_distance_m` は球との最終距離です。`mean_absolute_error_m` と `p95_absolute_error_m` は、開始 3 秒後からの目標距離 0.75 m に対する絶対誤差の平均と 95 パーセンタイルです。

| 条件 | 確認点 | 測定例（MuJoCo） |
|---|---|---|
| 静止球 | 最終距離 final_distance_m が 0.75 m に近づく | 0.7306 m。開始 3 秒後からの平均絶対誤差 0.0155 m、指令 20.0 Hz、検出 142 / 142 |
| 円運動 | 最初の 3 秒を除く平均絶対誤差 mean_absolute_error_m | 0.0972 m、95 パーセンタイル 0.1655 m。静止球より誤差が増えた |
| 真後ろ | 球が写らないので検出が 0 件。final_distance_m が開始時の 1.0 m から変わらない | 検出 0 / 150、1.0195 m |

真後ろの条件でも `nonzero_commands` は 0 になりません。球が写っていないときの MLP の出力は厳密な 0 にはならず、上限の 1〜2% の小さな指令が出続けます。測定例では 8 秒間で球との距離が約 2 cm 変わりました。

各条件 1 回ずつの測定です。Isaac では測定していません。

## 7　誤差がどちらのモデルから来たかを調べる

2 つに分けると、うまく追えないときに原因を切り分けられます。

| 調べること | 見るもの |
|---|---|
| 球を正しく見つけているか | 記録の `/sim/local/ball`（vision の出力）を、カメラ画像に重ねて見る。VISION の evaluation の `x_error_px`、`scale_error_px` |
| 正しい検出が来たときに正しく動くか | PLAN の evaluation の `distance_error_m`。PLAN は誤差のない検出で学習・評価している |
| 結合したときの誤差 | 手順 6 の `final_distance_m` |

測定例では、PLAN 単体の `distance_error_m` が 0.008 m、結合後の静止球では目標との差が 0.019 m でした。差の分は、VISION の誤差が PLAN の入力に入ったものです。球の直径は 0.9 m 先で約 40 画素、0.75 m 先で約 49 画素に写るので、0.75 m 付近では直径 1 画素の誤差が距離 約 1.5 cm に相当します。

止まる距離を変えたいときは、PLAN の train.py の `GOAL` を変えて `s1 train ballplan` と `s1 project generate ballpair` をやり直します。VISION は学習し直しません。逆に、背景を変えて認識だけを学習し直すときは、PLAN はそのまま使えます。

## 8　問題が起きたとき

- `カメラ画像を作れるのは MuJoCo の球の世界だけです` と出たら、train 区画と evaluate 区画の `run.envs('mujoco', world='ball')` を確認します。
- 学習が極端に遅いときは、definitions の `torch.set_num_threads(4)` が残っているかを確認します。スレッド数が多いと、SIM のプロセスと CPU を取り合います。
- 入力の形が合わないときは io.yaml を確認して `s1 project generate 名前` を再実行します。残った USER CODE 内の変数名も確認します。
- `node add --from 学習名` が止まるときは、その学習名で `s1 train` が最後まで終わっているかを確認します。
- 車体が動かないときは、記録の `/sim/local/ball` と `/sim/cmd_vel` を順に見ます。検出が出ていなければ vision、検出が出ているのに指令が 0 なら plan の側です。

## SIM と実機に同じ APP を使う

結合したプロジェクトの 2 つのノードは、SIM と実機で同じソースを使います。学習後に ONNX から生成した `model.c`、入出力を扱う `node.hpp`、自分で編集する `app.hpp` は共通で、変わるのはビルド先と接続先です。SIM では `/sim`、機体では機体別の名前空間が付くため、コードに `/sim` を直接書かないでください。

```bash
s1 project build ballpair --sim
s1 project build ballpair
```

この操作はコンパイルのみです。この章のモデルは SIM の 1 つの世界だけで学習しているため、実機での動作は確認していません。色や照明の違いを含めて学習する例は [第10章](10-ball-pair.md)、複数の物体を置いた世界で試す手順は [第13章](13-worlds.md) にあります。

# 12　カメラ画像から車体の動きまでを、1 個のモデルで強化学習する

カメラ画像 1 枚から前進速度と旋回速度を出すモデルを、CNN と強化学習（PPO）だけで学習します。この章だけで学習、C++ APP の作成、MuJoCo と Isaac での試験まで進められます。[第11章](11-ball-training.md) の VISION と PLAN の学習済みファイルは不要です。

```text
カメラ YUY2 → 8×8 画素の平均 → 畳み込み 3 層 → 全結合 2 層 → 速度 2 値
               （固定の縮小）   └──── 約 14 万個の重みを学習 ────┘
```

「赤い画素を探す」「球の大きさから距離を求める」といった式は書きません。球の位置の正解も、お手本の指令も使いません。CNN の重みは乱数の初期値から始まり、物理 SIM の中で走らせた結果に付く報酬だけで決まります。

| 項目 | 内容 |
|---|---|
| 学習方法 | 強化学習（PPO）。模倣学習や教師あり学習の段階はない |
| モデルが受け取るもの | カメラ画像だけ |
| 自分で書くもの | CNN の層、課題（球の置き方）、報酬 `reward()`、PPO の手順 |
| 球の本当の位置を使う場所 | 報酬の計算と、学習中だけ使う採点役（critic）。APP には入らない |

学習中は車体が物理 SIM の中を走り、動いた先の画像をまた見て次の指令を出します。

**試験条件**は市松模様の床と灰色の壁、赤球 1 個、ジンバル固定です。学習もこの世界だけで行うため、別の背景や別の色の球では動作を確認していません。SIM 専用の練習として進めてください。

## 1　準備とプロジェクトの作成

初回だけ [S1 の PC セットアップ](01-drive.md) に従い、Ubuntu 24.04 x86_64 と Docker Engine、Compose v2 を用意します。ホスト PC のリポジトリ直下で、MuJoCo のみ使う場合は `./dev-env/scripts/run-dev setup --without-isaac`、Isaac も使う場合は `./dev-env/scripts/run-dev setup` を実行します。次に `./dev-env/scripts/run-dev gui` で起動し、表示された URL から KDE を開きます。

以下は **KDE 内の Bash 端末**で実行します。新しい端末を開いたらこの設定をやり直します。

```bash
cd /robo-dev-env
T=workspace/s1/training
S=workspace/s1/results/sessions
ENGINE=mujoco
```

学習は MuJoCo で行います。カメラ画像を描画できる学習環境が MuJoCo だけだからです。`ENGINE` は完成した APP を試す SIM の選択です。Isaac で試す場合は [GPU と Isaac の準備](04-isaac.md) を済ませ、NVIDIA の利用条件に同意済みのときだけ次も実行します。

```bash
ENGINE=isaac
export ACCEPT_EULA=Y
```

ここでは学習名を `redmotion`、APP 名を `redchase` にします。どちらも未使用の名前を選んでください。

```bash
s1 project new redmotion --training
ls "$T/redmotion"
```

## 2　io.yaml で画像と車体速度を選ぶ

`workspace/s1/training/redmotion/io.yaml` を次の内容に置き換えます。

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

| 項目 | 意味 |
|---|---|
| camera_yuy2.data.* | 640 × 360 画素、1 画素平均 2 バイト。1 枚分の 460800 値を float32 で受け取る |
| cmd_vel.linear.x | 前進が正の速度。単位は m/s |
| cmd_vel.angular.z | 左旋回が正の角速度。単位は rad/s |
| control | 50 ms ごとに制御する。目安は 20 Hz |
| timeout_ms | 200 ms より古い画像を推論に使わない |

```bash
s1 project generate redmotion
grep -n 'USER CODE' "$T/redmotion"/{model,train}.py
```

ここからは各ファイルの指定された `USER CODE BEGIN` と `USER CODE END` の間だけを置き換えます。区画名の行は残します。区画に最初から入っている TODO や探索のサンプルは消します。各例には字下げを含めてあります。

## 3　model.py に CNN を書く

### 3.1　definitions 区画

`workspace/s1/training/redmotion/model.py` を開きます。速度の上限と、画像を縮める関数を書きます。460800 個の値をそのまま CNN に入れると重いので、8 × 8 画素ごとの平均にします。この関数に学習する重みはありません。train.py からも同じ関数を使います。

```python
SPEED = (0.30, 0.80)  # 前進 m/s と旋回 rad/s の上限。モデルの出力 -1〜1 にこの値を掛けます


def shrink(yuy2):
    """YUY2 の画像を 8×8 画素ごとの平均に縮めます。形は (N, 4, 45, 80)、値は 0〜1 です。学習する重みはありません。"""
    # YUY2 は 2 画素で Y0, U, Y1, V の 4 バイト。U が青み、V が赤みを表します。
    pairs = yuy2.reshape(-1, 360, 320, 4).permute(0, 3, 1, 2)
    return torch.nn.functional.avg_pool2d(pairs, (8, 4)) / 255
```

### 3.2　layers 区画

```python
        # 畳み込み 3 層で画像を 6×10 まで縮め、全結合 2 層で前進と旋回の 2 値にします。
        # どこが球で、どの大きさならどう動くかは書きません。約 14 万個の重みをすべて学習で決めます。
        self.cnn = torch.nn.Sequential(
            torch.nn.Conv2d(4, 16, 5, stride=2, padding=2), torch.nn.ReLU(),
            torch.nn.Conv2d(16, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Conv2d(32, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Flatten(),
            torch.nn.Linear(32 * 6 * 10, 64), torch.nn.ReLU(),
            torch.nn.Linear(64, 2), torch.nn.Tanh())
```

| 層 | 出力の形 | 重みの数 |
|---|---|---:|
| Conv2d(4, 16, 5) | 16 × 23 × 40 | 1616 |
| Conv2d(16, 32, 3) | 32 × 12 × 20 | 4640 |
| Conv2d(32, 32, 3) | 32 × 6 × 10 | 9248 |
| Linear(1920, 64) | 64 | 122944 |
| Linear(64, 2) と Tanh | 2（−1〜1） | 130 |

合計 138578 個です。学習後のログの `parameters` と一致します。

### 3.3　compute 区画

```python
        # 画像を縮めて CNN に通すだけです。出力は -1〜1 なので、速度の上限を掛けます。
        out = self.cnn(shrink(camera_yuy2_data))
        cmd_vel_x = SPEED[0] * out[:, 0]
        cmd_vel_z = SPEED[1] * out[:, 1]
```

末尾の自動生成行 `return torch.stack([cmd_vel_x, cmd_vel_z], dim=1)` は残します。球が写っていないときに止まる処理も書いていません。それも学習で覚えさせます。

## 4　train.py に課題、報酬、学習方法を書く

`workspace/s1/training/redmotion/train.py` を開きます。

### 4.1　definitions 区画

区画の中身をすべて次のコードに置き換えます。

```python
from model import SPEED, shrink

DT = 0.1      # 学習中に指令を出す間隔 s
STEPS = 40    # 1 試行の長さ。40 回で 4 秒
GOAL = 0.75   # 報酬が目指す距離 m（車体の中心から球の中心まで）。変えると、止まる距離が変わります
torch.set_num_threads(4)  # 小さな CNN は、スレッドを増やしすぎるとかえって遅くなります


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
    """いまのカメラ画像を、モデルの CNN に入れる大きさに縮めて返します。"""
    return shrink(torch.from_numpy(envs.observe()))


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
        image, privileged = look(envs), state()
        with torch.no_grad():
            mean = net.cnn(image)
            action = mean + noise.exp() * torch.randn_like(mean)  # 試しに少しずらした指令を出します
            log_prob = torch.distributions.Normal(mean, noise.exp()).log_prob(action).sum(1)
            value = critic(privileged)[:, 0]
        command = action.clamp(-1, 1)
        envs.act(command.numpy() * SPEED)
        envs.step(DT)
        score = reward(before, errors(envs, GOAL), command.numpy(), seen)
        rows.append((image, privileged, action, log_prob, value, torch.from_numpy(score).float()))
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


def improve(run, net, envs, rng, iterations=300):
    """強化学習（PPO）。物理 SIM の中で走らせ、reward() の合計が増える向きに CNN の重みを直します。"""
    # 採点役（critic）は学習中しか使わないので、画像ではなく本当の位置を入力にします。
    critic = torch.nn.Sequential(torch.nn.Linear(3, 64), torch.nn.Tanh(), torch.nn.Linear(64, 1))
    noise = torch.nn.Parameter(torch.full((2,), -1.6))  # 指令に加えるばらつきの対数。exp(-1.6) は約 0.2
    opt = torch.optim.Adam([dict(params=net.parameters(), lr=3e-4), dict(params=[noise], lr=1e-3),
                            dict(params=critic.parameters(), lr=3e-3)])
    # 学習率を少しずつ 0 まで下げます。終盤は小さな修正だけになり、止まる位置が落ち着きます。
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, iterations)
    for iteration in range(iterations):
        rows, future = rollout(net, critic, noise, envs, rng)
        gain = advantages(rows, future)
        image, privileged, action, old_log_prob, value, score = (torch.stack(column).flatten(0, 1) for column in zip(*rows))
        target = gain.flatten() + value
        gain = (gain.flatten() - gain.mean()) / (gain.std() + 1e-6)
        for _ in range(4):
            for i in torch.randperm(len(image)).split(128):
                policy = torch.distributions.Normal(net.cnn(image[i]), noise.exp())
                ratio = (policy.log_prob(action[i]).sum(1) - old_log_prob[i]).exp()
                # 良かった指令の確率を上げます。ただし 1 回の更新で元の方策から 2 割以上は離しません。
                actor_loss = -torch.min(ratio * gain[i], ratio.clamp(0.8, 1.2) * gain[i]).mean()
                critic_loss = torch.nn.functional.mse_loss(critic(privileged[i])[:, 0], target[i])
                # 最初の 5 回は採点役だけを学習させ、見込みが当たるようになってから CNN を動かします。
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
            command = net.cnn(look(envs)).numpy()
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
| look | `envs.observe()` のカメラ画像を縮める |
| errors | 球までの距離と目標の差、球の向き。報酬と評価で使う。モデルには渡さない |
| reward | 採点。1 ステップごとに呼ぶ |
| rollout、advantages、improve | PPO。走らせて記録し、良かった指令が出やすくなるよう重みを直す |
| trial | 学習後の評価。ばらつきを加えずに走らせる |

`envs.observe()` は車体 1 台につき 460800 個の値を返します。記録するのは `look()` で縮めた 14400 個のほうです。

球を 0.45 m より近くに置かないのは、それより近いとカメラの視野の下に外れるからです。写っていない球に近づいたり離れたりしても、画像からは何も分かりません。球が写らない場面は、車体の後ろに置く場面としてまとめて扱い、動くと減点する報酬にしています。

**報酬の読み方**　車体が全速でまっすぐ目標の距離に近づくと 1 ステップ 1 点、遠ざかるとマイナスです。向きも同じ尺度で足します。例えば 1 ステップで距離の差が 0.30 m から 0.28 m に縮み、向きが変わらず、前進の指令が 0.7 なら、0.02 ÷ (0.30 × 0.1) − 0.10 × 0.7² ≈ 0.62 点です。

**PPO の読み方**　`rollout` では CNN の出力に標準偏差 約 0.2 のばらつきを加えた指令を出します。`advantages` は、その指令が採点役（critic）の見込みより良い結果につながったかを求めます。`improve` は、良かった指令の確率が上がる向きに CNN の重みを動かします。採点役は学習中しか使わないので、球の本当の位置を入力にしています。APP には入りません。学習率は 300 回の反復のあいだに少しずつ 0 まで下げます。

### 4.2　train 区画

```python
    torch.manual_seed(run.seed)  # 同じ seed なら同じ結果になります
    rng = np.random.default_rng(run.seed)
    net = Model()
    # カメラ画像は MuJoCo で描画します。world='ball' は s1 sim --world ball と同じ、赤い球が 1 個ある世界です。
    envs = run.envs('mujoco', world='ball')
    improve(run, net, envs, rng)  # お手本は使いません。報酬だけで、重みを乱数の状態から直していきます
    return net
```

### 4.3　evaluate 区画

`return None` を次に置き換えます。

```python
    # 学習に使っていない乱数で場面を作り、止まった位置を調べます。結果は manifest.json の evaluation に残ります。
    rng = np.random.default_rng(run.seed + 1)
    envs = run.envs('mujoco', world='ball')
    gaps, bearings, moved = (np.concatenate(column) for column in zip(*(trial(model, envs, rng) for _ in range(4))))
    return dict(distance_error_m=float(gaps.mean()), bearing_error_rad=float(bearings.mean()),
                command_without_ball=float(moved.mean()) if len(moved) else 0.0)
```

## 5　学習して APP に組み込む

```bash
s1 train redmotion --engine mujoco
ls workspace/s1/results/training/redmotion
```

学習中は反復ごとに `mean_reward` が出ます。球が写っている試行の、1 試行あたりの報酬の平均です。

```text
{"stage": "ppo", "iteration": 1, "mean_reward": 0.2}
{"stage": "ppo", "iteration": 50, "mean_reward": 0.0}
{"stage": "ppo", "iteration": 75, "mean_reward": 7.4}
{"stage": "ppo", "iteration": 100, "mean_reward": 8.7}
{"stage": "ppo", "iteration": 200, "mean_reward": 10.0}
{"stage": "ppo", "iteration": 300, "mean_reward": 9.8}
```

最初の 50 回ほどは点数が 0 付近のままです。乱数の重みの CNN は、画像のどこを見ればよいかをまだ知りません。そのあと球に近づく動きを見つけると、点数が一気に上がります。`mean_reward` は場面を毎回作り直し、ばらつきを加えた指令で走らせた点数なので上下します。学習の良し悪しは、最後に出る `evaluation` で判断します。

| evaluation の項目 | 意味 | 測定例 |
|---|---|---:|
| distance_error_m | 4 秒走らせたあとの、球との距離と `GOAL` の差の平均 | 0.0156 m |
| bearing_error_rad | 同じく、球の向きのずれの平均 | 0.0063 rad |
| command_without_ball | 球が写っていない試行で出した指令の大きさの平均。上限を 1 とした前進と旋回の和 | 0.015 |

測定例は 16 コアの CPU、GPU なし、`seed` 43 の値で、学習にかかった時間は約 9 分でした。ログの最後で `parameters` が 138578、PyTorch と生成 C の出力が一致したことを確認します。

```bash
s1 project new redchase --from redmotion
s1 project build redchase --sim
```

ONNX から変換した C のモデルは `workspace/s1/app/redchase/model.c` にあります。生成された app.hpp の `policy::step(*this);` が画像の取得、モデルの実行、指令の配信を行います。C++ の追記や別の認識ノードの起動は不要です。

## 6　静止球、移動球、視野外で試す

```bash
s1 sim redchase --engine "$ENGINE" --world ball --ball-at 0.9,0.15 --seconds 8 --live
s1 sim redchase --engine "$ENGINE" --world ball --ball-at 1.0,0 --ball circle --seconds 12 --live
s1 sim redchase --engine "$ENGINE" --world ball --ball-at=-1.0,0 --seconds 8 --no-live
```

表示された Lichtblick の URL を開き、カメラ `/sim/camera/image_color`、指令 `/sim/cmd_vel`、車体位置 `/sim/odom` を確認します。ゆっくり観察するには `--seconds 60` に変更します。

```bash
source /opt/ros/jazzy/setup.bash
python3 sdk/training/ball-follow/measure.py "$S/redchase"/sim-*
```

| 条件 | 確認点 | 測定例（MuJoCo） |
|---|---|---|
| 静止球 | 最終距離 final_distance_m が 0.75 m に近づく | 0.7551 m。開始 3 秒後からの平均絶対誤差 0.0053 m、指令 19.1 Hz |
| 円運動 | 最初の 3 秒を除く平均絶対誤差 mean_absolute_error_m | 0.0727 m、95 パーセンタイル 0.1167 m。静止球より誤差が増えた |
| 真後ろ | 球が写らないので、final_distance_m が開始時の 1.0 m から変わらない | 1.0109 m |

真後ろの条件でも `nonzero_commands` は 0 になりません。CNN の出力は厳密な 0 にはならず、上限の 1〜2% の小さな指令が出続けます。測定例では 8 秒間で球との距離が 1.1 cm 変わりました。

各条件 1 回ずつの測定です。Isaac では測定していません。

## 7　報酬を変えて、止まる距離が変わることを確かめる

報酬に従って学習しているかは、報酬だけを変えると確かめられます。別名のプロジェクトを同じ手順で作り、train.py の definitions の 1 行だけを変えます。

```python
GOAL = 0.60   # 報酬が目指す距離 m
```

| 学習名 → APP 名 | GOAL | evaluation の distance_error_m | 静止球（前方 0.9 m、左 0.15 m）の final_distance_m |
|---|---:|---:|---:|
| redmotion → redchase | 0.75 | 0.0156 m | 0.7551 m |
| redgoal → redclose | 0.60 | 0.0996 m | 0.5984 m |

静止球に対して止まる距離は、報酬の `GOAL` に合わせて 0.75 m から 0.60 m に変わりました。

一方、redgoal の `distance_error_m` は大きくなりました。学習後のモデルを別の乱数の場面で調べると、開始時の距離が 1.0 m 未満の 50 場面では、最終距離は 0.577〜0.612 m でした。1.0 m 以上の 29 場面では 0.62〜1.31 m で、4 秒以内に近づききれていません。redgoal では `mean_reward` が上がり始めるのが 100 回目あたりと遅く、遠い球に近づく動きの学習が 300 回では足りなかったと考えられます。`improve()` の `iterations` を増やして改善するかは確認していません。お手本を使わない強化学習では、報酬の値を 1 個変えただけでも学習の進み方が変わります。

変えたのは報酬の値 1 個だけです。`reward()` の `0.10` を変える、向きの得点に重みを掛けるなど、ほかの変更も同じ方法で比べられます。

**2 つのモデルに分けた場合との違い**　[第11章](11-ball-training.md) は、同じ課題を VISION（教師あり学習）と PLAN（強化学習）に分けています。測定例では次の違いがありました。どちらも 1 回ずつの測定です。

| | 第11章（2 モデルを結合） | この章（1 モデル） |
|---|---|---|
| 学習時間 | VISION 約 1 分 40 秒 ＋ PLAN 約 3 分半 | 約 9 分 |
| 強化学習で直す重み | 1250 個（PLAN の MLP） | 138578 個（CNN 全体） |
| 静止球の final_distance_m（目標 0.75 m） | 0.7306 m | 0.7551 m |
| 円運動の平均絶対誤差 | 0.0972 m | 0.0727 m |
| 球の位置の正解 | VISION の学習に使う | 使わない |
| 途中の値 | `local/ball` で検出結果を見られる | 画像から速度まで、途中の値はない |

1 個のモデルは、報酬だけで画像の見方まで覚える必要があるので、最初の 50 回ほどは点数が上がりません。2 つに分けると、PLAN は 3 個の数値から学習を始められます。一方、分けた場合は VISION の誤差がそのまま PLAN の入力に入ります。

## 8　問題が起きたとき

- `カメラ画像を作れるのは MuJoCo の球の世界だけです` と出たら、train 区画と evaluate 区画の `run.envs('mujoco', world='ball')` を確認します。
- 学習が極端に遅いときは、definitions の `torch.set_num_threads(4)` が残っているかを確認します。スレッド数が多いと、SIM のプロセスと CPU を取り合います。
- 入力の形が合わないときは io.yaml を確認して `s1 project generate redmotion` を再実行します。残った USER CODE 内の変数名も確認します。
- 学習をやり直すときは新しい学習名と APP 名で作り、同じ条件で記録を比較します。

認識と行動を 2 つのモデルに分けて学習し、結合して動かす手順は [第11章](11-ball-training.md) にあります。複数の球や箱を置いて試す手順は [第13章　世界を作り、搭載カメラで撮影して、背景を増やして学習し直す](13-worlds.md) にあります。

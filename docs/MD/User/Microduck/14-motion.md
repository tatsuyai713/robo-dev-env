# 14　同じテンプレートから起立、歩行、起立から歩行までの 3 モデルを自作する

自作の関節 PPO を純正 robotd で検証する手順は [第 15 章](15-stock-compatibility.md) にあります。

この章では Microduck の 15 関節を制御する PPO のプロジェクトを 3 種類作ります。まず起立と歩行を別々に試すと、連続動作で転んだときに、姿勢を保てないのか、最初の一歩で崩れるのかを切り分けられます。手順 2 と 3 はどちらから始めてもかまいません。手順 4 には手順 2 と 3 の両方で自分が学習した結果が必要です。

3 つとも同じ `locomotion` テンプレートから始めます。プロジェクト名は自由に決められます。名前には動作を切り替える機能はありません。学習する動作は、自分で書く初期姿勢、関節指令、報酬、学習の進め方で決まります。同梱の学習済みモデルはデモで動きを確認したい場合に使います。この章の起立と歩行は既存の歩行モデルを使わずに学習し、最後に自分で学習した 2 つの結果から連続動作を作ります。

| 自作する課題 | 開始姿勢 | 報酬で高く評価する動作 |
|---|---|---|
| 起立 | 座位 | 胴体を持ち上げ、立ったまま姿勢を保つ |
| 歩行 | 立位 | 左右の脚を交互に出して前進する |
| 起立から歩行 | 座位 | 起立後、姿勢をリセットせずに歩き出す |

再生時の `--stage` は学習のどの時点を再生するかを選びます。この章では 3 種類とも最終段階の名前を `walk` のまま使います。起立だけを学習したプロジェクトで `--stage walk` を指定しても、課題は起立のままです。

## 1　環境と保存先を決める

[開発環境を準備](00-beginner.md)してから、リポジトリ直下の Bash で実行してください。以下は同じ端末を使います。

```bash
cd /robo-dev-env
export PATH="$PWD/sdk:$PATH"
T=workspace/microduck/training
R=workspace/microduck/results
ENGINE=mujoco
```

- **MuJoCo** を使う場合は、初回に `duck stock setup` で Python 環境を用意します。この章では純正の歩行モデルをコピーしません。
- **Isaac Lab** を使う場合は、[Isaac のセットアップ](03-isaac.md) で機体の USD を用意します。NVIDIA の利用条件に同意した場合のみ、次の 2 行を実行します。初回は ONNX Runtime の取得にネットワーク接続が必要です。Isaac の学習と再生は 1 件ずつ実行します。

```bash
ENGINE=isaac
export ACCEPT_EULA=Y
```

以下の名前にはエンジン名を付けます。両エンジンで比較するときは、片方の実行を終えた後に `ENGINE` を変えて手順 2〜4 を繰り返します。同じエンジンでやり直す場合は、既存の結果を残せるよう別の名前を使います。

### テンプレートの読み方

各手順では `duck project new` でファイルを作ったら、いったん端末を離れ、エディターで `$T/$NAME` のファイルを編集します。SDK 側の原本を変更する必要はありません。

| 編集するファイル | 最初に決めること | 確認する点 |
|---|---|---|
| `model.py` | 開始時の胴体の高さ、初期関節角、観測から目標角への変換 | 初期姿勢と、角度を表すときの基準姿勢を区別します。座って開始しても、ONNX の入出力は機体側と同じ基準を使います。 |
| `reward.py` | 成功に近づくほど増える報酬と、望ましくない動きへの減点 | 胴体の位置や足首の高さなど SIM で得られる値は報酬の計算に使い、機体側にない値を推論の入力に加えません。 |
| `train.py` | どの時点でどの指令を与え、何秒間の試行で PPO を更新するか | 自分で書いた報酬関数を実際に呼び出している箇所を確認します。 |
| `training.json`、`world.json` | 反復数や並列台数の既定値、床や障害物の配置 | 最初は同じ平地と乱数シードで比較します。 |

編集後に、元のテンプレートとの差を確認できます。以下は各プロジェクトの作成後、学習を始める前に実行します。差があると `diff` が終了コード 1 を返すため、ここでは 1 を通常の差分として扱います。

```bash
D=sdk/policy/duck_app/examples
for f in model.py reward.py train.py; do
  src="$D/locomotion/$f"
  if [ ! -f "$src" ]; then src="$D/joints/$f"; fi
  diff -u "$src" "$T/$NAME/$f" || [ "$?" -eq 1 ]
done
```

## 2　座位から立ち上がるだけのモデル

```bash
NAME="stand_${ENGINE}"
duck project new "$NAME" --training --example locomotion --algorithm ppo
ls "$T/$NAME"
```

### 変更するコード

起立では、初期姿勢を両膝を曲げた座位にし、速度指令を 0 にします。最初に見る値は胴体の高さです。立位の高さに届くまで報酬を段階的に増やし、届いた後は傾きや関節の急な変化を減点します。最初から「立っていなければ報酬ゼロ」にすると、立ち上がる途中までしか進めない試行を区別できません。開始直後の座位と、いったん立った後の転倒も区別してください。

#### model.py の末尾に追加する

`START_ANGLES` は機体の HOME として残します。`INITIAL_ANGLES` は物理エンジンの開始姿勢です。関節の順序は [12 章](12-joint-transfer.md) の表で確認できます。方策内部の 56 番目の特徴量は経過 tick です。書き出した ONNX は再帰状態からこの値を作ります。

ここでは起立の基準動作を自分で設計します。膝を伸ばす間に腰を前へ出し、足首で前傾を補正します。下記の数値は平地で試した初期設定です。PPO が学ぶのは 15 関節の補正と姿勢ゲインです。座位からの起き方を全くの白紙から発見する実験とは区別してください。

```python
# 角度指令の基準は HOME のまま、物理シーンの開始姿勢だけを座位にする。
INITIAL_ANGLES = np.array([0., 0., -.4079, 1.35, 0., .3491, .3491, 0., 0., 0.,
                           0., 0., .4079, -1.35, 0.])
START_HEIGHT = .06


class StandActor(Actor):
    delay = 0

    def __init__(self, engine):
        super().__init__()
        self.register_buffer('period', torch.tensor(22.))
        self.register_buffer('seat', torch.tensor(INITIAL_ANGLES-START_ANGLES, dtype=torch.float32))
        # 左脚は股関節を曲げてから膝を伸ばす。右脚はサーボの取り付けが逆。
        hip, knee, ankle, kp, kd, ramp = {
            'mujoco': (-.645, .20, 0., 3., .22, 5.),
            'isaac': (-.90, .20, .20, 1., .20, 3.),
        }[engine]
        self.register_buffer('bend', torch.tensor([0., 0., hip, knee, ankle] +
                                                  [0.]*5 + [0., 0., -hip, -knee, -ankle]))
        self.ramp = ramp
        self.gains.data.copy_(torch.tensor([kp, kd]))

    def forward(self, x):
        # 30 tick = 0.6 秒。中間姿勢を経由し、後半だけ足首でバランスを取る。
        a = (x[:, 56:57]/30).clamp(0, 1)
        base = (1-a)*self.seat + 4*a*(1-a)*self.bend
        pitch = self.gains[0]*x[:, 3:4] + self.gains[1]*x[:, 1:2]
        balance = pitch.clamp(-.5, .5)*self.ankles*((a-.5)*self.ramp).clamp(0, 1)
        # 基準姿勢に足す 15 関節の微調整量は PPO で学習する。
        return base + balance + .05*self.net(x*self.scale).tanh()


class StandPolicy(Policy):
    def limit(self, raw):
        # 座位では膝が HOME から 1.35 rad 離れるため、立位用の一律制限を使わない。
        return raw.clamp(-1.5, 1.5)
```

#### reward.py の末尾に追加する

高さ 0.06 m を座位、0.11 m を立位の目安にします。報酬の高さを増やす前に、胴体が倒れたまま高く評価されていないかを確認してください。

```python
def stand_score(body, targets):
    # 手足を振って瞬間的に高さを稼ぐより、立ち続けると多くの点が得られるようにする。
    height = np.clip((body[:, :, 2]-.06)/.05, 0, 1)
    tilt = 2*(body[:, :, 4]**2 + body[:, :, 5]**2)
    changes = np.diff(targets, axis=1, prepend=targets[:, :1])
    return height*np.exp(-8*tilt) - .2*np.square(changes).sum(2)
```

#### train.py の後半を書き換える

先頭の import、`advantages`、`update` を残し、最初の `def train(` からファイル末尾までを以下で置き換えます。最初の段階は起き上がりの 40 tick、最後は立位を保てるか確認する 120 tick です。

```python
def train(sim, count, iterations, seed, record):
    torch.manual_seed(seed)
    policy = model.StandPolicy()
    policy.actor = model.StandActor(sim.engine)
    policy.command = np.zeros(3)
    policy.log_std.data.fill_(-5.)
    optimizer = torch.optim.Adam([dict(params=policy.actor.parameters(), lr=1e-5),
                                  dict(params=policy.critic.parameters(), lr=.003)])
    for stage, ticks in enumerate((40, 55, 70, 90, 120)):
        for i in range(iterations):
            body, feet = sim.run(policy.reset(count, explore=True), ticks, policy=policy)
            scores = reward.stand_score(body, sim.commands)
            stats = update(policy, optimizer, scores)
            record(stage, i, scores.mean(), body[0], policy, i+1 == iterations, **stats)
    return policy
```

### 学習と再生

```bash
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 16 --iterations 5 --seed 50
duck sim "$NAME" --stage zero --seconds 8 --speed 0
duck sim "$NAME" --stage walk --seconds 15 --speed 0
```

`zero` は学習前、`walk` は学習後の方策です。速度を 0 にして、胴体が低い位置から持ち上がる様子と、その後の高さを比較します。再生の最後に表示された `trajectory.svg` の上段が胴体の高さです。一瞬持ち上がった後に元の高さへ落ちていないか、最後まで見てください。起立だけが目的なので、`walking` が false でも、それだけで失敗とは判定しません。

## 3　立位から歩くだけのモデル

```bash
NAME="walk_${ENGINE}"
duck project new "$NAME" --training --example locomotion --algorithm ppo
ls "$T/$NAME"
```

### 変更するコード

この課題ではテンプレートの立位開始を維持します。`reward.py` の `stride_score` で足の交代と前進、`score` で姿勢と指令への追従を評価します。前進距離だけを評価すると足を滑らせる動作でも点が増え、足の高低差だけを評価すると足踏みでも点が増えます。左右の交代と前進が同じ時間帯に起きるときに加点する部分を確認しましょう。

#### 歩行の報酬と方策を自分で書く

手順 2 のファイルを引き継がず、ここで作った新しいテンプレートを使います。立位の開始条件を `model.py` で確認します。

```python
START_HEIGHT = .125
START_ANGLES = np.asarray(control.HOME)
```

#### 位相から左右の脚の動きを作る

`model.py` の `class RhythmActor(Actor)` 内で、次のように `forward` を実装します。生成直後には同じ実装が入っているので、書き直すときは既存メソッドを置き換えます。

```python
    def forward(self, obs, latent=None):
        # 54、55 番目は立ち上がりを滑らかにした sin、cos。半周期後は左右が入れ替わる。
        s, c = obs[:, 54], obs[:, 55]
        speed = obs[:, 51:52]*10
        if latent is None:
            latent = self.drive(obs[:, 51:54]*10)
        # まず脚全体を連動させて探索し、各軸の振幅と前傾を独立に調整できるようにする。
        shared = latent[:, :1]
        u = torch.cat((shared, shared + .12*latent[:, 1:]), dim=1)
        knee, stride, roll, hip, lean = (self.ranges*u.clamp(-1.1, 1.1)*speed).unbind(1)
        swing = torch.stack((s*0, roll*s, (.5*knee+hip)*s + stride*c, knee*s,
                             (.5*knee-hip)*s - stride*c), 1)
        both = torch.cat((swing, torch.zeros_like(swing), swing), 1)
        return super().forward(obs) + both + lean[:, None]*self.ankles
```

`swing` は片脚の 5 関節分です。左右のサーボは取り付け方向が逆なので、同じ符号の補正で左右が交互に動きます。中央の 5 軸には脚の周期運動を加えません。`super().forward(obs)` は姿勢や実測関節角に応じて 15 軸を補正します。

#### 滑るだけの動きと歩行を報酬で区別する

次に、`reward.py` の `stride_score` を次の内容で書き直します。元のテンプレートと等価な式を、足の交代がない時の得点と、交代を伴う前進の得点に分けて確認できます。

```python
def stride_score(body, feet, period):
    # 0.4 秒程度の一歩で考える。左右の足の高さの差は半周期で符号が逆になる。
    gap = feet[:, :, 0, 2] - feet[:, :, 1, 2]
    upright = (body[:, :, 2] > .097) & (2*(body[:, :, 4]**2 + body[:, :, 5]**2) < .08)
    alive = np.cumprod(upright, axis=1)
    half = period // 2
    delta = body[:, period:, 0] - body[:, :-period, 0]
    steps = np.clip(-gap[:, half:-half]*gap[:, period:]/.000025, 0, 1)
    forward = np.clip(delta/.025, -1, 1)
    # 立位、交代、前進に加え、交代しながら進むと係数を .4 から最大 1.4 に上げる。
    return (alive[:, period:]*(.1 + .3*steps + (.4+steps)*forward)).mean(1)
```

`model.py` の `RhythmActor.forward` が、膝の振幅、前後の振り幅、股関節の横方向の振り、股関節の曲げ、前傾補正を 15 個の目標角に変換します。方策内部の 54、55 番目の特徴量は位相です。股関節の前後の振りを大きくする実験では、`train.py` の `train_rhythm` 内の `ranges` の第 2 成分だけを変更して比較します。まずは元の値で測定してください。

#### 歩幅を変える実験

`train_rhythm` では、PPO が 1 試行の最初に 5 つの値をサンプルし、同じ値を使って複数歩を実行します。試行全体の `stride_score` でこの選択を評価します。毎周期の姿勢補正の学習とは更新の単位が異なります。

基準の学習と再生を終えたら、別名で同じプロジェクトを新規作成し、MuJoCo の場合は `if sim.engine == 'mujoco':` 内の次の 1 行を変更します。第 2 成分を 0.06 から 0.08 に広げる例です。

```python
            policy.actor.ranges.copy_(torch.tensor([.48, .08, .20, -.15, -.04]))
```

同じ seed と反復数で再学習し、`forward_m`、`lateral_m`、`sustained_ankle_alternations` を比べます。歩幅を広げても足が滑ったり転んだりすると、交代を伴う前進は増えません。手順 4 では基準のプロジェクトを使います。

### 学習と再生

```bash
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 16 --iterations 5 --seed 50
duck sim "$NAME" --stage zero --seconds 8 --speed .10
duck sim "$NAME" --stage walk --seconds 15 --speed .10
```

開始時から立っています。グラフの中段で前進量が増えている区間を選び、下段で左右の足首の高さが交互に入れ替わっているか確認します。目標は 0.10 m/s です。歩行の可否と、目標速度にどの程度近いかを分けて評価します。[第 13 章](13-locomotion.md) で歩行の報酬と関節の連動範囲を説明しています。

## 4　座位から立ち上がり、そのまま歩くモデル

同じ物理エンジンで学習した 2 つのチェックポイントを使います。手順 2 で起立に成功し、手順 3 で歩けたことをそれぞれ確認してください。どちらの最終段階もファイル名が `walk.npz` なので、コピー先では起立用を `rise.npz`、歩行用を `gait.npz` に分けます。手順 2、3 でプロジェクト名を変えた場合はコピー元も変更してください。

```bash
NAME="rise_walk_${ENGINE}"
duck project new "$NAME" --training --example locomotion --algorithm ppo
cp "$R/training/stand_${ENGINE}/walk.npz" "$T/$NAME/rise.npz"
cp "$R/training/walk_${ENGINE}/walk.npz" "$T/$NAME/gait.npz"
ls "$T/$NAME"
```

### 変更するコード

コピーした 2 ファイルを学習時の初期値に使い、起立から歩行への移行を学びます。座位から始め、起立中は高さと姿勢を評価します。歩行へ移るときは脚を振る振幅を徐々に増やし、歩行中は姿勢の維持と交代中の前進を評価します。開始直後から前進を強く要求すると、立ち上がるより前に体を投げ出す動作が選ばれることがあります。切り替えの前後で実測角、直前の出力、胴体の速度を保ったまま 1 回の試行を続けます。起立にかかる時間を含めて歩行を評価できるよう、試行の長さも見直します。

#### model.py と reward.py に起立の処理を追加する

手順 2 の `model.py` と `reward.py` の追記部分をそれぞれ新しいファイルの末尾に追加します。続いて `model.py` の末尾に次のクラスを追加します。学習済みの両方の層は固定し、切り替え中の関節指令だけを調整します。遅延時間は ONNX 内のメタデータにも記録します。

```python
class SequenceActor(nn.Module):
    def __init__(self, engine, folder):
        super().__init__()
        # 自分で学習した状態辞書から方策の層だけを移す。シミュレーション時は ONNX 1 個で動く。
        self.stand = StandActor(engine)
        self.walk = RhythmActor()
        for layer, name in [(self.stand, 'rise.npz'), (self.walk, 'gait.npz')]:
            with np.load(folder/name, allow_pickle=False) as data:
                layer.load_state_dict({k[6:]: torch.from_numpy(data[k]) for k in data if k.startswith('actor.')})
            layer.requires_grad_(False)
        self.delay = 80
        self.period = self.walk.period
        self.bridge = nn.Linear(65, 15)
        nn.init.zeros_(self.bridge.weight)
        nn.init.zeros_(self.bridge.bias)

    def forward(self, x):
        # 立位で一度姿勢を安定させてから 10 tick かけて指令をつなぐ。状態はリセットしない。
        t = x[:, 56:57]
        mix = ((t-self.delay)/10).clamp(0, 1)
        # 歩行単体では経過時間の欄が 0 だったので、同じ観測にそろえる。
        obs = torch.cat((x[:, :56], torch.zeros_like(t), x[:, 57:]), 1)
        gait = self.walk(obs).clamp(-.55, .55)
        correction = .04*self.bridge(obs).tanh()*4*mix*(1-mix)
        return (1-mix)*self.stand(x) + mix*gait + correction


class SequencePolicy(StandPolicy):
    def limit(self, raw):
        out = super().limit(raw)
        return torch.cat((out[:, :9], out[:, 9:10].clamp(control.MOUTH_CLOSED, control.MOUTH_OPEN),
                          out[:, 10:]), 1)
```

#### train.py の後半を書き換える

手順 2 と同様に最初の `def train(` から末尾までを以下で置き換えます。起立後の時刻から歩行報酬を計算することで、座位を最初のフレームで転倒と判定することを避けます。最後の判定には SIM のセンサーと実機用推論コードを使います。保存するのは `rise` と `walk` の 2 段階と未学習の `zero` です。

```python
def train(sim, count, iterations, seed, record):
    from copy import deepcopy
    from joint_runtime import evaluate
    from joint_train import metrics

    torch.manual_seed(seed)
    policy = model.SequencePolicy()
    policy.actor = model.SequenceActor(sim.engine, Path(__file__).parent)
    policy.log_std.data.fill_(-5.)
    optimizer = torch.optim.Adam([dict(params=policy.actor.bridge.parameters(), lr=.0001),
                                  dict(params=policy.critic.parameters(), lr=.003)])
    for i in range(iterations):
        body, feet = sim.run(policy.reset(count, explore=True), 190, policy=policy)
        scores = reward.score(body[:, 60:], feet[:, 60:], policy.intent, sim.commands[:, 60:])
        start = reward.stand_score(body[:, :60], sim.commands[:, :60])
        stats = update(policy, optimizer, np.concatenate((start, scores), 1))
        record(0, i, scores.mean(), body[0], policy, i+1 == iterations, **stats)

    # 起立の反動が落ち着く時刻を、実際に使う推論コードで検証する。
    policy.reset(1)
    best_score = None
    # 切り替え時刻だけで安定しない場合は、前傾の補正幅を変えて順番に再評価する。
    for factor in (1., .9, 1.1, .8, 1.2, .7, 1.3):
        candidates = []
        for i in range(min(count, 16)):
            agent = deepcopy(policy)
            agent.actor.delay = 60 + i*4
            agent.actor.walk.ranges[4] *= factor
            candidates.append(agent)
        body, feet = evaluate(sim, candidates, policy.command, 750)
        for agent, b, f in zip(candidates, body, feet):
            row = metrics(b, f)
            quality = (row['walking'], row['standing'], row['alternating_forward_m']-abs(row['lateral_m']))
            if best_score is None or quality > best_score:
                best_score = quality
                winner, trace, result, gain = agent, b, row, factor
        if best_score[0]:
            break
    record(4, 0, best_score[2], trace, winner, True,
           delay=winner.actor.delay, lean_factor=gain, validation=result)
    return winner
```

### 学習と再生

```bash
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 16 --iterations 5 --seed 50
duck sim "$NAME" --stage zero --seconds 8 --speed .10
duck sim "$NAME" --stage walk --seconds 15 --speed .10
```

この例では ONNX の再帰状態から歩行位相と経過時間を作り、方策内部の 54・55 番目と 56 番目に入れます。外部の観測は純正の `mouth-v1` です。delay_ticks は歩行への移行開始時刻で、1 tick は 20 ms です。切り替え時刻だけでは転ぶ場合、歩行時の前傾補正を調整して再試験するので、学習終了までに時間がかかる場合があります。

最終段階の 1 個の `joint_policy.onnx` を座位から連続して実行します。起立と歩行の間で SIM を再起動したり、別のモデルを読み込んだりする操作は不要です。同じ試行のグラフで次の順に確認します。

1. 始めは胴体が低く、起立に伴って高さが増える。
2. 最初の一歩を出した後も胴体の高さを保つ。
3. 足首の高さが交互に入れ替わる区間で前進し、終了直前まで歩く。

途中で止まる場合は、手順 2 の起立後と手順 3 の歩行開始時の `samples.jsonl` を見比べます。実測関節角 `joints`、角速度 `velocities`、胴体の重力方向 `imu.gravity` が大きく異なると、立位から歩けた方策でも起立直後の姿勢からは転ぶことがあります。

## 5　今回の試行を調べる

各手順の最後に実行したプロジェクト名が `NAME` に入っています。以下はその最新の再生結果を確認します。学習終了時の自動評価は `$R/training/$NAME` に、再生結果は `$R/sessions/$NAME/joints-日時` に別々に保存されます。

```bash
M="$R/training/$NAME"
S=$(find "$R/sessions/$NAME" -mindepth 1 -maxdepth 1 -type d -name 'joints-*' | sort | tail -1)
echo "$S/trajectory.svg"
python3 - "$S/manifest.json" <<'PY'
import json, sys
from pathlib import Path
m = json.loads(Path(sys.argv[1]).read_text())
for k in ('engine', 'replay', 'seconds', 'runtime', 'policy_file', 'policy_sha256'):
    print(k, m.get(k))
for k, v in m['evaluation'].items():
    print(k, v)
PY
```

| 確認する値 | 読み方 |
|---|---|
| `standing` | 立位を維持できたか。起立を伴うときは胴体の高さの推移も確認します。 |
| `walking` | 立位、足の交代、前進の条件を満たしたか。歩行と連続動作で使います。 |
| `sustained_ankle_alternations` | 左右の足首の高低差が続き、上下関係が入れ替わった回数です。足裏の接地力は測っていません。 |
| `alternating_forward_m` | 足の交代中の前進量です。滑りだけで進んでいないかを判断する目安です。 |
| `mean_speed_m_s`、`speed_rmse_m_s` | 平均前進速度と指令速度からの二乗平均平方根誤差です。 |
| `lateral_m` | 終了時の横方向の位置です。前進量が大きくても、直進できたとは限りません。 |

## 6　SIM と実機の共通コードで関節指令を照合する

`duck sim` は各制御周期に SIM のセンサー標本を `sdk/robot/microduck/nodes/policy.py` の `Policy.step` に渡します。実機側と同じコードが観測を組み立て、ONNX Runtime で推論し、15 関節の目標角を計算します。SIM はその目標角を物理エンジンに送り、次の標本を取得します。学習のチェックポイント `*.npz` はこのループに使いません。

PC に NumPy と ONNX Runtime がある場合は、手順 5 の記録をもう一度推論し、SIM に送った指令を再現できるか確認できます。次のコマンドは方位保持を付けずに実行した試行用です。

```bash
POLICY=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["policy_file"])' "$S/manifest.json")
python3 sdk/robot/microduck/nodes/policy.py "$M/$POLICY" \
  --shadow --compare "$S/trajectory.csv" < "$S/samples.jsonl"
```

成功時には標本数 `frames` と最大誤差 `max_error_rad` が表示されます。毎秒 50 標本なので 15 秒間なら 750 標本です。記録時と同じモデルを使ってください。`--stage zero` は `zero.onnx`、`--stage walk` は `joint_policy.onnx` に対応します。必要な ONNX がない旧プロジェクトでは、新しい名前で学習し直してください。

**実機に書き込む操作はありません。** 共通コードで推論できても、関節の可動域、実測角との差、通信異常時の停止などの検証は別途必要です。[第 12 章](12-joint-transfer.md) で実機側の制限を確認してください。

## 7　実測結果とデモ

平地、CPU、seed 50、16 台、5 反復で学習したモデルを、各 1 台で 15 秒ずつ実行しました。起立だけの試験は速度指令 0、歩行を含む試験は 0.10 m/s、方位保持なしです。前進量は最初の 1 秒を除く世界 X 方向の変位です。横ずれは終了時の世界 Y 座標です。

| 学習課題 | エンジン | 終了時の高さ | 前進量 | 横ずれ | 足首の交代 |
|---|---|---:|---:|---:|---:|
| 座位から起立 | MuJoCo | 0.112 m | 0.001 m | −0.001 m | 0 回 |
| 座位から起立 | Isaac Lab | 0.117 m | −0.001 m | 0.000 m | 0 回 |
| 立位から歩行 | MuJoCo | 0.114 m | 0.296 m | +0.007 m | 59 回 |
| 立位から歩行 | Isaac Lab | 0.120 m | 0.934 m | −0.337 m | 69 回 |
| 起立して歩行 | MuJoCo | 0.113 m | 0.272 m | +0.024 m | 55 回 |
| 起立して歩行 | Isaac Lab | 0.126 m | 0.802 m | −0.324 m | 58 回 |

起立を含む試験の初期高さは 0.060 m です。連続動作で選ばれた移行開始は MuJoCo が 84 tick、Isaac が 104 tick でした。Isaac は前傾補正の倍率を 0.9 にして初めて 15 秒間の試験を通過しました。直進性と速度追従には改善の余地があります。物理エンジンや実行環境、乱数シードを変更したら再測定してください。

[測定したデモ用 ONNX](../../../../sdk/training/microduck/demos/README.md) は動作確認用です。この章の学習手順には不要です。

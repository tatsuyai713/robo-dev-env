# 15　自分で学習した関節 PPO を純正 robotd で動かす

[第 16 章　純正 SIM のライブ表示・MCAP と実機での試験・復帰](16-stock-operation.md)

この章では、純正の姿勢モデルと歩行モデルを初期値に使い、座位保持・起立・歩行を 1 ファイルで処理する方策を作ります。訓練は CPU、実行は SDK の MuJoCo と純正の `robotd --sim` です。実機への転送やサーボ書き込みは行いません。

| 課題 | 自分で学習する出力 | robotd SIM の確認箇所 |
|---|---|---|
| 歩行 | 歩行プロジェクトの `joint_policy.onnx` | `walk` |
| 起立 | 連続動作プロジェクトの第 1 段階 `rise.onnx` | `sitstand` の座位保持と起立 |
| 連続動作 | 連続動作プロジェクトの `joint_policy.onnx` | 同じファイルを `sitstand` と `walk` の両方に指定 |

純正側のソースと通常の設定ファイルは変えません。純正環境の準備は [第 8 章](08-stock.md)、転移元を使わずに 3 モデルを学ぶ手順は [第 14 章](14-motion.md) にあります。以下のプロジェクト名がすでにある場合は、新しい名前を使ってください。

## 1　歩行方策を 14 関節から 15 関節に拡張して学習する

```bash
cd /robo-dev-env
export PATH="$PWD/sdk:$PATH"
T=workspace/microduck/training
R=workspace/microduck/results/training
P=dev-env/vendor/microduck-policies
W=my_stock_walk
B=my_stock_motion
./dev-env/scripts/prepare-assets microduck
duck project new "$W" --training --example locomotion --algorithm ppo
cp "$P/velstand.onnx" "$T/$W/initial.onnx"
duck train "$W" --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim "$W" --seconds 15 --speed .10
duck stock check "$R/$W/joint_policy.onnx"
duck stock sim "$W" --onnx "$R/$W/joint_policy.onnx" --seconds 18 --vx .10
```

`model.py` の `TransferActor.initialize` は入力に口の実測角・速度・前回出力・目標値の 4 列、出力に口の 1 軸を追加します。`train.py` の `train_locomotion` が停止から旋回までの速度指令を与え、`reward.py` の速度追従と姿勢の点数で PPO 更新します。

## 2　起立と歩行を自分で組み合わせる

```bash
duck project new "$B" --training --example locomotion --algorithm ppo
cp "$P/alpha_sitstand.onnx" "$T/$B/posture.onnx"
cp "$R/$W/walk.npz" "$T/$B/gait.npz"
```

以下の編集対象は `$T/$B/` 内の 3 ファイルです。学習時だけ読み込む 2 ファイルの重みは最終的に ONNX に含まれます。

### model.py の末尾に追加

純正の `sitstand` は観測の 51 番に座位保持のとき 1、起立のとき 0 を渡します。`walk` は同じ位置に前進速度を渡します。この例の前進指令は 0.10 m/s 以下です。左右の膝が伸びるにつれて歩行方策の割合を増やします。膝が曲がっている間は姿勢モデルを優先します。

```python
# 座位から始める。上流モデルと同じ HOME に対し、左右の膝を折った姿勢を初期値にする。
START_HEIGHT = .06
# robotd SIM で座位を保持した試行の実測角を小数第 3 位に丸めた値。
INITIAL_ANGLES = np.array([-.031, .178, -.535, 1.326, .144, .451, .403, -.033, -.028, -.074,
                           .011, -.093, .511, -1.355, -.164])


class PostureActor(nn.Module):
    def __init__(self, folder):
        super().__init__()
        self.rise = control.walk_policy(torch, folder/'posture.onnx', 'cpu')
        self.gait = TransferActor()
        with np.load(folder/'gait.npz', allow_pickle=False) as data:
            self.gait.load_state_dict({k[6:]: torch.from_numpy(data[k]) for k in data if k.startswith('actor.')})
        self.gait.requires_grad_(False)
        self.residual = nn.Linear(65, 15)
        nn.init.zeros_(self.residual.weight)
        nn.init.zeros_(self.residual.bias)

    def forward(self, x):
        # 純正の sitstand は前後速度の位置を座位フラグに使う。通常の速度指令と分ける。
        sit = (x[:, 51:52] == 1.).float()
        axes = list(control.POLICY_JOINTS)
        columns = list(range(6)) + [i+j for i in (6, 21, 36) for j in axes]
        obs = torch.cat((x[:, columns], sit, torch.zeros_like(x[:, 52:54]), x[:, 54:64]), 1)
        a = self.rise(obs)
        pose = torch.cat((a[:, :9], x[:, 64:65], a[:, 9:]), 1)
        # 左右の膝の平均屈曲を使う。立位への移行中に限り、両方の出力を滑らかにつなぐ。
        knee = .5*(x[:, 9:10]-x[:, 19:20])
        weight = torch.maximum(sit, ((knee-.15)/.4).clamp(0, 1))
        walk = self.gait(x).clamp(-.55, .55)
        return weight*pose + (1-weight)*walk + .02*self.residual(x).tanh()


class PosturePolicy(Policy):
    def limit(self, raw):
        a = raw.clamp(-1.7, 1.7)
        return torch.cat((a[:, :9], a[:, 9:10].clamp(control.MOUTH_CLOSED, control.MOUTH_OPEN),
                          a[:, 10:]), dim=1)
```

### reward.py の末尾に追加

```python
def stand_score(body, targets):
    # 手足を振って瞬間的に高さを稼ぐより、立ち続けると多くの点が得られるようにする。
    height = np.clip((body[:, :, 2]-.06)/.05, 0, 1)
    tilt = 2*(body[:, :, 4]**2 + body[:, :, 5]**2)
    changes = np.diff(targets, axis=1, prepend=targets[:, :1])
    return height*np.exp(-8*tilt) - .2*np.square(changes).sum(2)
```

### train.py の最初の def train( から末尾までを置き換える

冒頭の import、`advantages` と `update` は残します。起立と歩行の層は固定し、姿勢の切り替え時を含む 15 軸の微調整を `residual` で学習します。最初の段階では速度指令を 0 に固定し、次の段階では最初の 60 周期を起立の報酬、それ以降を歩行の報酬で評価します。

```python
def train(sim, count, iterations, seed, record):
    torch.manual_seed(seed)
    policy = model.PosturePolicy()
    policy.actor = model.PostureActor(Path(__file__).parent)
    policy.log_std.data.fill_(-5.)
    optimizer = torch.optim.Adam([dict(params=policy.actor.residual.parameters(), lr=.0001),
                                  dict(params=policy.critic.parameters(), lr=.003)])
    for stage, ticks in [(0, 60), (4, 250)]:
        policy.command = np.array([.10 if stage else 0., 0., 0.])
        for i in range(iterations):
            body, feet = sim.run(policy.reset(count, explore=True), ticks, policy=policy)
            scores = reward.stand_score(body, sim.commands)
            if stage:
                scores[:, 60:] = reward.score(body[:, 60:], feet[:, 60:], policy.intent, sim.commands[:, 60:])
            stats = update(policy, optimizer, scores)
            record(stage, i, scores.mean(), body[0], policy, i+1 == iterations, **stats)
    return policy
```

## 3　学習して、同じ ONNX を両方で再生する

```bash
duck train "$B" --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim "$B" --stage rise --seconds 15 --speed 0
duck sim "$B" --stage walk --seconds 15 --speed .10
duck stock check "$R/$B/rise.onnx"
duck stock check "$R/$B/joint_policy.onnx"
duck stock sim "$B" --slot sitstand --onnx "$R/$B/rise.onnx" --seconds 10 --vx 0
duck stock sim "$B" --also-sitstand --onnx "$R/$B/joint_policy.onnx" --seconds 18 --vx .10
```

`duck stock check` では `mouth-v1`、65 入力、15 出力、`recurrent: false` を確認します。起立単体は約 1 秒の起立区間の後、純正の歩行器が立位を維持します。連続動作では `--also-sitstand` が今回の試験用設定に同じファイルを 2 回登録します。純正の起動処理とスロット切り替えはそのまま使います。

`duck stock sim` が出力する JSON で、`accepted`、`loaded_lines`、`motion.policy_samples`、`motion.fallen_samples`、`motion.walked_dx_m` を確認してください。読み込みに成功しても転倒することがあります。速度指令は起動の約 7 秒後からなので、短い試験では歩行まで確認できません。

| 既定条件の測定例 | 純正 robotd SIM | SDK MuJoCo の 15 秒試験 |
|---|---|---|
| 歩行 | 18 秒、指令中 1.014 m 前進 | 1.618 m 前進 |
| 起立 | 10 秒、座位 100 周期、起立 50 周期、最後の高さ 0.116 m | 最後の高さ 0.115 m |
| 連続動作 | 18 秒、指令中 1.008 m 前進、最後の高さ 0.117 m | 1.618 m 前進 |

この 3 試験で純正の転倒通知は 0 件でした。連続動作の純正試験では全区間で横に約 0.25 m ずれました。SDK の前進量は冒頭 1 秒を除いた値です。開始姿勢、モーター特性、指令の平滑化、測定時間が異なるため、距離だけで速度を比較しないでください。初期の高さと関節角のわずかな違いで起立に失敗することがあります。

## 4　既存の学習結果と純正の入力仕様

- この章の順伝播モデルは `obs[1,65] → actions[1,15]` です。純正 `microduck_rl/scripts/infer_policy.py` の `PolicyInference` でも、13 項目の指令と投影重力を使って実行できます。立位開始の 15 秒試験では BAM なしで歩行しました。BAM モーターを有効にした単体試験では転倒しました。実機適合は未確認です。
- 第 14 章の周期型は、純正 `robotd` が提供する再帰状態 `h_in/c_in → h_out/c_out` を使います。h は周期内の位置、c は経過 tick です。学習した重みを保持し、ONNX 内で位相と時間を計算します。純正の頭部・姿勢指令を時刻として読みません。これらの指令への追従は学習していません。単体の `infer_policy.py` は再帰状態を渡しません。
- 旧版の `rhythm-v1` と `timed-v1` は、下の例で別ファイルへ変換できます。第 10 章の独自 39 入力は対象外です。変換は入力仕様の適合までです。既存の周期歩行モデルは純正の物理条件で転倒を確認したため、純正用には手順 1〜3 の転移学習を使ってください。

```bash
OLD=workspace/microduck/results/training/my_old_walk
dev-env/artifacts/microduck-training-env/bin/python sdk/sim/learning/microduck/stock_policy.py \
  "$OLD/joint_policy.onnx" "$OLD/robotd.onnx"
duck stock check "$OLD/robotd.onnx"
```

実機での可動域や異常時の停止については [第 12 章](12-joint-transfer.md) を参照してください。SDK の通常のサーボバスは読み取り専用です。

"""目標速度、姿勢、関節状態と時刻を入力とし、左右の脚、首、頭、口の計 15 関節の目標角を直接出力します。"""
import numpy as np
import torch
from torch import nn

# 初期姿勢だけを与えます。左右のサーボは取り付け方向が逆です。
SIT = np.array([0., 0., -.4079, 1.35, 0., .3491, .3491, 0., 0., 0., 0., 0., .4079, -1.35, 0.])
LIMIT = np.array([.42, .37, 1.55, 1.55, 1.55])


def targets(weights, ticks):
    # 通常の PPO は 15 関節の座位に対して直接角度を決めます。
    if weights.shape[1] == 0:
        return np.broadcast_to(SIT, (len(weights), ticks, 15)).copy()
    # 旧モデルを使う場合だけ、固定した基準角を計算します。
    # 5 関節 ×（起立途中、起立後、周期運動の sin と cos）。全係数ゼロなら座ったままです。
    mid, end, sine, cosine = np.split(weights[:, None, :20], 4, axis=2)
    t = np.arange(ticks)[None, :, None] * .02
    first = np.minimum(t / .24, 1)
    second = np.clip((t - .24) / .32, 0, 1)
    base = SIT[:5] + (first - second) * mid + second * end
    phase = (t - .8) * (2 * np.pi / .44)
    swing = np.clip((t - .8) / .2, 0, 1) * (sine * np.sin(phase) + cosine * np.cos(phase))
    # 左右の位相を半周期ずらします。旧モデルから読み込んだ振幅を使います。
    out = np.broadcast_to(SIT, (len(weights), ticks, 15)).copy()
    out[:, :, :5] = np.clip(base + swing, -LIMIT, LIMIT)
    out[:, :, 10:] = np.clip(-base + swing, -LIMIT, LIMIT)
    return out


def balance(target, gains, pitch, rate, tick):
    # 起立後、胴体の前傾と角速度に応じて左右の足首を補正します。旧モデルの補正係数は固定します。
    correction = np.clip(gains[:, 0]*pitch + gains[:, 1]*rate, -.45, .45) * np.clip((tick-25)/10, 0, 1)
    target[:, 4] = np.clip(target[:, 4] + correction, -1.55, 1.55)
    target[:, 14] = np.clip(target[:, 14] - correction, -1.55, 1.55)
    # 歩行が続くと前傾が崩れることがあります。歩行中の目標前傾角と補正量には旧モデルの値を使います。
    if gains.shape[1] == 5:
        adjust = gains[:, 2] * (pitch - gains[:, 3]) + gains[:, 4] * rate
        adjust = np.clip(adjust, -.2, .2) * np.clip((tick-80)/25, 0, 1)
        target[:, 4] = np.clip(target[:, 4] + adjust, -1.55, 1.55)
        target[:, 14] = np.clip(target[:, 14] - adjust, -1.55, 1.55)


# ここからが PPO の方策です。上の targets と balance は旧モデルを初期値に
# 指定した場合の基準角を作ります。通常の学習では基準角は常に SIT です。
class Policy(nn.Module):
    def __init__(self, prior=None):
        super().__init__()
        # 目標速度・胴体の姿勢・前傾速度、時刻と位相、実測角と前回の補正角。
        self.actor = nn.Sequential(nn.Linear(39, 64), nn.Tanh(), nn.Linear(64, 15))
        self.critic = nn.Sequential(nn.Linear(39, 64), nn.Tanh(), nn.Linear(64, 1))
        # 探索を切った初期方策の出力は全関節ゼロ。座位からの変化は報酬で学ぶ。
        nn.init.zeros_(self.actor[-1].weight)
        nn.init.zeros_(self.actor[-1].bias)
        self.log_std = nn.Parameter(torch.full((15,), -1.))
        self.prior = prior
        self.speed = np.array([.05])

    def distribution(self, obs):
        return torch.distributions.Normal(self.actor(obs), self.log_std.exp())

    def save(self, path):
        # 実行コードを含む pickle を使わず、各層の配列と任意の初期値を保存する。
        arrays = {k: v.cpu().numpy() for k, v in self.state_dict().items()}
        if self.prior is not None:
            arrays['prior'] = self.prior
        np.savez(path, **arrays)

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as data:
            net = cls(data.get('prior'))
            net.load_state_dict({k: torch.from_numpy(data[k]) for k in data if k != 'prior'})
        return net.eval()

    def reset(self, count, explore=False):
        self.history = [] if explore else None
        self.offset = np.zeros((count, 15))
        return np.tile(self.prior if self.prior is not None else np.empty(0), (count, 1))

    @torch.no_grad()
    def command(self, tick, base, root, rate, joints):
        # 正弦・余弦は時刻の特徴量。脚の振幅や左右の動かし方は指定しない。
        phase = tick * (2*np.pi/22)
        clock = np.tile([min(tick/40, 1), np.sin(phase), np.cos(phase)], (len(base), 1))
        obs = torch.as_tensor(np.column_stack((np.broadcast_to(self.speed, (len(base),))*10, root[:, 3:7],
                                              rate*.1, clock, joints-SIT, self.offset)), dtype=torch.float32)
        if self.history is None:
            action = self.actor(obs)
        else:
            dist = self.distribution(obs)
            action = dist.sample()
            # 比率計算には角度制限をかける前の確率変数と採取時の対数確率を使う。
            self.history.append((obs, action, dist.log_prob(action).sum(-1)))
        # 角度の変化を平滑化する。旧歩容から微調整するときだけ探索幅を小さくする。
        self.offset = self.smooth(action, obs).numpy()
        limit = np.r_[LIMIT, [.8, .8, 1., .6, .5], LIMIT]
        base[:] = np.clip(base + self.offset, -limit, limit)

    def smooth(self, action, obs):
        scale = .0001 if self.prior is not None else 2.
        return .85*obs[:, -15:] + .15*scale*action.tanh()

    def forward(self, obs):
        # 配布用には価値関数と探索ノイズを含めず、前回と同じ順序の補正角を返す。
        return self.smooth(self.actor(obs), obs)

    @torch.no_grad()
    def export(self, folder):
        import onnx
        x = torch.randn(16, 39, generator=torch.Generator().manual_seed(0))
        path = folder/'joint_policy.onnx'
        torch.onnx.export(self.eval(), x[:1], str(path), input_names=['observation'],
                          output_names=['offset_rad'], opset_version=17, dynamo=False)
        onnx.checker.check_model(str(path))
        np.savez(folder/'reference.npz', x=x.numpy(), y=self(x).numpy())

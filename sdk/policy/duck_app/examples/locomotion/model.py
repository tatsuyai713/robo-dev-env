"""機体の duck_policy と同じ 65 入力・15 出力。座位からの起立とは別に立位から歩行を学ぶ。"""
import numpy as np
import torch
from torch import nn
import control
import physics

START_HEIGHT = .125
START_ANGLES = np.asarray(control.HOME)
# 前後、左右（m/s）、旋回（rad/s）の指令の上限。
COMMAND_LIMIT = np.array([.10, .05, .30])


class Actor(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(65, 64), nn.Tanh(), nn.Linear(64, 64), nn.Tanh(), nn.Linear(64, 15))
        nn.init.zeros_(self.net[-1].weight)
        nn.init.zeros_(self.net[-1].bias)
        self.gains = nn.Parameter(torch.zeros(2))
        self.register_buffer('ankles', torch.tensor([0.]*4+[1.]+[0.]*9+[-1.]))
        self.register_buffer('scale', torch.tensor([.1]*3+[1.]*18+[.05]*15+[1.]*15+[10.,20.,3.]+[1.]*11))

    def forward(self, obs):
        # 重力の機体 X 成分とピッチ角速度から足首を逆方向に動かす。ゲインも PPO で更新する。
        correction = self.gains[0]*obs[:, 3:4] + self.gains[1]*obs[:, 1:2]
        return self.net(obs*self.scale) + correction.clamp(-.5, .5)*self.ankles


class RhythmActor(Actor):
    """左右対称の周期運動と、観測で毎周期変わる 15 軸の補正を一緒に出力する。"""
    def __init__(self):
        super().__init__()
        # 指令から一歩全体の動きを選ぶ。最初は全てゼロで、足踏みも始まらない。
        self.drive = nn.Sequential(nn.Linear(3, 32), nn.Tanh(), nn.Linear(32, 5))
        nn.init.zeros_(self.drive[-1].weight)
        nn.init.zeros_(self.drive[-1].bias)
        self.register_buffer('ranges', torch.zeros(5))
        self.register_buffer('period', torch.tensor(22.))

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


class TransferActor(nn.Module):
    """既存の 14 軸ネットを 15 軸に拡張する。実行時に元の ONNX や歩行器は不要。"""
    def __init__(self):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(65, 512), nn.ELU(), nn.Linear(512, 256), nn.ELU(),
                                 nn.Linear(256, 128), nn.ELU(), nn.Linear(128, 15))
        # 直進時に生じる旋回の偏りを補う。停止時に旋回指令を生じないよう速度に比例させる。
        self.steering = nn.Parameter(torch.zeros(1))
        self.register_buffer('mean', torch.zeros(65))
        self.register_buffer('std', torch.ones(65))

    @torch.no_grad()
    def initialize(self, path, engine='mujoco'):
        self.steering.fill_({'mujoco': -1.8, 'isaac': 1.0}[engine])
        source = control.walk_policy(torch, path, 'cpu')
        axes = list(control.POLICY_JOINTS)
        # 既存の観測には、口の実測角・速度・前回指令・目標値がない。
        columns = list(range(6)) + [start+i for start in (6, 21, 36) for i in axes] + list(range(51, 64))
        self.mean[columns] = source.mean
        self.std[columns] = source.scale
        self.net[0].weight.zero_()
        self.net[0].weight[:, columns] = source.layers[0].weight
        self.net[0].bias.copy_(source.layers[0].bias)
        for dst, src in zip((self.net[2], self.net[4]), source.layers[1:3]):
            dst.load_state_dict(src.state_dict())
        self.net[-1].weight.zero_()
        self.net[-1].bias.zero_()
        self.net[-1].weight[axes] = source.layers[-1].weight * control.ACTION_SCALE
        self.net[-1].bias[axes] = source.layers[-1].bias * control.ACTION_SCALE
        self.net[-1].bias[9] = control.MOUTH_CLOSED

    def forward(self, x):
        # 前回の指令は rad 単位。元の学習器の入力単位に戻す。
        # 低速域の静止を避けるため前後指令だけ内部で増幅し、報酬は元の速度で評価する。
        yaw = x[:, 53:54] + self.steering*x[:, 51:52]
        obs = torch.cat((x[:, :36], x[:, 36:51]/control.ACTION_SCALE, 2*x[:, 51:52],
                         x[:, 52:53], yaw, x[:, 54:]), 1)
        return .9*self.net((obs-self.mean)/self.std) + .1*x[:, 36:51]


class Policy(nn.Module):
    def __init__(self, transfer=False, rhythm=False):
        super().__init__()
        self.actor = TransferActor() if transfer else (RhythmActor() if rhythm else Actor())
        self.critic = nn.Sequential(nn.Linear(65, 64), nn.Tanh(), nn.Linear(64, 1))
        self.log_std = nn.Parameter(torch.full((15,), -3.8))
        self.command = np.array([.1, 0., 0.])

    def distribution(self, obs):
        return torch.distributions.Normal(self.actor(obs), self.log_std.exp())

    def reset(self, count, explore=False):
        self.history = [] if explore else None
        self.samples = []
        self.tick = 0
        self.latent = None
        self.previous = np.zeros((count, 15), dtype=np.float32)
        self.intent = np.broadcast_to(self.command, (count, 3))
        return np.empty((count, 0))

    @torch.no_grad()
    def step(self, quat, gyro, joints, velocities):
        # 胴体の高さや SIM の真値速度は入力しない。機体で利用可能な重力方向へ変換する。
        gravity = physics.gravity_in_trunk(torch, torch.as_tensor(quat)).numpy()
        # duck_policy の予約領域 10 個と口の目標値も含め、並びを変えない。
        x = np.column_stack((gyro, gravity, joints-START_ANGLES, velocities, self.previous,
                             self.intent, np.zeros((len(quat), 10)), np.full(len(quat), control.MOUTH_CLOSED)))
        obs = torch.as_tensor(x, dtype=torch.float32)
        if hasattr(self.actor, 'period'):
            elapsed = self.tick - getattr(self.actor, 'delay', 0)
            phase = 2*np.pi*elapsed/float(self.actor.period)
            ramp = min(1., max(0., (elapsed-8)/12))
            if hasattr(self.actor, 'delay'):
                obs[:, 56] = self.tick
            obs[:, 54] = ramp*np.sin(phase)
            obs[:, 55] = ramp*np.cos(phase)
            self.tick += 1
        if self.latent is not None:
            raw = self.actor(obs, self.latent)
        elif self.history is None:
            raw = self.actor(obs)
            # 評価の先頭機体を実機ノードの入力形式で記録する。前回の出力は再生側で計算する。
            self.samples.append(dict(names=control.JOINTS, home=control.HOME,
                                     imu=dict(gyro=gyro[0].tolist(), gravity=gravity[0].tolist()),
                                     joints=joints[0].tolist(), velocities=velocities[0].tolist(),
                                     command=self.intent[0].tolist()))
        else:
            # 学習中のみ微小な計測誤差を与える。採取時の観測を PPO 更新でも使用する。
            obs[:, :3] += .01*torch.randn_like(obs[:, :3])
            obs[:, 6:21] += .002*torch.randn_like(obs[:, 6:21])
            dist = self.distribution(obs)
            raw = dist.sample()
            self.history.append((obs, raw, dist.log_prob(raw).sum(-1)))
        self.previous = self.limit(raw).numpy()
        return START_ANGLES + self.previous

    def limit(self, raw):
        # 目標角は HOME からの差（rad）。口だけは閉じた位置より内側に曲げない。
        bounded = raw.clamp(-.55, .55)
        return torch.cat((bounded[:, :9], bounded[:, 9:10].clamp(control.MOUTH_CLOSED, control.MOUTH_OPEN),
                          bounded[:, 10:]), dim=1)

    def forward(self, x):
        return self.limit(self.actor(x))

    def save(self, path):
        np.savez(path, **{k: v.numpy() for k, v in self.state_dict().items()})

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as data:
            policy = cls(transfer='actor.mean' in data, rhythm='actor.period' in data)
            policy.load_state_dict({k: torch.from_numpy(data[k]) for k in data})
        return policy.eval()

    @torch.no_grad()
    def export(self, folder):
        import onnx
        path = folder/'joint_policy.onnx'
        x = torch.randn(16, 65, generator=torch.Generator().manual_seed(0))
        torch.onnx.export(self.eval(), x[:1], str(path), input_names=['observation'],
                          output_names=['action'], opset_version=17, dynamo=False)
        from stock_policy import stock_graph
        net = onnx.load(path)
        props = dict(layout='mouth-v1', mouth='policy', action_scale='1',
                                    joint_names=','.join(control.JOINTS),
                                    default_joint_pos=','.join(map(str, control.HOME)))
        if hasattr(self.actor, 'period'):
            props.update(layout='rhythm-v1', period_ticks=str(int(self.actor.period)))
        if hasattr(self.actor, 'delay'):
            props.update(layout='timed-v1', delay_ticks=str(self.actor.delay))
        onnx.helper.set_model_props(net, props)
        # 純正の頭部指令と方策内部の位相を分離し、robotd の再帰状態を使う。
        stock_graph(net)
        onnx.checker.check_model(net)
        onnx.save(net, path)
        if hasattr(self.actor, 'period'):
            # 各参照入力はゼロ初期状態の独立した試行。起動時の位相と指令はゼロ。
            x[:, 54:64] = 0
        np.savez(folder/'reference.npz', x=x.numpy(), y=self(x).numpy())

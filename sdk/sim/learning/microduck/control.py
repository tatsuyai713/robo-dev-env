"""robotd's control step and duck_bridge's command path, in PyTorch, for many ducks at once.

Every engine of the Microduck learning environment goes through this module, so the model sees
the same intent path as on the robot:

    model output -> duck_bridge (clamp, 300 ms watchdog) -> robotd intents (EMA, alpha 0.2)
                 -> walk policy observation -> stock walk policy -> targets (home + 0.9 action,
                    low-pass 0.5 head / 0.7 legs) -> joints

Sources (never modified): dev-env/vendor/microduck/robotd/src/control.rs (apply_action, low-pass,
tuning defaults), robotd/src/main.rs (slew/ramp of the twist and head intents, cmd_alpha and
head_alpha 0.2), duck-control/src/obs.rs (Observation::build, command_block), duck-control/src/
model.rs (DEFAULT_POSITION, mouth_target), and sdk/robot/microduck/bridge/safety.hpp (limits,
watchdog). The stock walk policy (velstand.onnx) is a legacy 61 -> 14 network: the mouth is not
part of its observation or action, robotd drives the mouth servo directly.
"""
import math

JOINTS = ('left_hip_yaw', 'left_hip_roll', 'left_hip_pitch', 'left_knee', 'left_ankle',
          'neck_pitch', 'head_pitch', 'head_yaw', 'head_roll', 'mouth',
          'right_hip_yaw', 'right_hip_roll', 'right_hip_pitch', 'right_knee', 'right_ankle')
HOME = (0.0, -0.0873, -0.4579, -0.0049, 0.4530,
        0.3491, 0.3491, 0.0, 0.0, 0.0,
        0.0, 0.0873, 0.4579, 0.0049, -0.4530)
MOUTH = JOINTS.index('mouth')
HEAD = (5, 6, 7, 8)
LEGS = (0, 1, 2, 3, 4, 10, 11, 12, 13, 14)
POLICY_JOINTS = tuple(j for j in range(15) if j != MOUTH)  # legacy family: 14 joints, mouth left out
MOUTH_CLOSED = -5.0*math.pi/180.0
MOUTH_OPEN = 30.0*math.pi/180.0

TICK = 0.02            # s, robotd's control loop (50 Hz)
ACTION_SCALE = 0.9     # tuning.action_scale (walk)
HEAD_LOWPASS = 0.5     # tuning.head_lowpass
LEGS_LOWPASS = 0.7     # tuning.legs_lowpass
CMD_ALPHA = 0.2        # [control] cmd_alpha: EMA of the twist intent per tick
HEAD_ALPHA = 0.2       # [control] head_alpha: EMA of the head intent per tick
LIMITS = (0.4, 0.3, 1.0)  # duck_bridge clamps cmd_vel: |vx| <= 0.4 m/s, |vy| <= 0.3 m/s, |wz| <= 1 rad/s
WATCHDOG = 0.3         # s: duck_bridge sends one zero move when cmd_vel stops for this long
HEAD_RANGE = 1.0       # rad: cmd_head values are kept within +-1 rad here (robotd passes them to the policy)


_CACHE = {}


def _const(torch, name, values, dtype, device):
    """Constant tensors made once per device: a torch.tensor(list, device=cuda) per tick is a blocking H2D copy."""
    key = name, str(device)
    if key not in _CACHE:
        _CACHE[key] = torch.tensor(values, dtype=dtype, device=device)
    return _CACHE[key]


def home(torch, device):
    return _const(torch, 'home', HOME, torch.float32, device)


class Intents:
    """duck_bridge's command path and robotd's intent smoothing, for count ducks (torch tensors)."""

    def __init__(self, torch, count, device):
        self.torch, self.count, self.device = torch, count, device
        zeros = lambda *shape: torch.zeros(*shape, dtype=torch.float32, device=device)
        self.limits = torch.tensor(LIMITS, dtype=torch.float32, device=device)
        self.twist = zeros(count, 3)      # what duck_bridge last forwarded (robot.move)
        self.twist_ema = zeros(count, 3)  # robotd's smoothed twist: microduck/cmd_vel_applied
        self.head = zeros(count, 4)       # robot.head
        self.head_ema = zeros(count, 4)
        self.mouth = zeros(count)         # robot.mouth, 0 closed .. 1 open
        self.age = torch.full((count,), 1e9, dtype=torch.float32, device=device)  # s since the last cmd_vel

    def reset(self):
        for value in (self.twist, self.twist_ema, self.head, self.head_ema, self.mouth):
            value.zero_()
        self.age.fill_(1e9)

    def move(self, twist, rows=None):
        """microduck/cmd_vel: clamped like duck_bridge, resets its watchdog."""
        twist = self.torch.maximum(self.torch.minimum(twist, self.limits), -self.limits)
        if rows is None:
            self.twist.copy_(twist)
            self.age.zero_()
        else:
            self.twist[rows] = twist[rows]
            self.age[rows] = 0.

    def look(self, head):
        self.head.copy_(head.clamp(-HEAD_RANGE, HEAD_RANGE))

    def open_mouth(self, value):
        self.mouth.copy_(value.clamp(0., 1.))

    def stop(self):
        self.twist.zero_()

    def tick(self, dt=TICK):
        """One robotd tick: bridge watchdog, then the EMA of twist and head (slew in main.rs)."""
        self.age += dt
        expired = self.age > WATCHDOG
        self.twist.masked_fill_(expired[:, None], 0.)  # no host sync (was: if bool(expired.any()))
        self.twist_ema += CMD_ALPHA*(self.twist - self.twist_ema)
        self.head_ema += HEAD_ALPHA*(self.head - self.head_ema)


def mouth_target(torch, open_fraction):
    return MOUTH_CLOSED + open_fraction.clamp(0., 1.)*(MOUTH_OPEN - MOUTH_CLOSED)


def observation(torch, gyro, gravity, joint_pos, joint_vel, last_action, intents):
    """Observation::build for the legacy family: 61 values. last_action has the 14 policy outputs."""
    index = _const(torch, 'policy_joints', POLICY_JOINTS, torch.long, joint_pos.device)
    relative = (joint_pos - home(torch, joint_pos.device))[:, index]
    zeros = torch.zeros(joint_pos.shape[0], 1, dtype=torch.float32, device=joint_pos.device)
    # command_block: twist (3), head (4), body x, y (unbound, 0), body z, roll, pitch (nominal, 0), body yaw (0)
    command = torch.cat([intents.twist_ema, intents.head_ema, zeros.expand(-1, 6)], dim=1)
    return torch.cat([gyro, gravity, relative, joint_vel[:, index], last_action, command], dim=1)


def walk_action(torch, policy, observation):
    """Keep invalid policy components out of the next tick's history."""
    with torch.no_grad():
        return torch.nan_to_num(policy(observation), nan=0., posinf=0., neginf=0.)


def targets(torch, action, previous, mouth):
    """apply_action + the low-pass of robotd: joint targets (count, 15) from 14 policy outputs."""
    count = action.shape[0]
    full = torch.zeros(count, 15, dtype=torch.float32, device=action.device)
    full[:, _const(torch, 'policy_joints', POLICY_JOINTS, torch.long, action.device)] = action
    out = home(torch, action.device) + ACTION_SCALE*full
    if previous is not None:
        head = _const(torch, 'head', HEAD, torch.long, action.device)
        legs = _const(torch, 'legs', LEGS, torch.long, action.device)
        out[:, head] = HEAD_LOWPASS*out[:, head] + (1 - HEAD_LOWPASS)*previous[:, head]
        out[:, legs] = LEGS_LOWPASS*out[:, legs] + (1 - LEGS_LOWPASS)*previous[:, legs]
    out[:, MOUTH] = mouth_target(torch, mouth)  # a legacy network leaves the mouth to robotd
    return out


def walk_policy(torch, path, device):
    """The stock walk policy as a PyTorch module, from the ONNX file robotd loads.

    velstand.onnx is obs normalizer -> 3 x (Gemm, Elu) -> Gemm. Its weights are read with the onnx
    package and evaluated here, so the policy runs on the same device as the physics, batched.
    """
    import onnx
    from onnx import numpy_helper
    graph = onnx.load(str(path)).graph
    weights = {t.name: torch.from_numpy(numpy_helper.to_array(t).copy()) for t in graph.initializer}
    ops = [node.op_type for node in graph.node]
    if ops != ['Sub', 'Div', 'Gemm', 'Elu', 'Gemm', 'Elu', 'Gemm', 'Elu', 'Gemm']:
        raise ValueError(f'{path}: 想定外の構造のネットワークです（{ops}）')
    sub, div = graph.node[0].input[1], graph.node[1].input[1]
    layers = []
    for node in graph.node[2::2]:
        weight, bias = weights[node.input[1]], weights[node.input[2]]
        linear = torch.nn.Linear(weight.shape[1], weight.shape[0])
        linear.weight.data.copy_(weight)
        linear.bias.data.copy_(bias)
        layers.append(linear)

    class Policy(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.register_buffer('mean', weights[sub].reshape(-1).float())
            self.register_buffer('scale', weights[div].reshape(-1).float())
            self.layers = torch.nn.ModuleList(layers)

        def forward(self, x):
            x = (x - self.mean)/self.scale
            for layer in self.layers[:-1]:
                x = torch.nn.functional.elu(layer(x))
            return self.layers[-1](x)

    policy = Policy().to(device).eval()
    for p in policy.parameters():
        p.requires_grad_(False)
    return policy

import torch
# USER CODE BEGIN definitions
HIDDEN = (64,)
SPEED = .08
TOLERANCE = .05
SCALE = .20
# USER CODE END definitions


class Model(torch.nn.Module):
    def __init__(self):
        super().__init__()
        # USER CODE BEGIN layers
        # 正規化した機体座標の目標点 (N, 2) → 速度の変換前の値 (N, 2)
        layers = []
        width = 2
        for size in HIDDEN:
            layers.extend([torch.nn.Linear(width, size, bias=False), torch.nn.Tanh()])
            width = size
        layers.append(torch.nn.Linear(width, 2, bias=False))
        self.actor = torch.nn.Sequential(*layers)
        # USER CODE END layers

    def forward(self, x):
        pose_x, pose_y, pose_yaw, target_x, target_y = x.unbind(1)
        # USER CODE BEGIN compute
        dx, dy = target_x - pose_x, target_y - pose_y
        distance = torch.sqrt(dx*dx + dy*dy)
        c, s = torch.cos(pose_yaw), torch.sin(pose_yaw)
        norm = torch.clamp(distance, min=SCALE)
        features = torch.stack([(c*dx + s*dy)/norm, (-s*dx + c*dy)/norm], dim=1)
        action = self.actor(features)
        moving = distance > TOLERANCE
        velocity_x = torch.where(moving, SPEED * torch.tanh(action[:, 0]), torch.zeros_like(distance))
        velocity_y = torch.where(moving, SPEED * torch.tanh(action[:, 1]), torch.zeros_like(distance))
        # USER CODE END compute
        return torch.stack([velocity_x, velocity_y], dim=1)

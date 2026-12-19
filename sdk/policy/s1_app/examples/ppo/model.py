import torch
# USER CODE BEGIN definitions
# 目標点へ向かう課題のサンプル。変えてよいのはこの 4 つの値だけです。区画 layers と compute は変えないでください
# （学習中も SDK が同じ計算をするため、変えると s1 train が「特徴量・速度変換が一致しません」で止まります）。
HIDDEN = (64,)    # 隠れ層の大きさ。例 (128, 64) で 2 層
SPEED = .08       # 各軸の速度の上限 m/s（0 より大きく 0.1 以下）
TOLERANCE = .05   # 目標からこの距離 m 以内なら止まる（0 より大きく 0.1 未満）
SCALE = .20       # 目標までの距離をこの値 m 以上で割って正規化する（0 より大きい）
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

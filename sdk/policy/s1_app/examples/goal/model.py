"""モデルを書くファイル。PyTorch の torch.nn.Module として書きます。
「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。

入力と出力の並び（io.yaml の model から自動生成）
  x[:, 0] pose.pose.pose.position.x  変数 pose_x
  x[:, 1] pose.pose.pose.position.y  変数 pose_y
  x[:, 2] pose.pose.pose.orientation.yaw  変数 pose_yaw
  x[:, 3] target.x  変数 target_x
  x[:, 4] target.y  変数 target_y
  y[:, 0] velocity.linear.x  変数 velocity_x
  y[:, 1] velocity.linear.y  変数 velocity_y
自分で書く区画
  definitions  import、定数、補助の関数
  layers       層（学習する重み）を作る処理
  compute      入力の変数から、出力の変数を計算する処理。前処理と後処理もここに書きます

C++ を自分で書く必要はありません。学習が終わると SDK がこのモデルを model.onnx に書き出し、
推論アプリを作るとき（s1 project new APP --from 学習名）に onnx2c が C のコードへ変換します。
制約
  ・compute に書いた計算が、そのままロボットで動きます。ONNX と onnx2c が扱える演算だけを使います
    （Linear、tanh、relu、sigmoid、sin、cos、atan2、sqrt、abs、exp、clamp、where、stack、cat など）
  ・テンソルの値による if は使えません。ONNX には 1 回実行したときの計算だけが記録されます。分岐は torch.where で書きます
  ・前回の出力などを覚えておくモデル（RNN など）は書けません。入力だけから出力が決まる計算にします
"""
import torch
# USER CODE BEGIN definitions
# サンプル: 目標点へ向かう速度を出すモデル。入力 2 → 隠れ層 8 → 出力 2 の全結合、tanh、バイアスなし。
HIDDEN = 8
SPEED = 0.08      # 各軸の速度の上限 m/s
TOLERANCE = 0.05  # 目標からこの距離 m 以内なら止まる
SCALE = 0.20      # 目標までの距離をこの値 m 以上で正規化
# USER CODE END definitions


class Model(torch.nn.Module):
    def __init__(self):
        super().__init__()
        # USER CODE BEGIN layers
        self.hidden = torch.nn.Linear(2, HIDDEN, bias=False)
        self.out = torch.nn.Linear(HIDDEN, 2, bias=False)
        # USER CODE END layers

    def forward(self, x):
        """入力 x は形 (N, 5) のテンソル。形 (N, 2) のテンソルを返します。N は同時に計算する車体の数（ロボットでは 1）。"""
        pose_x = x[:, 0]
        pose_y = x[:, 1]
        pose_yaw = x[:, 2]
        target_x = x[:, 3]
        target_y = x[:, 4]
        velocity_x = torch.zeros_like(x[:, 0])
        velocity_y = torch.zeros_like(x[:, 0])
        # USER CODE BEGIN compute
        # 前処理: 目標までの差を機体から見た向きに直し、距離で正規化
        dx, dy = target_x - pose_x, target_y - pose_y
        distance = torch.sqrt(dx*dx + dy*dy)
        c, s = torch.cos(pose_yaw), torch.sin(pose_yaw)
        norm = torch.clamp(distance, min=SCALE)
        feature = torch.stack([(c*dx + s*dy)/norm, (-s*dx + c*dy)/norm], dim=1)
        # ネットワーク
        out = torch.tanh(self.out(torch.tanh(self.hidden(feature))))
        # 後処理: -1〜1 を速度に。目標のすぐ近くでは 0（値による分岐は if ではなく torch.where）
        moving = distance > TOLERANCE
        velocity_x = torch.where(moving, SPEED*out[:, 0], torch.zeros_like(distance))
        velocity_y = torch.where(moving, SPEED*out[:, 1], torch.zeros_like(distance))
        # USER CODE END compute
        return torch.stack([velocity_x, velocity_y], dim=1)

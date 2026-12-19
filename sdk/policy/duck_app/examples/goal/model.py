"""モデルを書くファイル。PyTorch の torch.nn.Module として書きます。
「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
duck project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。

入力と出力の並び（io.yaml の model から自動生成）
  x[:, 0] odom.pose.pose.position.x  変数 odom_x
  x[:, 1] odom.pose.pose.position.y  変数 odom_y
  x[:, 2] odom.pose.pose.orientation.yaw  変数 odom_yaw
  x[:, 3] target.x  変数 target_x
  x[:, 4] target.y  変数 target_y
  y[:, 0] velocity.linear.x  変数 velocity_x
  y[:, 1] velocity.angular.z  変数 velocity_z
  y[:, 2] head.data.2  変数 head_data_2
  y[:, 3] mouth.data  変数 mouth_data
自分で書く区画
  definitions  import、定数、補助の関数
  layers       層（学習する重み）を作る処理
  compute      入力の変数から、出力の変数を計算する処理。前処理と後処理もここに書きます

C++ を自分で書く必要はありません。学習が終わると SDK がこのモデルを model.onnx に書き出し、
推論アプリを作るとき（duck project new APP --from 学習名）に onnx2c が C のコードへ変換します。
制約
  ・compute に書いた計算が、そのままロボットで動きます。ONNX と onnx2c が扱える演算だけを使います
    （Linear、tanh、relu、sigmoid、sin、cos、atan2、sqrt、abs、exp、clamp、where、stack、cat など）
  ・テンソルの値による if は使えません。ONNX には 1 回実行したときの計算だけが記録されます。分岐は torch.where で書きます
  ・前回の出力などを覚えておくモデル（RNN など）は書けません。入力だけから出力が決まる計算にします
"""
import torch
# USER CODE BEGIN definitions
# サンプル: 床の目標点まで歩いて止まり、歩きながら頭を目標へ向け、着いたら口を開けるモデル。
# 純正の歩行ポリシーは、前進の速度指令がおよそ 0.17 m/s 未満だと歩き出しません（不感帯）。
# その場で回ることも、後ろへ歩くこともできません。横へは上限の 0.3 m/s でしか動きません（robotd SIM で測定。06-learning.md）。
# そこで前進の出力は「0（止まる）」か「WAKE 以上」のどちらかにして、向きは歩きながら変えます。
HIDDEN = 8
WAKE = 0.20   # 歩くときの前進速度指令の下限 m/s（不感帯の少し上）
SPAN = 0.20   # 下限に足せる幅。指令は WAKE〜WAKE+SPAN（0.4 は robotd を使わない学習用 SIM の前進の上限。duck_bridge は速度を制限しません）
TURN = 1.0    # 旋回の速度指令の上限 rad/s
HEAD = 0.6    # 頭のヨーの上限 rad
STOP = 0.05   # 目標からこの距離 m（odom）以内で止まる。学習で 0〜0.15 m 足します（stop）。odom が長めに読むぶん、
#               真の位置では手前に止まるので小さめにする（robotd SIM は約 1.1 倍。training.json の odometry_scale）
SCALE = 1.0   # 目標までの距離をこの値 m で正規化
# USER CODE END definitions


class Model(torch.nn.Module):
    def __init__(self):
        super().__init__()
        # USER CODE BEGIN layers
        self.hidden = torch.nn.Linear(3, HIDDEN)
        self.out = torch.nn.Linear(HIDDEN, 3)
        self.stop = torch.nn.Parameter(torch.zeros(1))  # 止まる距離の調整（学習する）
        # USER CODE END layers

    def forward(self, x):
        """入力 x は形 (N, 5) のテンソル。形 (N, 4) のテンソルを返します。N は同時に計算するダックの数（ロボットでは 1）。"""
        odom_x = x[:, 0]
        odom_y = x[:, 1]
        odom_yaw = x[:, 2]
        target_x = x[:, 3]
        target_y = x[:, 4]
        velocity_x = torch.zeros_like(x[:, 0])
        velocity_z = torch.zeros_like(x[:, 0])
        head_data_2 = torch.zeros_like(x[:, 0])
        mouth_data = torch.zeros_like(x[:, 0])
        # USER CODE BEGIN compute
        # 前処理: 目標までの差を機体から見た向き（前が x、左が y）に直し、距離で正規化
        odom_scale = 1.05  # Midpoint of the training odometry scale range.
        dx, dy = target_x - odom_x/odom_scale, target_y - odom_y/odom_scale
        distance = torch.sqrt(dx*dx + dy*dy)
        c, s = torch.cos(odom_yaw), torch.sin(odom_yaw)
        norm = torch.clamp(distance, min=0.05)
        feature = torch.stack([(c*dx + s*dy)/norm, (-s*dx + c*dy)/norm, torch.tanh(distance/SCALE)], dim=1)
        # ネットワーク: 3 つの出力はどれも -1〜1
        out = torch.tanh(self.out(torch.tanh(self.hidden(feature))))
        # 後処理: 目標の近くでは止まって口を開ける。値による分岐は if ではなく torch.where
        moving = distance > STOP + 0.15*torch.sigmoid(self.stop)
        zero = torch.zeros_like(distance)
        velocity_x = torch.where(moving, WAKE + SPAN*0.5*(out[:, 0] + 1), zero)  # 0 か、不感帯より上
        velocity_z = torch.where(moving, TURN*out[:, 1], zero)
        head_data_2 = HEAD*out[:, 2]
        mouth_data = torch.where(moving, zero, zero + 1)  # 着いたら口を開ける
        # USER CODE END compute
        return torch.stack([velocity_x, velocity_z, head_data_2, mouth_data], dim=1)

# 12　S1 の VISION＋PLAN 一体型を空のプロジェクトから作る

カメラ画像 1 枚から前進速度と旋回速度を出すモデルを自分で書きます。この章だけで学習、C++ APP の作成、MuJoCo と Isaac での試験まで進められます。VISION と PLAN の学習済みファイルは不要です。

```text
カメラ YUY2 → 赤色の確率 → 球の中心と直径 → 距離・方位の誤差 → 速度 2 値
              └────────── Model.forward の内部 ───────────┘
```

**一体化する範囲**は推論です。学習時は同じ Model の 4 個の値を 1 個の最適化器で更新します。色を判定する 2 個には正解ラベル、動作を決める 2 個には近似式で計算した報酬を使います。途中で「赤かどうか」を 0 と 1 に分けるため、行動報酬の勾配は認識部まで届きません。合成画像と模範指令でジンバルや LED の制御まで学ぶ応用版は [第10章の手順7](10-ball-pair.md) にあります。

**試験条件**は無地の床、赤球 1 個、ジンバル固定です。背景に赤色があると誤検出し得ます。SIM 専用の練習として進めてください。

## 1　準備とプロジェクトの作成

初回だけ [S1 の PC セットアップ](01-drive.md) に従い、Ubuntu 24.04 x86_64 と Docker Engine、Compose v2 を用意します。ホスト PC のリポジトリ直下で、MuJoCo のみ使う場合は `./dev-env/scripts/run-dev setup --without-isaac`、Isaac も使う場合は `./dev-env/scripts/run-dev setup` を実行します。次に `./dev-env/scripts/run-dev gui` で起動し、表示された URL から KDE を開きます。

以下は **KDE 内の Bash 端末**で実行します。新しい端末を開いたらこの設定をやり直します。

```bash
cd /robo-dev-env
T=workspace/s1/training
S=workspace/s1/results/sessions
ENGINE=mujoco
```

Isaac を選ぶ場合は [GPU と Isaac の準備](04-isaac.md) を済ませ、NVIDIA の利用条件に同意済みのときだけ次も実行します。

```bash
ENGINE=isaac
export ACCEPT_EULA=Y
```

ここでは学習名を `redmotion`、APP 名を `redchase` にします。どちらも未使用の名前を選んでください。第11章を実行済みでも別のフォルダーで作業できます。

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

中間の認識結果は Python のローカル変数です。io.yaml に ball の入出力はありません。

```bash
s1 project generate redmotion
grep -n 'USER CODE' "$T/redmotion"/{model,train}.py
```

ここからは各ファイルの指定された `USER CODE BEGIN` と `USER CODE END` の間だけを置き換えます。区画名の行は残します。各例には字下げを含めてあります。

## 3　model.py に画像から行動までの式を書く

### 3.1　layers 区画

`workspace/s1/training/redmotion/model.py` を開きます。definitions は空のままにします。layers に色の傾き・バイアスと、前進・旋回のゲインを定義します。

```python
        # 赤みを表す V 値から、球の一部である確率を学ぶ重みとバイアスです。
        self.slope = torch.nn.Parameter(torch.tensor(1.0))
        self.bias = torch.nn.Parameter(torch.tensor(0.0))
        # 8×8 画素の各マスの中心座標。固定値なので学習しません。
        self.register_buffer("cols", torch.arange(80).float() * 8 + 3.5)
        self.register_buffer("rows", torch.arange(45).float() * 8 + 3.5)

        # 前進と旋回の強さを別々に学習します。初期値はどちらも 0 です。
        self.gain = torch.nn.Parameter(torch.zeros(2))
```

### 3.2　compute 区画

YUY2 の 4 バイトから色差 V を取り出し、8 × 8 画素のマスで判定します。赤いマスの重心から左右のずれを、面積から球の直径を推定します。画面中心は 320 px、目標距離 0.75 m での見かけの直径は約 46.5 px としています。

```python
        # YUY2 は 2 画素で Y0, U, Y1, V の 4 バイトです。
        pairs = camera_yuy2_data.reshape(-1, 360, 320, 4).permute(0, 3, 1, 2)
        v = torch.nn.functional.avg_pool2d(pairs, (8, 4))[:, 3]
        # 学習した確率が高いマスだけを残し、重心と面積を求めます。
        prob = torch.sigmoid(self.slope * ((v - 176) / 16) + self.bias)
        mask = (prob > 0.5).float()
        # 全マスの平均にマス数を掛けて合計を求めます。
        def total(grid):
            return torch.nn.functional.avg_pool2d(grid[:, None], (45, 80)).reshape(-1) * 3600

        area = total(mask)
        denom = area.clamp_min(1)
        ball_x = total(mask * self.cols) / denom
        # 今回は車体の前後と旋回だけを制御するので、縦位置は速度計算には使いません。
        ball_y = total(mask * self.rows[:, None]) / denom
        # 各マスは 64 画素。円の面積から見かけの直径を逆算します。
        ball_scale = 16 * torch.sqrt(area / 3.141593)
        ball_action = (area < 4).float()  # ImageMarker は 0 が検出、1 が未検出

        # 直径が小さいほど遠く、画像の左にあるほど左旋回が必要です。
        seen = (ball_action < 0.5).float()
        cmd_vel_x = seen * 0.30 * torch.tanh(self.gain[0] * ((46.5 - ball_scale) / 46.5))
        cmd_vel_z = seen * 0.80 * torch.tanh(self.gain[1] * ((320 - ball_x) / 320))
```

例えば x=220、直径 28 px なら球は左前方にあり、目標より遠いので前進しながら左に向きます。赤いマスが 4 個未満なら `seen=0` で速度は両方ゼロです。末尾の自動生成行 `return torch.stack([cmd_vel_x, cmd_vel_z], dim=1)` は残します。出力はバッチごとに 2 値です。

## 4　train.py に教師、報酬、重みの更新を書く

### 4.1　definitions 区画

`workspace/s1/training/redmotion/train.py` を開き、次の 2 関数を同じ区画に書きます。背景の V は 110〜160、赤球は 192〜232 の範囲から合成します。制御は正規化した 2 軸の誤差に対し、指令を出した後の二乗誤差がどれだけ小さくなるかで採点します。

```python
def vision_loss(net):
    # 前半は背景、後半は赤球の V 値を合成します。実画像の色が変わればここを調整します。
    u = torch.rand(128)
    v = torch.cat((110 + 50 * u, 192 + 40 * u))
    label = torch.cat((torch.zeros_like(u), torch.ones_like(u)))
    logits = net.slope * ((v - 176) / 16) + net.bias
    return torch.nn.functional.binary_cross_entropy_with_logits(logits, label)

def reward(net):
    # 誤差を正規化し、遠い・近い、左・右を同じ確率で出題します。
    error = torch.rand(256, 2) * 2 - 1
    action = torch.tanh(error * net.gain)
    # 指令で誤差が半分の尺度だけ減る簡略モデル。各行が 1 回の試行です。
    after = error - 0.5 * action
    progress = error.square() - after.square()
    # 大きな指令にコストを課します。0.10 を上げると指令が控えめになります。
    return (progress - 0.10 * action.square()).sum(1).mean()
```

報酬を自分で調整するには、まず `0.10` を `0.30` に変えてみます。大きい指令の減点が増えます。同じ静止球で接近にかかる時間と行き過ぎを比べます。目標距離を変えたい場合は compute の直径 46.5 も見直します。測定スクリプトの目標距離は 0.75 m 固定です。

### 4.2　train 区画

認識の損失を小さくし、行動報酬を大きくしたいので、合計損失は `vision_loss(net) - reward(net)` です。毎回同じ net の全パラメーターを更新します。

```python
    # 比較実験で同じ合成データ列を使えるよう、乱数の初期値をそろえます。
    torch.manual_seed(run.seed)
    net = Model()
    opt = torch.optim.Adam(net.parameters(), lr=0.05)
    for step in range(200):
        loss = vision_loss(net) - reward(net)
        # 前回の勾配を消し、2 つの目的を合わせた損失から 4 個の値を更新します。
        opt.zero_grad()
        loss.backward()
        opt.step()
        if step % 50 == 0:
            run.log(step=step, loss=loss.item())
    # SDK はこの戻り値を ONNX に書き出し、C の推論結果と照合します。
    return net
```

evaluate 区画の `return None` は残します。学習中の loss だけで実際に追従できるかは判断できません。ここでは完成した APP の動作を SIM で評価します。

## 5　学習した 1 モデルを APP に組み込む

```bash
s1 train redmotion --engine "$ENGINE"
ls workspace/s1/results/training/redmotion
s1 project new redchase --from redmotion
s1 project build redchase --sim
```

学習ログで `parameters` が 4、PyTorch と生成 C の出力が一致したことを確認します。変換した 1 個のモデルは `workspace/s1/app/redchase/model.c` にあります。生成された app.hpp の `policy::step(*this);` が画像の取得、モデルの実行、指令の配信を行います。C++ の追記や別の認識ノードの起動は不要です。

## 6　静止球、移動球、視野外で試す

```bash
s1 sim redchase --engine "$ENGINE" --world ball --ball-at 0.9,0.15 --seconds 8 --live
s1 sim redchase --engine "$ENGINE" --world ball --ball-at 1.0,0 --ball circle --seconds 12 --live
s1 sim redchase --engine "$ENGINE" --world ball --ball-at=-1.0,0 --seconds 8 --no-live
```

表示された Lichtblick の URL を開き、カメラ `/sim/camera/image_color`、指令 `/sim/cmd_vel`、車体位置 `/sim/odom` を確認します。ゆっくり観察するには `--seconds 60` に変更します。`/sim/local/ball` は配信されません。両 SIM を比較するには手順 1 の ENGINE を切り替え、この 3 行だけを再実行します。

```bash
source /opt/ros/jazzy/setup.bash
python3 sdk/training/ball-follow/measure.py "$S/redchase"/sim-*
```

| 条件 | 確認点 | 測定例 |
|---|---|---|
| 静止球 | 最終距離 final_distance_m が 0.75 m に近づく | MuJoCo 0.7607 m、Isaac 0.7600 m |
| 円運動 | 最初の 3 秒を除く平均絶対誤差 mean_absolute_error_m | MuJoCo 0.0974 m。静止球より誤差が増えた |
| 真後ろ | nonzero_commands が 0。距離は評価に使わない | MuJoCo の 157 件すべてが停止指令 |

**背景に対する注意**　`--world ball` を省略した標準アリーナでは、球がなくても 244 件中 234 件でゼロ以外の指令が出ました。色だけで形や物体の種類を区別できないためです。赤い物体が複数ある環境にはこの判定を使わないでください。

## 7　問題が起きたとき

- `ball_action` が未定義なら、compute 区画の前半と後半が同じ関数内にあるかを確認します。
- 入力の形が合わないときは io.yaml を確認して `s1 project generate redmotion` を再実行します。残った USER CODE 内の変数名も確認します。
- 学習をやり直すときは新しい学習名と APP 名で作り、同じ条件で記録を比較します。別々のモデルで認識と行動を切り分けたい場合は [第11章](11-ball-training.md) を参照してください。

複数の球や箱を置いて試す手順は [第13章　3D の世界を作り、搭載カメラで撮影して学習する](13-worlds.md) にあります。

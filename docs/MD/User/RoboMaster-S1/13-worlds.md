# 13　S1 の世界を作り、搭載カメラで撮影して学習する

赤い移動球、青い静止球、黄色い柱を置きます。カメラ画像と「どの物体がどこに写ったか」を保存し、[第12章](12-vision-plan.md) の一体型モデルの認識部分をその画像で学習します。最後に同じ世界で APP を動かします。

| 目的 | 使うもの | 世界の形式 |
|---|---|---|
| 3D の物体を配置して撮影し、自作モデルを学習する | 手順 1〜3 の MuJoCo 撮影例、`s1 train` | background と objects |
| 搭載カメラを見ながら APP を評価する | 手順 4 の `s1 sim`。MuJoCo と Isaac に対応 | 同じ background と objects |
| 第10章の CNN と PPO の並列学習で背景を増やす | 手順 5 の `sim.sh` | 学習用の壁・床・図形の指定 |

## 1　3D の世界を定義する

[第12章の準備](12-vision-plan.md) を済ませ、KDE の Bash 端末を開きます。以下では未使用の学習名を red3d、APP 名を chase3d とします。既存の APP で試すだけなら、世界を作成して手順 4 の `chase3d` をその APP 名に置き換えます。

```bash
cd /robo-dev-env
T=workspace/s1/training
W=workspace/s1/worlds
mkdir -p "$W"
cat > "$W/multi.json" <<'JSON'
{
  "background": "ball-court",
  "objects": [
    {"id":"blue","type":"sphere","position":[1.1,-0.32,0.09],"radius":0.09,"color":[30,55,225]},
    {"id":"red","type":"sphere","position":[0.9,0.15,0.05],"radius":0.05,"color":[225,35,35],"target":true,"motion":"line","span":0.1,"speed":0.08},
    {"id":"post","type":"box","position":[1.2,0.60,0.15],"size":[0.1,0.12,0.3],"color":[230,210,25]}
  ]
}
JSON
```

- 座標は開始時の車体を基準に X が前、Y が左、Z が上です。単位は m です。中心を `position` に指定し、球の Z を半径、箱の Z を高さの半分にすると床に接します。箱の `size` は各辺の全長です。四方の壁は X、Y が ±2 m にあります。
- `id` は一意な名前です。省略すると `object_0` などの連番になります。`color` は RGB の整数 3 個で各 0〜255 です。追加物体は視覚用で、車体とは衝突しません。
- 球の `motion` は静止の `static`、Y 方向に往復する `line`、円を描く `circle` です。`span` は片振幅または円の半径、`speed` は m/s です。移動範囲を含めて壁の内側に置きます。
- `target: true` は採点トピック `/sim/sim/ball` に座標を送る球です。指定できるのは 1 個です。明示しなければ target を省略した最初の球を使います。`false` は候補から外します。APP には画像だけを渡すため、この指定でモデルの追跡対象は変わりません。
- `background` は `ball`（既定、市松模様）、`ball-court`（コート）、`ball-dark`（暗灰色）、`ball-panels` と `arena`（色パネル）から選びます。`objects: []` で背景だけを試せます。ファイルを使うと既定の球は追加されません。

**遮蔽を試す**には、柱の中心を `[0.55,0.10,0.15]` に変更します。赤球が柱の奥に入ると、赤球の位置は記録されても見える画素は減ります。以降の学習は元の配置で進めます。

## 2　画像と正解マスクを作る

```bash
s1 project new red3d --training
```

[第12章の手順2〜4](12-vision-plan.md) のプロジェクト名を red3d に読み替え、io.yaml を編集し、`s1 project generate red3d` を実行して model.py と train.py を書きます。まだ `s1 train` は実行しません。

```bash
python3 sdk/robot/s1/ros2/s1_ros2/examples/capture_scene.py \
  --world-file "$W/multi.json" --output "$T/red3d/capture.npz" --frames 30

python3 - <<'PY'
import numpy as np
from PIL import Image
with np.load("workspace/s1/training/red3d/capture.npz") as d:
    print(d["rgb"].shape, d["time_s"][[0, -1]])
    Image.fromarray(d["rgb"][0]).save("workspace/s1/worlds/view.png")
    for j, name in enumerate(d["ids"]):
        visible = d["object_index"] == j
        print(name, d["positions_m"][0, j], visible.sum(axis=(1, 2)))
PY
```

`view.png` を開いて配置を確認します。この撮影例は MuJoCo の rgb カメラを使用し、車体を静止させて約 30 Hz で撮影します。画像の形は (30, 360, 640, 3) です。同じ視点・時刻の可視面 ID を使うため、物体が重なると手前の ID だけが残ります。背景は −1 です。撮影時の設定は `world_json` に保存されます。ファイルを再作成するときは別の出力名にします。上書きを防ぐため、ハードリンクが使える作業領域に保存してください。

## 3　合成していた色を、撮影した画素に置き換える

train.py の definitions 区画で、元の `vision_loss` を次のコードに置き換えます。`reward` はそのまま残します。

```python
from pathlib import Path

def load_pixels():
    # 空間を 8×8 画素ずつ集約して、第12章の forward と同じ格子にする。
    def grid(a):
        return a.reshape(-1, 45, 8, 80, 8).mean(axis=(2, 4))

    with np.load(Path(__file__).with_name("capture.npz")) as data:
        target = data["ids"].tolist().index("red")
        ratio = grid(data["object_index"] == target)
        r, g, b = data["rgb"].astype(np.float32).transpose(3, 0, 1, 2)
        v = grid(128 + 0.439*r - 0.368*g - 0.071*b)
    # 境界で色が混じるマスを除き、背景と対象を同数ずつ抽出できるようにする。
    groups = [torch.from_numpy(v[ratio == 0]), torch.from_numpy(v[ratio >= 0.8])]
    if any(len(group) == 0 for group in groups):
        raise ValueError("背景または対象の画素が足りません。配置と画角を確認してください")
    return groups

def vision_loss(net, groups):
    v = torch.cat([g[torch.randint(len(g), (128,))] for g in groups])
    label = torch.cat((torch.zeros(128), torch.ones(128)))
    logits = net.slope * ((v - 176) / 16) + net.bias
    return torch.nn.functional.binary_cross_entropy_with_logits(logits, label)
```

train 区画の `torch.manual_seed(run.seed)` の直後に次の 1 行を加えます。

```python
    groups = load_pixels()
```

ループ内の損失計算を次に置き換えます。

```python
        loss = vision_loss(net, groups) - reward(net)
```

認識は撮影した RGB から、行動は第12章と同じ誤差の近似式から学びます。画像の正解 ID は学習時だけ使用します。1 個の重心を計算するモデルなので、赤球を 2 個置くと中間に向くことがあります。個別に追跡するには出力を複数の位置・信頼度に広げ、どれを追うかも決める必要があります。

```bash
s1 train red3d --engine mujoco
s1 project new chase3d --from red3d
s1 project build chase3d --sim
```

## 4　同じ世界で APP を試す

```bash
s1 sim chase3d --engine mujoco --world-file "$W/multi.json" --seconds 5 --no-live
# NVIDIA の利用条件に同意済みで、Isaac の環境がある場合
ACCEPT_EULA=Y s1 sim chase3d --engine isaac --world-file "$W/multi.json" --seconds 5 --no-live
source /opt/ros/jazzy/setup.bash
python3 sdk/training/ball-follow/measure.py workspace/s1/results/sessions/chase3d/sim-*
```

映像を見ながら操作を確認するには `--seconds 60 --live` に替え、Lichtblick で `/sim/camera/image_color`、`/sim/cmd_vel`、`/sim/odom` を開きます。`--world-file` と `--world` や `--ball` 系オプションは併用できません。1 球だけなら `s1 sim chase3d --world ball-court --ball line --ball-at 0.9,0.15` でも試せます。

MuJoCo は MJCF の搭載カメラを使います。Isaac は PhysX の車体とジンバルに合わせて USD カメラを動かし、NVIDIA Warp で三角形メッシュの可視面を描画します。RTX の照明・反射とは見え方が異なります。両方とも世界に配置した物体を同じ視点から撮影します。

## 5　第10章の並列学習用に背景を作る

[第10章](10-ball-pair.md) の学習は、物理 SIM が出した姿勢から PyTorch で画像を合成します。この高速な学習用背景と手順 1 の 3D シーンは別形式です。パネルは画像上の矩形で、視点移動による奥行きや遮蔽は再現しません。

`--world` は `ball`、`clutter`（ランダムな図形）、`ball-panels`、`ball-dark`、`ball-court`、`mixed` を選べます。mixed は PLAN の反復ごとに 5 種類を切り替えます。指定がない場合の評価は従来の clutter と ball です。

```bash
EX=sdk/training/ball-follow
cat > "$W/gym.json" <<'JSON'
{
  "name": "gym",
  "floor": [90, 120, 135],
  "wall": [180, 185, 200],
  "panels": [[0.1, 0.25, 0.3, 0.50, [240, 71, 48]]],
  "lines": {"x": [0.55, 1.25], "y": [-0.45, 0.45], "width": 0.04}
}
JSON
bash "$EX/sim.sh" train-vision gymtest --engine mujoco --world-file "$W/gym.json"
bash "$EX/sim.sh" train-plan gymtest --engine mujoco --world-file "$W/gym.json"
bash "$EX/sim.sh" play gymtest --engine mujoco --world-file "$W/gym.json"
```

`name` は組み込み名と重ならない英小文字始まりの 31 文字以内の名前です。`floor`、`wall` は RGB です。`panels` は画像の左上を原点に、左・上・右・下を 0〜1 で指定し、最後に色を加えます。`lines` は床の X、Y 座標と線幅を m で指定します。panels と lines は省略できます。

結果の `workspace/s1/results/ball-follow/gymtest/play-mujoco-gym.mp4` と同名の JSON で、左右から近づけた回数や背景だけで反応した割合を確認します。別の背景でも `play` して比較してください。特に赤いパネルがあると、第12章の色だけを使うモデルは誤って旋回することがあります。

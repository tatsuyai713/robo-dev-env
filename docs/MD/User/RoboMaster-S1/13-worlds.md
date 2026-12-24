# 13　S1 の世界を作り、搭載カメラで撮影して、背景を増やして学習し直す

赤い移動球、青い静止球、黄色い柱を置きます。カメラ画像と「どの物体がどこに写ったか」を保存し、[第11章](11-ball-training.md) で学習した VISION がその画像で赤い球を見つけられるかを調べます。見つけられなければ、学習に使う背景を増やして VISION だけを学習し直します。PLAN は第11章のものをそのまま使い、最後に同じ世界で APP を動かします。

| 目的 | 使うもの | 世界の形式 |
|---|---|---|
| 3D の物体を配置して撮影し、学習済みの VISION を確かめる | 手順 1〜3 の MuJoCo 撮影例 | background と objects |
| 背景を増やして VISION を学習し直す | 手順 4 の `s1 train` | 組み込みの背景 4 種類 |
| 搭載カメラを見ながら APP を評価する | 手順 5 の `s1 sim`。MuJoCo と Isaac に対応 | 同じ background と objects |
| 第10章の CNN と PPO の並列学習で背景を増やす | 手順 6 の `sim.sh` | 学習用の壁・床・図形の指定 |

## 1　3D の世界を定義する

[第11章](11-ball-training.md) を最後まで済ませ（学習名 `ballvision`、`ballplan`）、KDE の Bash 端末を開きます。以下では未使用の学習名を `courtvision`、プロジェクト名を `courtpair` とします。既存の APP で試すだけなら、世界を作成して手順 5 の `courtpair` をその APP 名に置き換えます。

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
python3 sdk/robot/s1/ros2/s1_ros2/examples/capture_scene.py \
  --world-file "$W/multi.json" --output "$W/capture.npz" --frames 30

python3 - <<'PY'
import numpy as np
from PIL import Image
with np.load("workspace/s1/worlds/capture.npz") as d:
    print(d["rgb"].shape, d["time_s"][[0, -1]])
    Image.fromarray(d["rgb"][0]).save("workspace/s1/worlds/view.png")
    for j, name in enumerate(d["ids"]):
        visible = d["object_index"] == j
        print(name, d["positions_m"][0, j], visible.sum(axis=(1, 2)))
PY
```

`view.png` を開いて配置を確認します。この撮影例は MuJoCo の rgb カメラを使用し、車体を静止させて約 30 Hz で撮影します。画像の形は (30, 360, 640, 3) です。同じ視点・時刻の可視面 ID を使うため、物体が重なると手前の ID だけが残ります。背景は −1 です。撮影時の設定は `world_json` に保存されます。ファイルを再作成するときは別の出力名にします。上書きを防ぐため、ハードリンクが使える作業領域に保存してください。

## 3　学習済みの VISION を、撮影した画像で確かめる

第11章の `ballvision` は、市松模様の床に赤い球が 1 個だけある世界で学習しました。手順 2 の画像は床がコートで、青い球と黄色い柱も写っています。この画像を `ballvision` に入れ、出力した中心と直径を、正解マスクから求めた値と比べます。

```bash
cat > "$W/check_vision.py" <<'PY'
import sys
import numpy as np
import onnxruntime
sys.path.insert(0, "sdk/robot/s1/ros2/s1_ros2")
from s1_ros2 import yuy2

model = onnxruntime.InferenceSession(f"workspace/s1/results/training/{sys.argv[1]}/model.onnx")
name = model.get_inputs()[0].name
with np.load("workspace/s1/worlds/capture.npz") as d:
    red = d["ids"].tolist().index("red")
    errors = []
    for rgb, index in zip(d["rgb"], d["object_index"]):
        # APP が受け取るのと同じ YUY2 に直してから、学習済みの VISION に入れます。
        x = yuy2.from_small_rgb(rgb).astype(np.float32).reshape(1, -1)
        action, cx, cy, scale = model.run(None, {name: x})[0][0]
        rows, columns = np.nonzero(index == red)  # 正解: 赤い球が写った画素
        errors.append([action, cx - columns.mean(), cy - rows.mean(), scale - 2*np.sqrt(len(rows)/np.pi)])
errors = np.array(errors)
print("見つけた枚数", int((errors[:, 0] == 0).sum()), "/", len(errors))
print("中心 x、中心 y、直径の誤差の平均（画素）", np.abs(errors[errors[:, 0] == 0, 1:]).mean(axis=0).round(1))
PY
python3 "$W/check_vision.py" ballvision
```

測定例です。

```text
見つけた枚数 30 / 30
中心 x、中心 y、直径の誤差の平均（画素） [182.9  94.3   8.6]
```

「写っている」とは答えますが、中心は左右に 180 画素以上ずれています。第11章の評価では中心 x の誤差が 8.9 画素でした。学習で一度も見ていない背景と物体が写ると、この VISION は使えません。画像の正解 ID は、この確認にだけ使っています。

## 4　背景を増やして VISION を学習し直す

学習に使う画像の背景を 1 種類から 4 種類に増やします。新しい学習プロジェクトを作り、io.yaml、model.py、train.py を `ballvision` から写します。

```bash
s1 project new courtvision --training
cp "$T/ballvision/io.yaml" "$T/courtvision/io.yaml"
s1 project generate courtvision
cp "$T/ballvision"/{model.py,train.py} "$T/courtvision"/
s1 project generate courtvision
```

`workspace/s1/training/courtvision/train.py` の 3 か所を変えます。definitions 区画の `torch.set_num_threads(4)` の前に 1 行を加えます。

```python
WORLDS = ('ball', 'ball-court', 'ball-dark', 'ball-panels')  # 学習に使う背景
```

train 区画の `envs = run.envs('mujoco', world='ball')` と `xs, ys = samples(envs, rng, images=12000)` の 2 行を、次の 2 行に置き換えます。画像の合計は 12000 枚のままです。

```python
    # 4 種類の背景で 3000 枚ずつ描画します。world の名前は s1 sim --world と同じです。
    parts = [samples(run.envs('mujoco', world=world), rng, images=3000) for world in WORLDS]
    xs, ys = (torch.cat(column) for column in zip(*parts))
```

evaluate 区画の `world='ball'` を `world='ball-court'` に変えます。モデルの層と損失は変えません。

```bash
s1 train courtvision --engine mujoco
python3 "$W/check_vision.py" courtvision
```

| 確認 | ballvision（背景 1 種類） | courtvision（背景 4 種類） |
|---|---:|---:|
| 手順 2 の 30 枚での中心 x、中心 y、直径の誤差の平均 | 182.9、94.3、8.6 画素 | 4.4、2.3、0.7 画素 |
| evaluation（courtvision はコートの背景で評価）の x_error_px、scale_error_px | 8.9、0.6 画素 | 10.5、1.1 画素 |

測定例では、学習時間は約 1 分 50 秒でした。青い球と黄色い柱は、学習用の 4 種類の背景にも出てきません。それでも手順 2 の画像での誤差は、中心 x で 182.9 画素から 4.4 画素に下がりました。1 つの世界、30 枚、車体を静止させた視点での結果です。ほかの配置や色でも同じとは限りません。

PLAN は学習し直しません。新しい VISION と第11章の PLAN を、別のプロジェクトで結合します。

```bash
s1 project new courtpair
s1 project node add courtpair vision --from courtvision
s1 project node add courtpair plan --from ballplan
s1 project build courtpair --sim
```

## 5　同じ世界で APP を試す

```bash
s1 sim courtpair --engine mujoco --world-file "$W/multi.json" --seconds 8 --no-live
# NVIDIA の利用条件に同意済みで、Isaac の環境がある場合
ACCEPT_EULA=Y s1 sim courtpair --engine isaac --world-file "$W/multi.json" --seconds 8 --no-live
source /opt/ros/jazzy/setup.bash
python3 sdk/training/ball-follow/measure.py workspace/s1/results/sessions/courtpair/sim-*
```

映像を見ながら操作を確認するには `--seconds 60 --live` に替え、Lichtblick で `/sim/camera/image_color`、`/sim/local/ball`、`/sim/cmd_vel`、`/sim/odom` を開きます。`--world-file` と `--world` や `--ball` 系オプションは併用できません。1 球だけなら `s1 sim courtpair --world ball-court --ball line --ball-at 0.9,0.15` でも試せます。

赤い球は左右に往復します。MuJoCo で 8 秒ずつ、各 1 回測定した例です。目標の距離は 0.75 m です。

| プロジェクト | VISION | final_distance_m | 開始 3 秒後からの平均絶対誤差 |
|---|---|---:|---:|
| ballpair（第11章） | ballvision | 0.8173 m | 0.0621 m |
| courtpair | courtvision | 0.7620 m | 0.0215 m |

市松模様の床に赤い球 1 個の世界（`--world ball --ball-at 0.9,0.15`）では、courtpair の final_distance_m は 0.7195 m、ballpair は 0.7306 m でした。Isaac では測定していません。

1 個の球の中心と直径を出すモデルなので、赤い球を 2 個置いたときにどちらを追うかは決まっていません。個別に追跡するには、出力を複数の位置と信頼度に広げ、どれを追うかも決める必要があります。

MuJoCo は MJCF の搭載カメラを使います。Isaac は PhysX の車体とジンバルに合わせて USD カメラを動かし、NVIDIA Warp で三角形メッシュの可視面を描画します。RTX の照明・反射とは見え方が異なります。両方とも世界に配置した物体を同じ視点から撮影します。

## 6　第10章の並列学習用に背景を作る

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

結果の `workspace/s1/results/ball-follow/gymtest/play-mujoco-gym.mp4` と同名の JSON で、左右から近づけた回数や背景だけで反応した割合を確認します。別の背景でも `play` して比較してください。

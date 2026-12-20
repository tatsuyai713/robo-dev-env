# 11　Microduck の学習用の世界を作り、頭のカメラで撮影する

[第10章](10-direct-joints.md) の関節指令を直接出すモデルに、球や段差を配置した環境を用意します。障害物は床に固定され、接触すると動作に影響します。カメラは再生中の観察とデータ収集に使います。現行の歩行モデルには画像を入力しないため、物体を見て避ける訓練には追加のモデル設計が必要です。

## 1　平地のプロジェクトを作る

第10章と同じ Bash 端末で始めます。両エンジンを試す場合は、次のどちらかを選び、手順 2〜4 もそれぞれ実行します。同じ名前の学習結果を上書きしないように名前を変えます。

```bash
cd /robo-dev-env
T=workspace/microduck/training
R=workspace/microduck/results
NAME=duckroom
ENGINE=mujoco
# Isaac で独立に学習する場合は NVIDIA の利用条件に同意した上で次の行を有効にします。
# NAME=duckroomix
# ENGINE=isaac
# export ACCEPT_EULA=Y
duck project new "$NAME" --training --example joints
cat "$T/$NAME/world.json"
```

既定は `{"objects":[]}` です。以前作ったプロジェクトに world.json がない場合も平地です。

## 2　赤球、青い箱、緑球を置く

```bash
cat > "$T/$NAME/world.json" <<'JSON'
{"objects":[
  {"type":"sphere","id":"red-ball","position":[0.7,0.17,0.06],"radius":0.06,"color":[255,32,16]},
  {"type":"box","id":"blue-box","position":[0.72,0,0.08],"size":[0.12,0.12,0.16],"color":[20,48,255]},
  {"type":"sphere","id":"green-ball","position":[0.65,-0.16,0.05],"radius":0.05,"color":[16,255,64]}
]}

JSON
```

各並列環境の原点から X が前、Y が左、Z が上です。単位は m です。座った姿勢から見て赤球が左、箱が中央、緑球が右になります。

| 項目 | 書き方 |
|---|---|
| type | sphere は球、box は軸に沿った箱 |
| position | 中心の座標 [X,Y,Z]。床の高さは 0 |
| radius | 球の半径。床に置くには中心の Z を半径と同じにする |
| size | 箱の全長 [X,Y,Z]。床に置くには中心の Z を高さの半分にする |
| color | 任意の [R,G,B]。各値は 0〜255 の整数 |
| id | 任意の一意な名前 |

前進中の接触を調べるには、別の学習名で手順 1 を実行し、world.json の内容を次のようにします。手前の端は 25 cm、上面は床から 2 cm です。

```json
{"objects":[
  {"id":"step","type":"box","position":[0.35,0,0.01],"size":[0.2,0.6,0.02],"color":[140,140,140]}
]}
```

以前の `blocks` 配列も使えます。各要素は type を省いた箱です。両方を指定すると両方が配置されます。S1 の視覚用の球にある motion や target は使いません。

## 3　学習、再生、撮影

```bash
duck train "$NAME" --engine "$ENGINE" --device cpu --parallel 96 --seed 50 --iterations 18
cat "$R/training/$NAME/world.json"
duck sim "$NAME" --engine "$ENGINE" --stage zero --seconds 2 --capture-camera
duck sim "$NAME" --engine "$ENGINE" --stage walk --seconds 10 --capture-camera
```

配置だけを確認するときは、別の名前で `--parallel 8 --iterations 1` に減らして zero を再生します。歩行能力の判定には使いません。再生には学習結果に保存した world.json が使われます。訓練フォルダーを後から編集しても過去の再生条件は変わりません。

## 4　頭部カメラの画像を確認する

各再生の trajectory.csv と同じフォルダーに camera.npz ができます。160 × 90 画素、10 Hz の RGB 画像と、時刻、位置、姿勢を格納します。

```bash
python3 - "$R/sessions/$NAME" <<'PY'
from pathlib import Path
import sys
import numpy as np
from PIL import Image

for path in sorted(Path(sys.argv[1]).glob("joints-*/camera.npz")):
    with np.load(path) as d:
        print(path, d["rgb"].shape)
        print(d["time_s"][0], d["position_m"][0], d["rotation"][0])
        Image.fromarray(d["rgb"][0]).save(path.with_name("first.png"))
        Image.fromarray(d["rgb"][-1]).save(path.with_name("last.png"))
PY
```

rotation の列は右、上、後ろの順です。前方は第 3 列の符号を反転した方向です。MuJoCo は頭部の取り付け位置から物理形状にレイを飛ばし、Isaac は頭部リンクの姿勢に合わせた USD カメラと Warp を使います。実機の映像配信や通常の速度指令 APP から独立した、関節モデルの SIM 再生用機能です。

## 5　難易度を上げる

平地、左右に障害物、正面に低い段差の順に変えます。乱数の初期値と学習回数をそろえ、同じ時刻での高さ、足首の交代回数、前進量、横ずれを比較します。目標物まで届かなかった試行は、段差を越えた試行と分けて評価してください。歩行報酬の変更箇所は [第10章の reward.py](10-direct-joints.md) を参照してください。

## 5　Isaac Lab の InteractiveSceneCfg で地形と物体を定義する

Isaac Lab を使う場合は、学習プロジェクト内で Python のシーン設定を直接編集できます。まず [第10章](10-direct-joints.md) の Isaac 環境を用意し、NVIDIA の利用条件に同意した場合だけ次を実行します。

```bash
export ACCEPT_EULA=Y
NAME=labterrain
T=workspace/microduck/training
duck project new "$NAME" --training --example joints --algorithm ppo
cp "$T/$NAME/isaac_scene.py.in" "$T/$NAME/isaac_scene.py"
cat "$T/$NAME/isaac_scene.py"
duck train "$NAME" --engine isaac --device cpu --parallel 4 --iterations 1
duck sim "$NAME" --stage walk --speed 0.08 --seconds 2 --capture-camera
duck review "$NAME" --json
```

この短い試験では床、照明、前方 60 cm にある高さ 2 cm の青い段差を用意します。起立と歩行の習得には試行を増やしてください。`scene` に `isaac_scene.py` が記録され、再生には学習先に保存した同名のファイルが使われます。プロジェクト内の Python が実行されるので、内容を確認した上で使ってください。

- `SceneCfg` は Isaac Lab の `InteractiveSceneCfg` を継承します。`make_scene(count)` は指定台数の設定を返します。`env_spacing` は機体ごとの環境の間隔です。
- `terrain` は `TerrainImporterCfg` です。生成地形を使うときは `terrain_type="generator"` にして `terrain_generator` に地形生成設定を渡します。原点の高さに座位の高さ 6 cm が加算されます。
- `step` の `init_state.pos` で中心位置、`size` で各辺の長さを変更できます。さらに物体を置くときは別名の `AssetBaseCfg` を追加し、`{ENV_REGEX_NS}/Step` の末尾を別名にします。`duck`、`duck_usd` と `{ENV_REGEX_NS}/Microduck` は SDK が機体に使います。
- `isaac_scene.py` を有効にすると Isaac ではこの設定が優先され、world.json の物体は追加されません。MuJoCo は world.json を使います。両エンジンで同じ条件が必要なときは、手順 1〜4 の共通設定を使ってください。

この設定で `--capture-camera` を指定すると Isaac Lab の `CameraCfg` と RTX で撮影します。再生先の manifest.json で `renderer` が `rtx` になっていることを確認できます。world.json だけの従来の Isaac シーンは USD カメラと Warp、MuJoCo は MuJoCo の描画を使います。起動できない場合は [RTX 描画の確認](../isaac-rtx.md) を参照してください。

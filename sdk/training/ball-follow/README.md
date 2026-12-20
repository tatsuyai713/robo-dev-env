# S1 のボール認識と追従

**自分で学習コードを書く場合**は [空の学習プロジェクトから VISION・PLAN・VISION＋PLAN を作る](../../../docs/MD/User/RoboMaster-S1/11-ball-training.md) を開きます。`s1 project new 名前 --training` で始め、io.yaml の指定と `s1 project generate 名前` を経て、model.py と train.py の USER CODE 区画を書きます。

このディレクトリは [多色の球を扱う応用例](../../../docs/MD/User/RoboMaster-S1/10-ball-pair.md) です。ここにある学習スクリプトと専用の重み形式は、上の入門手順から独立しています。

| 比較したい実装 | 読む場所 |
|---|---|
| VISION の誤検出を減らす | [refine.py](refine.py) の refine と calibrate、[認識 APP](vision-app/README.md) |
| PLAN の報酬と PPO | [visual.py](visual.py) の Scene.step と train_plan、[予測 APP](plan-app/README.md) |
| VISION＋PLAN の一体型 | [fused.py](fused.py) の Actor.detect と train、[駆動 APP](fused-app/app.hpp) |

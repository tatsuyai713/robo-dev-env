# NAME　座位から 15 関節を PPO で学習する

このプロジェクトは `FOLDER` にあります。既定では歩行モデルを読み込まず、各試行を座位から始めます。

- model.py の Policy は目標速度、胴体姿勢、角速度、時刻と位相、実測角と前回の補正を入力に 15 関節の角度を決めます。
- reward.py の score は高さ、姿勢、速度追従、脚の交代、指令の変化を評価し、形状 `[台数, 制御周期数]` の有限な報酬を返します。
- train.py で GAE、PPO のクリップ幅、学習率や各段階の長さを調整します。training.json でエンジン、計算装置、並列数、シード、反復回数を指定します。
- world.json に静的な物体を置けます。Isaac Lab の環境設定を直接使う場合は、isaac_scene.py.in を isaac_scene.py にコピーして編集します。

```bash
duck train NAME --engine mujoco --device cpu --parallel 96 --seed 50 --iterations 18
duck sim NAME --stage zero
duck sim NAME --stage walk --speed 0.05 --seconds 10 --capture-camera
duck review NAME --json
```

walk は最終段階です。歩行に成功したかは walking、姿勢は standing、目標速度に対する誤差は speed_rmse_m_s で確認します。学習記録は progress.jsonl、関節指令は trajectory.csv の末尾 15 列、撮影画像は camera.npz にあります。

関節 PPO の SIM 再生と実機側の指令照合には共通の Policy.step を使います。実機への書き込みは行いません。joint_policy.onnx は補正角を出力し、速度指令用の APP とは入出力が異なります。詳細は docs/MD/User/Microduck/10-direct-joints.md、11-worlds.md、12-joint-transfer.md にあります。

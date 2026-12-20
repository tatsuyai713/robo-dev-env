# Microduck 関節 PPO の実行例

この 6 モデルは純正 robotd の再帰型 mouth-v1 形式です。SDK の MuJoCo と Isaac Lab で動作を確認しました。純正 robotd SIM では歩行時の転倒も確認しています。純正に合わせた転移学習と試験方法は [第 15 章](../../../../docs/MD/User/Microduck/15-stock-compatibility.md) にあります。

ここには [第14章](../../../../docs/MD/User/Microduck/14-motion.md) で学習したデモ用の ONNX と測定条件だけを収録しています。SDK が作る新しいプロジェクトには入りません。自分で学習する場合はこのフォルダーを使いません。

実例として、座位から歩くデモを MuJoCo で確認します。プロジェクトのルートで未使用の名前を使ってください。デモには途中のチェックポイントは含まれません。

```bash
cd /robo-dev-env
duck project new demo_rise_walk --training --example locomotion --algorithm ppo
R=workspace/microduck/results/training
mkdir -p "$R" && mkdir "$R/demo_rise_walk" &&
  cp sdk/training/microduck/demos/mujoco/rise_walk/{manifest.json,joint_policy.onnx} "$R/demo_rise_walk/"
duck sim demo_rise_walk --seconds 15 --speed .10
```

学習の記録は各フォルダーの manifest.json で確認できます。stand は起立して立位を保つ例、walk は立位から歩く例、rise_walk は起立して歩く例です。起立単体は速度指令 0、歩行を含む試験は 0.10 m/s で評価しました。各エンジン用に別々に学習しています。

実機のサーボ制限を超える動作を含みます。機体への書き込みは試験していません。

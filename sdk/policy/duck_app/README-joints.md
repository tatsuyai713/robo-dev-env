# NAME　座位から関節を直接制御する Microduck

このフォルダーは `FOLDER` です。SIM 内で毎回座った状態から試行します。歩行用の学習済みモデルは読み込みません。

- model.py の targets で 15 関節の目標角を計算し、balance で足首を補正します。左右の脚 10 関節が学習対象です。
- reward.py の score で、胴体の高さ、傾き、前進、足の運びを採点します。MuJoCo では endurance と long_walk、Isaac では gait と sustained_gait で歩行と姿勢維持を採点します。各関数は機体ごとに有限の点数を 1 個ずつ、形状 `(parallel,)` の配列で返します。
- train.py の train で、起立、姿勢維持、歩き始め、歩行、長時間の姿勢補正の順に重みを探索します。
- world.json の objects で静的な球や箱を配置します。空配列は平地です。
- training.json で engine、device、parallel、seed、iterations を選びます。

```bash
duck train NAME --engine mujoco --device cpu --parallel 96 --seed 50 --iterations 18
duck sim NAME --stage zero
duck sim NAME --stage walk --seconds 10 --capture-camera
duck sim NAME --stage walk --seconds 60
```

撮影時は camera.npz に頭部の RGB 画像と姿勢を 10 Hz で保存します。実行後に表示される trajectory.svg をブラウザで開きます。各関節の指令は trajectory.csv の末尾 15 列です。この教材は SIM 専用です。実機への配布、通常の速度指令用 APP への変換は行いません。

Isaac の準備と比較、報酬の変更方法はリポジトリの docs/MD/User/Microduck/10-direct-joints.md にあります。

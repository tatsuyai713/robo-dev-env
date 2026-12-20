# NAME の全身 PPO

立位から開始し、15 関節に 50 Hz で目標角を出します。既定では学習済みモデルを使いません。
FOLDER の model.py で観測と方策、reward.py で報酬、train.py の train_rhythm で周期と関節の連動範囲を変更できます。

```bash
duck train NAME --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim NAME --stage zero --seconds 8
duck sim NAME --stage walk --seconds 8 --speed .10
```

初期の出力はゼロです。周期と姿勢補正には手動の初期設定があります。振幅を選ぶネットと、各関節を毎時刻補正するネットを順に PPO で学習します。前進に絞った設定です。

転移学習で前後・左右・旋回を学ぶ場合は学習前に dev-env/vendor/microduck-policies/velstand.onnx を FOLDER/initial.onnx にコピーします。

walk は最終段階の名前です。manifest.json の evaluation.walking、alternating_forward_m、max_cross_track_m を確認してください。
Isaac の実行と実機用推論コードとの照合は docs/MD/User/Microduck/13-locomotion.md を参照してください。実機への書き込みは行いません。

座位からの起立、立位からの歩行、起立から歩行までの各モデルを自分で作る手順は docs/MD/User/Microduck/14-motion.md にあります。

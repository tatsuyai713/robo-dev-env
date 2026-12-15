# シミュレーション SDK

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../../dev-env/docs/MD/Technical/Microduck/04-robotd.md)

SIL では、`sil.py` が MuJoCo を進め、`native/` の別プロセスが `native/pendulum/` の制御コアを実行します。このフォルダにはほかに、RViz 用の URDF、ROS 2 の可視化用 launch、MCAP の検証、学習用の Python を置いています。

- [シミュレーション・GUI・MCAP](../../dev-env/docs/MD/Technical/Environment/05-simulation.md)
- [MuJoCo と Isaac Lab の学習](../../dev-env/docs/MD/Technical/Environment/06-learning.md)

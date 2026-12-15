# 実機向け SDK

[S1 の学習と実機試験](../sim/learning/s1/README.md)

[RoboMaster S1 の ROS 2 インターフェース](s1/ros2/README.md)

[S1 の導入、C++ アプリの実行、純正状態への復旧](../../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../../dev-env/docs/PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

S1 の C++ アプリは、Zenoh-Pico を使って ROS 2 トピックを購読・配信します。PC 側の ROS 2 ブリッジとルーターは、`./sdk/s1 launch` と `./sdk/s1 app-run` が自動で起動します。既定値は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../../dev-env/docs/MD/Technical/Microduck/04-robotd.md)

`ros/` には、Linux 用と Android ARM64 用の lwrcl 診断ノードを置いています。ビルドの方法は [クロスコンパイル](../../dev-env/docs/MD/Technical/Environment/04-cross.md)を見てください。

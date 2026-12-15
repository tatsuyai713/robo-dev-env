# Robot

[SIM 学習から SIL、Wi-Fi 配布、実機推論、浮上試験まで](../sim/learning/s1/README.md)

[RoboMaster S1 SDK ｜ ROS 2・Zenoh・Lichtblick・SIM](s1/ros2/README.md)

[RoboMaster S1 ｜ 初回導入・Wi-Fi Launcher・CMake アプリ開発・純正復旧](../../dev-env/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md) ｜ [PDF](../../dev-env/docs/PDF/Technical/RoboMaster-S1/04-robomaster-s1.pdf)

S1 の C++ アプリは Zenoh-Pico で ROS 2 トピックを購読・配信します。`./sdk/s1 launch` と `./sdk/s1 app-run` は PC の ROS 2 ブリッジとルーターを自動起動します。既定は `ROS_DOMAIN_ID=78`、`S1_ROS_PORT=7458` です。

[純正 robotd の MuJoCo SIL・実機の状態購読・MCAP 記録](../../dev-env/docs/MD/Technical/Microduck/04-robotd.md)

`ros/` には Linux と Android ARM64 用の lwrcl 診断ノードがあります。ビルド方法は [クロスコンパイル](../../dev-env/docs/MD/Technical/Environment/04-cross.md)を参照してください。

# 02　外部プロジェクトと依存関係

| コンポーネント | 用途 |
|---|---|
| [tatsuyai713/lwrcl](https://github.com/tatsuyai713/lwrcl) | Linux / Android の Zenoh バックエンドと標準 ROS 型、SIL 診断トピック。Zenoh C/C++ のリビジョンは upstream のインストーラーで管理 |
| [tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) | Lichtblick ベースの保存済み MCAP 閲覧。Compose の `mcap-navigator` サービスで `artifacts/` を閲覧 |
| [tatsuyai713/lwrclpy](https://github.com/tatsuyai713/lwrclpy)、[Web Node Editor](https://github.com/tatsuyai713/lwrclpy-web-node-editor) | Python の既存ノード、カメラ・MCAP ワークフローの調査と再利用 |
| [tatsuyai713/ros2-bag-record-play-webapp](https://github.com/tatsuyai713/ros2-bag-record-play-webapp)、[mcap_builder](https://github.com/tatsuyai713/mcap_builder) | ROS 2 の Web 操作と、CMake から MCAP を組み込む場合の候補 |
| [tatsuyai713/kde-selkies-webtop-devcontainer](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) | [ローカルに取り込んだソース](../../../../containers/webtop/README.md)を変更して KDE・Selkies の開発イメージを構築 |
| [rmw_zenoh](https://github.com/ros2/rmw_zenoh)、[rosbag2 MCAP](https://github.com/ros2/rosbag2/tree/jazzy/rosbag2_storage_mcap)、[Foxglove Bridge](https://github.com/foxglove/foxglove-sdk/tree/main/ros) | Jazzy のルーター、記録・再生、可視化 |
| [MuJoCo](https://mujoco.readthedocs.io/)、[Gymnasium](https://gymnasium.farama.org/)、[Isaac Lab](https://github.com/isaac-sim/IsaacLab)、[LeRobot](https://github.com/huggingface/lerobot) | SIL、PPO、GPU 学習、模倣学習 |

`./scripts/prepare-assets tools` を実行すると、オプションのユーザー所有プロジェクト群を `vendor/` に取得します。グループとコミットは `config/sources.lock` に書いてあります。Ubuntu と ROS の apt パッケージ、Docker の基底タグは、ディストリビューションの更新をそのまま取り込みます。一方、Git で取得するプロジェクトと主要な Python パッケージは、バージョンを指定しています。


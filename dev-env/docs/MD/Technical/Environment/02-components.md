# 02　外部プロジェクトと依存関係

| コンポーネント | 用途 |
|---|---|
| [tatsuyai713/lwrcl](https://github.com/tatsuyai713/lwrcl) | Linux / Android の Zenoh バックエンドと標準 ROS 型、SIL 診断トピック。Zenoh C/C++ のリビジョンは upstream のインストーラーで管理 |
| [tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) | Lichtblick ベースの保存済み MCAP 閲覧。Compose の `mcap-navigator` サービスで `artifacts/` を閲覧 |
| [tatsuyai713/lwrclpy](https://github.com/tatsuyai713/lwrclpy)、[Web Node Editor](https://github.com/tatsuyai713/lwrclpy-web-node-editor) | Python の既存ノード、カメラ・MCAP ワークフローの調査と再利用 |
| [tatsuyai713/ros2-bag-record-play-webapp](https://github.com/tatsuyai713/ros2-bag-record-play-webapp)、[mcap_builder](https://github.com/tatsuyai713/mcap_builder) | ROS 2 の Web 操作と、CMake から MCAP を組み込む場合の候補 |
| [tatsuyai713/kde-selkies-webtop-devcontainer](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) | 公開済みの KDE ベースイメージを取得し、[開発環境の設定](../../../../containers/webtop/README.md)を追加 |
| [rmw_zenoh](https://github.com/ros2/rmw_zenoh)、[rosbag2 MCAP](https://github.com/ros2/rosbag2/tree/jazzy/rosbag2_storage_mcap)、[Foxglove Bridge](https://github.com/foxglove/foxglove-sdk/tree/main/ros) | Jazzy のルーター、記録・再生、可視化 |
| [MuJoCo](https://mujoco.readthedocs.io/)、[Gymnasium](https://gymnasium.farama.org/)、[Isaac Lab](https://github.com/isaac-sim/IsaacLab)、[LeRobot](https://github.com/huggingface/lerobot) | SIL、PPO、GPU 学習、模倣学習 |

`./scripts/prepare-assets tools` を実行すると、オプションのユーザー所有プロジェクト群を `vendor/` に取得します。グループとコミットは `config/sources.lock` に書いてあります。Ubuntu と ROS の apt パッケージ、Docker の基底タグは、ディストリビューションの更新をそのまま取り込みます。一方、Git で取得するプロジェクトと主要な Python パッケージは、バージョンを指定しています。


## 上流の変更を開発環境に反映する

[config/sources.lock](../../../../config/sources.lock) の各行に取得グループ、名前、リポジトリ URL、コミット SHA を記録します。ビルドはここで指定した版を取得します。作業中のクローンを変更しても Docker イメージには自動反映されません。

| 変更先 | 管理する機能 |
|---|---|
| [lwrcl](https://github.com/tatsuyai713/lwrcl/tree/1289e7ef9cf4e6af54db2df1bce58e956785e659) | Android API・ABI ごとのビルドとソケット対応 |
| [lichtblick-mcap-navigator](https://github.com/tatsuyai713/lichtblick-mcap-navigator/tree/204fe1a137b752ffb60cc7df32fb3c7fe212ba5c) | デスクトップのテーマ追従と S1 の LED 描画 |
| [mcap-navigator](https://github.com/tatsuyai713/mcap-navigator/tree/6ec688249f09f5fc240f106b69009316bf6d8a34) | MCAP 選択状態と閲覧用パッケージ |

変更は各リポジトリの作業ブランチで行います。上流で取得できる状態になったら、対応する SHA を更新して再ビルドします。次の例はホストのリポジトリ直下から実行します。変更したコンポーネントに該当する行だけ実行してください。

```bash
# Android 向け LWRCL と S1 の開発環境
dev-env/scripts/setup-android
# Lichtblick と MCAP Navigator が共有するイメージ
dev-env/scripts/workspace build lichtblick
```

Webtop は [Webtop リポジトリ](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) で管理するベースイメージを使います。Yocto の配布済みイメージも独立したタグで管理します。

# 02　外部プロジェクトと依存関係

| コンポーネント | 用途 |
|---|---|
| [tatsuyai713/lwrcl](https://github.com/tatsuyai713/lwrcl) | Linux / Android の Zenoh バックエンドと標準 ROS 型、SIL 診断トピック。Zenoh C/C++ のリビジョンは upstream のインストーラーで管理 |
| [tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) | Lichtblick ベースの保存済み MCAP 閲覧。Compose の `mcap-navigator` サービスで `artifacts/` を閲覧 |
| [tatsuyai713/kde-selkies-webtop-devcontainer](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) | 公開済みの KDE ベースイメージを取得し、[開発環境の設定](../../../../dev-env/containers/webtop/README.md)を追加 |
| [rmw_zenoh](https://github.com/ros2/rmw_zenoh)、[rosbag2 MCAP](https://github.com/ros2/rosbag2/tree/jazzy/rosbag2_storage_mcap)、[Foxglove Bridge](https://github.com/foxglove/foxglove-sdk/tree/main/ros) | Jazzy のルーター、記録・再生、可視化 |
| [MuJoCo](https://mujoco.readthedocs.io/)、[Gymnasium](https://gymnasium.farama.org/)、[Isaac Lab](https://github.com/isaac-sim/IsaacLab) | SIL、PPO、GPU 学習 |

## 任意取得の参考ソース

[取得設定](../../../../dev-env/config/sources.lock) にある次のソースは、SDK の標準ビルド・学習・配布では使用しません。Python ノードは ROS 2 Jazzy の rclpy、C++ アプリは LWRCL を使用します。任意取得は dev-env ディレクトリで実行します。取得時の個別条件は次の通りです。

| 取得グループ | 固定版 | ライセンスの記載 |
|---|---|---|
| tools | [lwrclpy](https://github.com/tatsuyai713/lwrclpy/tree/b0325179711c36e118b1fcab3832d1e422f3bd6d) | 本体と rclpy 互換層は Apache-2.0。tf2_py と tf2_ros は BSD-3-Clause |
| tools | [mcap_builder](https://github.com/tatsuyai713/mcap_builder/tree/d6f3662b7204341797eaeca5ff97b8f659d02bda) | MIT |
| tools | [lwrclpy-web-node-editor](https://github.com/tatsuyai713/lwrclpy-web-node-editor/tree/5850eb8645c7d740a04570c6bcf6541cc596df2e) | リポジトリ全体の許諾は明示なし |
| tools | [ros2-bag-record-play-webapp](https://github.com/tatsuyai713/ros2-bag-record-play-webapp/tree/0c2c39d0a77b28cdafc267b92e76d27f63ed3204) | リポジトリ全体の許諾は明示なし |
| imitation | [LeRobot](https://github.com/huggingface/lerobot/tree/0b067df57d21d3a02d6c511f1609172fa39ac29b) | Apache-2.0 |

取得する場合は `./scripts/prepare-assets tools` または `./scripts/prepare-assets imitation` を使います。

Ubuntu と ROS の apt パッケージ、Docker の基底タグは、ディストリビューションの更新をそのまま取り込みます。一方、Git で取得するプロジェクトと主要な Python パッケージは、バージョンを指定しています。


## Git サブモジュールの管理

親リポジトリの Git ツリーに 3 件のコミット ID を記録します。取得先と配置先は `.gitmodules` を参照してください。ビルドは各ディレクトリのソースを直接使うため、未コミットの編集も再ビルドに反映できます。Isaac Lab や Microduck などの外部依存は引き続き [config/sources.lock](../../../../dev-env/config/sources.lock) で管理します。

| 配置先 | リポジトリと担当機能 |
|---|---|
| `dev-env/vendor/lwrcl` | [lwrcl](https://github.com/tatsuyai713/lwrcl) の ROS 2 互換通信、Android、Linux |
| `dev-env/vendor/lichtblick` | [lichtblick-mcap-navigator](https://github.com/tatsuyai713/lichtblick-mcap-navigator) のテーマ追従、S1 の LED 描画 |
| `dev-env/vendor/mcap-navigator` | [mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) の MCAP 選択とファイル配信 |

### ソースを取得する

セットアップは、未初期化の 3 件と LWRCL の型定義・yaml-cpp を取得します。ホストのリポジトリ直下で手動で実行する場合は次の通りです。

```bash
git submodule update --init --depth 1
git submodule update --init --recursive --depth 1 -- dev-env/vendor/lwrcl
git submodule status
git diff --submodule=log
```

MCAP Navigator 自身が参照する別の Lichtblick は、この環境のビルドでは使いません。`git clone --recurse-submodules --shallow-submodules` で全階層を取得することもできます。既存の作業ブランチやローカル変更がある場合は、更新前に各ディレクトリの `git status` を確認してください。

### 開発とバージョン更新

初期化直後は、通常、ブランチから離れた状態（detached HEAD）です。編集前に対象のサブモジュール内で作業ブランチを作ります。次は LWRCL の例です。

```bash
git -C dev-env/vendor/lwrcl switch -c feature/my-change
git -C dev-env/vendor/lwrcl status
```

変更をビルドして確認し、サブモジュール側でコミットと Push を済ませます。次に親リポジトリで参照先を更新します。親で add するのはサブモジュールのディレクトリです。未コミットの編集内容は親には保存されません。

```bash
git add dev-env/vendor/lwrcl
git diff --cached --submodule=log
```

親リポジトリの変更を共有する前に、他の開発者が対象コミットを GitHub から取得できることを確認してください。

次の例はホストのリポジトリ直下から実行します。変更したコンポーネントに該当する行だけ実行してください。

```bash
# Android 向け LWRCL と S1 の開発環境
dev-env/scripts/setup-android
# Lichtblick と MCAP Navigator が共有するイメージ
dev-env/scripts/workspace build lichtblick
```

Webtop は [Webtop リポジトリ](https://github.com/tatsuyai713/kde-selkies-webtop-devcontainer) で管理するベースイメージを使います。Yocto の配布済みイメージも独立したタグで管理します。

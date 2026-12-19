# API とリファレンスの索引

コードを書くときやコマンドを調べるときに引く資料の一覧です。手順を追うときは [ユーザーガイド](README.md) の各章を、用語は [用語集](glossary.md) を、困ったときは [困ったときの索引](troubleshooting.md) を見てください。

## 信号とトピック

| 調べたいこと | 資料 |
|---|---|
| io.yaml で選べる信号と、生成されるコード | [入出力を選んでコードを生成する](signals.md) |
| S1 の ROS 2 トピックの名前、型、指令の上限 | [S1 の ROS 2 トピック](../Technical/RoboMaster-S1/06-s1-topics.md) |
| Microduck の duck_bridge のトピックと安全規則 | [robotd と duck_bridge の通信仕様: duck_bridge のトピック](../Technical/Microduck/03-robotd-internals.md#06duck_bridge-のトピック) |
| 信号の定義そのもの（機械が読む一覧） | [signals.yaml](../../../sdk/policy/signals.yaml) |

## C++ の API

| 調べたいこと | 資料 |
|---|---|
| 生成したアプリの構成、呼び出しのきっかけ、スレッド | [共通の推論 API と LWRCL](../Technical/Environment/17-policy-api.md) |
| rclcpp の API がどこまで使えるか、どのビルドで使えるか | [LWRCL の rclcpp 互換の範囲](../Technical/Environment/21-lwrcl-rclcpp.md) |
| LWRCL の API の全一覧（英語） | [LWRCL API Specification](../../../dev-env/vendor/lwrcl/docs/api_specification.md)・[LWRCL README](../../../dev-env/vendor/lwrcl/README_JA.md) |
| S1 のネイティブ SDK の API（機体内で直接使うもの） | [S1 ネイティブ SDK の API](../Technical/RoboMaster-S1/07-s1-api.md) |
| io.yaml から作る Microduck アプリの構成 | [io.yaml から作る Microduck アプリの構成](../Technical/Microduck/06-microduck-app.md) |
| 学習の API（S1 の例） | [学習 API と停止課題の実装例](../Technical/RoboMaster-S1/13-training.md) |

## コマンド

| 調べたいこと | 資料 |
|---|---|
| `s1` のコマンドの一覧 | [s1 コマンドリファレンス](../Technical/RoboMaster-S1/03-s1-development.md)、端末で `s1 --help` |
| `duck` のコマンド | 端末で `duck --help`、`duck project --help` など。手順は [Microduck のガイド](Microduck/00-start.md) |
| 両機種に共通の CLI と `robot.yaml` | [機体プロファイルと共通 CLI](../Technical/Robot-SDK.md) |
| SDK 全体の使い方 | [ロボット SDK](../../../sdk/README.md) |
| SIM と学習の設定（`s1 config`、`duck config`） | [SIM と学習条件を設定する](config.md) |

## 版と環境

| 調べたいこと | 資料 |
|---|---|
| PC の条件、イメージのタグ、LWRCL の版 | [動作環境と版の対応表](versions.md) |
| ビルドがどの LWRCL を使うか | [どのビルドがどの LWRCL を使うか](../Technical/Environment/16-lwrcl-images.md#どのビルドがどの-lwrcl-を使うか) |
| 第三者のソフトウェアとライセンス | [OSS・第三者提供物のライセンス一覧](../LICENSES.md) |

# 05　Microduck の制御方式の比較と選び方

この文書では、Microduck を動かすための 3 つの制御方式を比べ、目的に応じた選び方を説明します。どの方式も、最初は PC 上の SIM で試せます。初回のセットアップとデモは [User 01](../../User/Microduck/01-drive.md) にあります。

## 3 つの制御方式

| 方式 | 何を自作するか | 速度指令から関節目標まで | IMU・サーボ・停止処理 |
|---|---|---|---|
| C. robotd ＋ duck_bridge の上でアプリを動かす（標準） | 「どこへ、どの速さで歩くか」を決めるアプリや学習モデル | robotd の walk スロット（純正の velstand.onnx） | robotd と duck_bridge（300 ms の指令切れで停止） |
| A. robotd の歩行モデルを差し替える | 歩行モデル（ONNX）そのもの | robotd の walk スロットに入れた自作 ONNX | robotd |
| B. LWRCL で関節を直接制御する | 観測生成、推論、目標変換、機体ドライバー、停止監視 | 自作のノード | 自作の機体ドライバー（実機未検証） |

方式名の A、B は [08](08-microduck-robotd-workflow.md) と [09](09-microduck-lwrcl-workflow.md) の節番号（A1〜A6、B1〜B6）に対応します。

方式 B で使う `duck nodes` は、以前の SDK のコマンドとして残しているものです（[sdk/duck](../../../../sdk/duck) の `LEGACY`）。実行すると、今の形式である方式 C のコマンド（`duck project new APP --from TRAINING` と `duck sim APP`）を案内するメモを表示してから動きます。新しいアプリは方式 C で作り、方式 B は関節を直接制御する試験が必要な場合だけに使ってください。

## 方式ごとの構成と検証範囲

| 項目 | C. アプリ（標準） | A. 歩行モデルの差し替え | B. 関節の直接制御 |
|---|---|---|---|
| 主なコマンド | `duck project`、`duck train`、`duck sim` | `duck stock` | `duck nodes`（以前の SDK のコマンド） |
| アプリと robotd の通信 | duck_bridge のトピックだけ（Zenoh） | robotctl で ONNX をスロットに入れる | robotd を止め、自作の bus がバスを所有 |
| 記録 | `duck sim`、`duck record` の MCAP | robotd SIM の MCAP と判定 JSON | `duck_nodes record` の JSONL |
| PC で試せる範囲 | robotd SIM、機体の代わりの環境（qemu の arm64） | 学習、ONNX の検査、robotd SIM、疑似機体への配布 | 関節 SIL、ONNX 推論、疑似 UART、ARM64 ビルド |
| 実機での確認 | 配布と観測は手順あり。実機での歩行は機体ごとに確認 | 実機への導入は未検証 | 支持台での限定出力だけ。歩行には使えない |
| 構成の資料 | [01](01-microduck-architecture.md)、[03](03-robotd-internals.md)、[06](06-microduck-app.md) | [08](08-microduck-robotd-workflow.md) | [09](09-microduck-lwrcl-workflow.md)、[11](11-lwrcl-yocto.md) |
| 操作手順 | [User 02](../../User/Microduck/02-mujoco.md)〜[User 07](../../User/Microduck/07-review.md)、[User 09](../../User/Microduck/09-robot.md) | [User 08](../../User/Microduck/08-stock.md) | [09](09-microduck-lwrcl-workflow.md) の操作の参照 |

## 選び方

- **純正の歩き方のまま、行き先や動き方を決めたい。** C を使います。安全規則は duck_bridge が担い、同じソースを SIM 用（x86_64）と機体用（aarch64）にビルドして配れます。
- **歩き方そのものを良くしたい。** A を使い、robotd と機体の設定を固定したまま、重みだけを差し替えて比較します。観測の形式は robotd が受け付ける 61→14 か 65→15 に合わせます。
- **推論の入力、関節目標の生成、制御周期、異常時の処理まで変えたい。** B を使います。純正の起立と着座、転倒時の処理、持ち上げ検出は引き継がれないので、すべて自分で実装して試験します。B に進む場合も、同じモデルの記録を A で残しておくと、どの段階で挙動が変わったかを後から追えます。

どの方式でも、機体のバスを所有するプロセスは一つだけにしてください。A と C は robotd が、B は自作の bus が所有します。

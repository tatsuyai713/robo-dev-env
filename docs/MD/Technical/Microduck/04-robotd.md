# 04　robotd SIM・実機観測・duck_bridge 常駐の構成

この文書では、PC で純正 robotd を動かす robotd SIM、SSH 転送による実機の読み取り、機体に常駐させる duck_bridge とアプリのユニット、記録の中身と検査ツールを説明します。通信仕様と安全規則は [03](03-robotd-internals.md) にあります。初めて動かす手順は [User 01](../../User/Microduck/01-drive.md)、機体への配布は [User 06](../../User/Microduck/06-deploy.md) を見てください。

## 構成

robotd SIM、実機の読み取り、機体上の常駐は、同じ duck_bridge のソースを使います。違うのは、duck_bridge がどの robotd のソケットにつながるかと、指令を扱うかどうかです。

```mermaid
flowchart LR
  subgraph SIL["robotd コンテナ（SIM のみ）"]
    Body["MuJoCo body_server"] <-->|TCP 127.0.0.1:7801| D["robotd --sim"]
  end
  Body -->|位置の真値| Record
  D -->|robot.state| B["duck_bridge → Zenoh"]
  R["実機の robotd"] -->|Unix ソケットを SSH 転送| B
  B --> Z["Zenoh ルーター"]
  Z --> F["foxglove_bridge"]
  F -->|gateway 経由の WSS| L["Lichtblick"]
  Z --> Record["rosbag2 · MCAP"]
  Record --> N["MCAP Navigator"]
```

| 構成 | 起動する入口 | duck_bridge の動作 | 名前空間 |
|---|---|---|---|
| robotd SIM | `duck demo`、`duck sim`、`duck stock sim`、`./dev-env/scripts/run-dev robotd` | robotd コンテナ内。指令を扱う | `/sim` |
| 実機の読み取り | `./dev-env/scripts/run-dev robotd-live SOCKET` | PC 上で `--observe`。指令を扱わない | なし |
| 機体上の常駐 | `duck bridge deploy`、`duck project deploy` | 機体の systemd ユーザーサービス | `/duck_機体ID` |

このワークスペースでは、SDK SIL、robotd SIM、実機の読み取りは同時に起動できません（`dev-env/artifacts/.microduck.lock` で排他）。

## robotd SIM の実行仕様

[robotd コンテナ](../../../../dev-env/containers/Robotd.Dockerfile) は、[固定した公式ソース](../../../../dev-env/config/sources.lock) から `robotd` と `robotctl` をビルドし、[SHA-256 を固定したポリシー](../../../../dev-env/config/robotd-policies.lock) を使います。[robotd.py](../../../../sdk/sim/microduck/robotd.py) が公式の `body_server` と `robotd --sim 127.0.0.1:7801` を起動し、[robotd_session.py](../../../../sdk/tools/robotd_session.py) が duck_bridge、表示用メッシュ、SIM 時刻、真値、MCAP の記録をまとめて管理します。walk スロットの既定は同梱の `velstand.onnx` です（[config/robotd.toml](../../../../dev-env/config/robotd.toml)）。

| `run-dev robotd` の引数 | 意味 |
|---|---|
| `--steps N` | 受信する状態通知の件数。既定 0 は停止するまで。50 Hz で 800 件は約 16 秒 |
| `--vx V` | 前後速度の指令（−0.2〜0.2 m/s、既定 0）。最初の 7 秒はゼロ、そのあとは状態 5 件ごと（100 ms ごと）に `microduck/cmd_vel` を送る |
| `--program NAME` | `sdk/build yocto` でビルドした x86_64 のプログラムを一緒に動かす |
| 環境変数 `ROBOTD_PARAMS` | robotd.toml を置き換える（`duck stock sim` が使う） |
| 環境変数 `ROBOTD_NO_VIEW=1` | Lichtblick を開かない |

`duck demo` は `./dev-env/scripts/run-dev robotd --vx 0.2 --steps 800` と同じです。デスクトップが起動していれば、ビューアーを開いて IMU の購読を最大 25 秒待ちます。`./dev-env/scripts/run-dev stop` は収録を終えて関連サービスを止めます。転倒検出などは純正制御が担います。

[純正実機の構成](02-microduck-internals.md) のうち、OS のブート、実 UART、BLE、音声、持ち上げ検出モデル、カメラ、ToF は robotd SIM の検証対象外です。

## 実機の読み取り（SSH 転送）

機体に何も入れずに状態を見る方法です。User の章にはない上級者向けの操作なので、ここに操作の参照として載せます。前提として、機体で `robotd` が稼働し、SSH ユーザーが `/run/robotd.sock` に接続できる必要があります。機体側の sshd が StreamLocal 転送を許可していない場合は使えません。`user@robot-host` は実際の接続先に変えます。

```bash
mkdir -p -m 700 "$XDG_RUNTIME_DIR/microduck"
ssh -N -o ExitOnForwardFailure=yes -o StreamLocalBindUnlink=yes \
  -L "$XDG_RUNTIME_DIR/microduck/robotd.sock:/run/robotd.sock" user@robot-host
```

転送を維持したまま、ホストの別の端末でリポジトリ直下から実行します。

```bash
./dev-env/scripts/run-dev robotd-live "$XDG_RUNTIME_DIR/microduck/robotd.sock"
```

- PC 上の duck_bridge は `--observe` で動き、`hello`、`robot.subscribe`、1 Hz の `robot.health` と `robot.mode` だけを送ります。指令トピックを作らず、終了時の速度 0 も送りません。
- ソケットを読み取り専用でマウントしても、それだけでは RPC は制限されません。信頼できる接続先とコンテナだけを使ってください。
- 通信が切れると duck_bridge は再接続を続け、転送を復旧すれば配信が再開します。
- 記録は `workspace/microduck/results/recordings/robotd-hardware-日時/` に保存されます。

## 機体上で duck_bridge を常駐させる

`duck bridge deploy` は duck_bridge を aarch64 用にビルドし、実行に必要なライブラリ（LWRCL のメッセージ型、zenoh-c、libstdc++）を同梱して機体に送ります。純正 Debian 13 と Yocto で同じバイナリを使います。glibc とローダーは機体のものを使うので、機体の glibc は同梱物が要求する版（現在のビルドでは 2.38）以上が必要です。

| 項目 | 仕様 |
|---|---|
| サービス | systemd のユーザーユニット `microduck-bridge.service` |
| 配置の検査 | 転送後に SHA-256 を照合し、機体の上で `--self-test` に合格してから入れ替える |
| 権限 | SSH ユーザーが `/run/robotd.sock` を開けない場合、`usermod -aG` の例を出して止まる |
| 起動時の自動起動 | linger が無効なら警告する（`sudo loginctl enable-linger ユーザー名`） |
| 指令の受け付け先 | 既定は機体の上のプロセスだけ。`--remote-commands` でネットワークにも開く（[03 の 08 節](03-robotd-internals.md#指令を受け付ける相手信頼モデル)） |
| 操作 | `duck bridge 操作 [USER@HOST]`。操作は deploy、start、stop、restart、status、logs（`-n` で 1〜500 行）、remove |

`duck project deploy` で入れる io.yaml のアプリ（`microduck-node-名前.service`）は、duck_bridge のトピックだけを使います。

- 起動スクリプトが robotd のソケットの環境変数を消し、ソケットのクライアントもリンクしません。ユニットは `RestrictAddressFamilies=AF_INET AF_INET6 AF_NETLINK` で Unix ソケットを禁止し、`NoNewPrivileges`、`LockPersonality`、`RestrictRealtime` も付けます。Native の配布物（`lib/onboard_relay` を含む）は Unix データグラムを使うので、`AF_UNIX` を許可したうえで `/run/robotd.sock` を見えなくします。
- 実機のボードではなく PC 上で、Debian 13（systemd 257）のユーザーユニットで Unix ソケットの作成が拒否され（errno 97）IPv4 の接続は通ること、systemd 255 のユーザーユニットでこの設定の生成アプリが Zenoh で duck_bridge とつながり robotd SIM の機体を歩かせることを確かめました。どのホストやコンテナで試したかの記録は、このリポジトリにはありません。qemu で動かす機体の代わりの環境では、この制限を外しています（qemu-user は seccomp を扱えないため）。
- アプリは SSH ユーザーと同じユーザーで動くので、これは誤った使い方を防ぐ約束で、境界ではありません。同じユーザーで別のプログラムを動かせば robotd のソケットに接続できます。境界にするには、`robot` グループに属さない専用ユーザーのユニットとしてアプリを動かす必要があります（この SDK の deploy は対応していません）。
- アプリは 500 ms ごとに生存を記録し、10 秒（起動直後は 15 秒）止まると終了コード 70 で終わります。ユニットの `Restart=on-failure` が 2 秒後に起動し直します。

実装は [duck_bridge.py](../../../../sdk/tools/duck_bridge.py)、[duck-bridge-unit](../../../../sdk/tools/duck-bridge-unit)、[duck-bridge-bundle](../../../../sdk/tools/duck-bridge-bundle)、[duck-node-unit](../../../../sdk/tools/duck-node-unit)、[duck-peer](../../../../sdk/tools/duck-peer) にあります。

## 機体上の C++ から robotd を直接読む

io.yaml のアプリは robotd のソケットを使いませんが、機体上の検証用プログラムなどで直接読む場合は SDK の [client.hpp](../../../../sdk/robot/microduck/client.hpp) を使います。

```cpp
#include <microduck/client.hpp>
#include <iostream>
int main() {
    microduck::Client robot;
    robot.subscribe(50);
    auto s = robot.state();
    std::cout << s.at("joints").at(3) << " rad";
    if (s.contains("imu") && s.at("imu").is_object())
        std::cout << "  gyro=" << s.at("imu").at("gyro");
    std::cout << std::endl;
}
```

`RobotSDK::microduck` にリンクします。既定の接続先は `/run/robotd.sock` で、`MICRODUCK_SOCKET` で変えられます。この例は状態を 1 件受信して終わり、動作指令は送りません。接続できないときは、ソケットの有無と権限、`robot.state` が届くか（IMU は未取得や古い版の robotd では欠けます）、Zenoh の接続先と購読トピックの順に確かめます。

## 記録の内容

robotd SIM の記録は `workspace/microduck/results/recordings/robotd-sil-日時/`、実機の読み取りは `robotd-hardware-日時/` に、MCAP と metadata.yaml として保存されます。duck_bridge のトピックの一覧は [03 の 06 節](03-robotd-internals.md#06duck_bridge-のトピック) にあります。ここでは記録を読むときの注意だけを挙げます。

| トピック | 読むときの注意 |
|---|---|
| `microduck/robot_state` | 関節目標、電流、指令、ポリシー、安全状態、制御周期を含む。SIL の電流は負荷の近似値 |
| `microduck/joint_states` | robotd が速度や電流を送らない版では空配列 |
| `microduck/imu` | IMU がない状態では配信しない |
| `microduck/base_pose` | IMU 欠測時はオドメトリの yaw だけを使う |
| `/tf` と `microduck/model` | /tf は duck_bridge の順運動学、model は Python が配信する MJCF のメッシュ |
| `/sim/clock` | SIM のみ。MuJoCo の経過時間。`microduck/clock` は状態のスタンプと同じ時刻 |
| `/sim/microduck/ground_truth` | SIM のみ。MuJoCo 本体を別に読んだ機体位置と姿勢。状態通知との間に取得時差がある |

## 記録の検査ツール

| ツール | 検査・集計する内容 |
|---|---|
| [check_robotd](../../../../sdk/tools/check_robotd.py) `BAG [--steps N] [--forward]` | 全周期の IMU がそろっているか。`--forward`（SIM 用）は真値が全件あり、x 変位が 5 cm 以上、最後に転倒しておらず、最終適用速度が正であること |
| [measure_robotd](../../../../sdk/tools/measure_robotd.py) `BAG [--joint 関節名]` | 通知間隔、関節の目標と実測の差、電流、オドメトリと真値の差（既定の関節は left_knee） |

```bash
./dev-env/scripts/workspace run --rm --no-deps -T dev python3 -m tools.check_robotd \
  /samples/microduck/robotd-walk-forward.mcap --steps 800 --forward
```

自分の記録はパスを `/robo-dev-env/workspace/microduck/results/recordings/robotd-sil-…` に替えます。check_robotd は全周期の IMU を要求するので、欠測のある実機ログは不完全と報告されます。

## 実測

**同梱の歩行記録。** [robotd-walk-forward.mcap](../../../../samples/microduck/robotd-walk-forward.mcap) では、MuJoCo の x 変位が 0.887 m、純正オドメトリが 1.016 m です。どちらも着座時を基準とした変位です。テスト環境で確認した範囲では、0.10、0.15 m/s の指令ではほぼ前進せず、0.20 m/s で歩行します。指令速度と移動速度は一致しません。[上流のシミュレーション仕様](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/design/simulation.md#L361-L378) でも、MJCF の位置制御と学習時の BAM の差が報告されています。

**duck_bridge の遅延と CPU（robotd SIM）。** robotd SIM のコンテナで [duck_bridge_bench.py](../../../../sdk/tools/duck_bridge_bench.py) の `latency` を 1 台、30 秒ずつ 3 回実行しました。開発 PC は Core i7-14700K、各回の開始時の 1 分負荷は 2.38〜2.80 です。各列は 3 回の最小〜最大です。

| 区間 | 中央値（ms） | p95（ms） | p99（ms） |
|---|---:|---:|---:|
| 状態の採取（`t_ns`）→ 配信 | 0.703〜3.543 | 1.057〜4.708 | 1.281〜5.118 |
| 配信 → ROS 2 で受信 | 0.097〜0.393 | 0.215〜0.677 | 0.301〜0.732 |
| 採取 → ROS 2 で受信 | 0.811〜3.990 | 1.214〜5.134 | 1.491〜5.659 |
| 指令の受信 → ソケット書き込み | 0.008〜0.037 | 0.012〜0.061 | 0.018〜0.085 |
| `cmd_vel` の配信 → robotd の次の周期で反映 | 8.245〜10.116 | 18.406〜18.854 | 19.755〜20.176 |

ブリッジの CPU 使用率は 1 コアを 100 % として 1.23〜6.43 % でした。各回に送った指令は 582〜599 件で、すべて robotd に反映されました。robotd は 50 Hz で動くため、最後の行には次の周期までの待ち時間が含まれます。実機の通信時間は含みません。

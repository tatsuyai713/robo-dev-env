# 06　実機への配布と観測（Microduck）

## Yocto で複数の C++ アプリを動かす

開発コンテナで作成した `myduck` を例にします。[SSH の接続確認](01-drive.md) を済ませ、機体にビルド環境と同じ ABI の ARM64 Yocto ランタイム（`/opt/zenoh` と `/opt/zenoh-libs`）、robotd、`nohup` があることを確認してください。純正 OS 向けの `stock` ビルドには LWRCL が含まれません。

```bash
duck select user@robot-host
duck project build myduck --yocto
duck project deploy myduck
duck project check myduck
duck project run myduck
duck project status myduck
duck project logs myduck --lines 30
```

`deploy` はバイナリを転送します。`check` でハッシュ、ランタイムと robotd ソケットを確認します。`run` はログを機体の `~/.microduck/zenoh/bin/app_myduck.log` に保存し、起動後に SSH を切断します。PC の電源を切っても実行を続けます。機体の再起動後は再度起動してください。各コマンドで名前の後ろに `user@robot-host` を付けると、保存先を変更せず接続先を一時的に指定できます（ビルドを除く）。

別の名前で作ったアプリも同じ手順で並行起動できます。LWRCL の標準 Zenoh バックエンドが機体内と Wi-Fi 上でピアを自動検出します。ルーターや PC ゲートウェイは不要です。

### 機体とアプリを分けて診断する

`duck project status myduck` は起動時の PID と実行ファイルを照合します。`duck project logs myduck` はアプリの出力を読みます。どちらもアプリを起動・停止しません。

次は機体側の確認です。[公式の構成図](https://github.com/pollen-robotics/microduck/blob/main/docs/design/architecture.md) と [robotctl の仕様](https://github.com/pollen-robotics/microduck/blob/main/robotctl/src/main.rs) に沿って、サーボや IMU を扱う robotd に公式ツール経由で問い合わせます。OS の版により使える機能が異なります。

| 端末で実行 | 確認する内容 |
|---|---|
| `duck info`、`duck version` | 機体情報と各ソフトウェアの版 |
| `duck status --json` | 健康状態を JSON で取得 |
| `duck services` | systemd に読み込まれた関連サービス |
| `duck logs robotd --lines 30` | robotd の直近 30 行。指定範囲は 1〜500 行 |
| `duck wifi-status`、`duck wifi-scan` | 現在の接続と周囲のネットワーク |
| `duck pad-status`、`duck policies` | コントローラーの状態とポリシーの一覧 |
| `duck monitor --hz 5 --json` | 毎秒 5 回の状態表示。Ctrl+C で終了 |

アプリが停止中ならまずアプリのログを読み、センサーが更新されなければ robotd の状態とログを確認します。`duck services` は systemd、その他の表のコマンドは対応する robotctl が必要です。

**PC でトピックを確認する**　信頼できる Wi-Fi に接続してからプロジェクトを起動してください。起動時に wl で始まる無線インターフェース の IPv4 アドレスがあれば、機体内に加えて Wi-Fi でも Zenoh の探索と TCP 通信を有効にします。アドレスが変わったらプロジェクトを停止して再起動します。

```bash
duck node list
duck topic list -t
duck topic echo /diagnostics
```

標準の ROS 2 CLI も使えます。新しい Bash で次を実行します。最初の行は現在の端末に ROS 2 を読み込み、通信を rmw_zenoh_cpp、ドメインを 0 に設定します。ルーターを待たず、マルチキャストで相手を探索し、TCP で直接通信します。[ドメインと Zenoh の探索設定](../diagnostics.md) も参照してください。

```bash
source /sdk/tools/peer-ros2.bash duck
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
ros2 topic echo /diagnostics --once
```

PC では ROS 2 Jazzy と rmw_zenoh_cpp が必要です。上のコマンドは実機用ドメイン 0 のピアとして参加します。同じドメインの他機体も対象です。select は探索範囲やトピックを分離しません。同じネットワークの端末が購読・配信できるため、複数台で共通のトピックを使う場合は送受信先を確認してください。

テンプレートは robotd の状態を `/microduck/sdk/state` に配信し、`/microduck/sdk/cmd_vel` を購読します。速度の機体への転送は無効です。両方のアプリで同じ状態を配信すると重複するので、`src/transport.cpp` で送信側と受信側の役割、トピック名と型を決めてください。アプリを終了するとき、または更新したバイナリを起動し直す前に、次を実行します。

```bash
duck project stop myduck
```

## 純正 OS で学習済みポリシーを動かす

以下のコマンドはホスト PC の端末で、リポジトリ直下から実行します。

配布と観測は Wi-Fi だけで行えるので、USB は使いません。接続先は、[01 の手順 4](01-drive.md) で確かめたものです。最初は、純正 OS と robotd の組み合わせで試します。SSH 公開鍵でログインできること、接続先のホスト鍵を確認して登録を済ませてあることが前提です。PC 側は、既定では `~/.ssh/id_ed25519` の鍵を使います。別の鍵を使う場合は `MICRODUCK_KEY` で指定してください。

## 1　配布する

`user@robot-host` を実際の SSH 接続先に、実験名を 05 と同じ値に書き換えてから実行します。

```bash
target=user@robot-host
run=microduck-mujoco-01
duck learn deploy "$run" --host "$target"
```

コマンドは、転送のあとに SHA-256 と robotd ソケットを検査します。`Ready` と表示されたら次に進みます。接続できない場合は、まず SSH で接続できるか、機体の `/run/robotd.sock` にアクセスする権限があるかを調べてください。

## 2　先に観測を開始する

次のコマンドは端末 A で実行します。機体から状態を受け取り、PC で Lichtblick と記録を開始するコマンドです。

```bash
./sdk/observe robotd "$target"
```

`Connected to` と表示され、関節と IMU の値が更新されていれば、観測できています。次の節に進む前に、機体の周囲と足元を空け、純正の停止操作ができる状態にしておきます。ほかの操作者が同時に指令を送らないようにもしてください。

## 3　実行する

**注意｜次のコマンドを実行すると機体が動きます。** 端末 B でも target と run を設定します。機体が歩行できる姿勢になっていることと、robotd が有効になっていることを確かめてから実行してください。

```bash
duck learn real "$run" --host "$target" --drive
```

アプリは最初の 7 秒間は速度ゼロを送り、その後、最大で約 5 秒間、前方 20 cm を目標にします。足が滑った場合は、位置の推定に誤差が出ます。機体が実際に止まったのを見届けてから、端末 A で Ctrl+C を押します。記録は `dev-env/artifacts/robotd-hardware-日時/` に残ります。

## Yocto と Zenoh を使う場合

robotd と LWRCL が入った Yocto 機では、配布と実行のコマンドに `--target yocto` を付けます。さらに、観測には `--zenoh` を、実行には `--router tcp/127.0.0.1:7447` を追加します。この場合は、純正 OS で観測できる状態に加えて、モデルの出力も購読できます。

[次へ　07　MCAP の再生と比較](07-review.md)

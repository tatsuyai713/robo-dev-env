# 06　実機への配布と観測（Microduck）

## Yocto の実機で 1 回だけ実行する

[01 の SSH 接続確認](01-drive.md) を済ませ、PC と機体を信頼できる Wi-Fi につなぎます。USB は使いません。対象は ARM64 Yocto に、ビルドと互換の `/opt/zenoh`、`/opt/zenoh-libs`、robotd とそのソケット `/run/robotd.sock` がある機体です。純正 OS で学習済みポリシーを使う場合は後半に進みます。

**自作の処理によっては機体が動きます。** 転倒しないよう固定し、周囲を空け、他の操作を止めます。標準の C++ テンプレートは速度転送を無効にしています。

開発コンテナの端末で `user@robot-host` を実際の接続先に置き換えます。

```bash
duck select user@robot-host
duck id
duck bench myduck --live
```

`select` で接続先を保存し、`id` で確認します。`bench` は [05](05-sil.md) で試した C++ を ARM64 用にビルドし、SSH で一時転送します。SHA-256 を検証してから機体上で実行し、終了時に一時ファイルを削除します。コマンドが終わるまで接続を維持します。起動登録は残りません。`--live` で PC の Lichtblick を開き、実機からの配信を観測します。

`--live` の有無にかかわらず、`workspace/microduck/results/sessions/myduck/bench-日時/` に次のファイルを保存します。

| 名前 | 内容 |
|---|---|
| `recording/` | この機体の配信を記録した MCAP |
| `report.json` | 成否、実行ファイルの SHA-256、機体の名前空間、トピックごとの件数 |
| `app.log` | 機体上のアプリの出力 |

機体からのデータを 1 件も記録できなかった場合は、アプリが正常に終わっても失敗になります。記録は起動後に接続してから始まるため、最初の約 0.1 秒分は含まれないことがあります。

## 常駐アプリの起動管理

同じ機体で `systemctl --user` が使えることを確認します。ログインせず機体起動時から自動起動させるには、対象のユーザーで linger が有効であることも必要です。

```bash
duck project deploy myduck
duck project installed
duck project status myduck
duck project logs myduck --lines 30
```

`deploy` は常駐用にビルドして機体に転送します。**初回登録の直後と、次回のユーザーサービス起動時にアプリが実行されます。** 更新時は動作状態と自動起動設定を引き継ぎます。別名のプロジェクトも同じ方法で登録できます。`project list` は PC 側のソース一覧、`project installed` は実行先の登録一覧です。転送を検査するには `duck project check myduck` を使います。

| 目的 | 端末で実行 |
|---|---|
| 停止・起動 | `duck project stop myduck`、`duck project start myduck` |
| プロセスを再起動 | `duck project restart myduck` |
| 次回の自動起動を無効化・有効化 | `duck project disable myduck`、`duck project enable myduck` |
| 自動起動を無効にして今すぐ停止 | `duck project disable myduck --now` |
| 自動起動を有効にして今すぐ起動 | `duck project enable myduck --now` |
| 停止して登録とアプリを撤去 | `duck project remove myduck` |

### duck_bridge で純正 robotd を ROS 2 につなぐ

自作アプリがなくても、duck_bridge を機体に常駐させれば、純正 robotd の状態を表示・記録でき、ROS 2 ノードから歩かせることもできます。純正 Debian 13 と Yocto の両方で同じプログラムが動きます。

```bash
duck bridge deploy user@robot-host
duck bridge status
duck bridge logs -n 50
duck bridge stop
duck bridge start
duck bridge remove
```

`deploy` はビルド、転送、SHA-256 の照合、機体上での自己診断を行い、systemd のユーザーサービス `microduck-bridge.service` として起動します。機体の glibc は 2.38 以上が必要です。SSH ユーザーが `/run/robotd.sock` を開けない場合は、表示される `usermod -aG` を機体で実行して、ログインし直してください。起動時から動かすには、機体で `sudo loginctl enable-linger ユーザー名` を実行します。

配信と指令の名前は `/duck_機体ID/microduck/…` です。サンプルアプリ（Yocto の lwrcl 版）も `imu`、`joint_states`、`base_pose`、`tf` を配信するので、同時に動かすとこの 4 つは配信元が 2 つになります。表示が揺れる場合は、どちらか一方を止めてください。トピックの一覧は [Technical 03](../../Technical/Microduck/03-robotd-internals.md#05zenoh-に接続する二つの経路) にあります。

### duck_bridge の安全動作

- robotd を自分から有効化しません。歩かせる前に、純正の操作か `microduck/cmd_enable` で有効にします。
- `microduck/cmd_vel` が 300 ms 届かないと、速度 0 を 1 回送ります。robotd 自身も 500 ms で止めます。
- 停止、再起動、削除のときは、終了前に速度 0 を送ります。
- 持ち上げ、転倒、脱力の間は速度を転送せず、`microduck/status` の `motion_blocked` に理由を出します。
- 速度は vx ±0.4 m/s、vy ±0.3 m/s、旋回 ±1.0 rad/s に制限し、NaN を含む指令は捨てます。
- 速度の送り元は一度に一つです。`cmd_vel` と `sdk/cmd_vel` が同時に来ると、後から来た方を拒否します。

初めて歩かせるときは、機体を持ち上げられる状態で、低い速度から試してください。

### 動作中の機体を表示・記録する

常駐アプリか duck_bridge を起動したまま、開発コンテナの端末で実行します。

```bash
duck live
duck record --seconds 30
duck record --live
```

`live` は Lichtblick を開きます。`record` は機体の `/duck_` で始まる配信を MCAP に保存し、`--live` を付けると画面も開きます。`--seconds` を省略すると Ctrl+C まで続きます。終了しても機体のアプリは止まりません。別の機体は `duck live user@robot-host` のように指定します。

この PC から `duck project deploy` と `duck bridge deploy` で登録した接続先を使います。別の PC から登録した機体では、この PC からも一度 `deploy` を実行してください。表示やデータの受信ができない場合は失敗として終了します。

### SIM と実機のコマンド対応

| 目的 | SIM | 実機 |
|---|---|---|
| ビルド | `duck project build 名前 --sim` | `duck project build 名前 --yocto` |
| 1 回だけ実行して記録 | `duck sim 名前 --live` | `duck bench 名前 --live` |
| 常駐登録 | `duck project deploy 名前 --sim` | `duck project deploy 名前` |
| 状態 | `duck project status 名前 --sim` | `duck project status 名前` |
| 照合 | `duck project check 名前 --sim` | `duck project check 名前` |
| ログ | `duck project logs 名前 --sim` | `duck project logs 名前` |
| 表示 | `duck live --sim` | `duck live` |
| 記録 | `duck record --sim` | `duck record` |
| ROS 2 ブリッジ | `duck bridge status --sim` | `duck bridge deploy`、`duck bridge status` |

### 機体とアプリを分けて診断する

`duck project status myduck` は指定したアプリの状態、`duck project logs myduck` はそのアプリのログです。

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

### PC でトピックを観測する

```bash
duck node list
duck topic list -t
```

一覧で `/duck_` から始まる機体の名前空間を確認し、以下の例の `0123456789ab` を実際の値に置き換えます。

```bash
duck topic echo /duck_0123456789ab/microduck/sdk/state --once
duck topic echo /duck_0123456789ab/diagnostics --once
```

標準テンプレートは機体ごとに `microduck/sdk/state` を配信し、`microduck/sdk/cmd_vel` を購読します。同じ機体で複数アプリを起動する場合は `src/transport.cpp` で配信者と購読者の役割を分けてください。ROS 2 は既定ドメインを使います。`duck select` は SSH の接続先を選択します。ネットワーク探索は別の機体も対象です。

標準の ROS 2 CLI を使う場合は、開発コンテナの新しい Bash で次を実行します。

```bash
source /sdk/tools/peer-ros2.bash duck
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
```

開発 PC は登録・実行時に保存した接続先へ TCP で直接接続します。機体側は `wl` で始まる無線インターフェースに IPv4 アドレスが必要です。[診断の見方](../diagnostics.md) を参照してください。試験が終わったら、常駐が不要なアプリを `duck project remove myduck` で撤去します。

## 純正 OS で学習済みポリシーを動かす

以下のコマンドも開発コンテナで実行します。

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
/sdk/observe robotd "$target"
```

`Connected to` と表示され、関節と IMU の値が更新されていれば、観測できています。次の節に進む前に、機体の周囲と足元を空け、純正の停止操作ができる状態にしておきます。ほかの操作者が同時に指令を送らないようにもしてください。

## 3　実行する

**注意｜次のコマンドを実行すると機体が動きます。** 端末 B でも target と run を設定します。機体が歩行できる姿勢になっていることと、robotd が有効になっていることを確かめてから実行してください。

```bash
duck learn real "$run" --host "$target" --drive
```

アプリは最初の 7 秒間は速度ゼロを送り、その後、最大で約 5 秒間、前方 20 cm を目標にします。足が滑った場合は、位置の推定に誤差が出ます。機体が実際に止まったのを見届けてから、端末 A で Ctrl+C を押します。記録は `workspace/microduck/results/recordings/robotd-hardware-日時/` に残ります。

## Yocto と Zenoh を使う場合

robotd と LWRCL が入った Yocto 機では、配布と実行のコマンドに `--target yocto` を付けます。さらに、観測には `--zenoh` を、実行には `--router tcp/127.0.0.1:7447` を追加します。この場合は、純正 OS で観測できる状態に加えて、モデルの出力も購読できます。

[次へ　07　MCAP の再生と比較](07-review.md)

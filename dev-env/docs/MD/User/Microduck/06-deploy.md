# 06　Microduck｜実機へ配布して観測する

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。

**配布・観測は Wi-Fi のみで行えます。USB は不要です。** [01 の手順 4](01-drive.md) で確認した接続先を使います。まず純正 OS と robotd の組み合わせで試します。SSH 公開鍵でログインでき、接続先のホスト鍵を確認して登録済みであることが前提です。PC の既定の鍵は `~/.ssh/id_ed25519` です。別の鍵なら `MICRODUCK_KEY` で指定します。

## 1　配布する

`user@robot-host` を実際の SSH 接続先に、実験名を 05 と同じ値に変えます。

```bash
target=user@robot-host
run=microduck-mujoco-01
./sdk/learn deploy microduck "$run" --host "$target"
```

転送後に SHA-256 と robotd ソケットを確認します。`Ready` が出たら次に進みます。接続できない場合は、まず SSH 接続と機体の `/run/robotd.sock` へのアクセス権を確認します。

## 2　先に観測を開始する

端末 A で実行します。機体から状態を受け取り、PC で Lichtblick と記録を開始します。

```bash
./sdk/observe robotd "$target"
```

`Connected to` が出て、関節と IMU が更新されることを確認します。機体の周囲と足元を空け、純正の停止操作ができる状態にします。他の操作者が同時に指令を送らないようにします。

## 3　実行する

端末 B でも target と run を設定します。歩行可能な姿勢と robotd の有効状態を確認してから実行します。**この操作で機体が動きます。**

```bash
./sdk/learn real microduck "$run" --host "$target" --drive
```

アプリは最初の 7 秒間は速度ゼロを送り、その後最大約 5 秒、前方 20 cm を目標にします。足が滑った場合は位置推定に誤差が出ます。実際の停止を確認し、端末 A で Ctrl+C を押します。記録先は `dev-env/artifacts/robotd-hardware-日時/` です。

## Yocto と Zenoh を使う場合

robotd と LWRCL が入った Yocto 機では配布と実行に `--target yocto` を付けます。観測に `--zenoh`、実行に `--router tcp/127.0.0.1:7447` を追加します。純正 OS で観測できる状態に加え、モデルの出力も購読できます。

[次へ　07　記録を比較する](07-review.md)

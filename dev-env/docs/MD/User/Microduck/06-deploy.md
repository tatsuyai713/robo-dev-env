# 06　実機への配布と観測（Microduck）

コマンドはホスト PC の端末で、リポジトリ直下から実行します。

配布と観測は Wi-Fi だけで行えるので、USB は使いません。接続先は、[01 の手順 4](01-drive.md) で確かめたものです。最初は、純正 OS と robotd の組み合わせで試します。SSH 公開鍵でログインできること、接続先のホスト鍵を確認して登録を済ませてあることが前提です。PC 側は、既定では `~/.ssh/id_ed25519` の鍵を使います。別の鍵を使う場合は `MICRODUCK_KEY` で指定してください。

## 1　配布する

`user@robot-host` を実際の SSH 接続先に、実験名を 05 と同じ値に書き換えてから実行します。

```bash
target=user@robot-host
run=microduck-mujoco-01
./sdk/learn deploy microduck "$run" --host "$target"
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
./sdk/learn real microduck "$run" --host "$target" --drive
```

アプリは最初の 7 秒間は速度ゼロを送り、その後、最大で約 5 秒間、前方 20 cm を目標にします。足が滑った場合は、位置の推定に誤差が出ます。機体が実際に止まったのを見届けてから、端末 A で Ctrl+C を押します。記録は `dev-env/artifacts/robotd-hardware-日時/` に残ります。

## Yocto と Zenoh を使う場合

robotd と LWRCL が入った Yocto 機では、配布と実行のコマンドに `--target yocto` を付けます。さらに、観測には `--zenoh` を、実行には `--router tcp/127.0.0.1:7447` を追加します。この場合は、純正 OS で観測できる状態に加えて、モデルの出力も購読できます。

[次へ　07　MCAP の再生と比較](07-review.md)

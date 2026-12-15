# 07　Microduck｜MCAP を再生して比較する

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。

## サンプルで操作を覚える

```bash
./sdk/observe replay samples/microduck/robotd-walk-forward.mcap --open
```

MCAP Navigator 左側の SELECTED でファイル名を確認します。下部の ▶ で再生し、Ⅱ で止めます。時間軸をドラッグして、動き始めと停止直前の値を読みます。

関節の左右差と IMU の角速度を見ます。歩き始めの時刻をそろえてから、姿勢の変化を比較します。純正 OS の場合、モデル内部の速度出力は記録されません。

## 自分の記録に切り替える

左上の Refresh を押し、**bags → recordings** を開きます。記録が終わってから `_0.mcap` を選びます。表示されない場合は、記録先に metadata.yaml と MCAP の両方があるか確認します。

| 記録 | dev-env/artifacts 以下の場所 |
|---|---|
| 学習後の SIL | `robotd-sil-日時` |
| 実機 | `robotd-hardware-日時` |

## 2 回分の差を数値で調べる

まず同梱データで試します。次に、A と B を上表の実際のフォルダに変更します。複数の MCAP に分割された場合はファイルを指定します。

```bash
A=samples/microduck/robotd-walk-forward.mcap
B=samples/microduck/walk-forward.mcap
./sdk/observe compare "$A" "$B"
./sdk/observe compare "$A" "$B" --json > comparison.json
```

B−A は全記録区間の差です。計測時間と受信周期を先に確認します。欠測はゼロとして扱わず、停止時刻と指令値を画面でも見直します。再学習時には元の実験を残し、新しい名前を使います。

**終了**　計測を停止してファイルの保存を確認し、`./dev-env/scripts/run-dev stop` を実行します。

[この機種の目次に戻る](00-start.md)

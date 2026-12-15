# 08　RoboMaster-S1｜MCAP を再生して比較する

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

## 02 の仮想機体の結果を開く

[02](02-project.md) で `s1 mycontroller run --sim --live` が終了したら、desktop に接続した VS Code のエクスプローラーで **artifacts → s1-sim → mycontroller → sil-日時 → report.json** を開きます。実行ごとに別のフォルダができます。比較するときは日時を確認します。機体の接続は不要です。

## ホストの端末で記録を再生する

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。KDE の `/workspace` の端末ではありません。KDE で機体登録した後は PC 本体の端末に戻ってください。

## サンプルで操作を覚える

```bash
./sdk/observe replay samples/s1/tour.mcap --open
```

MCAP Navigator 左側の SELECTED でファイル名を確認します。下部の ▶ で再生し、Ⅱ で止めます。時間軸をドラッグして、動き始めと停止直前の値を読みます。

Wheels の四輪速度、Image の映像、IMU の順に確認します。機体内推論だけを試した場合、実機の移動量はゼロに近くなります。速度候補と観測周期を比較します。

## 自分の記録に切り替える

左上の Refresh を押し、**bags → recordings** を開きます。記録が終わってから `_0.mcap` を選びます。表示されない場合は、記録先に metadata.yaml と MCAP の両方があるか確認します。

| 記録 | dev-env/artifacts 以下の場所 |
|---|---|
| 02 の推論アプリの SIM | `s1-sim/mycontroller/sil-日時/recording` |
| 06 のホストでの SIL | `s1-training/実験名/sil-日時/recording` |
| 09 の往復試験 | `s1-shuttle/実験名/sim-日時/recording` または `bench-日時/recording` |
| 実機 | `s1-training/実験名/real-日時/recording` |

## 2 回分の差を数値で調べる

まず同梱データで試します。次に、A と B を上表の実際のフォルダに変更します。複数の MCAP に分割された場合はファイルを指定します。

```bash
A=samples/s1/tour.mcap
B=samples/s1/forward.mcap
./sdk/observe compare "$A" "$B"
./sdk/observe compare "$A" "$B" --json > comparison.json
```

B−A は全記録区間の差です。計測時間と受信周期を先に確認します。欠測はゼロとして扱わず、停止時刻と指令値を画面でも見直します。再学習時には元の実験を残し、新しい名前を使います。

**終了**　計測を停止してファイルの保存を確認し、`./dev-env/scripts/run-dev stop` を実行します。

[この機種の目次に戻る](00-start.md)

[次へ　09　車輪を浮かせて往復を試す](09-shuttle.md)

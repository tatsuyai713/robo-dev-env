# 06　RoboMaster S1｜SIL で動きと記録を確かめる

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

**02 の mycontroller を試す場合**　[02 の推論プロジェクト](02-project.md) を作成済みなら、VS Code の desktop 接続済みターミナルで次の 3 行を実行し、[08](08-review.md) に進みます。USB と実機は不要です。

```bash
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

## 03・04 の実験をホストで検証する場合

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。KDE の `/workspace` の端末ではありません。KDE で機体登録した後は PC 本体の端末に戻ってください。

ここでは 05 の自作コードを PC 上で走らせます。01 のデモが終了していることを確認します。別の端末で作業するときは、先に実験名を設定し直します。

```bash
run=s1-mujoco-01
dir=dev-env/artifacts/s1-training/$run
./dev-env/scripts/run-dev gui
./sdk/learn sil s1 "$run" --live
```

## Lichtblick で確認する順番

1. PC 用 rclcpp ノードを自動試験し、次に機体用と同じ Zenoh-Pico 実装の試験をライブ表示します。各試験は別の MCAP に保存されます。
2. 前 20 cm、左 10 cm の目標に向かって四輪が回ります。途中で位置データを止め、指令がゼロに戻ることを検証します。
3. `/rl/distance` が 0.05 m 以下になり、停止したことを確認します。映像は H.264 を ffmpeg_image_transport で復号しています。

```bash
cat "$dir/lwrcl.json" "$dir/sil.json"
```

両方の `reached` と `stale_odom_zero` が true であることを確認します。各 JSON の session に対応する `$dir/sil-日時/recording/` が保存先です。

## 実機用バイナリだけを作る

```bash
./sdk/learn cross s1 "$run"
```

実機への送信はまだ行いません。Android 4.4 向けの ARMv7 版を作ります。 ソースや重みを変えたら SIL からやり直します。実機がなければ 08 へ進みます。

---

実機があれば [07　実機へ配布して観測する](07-deploy.md)、PC だけなら [08　記録を比較する](08-review.md) に進みます。

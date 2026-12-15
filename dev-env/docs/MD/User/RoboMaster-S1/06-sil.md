# 06　SIL での動作確認（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[02 の推論プロジェクト](02-project.md) を作成済みで、その mycontroller を試したい場合は、desktop に接続した VS Code のターミナルで次の 3 行を実行し、[08](08-review.md) に進んでください。USB も実機も要りません。

```bash
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

## 03・04 の実験をホストで検証する場合

コマンドはホスト PC の端末で、リポジトリ直下（`sdk/` と `dev-env/` がある場所）から実行します。

ここでは、05 で作ったコードを PC 上で走らせます。始める前に、01 のデモが終了していることを確かめてください。別の端末で作業する場合は、先に実験名を設定し直します。

```bash
run=s1-mujoco-01
dir=dev-env/artifacts/s1-training/$run
./dev-env/scripts/run-dev gui
./sdk/learn sil s1 "$run" --live
```

## Lichtblick で確認する順番

1. コマンドは、最初に PC 用の rclcpp ノードを自動で試験し、次に機体用と同じ Zenoh-Pico 実装の試験をライブ表示します。それぞれの試験は、別の MCAP に保存されます。
2. 前 20 cm、左 10 cm の目標に向かって、四輪が回ります。試験の途中では位置データをわざと止め、指令がゼロに戻ることを検証しています。
3. `/rl/distance` が 0.05 m 以下になり、仮想機体が停止するところまで見届けます。映像は、H.264 を ffmpeg_image_transport で復号したものです。

```bash
cat "$dir/lwrcl.json" "$dir/sil.json"
```

両方のファイルで `reached` と `stale_odom_zero` が true になっていれば成功です。記録は、各 JSON の session に対応する `$dir/sil-日時/recording/` に保存されています。

## 実機用バイナリだけを作る

```bash
./sdk/learn cross s1 "$run"
```

このコマンドは Android 4.4 向けの ARMv7 版を作るだけで、実機への送信はまだ行いません。ソースや重みを変えたときは、SIL からやり直してください。実機がなければ 08 へ進みます。

---

実機があれば [07　実機への配布と観測](07-deploy.md)、PC だけなら [08　MCAP の再生と比較](08-review.md) に進みます。

# 06　SIL での動作確認（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[05](05-application.md) の推論プロジェクトを開発コンテナで試します。[02](02-project.md) で作ったプロジェクトを使う場合は `controller01` を `mycontroller` に読み替えます。実機は不要です。

## SIM で実行する

```bash
s1 sim controller01 --live
```

この 1 行で、PC 用にコンパイルし、SIM に一時配置して実行します。試験終了後に実行用のコピーを撤去します。コンパイルだけを確認する場合は `s1 project build controller01 --sim` を使います。別途、起動を継続したい場合は [02 の登録手順](02-project.md) を使います。

## 結果を確認する

Lichtblick で `/sim/odom`、`/sim/rl/goal`、`/sim/rl/cmd_vel` と [診断](../diagnostics.md) を確認します。目標に近づくにつれて出力がどう変わるか、停止時にゼロに戻るかを見ます。

実行ごとに `/robo-dev-env/workspace/s1/results/sessions/controller01/sil-日時/` が作られます。`report.json` で試験結果を確認し、`recording/` の記録を [08](08-review.md) で比較します。

## 常駐アプリの SIM を観測する

[02 の登録手順](02-project.md) に沿って、開発デスクトップの端末でアプリを登録し、監視付きで起動します。起動中はこの端末を開いたままにします。記録の準備と 30 秒の録画に時間を取れるよう、ここでは 120 秒後に自動停止させます。

```bash
s1 project deploy controller01 --sim
s1 project start controller01 --supervised --seconds 120 --sim
```

別の端末で、起動を確認してから記録を始めます。`--live` で Lichtblick も開くので、記録中に下の手順で別の端末から目標点を送ると、入力と推論結果を一緒に保存できます。

```bash
s1 project status controller01 --sim
s1 project check controller01 --sim
s1 project logs controller01 -n 30 --sim
s1 record --sim --seconds 30 --live
```

表示だけを試すときは `s1 live --sim` を使います。記録を保存したら、起動した端末で Ctrl+C を押すか自動停止を待ち、`s1 project remove controller01 --sim` で登録を解除します。

**常駐の SIM では controller01 の車体は動きません。** controller01 の出力は `velocity`（`/rl/cmd_vel`）だけです。`s1 sim` の目標到達試験では、試験側のプログラムがこの出力を受け取って仮想機体を動かします。常駐の SIM には、このトピックを受け取って車輪を回すものがありません（実機も同じです）。そのため、ここで確かめられるのは、アプリが起動して目標点を受け取り、`/sim/rl/cmd_vel` に速度を出すところまでです。車体が動いて目標に近づく様子は、上の `s1 sim controller01 --live` で見ます。

常駐の SIM や実機で車体を動かすには、出力を `cmd_vel`（`/cmd_vel`）にしたアプリを、監視付き（`--supervised`）で起動します。普通の `start --sim` で起動したアプリの速度指令は拒否され、車体は動きません（[02](02-project.md)）。

`s1 sim` と違い、常駐の SIM では目標点を誰も配信しません。推論アプリは目標を受け取るまで速度を出しません。別の端末で目標点（odom 座標系、m）を配信し、出力を確かめます。記録に残すときは、記録用の端末に「Ctrl+C で保存します」と表示されてから送ります。

```bash
s1 topic list --sim
ros2 topic pub --once /sim/rl/goal geometry_msgs/msg/Point "{x: 0.2, y: 0.1, z: 0.0}"
s1 topic echo /sim/rl/cmd_vel --sim
```

`s1 topic list --sim` は SIM のトピック一覧です（`--sim` を付けないと実機の一覧になります）。`s1 topic echo` は Ctrl+C で終わります。`ros2 topic pub` が届かないときは、同じ端末で `export RMW_IMPLEMENTATION=rmw_zenoh_cpp` と `unset ROS_DOMAIN_ID` を実行してから、もう一度送ります（常駐の SIM と同じ設定）。

**サービス**　アプリが `create_service` で作ったサービスは、`ros2 service list` で一覧し、`ros2 service call /sim/local/… 型` で呼べます（ROS 2 の rclcpp や rclpy のノードとの間でも、どちら向きでも呼べます）。

`check` は配置済みのファイルを、配置時に記録した SHA-256 と照合します。`logs` はアプリの出力の末尾を表示します。`live` は Lichtblick を開き、`record` は MCAP を保存します。どちらも Ctrl+C で終わり、アプリと仮想機体は止まりません。

`s1 live --sim` は、常駐の SIM のときも `s1 sim --live` と同じ S1 用の中継（カメラの型 `foxglove_msgs/msg/CompressedVideo` を知っている s1-foxglove）を起動し、右上のカメラの画面（`/sim/camera/image_color`、H.264、約 30 Hz）に SIM のカメラの映像を出します。中継の出力は `dev-env/artifacts/s1-lichtblick/shared-view.log` に保存します。カメラの画像は、見ている人（Lichtblick や記録）がいるときだけ作られます。開いた直後は、次のキーフレームが届くまで（最大 1 秒）黒いことがあります。`/sim/camera/image_raw`（nv12）は Lichtblick の画像パネルでは表示できない形式なので、カメラの画面には `image_color` を使います。

**Lichtblick のウィンドウ**　S1 の画面は 1 つだけです。`s1 sim --live` は前の S1 の画面を閉じてから新しい画面を開き、`s1 live --sim` は開いている S1 の画面があればそれを前面に出して使います。`s1 sim --live` が終わっても画面は閉じません（最後の状態が残り、「接続が切れた」表示になります）。次の `s1 sim --live` で置き換わるか、ウィンドウの × で閉じます。`s1 sim` を `--live` 付きで実行中の場合は、常駐アプリではなくその試験が対象になります。Microduck の SIM も同じ `/sim` の名前空間を使うので、Microduck の SIM を動かしていると記録に Microduck のトピックが混ざります。記録する前に Microduck の SIM を終えてください（`s1 record --sim` と `s1 sim` は、Microduck の SIM を見つけると警告を表示します）。

## 実機向けにビルドする

```bash
s1 project build controller01
```

Android API 19、ARMv7 用の実行ファイルとライブラリを作成します。ビルドだけでは機体に転送されません。

[次へ　07　実機への配布と観測](07-deploy.md)

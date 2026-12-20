# 07　MCAP の再生と比較（Microduck）

[第 16 章　純正 SIM のライブ表示・MCAP と実機での試験・復帰](16-stock-operation.md)

コマンドはホスト PC の端末で、リポジトリ直下から実行します。

## サンプル記録の再生

```bash
./sdk/observe replay samples/microduck/robotd-walk-forward.mcap --open
```

MCAP Navigator が開いたら、左側の SELECTED に出ているファイル名を見て、サンプルが選ばれていることを確かめます。下部の ▶ で再生し、Ⅱ で止めます。時間軸をドラッグして、動き始めと停止直前の値を読んでみてください。

ここで見るのは、関節の左右差と IMU の角速度です。姿勢の変化を比べるときは、先に歩き始めの時刻をそろえます。なお、純正 OS の場合、モデル内部の速度出力は記録されません。

## 保存した記録の再生

左上の Refresh を押し、**bags → workspace → microduck → results** を開き、下の表の場所へ進みます。`_0.mcap` を選ぶのは、記録が終わってからにしてください。一覧に出てこない場合は、記録先に metadata.yaml と MCAP の両方があるかを調べます。

| 記録 | workspace/microduck/results 以下の場所 |
|---|---|
| `duck sim`（SIL） | `recordings/robotd-sil-日時`（目標の判定は隣の `recordings/robotd-sil-日時.goal.json`） |
| 純正 OS の実機 | `recordings/robotd-hardware-日時` |
| `duck record`、`duck record --sim` | `recordings/microduck-observe-日時` |

`duck sim` と `duck record --sim` は、PC の `/sim` の名前空間の全部のトピックを記録します。アプリが自分で作ったトピック（`/sim/local/…` など）も入ります（S1 の SIM のカメラ画像だけは入れません）。記録の名前の日時は PC の時刻です。S1 の SIM も同じ `/sim` を使うので、S1 の SIM を同時に動かしていると、記録に `/sim/diagnostics` の中の `robomaster_driver` など S1 のトピックが混ざります。記録する前に S1 の SIM を終えてください（`duck sim` と `duck record --sim` は、S1 の SIM を見つけると警告を表示します）。

### 記録に入る duck_bridge のトピック

| トピック（microduck/ 以下） | 何を見るか |
|---|---|
| `cmd_vel` と `cmd_vel_applied` | 送った速度と、robotd が実際に使った速度の差 |
| `status` | policy、fallen、picked_up、limited_by、motion_blocked。指令が効かなかった理由 |
| `odom`、`joint_states`、`joint_targets` | 進んだ距離、関節の実測と目標、effort の電流 |
| `battery` | 1 秒ごとの電圧と残量 |

SIM の記録は、仮想機体の 1 周期（20 ms）ごとに `robot_state` が 1 件ずつ入ります。件数が周期数より少ない場合は、記録の開始が遅れたか、通信が途切れています。

## 2 回分の差を数値で調べる

最初は同梱データのまま試し、そのあとで A と B を上の表にある実際のフォルダに書き換えます。記録が複数の MCAP に分かれている場合は、ファイルを指定してください。

```bash
A=samples/microduck/robotd-walk-forward.mcap
B=samples/microduck/walk-forward.mcap
./sdk/observe compare "$A" "$B"
./sdk/observe compare "$A" "$B" --json > comparison.json
```

出力の B−A は、記録の全区間を通した差です。差を読む前に、まず計測時間と受信周期を見ます。欠測はゼロとして扱わず、停止時刻と指令値は画面でも見直してください。再学習するときは、元の実験を残したまま、新しい名前を使います。

作業を終えるときは、計測を止めてファイルが保存されたことを確かめてから、`./dev-env/scripts/run-dev stop` を実行します。

[この機種の目次に戻る](00-start.md)

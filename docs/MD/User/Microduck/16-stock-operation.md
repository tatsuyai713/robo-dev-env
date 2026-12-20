# 16　純正 SIM で検証した ONNX を実機に移し、歩行を記録する

[第 15 章](15-stock-compatibility.md) で学習した起立・歩行一体型を使います。同じ ONNX を純正 `robotd` の `sitstand` と `walk` に渡します。サーボは純正 `robotd` が管理し、SDK の `duck_bridge` が状態を配信します。SDK のサーボバスの書き込み制限を変更する操作はありません。

**手順 1〜3 は PC だけで完結します。手順 4 以降は実機を扱います。** この手順で確認した範囲は、純正 SIM での歩行・ライブ受信・MCAP 再生と、疑似機体での転送・適用・復帰です。実機での歩行は未検証です。特に第 15 章のモデルは BAM モーターを有効にした単体試験で転倒しています。原因を解消して機体の可動域、電流、姿勢、停止手段を確認するまで、床上での自由歩行に進まないでください。

## 1　モデルを確認する

開発環境の端末 A で実行します。以降の例では同じ端末の変数を使います。モデルを作ったときの名前に合わせて `NAME` を変更してください。

```bash
cd /robo-dev-env
export PATH="$PWD/sdk:$PATH"
NAME=my_stock_motion
MODEL="$PWD/workspace/microduck/results/training/$NAME/joint_policy.onnx"
duck stock check "$MODEL"
sha256sum "$MODEL"
```

第 15 章の一体型は `family=mouth-v1`、`obs=65`、`actions=15`、`recurrent=false` です。表示された SHA-256 は試験するファイルの識別に使います。形状検査だけでは、姿勢の切り替え方や速度範囲が正しいかは判断できません。

| 作ったモデル | SIM での登録方法 | 実機で変更するスロット |
|---|---|---|
| 第 15 章の一体型 | `--also-sitstand` | `walk` と `sitstand` |
| 第 15 章の歩行専用、または第 8 章の歩行モデル | `--slot walk` | `walk` のみ |
| 第 15 章の起立段階 | `MODEL` の末尾を `rise.onnx` に変更し、`--slot sitstand --vx 0` | `sitstand` のみ |

第 8 章で `duck stock export walk01` を実行した場合は、`NAME=walk01` と `MODEL="$PWD/workspace/microduck/results/stock/$NAME/$NAME.onnx"` を使います。第 14 章の周期型をそのまま一体型として登録しないでください。純正の起立から歩行への切り替えで、再帰状態がリセットされることがあります。

## 2　純正 SIM を起動し、リアルタイムで見る

```bash
duck stock sim "$NAME" --onnx "$MODEL" --also-sitstand --vx .10 --seconds 18 --live
```

`--live` で KDE に Lichtblick が開きます。端末にも毎秒、動作段階、適用中の前進指令、胴体の位置・高さ、転倒状態が出ます。`?` は値が未受信のときに表示されます。起動から約 7 秒後に前進指令が始まります。試験中に別の操縦アプリから指令を送らないでください。

- 通常の `duck sim` と同じ設定を使えます。`duck config set sim.live true` で既定の表示を有効にし、`duck config reset sim.live` で戻します。
- `--no-live` はビューアを開きません。端末表示と MCAP 記録は続きます。実行中に端末 B で `duck live --sim` を実行すると途中から表示できます。
- 同じ SIM に `duck record --sim` を重ねる必要はありません。終了後は端末に MCAP ファイル、再生コマンド、判定 JSON の場所が出ます。

Lichtblick の **Topics** で `/sim/microduck/` を探します。実機では `/duck_機体識別子/microduck/` の下にある同じ名前を探します。実際の名前空間は Topics で確認します。

| 見たいこと | トピックの末尾 | 見方 |
|---|---|---|
| 起立への切り替えと転倒 | `robot_state` | Raw Messages で JSON 内の `policy` と `safety.fallen` を確認。座位 `sit`、起立 `rise`、歩行 `walk` の順を追う |
| 関節の追従 | `joint_states` と `joint_targets` | 両方の `name` で同じ関節を特定し、Plot で `position` を重ねる。まず左右の膝と足首を確認 |
| ぐらつき | `imu` | Plot で `angular_velocity.x` と `angular_velocity.y` を表示。姿勢変化の時刻を関節グラフと比較 |
| 指令と移動 | `cmd_vel_applied`、`odom` | 適用された前進速度と推定位置を比較。SIM は `cmd_vel` と `ground_truth` でも確認。実機に物理エンジンの真値はありません |
| 機体の状態 | `status`、`battery` | 操縦できる状態か、異常通知や電圧の変化がないか確認 |

## 3　MCAP を再生し、実機に進めるか判断する

試験後に表示される「記録」の JSON パスを貼り付けます。下の `read` で入力を待っている間に、パスだけを貼り付けて Enter を押します。

```bash
read -r -p '判定 JSON のパス > ' REPORT
python3 -m json.tool "$REPORT"
MCAP=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["mcap"])' "$REPORT")
./sdk/observe replay "$MCAP" --open
```

MCAP Navigator でファイル名を確認し、▶ で再生します。座位保持の最後、起立直後、最初の一歩で一時停止し、目標角と実測角、胴体の傾きを見比べます。詳細は [第 7 章](07-review.md) にあります。

| JSON で確認する値 | 確認条件 |
|---|---|
| `accepted`、`session_exit` | `true`、`0`。一体型では `loaded_lines` に同じモデルが 2 回現れる |
| `recording_ok`、`missing_topics`、`motion.topics` | `true`、空配列。必要なトピックの件数と測定時間が妥当 |
| `motion.policy_samples`、`motion.phases` | 目的の段階が実際に動き、起立で胴体が上昇し、立位が続く |
| `motion.fallen_samples`、`motion.stayed_up` | `0`、`true`。一度でも転倒した場合は中止 |
| `motion.walked_dx_m`、`motion.truth_dy_m` | 歩行指令中の前進量と全区間の横ずれが用途と試験場所に収まる |

第 15 章の一体型の試験例では、18 秒、17 トピック、10,713 件を記録しました。前進指令中は 1.012 m 前進し、全区間の横ずれは 0.236 m でした。ログ上の転倒は 0 件です。これは特定条件の測定例です。開始姿勢や摩擦、遅延を変えた試験と、通信断時の停止確認も行ってください。

MCAP は `workspace/microduck/results/recordings/robotd-sil-日時/`、`--onnx` を使った試験の判定 JSON とログは `dev-env/artifacts/duck-stock/試験名-日時/` にあります。別のモデルで試験した JSON を流用しないでください。

## 4　実機の接続と復帰先を確認する

機体を支持台で支え、サーボの可動範囲から手やケーブルを離します。純正ゲームパッドで停止操作ができることを純正モデルで事前に確認してください。別の自律アプリや操縦者が指令を出している間は試験しません。次は [SSH を設定済みの機体](01-drive.md) の例です。

```bash
ROBOT=microduck@robot-host
duck setup "$ROBOT"
duck id
duck status
duck policies "$ROBOT"
BEFORE="$PWD/workspace/microduck/results/before-$(date +%Y%m%d-%H%M%S).txt"
duck policies "$ROBOT" | tee "$BEFORE"
```

表示された接続先と `walk`、`sitstand` の元のパスを控え、元のファイルを残します。`reset` は出荷時のモデルに戻す操作です。すでに独自モデルを使っていた場合は、元のファイルを再適用します。

## 5　モニターを先に起動する

この PC から初めて接続する場合は、端末 A で機体にブリッジを配布します。すでにこの PC から配布して稼働中なら `status` で確認します。停止中の場合は `duck bridge start "$ROBOT"` で起動できます。PC からの速度指令を有効にする必要はありません。

```bash
duck bridge deploy "$ROBOT"
duck bridge status "$ROBOT"
```

別の端末 B で `duck id` の接続先が端末 A と一致することを確認します。次は終了するまで記録と表示を続けるコマンドです。

```bash
cd /robo-dev-env
export PATH="$PWD/sdk:$PATH"
duck id
duck record --live
```

表示だけなら `duck live`、時間を指定するなら `duck record --seconds 60 --live` を使います。実機側のトピックで IMU と関節の値が更新されていることを確認してください。実機での `duck record` は `workspace/microduck/results/recordings/microduck-observe-日時/` に保存します。**表示・記録を終了しても、実機は停止しません。**

## 6　SIM と同一の ONNX を転送し、適用する

端末 A で実行します。下の 2 行は一体型用です。歩行専用なら 1 行目のみ、起立専用なら 2 行目のみ実行します。

```bash
duck stock deploy "$NAME" "$ROBOT" --onnx "$MODEL" --from-sim "$REPORT" --slot walk
duck stock deploy "$NAME" "$ROBOT" --onnx "$MODEL" --from-sim "$REPORT" --slot sitstand
```

`--from-sim` は指定した判定 JSON と ONNX の SHA-256、試験スロット、読み込み、記録、転倒判定を照合します。転送後も機体側で SHA-256 を検証します。ここではファイルを置くだけです。実機の安全性、歩行距離や直進性は自動判定しません。

**適用で動作が変わります。** 機体を支え、操縦を停止し、姿勢と停止手段を確認した上で、各コマンドの末尾に表示された `ssh ... sudo robotctl policy load ...` を 1 行ずつ実行します。2 スロットは個別に反映されます。途中で失敗したら起動せず、手順 8 で戻します。適用後に `duck policies "$ROBOT"` で、両スロットが同じハッシュを含むファイルを指すことを確認します。[純正のモデル適用仕様](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/robot/cheatsheet.md#L328-L338)

## 7　純正ゲームパッドで起動・停止する

以下は [純正ゲームパッドの既定操作](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/robot/cheatsheet.md#L836-L842) に合わせています。ファームウェア、割り当て、現在の駆動状態が異なる場合は、機体に対応する手順を優先してください。

1. 支持した状態で、トルクが切れていて方策が停止していることを確認します。スティックは中立にします。最初の Start でトルクが入り、全関節が動きます。座位に近ければ座位、その他は基準姿勢に移ります。
2. 実測角が安定していることを確認してから、次の Start で方策を開始します。座位なら保持後に起立します。端末 B で `sit → rise → walk`、姿勢、関節追従を確認します。すでに立位の場合は起立を経ずに歩行方策が始まります。
3. 実機の支持試験と安全確認を通過した機体のみ、転倒防止措置を取った平坦で広い試験場所で前進を試します。方向キー左で移動モードにし、左スティックを少しずつ前へ倒します。指令上限を試験済みの範囲に設定できない場合は前進試験を中止します。第 15 章の前進試験は 0.10 m/s です。`duck teleop --level 1` は前進 0.20 m/s のため、この試験条件を超えます。
4. スティックを中立に戻し、速度指令が 0 に戻ることを確認します。駆動中の Start で方策を停止します。既定では Start の 1.5 秒長押しでも方策を停止し、モーターは姿勢を保持します。異常な振動、傾き、過熱、通信断があれば試験を中止します。画面や SSH だけに停止を依存しないでください。

## 8　保存、復帰、比較

機体を支えた状態で方策を止めてから、端末 B の記録を Ctrl+C で確定します。表示された再生コマンドで MCAP を開き、同じ段階の関節角・目標角・IMU を SIM と比較します。実機の odom は推定値です。

端末 A で `cat "$BEFORE"` を読みます。元が純正モデルだったスロットだけ、次のように戻します。

```bash
duck stock reset "$ROBOT" --slot sitstand
duck stock reset "$ROBOT" --slot walk
duck policies "$ROBOT"
```

元が独自モデルの場合は `duck shell` で機体に入り、控えたパスを使って `sudo robotctl policy load walk /元のファイル.onnx` のようにスロットごとに復帰させます。最後にパスが試験前と一致することを確認します。ブリッジを試験前に停止していた場合は、ほかのアプリが使っていないことを確認してから `duck bridge stop "$ROBOT"` で元に戻します。

## トラブル時の確認

- **画面が空**　SIM は `duck live --sim`、実機は `duck live` を使います。実機側は `duck bridge status`、`duck bridge logs` と `duck id` を確認します。
- **MCAP が開かない**　保存確定後に `metadata.yaml` と `_0.mcap` があるか確認し、端末の再生コマンドを使います。
- **転送前の照合に失敗**　判定 JSON の `policy_sha256`、`slot`、`also_sitstand`、`motion.policy_samples`、`missing_topics` を確認してください。モデルや試験内容が変わったら新しい SIM 記録を作ります。

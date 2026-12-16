# 05　SIL での動作確認（Microduck）

ブラウザで開いた開発デスクトップの端末を使います。実機への接続は不要です。

## 自作 C++ アプリを実機へ送る前に試す

学習を使わない場合もここから始められます。初回だけ次のコマンドでテンプレートをコピーします。作成済みの方は省略してください。

```bash
duck project new myduck
duck project info myduck
```

ホストの VS Code で Dev Container を開き、`/robo-dev-env/workspace/microduck/app/myduck/src/behavior.cpp` に処理を書きます。まずは初期状態で試します。`CMakeLists.txt` がビルド対象を決めます。

### 1 回だけ起動して観測する

```bash
duck sim myduck --engine mujoco --live
```

開発コンテナが C++ を PC 用にコンパイルし、仮想機体とアプリを起動します。`--engine mujoco` は物理エンジンを選び、`--live` は KDE 内で Lichtblick を開きます。標準のアプリは速度指令を送りません。端末の関節数や角速度の出力と、終了時の記録先を確認します。ソースの編集後は同じコマンドで再試験できます。常駐アプリとしては登録されません。

コンパイルだけを試すときは `duck project build myduck --sim` です。

### 常駐アプリとして登録する

別の SIM 試験が終了してから次を実行します。各行の `--sim` を省くと実機が対象になります。

```bash
duck project deploy myduck --sim
duck project installed --sim
duck project status myduck --sim
duck project logs myduck --sim --lines 30
duck project stop myduck --sim
duck project start myduck --sim
```

`deploy` は常駐用にビルドし、初回は自動起動を有効にして起動します。`installed` で登録一覧、`status` で対象の状態、`logs` で直近のログを確認します。`stop` はプロセスだけを停止し、`start` で再開できます。次章の [起動管理](06-deploy.md) の各コマンドも、末尾に `--sim` を付けて仮想機体に適用できます。

### 起動したまま表示・記録する

```bash
duck project check myduck --sim
duck live --sim
duck record --sim --seconds 30 --live
```

`check` は配置済みの実行ファイルを SHA-256 で照合します。`live` は Lichtblick を開き、`record` は MCAP を保存します。どちらも Ctrl+C で終わり、アプリと仮想機体は止まりません。`duck sim` の実行中にも使えます。実機では `--sim` を外します。[06 の対応表](06-deploy.md#sim-と実機のコマンド対応) を参照してください。

### ROS 2 ノードから仮想機体を動かす

仮想機体では duck_bridge が常に動き、robotd の状態を `/sim/microduck/…` に配信します。速度は `/sim/microduck/cmd_vel` に Twist を送ると robotd に渡ります。実機と同じ C++ のプログラムなので、ここで試した指令はそのまま実機でも通ります。

```bash
duck bridge status --sim
duck bridge logs --sim -n 20
```

| 送る先（/sim/ 以下） | 型 | robotd での動作 |
|---|---|---|
| `microduck/cmd_vel` | geometry_msgs/Twist | 歩行速度。vx ±0.4 m/s、vy ±0.3 m/s、旋回 ±1.0 rad/s に制限 |
| `microduck/cmd_head` | std_msgs/Float64MultiArray | 首と頭の目標 4 値 |
| `microduck/cmd_mouth` | std_msgs/Float32 | 口の開き 0〜1 |
| `microduck/cmd_skill` | std_msgs/String | robotd が持つスキル名。SIM では roulade、kick_left、kick_right |
| `microduck/cmd_enable` | std_msgs/Bool | 有効化と停止 |

`cmd_vel` が 300 ms 届かないと、duck_bridge が速度 0 を 1 回送ります。持ち上げ、転倒、脱力の間は速度を転送しません。状態と止められた理由は `/sim/microduck/status` の JSON で確認できます。SIL では 0.15 m/s 以下の前進指令ではほとんど進まず、0.20 m/s で歩きます。

`duck bridge stop --sim` で止め、`duck bridge start --sim` で再開します。自分で start した duck_bridge は、アプリがなくても仮想機体を動かし続けます。`duck bridge remove --sim` を実行すると、次に仮想機体を起動しても duck_bridge は起動しません。`duck bridge deploy --sim` で元に戻ります。

今回の登録を片付けるには `duck project remove myduck --sim` を実行します。SIM の全登録を初期化する場合に限り、次の 1 行目で対象を確認してから 2 行目を実行します。削除してよい場合だけ `Yes` と入力してください。

```bash
duck sim reset --dry-run
duck sim reset
```

実機のアプリ、PC 上のソース、学習結果は変更しません。

## 学習済みの目標追従を試す

ここでは、04 で作ったコードを PC 上で走らせます。始める前に、01 のデモが終了していることを確かめてください。別の端末で作業する場合は、先に実験名を設定し直します。

```bash
run=microduck-mujoco-01  # 03 で学習した場合は microduck-isaac-01 に変更
duck sim "$run" --engine mujoco --live
```

## Lichtblick で確認する順番

1. 着座から立ち上がるまでの間は、速度指令がゼロのままになっているかを見ます。
2. 7 秒たつと、その時点の位置から前方 20 cm に目標が設定されます。ここでは `/sim/microduck/sdk/policy` の vx と、`/sim/microduck/base_pose` の位置の変化を見ます。
3. 目標まで残り 5 cm 以内になると、指令はゼロになります。端末で `reached=1` と終了時の `distance` が 0.05 以下であることを確かめ、実際の姿勢も見てください。時間は [SIM 時刻](../config.md) で計測します。姿勢を崩していた場合は、配布を見送ります。

標準の robotd 接続では MCAP は `workspace/microduck/results/recordings/robotd-sil-日時/` に保存されます。実測値と照合したいときは、`/sim/microduck/ground_truth` も使います。

## 実機用バイナリだけを作る

```bash
duck learn cross "$run"
```

このコマンドは純正 OS 用の ARM64 版を作るだけで、実機への送信はまだ行いません。Yocto 用を作る場合は、末尾に --target yocto を追加します。ソースや重みを変えたときは、SIL からやり直してください。実機がなければ 07 へ進みます。

---

実機があれば [06　実機への配布と観測](06-deploy.md)、PC だけなら [07　MCAP の再生と比較](07-review.md) に進みます。

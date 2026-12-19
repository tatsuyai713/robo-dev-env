# 08　MCAP の再生と比較（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 02 の仮想機体の結果を開く

[02](02-project.md) で `s1 sim mycontroller --live` が終了したら、desktop に接続した VS Code のエクスプローラーで **workspace → s1 → results → sessions → mycontroller → sil-日時 → report.json** を開きます。フォルダは実行するたびに別に作られるので、比較するときは日時を見て区別してください。この作業に、機体の接続は要りません。

## 端末で記録を再生する

この章のコマンドは、KDE の Konsole か、desktop に接続した VS Code の統合ターミナルで実行します。先に `cd /robo-dev-env` でリポジトリのフォルダに移ります。`replay` に `--open` を付けると、KDE の画面（ブラウザで開いている KDE）に MCAP Navigator のウィンドウが開きます。VS Code の統合ターミナルから実行しても、ウィンドウは KDE の画面に開きます。端末に出る URL（`https://gateway:8081/…`）は KDE の中だけで使えます。

ホスト PC の端末で実行するときは、リポジトリ直下（`sdk/` と `dev-env/` がある場所）で `/robo-dev-env/sdk/observe` を `./sdk/observe` に置き換えます。このときは、ホストのブラウザで MCAP Navigator が開きます。

## サンプル記録の再生

```bash
cd /robo-dev-env
/robo-dev-env/sdk/observe replay samples/s1/tour.mcap --open
```

同梱のサンプルは、映像が約 10 Hz、`/joint_states` が 100 Hz の設定の SIM で記録したものです（`s1 sim` などで記録すると、映像 30 Hz、`/joint_states` 50 Hz になります。[05 の説明](../../Technical/RoboMaster-S1/05-s1-lichtblick.md#同梱の-mcap-を再生する)）。

MCAP Navigator が開いたら、左側の SELECTED に出ているファイル名を見て、サンプルが選ばれていることを確かめます。下部の ▶ で再生し、Ⅱ で止めます。時間軸をドラッグして、動き始めと停止直前の値を読んでみてください。

ここでは、Wheels の四輪速度、Image の映像、IMU の順に見ていきます。機体内推論だけを試した場合、実機の移動量はゼロに近くなります。その場合は、速度候補と観測周期を比べます。

## 保存した記録の再生

左上の Refresh を押し、**bags → workspace → s1 → results** を開き、下の表の場所へ進みます。`_0.mcap` を選ぶのは、記録が終わってからにしてください。一覧に出てこない場合は、記録先に metadata.yaml と MCAP の両方があるかを調べます。

| 記録 | workspace/s1/results 以下の場所 |
|---|---|
| 02 の通常アプリの SIM・実機 | `sessions/myapp/sim-日時/recording` または `bench-日時/recording` |
| 02 の推論アプリの SIM | `sessions/mycontroller/sil-日時/recording` |
| 06 の推論アプリの SIM | `sessions/controller01/sil-日時/recording` |
| `s1 record`、`s1 record --sim` | `recordings/s1-observe-日時` |
| 09 の往復試験 | `training/実験名/sim-日時/recording` または `bench-日時/recording` |
| `s1 lichtblick sim`、`s1 lichtblick real`、`s1 demo` | `recordings/s1-sim-日時-PID`、`recordings/s1-real-日時-PID` |

## 2 回分の差を数値で調べる

最初は同梱データのまま試し、そのあとで A と B を上の表にある実際のフォルダに書き換えます。記録が複数の MCAP に分かれている場合は、ファイルを指定してください。

```bash
cd /robo-dev-env
A=samples/s1/tour.mcap
B=samples/s1/forward.mcap
/robo-dev-env/sdk/observe compare "$A" "$B"
/robo-dev-env/sdk/observe compare "$A" "$B" --json > comparison.json
```

出力の B−A は、記録の全区間を通した差です。差を読む前に、まず計測時間と受信周期を見ます。欠測はゼロとして扱わず、停止時刻と指令値は画面でも見直してください。再学習するときは、元の実験を残したまま、新しい名前を使います。

作業を終えるときは、計測を止めてファイルが保存されたことを確かめてから、`./dev-env/scripts/run-dev stop` を実行します。

[RoboMaster S1 開発ガイド](00-start.md)

[次へ　09　浮上状態での往復試験](09-shuttle.md)

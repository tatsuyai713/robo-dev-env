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

開発デスクトップの端末で [02 の登録手順](02-project.md) と同様にアプリを登録し、動作中の様子を確認します。`live` は Ctrl+C で終了してから記録に進みます。最後に `remove` で登録を解除します。

```bash
s1 project deploy controller01 --sim
s1 project start controller01 --sim
s1 project check controller01 --sim
s1 project logs controller01 -n 30 --sim
s1 live --sim
s1 record --sim --seconds 30 --live
s1 project remove controller01 --sim
```

`check` は配置済みのファイルを、配置時に記録した SHA-256 と照合します。`logs` はアプリの出力の末尾を表示します。`live` は Lichtblick を開き、`record` は MCAP を保存します。どちらも Ctrl+C で終わり、アプリと仮想機体は止まりません。`s1 sim` を `--live` 付きで実行中の場合は、常駐アプリではなくその試験が対象になります。

## 実機向けにビルドする

```bash
s1 project build controller01
```

Android API 19、ARMv7 用の実行ファイルとライブラリを作成します。ビルドだけでは機体に転送されません。

[次へ　07　実機への配布と観測](07-deploy.md)

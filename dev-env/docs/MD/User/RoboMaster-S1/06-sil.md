# 06　SIL での動作確認（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[05](05-application.md) の推論プロジェクトを開発コンテナで試します。[02](02-project.md) で作ったプロジェクトを使う場合は `controller01` を `mycontroller` に読み替えます。実機は不要です。

## SIM で実行する

```bash
s1 sim controller01 --live
```

ビルド、PC 内での配置、起動を個別に確認するときは、次の 3 行を使います。**すべての行で `--sim` を指定します。** 省略すると実機向けになります。

```bash
s1 project build controller01 --sim
s1 project deploy controller01 --sim
s1 project run controller01 --sim --live
```

## 結果を確認する

Lichtblick で `/sim/odom`、`/sim/rl/goal`、`/sim/rl/cmd_vel` と [診断](../diagnostics.md) を確認します。目標に近づくにつれて出力がどう変わるか、停止時にゼロに戻るかを見ます。

実行ごとに `/workspace/artifacts/s1-sim/controller01/sil-日時/` が作られます。`report.json` で試験結果を確認し、`recording/` の記録を [08](08-review.md) で比較します。

## 実機向けにビルドする

```bash
s1 project build controller01
```

Android API 19、ARMv7 用の実行ファイルとライブラリを作成します。ビルドだけでは機体に転送されません。

[次へ　07　実機への配布と観測](07-deploy.md)

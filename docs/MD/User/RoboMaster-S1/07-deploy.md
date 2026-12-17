# 07　実機への配布と観測（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[06](06-sil.md) で確認した推論アプリを使います。実機がない場合は [08](08-review.md) に進んでください。コマンドは開発コンテナで実行します。

登録済みの S1 のアプリ管理は Wi-Fi で行えます。USB ケーブルを使うのは、通常の手順では `s1 setup` と `s1 restore` です。[技術資料 12](../../Technical/RoboMaster-S1/12-s1-deployment.md) に、PC が送るファイルと S1 内の展開・実行先を図で示しています。

## 1　機体を確認する

[01](01-drive.md) で登録した機体と PC を同じ Wi-Fi に接続します。シリアル番号は一覧にある値を入力します。

```bash
s1 list
s1 select シリアル番号
s1 id
s1 info
```

## 2　実機へ配布する

**実機が動く可能性があります。** 四輪を浮かせて機体を固定し、周囲を空けてください。Wi-Fi 接続を維持します。

1 回だけ実行する場合は `s1 bench controller01 --raised --live` を使います。実機向けにビルドし、機体に一時配置して起動します。入力は実機の ROS 2 トピックから受けます。目標を外部から送らなければ、SIM のように目標までの動作を自動で検査することはできません。今回のプロセスの終了と一時ファイルの撤去が済むまで Wi-Fi を切らないでください。

### 常駐させる場合だけ登録する

初回登録直後と、登録が有効な状態での機体起動時にアプリが実行されます。

```bash
s1 project deploy controller01
s1 project status controller01
s1 project installed
```

`deploy` は実機用に再ビルドし、機体の登録鍵を照合してから実行ファイルとライブラリを認証済みの Wi-Fi 接続で転送します。初回は `active enabled` になります。更新時には実行状態と自動起動設定を引き継ぎます。常駐登録の完了後は PC を切断できます。

## 3　Wi-Fi で入出力を確認する

```bash
s1 node list
s1 topic list -t
```

`/s1_シリアル番号/` から始まるトピックを探します。機体の `s1_telemetry` が配信する `odom` と、別のアプリが配信する目標 `rl/goal` が、標準の推論例の入力です。推論値 `rl/cmd_vel` を出すだけでは車輪は動きません。ノードが動作中でも、入力が揃わなければ推論できません。

### 動作中の機体を表示・記録する

USB は不要です。常駐アプリを起動したまま実行します。

```bash
s1 live
s1 record --seconds 30
s1 record --live
```

`live` は Lichtblick を開きます。`record` は機体の配信を MCAP に保存し、`--live` を付けると画面も開きます。`--seconds` を省略すると Ctrl+C まで続きます。終了しても機体のアプリは止まりません。別の機体は `s1 live シリアル番号` のように指定します。終了時に保存先と再生コマンドが表示されます。何も受信できなかった場合は失敗として終了します。

### 配布したファイルとログを調べる

同じ S1 に Wi-Fi で接続して実行します。

```bash
s1 project check controller01
s1 project logs controller01 -n 30
```

`check` は機体内の実行ファイルとライブラリを、配布時の SHA-256 と照合します。この機能より前に配布したアプリには照合用の値がないため、`Deploy it again` と表示されます。もう一度 `s1 project deploy controller01` を実行してください。機体起動時に使う管理プログラムが古い場合は、`s1 setup` での更新を案内します。`logs` は 1〜500 行を指定でき、省略すると 100 行です。

### SIM と実機のコマンド対応

| 目的 | SIM | 実機 |
|---|---|---|
| ビルド | `s1 project build 名前 --sim` | `s1 project build 名前` |
| 1 回だけ実行して記録 | `s1 sim 名前 --live` | `s1 bench 名前 --raised --live` |
| 常駐登録 | `s1 project deploy 名前 --sim` | `s1 project deploy 名前` |
| 状態 | `s1 project status 名前 --sim` | `s1 project status 名前` |
| 照合 | `s1 project check 名前 --sim` | `s1 project check 名前` |
| ログ | `s1 project logs 名前 --sim` | `s1 project logs 名前` |
| 表示 | `s1 live --sim` | `s1 live` |
| 記録 | `s1 record --sim` | `s1 record` |

## 4　停止と登録解除

同じ S1 に Wi-Fi で接続し、目的に合う操作を選びます。

| 目的 | コマンド |
|---|---|
| 今だけ停止 | `s1 project stop controller01` |
| 停止済みのアプリを起動 | `s1 project start controller01` |
| 次回の自動起動も無効にして停止 | `s1 project disable controller01 --now` |
| 自動起動を有効にして起動 | `s1 project enable controller01 --now` |
| 停止して機体内の登録と実行ファイルを削除 | `s1 project remove controller01` |

削除後は `s1 project installed` で確認します。PC 上のソースと学習結果は残ります。[09 の往復試験](09-shuttle.md) は一度だけの実行なので、このような常駐登録は残りません。

[次へ　08　MCAP の再生と比較](08-review.md)

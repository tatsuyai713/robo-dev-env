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

### PPO の学習名を使う場合

[PPO 実習](../ppo.md) の学習名から実行する場合は、この節を使います。第 2 節の `controller01` は、[05](05-application.md) でアプリを自分で命名した場合の例です。

四輪を浮かせて固定し、ジンバル周囲を空け、ほかの操縦アプリを終了します。Wi-Fi 接続を維持してください。以下は Isaac Lab で学習した例です。MuJoCo の場合は `navigation` を `navmj` に置き換えます。

```bash
s1 build navigation
s1 verify navigation
```

`verify` は一時プログラムで推論を検査します。報告の `drive` が false、`live` が 200 であることと、参照値との最大誤差 `max_error`、推論時間 `p95_us` を確認します。この検査で車輪への速度指令は出ません。

**常駐させるときだけ** 次を実行します。登録後に start で起動します。

```bash
s1 deploy navigation
s1 project start navigation-app
s1 project status navigation-app
s1 project check navigation-app
```

第 3・4 節の `controller01` には、生成されたアプリ名 `navigation-app` または `navmj-app` を使います。機体上で実行中のアプリのログと、静止検査の結果は別々に確認してください。

## 2　実機へ配布する

**実機が動く可能性があります。** 四輪を浮かせて機体を固定し、周囲を空けてください。Wi-Fi 接続を維持します。

1 回だけ実行する場合は `s1 bench controller01 --live` を使います。実機向けにビルドし、機体に一時配置して起動します。入力は実機の ROS 2 トピックから受けます。目標を外部から送らなければ、SIM のように目標までの動作を自動で検査することはできません。今回のプロセスの終了と一時ファイルの撤去が済むまで Wi-Fi を切らないでください。

### 常駐させる場合だけ登録する

配布後は停止状態です。次回の機体起動時に自動実行するには enable を明示します。

```bash
s1 project deploy controller01
s1 project start controller01
s1 project status controller01
s1 project installed
```

`deploy` は実機用に再ビルドし、機体の登録鍵を照合してから実行ファイルとライブラリを認証済みの Wi-Fi 接続で転送します。新規・更新ともに `inactive disabled` で登録します。start で `active disabled` になります。常駐登録の完了後は PC を切断できます。

**車輪やジンバルを動かすアプリは、`start` から `stop` まで機体を動かし続けます。PC を閉じても、Wi-Fi が切れても止まりません。** 止めるときは `s1 project stop controller01`、異常時は `s1 estop stop` を使い、通信できないときは電源を切ります。`enable` で自動起動にすると、電源を入れただけで動き出します。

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

`check` は機体内の実行ファイルとライブラリを、配布時の SHA-256 と照合します。照合用の値がない場合は`Deploy it again` と表示されます。もう一度 `s1 project deploy controller01` を実行してください。機体起動時に使う管理プログラムが古い場合は、`s1 setup` での更新を案内します。`logs` は 1〜500 行を指定でき、省略すると 100 行です。

### SIM と実機のコマンド対応

| 目的 | SIM | 実機 |
|---|---|---|
| ビルド | `s1 project build 名前 --sim` | `s1 project build 名前` |
| 1 回だけ実行して記録 | `s1 sim 名前 --live` | `s1 bench 名前 --live` |
| 常駐登録 | `s1 project deploy 名前 --sim` | `s1 project deploy 名前` |
| 状態 | `s1 project status 名前 --sim` | `s1 project status 名前` |
| 照合 | `s1 project check 名前 --sim` | `s1 project check 名前` |
| ログ | `s1 project logs 名前 --sim` | `s1 project logs 名前` |
| 表示 | `s1 live --sim` | `s1 live` |
| 記録 | `s1 record --sim` | `s1 record` |

## 登録済みアプリの一括操作

`all` は選択中の S1 に登録した全アプリを表す予約語です。プロジェクト名・学習名には使えません。SIM だけを対象にする場合は各コマンドの末尾に `--sim` を付けます。PC のソースやほかの機体は対象外です。実機での操作前に `s1 id` と `s1 project installed` で対象を確認してください。

| コマンド | 動作 |
|---|---|
| `s1 project start all` | 登録順に起動。すでに動いているアプリはそのまま |
| `s1 project stop all` | 登録の逆順に停止 |
| `s1 project restart all` | 全件を逆順に停止してから登録順に起動 |
| `s1 project status all` | 稼働状態、次回の自動起動、PID、ポート、版を表示 |
| `s1 project check all` | 各アプリの配布時の SHA-256 と照合 |
| `s1 project logs all -n 20` | アプリ名を見出しにして各アプリの末尾20行を表示 |
| `s1 project enable all` | 次回の自動起動を有効化。今すぐ起動するには --now を付加 |
| `s1 project disable all` | 次回の自動起動を無効化。今すぐ停止するには --now を付加 |
| `s1 project remove all` | 登録の逆順に停止し、全アプリの登録・実行ファイル・ログを削除 |

配布は1本ずつ行います。更新時も最初に登録した順番を保持します。失敗したアプリがあれば名前と理由が表示されるので、status all で残りの状態を確認します。

## 4　停止と登録解除

同じ S1 に Wi-Fi で接続し、目的に合う操作を選びます。

| 目的 | コマンド |
|---|---|
| 今だけ停止 | `s1 project stop controller01` |
| 停止済みのアプリを起動 | `s1 project start controller01` |
| 次回の自動起動も無効にして停止 | `s1 project disable controller01 --now` |
| 自動起動を有効にして起動 | `s1 project enable controller01 --now` |
| 停止して機体内の登録と実行ファイルを削除 | `s1 project remove controller01` |
| 車輪やジンバルがすぐ止まらないとき（ソフトウェアの非常停止） | `s1 estop stop`（解除は原因を確かめてから `s1 estop reset`。状態は `s1 estop status`） |

削除後は `s1 project installed` で確認します。PC 上のソースと学習結果は残ります。[09 の往復試験](09-shuttle.md) は一度だけの実行なので、このような常駐登録は残りません。

[次へ　08　MCAP の再生と比較](08-review.md)

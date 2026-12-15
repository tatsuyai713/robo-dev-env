# 03　開発の始め方と試験の進め方

## 01　最初の実験を選ぶ

コマンドはホストのリポジトリ直下で実行します。ほかの資料で ./scripts/ と書かれている場合は dev-env に移動してから実行します。学習、SIL、実機では同じ入力に対する出力を比較します。

```mermaid
flowchart LR
 A[開発 PC] --> B[SIM で学習]
 B --> C[固定した重みで SIL]
 C --> D[実機で購読と推論]
 D --> E[実測値を照合]
 C --> F[MCAP と評価結果]
 E --> F
```

| 開発の目的 | 最初に読む資料 | 最初の合格条件 |
|---|---|---|
| ツールを確認する | [SIL・GUI・MCAP](05-simulation.md) | step が連続し、記録が開ける |
| Microduck の学習結果を比較する | [robotd 手順](../Microduck/08-microduck-robotd-workflow.md) | 学習時と推論時の観測順が一致 |
| Microduck のドライバーを書く | [LWRCL 手順](../Microduck/09-microduck-lwrcl-workflow.md) | 疑似機体で入出力を照合 |
| S1 で ROS 2 を使う | [S1 開発実習](../RoboMaster-S1/03-s1-development.md) | SIM で /odom を読める |
| S1 に自作アプリを配る | [初回導入と CMake](../RoboMaster-S1/04-robomaster-s1.md) | 機体の終了コードと PC の受信を確認 |

### PC の準備

```bash
docker compose version
./dev-env/scripts/run-dev setup
./dev-env/scripts/run-dev gui
```

初回セットアップはコンテナと依存物を用意します。GUI は観測する場合に起動します。S1 の ROS 2 CLI はホストの Jazzy とワークスペースも使用します。Microduck のコンテナ内ではホストの dev-env/artifacts が /workspace/artifacts に対応します。コンテナ内のパスをホストの引数に渡さないでください。

### ブラウザを開く

`gui` の完了後、表示された URL を同じ PC で開きます。端末を閉じたら `./dev-env/scripts/run-dev urls` で再表示できます。

1. [KDE](https://127.0.0.1:6443/) は表示されたユーザー名と初回の KDE 用パスワードでログインします。ホストの管理者認証とは別に設定したものです。
2. **RoboMaster S1 → S1 Tour** を開きます。実機もホストへの ROS 2 インストールも不要です。カメラ映像、LED、車輪速度を [画面例](../RoboMaster-S1/05-s1-lichtblick.md) と照合します。
3. **Microduck → Microduck MCAP Navigator** では bags → samples → microduck → robotd-walk-forward.mcap を選び、起立から歩行への変化を確認します。
4. 自分で動かす場合は **Microduck → Microduck SIL** または **RoboMaster S1 → S1 SIM + Record MCAP** を選びます。後者はホスト端末から `./dev-env/scripts/run-dev s1-sim --record` でも実行できます。
5. Ctrl+C で記録を確定し、[Navigator](https://127.0.0.1:8081/) の Refresh → bags → recordings から開きます。作業を保存し、ホストで `./dev-env/scripts/run-dev stop` を実行します。

### つまずいたとき

| 症状 | 確認方法 |
|---|---|
| URL が分からない、接続できない | `./dev-env/scripts/run-dev status` で公開先とコンテナを確認し、停止中なら gui で起動 |
| 証明書の警告 | `./dev-env/scripts/run-dev doctor` で診断。ローカル CA の登録に失敗していた場合は `./dev-env/scripts/trust-host-ca` を実行してブラウザを再起動 |
| 以前の KDE に機種別フォルダがない | 更新後に `./dev-env/scripts/run-dev gui` を再実行。ショートカットが同期される |
| コマンドの引数を知りたい | 各スクリプトの末尾に `--help` を指定。例は `./dev-env/scripts/run-dev setup --help` |

## 02　変更前後を比較できる記録にする

実験名は機種、変更点、試行番号を含めます。例として s1-goal-03 と duck-velstand-02 が使えます。前回の結果は残し、同じ初期条件で変更点を一つずつ比較します。

| 記録項目 | 記録する値 | 比較するときの注意 |
|---|---|---|
| 実行環境 | 機種、実行場所、ABI、バックエンド | PC と機体の推論時間を区別 |
| 入力 | seed、初期姿勢、目標、観測の順序と単位 | 座標系、正規化、前回行動を照合 |
| モデル | 重みの SHA-256、ソース、ビルド設定 | 同名の上書きに注意 |
| 時刻 | シミュレーション時刻、取得時刻、記録時刻 | 受信間隔だけで機器周期を断定しない |
| 出力 | 推論値、適用後の値、実測値 | ACK と実測を独立に判定 |
| 終了 | 成功条件、タイムアウト、最後の実測値 | 欠測とゼロを区別 |

### 記録だけで切り分ける

```bash
find dev-env/artifacts -name metadata.yaml -print
source /opt/ros/jazzy/setup.bash
# 対象の metadata.yaml があるディレクトリを指定
ros2 bag info "$bag"
```

1. 期待したトピック名、型、件数と記録時間を確認します。イベント型は入力がなければ 0 件でも正常です。
2. Lichtblick の MCAP 画面で最初の入力を基準に時刻を揃えます。指令と実測を同じ単位に変換し、遅れと最大偏差を記録します。
3. 異常の直前に入力欠落があれば、記録側と機体側のログで同じ区間を比較します。入力が揃っていれば軸順、スケール、制限処理を見直します。

共有には実験単位のファイルを選びます。ペアリング鍵、機体バックアップ、カメラやマイクの記録が含まれる可能性があるため、artifacts 全体を配布しないでください。

# 機体プロファイルと共通 CLI

デスクトップでは `robot 機体名 操作` を使用します。チェックアウトからの実行ファイルは `sdk/bin/robot` です。機体名は `s1` と `microduck`、Microduck の別名は `duck` です。

```bash
robot list
robot s1 describe
robot microduck signals
robot s1 workflow goalcpu --engine mujoco --device cpu --parallel 32 --iterations 16
robot duck workflow walkcpu --engine mujoco --model wide --device cpu --parallel 64 --iterations 4 --x 0.6 --seconds 12
robot s1 review goalcpu
robot duck review walkcpu
```

両方の workflow は SIM 専用です。S1 は学習、通常・外乱評価、推論アプリ生成、C++ 走行試験を行います。Duck は学習、C++ 参照入力試験、robotd 走行試験、記録の表示を行います。学習内容は [学習 API](Isaac-PPO.md) を参照してください。

## 機体プロファイル

`sdk/tools/robot_cli.py` が `sdk/robot/*/robot.yaml` を列挙し、名前、別名、モデルファイル、信号カタログ、実行アダプターを検査します。実行時にシェル文字列を組み立てず、引数列をアダプターへ渡します。

| フィールド | S1 | Microduck |
| --- | --- | --- |
| adapter | s1 | duck |
| model | robomaster_s1.urdf.xacro | microduck.urdf |
| signals.group | s1 | microduck |
| engines | isaac、mujoco、planar | isaac、mujoco、surrogate |
| build.device | android、ARMv7 | yocto、AArch64 |
| deployment | Wi-Fi Launcher | SSH、robotd |

機種を追加するときは SDK 内にプロファイル、信号群、モデル、アダプターを配置します。同じ通信方式とコマンド仕様ならアダプターを共有できます。機種固有の物理環境、機体内通信、配布先への変換はアダプターの実装が必要です。build.device と architecture がクロスビルドのターゲットと ABI を決めます。namespace は機体名の環境変数と接頭辞、deployment.command は管理操作を渡すコマンドです。独自の OS や通信方式には対応するアダプターとツールチェーンが必要です。limits.max_parallel は学習の並列数の上限で、parallel_by_engine でエンジンごとに指定できます。破損したプロファイルはパスと原因を表示して他の機種から隔離します。

## 通信方式の選択とビルド

io.yaml アプリと学習結果を指定できます。学習名の場合はアプリを生成し、ONNX のハッシュを照合します。機体用の build と deploy は、コマンドの `--backend`、機種ごとの `lwrcl.backend`、既定値 zenoh の順に解決します。設定の保存だけでは稼働中のアプリは切り替わりません。切り替えるには deploy で配布します。

| 選択 | アプリの通信 | 配布物と起動 |
| --- | --- | --- |
| zenoh | LWRCL Zenoh | アプリが直接通信。中継プロセスは起動しません |
| native | LWRCL Native IPC | アプリと lib/onboard_relay を同じリリースに格納。中継の準備が完了してからアプリを起動 |

```bash
robot s1 config get lwrcl.backend
robot s1 config set lwrcl.backend native
robot duck config set lwrcl.backend native
robot s1 build goalcpu --backend zenoh
robot duck build walkcpu --backend zenoh
robot s1 config reset lwrcl.backend
robot duck config reset lwrcl.backend
robot s1 native-test goalcpu --sil-only
robot duck native-test walkcpu
```

機体用の native には io.yaml の relay が必要です。未指定時はビルドを中止します。SIM の既定は zenoh です。`build --sim --backend native` は中継を伴わない SIL ビルドです。`deploy --sim --backend native` は受け付けません。PC に中継サービスは設置しません。

`native-test` は別の一時領域で C++ 推論を参照値と照合します。S1 の QEMU 試験は `robot s1 native-test goalcpu --firmware DIR` で、DIR は dev-env/artifacts 内の `abi/system` を含む機体 ABI 資料のディレクトリです。Android のログ出力のみ試験用の代替ライブラリを使います。S1 の試験版には参照値と試験用エントリーポイントを組み込みます。QEMU の試験範囲は CPU 命令と推論出力です。機体の入出力、スケジューリング、制御周期、安全停止は実機での確認が必要です。

## 機体内 Native と Zenoh の接続

S1 の目標追従用アプリで、機体内の Native プロセスが目標点を生成する場合の io.yaml 抜粋です。pose の標準トピックは /odom、velocity は評価用の /rl/cmd_vel です。Microduck では位置入力を odom に置き換えます。目標点を提供する Native プロセスが別途必要です。

```yaml
relay:
  zenoh_to_native: [pose]
  native_to_zenoh: [velocity]
qos:
  pose: {depth: 1, reliability: best_effort}
  velocity: {depth: 4, reliability: reliable}
```

アプリと中継には信号単位で履歴深度 1〜32 と reliable または best_effort を指定できます。既定は深度 1、reliable です。履歴深度はイベントの永続化や配信保証を意味しません。

- Zenoh から Native に渡せる入力は標準トピックの S1 の pose、imu と Microduck の odom、pose、imu です。外部指令、目標点、同一トピックの重複指定は生成時に拒否します。
- 送信時刻から 200 ms を超えた入力、未来時刻、重複、逆順、不正な数値や四元数を破棄します。送受信側には共通の時計が必要です。モデルが使う受信信号には model.timeout_ms で個別または default の期限を 1〜500 ms で設定します。
- 中継は 5 秒ごとと正常終了時に転送数、破棄数、送信元時刻からの最大経過時間、転送処理の最大時間、無受信時間を標準エラーに出力します。転送処理時間に宛先のコールバック完了までの時間は含みません。
- 中継は Zenoh 送信者を認証しません。正常な形式の偽装データは識別できません。信頼できる隔離ネットワークで利用してください。機体側の制限、指令途絶時の停止、独立した非常停止は別の安全機能です。

```bash
robot s1 build goalcpu-app --backend native
robot duck build walkcpu-app --backend native
robot s1 relay-build goalcpu-app
```

relay-build は中継単体の診断用ビルドです。Native の出力先は dev-env/artifacts/bin/native/アダプター/アプリ/ターゲット/ 以下です。アプリと中継は起動時に io.yaml、信号カタログ、生成コードの入力から作った SHA-256 を照合します。不一致または準備失敗時は起動を拒否し、中継の異常終了時はアプリを停止します。これは同梱ペアの検査です。別の Native プロセスとの IDL 互換性は検査しません。

同じ UID、ROS_DOMAIN_ID、IPC ディレクトリを使います。Android で LWRCL_NATIVE_CONFIG と LWRCL_IPC_DIR の両方が未指定なら HOME/ipc を使用します。IPC ディレクトリと機体名前空間の組み合わせにつき中継は 1 プロセスです。Microduck の duck_bridge は robotd への指令制限と監視を担うため、両方式で使用します。

Microduck の Native 中継は /microduck/cmd_ で始まる出力がある場合に /microduck/status を内部で監視します。接続中で停止理由がない状態を受信してから 300 ms 未満、かつ Native 側の送信から 100 ms 以内の指令だけを転送します。条件を満たさない場合は速度指令をゼロに置き換え、他の指令を破棄します。指令が途絶えた場合は duck_bridge のウォッチドッグが作動します。Native 配布では --remote-commands を指定できません。

## 管理 API と配布

実機の deploy はアプリを登録し、起動する場合があります。機体を固定し、周囲の安全を確認してください。S1 は Wi-Fi Launcher、Microduck は SSH と systemd を使用します。Native の配布物には中継を同梱します。実機での制御周期と安全停止は未検証です。

```bash
robot s1 app installed --sim --json
robot s1 app deploy goalcpu-app --sim --backend zenoh
robot s1 app version goalcpu-app --sim --json
robot s1 app status goalcpu-app --sim --json
robot s1 app logs goalcpu-app --sim
robot s1 app stop goalcpu-app --sim
robot s1 app start goalcpu-app --sim
robot s1 app remove goalcpu-app --sim
```

Management.request と `robot NAME app OPERATION --json` は api_version、robot、operation、ok、exit_code を返します。version は revision、status は取得できた状態と版、失敗時は error を返します。S1 と SIM の版は登録番号、Microduck 実機の版はリリース識別子です。

Linux・Yocto 参照実装は sdk/tools/robot_launcher.py を /usr/local/bin/robot-launcher に、robot_units.py を同じディレクトリに置きます。専用ユーザー、Python 3、/proc が必要です。ローカル実行と `robot-launcher --ssh USER@HOST status APP` に対応します。SSH のホスト鍵を事前に登録し、鍵認証を使用します。標準入出力で版付き JSON と配布データを転送します。専用の待受ポートは開きません。deploy は信頼済みの実行ファイルを指定し、共有ライブラリは --lib で追加します。既定の ~/.local/share/robot/units で排他制御、ファイルハッシュ検査、リリース切替、起動失敗時の復元を行います。

## 作業データと CI

デスクトップの /robo-dev-env/workspace はホストの利用者別ディレクトリをマウントします。保存先は [作業領域](Environment/20-workspace-data.md) に記載しています。Markdown 原稿、各資料の PDF、合冊 PDF、配布用 ZIP は Git の管理対象です。GitHub Actions の Simulation and guides でも生成し、成果物として保存します。

GitHub Actions は sdk/tests を自動検出し、両機種の MuJoCo CPU 版 PPO、生成 C と参照出力の照合、隔離コンテナ内の双方向中継試験を実行します。Native の SIL は 2 プロセス間の往復を 50 Hz で 300 回測定し、CSV と JSON を保存します。p99 上限は NATIVE_MAX_P99_US（既定 1000 µs）、周期超過率の上限は NATIVE_MAX_MISS_RATE（既定 0.01）です。QEMU は AArch64 を対象とします。CI ホストの値は実機の遅延を保証しません。

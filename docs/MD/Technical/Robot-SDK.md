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
- S1 のセンサー認証は io.yaml の relay_auth で指定します。指令の制限、途絶時の停止、非常停止には機体側の安全機能が必要です。

```bash
robot s1 build goalcpu-app --backend native
robot duck build walkcpu-app --backend native
robot s1 relay-build goalcpu-app
```

relay-build は中継単体の診断用ビルドです。Native の出力先は dev-env/artifacts/bin/native/アダプター/アプリ/ターゲット/ 以下です。アプリと中継は起動時に io.yaml、信号カタログ、生成コードの入力から作った SHA-256 を照合します。不一致または準備失敗時は起動を拒否し、中継の異常終了時はアプリを停止します。これは同梱ペアの検査です。別の Native プロセスとの IDL 互換性は検査しません。

同じ UID、ROS_DOMAIN_ID、IPC ディレクトリを使います。Android で LWRCL_NATIVE_CONFIG と LWRCL_IPC_DIR の両方が未指定なら HOME/ipc を使用します。IPC ディレクトリと機体名前空間の組み合わせにつき中継は 1 プロセスです。Microduck の duck_bridge は robotd への指令制限と監視を担うため、両方式で使用します。

Microduck の Native 中継は /microduck/cmd_ で始まる出力がある場合に /microduck/status を内部で監視します。接続中で停止理由がない状態を受信してから 300 ms 未満、かつ Native 側の送信から 100 ms 以内の指令だけを転送します。条件を満たさない場合は速度指令をゼロに置き換え、他の指令を破棄します。指令が途絶えた場合は duck_bridge のウォッチドッグが作動します。Native 配布では --remote-commands を指定できません。

## S1 の Zenoh センサー認証

機体用 Native アプリでは、io.yaml のトップレベルに `relay_auth: hmac-sha256` を指定すると、IMU とオドメトリの受信に HMAC-SHA-256 を要求します。出力信号のない静止計測用の例です。タイマーの値はミリ秒です。

```yaml
robot: s1
inputs:
  imu: /imu
  pose: /odom
outputs: {}
timers:
  control: 20
relay:
  zenoh_to_native: [imu, pose]
relay_auth: hmac-sha256
```

1. `s1 setup` は USB 経由で、機体に専用のランダムな 32 バイト鍵を設定します。保存先は /data/s1-launcher/telemetry.key、所有者は root、グループは 29051、権限は 0440 です。管理用 TLS の事前共有鍵とは別です。setup ごとに更新し、restore で削除します。
2. 機体の s1_telemetry は購読者がいる場合に、機体名前空間の sdk/auth/imu と sdk/auth/odom へ ByteMultiArray を送ります。データ部はバージョン 1、信号 ID（IMU は 1、odom は 2）、予約領域のゼロ 2 バイト、時刻付き CDR、先行部分全体に対する 32 バイトの認証タグの順です。
3. 同梱中継はサイズ、版、信号 ID、予約領域、タグを検査してから CDR を復号し、鮮度、重複、数値を検査します。合格した入力だけが Native の imu と odom に届きます。鍵が読めない場合は中継が起動せず、認証失敗時に通常トピックへ切り替わることもありません。認証を指定した機体用プロジェクトは `--backend native` でビルド、配布します。

認証の範囲は共有鍵を持つ送信元からの指定センサー入力です。鍵を読める機体内プロセス同士は区別できません。通信内容の暗号化、通常の Zenoh トピック、車輪・ジンバルの指令、Microduck はこの認証の対象外です。認証を省略した経路は隔離されたネットワークで使用してください。

## S1 のソフトウェア停止

停止用の S1 Launcher と認証付きテレメトリを機体に反映するには、USB での setup と再起動が必要です。アプリ単体の Wi-Fi 配布では Launcher を更新できません。

```bash
s1 estop status
s1 estop stop
s1 estop reset
```

`s1 estop` は stop を既定とします。`--id ID` で対象を明示できます。通常の管理用 TCP 38652 と別の TCP 38653 で TLS-PSK 接続を受け付けます。停止用スレッドはアプリ管理の応答や Zenoh の処理を待ちません。

- stop は制御権の期限を無効化し、通常の管理接続を切断して新規接続と制御権更新を禁止します。制御権の通知周期は 100 ms です。常駐アプリのプロセス自体は残ります。
- LATCHED は Launcher が停止要求を保持した状態です。車輪の物理停止を示すセンサー応答ではありません。通信失敗時は停止状態が不明です。
- 安全を確認した後に reset を実行します。通常接続の処理が終了するまでは BUSY を返します。CLEAR はラッチ解除を示します。解除だけでは制御権は復帰しません。
- ラッチはプロセスのメモリ内で保持します。再起動後には保持されません。Wi-Fi、電源、Launcher は通常経路と共有します。独立したハードウェア非常停止や電源遮断を代替できません。

## 静止時の実機計測と隔離試験

S1 の静止試験では setup と再起動後、出力信号を持たない Native 計測アプリを Wi-Fi で配布し、実行ファイルと中継を含む配布物の SHA-256 を照合しました。IMU とオドメトリの両方で HMAC-SHA-256 認証を使用しました。20 ms タイマーの実測値は次の通りです。

| 計測区間 | タイマー周波数 | 周期間隔 p99 | 最大間隔 | 30 ms 超 |
|---|---|---|---|---|
| 1〜300 | 50.165 Hz | 20.880 ms | 20.918 ms | 0 |
| 301〜600 | 50.005 Hz | 20.923 ms | 22.060 ms | 0 |
| 601〜900 | 50.000 Hz | 20.971 ms | 21.466 ms | 0 |
| 901〜1200 | 50.004 Hz | 20.859 ms | 20.931 ms | 0 |
| 1201〜1500 | 50.000 Hz | 20.851 ms | 20.947 ms | 0 |

中継の 5 秒ごとの集計 6 回で IMU 1,488 件、オドメトリ 1,487 件を転送し、中継による破棄は両方とも 0 件でした。集計は中継の転送数を示します。各タイマー周期に必ず新しいセンサー値が届くことを保証するものではありません。

静止中に停止専用接続で stop を実行し、既存の管理接続の切断、新規管理接続の拒否、LATCHED の保持、reset 後の CLEAR と管理接続の復帰を確認しました。計測アプリの PID は維持されました。試験後にアプリと中継を停止し、登録を削除しました。最終状態は CLEAR、登録アプリ 0 件です。車輪とジンバルに指令を送っていないため、駆動中の停止と制動時間は未検証です。

隔離環境では `ci/s1-safety.sh` が認証タグ、TLS 鍵違い、停止保持、制御権失効を検査します。`S1_SIGNED_SIL=1 sdk/tests/onboard_relay/run.sh` は認証付き IMU の Zenoh → Native 転送を検査します。

## 管理 API と配布

deploy はアプリを停止状態で登録します。実行は登録名を指定して start で行います。機体を固定し、周囲の安全を確認してください。S1 は Wi-Fi Launcher、Microduck は SSH と systemd を使用します。Native の配布物には中継を同梱します。走行時の制御周期と物理停止は未検証です。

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

Linux・Yocto 参照実装は sdk/tools/robot_launcher.py を /usr/local/bin/robot-launcher に、robot_units.py を同じディレクトリに置きます。専用ユーザー、Python 3、/proc が必要です。ローカル実行と `robot-launcher --ssh USER@HOST status APP` に対応します。SSH のホスト鍵を事前に登録し、鍵認証を使用します。標準入出力で版付き JSON と配布データを転送します。専用の待受ポートは開きません。deploy は信頼済みの実行ファイルを指定し、共有ライブラリは --lib で追加します。既定の ~/.local/share/robot/units で排他制御、ファイルハッシュ検査、リリース切替、登録失敗時の復元を行います。

## 作業データと CI

デスクトップの /robo-dev-env/workspace はホストの利用者別ディレクトリをマウントします。保存先は [作業領域](Environment/20-workspace-data.md) に記載しています。Markdown 原稿、各資料の PDF、合冊 PDF、配布用 ZIP は Git の管理対象です。GitHub Actions の Simulation and guides でも生成し、成果物として保存します。

GitHub Actions は sdk/tests を自動検出し、両機種の MuJoCo CPU 版 PPO、生成 C と参照出力の照合、隔離コンテナ内の双方向中継試験を実行します。Native の SIL は 2 プロセス間の往復を 50 Hz で 300 回測定し、CSV と JSON を保存します。p99 上限は NATIVE_MAX_P99_US（既定 1000 µs）、周期超過率の上限は NATIVE_MAX_MISS_RATE（既定 0.01）です。QEMU は AArch64 を対象とします。CI ホストの値は実機の遅延を保証しません。

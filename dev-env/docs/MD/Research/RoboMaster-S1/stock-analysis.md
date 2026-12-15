# S1 純正プロセスの解析と切り替え試験

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

**SDK 開発時の記録**　過去の試験環境を含みます。現在の操作は [ユーザーガイド](../../User/README.md) を参照してください。

## 対象機と基準バイナリ

**この SDK の照合基準は、2026 年 12 月 14 日に L1860 実機から取得した `dji_hdvt_uav` です。** この個体は Android 4.4.4、API 19、armeabi-v7a で動作しています。ADB で読み出した ELF を PC 側の隔離コンテナで調べました。以下の初期調査結果は変更前の記録です。現在の起動設定は末尾の「SDK 用の起動設定」を参照してください。

| 項目 | 実機の記録 |
|---|---|
| パスとサイズ | `/system/bin/dji_hdvt_uav`、747,432 バイト |
| SHA-256 | `19d957e93672ce105d09eec509ec2fb873c8eb69a9287e0a505a6438538b2b38` |
| 保存先 | `dev-env/artifacts/s1-firmware-RUmJbpzT/` |
| 取得内容 | 純正アプリ 4 本、共有ライブラリ 14 本、Android リンカー 1 本。計 19 本のハッシュを照合済み |

別の個体や更新後の機体では、最初に SHA-256 を照合します。ハッシュが異なる場合は記録を分け、その個体の起動定義とライブラリを改めて確認します。

## 純正アプリが起動するまで

`/init.rc` の `boot` イベントで Android の init が `start_dji_system` を開始します。このサービスが実行する `/system/bin/start_dji_system.sh` は条件に応じてプロパティを設定します。対応する起動条件を満たすと、init が各サービスを開始します。

```mermaid
flowchart TB
  B["Android init ・ boot"] --> S["start_dji_system.sh ・ 1 回実行"]
  S --> P["プロパティの設定 ・ 条件分岐あり"]
  P --> I["init.rc の起動条件"]
  I --> C["dji_camera"]
  I --> H["dji_hdvt_uav"]
  I --> N["dji_network"]
  I --> V["dji_vision ほか"]
```

図の矢印は起動要求の経路を示します。データの流れや、各プロセスの初期化が完了した順序はここからは分かりません。

### 起動定義と実行状態の読み分け

`inventory.txt` の「DJI init declarations and triggers」は起動条件、「DJI startup requests」はスクリプトに書かれた設定候補、「init states」は採取時点の状態です。設定候補には実行されなかった分岐も含まれます。

| 対象 | 定義・スクリプトから分かること | 調査時の状態 |
|---|---|---|
| start_dji_system | boot から明示的に開始。oneshot のため、終了後に自動で繰り返さない | stopped。起動処理が終わった後でもこの状態になる |
| dji_hdvt_uav、dji_hdvt_cls | 同じ実行ファイルを別名で登録。起動条件は別で、スクリプトには前者を選ぶ設定がある | 順に running、stopped |
| dji_camera、dji_network | それぞれの起動条件に加えて共通の起動条件もある | 両方 running。どの条件が成立したかは未確定 |
| dji_network、dji_sw_uav | 分岐ごとに設定値が変わる。両方の値が記録されても、途中で状態が切り替わった証拠にはならない | 両方 running |
| dji_monitor、dji_sys、dji_blackbox、dji_vision、dji_scratch | 個別の起動要求を確認 | いずれも running |
| dji_perception | 起動条件の定義あり。採取した設定候補に対応する要求は見当たらない | 状態の記録なし。停止とは判定できない |

`disabled` は所属クラスの一括起動から外す指定です。この機体では明示的な開始要求で複数のサービスが稼働しています。復旧の判定では試験前後の状態をサービス名ごとに比較し、以前から停止していた項目を区別します。起動スクリプトの再実行や全サービスの一括起動は行いません。

## 撮像と通信の調査結果

| 実行ファイル | 実機の状態と依存関係 | この結果からは決められないこと |
|---|---|---|
| dji_camera | 起動中。プロセスの FD 55 が /dev/video0 を指していた。libduml_ffremux、libon2_base_common、libtinyalsa に依存 | 映像形式、同時読出し可否、符号化を行う場所 |
| dji_vision | 起動中。OpenCV の VideoCapture、cvEncodeImage を参照。libcnn に依存 | カメラから直接受け取るか、別プロセスから受け取るか |
| dji_hdvt_uav | 起動中。libduml_databuffer の公開シンボルと 14 件一致。PCMDataSender を参照 | 個々のバッファが音声用か映像用か、転送先 |
| dji_network | 起動中。libwpa_client と wpa_ctrl 系関数を参照 | 実際の映像送信を担当するかどうか |

[DJI 製品仕様](https://www.dji.com/robomaster-s1?from=landing_page&site=brandsite) の録画解像度やフレームレートから、Linux のデバイス形式やネットワークの伝送形式は決まりません。FD 番号や PID は調査時点の値です。

### 共通ライブラリを介した依存関係

各行は実行ファイルが参照する外部名と、各共有ライブラリが公開する名前との一致数です。実行時に呼ばれた回数ではありません。

| プロセス | 外部名の総数 | libduml_frwk | libduml_osal | libduml_databuffer |
|---|---:|---:|---:|---:|
| dji_camera | 236 | 32 | 24 | 0 |
| dji_vision | 470 | 14 | 19 | 0 |
| dji_hdvt_uav | 286 | 48 | 21 | 14 |
| dji_network | 163 | 17 | 8 | 0 |

今回の 4 本のうち、libduml_databuffer に直接依存するものは dji_hdvt_uav だけです。カメラと伝送の間にこのライブラリを使った共有経路があるとは断定できません。取得時の inventory.txt、依存関係の report.txt、比較結果の comparison.txt を組み合わせて確認します。

### 追加で取得した共有ライブラリ

`--runtime` を指定すると、前表の 3 本に加えて次の 8 本を保存します。表では拡張子 `.so` を省きました。

| 取得したファイル | ELF の動的依存から確認したこと |
|---|---|
| libduml_util、libduml_hal | 調査した純正アプリ 4 本に共通。hal は Hantro の画像・映像関連ライブラリも参照 |
| libduml_buffer、libon2_base_common | いずれも hal の依存先。libduml_buffer と libduml_databuffer は別ファイル |
| libduml_dsocket、libduml_ffremux | カメラが両方を参照。ネットワーク管理プロセスも ffremux を参照 |
| libtinyalsa、libopencv_java | 前者はカメラと伝送プロセス、後者は画像認識プロセスの依存先 |

例えば hal が映像エンコーダに依存することは確認できましたが、どのプロセスがどの形式で符号化するかは未確認です。取得したファイルだけでは全依存先がそろいません。SDK から DJI 専用の共有ライブラリを直接呼ぶために必要な引数、メモリ管理、初期化順も検証していません。

### PC での SDK 互換試験

実機の検索パスに libandroid.so がありませんでした。SDK はセンサー要求時にのみライブラリを開き、必要な関数がそろったときに初期化します。legacy 版の必須依存は libc、libm、libdl の 3 本です。通常の Android でセンサーを使う場合も、取得できた項目だけを配信します。

```bash
./sdk/s1 build samples/robomaster-s1 legacy
./sdk/s1 firmware device "$serial" --runtime
# device_dir は上の出力先、public_dir は公開版を解析したディレクトリ
./sdk/tools/s1-compare "$device_dir" "$public_dir" > "$device_dir/comparison.txt"
./sdk/tools/s1-legacy-test "$device_dir"
```

ホストの qemu-arm-static、Docker、robot-dev-android:ndk-r28c を使用します。QEMU_ARM_STATIC で実行ファイルを明示できます。--runtime は 32 bit の linker と上記 3 ライブラリを abi/system に追加保存します。試験では空の Android プロパティ領域を用意し、隔離したループバック宛てに 2 周期ずつ送信します。通常起動と --sensors の両方で正常終了し、後者ではセンサー利用不可を通知しました。この試験で確認できるのは PC 上での起動と送信処理です。実機での実行、Wi-Fi 越しの受信、映像取得を検証するには別の試験が必要です。

## 実機の適合判定

[ADB 接続方法](../../Technical/RoboMaster-S1/04-robomaster-s1.md)に従い USB 接続します。機体を静止させ、純正アプリで録画を終了し、復旧用の USB 接続を維持してください。

```bash
./sdk/s1 devices
serial=YOUR_ADB_SERIAL
./sdk/s1 inventory "$serial"
./sdk/s1 probe "$serial"
```

inventory は読み取り専用で、API 判定前でも実行できます。結果は dev-env/artifacts/s1-inventory-*.txt に保存します。GUI では RoboMaster S1 → Inspect stock services です。

1. API 16 未満または非対応 ABI なら転送を中止します。API 16〜20 は ARMv7 の legacy 版を選びます。
2. capture nodes and owners で実際の /dev/videoN と保有プロセスを照合します。複数候補、権限不足、専用 ISP、ノードなしの場合は番号を決め打ちしません。
3. service name → executable と init states を突き合わせます。定義が見えない場合、独自スクリプト起動や別名の場合は自動停止の対象外です。

## 自作アプリと純正サービスの境界

SDK の自作アプリは ADB シェルから実行します。純正の起動定義やバイナリはそのまま残ります。通信試験では SDK 独自の UDP 17651 を使用します。純正の映像伝送やシステム管理を置き換える機能はありません。

```mermaid
flowchart TB
  U["自作 update"] --> T["s1_node"]
  T -->|Wi-Fi UDP| P["PC ・ ROS 2 / Zenoh / MCAP"]
  V["V4L2 ・ JPEG/MJPEG 対応時"] --> C["s1_snapshot"]
  C -->|ADB で単発回収| J["PC ・ JPEG"]
```

### L1860 のカメラ試験結果

この個体では直接撮影を再試行しないでください。純正 dji_camera が /dev/video0 を所有しています。形式照会で得た候補は YUYV、NV12、NV21、BYR2 で、H.264 は含まれていません。純正プロセス内の圧縮映像の有無は未確認です。

NV12 の報告値は 1280×720、stride 1920、sizeimage 1,382,432 バイトでした。この stride で連続配置した場合に必要な 2,073,600 バイトを下回ります。直接撮影の試験中に USB が切断され、稼働時間のリセットから再起動を確認しました。原因は特定できていません。復帰後は監視対象の純正サービス 10 件が試験前と同じ状態でした。

SDK はこの配置をバッファ確保前に拒否します。実験用の撮影サンプルは標準ビルドから除外しました。[H.264 の独立試験](../../Technical/RoboMaster-S1/07-s1-api.md) でカメラを開かずに変換と配信を確認できます。

## ファームウェア配布状況と個体差の確認

[DJI ダウンロードセンター](https://www.dji.com/downloads/products/robomaster-s1) の [2020-09-16 付リリースノート](https://dl.djicdn.com/downloads/robomaster-s1/20200916/RoboMaster%20S1%20release%20note%20EN%202020.9.16.pdf) には v00.06.0500 が記録されています。これは最新バージョンの判定根拠にはなりません。今回の公開資料調査では S1 用と照合可能な更新イメージ本体を取得できませんでした。

[別の S1 実機の互換性記録](https://github.com/pierluigizagaria/robomaster-s1-hacks/blob/main/docs/FIRMWARE-COMPATIBILITY.md) に掲載された dji_hdvt_uav の SHA-256 は `19d957e93672ce105d09eec509ec2fb873c8eb69a9287e0a505a6438538b2b38` です。今回の実機と一致しました。ハッシュだけではファームウェア全体のリリース番号は分かりません。

比較用の [collabnix 公開版](https://github.com/collabnix/robomaster/blob/2c456261251d561a3e0c43e2a0f7f82bf23f6418/dji_hdvt_uav) は 739,236 バイトで、SHA-256 は `da1ccac46c2c56a70af21f6b0da747e84040ba2ea850a29e07af27bc3c21c90f` です。公開版の外部参照名 285 件はすべて実機版にもあり、実機版にだけ rewind がありました。公開版の解析で得たアドレスや処理内容は実機版にそのまま適用できません。

### カメラと通信に関係する ELF の比較

Android NDK イメージを用意した環境で、以下のいずれかを実行します。

```bash
# 展開済みの system/bin または bin を含むディレクトリを指定
./sdk/s1 firmware directory /path/to/extracted-root

# または認可済みの ADB 接続から実機と同じ範囲を取得する
./sdk/s1 firmware device YOUR_ADB_SERIAL --runtime
# 出力先を device_dir に設定して取得ファイルを検証する
(cd "$device_dir" && sha256sum -c SHA256SUMS)
```

[解析スクリプト](../../../../../sdk/tools/s1-firmware) は dji_camera、dji_vision、dji_network、dji_hdvt_uav と libduml の frwk、osal、databuffer を標準で取得します。追加の共有ライブラリと互換試験用の実行環境は `--runtime` で取得します。更新パッケージ自体の展開や端末の書き換えは行いません。取得物は dev-env/artifacts/s1-firmware-*/ に保管します。report.txt にハッシュ、ELF の形式、依存ライブラリ、関連するインポートを出力します。ファイルの解析はネットワークを無効化したコンテナ内で行います。シンボルの存在だけでは起動時の利用や通信内容は確定しません。

## SDK 用の起動設定

対象はこの L1860 の Android 4.4.4 です。純正の画像認識を利用する場合は先に設定を戻してください。自作アプリや Zenoh は PC から必要なときに起動します。

```mermaid
flowchart TD
  A[Android init] --> B[純正サービス群]
  B --> C[dji_scratch.py 初期化]
  C --> D[SDK 用の sdk.sh]
  D --> E[vision・camera・sw_uav を停止]
  B --> F[dji_hdvt_uav 維持]
  F --> G[IMU・ESC・姿勢・電池]
  G --> H[SDK のセンサー購読]
```

### 現行の起動設定と復旧

この機体では sdk/robot/s1/sdk.sh を /data/sdk.sh に配置しました。旧版の sdk/tools/sdk.sh は vision 専用です。両者の用途を区別してください。既存の Scratch 起動フックと ADB 設定は維持しています。起動時の停止対象は dji_vision、dji_camera、dji_sw_uav です。dji_hdvt_cls は当初から停止しており変更しません。

HDVT、システム、監視サービスが稼働してから各対象を確認します。停止済みならそのままにし、停止状態を連続 2 回確認した時点で終了します。待機回数の上限に達した場合は今回変更したサービスに再開を要求します。実機のファイルは root 所有の 0700、直前のバックアップは 0600 です。

```bash
serial=YOUR_ADB_SERIAL
./sdk/s1 services "$serial" status
# gateway を終了してから実行
./sdk/s1 services "$serial" verify-boot
```

verify-boot は起動ログ、サービス状態、ローカルと機体のスクリプト、四輪時刻、IMU と電池を確認します。手動の minimal と restore は同じ起動中に手動で変更した分のみを対象にします。起動ファイルの復旧には次の手順を使います。

今回の更新直前に戻す場合は、この機体の ADB シェルで次を実行します。PC のバックアップは dev-env/artifacts/s1-boot-Lzdq0wP3/sdk.sh.before です。旧版は vision だけを停止します。

```sh
backup=/data/sdk.sh.s1-boot-Lzdq0wP3.bak
/system/bin/sh -n "$backup" && cp "$backup" /data/sdk.sh.restore &&
  chmod 700 /data/sdk.sh.restore && mv /data/sdk.sh.restore /data/sdk.sh
```

復元後は通常再起動して確認します。新しい起動設定の実機試験では手動停止を追加せず、3 件の停止と HDVT の稼働、ADB 再接続を確認しました。

### 旧版の導入と確認（vision 専用・今回の更新には使用しない）

PC のリポジトリ直下で実行します。ADB が有効な DJI USB 機器 1 台を対象とします。ツールは L1860、API 19、純正スクリプトの SHA-256 を照合します。別バージョンに対しては中断します。

```bash
serial=YOUR_ADB_SERIAL
./sdk/s1 usb auto
./sdk/tools/s1-vision-profile "$serial" status
./sdk/tools/s1-vision-profile "$serial" install
docker exec robot-dev-env-s1-adb-1 adb -s "$serial" reboot
# DJI USB 機器が再認識されてから実行
./sdk/s1 usb auto
./sdk/tools/s1-vision-profile "$serial" status
./sdk/tools/s1-sensor-test "$serial"
```

- バックアップは機体の /data/dji_scratch/bin/dji_scratch.py.bak と PC の dev-env/artifacts/s1-profile-*/ に保存します。既存の .bak は上書きしません。
- 原本の SHA-256 は下記の値です。原本または導入済みの内容に一致しないファイルは置換しません。
- 機体の /data/sdk.sh は 0755、dji_scratch.py は 0600 です。環境変数 HOME=/data を設定して機体の Python で構文検査し、同じディレクトリでファイルを置換します。
- socket_ctrl.init() の直後、常駐ループの前で sdk.sh を呼び出します。末尾は終了時にしか通りません。初期化時の待機は最長約 35 秒です。Scratch が再起動した場合にも適用されます。
- 既存の ADB 設定を使用し、ADB の有効化やネットワーク公開の設定は変更しません。/data/sdk-vision.log に実行結果を残します。

```text
4d3dc175f1b50bfb3f3a64ce0e053cd67f702c97c96c1f2f1f8c220335ee16bb
```

### 旧版の復旧（vision 専用）

```bash
./sdk/tools/s1-vision-profile "$serial" restore
./sdk/tools/s1-vision-profile "$serial" status
docker exec robot-dev-env-s1-adb-1 adb -s "$serial" reboot
# 再認識後
./sdk/s1 usb auto
./sdk/tools/s1-vision-profile "$serial" status
```

restore は原本を戻し、一致する sdk.sh を削除し、停止中の dji_vision を起動します。バックアップは残ります。起動処理だけを一時的に無効にする場合は、機体の /data/sdk.disabled を作成して再起動します。再適用時は自分で作成したこのファイルを取り除きます。

### dji_hdvt_uav を維持する理由

実機の /proc/net/unix とプロセスのファイル記述子を照合しました。再起動前は PID 234 が SDK の購読先 /duss/mb/0x900 を所有し、/dev/ttyS3 と音声出力 /dev/snd/pcmC0D0p を開いていました。PID やソケット番号は再起動で変わります。開いている機器の情報だけではシリアル上のデータ形式は判定できません。

実機版 ELF には subscribe_chassis_data、translate_chassis_esc_data_handler、translate_tag_rm_ns_imu_data_handler、translate_chassis_battery_data_handler、translate_servo_data_handler の文字列があります。SDK は配信後のデータを復号できます。機体側の受信処理、時刻の扱い、各サービスへの再配信、音声出力まで代替できていないため、dji_hdvt_uav は停止対象に含めていません。

### 旧版の導入試験の記録

2026 年 12 月 14 日に dji_vision だけを一時停止し、監視対象 10 件のうち残り 9 件は変更前と同じ状態でした。3 トピックを各 500 件受信しました。motion は 49.44 Hz、raw は 50.0 Hz、IMU と四輪 ESC の値は毎秒 45.08 回変化しました。起動スクリプトと sdk.sh を機体へ設置し、転送内容の一致を確認しました。

**再起動後に ADB を再接続し、導入時の構成を確認しました。** 再起動直後は USB 機器として認識されても ADB インターフェースがありませんでした。再接続後、起動 ID の変化、起動ログ、dji_vision の停止と他の 9 サービスの状態を確認しました。3 トピック各 500 件の試験に合格し、motion は 47.95 Hz、raw は 50.0 Hz、IMU と ESC の値はそれぞれ毎秒 47.75 回変化しました。これは PC での sdk.sh 再編集前に機体へ導入した構成での結果です。

再起動前に ADB が使用できても次の起動で維持されるとは限りません。復旧にも ADB を使用するため、再起動前に機体側で再接続できることを確認してください。

再接続後は次の順で構成、稼働状態、実測値を確認します。verify は再起動を行わず、設定ファイル、バックアップ、ログ、サービス状態の不一致で停止します。

```bash
./sdk/s1 usb auto
./sdk/tools/s1-vision-profile "$serial" verify
./sdk/tools/s1-sensor-test "$serial"
```

### HDVT の代替可否と実機再照合

**現在は dji_hdvt_uav を維持します。** 再接続した L1860 では PID 235 の FD 15 がソケット 3375 を所有し、/proc/net/unix で /duss/mb/0x900 と一致しました。FD 12 は PCM 再生、FD 16 は ttyS3 です。dji_sys は running、dji_vision は stopped でした。

| 機能 | 実機版 ELF と共有ライブラリで確認した根拠 | SDK の代替範囲 |
|---|---|---|
| 機体データの配信 | subscribe_chassis_data と IMU、ESC、電池の変換処理名 | SDK は 50 Hz の購読、復号、時刻付与、Zenoh 配信を担当。元データの別経路は未確立 |
| サービス間通信 | libduml_frwk.so の duss_mb_create_route_table と duss_event_send_sync、libduml_osal.so の duss_osal_msgq_receive | SDK はクライアント。純正の経路管理と他のプロセスへの配信は未実装 |
| シリアル | libduml_hal.so の duss_hal_uart_write、ttyS3 に関する SBUS 送信エラー文字列 | ttyS3 から IMU や ESC を直接読める根拠は得られていない |
| 音声 | PCMDataSender と PCM 再生用デバイス | SDK のマイク取得機能では再生を代替できない |

共有ライブラリが提供するシンボルの存在だけでは、呼び出しに必要なデータ構造、初期化順や実行中の担当範囲を確定できません。代替を再検討する際には、まず HDVT の出力に依存しない計測経路で四輪時刻、IMU、姿勢、電池の更新を同時に検証し、その他の純正サービスが必要とする通信を別途確認します。

### 2 サービスの同時停止試験と復旧

L1860 で dji_camera と dji_hdvt_uav を一時停止しました。各段階で OS の稼働時間は 12 回とも更新されました。両方を同時に止めたため、個々のサービスが復旧不良にどこまで関与したかは未確定です。

| 状態 | 機体フレーム | 四輪・IMU・電池 |
|---|---|---|
| 停止前 | 12 件中 12 件 | 各輪の時刻 12 種、電池 100% |
| 同時停止 | 12 件中 0 件 | 購読要求が send_failed。マイクは 2 秒間取得可能 |
| 両サービス再開 | 12 件中 12 件 | 車体部分は全件ゼロ。ジンバル部分には値あり |
| S1 通常再起動後 | 500 件の連続試験に合格 | 各輪の時刻 463 種、IMU 更新、再接続時の電池 98% |

起動状態が running でも計測できるとは限りません。復旧時は s1-sensor-test で各輪の時刻と IMU の更新を確認します。保存済みの 3 段階の JSON は次のコマンドで再集計できます。実機には接続しません。

```bash
./sdk/tools/s1-service-trial dev-env/artifacts/s1-service-trial-vm6ezsjp
```

**純正カメラを使う構成**　通常は両サービスを維持し、dji_vision のみ停止します。録音中のみ dji_camera を一時停止できます。SDK ライブ撮影時は minimal を適用します。付属の test_cam_hal にカメラのバッファー管理を任せ、FIFO 経由で SDK に渡します。機体の Hantro H1 で圧縮した映像を PC 側の Wi-Fi ゲートウェイで受け取り、ROS 2 の `camera/image_color/ffmpeg` から `ros-jazzy-ffmpeg-image-transport` で復号します。撮影条件は [API 第 21 節、受信と Lichtblick 表示は第 23 節](../../Technical/RoboMaster-S1/07-s1-api.md) を参照してください。


### USB 診断で純正サービスの最小構成を試す

通常の計測は Wi-Fi で `./sdk/s1 gateway --sensors` を使用します。以下のサービス診断ではゲートウェイを終了してから USB を接続して実行します。実機の起動ファイルは変更しません。状態の記録先は PC の dev-env/artifacts/s1-services で、USB シリアルと起動 ID ごとに分かれます。

```bash
serial=YOUR_ADB_SERIAL
./sdk/s1 services "$serial" status
./sdk/s1 services "$serial" minimal
./sdk/tools/s1-sensor-test "$serial"
# 純正アプリへ戻すとき
./sdk/s1 services "$serial" restore
```

minimal は vision、camera、sw_uav のうち実行中のものを順に停止し、各段階で ESC 時刻、加速度、電池電圧を検査します。検査失敗時は今回停止したサービスの再開を試みます。USB 切断などで復旧できなかった場合は再接続後に restore を実行します。restore は同じ起動中にツールが停止したものだけを再開します。今回の実機では vision は初めから停止中でした。

| 停止対象 | SDK で利用できる機能 | 制限 |
|---|---|---|
| dji_vision | 機体センサーの購読 | 純正画像認識なし |
| dji_camera | --mic-camera-off で PCM を取得 | 純正アプリでの撮影不可。SDK の --camera で実映像を取得 |
| dji_sw_uav | USB 経由の Zenoh 計測・車体指令 | 純正アプリの配信・ダウンロードに影響し得る |

復旧と再適用を実機で確認しました。再適用後は motion 49.63 Hz、raw 50 Hz、500 件の照合に成功し、各輪の時刻は 474 種でした。車体の初期化と停止応答は status 0 です。この構成では非ゼロ速度の指令は送っていません。

### HDVT の車体通信経路

```bash
./sdk/s1 hdvt-audit "$serial"
```

実機の /system/etc/dji.json にある vtair_service の vt_sdr_fc と vt_sdr_mdl は、どちらも flight 6、ESC 0～3、battery 0 の経路を ttyS3、921600 baud、v1 に設定しています。調査時は HDVT の PID 234 が ttyS3 と /duss/mb/0x900 を所有していました。どちらの設定表が使用中かは未確定です。

| UART3 カウンター増分（毎秒） | 購読前 | 購読中 | 解除後 |
|---|---:|---:|---:|
| 受信 | 19509 | 19779 | 19458 |
| 送信 | 5415 | 5411 | 5418 |

診断はカーネルの統計を読みます。ポートの直接読み取りは行いません。購読中の車体データは 20 件すべて有効でした。151 バイトを 50 Hz で新たに流す場合の毎秒 7550 バイトに比べて差は小さく、既存の受信データを HDVT が集約する可能性があります。通信量だけではペイロードは確定しません。

### 純正 HDVT と UART 直接受信の比較

**通常の走行と計測には純正 HDVT を使用します。** 車体通信、起動時初期化、車輪指令の受け渡しを純正に任せ、メカナム演算、Encoder 集計、Zenoh 配信を SDK で行います。直接受信は機体時刻が必要な静止計測や通信解析向けです。

同じ L1860 を静止させ、両方式を別々に実行して Zenoh の motion を各 800 件比較しました。時刻は機体内プログラムの単調時計です。配信間隔は通信の片道遅延を表しません。

| 項目 | 純正 HDVT ＋ SDK | UART 直接受信 |
|---|---|---|
| 有効データ | 800 / 800 | 800 / 800 |
| 受信周波数 | 49.56 Hz | 50.00 Hz |
| 各輪で異なる ESC 時刻 | 760 | 800 |
| ESC 時刻の実更新頻度 | 47.08 Hz | 50.00 Hz |
| 受信間隔の 95 パーセンタイル | 22.26 ms | 20.82 ms |
| 車体側の ms / μs 時刻 | 集約通知に含まれない | 取得可能 |
| 走行指令 | 浮上試験済み | 受信専用 |

UART 直接受信の最終試験では 22 秒で 1,099 件の車体通知を受信し、CRC エラーは 0 件でした。別の試行では 800 件中 2 区間で 40 ms の間隔があり、常に欠測がないとは限りません。開始前に純正 HDVT が初期化した MCU からの通知を利用しています。HDVT を止めたままの起動は未検証です。試験後はサービス再開だけでは車体値がゼロとなり、本体の通常再起動で復旧しました。minimal は HDVT を停止しません。

### CAN 記録との比較方法

[RoboStackS1 の受信処理](https://github.com/RoboMasterS1Challenge/robostacks1/blob/00bdd32154fc7cbe21a06779801bb7a06b991760/RoboStackS1_micro-ros/RoboStackS1_micro-ros.ino#L1420-L1590) と [フレーム再構成](https://github.com/RoboMasterS1Challenge/robostacks1/blob/00bdd32154fc7cbe21a06779801bb7a06b991760/RoboStackS1/robomaster_s1.c#L41-L96) を参照しました。CAN ID 0x202 の分割データを連結した後の形式と UART は DUML v1 のヘッダーと CRC が共通です。UART の 98,530 バイト中 98,529 バイトが 1,145 件の有効フレームに含まれ、個別の CAN ID や DLC は確認されませんでした。

| フレーム先頭からの位置（バイト） | CAN 参考例 | UART 実測 |
|---|---|---|
| 全長 | 111 | 176（ペイロード 163） |
| 四輪速度・角度・時刻 | 21・29・37 | 59・67・75 または 69・77・85 |
| 加速度・ジャイロ | 69・81 | 117・129 |
| 姿勢 | 97 | 145 |

起動によって購読 ID と電池・ESC の並びが変化しました。SDK は電圧、温度、残量、四輪の時計差で 2 配置を識別し、判定できない通知は採用しません。物理 CAN の実測は未実施です。実 UART の記録を 8 バイトずつに模擬分割すると、全 251 件が直接復号と一致しました。

```bash
./sdk/tools/s1-can-uart-check "$recording"
./sdk/s1 uart --replay "$recording"
# 別端末で再生用トピックを購読
./sdk/s1 client --prefix robot/s1/replay motion --count 50
```

再生には UART バイナリ記録を指定します。実験用の uart --serial は HDVT 停止中の初期化済み機体専用です。サービスを変更せず、ポートに書き込みません。純正運用では gateway --sensors を使用してください。

## GPU と圧縮処理の調査

### 実機の解析結果を再確認する

```bash
sdk/tools/s1-gpu-audit dev-env/artifacts/s1-firmware-RUmJbpzT dev-env/artifacts/s1-gpu-libs
sdk/tools/s1-gal-test "$(./sdk/s1 id)"
```

最初のコマンドは保存した ELF の依存関係とシンボルを調べます。2 番目は Wi-Fi で合成カラーバー 30 枚を圧縮し、全フレームが GC320 を通ったことと復号後の色を照合します。カメラ撮影は行いません。

dji_vision は libcnn.so の関数を参照し、libcnn.so に gemmlowp の NEON 演算が入っています。libduml_hal.so は libGAL.so の gc_2d_rotate_scale を参照します。これらの依存関係だけでは純正アプリが各フレームで使う経路までは特定できません。実機の HAL 問い合わせ結果は 2D=1、3D=0 でした。OpenCL は cl_stub でプラットフォームが 0 件です。SDK は [Vivante の 2D API 仕様](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/imx-processors/48206/1/i.MX_6_2D_API.pdf#page=93) と実機のライブラリを照合し、gcoSURF_FilterBlit を使います。

H1 は L1860 の Android 4.4.4 で確認した専用 ABI を使います。ファームウェア更新時は再検証してください。照合した H1 ライブラリの SHA-256 は次の通りです。

```text
40c80c34ecb5915a40612dfb3e382eccbe0de21f07bbb3fb7d054d17fe330f33
```

セットアップの既定ではユーザーアプリに graphics グループを付与しません。今回の実機では希望に従って S1_APP_GRAPHICS=ON を設定し、一般ユーザー UID 29051 に補助グループ 1003 を付与しています。これは全ユーザーアプリに適用されます。通常のカメラ配信と NEON 推論にはアプリ側の graphics 権限は不要です。

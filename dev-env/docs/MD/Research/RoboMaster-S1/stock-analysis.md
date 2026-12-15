# S1 純正プロセスの解析と切り替え試験

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

この文書は、L1860 実機の純正プロセスを調べた結果と、SDK が機体の起動にどう組み込まれ、純正のどのプロセスと関わり、どうすれば元に戻せるかをまとめた資料です。操作の手順は [ユーザーガイド](../../User/README.md) と [導入と復旧](../../Technical/RoboMaster-S1/04-robomaster-s1.md) を見てください。

## 対象機と基準バイナリ

この SDK の照合基準は、2026 年 12 月 14 日に L1860 実機から取得した `dji_hdvt_uav` です。この個体は Android 4.4.4、API 19、armeabi-v7a で動作しています。ELF は ADB で読み出し、PC 側の隔離コンテナで調べています。「純正アプリが起動するまで」と「撮像と通信の調査結果」に載せたプロセスの状態は、SDK の起動設定を入れていない純正の起動状態で採取した値です。

| 項目 | 実機の記録 |
|---|---|
| パスとサイズ | `/system/bin/dji_hdvt_uav`、747,432 バイト |
| SHA-256 | `19d957e93672ce105d09eec509ec2fb873c8eb69a9287e0a505a6438538b2b38` |
| 保存先 | `dev-env/artifacts/s1-firmware-RUmJbpzT/` |
| 取得内容 | 純正アプリ 4 本、共有ライブラリ 14 本、Android リンカー 1 本。計 19 本のハッシュを照合済み |

別の個体や更新後の機体を扱うときは、最初に SHA-256 を照合します。ハッシュが異なる場合は記録を分け、その個体の起動定義とライブラリを改めて調べます。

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

`disabled` は、所属クラスの一括起動から外すための指定です。この機体では、明示的な開始要求によって複数のサービスが稼働しています。復旧できたかどうかを判定するときは、状態をサービス名ごとに比べ、純正の起動状態でも停止している項目（この機体では dji_hdvt_cls）を区別します。起動スクリプトの再実行や全サービスの一括起動は行いません。

## 撮像と通信の調査結果

| 実行ファイル | 実機の状態と依存関係 | この結果からは決められないこと |
|---|---|---|
| dji_camera | 起動中。プロセスの FD 55 が /dev/video0 を指す。libduml_ffremux、libon2_base_common、libtinyalsa に依存 | 映像形式、同時読出し可否、符号化を行う場所 |
| dji_vision | 起動中。OpenCV の VideoCapture、cvEncodeImage を参照。libcnn に依存 | カメラから直接受け取るか、別プロセスから受け取るか |
| dji_hdvt_uav | 起動中。libduml_databuffer の公開シンボルと 14 件一致。PCMDataSender を参照 | 個々のバッファが音声用か映像用か、転送先 |
| dji_network | 起動中。libwpa_client と wpa_ctrl 系関数を参照 | 実際の映像送信を担当するかどうか |

[DJI 製品仕様](https://www.dji.com/robomaster-s1?from=landing_page&site=brandsite) の録画解像度やフレームレートからは、Linux のデバイス形式やネットワークの伝送形式は決まりません。表の FD 番号や PID は調査時点の値です。

### 共通ライブラリを介した依存関係

各行は実行ファイルが参照する外部名と、各共有ライブラリが公開する名前との一致数です。実行時に呼ばれた回数ではありません。

| プロセス | 外部名の総数 | libduml_frwk | libduml_osal | libduml_databuffer |
|---|---:|---:|---:|---:|
| dji_camera | 236 | 32 | 24 | 0 |
| dji_vision | 470 | 14 | 19 | 0 |
| dji_hdvt_uav | 286 | 48 | 21 | 14 |
| dji_network | 163 | 17 | 8 | 0 |

調べた 4 本のうち、libduml_databuffer に直接依存するものは dji_hdvt_uav だけです。カメラと伝送の間にこのライブラリを使った共有経路があるとは断定できません。確かめるときは、取得時の inventory.txt、依存関係の report.txt、比較結果の comparison.txt を組み合わせて読みます。

### 追加で取得した共有ライブラリ

`--runtime` を指定すると、前表の 3 本に加えて次の 8 本を保存します。表では拡張子 `.so` を省きました。

| 取得したファイル | ELF の動的依存から確認したこと |
|---|---|
| libduml_util、libduml_hal | 調査した純正アプリ 4 本に共通。hal は Hantro の画像・映像関連ライブラリも参照 |
| libduml_buffer、libon2_base_common | いずれも hal の依存先。libduml_buffer と libduml_databuffer は別ファイル |
| libduml_dsocket、libduml_ffremux | カメラが両方を参照。ネットワーク管理プロセスも ffremux を参照 |
| libtinyalsa、libopencv_java | 前者はカメラと伝送プロセス、後者は画像認識プロセスの依存先 |

例えば hal が映像エンコーダーに依存することは確認できましたが、どのプロセスがどの形式で符号化するかは未確認です。また、取得したファイルだけでは、すべての依存先はそろいません。SDK から DJI 専用の共有ライブラリを直接呼ぶために必要な引数、メモリ管理、初期化順も検証していません。

### PC での SDK 互換試験

実機の検索パスには libandroid.so がありません。SDK は、センサーを要求されたときにだけこのライブラリを開き、必要な関数がそろったときに初期化します。legacy 版が必ず必要とする依存先は libc、libm、libdl の 3 本です。通常の Android でセンサーを使う場合も、取得できた項目だけを配信します。

```bash
s1 build samples/robomaster-s1 legacy
s1 firmware device "$serial" --runtime
# device_dir は上の出力先、public_dir は公開版を解析したディレクトリ
./sdk/tools/s1-compare "$device_dir" "$public_dir" > "$device_dir/comparison.txt"
./sdk/tools/s1-legacy-test "$device_dir"
```

この試験では、ホストの qemu-arm-static、Docker、robot-dev-android:ndk-r28c を使います。実行ファイルは QEMU_ARM_STATIC で明示できます。--runtime を指定すると、32 bit の linker と上記 3 ライブラリが abi/system に追加で保存されます。試験では空の Android プロパティ領域を用意し、隔離したループバック宛てに 2 周期ずつ送信します。通常起動と --sensors の両方で正常終了し、後者ではセンサーが利用できないことを通知します。この試験で確かめられるのは、PC 上での起動と送信処理です。実機での実行、Wi-Fi 越しの受信、映像取得を検証するには、別の試験が必要です。

## 実機の適合判定

[ADB 接続方法](../../Technical/RoboMaster-S1/04-robomaster-s1.md)に従って USB で接続します。機体を静止させ、純正アプリで録画を終了したうえで、復旧用の USB 接続は維持しておいてください。

```bash
s1 devices
serial=YOUR_ADB_SERIAL
s1 inventory "$serial"
s1 probe "$serial"
```

inventory は読み取り専用なので、API を判定する前でも実行できます。結果は dev-env/artifacts/s1-inventory-*.txt に保存されます。GUI では RoboMaster S1 → Inspect stock services から実行します。

1. API 16 未満、または非対応の ABI であれば、転送を中止します。API 16〜20 の場合は ARMv7 の legacy 版を選びます。
2. capture nodes and owners の欄で、実際の /dev/videoN とそれを保有するプロセスを照合します。複数候補、権限不足、専用 ISP、ノードなしのいずれかに当たる場合は、番号を決め打ちしません。
3. service name → executable と init states を突き合わせます。定義が見えない場合や、独自スクリプト起動、別名の場合は、サービスを止める対象にしません。

## 自作アプリと純正サービスの境界

SDK の自作アプリを機体で動かす経路は二つあります。一つは Wi-Fi の Launcher から起動する経路で、機体への組み込み方は「SDK 用の起動設定」の節に書いてあります。もう一つは ADB シェルから実行する [USB の経路](legacy-usb.md) で、こちらは機体の起動ファイルを書き換えません。どちらの経路でも、純正の起動定義と /system のバイナリはそのまま残ります。USB の経路の通信試験では SDK 独自の UDP 17651 を使います。純正の映像伝送やシステム管理を置き換える機能はありません。次の図は USB の経路を表しています。

```mermaid
flowchart TB
  U["自作 update"] --> T["s1_node"]
  T -->|Wi-Fi UDP| P["PC ・ ROS 2 / Zenoh / MCAP"]
  V["V4L2 ・ JPEG/MJPEG 対応時"] --> C["s1_snapshot"]
  C -->|ADB で単発回収| J["PC ・ JPEG"]
```

### L1860 のカメラ試験結果

この個体では直接撮影を再試行しないでください。純正 dji_camera が /dev/video0 を所有しています。形式照会で得た候補は YUYV、NV12、NV21、BYR2 で、H.264 は含まれていません。純正プロセスの中に圧縮映像があるかどうかは未確認です。

NV12 の報告値は 1280×720、stride 1920、sizeimage 1,382,432 バイトでした。この sizeimage は、同じ stride で連続配置した場合に必要な 2,073,600 バイトを下回ります。直接撮影の試験では、途中で USB が切断され、稼働時間がリセットされていたことから、機体が再起動したと判断しました。原因は特定できていません。復帰後、監視対象の純正サービス 10 件は試験前と同じ状態でした。

SDK は、バッファを確保する前にこの配置を拒否します。変換と配信は、[H.264 の独立試験](../../Technical/RoboMaster-S1/07-s1-api.md) を使えばカメラを開かずに確かめられます。

## ファームウェア配布状況と個体差の確認

[DJI ダウンロードセンター](https://www.dji.com/downloads/products/robomaster-s1) の [2020-09-16 付リリースノート](https://dl.djicdn.com/downloads/robomaster-s1/20200916/RoboMaster%20S1%20release%20note%20EN%202020.9.16.pdf) には v00.06.0500 が記録されています。ただし、これは最新バージョンと判定する根拠にはなりません。公開資料からは、S1 用と照合できる更新イメージ本体を取得できていません。

[別の S1 実機の互換性記録](https://github.com/pierluigizagaria/robomaster-s1-hacks/blob/main/docs/FIRMWARE-COMPATIBILITY.md) に掲載された dji_hdvt_uav の SHA-256 は `19d957e93672ce105d09eec509ec2fb873c8eb69a9287e0a505a6438538b2b38` で、この実機と一致します。ただし、ハッシュだけではファームウェア全体のリリース番号は分かりません。

比較用の [collabnix 公開版](https://github.com/collabnix/robomaster/blob/2c456261251d561a3e0c43e2a0f7f82bf23f6418/dji_hdvt_uav) は 739,236 バイトで、SHA-256 は `da1ccac46c2c56a70af21f6b0da747e84040ba2ea850a29e07af27bc3c21c90f` です。公開版の外部参照名 285 件はすべて実機版にもあり、実機版にだけ rewind があります。公開版の解析で得たアドレスや処理内容を、実機版にそのまま当てはめることはできません。

### カメラと通信に関係する ELF の比較

Android NDK イメージを用意した環境で、次のどちらかを実行します。

```bash
# 展開済みの system/bin または bin を含むディレクトリを指定
s1 firmware directory /path/to/extracted-root

# または認可済みの ADB 接続から実機と同じ範囲を取得する
s1 firmware device YOUR_ADB_SERIAL --runtime
# 出力先を device_dir に設定して取得ファイルを検証する
(cd "$device_dir" && sha256sum -c SHA256SUMS)
```

[解析スクリプト](../../../../../sdk/tools/s1-firmware) は、標準で dji_camera、dji_vision、dji_network、dji_hdvt_uav と、libduml の frwk、osal、databuffer を取得します。`--runtime` を指定すると、追加の共有ライブラリと互換試験用の実行環境も取得します。更新パッケージ自体の展開や、端末の書き換えは行いません。取得したファイルは dev-env/artifacts/s1-firmware-*/ に保管し、ハッシュ、ELF の形式、依存ライブラリ、関連するインポートを report.txt に出力します。ファイルの解析は、ネットワークを無効にしたコンテナの中で行います。なお、シンボルが存在するというだけでは、起動時に使われるかどうかや通信内容は確定しません。

## SDK 用の起動設定

ここで扱う起動設定は、この L1860 の Android 4.4.4 を対象にしています。SDK は init.rc にも /system にも手を加えず、/data にある純正の Scratch 起動スクリプトへ呼び出しを 1 か所足すことで、機体の起動に組み込まれます。Launcher が動いている間は、純正の画像認識とカメラが止まります。自作アプリや Zenoh は、必要なときに PC から起動します。

```mermaid
flowchart TD
  A["Android init"] --> B["純正サービス群"]
  B --> C["dji_scratch.py の初期化"]
  C --> D{"復旧マーカーの判定"}
  D -->|マーカーあり| I["Launcher を起動しない"]
  D -->|マーカーなし| E["s1_wifi を起動"]
  E --> W["純正サービス 7 件の稼働を待つ"]
  W --> L["TLS の待受を準備"]
  L --> J["s1_restore が dji_vision、dji_camera を停止"]
  B --> F["dji_hdvt_uav は稼働を続ける"]
  F --> G["IMU・ESC・姿勢・電池"]
  G --> H["SDK のセンサー購読"]
```

### Scratch の起動フック

`s1 setup` は、USB で接続した機体の /data/dji_scratch/bin/dji_scratch.py に Launcher の呼び出しを足します。足す位置は、常駐ループ `while not G_SCRIPT_FINISH:` の直前です。ループより後ろは Scratch の終了時にしか通らないので、ここに入れてあります。純正サービス dji_scratch がこのスクリプトを実行するたびに、フックも実行されます。

フックは、/data/s1-launcher/s1_wifi があるときだけ働きます。まず復旧マーカーを調べ、マーカーがあれば Launcher を起動せずに「S1 SDK skipped for recovery」をログに残します。マーカーがなければ、/data/s1-launcher を作業ディレクトリにして s1_wifi を起動し、終了を待たずに Scratch の常駐ループへ進みます。フックの中で例外が起きた場合は、ログに記録するだけで、Scratch の起動は続きます。

復旧マーカーと判定されるのは、次のどれかに当たるときです。判定の関数はフックの中にそのまま埋め込んであるので、Launcher の実行ファイルが壊れていても働きます。

- /data/sdk.disabled がある。
- /sdcard/S1SAFE.TXT がある。
- カードがマウントされていなくても、SD デバイス /dev/block/mmcblk1 の FAT32 の最上位に S1SAFE.TXT がある。読み取り専用で、ディレクトリの情報だけを調べます。
- /sys/block/mmcblk1/device/type の値が SD ではない。

カードのデバイスが現れるのを、0.2 秒おきに 5 回まで待ちます。それでも現れなければ、マーカーなしとして扱います。

setup が機体に置くファイルは次のとおりで、転送のたびに読み戻して内容を照合します。dji_scratch.py は、機体の Python で構文を検査してから、同じディレクトリの中で置き換えます。

| 機体のパス | 所有者とモード | 内容 |
|---|---|---|
| /data/dji_scratch/bin/dji_scratch.py | root、0600 | 純正スクリプトに起動フックを足したもの |
| /data/s1-launcher | root、0711 | Launcher のディレクトリ |
| /data/s1-launcher/s1_wifi | root、0700 | Launcher の実行ファイル |
| /data/s1-launcher/key | root、0600 | ペアリング鍵 32 バイト |
| /data/s1-launcher/work | UID 29051、0700 | ユーザーアプリの配置先 |

SDK 導入前の起動スクリプトは、PC の `dev-env/artifacts/s1-pair/<ID>/original/dji_scratch.py.bak` に保存します。PC のバックアップを失った場合も、USB 接続で `s1 setup` を実行すると、機体のスクリプトから既知の SDK 変更を取り除き、SHA-256 を照合してこのファイルを再作成します。既存の保存内容と一致しない場合は上書きせず、機体への書き込みも中止します。

既知の SDK 変更済み機体では、再セットアップ時に現状のコピーを保存しません。未導入の機体や未知の変更がある機体では、実行直前のファイルを PC の `dev-env/artifacts/s1-pair/<ID>/setup-*/` に manifest.json と一緒に退避します。setup が対象にするのは、USB で 1 台だけつながっている L1860、API 19 の機体です。機体の dji_scratch.py が既知の内容でなければ、退避だけを残して機体には何も書きません。照合の基準にしている純正の dji_scratch.py の SHA-256 は次の値です。

```text
4d3dc175f1b50bfb3f3a64ce0e053cd67f702c97c96c1f2f1f8c220335ee16bb
```

導入前の dji_scratch.py が既知の ADB 起動設定を含む版だった場合は、その内容を 1 バイトも変えずにフックだけを足し、撤去のときもその版へ戻します。復旧マーカーがあるとき、または /data/sdk.disabled があるときは、setup は導入を中止します。

### Launcher が純正サービスを止める手順

s1_wifi は root で起動し、次の順に進みます。純正サービスを止めるのは、待受の準備ができてからです。

1. dji_camera、dji_vision、dji_sw_uav、dji_hdvt_uav、dji_sys、dji_monitor、dji_network の 7 件が running になるのを、1 秒おきに 25 回まで待ちます。そろわないとき、または /data/sdk.disabled があるときは、何も止めずに終了します。
2. 権限を落とす前に、監視プロセス s1_restore と、カメラ用、マイク用の補助プロセスを分けておきます。
3. 鍵を読み込み、UID 29051 に切り替わります。
4. wlan0 のアドレスで TCP 38652 の TLS 待受を開きます。
5. 最初の接続を受け付ける前に、s1_restore へ停止を依頼します。s1_restore は dji_vision、dji_camera の順に `ctl.stop` を送り、それぞれ stopped になるのを最大 5 秒待ちます。
6. 両方が stopped になったら接続の受け付けを始めます。12 秒以内に完了の通知が来なければ、Launcher は終了します。

止める対象は dji_vision と dji_camera の 2 件に固定されていて、PC からサービス名や操作を指定する手段はありません。dji_sw_uav、dji_network、dji_hdvt_uav は止めません。s1_restore は、この 3 件が running であること、/data/sdk.disabled がないこと、Launcher が生きていることを、停止のたびに確かめます。対象が running でなかった場合も含めて、条件が一つでも欠ければ、そこで停止をやめます。

s1_restore は 0.25 秒おきに Launcher の生存を調べます。Launcher が終了したとき、または停止の途中で失敗したときは、自分が停止を要求した対象だけを逆の順（dji_camera、dji_vision）に `ctl.start` で再開します。再開は対象ごとに 3 回まで試します。PC でユーザーアプリを終了しても Launcher は常駐を続けるので、それだけでは純正サービスは再開されません。s1_restore 自体の異常終了と、Launcher のハングは検出できません。実機で自動の再開が働くことは、まだ検証していません。

Launcher が dji_camera を止めている間、SDK のライブ撮影は、カメラのバッファー管理を機体付属の test_cam_hal に任せ、FIFO 経由でフレームを受け取ります。dji_camera が stopped でなければ、撮影は始まりません。機体の Hantro H1 で圧縮した映像は PC 側の Wi-Fi ゲートウェイで受け取り、ROS 2 の `camera/image_color/ffmpeg` から `ros-jazzy-ffmpeg-image-transport` で復号します。撮影条件は [API 第 21 節、受信と Lichtblick 表示は第 23 節](../../Technical/RoboMaster-S1/07-s1-api.md) を見てください。

| 停止対象 | SDK で利用できる機能 | 制限 |
|---|---|---|
| dji_vision | 機体センサーの購読 | 純正画像認識なし |
| dji_camera | --mic-camera-off で PCM を取得 | 純正アプリでの撮影不可。SDK の --camera で実映像を取得 |

### サービスの状態と起動後の検査

| サービス | 純正起動・Launcher を起動しないとき | Launcher の待受準備完了後 |
|---|---|---|
| dji_camera、dji_vision | running | stopped |
| dji_sw_uav、dji_network、dji_hdvt_uav | running | running |
| dji_scratch、dji_monitor、dji_sys、dji_blackbox | running | running |
| dji_hdvt_cls | stopped | stopped |

通常の計測では、Wi-Fi で `s1 gateway --sensors` を使います。USB から状態を調べるときは、ゲートウェイを終了してから次を実行します。どちらのコマンドも、サービスの状態と起動ファイルを変更しません。

```bash
s1 usb auto
s1 devices
serial=YOUR_ADB_SERIAL
s1 services "$serial" status
# gateway を終了してから実行
s1 services "$serial" verify-boot
```

status は dji サービスの状態を JSON で表示します。verify-boot は、上の表の右の列どおりになっていること（dji_hdvt_cls を除く 9 件）と、s1_wifi と s1_restore の両方が動いていることを調べます。続けてセンサーを 12 回読み、各輪の ESC 時刻が 8 種以上、加速度が 3 種以上に変化していること、全件で車体データが有効で電池電圧が入っていることを確かめます。検査の間に起動 ID かサービスの状態が変わった場合は失敗になります。排他用のロックは PC の dev-env/artifacts/s1-services に、USB シリアルと起動 ID ごとに作られます。

L1860 で再起動した直後は、USB 機器として認識されていても ADB インターフェースがありませんでした。再起動の前に ADB が使えていても、次の起動で維持されるとは限りません。USB での保守にも ADB を使うので、再起動を伴う操作の前に、`s1 usb auto` で再接続できることを確かめておいてください。

### sdk.sh による起動前の確認

リポジトリの sdk/robot/s1/sdk.sh と sdk/tools/sdk.sh は同じ内容で、機体では /data/sdk.sh に置いて使います。このスクリプトはサービスを止めません。L1860 の API 19 であることを確かめたうえで、Launcher が待つのと同じ 7 件が running になるのを 1 秒おきに 25 回まで待ち、そろえば「SDK profile ready」を、そろわなければ足りないサービスの名前を出力します。/data/sdk.disabled があれば、何もせずに終了します。

旧 SDK の一部の機体では、Launcher とは別に sdk.sh を呼び出す処理が入っています。SDK は機体から読み取ったファイルの SHA-256 でこの版を識別し、旧 SDK の処理を除いた結果が既知の純正版と一致することを確認してから復元します。場所は socket_ctrl.init() の直後で、/data/sdk.sh があり /data/sdk.disabled がないときに、最長 35 秒の制限付きで実行し、出力を /data/sdk-vision.log に残します。

setup は sdk.sh を機体に置きません。機体にこのフックと sdk.sh が既に入っていて、内容がリポジトリのものと一致する場合は、そのまま残して Launcher のフックをその後ろに足します。内容が一致しない sdk.sh がある機体では、setup は導入を中止します。sdk.sh とそのフックを機体に入れるのは `sdk/tools/s1-vision-profile` の install で、Launcher のフックが入った機体に対しては書き込みを拒否します。同じツールの verify は dji_vision と dji_camera が running であることを条件にしているので、Launcher が待受を始めた後は通りません。

## 純正の起動状態に戻す

戻し方は、影響の小さい順に四つあります。microSD と USB の一時停止は Launcher を起動させないだけで、鍵、アプリ、起動フックは機体に残ります。撤去は、起動フックも含めて SDK のファイルを取り除きます。手順の詳細と、うまくいかないときの見直し方は、[導入と復旧の第 5 節](../../Technical/RoboMaster-S1/04-robomaster-s1.md) にあります。

| 方法 | 機体で変わるもの | ADB | 再起動 |
|---|---|---|---|
| microSD のマーカー | なし。カードに S1SAFE.TXT を置く | 不要 | 電源を切ってカードを挿し、起動する |
| USB の一時停止 | /data/sdk.disabled の作成・削除 | 必要 | コマンドが再起動する |
| サービスの再開 | 停止中の dji_vision、dji_camera、dji_sw_uav を起動 | 必要 | しない |
| 撤去 | dji_scratch.py を戻し、SDK のファイルを削除 | 必要 | コマンドが再起動する |

### microSD で Launcher を起動しない

FAT32 の microSD の最上位に空のファイル S1SAFE.TXT があると、起動フックは Launcher を起動しません。次のコマンドは PC にマウントしたカードだけを操作し、機体には接続しません。パスは実際のマウント先に置き換えてください。

```bash
s1 pause /media/user/S1
s1 restore-check /media/user/S1
# SDK を再開する場合のみ
s1 resume /media/user/S1
```

pause は S1SAFE.TXT を作り、resume は削除し、restore-check はあるかどうかを表示するだけです。カードに対する restore は pause と同じ動作です。同じ名前で中身のあるファイルが既にある場合は、どのコマンドも変更しません。カードは機体の電源を切った状態で挿します。起動フックがマーカーを調べるのは Scratch の起動時だけなので、起動した後に挿しても、動いている Launcher は止まりません。

### USB で起動を一時停止する

**注意｜次のコマンドは機体を再起動します。**

```bash
s1 pause --usb
# SDK を再開する場合のみ
s1 resume --usb
```

pause --usb は機体に /data/sdk.disabled を作り、読み戻して照合してから再起動します。このファイルがあると、起動フックは Launcher を起動せず、sdk.sh の呼び出しも行われません。resume --usb はファイルを削除して再起動します。どちらも Launcher が導入済みの機体だけを対象にし、実行前に機体のファイルを PC へ退避します。

/data/sdk.disabled には、このコマンドが作ったことを示す 1 行が入ります。内容の違う同名のファイルが機体にある場合、pause と resume は変更せずに中止し、撤去でもそのファイルは削除しません。自分で作った /data/sdk.disabled は、自分で取り除いてください。

### 停止したままのサービスを再開する

Launcher が動いていないのに dji_vision や dji_camera が stopped のままになっているときは、USB から再開します。Launcher の稼働中に実行すると、再開したカメラが SDK の撮影と競合します。先に microSD か USB の一時停止で Launcher を起動しない状態にしてから使ってください。

```bash
s1 services "$serial" status
# 停止中の対象がある場合のみ
s1 services "$serial" recover
s1 services "$serial" status
```

recover は、dji_vision、dji_camera、dji_sw_uav のうち running でないものだけに `ctl.start` を送り、2 秒後に running になったかを調べます。順序は dji_sw_uav、dji_camera、dji_vision です。起動ファイルは変更せず、機体も再起動しません。dji_hdvt_cls は純正の起動状態でも stopped なので、これが stopped というだけで失敗とは判定しません。

サービスが running に戻っても、計測できるとは限りません。再開した後は、次のコマンドで各輪の時刻と IMU が更新されているかを確かめます。

```bash
./sdk/tools/s1-sensor-test "$(s1 id)"
```

### SDK を撤去する

**注意｜次のコマンドは機体を再起動します。配布済みのアプリと機体のペアリング鍵も削除されます。**

```bash
s1 restore-check --usb
# 照合に成功し、撤去する場合のみ
s1 restore --usb
```

restore-check --usb は機体に何も書かず、機体のファイルを PC の `dev-env/artifacts/s1-pair/<ID>/restore-check-*/` に退避して、復元元と現在の dji_scratch.py の SHA-256 を表示します。ペアリング鍵のない機体では、退避先の `<ID>` に `unpaired-<USB シリアル>` を使います。新しい機体 ID を作るのは setup のときです。restore --usb は次の順に進みます。

1. 機体のファイルを PC に退避します。
2. pause --usb が作った /data/sdk.disabled があれば削除します。
3. dji_scratch.py を導入前の内容に戻し、読み戻して照合します。
4. /data/sdk.sh、/data/sdk-vision.log、dji_scratch.py.bak のうち、内容が既知のものを削除します。内容が一致しないファイルは残します。
5. s1_wifi、鍵、配布済みのアプリを削除し、空になったディレクトリを取り除きます。ほかのファイルが入っているディレクトリは残します。
6. 機体を再起動し、PC 側の鍵と登録アドレスを削除します。

再起動した後は、純正アプリで接続と映像を確かめます。もう一度 Wi-Fi で開発するときは setup からやり直します。

## HDVT と車体通信の調査

### dji_hdvt_uav を維持する理由

実機の `/proc/net/unix` とファイル記述子を照合した結果、1 回目の起動ではPID 234 が SDK の購読先 /duss/mb/0x900 を所有し、/dev/ttyS3 と音声出力 /dev/snd/pcmC0D0p を開いていました。別の起動では、PID 235 の FD 15 がソケット 3375 を所有しており、/proc/net/unix で /duss/mb/0x900 と一致しました。FD 12 は PCM 再生、FD 16 は ttyS3 です。このとき dji_sys は running、dji_vision は stopped でした。PID やソケット番号は再起動で変わります。また、開いている機器の情報だけでは、シリアル上のデータ形式は判定できません。

実機版 ELF には subscribe_chassis_data、translate_chassis_esc_data_handler、translate_tag_rm_ns_imu_data_handler、translate_chassis_battery_data_handler、translate_servo_data_handler の文字列があります。SDK は配信後のデータを復号できますが、機体側の受信処理、時刻の扱い、各サービスへの再配信、音声出力までは代替できていません。そのため、dji_hdvt_uav は停止対象に含めていません。

### HDVT の代替範囲

| 機能 | 実機版 ELF と共有ライブラリで確認した根拠 | SDK の代替範囲 |
|---|---|---|
| 機体データの配信 | subscribe_chassis_data と IMU、ESC、電池の変換処理名 | SDK は 50 Hz の購読、復号、時刻付与、Zenoh 配信を担当。元データの別経路は未確立 |
| サービス間通信 | libduml_frwk.so の duss_mb_create_route_table と duss_event_send_sync、libduml_osal.so の duss_osal_msgq_receive | SDK はクライアント。純正の経路管理と他のプロセスへの配信は未実装 |
| シリアル | libduml_hal.so の duss_hal_uart_write、ttyS3 に関する SBUS 送信エラー文字列 | ttyS3 から IMU や ESC を直接読める根拠は得られていない |
| 音声 | PCMDataSender と PCM 再生用デバイス | SDK のマイク取得機能では再生を代替できない |

共有ライブラリがシンボルを提供しているというだけでは、呼び出しに必要なデータ構造、初期化順、実行中の担当範囲を確定できません。代替をもう一度検討するときは、まず HDVT の出力に依存しない計測経路で、四輪時刻、IMU、姿勢、電池の更新を同時に検証します。そのうえで、ほかの純正サービスが必要とする通信を別に調べます。

### dji_camera と dji_hdvt_uav の同時停止試験

L1860 で dji_camera と dji_hdvt_uav を同時に一時停止して測った結果です。この試験では全区間で dji_vision が止まっていました。各段階で OS の稼働時間は 12 回とも更新されています。両方を同時に止めたため、個々のサービスが復旧不良にどこまで関与したかは未確定です。

| 状態 | 機体フレーム | 四輪・IMU・電池 |
|---|---|---|
| 停止前 | 12 件中 12 件 | 各輪の時刻 12 種、電池 100% |
| 同時停止 | 12 件中 0 件 | 購読要求が send_failed。マイクは 2 秒間取得可能 |
| 両サービス再開 | 12 件中 12 件 | 車体部分は全件ゼロ。ジンバル部分には値あり |
| S1 通常再起動後 | 500 件の連続試験に合格 | 各輪の時刻 463 種、IMU 更新、再接続時の電池 98% |

両サービスを再開して running に戻った段階でも、車体の値はゼロでした。保存済みの 3 段階の JSON は PC 上で再集計できます。

```bash
./sdk/tools/s1-service-trial dev-env/artifacts/s1-service-trial-vm6ezsjp
```

### HDVT の車体通信経路

```bash
s1 hdvt-audit "$serial"
```

実機の /system/etc/dji.json にある vtair_service の vt_sdr_fc と vt_sdr_mdl は、どちらも flight 6、ESC 0～3、battery 0 の経路を ttyS3、921600 baud、v1 に設定しています。測定したときは、HDVT の PID 234 が ttyS3 と /duss/mb/0x900 を所有していました。どちらの設定表が使われているかは未確定です。

| UART3 カウンター増分（毎秒） | 購読前 | 購読中 | 解除後 |
|---|---:|---:|---:|
| 受信 | 19509 | 19779 | 19458 |
| 送信 | 5415 | 5411 | 5418 |

診断にはカーネルが集計した UART の統計を使います。購読中の車体データは 20 件すべて有効でした。表の差は、151 バイトを 50 Hz で新たに流す場合の毎秒 7550 バイトに比べて小さく、既存の受信データを HDVT が集約する可能性があります。ただし、通信量だけではペイロードは確定しません。

### 純正 HDVT と UART 直接受信の比較

通常の走行と計測には純正 HDVT を使います。車体通信、起動時の初期化、車輪指令の受け渡しは純正に任せ、メカナム演算、Encoder 集計、Zenoh 配信を SDK で行います。直接受信は、機体時刻が必要な静止計測や通信解析のための方式です。

同じ L1860 を静止させ、両方式を別々に実行して、Zenoh の motion を各 800 件比べました。配信間隔は機体内プログラムの単調時計で測りました。通信の片道遅延は未計測です。

| 項目 | 純正 HDVT ＋ SDK | UART 直接受信 |
|---|---|---|
| 有効データ | 800 / 800 | 800 / 800 |
| 受信周波数 | 49.56 Hz | 50.00 Hz |
| 各輪で異なる ESC 時刻 | 760 | 800 |
| ESC 時刻の実更新頻度 | 47.08 Hz | 50.00 Hz |
| 受信間隔の 95 パーセンタイル | 22.26 ms | 20.82 ms |
| 車体側の ms / μs 時刻 | 集約通知に含まれない | 取得可能 |
| 走行指令 | 浮上試験済み | 受信専用 |

UART 直接受信の最終試験では、22 秒で 1,099 件の車体通知を受信し、CRC エラーは 0 件でした。ただし、別の試行では 800 件中 2 区間で 40 ms の間隔があり、常に欠測がないとは限りません。この方式は、開始前に純正 HDVT が初期化した MCU からの通知を利用しています。HDVT を止めたままの起動は未検証です。試験の後は、サービスを再開しただけでは車体値がゼロとなり、本体を通常どおり再起動して復旧しました。なお、Launcher は HDVT を停止しません。

### CAN 記録との比較方法

[RoboStackS1 の受信処理](https://github.com/RoboMasterS1Challenge/robostacks1/blob/00bdd32154fc7cbe21a06779801bb7a06b991760/RoboStackS1_micro-ros/RoboStackS1_micro-ros.ino#L1420-L1590) と [フレーム再構成](https://github.com/RoboMasterS1Challenge/robostacks1/blob/00bdd32154fc7cbe21a06779801bb7a06b991760/RoboStackS1/robomaster_s1.c#L41-L96) と照らし合わせました。CAN ID 0x202 の分割データを連結した後の形式と UART とでは、DUML v1 のヘッダーと CRC が共通です。UART の 98,530 バイトのうち 98,529 バイトが 1,145 件の有効フレームに含まれており、個別の CAN ID や DLC は見つかっていません。

| フレーム先頭からの位置（バイト） | CAN 参考例 | UART 実測 |
|---|---|---|
| 全長 | 111 | 176（ペイロード 163） |
| 四輪速度・角度・時刻 | 21・29・37 | 59・67・75 または 69・77・85 |
| 加速度・ジャイロ | 69・81 | 117・129 |
| 姿勢 | 97 | 145 |

購読 ID と電池・ESC の並びは、起動のたびに変わることがあります。SDK は電圧、温度、残量、四輪の時計差から 2 配置を識別し、判定できない通知は採用しません。物理 CAN の実測は未実施です。実 UART の記録を 8 バイトずつに模擬分割した試験では、全 251 件が直接復号と一致しました。

```bash
./sdk/tools/s1-can-uart-check "$recording"
s1 uart --replay "$recording"
# 別端末で再生用トピックを購読
s1 client --prefix robot/s1/replay motion --count 50
```

再生には UART のバイナリ記録を指定します。実験用の uart --serial は、HDVT 停止中の初期化済み機体専用です。サービスは変更せず、ポートにも書き込みません。純正運用では gateway --sensors を使ってください。

## GPU と圧縮処理の調査

### 実機の解析結果を再確認する

```bash
sdk/tools/s1-gpu-audit dev-env/artifacts/s1-firmware-RUmJbpzT dev-env/artifacts/s1-gpu-libs
sdk/tools/s1-gal-test "$(s1 id)"
```

`s1-gpu-audit` は保存済みの ELF から依存関係とシンボルを抽出します。`s1-gal-test` は Wi-Fi 経由で機体に合成カラーバー 30 枚の圧縮を要求し、GC320 を通過したフレーム数と復号後の色を確認します。

dji_vision は libcnn.so の関数を参照しており、その libcnn.so には gemmlowp の NEON 演算が入っています。また、libduml_hal.so は libGAL.so の gc_2d_rotate_scale を参照します。ただし、これらの依存関係だけでは、純正アプリが各フレームで使う経路までは特定できません。実機で HAL に問い合わせた結果は 2D=1、3D=0 でした。OpenCL は cl_stub で、プラットフォームは 0 件です。SDK は [Vivante の 2D API 仕様](https://community.nxp.com/pwmxy87654/attachments/pwmxy87654/imx-processors/48206/1/i.MX_6_2D_API.pdf#page=93) と実機のライブラリを照合し、gcoSURF_FilterBlit を使います。

H1 は、L1860 の Android 4.4.4 で確認した専用 ABI を使います。ファームウェアを更新したときは、検証し直してください。照合した H1 ライブラリの SHA-256 は次の通りです。

```text
40c80c34ecb5915a40612dfb3e382eccbe0de21f07bbb3fb7d054d17fe330f33
```

セットアップの既定では、ユーザーアプリに graphics グループを付与しません。S1_APP_GRAPHICS=ON を設定してビルドした Launcher は、ユーザーアプリを動かす UID 29051 に補助グループ 1003 を付与します。この設定は全ユーザーアプリに適用されます。通常のカメラ配信と NEON 推論には、アプリ側の graphics 権限は要りません。

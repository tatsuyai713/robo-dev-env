# 07　S1 ネイティブ SDK の API

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

対象の機体は L1860、Android 4.4.4、API 19、ARMv7 です。機体内では C++17 と Android の標準共有ライブラリを使い、外部クライアントは PC の Zenoh ゲートウェイと通信します。SOLO と LAB は実行時には要りません。

[初回導入](04-robomaster-s1.md) を済ませたあとは、ゲートウェイと機体は Wi-Fi だけで通信します。USB を使うのは、導入、復旧、個別の診断ツールに限られます。通常の映像・音声の受信には `--camera` と `--mic-camera-off` を使います。

## 1. PC ゲートウェイの Zenoh トピック

この節は、PC 上のゲートウェイとクライアントの間の仕様です。機体上のユーザーアプリは、第 25 節の ROS 2 トピックを使います。PC 側の既定の接頭辞は `robot/s1` で、命令は cmd に送り、応答は ack で受け取ります。命令は JSON で、id（32 桁の小文字 16 進文字列）、op、ts_ms（Unix 時刻ミリ秒）を含みます。応答には同じ id と ok が入り、失敗したときは error も入ります。

| キーまたは op | 引数 | 出力・意味 | 分担 |
|---|---|---|---|
| state | 購読 | JSON。seq、mono_ns、system、services、raw、hz | ゲートウェイ |
| sensors/raw | 購読 | 変換前の計測値、取得元、単位、欠測情報 | センサー |
| sensors/robot | --sensors を指定して購読 | 151 バイトの原文とデコード結果、欠測理由 | 機体センサー |
| sensors/motion | --sensors 指定時に独立配信 | 機体の受信時刻、連番、欠落数、全 151 バイトの復号結果 | 高速計測 |
| sensors/encoders | --sensors 指定時 | 連続区間の相対回転量と車体速度の推定値 | PC |
| camera/h264 | 購読 | Annex B 形式のバイト列。1 件の区切りはフレーム境界と一致しない | 映像 |
| cmd / ping | なし | 機体から 1 回読み、連番を返す | ゲートウェイ |
| cmd / reset | なし | 計測の連番のみリセット | ゲートウェイ |
| cmd / rate | hz 整数 1〜50 | 配信周期を変更 | ゲートウェイ |
| cmd / stop | なし | 車体制御バックエンドが未接続ならエラー | 車体 |
| cmd / drive | vx、vy は m/s、wz は rad/s | 浮上試験は --sensors --bench で有効化（第 19 節） | 車体 |
| cmd / gimbal、gimbal_stop | yaw、pitch は deg/s、各 ±180 | --sensors --gimbal で有効化。300 ms 途切れると機体内で停止（第 26 節） | ジンバル |
| cmd / blaster_led | brightness 0〜255、effect on／off | 砲身 LED。--sensors だけで送信できる | ブラスター |
| cmd / fire | kind は ir／gel、count 1〜5 | --sensors --blaster で有効化。1 指令につき 1 回だけ送信し、再送しない（第 26 節） | ブラスター |
| ack | 購読 | 受理か拒否かを id ごとに返す | クライアント |

## 2. Android 4.4 機体内の SDK 実装と診断ツール

| API | 引数と戻り値 | 役割 |
|---|---|---|
| s1::run_loop | 回数、周期、read、update、publish、strict → void | 単調時計で周期実行。strict が真なら遅延時に中断 |
| s1::Tick | sequence、elapsed | 連番と経過秒 |
| s1::Sample | gyro、accel、value | 任意の 3 軸ベクトルとアプリ固有値 |
| s1::Sensors | enabled → インスタンス | Android 標準センサーの動的接続 |
| available / read | なし → bool / Sample | 利用可否と測定。未取得値は省略 |
| s1::free_memory_kib | なし → double | MemFree の KiB |
| s1::system_json | なし → string | 稼働時間、空きメモリ、負荷、CPU 使用率、通信量 |
| s1::services_json | なし → string | Android init による DJI サービス状態 |
| s1::raw_json | なし → string | ドライバーの変換前の数値。欠測は null |
| s1::encode | Sample、連番 → string | JSON 化、非有限値の検出 |
| s1::Sender / send | PC の IPv4 / JSON → void | UDP テレメトリー |
| s1::Camera / jpeg | V4L2 デバイス / なし → byte 配列 | ドライバーの現在の形式（JPEG または MJPEG）のまま 1 枚撮影 |
| s1_agent | 一時トークン | ループバックで HELLO、READ、RESET、QUIT のみ |
| s1_hello | なし | 実行可否と ABI の確認 |
| s1_node / s1_health | --local、回数、任意の --sensors | 経過秒 / MemFree の周期計測 |

## 3. PC からの実行・復旧

| API | 意味 |
|---|---|
| sdk/s1 setup | 初回導入（USB） |
| sdk/s1 restore、restore-check、resume の後にカードのマウント先を指定 | microSD で起動抑止、マーカー確認、抑止解除 |
| sdk/s1 restore-check --usb、sdk/s1 restore --usb | USB で復元元を照合、SDK を撤去して再起動 |
| sdk/s1 gateway、wifi-gateway SERIAL | ペアリング済み機体と Wi-Fi で通信。後者はセンサー購読と 20 Hz の状態配信を有効化 |
| sdk/s1 launch、app-deploy、app-run | 自作アプリの Wi-Fi 転送・起動 |
| sdk/s1 usb auto、devices、probe、inventory | USB 選択、接続確認、ABI、起動状態の記録 |
| sdk/s1 new、build、deploy、check、exec、run | プロジェクト作成、ビルド、転送、照合、実行 |
| sdk/s1 session SERIAL hello / trial | 一時転送、実行、削除、前後の純正状態照合 |
| activate / run / rollback / stock | 検証後に PC の版選択を変更、実行、前版に戻す、選択解除 |
| status / recover | 選択状態の表示、接続断後に残った一時ファイルの整理 |
| sdk/s1 firmware、s1-compare、s1-abi-check、s1-legacy-test | ELF 取得、参照比較、ABI 照合、QEMU 試験 |
| onboard(serial)、Agent.read() | USB 上の機体監視ノードの起動・終了、JSON 取得 |
| s1-zenoh-client watch / ping / rate / reset | 購読、疎通、配信周期、計測連番の操作 |
| s1-zenoh-client video FILE --duration 秒 | 最初の SPS 以降の H.264 を保存し、PPS と IDR の受信を確認 |
| s1-zenoh-client drive / stop | 車体用の要求。未接続時はエラー |

## 4. センサーとデータ品質

- 取得対象は角速度、加速度、車輪位置・速度、姿勢、電圧・電流、電池残量、距離、温度、無線統計、カメラです。実測値がない項目は未取得として扱います。機体 Android の温度は、バッテリーやモーターの温度と区別します。
- 無線ドライバーの数値や温度は、センサーチップの ADC 値とは限りません。記録するのは、ドライバーが公開する数値そのままです。CPU 使用率は計算値として system に分けています。
- ROS 2 で H.264 を受信して復号するには、第 23 節の ros-jazzy-ffmpeg-image-transport を使います。client video は、低レベルの Zenoh 受信に問題がないかを切り分けるためのファイル保存コマンドです。

## 5. 比較用の公開 API 台帳

[s1-reference.json](s1-reference.json) は、ROS 2、SOLO、LAB の各ソースにある宣言について、引数、戻り値、実装位置、注記をまとめた開発用の比較資料です。対象は静的に確認した公開宣言で、非公開の通信処理、発射機構、認証、機体管理に関する制限対象と、動的に生成される API は除いています。各宣言が実機で動くことを示す一覧ではありません。

- robomaster_ros はコミット 3f0569b204a4cc993ecfd0ab6a0e7505f048c079 が対象で、ROS 2 の宣言は 152 件です。
- RoboMaster-S1-WiFi-SDK はコミット fce5ff284a1ca910b7ca93c499b95eea4813152e が対象で、宣言は SOLO が 177 件、LAB が 324 件です。

## 6. メカナム四輪の契約

配列の順序は、どの API でも FL、FR、RL、RR（左前、右前、左後、右後）です。機体座標は前方が x、左方が y で、yaw は反時計回りが正です。各輪は前進方向を正とし、モーターの配線極性は入出力層で吸収します。

| API | 引数 | 戻り値・状態 |
|---|---|---|
| s1::Mecanum::inverse | vx、vy、wz | 4 輪の角速度（rad/s）。X 配置。上限を超えると全輪を同じ倍率で縮小 |
| s1::Mecanum::forward | 四輪角速度 | vx、vy、wz の推定値 |
| s1::Mecanum::direct | 四輪角速度 | 各輪独立指令。範囲外は拒否 |
| s1::WheelIO::read | なし | 各輪の生カウント、単調時刻、有効性 |
| s1::WheelIO::write / stop | 四輪角速度 / なし | 実装済みドライバーへの出力と停止 |
| cmd / wheels | rad_s が 4 要素の数値配列 | 各輪独立モード。実機未接続時は拒否 |
| cmd / drive | vx、vy、wz | 車体速度モード。角速度変換は機体内 SDK が担当 |
| state / wheels | 購読 | モード、目標 rad/s、各輪の encoder_ticks、取得状態 |
| sensors/raw / encoder_ticks | FL、FR、RL、RR | 測定した生整数値または null。目標値から生成しない |

車輪半径を r、ホイールベース半長とトレッド半幅の和を k とすると、各輪の角速度は順に
`(vx−vy−k·wz)/r`、`(vx+vy+k·wz)/r`、`(vx+vy−k·wz)/r`、`(vx−vy+k·wz)/r` です。実機に出力する前に、寸法と極性を確かめてください。

Zenoh ゲートウェイは、`wheels` の各輪を ±4 rad/s、`drive` の並進を各軸 ±0.15 m/s、旋回を ±0.4 rad/s に制限します。`drive` には `|vx| + |vy| + 0.2 × |wz| ≤ 0.20 m/s` の合成上限もあります。上限を超える要求は、計算のみの `preview` も含めて拒否します。

## 7. カメラから H.264 への変換

| API | 入出力 | 適用範囲 |
|---|---|---|
| s1::capture_nv12 | フレーム数、コールバック → NV12 データと stride | 互換 V4L2 カメラ用。L1860 の直接撮影は停止中 |
| s1::H264Encoder::encode | NV12 ポインター、バイト数、stride、時刻 ms → Annex B バイト列 | 1280×720 → 640×360、I420、15 fps、GOP 15 |
| s1::capture_h264 | フレーム数、出力コールバック | 取得と変換を連結。入力形式の不一致はエラー |
| s1_encode | フレーム数と入力形式 | カメラを開かず、NV12 ファイルまたは生成した試験パターンで検証 |
| camera/h264 | 圧縮済みバイト列を Zenoh 配信 | 配信前の再エンコードなし。受信側は SPS、PPS、IDR を確認 |

## 8. 互換エンコーダーの利用範囲

L1860 では直接撮影中に機体が再起動した事例があるため、V4L2 の直接撮影は使わないでください。現行の Wi-Fi 配信は、第 21 節の Hantro H1 を使います。この節の API は互換入力用です。

エンコーダーの診断コードでは `RobotSDK::s1_h264` をリンクします。1280×720 の NV12 データは 1 枚 1,382,400 バイトで、Y 平面の直後に UV 交互配置の平面を置きます。

```cpp
#include <s1/h264.hpp>
// ストリームごとに一度だけ生成する
s1::H264Encoder encoder;
// フレームごとに呼び出す。時刻はミリ秒
auto packet = encoder.encode(data, bytes, stride, timestamp_ms);
```

## 9. 計測と車輪指令の確認

任意の H.264 ファイルを使った試験です。dir には pattern.h264 を置いたディレクトリを指定します。

クライアントは別の端末で実行します。外部ルーターを使う場合は、両側で同じ信頼済みの接続先を --router に指定してください。

```bash
./sdk/s1 gateway --h264 "$dir/pattern.h264" --seconds 60
# 端末 B で第 23 節の ROS 2 受信を起動
ROS_DOMAIN_ID=78 S1_ROS_PORT=7458 ./sdk/s1 ros2 real
# 端末 C で計測と計算のみの指令を確認
./sdk/s1 client raw --count 3
./sdk/s1 client drive 0.1 0 0 --preview
./sdk/s1 client wheels 1 2 3 4 --preview
```

この例では、前進指令に対して四輪とも 2 rad/s、独立指令に対して順に 1、2、3、4 rad/s が機体内で計算されました。どちらも applied は false です。実機に出力するには、別経路の BenchDrive を使います。各輪の速度と角度は第 11 節の esc で取得できます。累積カウントの encoder_ticks は未確定のため null になります。

## 10. 実機からの合成映像配信（Wi-Fi）

合成 NV12 を S1 の CPU で符号化し、購読開始後に 1 枚ずつ Wi-Fi で PC に送ります。機体に録画ファイルは書き込みません。PC は TLS 接続で 16 進表記のデータを取得し、フレーム番号と終了件数を検査してから元の Annex B バイナリを Zenoh に送ります。

```bash
# 30 枚の自動試験
./sdk/tools/s1-zenoh-test "$(./sdk/s1 id)" --onboard

# 端末 A で起動し READY を待つ
./sdk/s1 gateway --onboard-pattern 150 --seconds 60 --hz 10
# 端末 B で ffmpeg_image_transport を起動
ROS_DOMAIN_ID=78 S1_ROS_PORT=7458 ./sdk/s1 ros2 real
# 端末 C で同時に購読
./sdk/s1 client raw --count 100
```

連続配信には `--camera live` を使います。枚数を指定する場合は 1〜300 枚で、指定した枚数を配信し終えると止まります。client video で取得した受信統計のうち、first_chunk_s は購読開始から初回受信までの秒数、arrival_span_s は最初のデータから最後のデータまでの秒数です。端末間の片道遅延は測定していません。


## 11. 機体センサーの取得と Zenoh 配信

```mermaid
flowchart LR
  A[純正センサー配信] --> B[S1 の C++ エージェント]
  C[Linux 入力と計測値] --> B
  B -->|Wi-Fi TLS| D[PC のゲートウェイ]
  D --> E[sensors/robot]
  D --> F[sensors/raw]
```

Launcher は dji_camera と dji_vision を止め、dji_sw_uav と dji_hdvt_uav は動かしたままにします。SOLO と LAB の Python パッケージは要りません。純正スクリプト用の接続先を使うので、Scratch の実行とは併用しません。その接続先が使用中のときは既存の利用者を優先し、client_unavailable を返します。

```bash
# 端末 A。ペアリング済みの S1 で実行
./sdk/s1 gateway --sensors --hz 20 --seconds 300
# 端末 B で READY の後に実行する
./sdk/s1 client sensors --count 100 > robot.jsonl
./sdk/s1 client raw --count 100 > raw.jsonl
```

robot/s1/sensors/robot の value と robot/s1/sensors/raw の robot は同じ計測値で、seq で対応付けられます。mono_ns は機体側で標本を取得した時刻です。機体バスから最新の完全なフレームを選ぶため、指定した配信周期より細かい変化は記録されないことがあります。フレームは CRC、長さ、購読 ID を検証し、欠測は null と理由で表します。終了時に解除するのは自分の購読だけです。

| 項目 | 意味と制約 |
|---|---|
| payload_hex | 先頭 2 バイトを含む全 151 バイト。単位の再確認や再解析に使用 |
| esc | 機器番号 1〜4 順の速度、角度、時刻、状態。左右前後の対応と角度の換算係数は未校正 |
| imu | accel_raw、gyro_raw の各 3 軸。機体の配信値で、センサーチップ直読の ADC 値は未確認 |
| position_raw、velocity_raw | 機体が推定した位置 3 成分と速度 6 成分 |
| yaw_pitch_roll_raw | ヨー、ピッチ、ロール順の姿勢 |
| status_raw、stick_raw | 機体状態と入力フラグの原値 |
| gimbal | 4 個の符号付き整数とフラグ。軸の割り当ては未校正 |
| battery | 電圧、温度、電流、残量百分率、状態。OS の battery が欠測でも robot.battery を確認 |
| servo | present が真の番号だけを使用。試験機の接続マスクは 0 |
| inputs | raw 側で GPIO キーとヘッドセットのスイッチを取得。イベントは消費しない |

この購読にはカメラ、マイク音声、衝撃イベント、外付け距離センサーは含まれません。この機体は ToF 未搭載として扱います。モーター指令は送りません。


## 12. IMU と四輪の高速記録

純正 SDK の GIMBAL_CHASSIS_SUB_INFO_PUSH_FREQ は 50 です。実機の dji_hdvt_uav にも 1、5、10、20、50 Hz の処理がありました。100 Hz 以上の配信やセンサー素子の内部周期は確認できていません。

```mermaid
flowchart TD
 A[純正の 50 Hz 購読] --> B[機体で CRC 検証と単調時計の記録]
 B --> C[最大 128 件のキュー]
 C -->|Wi-Fi TLS で順に取得| D[PC で各フレームを復号]
 D --> E[sensors/motion]
 B --> F[最新値]
 F --> G[sensors/raw と sensors/robot]
```

```bash
# 端末 A。hz は状態配信用。motion は独立
./sdk/s1 gateway --sensors --hz 10 --seconds 60
# 端末 B。READY の後に実行
./sdk/s1 client motion --count 500 > motion.jsonl
# Wi-Fi のセンサー試験。ゲートウェイ終了後に実行
./sdk/tools/s1-sensor-test "$(./sdk/s1 id)"
```

robot/s1/sensors/motion の mono_ns は機体が受信処理をした時刻で、PC への到着時刻や IMU 内部の測定時刻とは差があります。seq は SDK の通番、wire_seq は純正フレームの 16 ビット連番、dropped は機体内キューが満杯で捨てた件数の累計です。フレームは古い順に取り出し、同じ値が続いても保存します。機体側の受信時刻は、通常の raw の robot_mono_ns と照合できます。

専用経路に変更する前の試験では、500 件を実効 47.42 Hz で受信しました。機体側の間隔は中央値 20.09 ms、95 パーセンタイル 24.95 ms、最大 32.46 ms で、両連番の欠落とキュー廃棄はゼロでした。499 区間のうち IMU と ESC が変化したのはそれぞれ 484 区間で、毎秒 45.99 回に当たります。各輪の time_raw は 485 種類でした。同じ値の繰り返しを、独立した新しい測定として数えないでください。

ユーザー提供の robomaster_ros の chassis.py では、角度に 2π/32767、回転速度に 2π/60 を掛けています。指令と応答の対応は第 19 節で確かめました。静止試験では累積回転数を確定できません。

## 13. 計測経路の選択

車体の連続計測には sensors/motion と sensors/encoders を使います。更新間隔、連番、欠落については第 12、14、18 節を見てください。映像・音声の処理分担は [サービス構成](02-s1-services.md) に書いてあります。

## 14. 高速配信と外付けサーボ

PC は Wi-Fi の TLS 接続で MOTION を要求して機体側の受信キューからフレームを取り出し、受信順に Zenoh へ配信します。専用の ADB ストリームを使うのは USB 診断のときだけです。通常の監視では、名前を確かめた GPIO とヘッドセットのファイル記述子を開いたまま保持し、毎回の開閉を省きます。入力は読み取り専用で、イベントを消費しません。

```bash
# 端末 A
./sdk/s1 gateway --sensors --hz 50 --seconds 120
# 端末 B
./sdk/s1 client motion --count 500 > motion.jsonl &
./sdk/s1 client raw --count 500 > raw.jsonl
wait
```

| データ | 用途 |
|---|---|
| motion の queue_ns | 機体でフレームを検証してから送信用に取り出すまでの時間。Wi-Fi 時は null。USB 診断時も転送や Zenoh の遅延を含まない |
| raw の robot_mono_ns | 直近のロボット計測値の受信時刻。同一時刻の再利用を判定できる |
| value.gimbal_deg | 純正コードの換算に合わせた pitch と yaw。測定値は raw1、raw2 の 1/10 度 |
| value.chassis_flags | 純正コードのコメントを基にした状態ビットの暫定解釈。impact_x、impact_y、impact_z は車体の軸別フラグ。個別の衝撃イベントは未受信 |
| value.servo_channels | ID 1〜4 順。未接続の枠は null、接続時は id、speed_raw、angle_raw |
| value.stick_bits | 車体とジンバルの入力フラグ。元の stick_raw も保持 |

サーボの接続判定には接続マスクの下位 4 ビットを使い、上位ビットだけが立っている場合は未接続とみなします。速度と角度は符号付き 16 ビットの原値です。Python からは、robot.s1.feedback の servo_channels に 151 バイトのペイロードか復号済みの辞書を渡せます。マスクは全 256 通りを合成データで試験しました。実機には外付けサーボがないため、接続時の単位と実際の応答は検証できていません。

Wi-Fi で計測するときは、ほかのゲートウェイを終了してから、リポジトリ直下で次を実行します。現在の試験は、encoders を含む 4 トピックを 500 件ずつ記録します。配信周期とセンサー自体の更新周期は、分けて評価してください。

```bash
./sdk/tools/s1-sensor-test "$(./sdk/s1 id)"
```


## 15. 個別衝撃イベント・音声・実映像

個別の衝撃は sensors/impact で受け取ります。純正スクリプトのコールバックと同じ配置で、センサー番号、位置、種別の原値と元データを配信するもので、車体の XYZ フラグとは別系統です。6 位置を合成データで検査し、実機では前面の通知を 3 件受信しました。ほかの位置は実機で確かめていません。IR ブラスターの被弾は、別トピックの sensors/ir_hit で配信します（第 26 節）。

```bash
./sdk/s1 gateway --sensors --seconds 120
# 別端末
./sdk/s1 client impact --count 1 --timeout 60
```

実機のマイクは、純正カメラと同時には使えません。次の Wi-Fi 転送は、収録の許可がある場所で、純正カメラが停止済みのときに使います。`--mic-camera-off` を付けても、サービスの状態は変わりません。

```bash
./sdk/s1 gateway --sensors --mic-camera-off --mic-seconds 2 --seconds 40
# 別端末
./sdk/s1 client audio capture.wav --duration 12
```

音声の配信形式は 48 kHz、ステレオ、S16_LE です。

既存のユーザー SDK で受信中のカメラを渡す場合は robot.s1.media.bridge_media(camera, session, "robot/s1", done) を使います。done は threading.Event です。この関数は H.264 を camera/h264 に、モノラル PCM を audio/pcm/48000/1 に送ります。既存のキューを読み取るだけで、接続の開始やモードの変更はしません。試験は模擬キューで行いました。


## 16. 四輪の相対回転量と車体速度

ゲートウェイは受信した ESC データから各輪の角度差を積算します。robot/s1/sensors/encoders を購読すると、前左・前右・後左・後右の順で 4 輪分を取得できます。元データとは、motion と同じ seq、wire_seq、mono_ns で対応付けられます。

```bash
# 端末 A
./sdk/s1 gateway --sensors --hz 50 --seconds 60
# 端末 B
./sdk/s1 client encoders --count 500 > encoders.jsonl
```

| フィールド | 解釈 |
|---|---|
| relative_counts | 区間先頭を 0 とした角度差の累積。機体内の絶対カウンター encoder_ticks は未取得 |
| segment | 各輪の連続区間番号。番号の異なる区間をまたいで差を取らない |
| fresh、reason | 新しい値を使えたかと、再初期化や重複の理由 |
| rad_s | 回転速度の原値を rpm と仮定した rad/s |
| chassis | 4 輪がそろって更新された場合だけ vx、vy を m/s、wz を rad/s で出力 |

ユーザー提供の ROS 実装の機器順と符号を参考に、2、1、3、4 番の順で符号を −、＋、−、＋ としました。角度の折り返し周期は 32768 と仮定しており、EncoderTracker の modulus で変更できます。1 標本の間の回転が半回転未満であることを前提にしています。速度計算に使う既定値は、車輪半径が 0.05 m、車体半長と半幅の和が 0.2 m です。単輪指令と ESC の対応は試験済みですが、物理的な位置と実寸は別途確かめてください。

全ゼロの初期データは原点に採用しません。連番の欠落、100 ms を超える受信間隔、時計の逆行、ちょうど半回転の差のどれかを検出したときは、区間を区切ります。時刻と角度が前回と同じ値を再び受信したときは、前の値を保持します。


## 17. 純正カメラから JPEG を取得する

```bash
./sdk/s1 photo "$serial" capture.jpg
```

PC 側に Python 3 と Pillow、機体側に書き込み可能な SD カードと DCIM ディレクトリが必要です。ゲートウェイと同じ接続先を使うので、単独で実行します。このコマンドは純正カメラに撮影を 1 回要求し、新しい JPEG が 1 件だけだった場合に PC へ回収します。保存するのは復号検査を通ったファイルだけで、既存の出力は上書きしません。機体上の原本は残ります。実機では、SD カードが未マウントであることを検出して撮影前に終了しました。撮影に成功した場合の動作は、模擬環境でしか検証していません。


## 18. 車体データの欠落判定

sensor_frame の chassis_valid が false のときは、chassis_reason が no_chassis_data になります。ESC、運動・状態、電池の領域がすべてゼロだった場合がこれに当たります。このときも生値とジンバルは保持しますが、受け取る側では電池残量や速度を実測値として扱わないでください。chassis_valid が true でも、値の新しさは四輪の time_raw と受信時刻から別に判断します。


## 19. 浮上状態での実機駆動

四輪をすべて浮かせて機体を固定し、周囲に人や物がない状態で使ってください。実機への出力が有効になるのは、`--sensors --bench` を付けた Wi-Fi ゲートウェイに、PC のローカル接続から指令した場合だけです。映像・音声、ユーザーアプリ、外部ルーター、`--ros2` による自動起動は併用できません。別の操縦アプリとの併用も避けてください。

```bash
./sdk/s1 gateway --sensors --bench --seconds 60
# READY 表示後に別端末で実行
./sdk/s1 client motion --count 5
./sdk/s1 client drive 0.09 0 0 --duration 0.5
./sdk/s1 client wheels 2 0 0 0 --duration 0.3
./sdk/s1 client stop
```

起動時には、機体内で車体の SDK モードを要求し、120 ms 待ってから停止指令に応答が返るかを確かめます。この初期化に失敗すると、ゲートウェイは終了します。出力の上限は各輪 4 rad/s です。連続指令が 200 ms 途切れた場合や、ESC の更新が 100 ms 以上途切れた場合は、機体内から停止を要求します。通常の終了時には、車体を FPV モードへ戻す要求を送ります。プロセスを強制終了した場合や機体が故障した場合の停止は保証できません。

地上の走行速度、距離、1 回転あたりの正確なカウント数は未校正です。

## 20. 独立した NV12 プレーンの符号化

h264.hpp の encode_planes は、Y と UV で異なる行幅を受け付けます。sdk/tools/s1-h264-planes-test では、合成した 640×360 の 30 枚を復号し、連続配置での出力と一致することと、短い入力を拒否することを検査します。実機では次節の連続配置を使いました。


## 21. 純正 HDVT と併用するカメラ・姿勢・接触計測

撮影の許可がある場所で使ってください。映像対応の Wi-Fi Launcher を使い、純正 HDVT は稼働、dji_camera は停止の状態で起動します。第 8 節の V4L2 直接撮影は使いません。

```bash
./sdk/s1 wifi-status
./sdk/s1 gateway --sensors --camera 60 --seconds 40
# READY 後、端末 B で第 23 節の ROS 2 受信を起動
ROS_DOMAIN_ID=78 S1_ROS_PORT=7458 ./sdk/s1 ros2 real
# 端末 C でセンサー値を確認
./sdk/s1 client gimbal --count 5
./sdk/s1 client raw --count 3
```

純正カメラが稼働中の場合は、[サービス設定の影響](02-s1-services.md) を読んでください。撮影は、映像の購読が始まったときに 1 回だけ、指定した枚数ぶん行います。--camera に指定できるのは 1～300 枚で、USB 実機試験では 60 枚でした。受信時間とゲートウェイの稼働時間には余裕を持たせてください。もう一度取得するときは、ゲートウェイと ROS 2 の実機用 launch を起動し直します。

| 段階 | 実装 |
|---|---|
| カメラ入力 | 機体付属の test_cam_hal が 1280×720 NV12 を FIFO へ出力 |
| 機体内圧縮 | Hantro H1 で 1280×720 を直接符号化。640×360 を指定した場合のみ GC320 で縮小 |
| PC への転送 | Wi-Fi の TLS 接続で Annex B を受信し Zenoh の camera/h264 へ配信 |
| ROS 2 での受信 | camera/image_color/ffmpeg を ffmpeg_image_transport で復号。第 23 節参照 |

15 fps は符号化の設定値で、実際の受信速度は撮影、符号化、転送の影響を受けます。映像には、センサーと共通の露光時刻は付いていません。

### 姿勢・接触・表示

```bash
./sdk/s1 client gimbal --count 10
./sdk/s1 client contact --count 1 --timeout 30
./sdk/s1 client led front 0 75 120 --effect breathe
./sdk/s1 client led upper 0 75 120 --effect marquee
./sdk/s1 client led front 0 127 70 --effect on
```

sensors/gimbal では、pitch と yaw の度数、4 個の原値、フラグ、受信時刻を取得できます。実機で motion と 350 件を照合できました。角度の物理的な校正はしていません。軸の速度指令は第 26 節を参照してください。2026-12-14 の実機試験では、速度指令に応じた角度変化を確認しました。

sensors/contact は、X・Y の接触と Z の段差を状態ビットの立ち上がりで識別します。欠測が 100 ms を超えたあとは、基準値を採り直します。個別パネルの sensors/impact とは別のものです。前面パネルをタップしたときは、XYZ フラグは立ち上がりませんでした。

表示用 LED の flash では、--flash-hz で 1～10 Hz を指定できます。marquee のマスクは固定です。led_sent は送信に成功したことを表すだけで、点灯状態は読み戻していません。

raw の uart3.value.tx と rx はカーネルの累積バイト数です。HDVT と併用中は ttyS3 を開かず、受信データを消費しません。


## 22. イベントの読み分け

sensors/impact は個別の入力通知、sensors/ir_hit は IR 被弾の通知、sensors/contact は車体状態の変化、sensors/impulse は振動を含む加速度差の候補です。display/requested は表示要求で、実際の明るさは読み戻しません。

加速度差のしきい値は --impulse-g で指定します。候補には 150 ms の重複抑制をかけています。候補の数から衝撃の回数は算出できません。また、これらの通知だけでは衝突防止や非常停止を保証できません。

## 23. ROS 2 と Lichtblick、3D SIM

ROS 2 アプリは、同じトピックのまま SIM にも実機にも接続できます。PC で動く `s1_ros2` が、SIM の運動計算か実機の Zenoh ゲートウェイのどちらかと通信します。SIM は機体、USB、ADB、外部リポジトリがなくても動きます。

標準の表示には [Lichtblick と MCAP Navigator](05-s1-lichtblick.md) を使います。3D モデル、カメラ、四輪速度、IMU、診断状態を同じ画面で見られます。RViz は明示的に指定したときだけ起動します。

### 初回準備

Ubuntu 24.04、ROS 2 Jazzy Desktop、colcon、Python 3.12 の環境で動作を確かめました。システムの Python から ROS 2、rmw_zenoh_cpp、xacro、NumPy、robot_state_publisher が使える状態にしておきます。次のコマンドはリポジトリ直下で実行します。S1 用の venv が既にある場合は、依存パッケージを更新してそのまま使います。

```bash
sudo apt update
sudo apt install ros-jazzy-diagnostic-msgs ros-jazzy-image-transport ros-jazzy-ffmpeg-image-transport \
  ros-jazzy-ffmpeg-image-transport-msgs ros-jazzy-rosbag2-storage-mcap libegl1 libegl-mesa0
python3 -m venv dev-env/artifacts/s1-venv
dev-env/artifacts/s1-venv/bin/pip install -r sdk/robot/s1/ros2/requirements.txt
./sdk/s1 ros2 build
./sdk/s1 ros2 test
./sdk/s1 ros2 smoke
```

ビルド対象は sdk/robot/s1/ros2 内の 3 パッケージです。生成先は dev-env/artifacts/s1-ros2-jazzy で、S1_ROS_WS で変更できます。別の robomaster_msgs を含む環境は重ねないでください。smoke は専用の名前空間で SIM と TF を起動し、走行、停止、LED、画像、H.264 を自動で検査します。

### Lichtblick の初回準備

Docker と Compose v2 を使います。開発環境を導入済みなら、[Lichtblick の手順書](05-s1-lichtblick.md) の更新手順に進んでください。新しい開発環境では、次を実行します。

```bash
./dev-env/scripts/run-dev setup
./sdk/s1 lichtblick prepare
./dev-env/scripts/run-dev gui
./sdk/s1 lichtblick test
```

### 3D モデルの材質とテクスチャ

[jeguzzi/robomaster_ros の S1 モデル](https://github.com/jeguzzi/robomaster_ros/tree/a8cdf42b5a7157fa3699eaa9dbb6ae021570c9c3/robomaster_description) を使います。原本は robomaster_description/urdf と meshes に置いてあり、ビルド時に RViz 表示用の rviz_meshes を生成します。robomaster_s1.urdf.xacro は起動時に展開します。

通常表示では、DAE のゴムと樹脂を別の材質として扱い、車輪のボルト色をボルトだけに適用します。頂点の白黒マスクを表示色から除外し、拡散色を sRGB に変換します。上部コントローラーと左右のアンテナは原本の TOP_Base_Color.png を参照します。標準の RobotModel では法線マップによる凹凸は再現していません。形状、法線、UV、関節は原本のままです。

RViz 2 で材質を比較するときだけ、現在の SIM を終了し、`./sdk/s1 ros2 sim rviz:=true mesh_materials:=false` を実行します。この設定では Xacro の材質指定をそのまま使います。

### ROS 2 と Zenoh の接続

`./sdk/s1 ros2` は rmw_zenoh_cpp を選びます。sim と real を単独で実行した場合、ROS 2 用ルーターの既定の接続先は 127.0.0.1 の 7448 番です。一方、Launcher が自動起動する実機用ルーターの既定は 7458 番です。既存のルーターを共有するときは router:=false を付けます。複数の系統を同時に起動するときは、系統ごとに ROS_DOMAIN_ID と S1_ROS_PORT を分けてください。SIM に対して通常の ros2 コマンドを別端末で使う場合は、次を実行します。

```bash
source /opt/ros/jazzy/setup.bash
source dev-env/artifacts/s1-ros2-jazzy/install/local_setup.bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
source sdk/robot/s1/ros2/zenoh.bash
```

実機向けの cmd_vel、cmd_wheels、leds/color は、ROS 2 のシリアライズ済みデータのまま、PC のローカル Zenoh ゲートウェイ（7447 番）から Wi-Fi の TLS 接続で S1 に渡します。S1 では Android 4.4 の Launcher が CDR を復号して機体 API を呼びます。ROS 2 のランタイムとルーターは PC 側で動かします。LED エフェクトと通知音は、PC 側で SDK の要求に変換します。

### 機体上の C++ アプリとトピックで通信する

`launch` と `app-run` は PC の ROS 2 ルーターとブリッジを自動起動します。別のゲートウェイと `ros2 real` を停止してから実行してください。複数台を登録した場合は S1_ID で対象機を選びます。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 app-new my_s1_app
./sdk/s1 launch my_s1_app my_app --seconds 60
```

アプリは `RobotSDK::zenoh_pico` にリンクし、環境変数 `ZENOH_CONNECT` に入っているループバック TCP の接続先を使います。Launcher がペアリング済み Wi-Fi の TLS 接続で Zenoh を PC のルーターまで中継します。PC 側の ROS 2 ノードも同じドメインとポートを使います。

テンプレートの `/s1_app` は `/sdk/raw` を 3 件受信すると `/user/hello` に 3 件送信して終了します。どちらのトピックも `std_msgs/msg/String` です。実機なしで同じトピックの送受信を検証するには、`./sdk/tools/s1-topic-test` を実行します。この試験は専用のドメインとローカルルーターを使います。

### SIM で走行する

一つ目の端末で次を実行すると、Lichtblick と MCAP 記録が同時に起動します。画面や記録が要らなければ、代わりに `./sdk/s1 ros2 sim` を使います。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 lichtblick sim
```

二つ目の端末では同じドメインを選び、前進、点灯、位置の確認を試します。実機と SIM は別の ROS_DOMAIN_ID に分けてください。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic pub -r 20 -t 20 /cmd_vel geometry_msgs/msg/Twist \
  '{linear: {x: 0.10}}'
./sdk/s1 ros2 topic pub -1 /leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.85, b: 1.0}'
./sdk/s1 ros2 topic echo /odom --once
```

車体の開始位置は 4 m 四方の中央です。MuJoCo は 2 ms 刻みで四輪の回転、メカナムの駆動力、車体の移動、壁との接触を計算します。通常の SIM は 50 Hz で IMU、オドメトリ、車輪とカメラの関節角を配信します。壁に接触すると現在の駆動指令を解除し、`/sdk/contact` に通知します。

カメラはジンバルの左右・上下の回転に追従し、640×360、10 fps で描画します。映像の処理には EGL と PyAV の libx264 が必要です。既存の環境でも、requirements.txt のインストールと ROS 2 のビルドをやり直してください。実機のカメラ校正、ローラー個々の接触、段差、転倒、センサー雑音は再現していません。バッテリーは簡易負荷モデルです。

### H.264 を受信して Lichtblick に表示する

SIM と実機はどちらも PC の `ros-jazzy-ffmpeg-image-transport` を使います。実機では `s1_ros2` が Zenoh の Annex B バイト列からフレームを組み立て、H.264 のまま ROS 2 に渡します。SIM は描画した画像を H.264 に符号化して同じトピックに送ります。

```mermaid
flowchart TD
  I["S1 カメラ NV12 1280×720"] -->|標準| A["Hantro H1 で H.264 符号化"]
  I -->|縮小時| V["Vivante GC320 で 640×360 に縮小"]
  V --> A
  A -->|Wi-Fi TLS| B["PC の Zenoh robot/s1/camera/h264"]
  B --> C["s1_ros2 でフレームを組み立て"]
  C --> D["camera/image_color/ffmpeg"]
  E["SIM の仮想カメラ → H.264"] --> D
  D --> F["s1_video_decoder → ffmpeg で復号"]
  F --> G["camera/image_color"]
  G --> H["Lichtblick の Image または画像処理ノード"]
```

`sim` と `real` は復号ノード `s1_video_decoder` を一緒に起動します。このノードは `image_transport::create_subscription` に transport 名 `ffmpeg` を指定し、復号した画像を `camera/image_color` に配信します。Lichtblick の Image には `/camera/image_color` を、転送や圧縮記録には `/camera/image_color/ffmpeg` を選びます。独自の image_transport 購読ノードではベース名 `camera/image_color` と transport 名 `ffmpeg` を指定します。名前空間を設定した場合は、次の各トピック名の先頭にも付けてください。

実機を表示する場合は、次のどちらか一方を実行します。標準の 1280×720 では縮小しません。通信量を抑えたいときは 640×360 を指定します。どちらの場合も、機体の Hantro H1 が圧縮し、PC 側で復号します。

```bash
./sdk/s1 lichtblick real --camera 120 --seconds 40
./sdk/s1 lichtblick real --camera 120 --camera-size 640x360 --seconds 40
```

SIM を起動したまま、別端末で次を実行します。実機の場合は、ROS_DOMAIN_ID と S1_ROS_PORT を起動時と同じ値に変えてください。

```bash
export ROS_DOMAIN_ID=77 S1_ROS_PORT=7448
./sdk/s1 ros2 topic type /camera/image_color/ffmpeg
./sdk/s1 ros2 topic echo /camera/image_color/ffmpeg --once --field encoding
./sdk/s1 ros2 topic echo /camera/image_color --once --field width
./sdk/s1 ros2 topic hz /camera/image_color
```

正常なら、型は `ffmpeg_image_transport_msgs/msg/FFMPEGPacket`、encoding の先頭は `h264`、SIM の復号画像の幅は 640 と表示されます。周波数表示は Ctrl+C で終了します。圧縮トピックしか届かない場合は、`./sdk/s1 ros2 run image_transport list_transports` で ffmpeg の購読プラグインがあるかを調べ、次のキーフレームを待ちます。実機で指定枚数の配信が終わっていた場合は、ゲートウェイと実機用 launch を再起動します。

### 実機を接続せずに受信を検証する

引数には、保存済みの S1 の Annex B ファイルを指定します。テストは PC 内だけで Zenoh と ROS 2 を起動し、H.264 を 4093 バイト単位で送り、圧縮パケットと復号画像を数えます。映像の終端を示す空の Zenoh サンプルで最後のフレームを取り出します。

```bash
./sdk/s1 ros2 video-test ./live.h264
```



### 縮小画像を使う機体上の NEON 推論

機体のカメラ処理を担当する SDK プロセスが、GPU の縮小結果を直接読みます。PC から有効にするには `--vision bright` を付けます。省略すると画像推論は実行されません。次の例はそれぞれ別のセッションで使います。最初は合成カラーバーで試せます。

```bash
./sdk/s1 wifi-gateway --ros2 --onboard-pattern 60 --vision bright --seconds 25
./sdk/s1 lichtblick real --camera 120 --vision bright --seconds 40 --no-record
./sdk/s1 lichtblick real --camera 120 --camera-size 640x360 --vision bright --seconds 40 --no-record
```

```mermaid
flowchart TD
  A["カメラ NV12 1280×720"] --> B["GC320 で 640×360 YUY2 に縮小"]
  A -->|720p 配信| C["Hantro H1"]
  B --> D["GPU 完了待ちとキャッシュ同期"]
  D -->|読み取り専用ビュー| E["ARM NEON で推論"]
  D -->|360p 配信時のみ 1 回コピー| C
  E --> F["推定位置・スコア・時間"]
  C --> G["H.264"]
  F --> H["Wi-Fi で同じフレーム番号とともに送信"]
  G --> H
  H --> I["PC の ROS 2 と Lichtblick"]
```

#### コピー範囲とバッファー寿命

- 360p 配信では、FIFO の Y と UV を GPU 入力面に直接読み込みます。縮小結果はモデルとエンコーダーで共用し、H1 の専用メモリーに渡すときだけ 460,800 バイトをコピーします。
- 720p 配信では、FIFO から H1 入力に読み込んだ元の NV12 を保持します。画像推論が有効な場合だけ、GC320 の入力面にも 1,382,400 バイトをコピーします。配信映像の解像度は維持します。
- 両モードで、縮小画像から NEON への追加フレームコピーは 0 回です。GPU の書き込み完了を待ち、キャッシュを同期してから YUY2 の同じアドレスを CPU で読みます。推論終了後に次のフレームで再利用するため、ポインターは保持しません。RGB 変換、JPEG 経由の処理、モデル用画像の確保はありません。

#### ROS 2 の出力

| トピック | 型 | 読み方 |
|---|---|---|
| /vision/bright_region | geometry_msgs/msg/PointStamped | 画像左上を原点とし、右向き x、下向き y を 0〜1 に正規化。z は 0 |
| /vision/confidence | std_msgs/msg/Float32 | 採用した領域の平均スコア。0 のフレームの座標は無効 |
| /vision/inference_us | std_msgs/msg/UInt32 | モデル関数の実行時間。縮小、圧縮、通信を除くマイクロ秒 |
| /vision/frame_index | std_msgs/msg/UInt32 | 撮影ごとに 0 から始まる連番 |
| /camera/image_color/ffmpeg | ffmpeg_image_transport_msgs/msg/FFMPEGPacket | 実機で圧縮した H.264 |
| /camera/image_color | sensor_msgs/msg/Image | PC の ffmpeg_image_transport による復号画像 |

位置の header.stamp は圧縮パケットと復号画像に共通の PC 受信時刻で、カメラの露光時刻とは異なります。Float32 と UInt32 にヘッダーはありません。画像と厳密に照合するには PointStamped を使ってください。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /vision/bright_region --once
./sdk/s1 ros2 topic echo /vision/inference_us --once
```

#### 学習例とモデルの変更

`sdk/robot/s1/vision/train.py` は合成した 12,000 個のパッチでロジスティック回帰を学習します。画像内の 40×30 か所で 8 画素ずつ、輝度の平均と隣接差を調べます。確率 0.8 以上のパッチが 3 個以上あるとき、確率で重み付けした重心を出力します。反射や白い壁も検出し、複数の明るい部分は合算されます。小さい光点を見落とすことがあります。物体の種類や実距離を判定するモデルではありません。

```bash
python3 -B sdk/robot/s1/vision/train.py --header /tmp/s1-weights.hpp
cmp /tmp/s1-weights.hpp sdk/robot/s1/vision/weights.hpp
python3 -B sdk/robot/s1/vision/test_model.py
sdk/tools/s1-vision-test "$(./sdk/s1 id)"
sdk/tools/s1-vision-test "$(./sdk/s1 id)" --camera-size 640x360
```

上の最初の 3 行は PC 内だけで実行できます。末尾の 2 行は実機のカメラを使います。

このサンプルの重みは SDK に組み込まれています。別のモデルを使うときは、SDK 内部の vision/model.cpp と weights.hpp を差し替え、640×360、1 行 1,280 バイトの YUY2 を読み取るようにします。出力の意味や形状が変わる場合は、配信する ROS 2 の型も合わせて更新します。内部モデルの変更には Launcher の再ビルドと USB での更新が必要です。一般ユーザーアプリは Wi-Fi で配布し、Zenoh 上の ROS 2 トピックで結果を購読します。アプリに GPU メモリーやカメラのデバイスを公開する必要はありません。

### 車体と上部左右の LED を連動させる

`/leds/color` は、車体 4 面と上部左右の全灯に同じ RGB を送ります。黒を指定すると消灯します。`/leds/effect` の既定値は mask=63、submask=255 で、6 か所すべてを 1 回の指令で設定します。個別に制御するときの mask は、車体のみが 15、上部左が 16、上部右が 32 です。上部は片側 8 灯で、submask の各ビットで灯を選べます。

次の例では、全灯を青で毎秒 2 回点滅させ、2 秒後に水色の常時点灯に戻します。

```bash
./sdk/s1 ros2 topic pub -1 /leds/effect robomaster_msgs/msg/LEDEffect \
  '{mask: 63, submask: 255, effect: 3, color: {b: 1.0}, t1: 0.25, t2: 0.25}'
sleep 2
./sdk/s1 ros2 topic pub -1 /leds/color std_msgs/msg/ColorRGBA \
  '{g: 0.78, b: 0.78}'
```

SIM は起動時に全灯を水色にします。実機では起動時の指令を送りません。実機接続時の RViz は、ゲートウェイが送信に成功した表示設定から点灯状態を計算します。実際の発光や輝度は読み戻していません。

### 実機で計測する

導入と復旧の手順は [Wi-Fi Launcher の初回導入と復旧](04-robomaster-s1.md) を見てください。`gateway` はペアリング済みの機体と Wi-Fi で通信します。`wifi-gateway` は `gateway --sensors --hz 20` に相当します。既存のゲートウェイは終了してから起動してください。


```bash
# 端末 A。ROS 2 ブリッジを同時に起動
./sdk/s1 wifi-gateway --ros2 --seconds 60 \
  --camera 90 --mic-camera-off --mic-seconds 10

# 端末 B。短い配信を逃さないようあらかじめ準備
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /camera/image_color --once --field width
./sdk/s1 ros2 topic echo /camera/audio_raw --once --field header
```

Lichtblick で表示して記録する場合は、先のゲートウェイを終了してから次を実行します。機体の撮影と録音はオプションを付けた場合だけ有効になります。ユーザーアプリや別のゲートウェイを同時に起動しないでください。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 lichtblick real --seconds 60 --camera 90 --mic-seconds 10
```

既定では、車輪指令は計算するだけです。一方、LED と音の要求は実機に届きます。車輪への実出力は、四輪を浮かせて行う低速の診断用です。四輪を浮かせた状態で、ROS 2 から Wi-Fi 経由で短時間の回転と停止ができることを確かめてあります。実出力を使うときは、周囲の安全を確かめたうえで、端末 A を `./sdk/s1 gateway --sensors --bench --seconds 60` で起動します。このとき、映像・音声の送受信、ユーザーアプリ、外部ルーター、`--ros2` による自動起動は併用できません。端末 B では `./sdk/s1 ros2 real enable_drive:=true` を使います。接続先は tcp/127.0.0.1:7447 に限られます。車体データが 150 ms 以上、または速度指令が 180 ms 以上途切れると、停止を要求します。停止したあとは、実機が静止していることと sdk/ack の結果を確かめてください。

### 型付きの車体計測とウォッチドッグ

実機と SIM のどちらでも次のトピックを使えます。既定の QoS は Reliable、Keep Last 10 です。名前空間を指定した場合は各トピックの先頭に付けます。例えば `namespace:=s1` なら `/s1/sdk/wheels` です。

| トピック | ROS 2 の型 | 値の読み方 |
|---|---|---|
| `/sdk/wheels` | `sensor_msgs/msg/JointState` | 左前、右前、左後、右後の順。角度は rad、回転速度は rad/s。前進方向を正とし、角度は 1 回転で折り返す |
| `/sdk/wheel_speeds` | `robomaster_msgs/msg/WheelSpeeds` | ESC の回転速度から半径 0.05 m で換算した各輪の接線速度（m/s） |
| `/sdk/chassis` | `robomaster_msgs/msg/ChassisStatus` | `/state` と同じ静止、傾斜、持ち上げ、スリップ、衝撃などのフラグ |
| `/sdk/chassis_flags` | `std_msgs/msg/UInt32` | 車体状態の元の 32 ビット値 |
| `/sdk/buttons` | `sensor_msgs/msg/Joy` | `buttons` の添字は Linux のキーコード。確認した機体の GPIO キーは 264 と 265。押下 1、解放 0、未対応の添字は −1。配列長を確認してから参照する |
| `/sdk/watchdog` | `diagnostic_msgs/msg/DiagnosticArray` | 直近の車体計測と速度指令の経過時間、監視状態、停止要求回数、直近の理由 |
| `/diagnostics` | `diagnostic_msgs/msg/DiagnosticArray` | ウォッチドッグ、通信、ボタンの状態。受信待ち件数、未応答件数、タイムアウト累計、無効な入力件数、機体キューの廃棄数を含む |

実機で GPIO を読めない場合はボタンの配信を休止し、`/diagnostics` に理由を記録します。SIM の 2 つのキーは常時解放です。車輪と車体のトピックは計測フレームの受信時に更新し、診断は約 10 Hz で配信します。

`/sdk/watchdog` の `motion_age_ms` と `command_age_ms` は PC の単調時計で測定します。受信前は `unknown` です。車体計測が 150 ms を超えて途切れると `STALE` の `stale_motion` になり、500 ms で通信状態も `offline` になります。実出力モードでは、古い計測値のままの走行を拒否します。最後の速度指令から 180 ms 経つと停止を要求し、`command_timeout` を記録します。`trips` は自動停止要求の累計です。次の有効な速度指令で警告は解除され、`last_trip` に前回の理由が残ります。実際に止まったかどうかは、車輪の計測値と実機を見て確かめてください。

```bash
# 起動中の実機用 Launcher の既定値。SIM では起動時と同じ値を指定する
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /sdk/watchdog --once
./sdk/s1 ros2 topic echo /diagnostics --once
./sdk/s1 ros2 topic echo /sdk/wheel_speeds --once
```

### トピックと単位

| 名前 | 内容 |
|---|---|
| cmd_vel | geometry_msgs/Twist。前進 x、左 y は m/s、反時計回り z は rad/s。各軸上限 0.15 m/s、0.4 rad/s |
| cmd_wheels | robomaster_msgs/WheelSpeeds。左前、右前、左後、右後の接線速度 m/s。半径 0.05 m で変換し各輪 4 rad/s に制限 |
| leds/color、leds/effect | std_msgs/ColorRGBA、robomaster_msgs/LEDEffect。RGB は 0〜1 |
| cmd_sound | robomaster_msgs/SpeakerCommand。成功音とド・ミ・ソの単発。SIM は要求の記録のみ |
| cmd_gimbal | robomaster_msgs/GimbalCommand。yaw_speed、pitch_speed は rad/s（ROS 座標：yaw は左回り、pitch は下向きが正）。180 deg/s を超えると比例縮小。5 Hz 以上で配信。全ゼロは停止 |
| blaster_led | robomaster_msgs/BlasterLED。brightness は 0〜1、0 で消灯 |
| blaster/fire_ir、blaster/fire_gel | std_msgs/Empty。1 件で 1 発の要求。ゲートウェイの --blaster が必要。SIM は回数の記録のみ |
| sdk/raw、user/hello | `std_msgs/msg/String`。計測 JSON とテンプレートからの挨拶 |
| connected、sdk/ack | 接続状態、指令の応答 JSON。実機の車輪出力は wheels.applied で確認 |
| imu、odom、battery、state | 慣性、位置と速度、電池、車体状態 |
| joint_states、joint_states_p | 四輪とカメラ向き。TF は odom → base_link → 各リンク |
| camera/image_color/ffmpeg | ffmpeg_image_transport_msgs/msg/FFMPEGPacket。H.264 の圧縮映像 |
| camera/image_color | sensor_msgs/msg/Image。ffmpeg_image_transport で復号した画像 |
| camera/image_h264 | robomaster_msgs/msg/H264Packet。既存アプリ向けの互換出力 |
| camera/audio_raw、sdk/encoders | 実機のマイクとエンコーダー情報。入力ストリームが必要 |
| sdk/contact、sim/markers | 接触情報、SIM の壁と表示灯 |

元の robomaster_ros から利用するメッセージ 9 種とモデルの出典、ライセンスは robomaster_msgs と robomaster_description に収録しました。互換性があるのは、上の表にある機能の範囲です。RViz の設定は s1_ros2/rviz/s1.rviz にあります。

## 24. Wi-Fi で音声ファイルを本体スピーカーへ送る

最初に、音声転送に対応した Launcher を `./sdk/s1 setup` で導入します。USB を使うのはこの導入のときだけです。導入後は、PC と S1 を同じ Wi-Fi に接続して使います。機体を複数登録している場合は、`speaker` の直後に機体 ID を指定します。このコマンドは接続を専有するので、同じ機体の `wifi-gateway` や `app-run` が終了してから実行してください。

```bash
./sdk/s1 speaker play ./message.wav --volume 12
./sdk/s1 speaker volume 10
./sdk/s1 speaker stop
```

- `play` は PC 上のファイルの最初の音声トラックを読みます。WAV など PyAV で復号できる音源に対応します。音量は 0〜80 の整数です。`--volume` を省略すると、機体の音量設定を変更しません。
- PC で 12 kHz、モノラルに変換し、20 ms 単位の Opus に圧縮します。ペアリング済みの TLS 接続を使って最大 960 バイトずつ送り、純正の `dji_hdvt_uav` に再生を要求します。機体にユーザーアプリをデプロイする必要はありません。
- 4.8 秒を超える音声は分割します。次の区間の転送中に音が途切れるため、短い案内音に適しています。最後の区間を含め、区間の長さに 50 ms を足した時間だけ待ちます。正常終了、中断、エラーのいずれでも最後に停止を要求します。終了時の表示は、送信した区間数を示します。実際に音が出たかどうかは、機体側で確かめてください。
- 再生を途中で止めるには、Ctrl+C を押すか、同じ PC の同じユーザーの別端末で `./sdk/s1 speaker stop` を実行します。別端末から止めた場合は、再生中の CLI に停止を依頼し、その CLI の接続を通して機体に停止を送ります。音量を変える場合は再生終了後に `volume` を実行するか、次の再生時に `--volume` を指定します。

Python からは、ペアリング済みの機体に対して次のように呼び出せます。スクリプトは、リポジトリ直下で `PYTHONPATH=sdk dev-env/artifacts/s1-venv/bin/python my_audio.py` のように実行します。

```python
from robot.s1 import speaker
from robot.s1.wifi.client import wifi_agent

with wifi_agent("s1-xxxxxxxxxxxx", None) as agent:
    if agent.request("SENSORS") != "OK":
        raise RuntimeError("S1 service unavailable")
    speaker.set_volume(agent, 12)
    speaker.play(agent, "message.wav")
```

実機確認（2026-12-14、L1860、Android 4.4.4）

音量設定 12 で PC から Wi-Fi 経由で WAV を送り、機体のマイクで 520 Hz、800 Hz の順に検出しました。別の 1.6 秒の 800 Hz 音源では、再生の途中で停止を要求すると、約 0.5 秒で対象の音が消えました。測定は 100 ms 単位です。録音には周囲の音も含まれるため、判定には対象周波数の強度を使いました。

## 25. 機体上のユーザーアプリと ROS 2 トピック

[アプリの作成と起動](04-robomaster-s1.md) に従って `launch` または `app-run` を実行すると、PC で ROS 2 ブリッジと rmw_zenoh ルーターが自動起動します。アプリは標準の Zenoh-Pico クライアントでトピックを購読・配信します。機体のデバイスに触れる `s1_hw` は SDK 内部専用で UID 0、アプリは UID 29051 で動きます。アプリの標準入力は `/dev/null` で、標準出力と標準エラーはログ専用です。

| 設定 | 用途 |
|---|---|
| `ZENOH_CONNECT` | Launcher がアプリに渡す機体内ループバック TCP 接続先。ペアリング済み Wi-Fi の TLS 接続で PC の rmw_zenoh ルーターまで中継 |
| `ROS_DOMAIN_ID` | 起動端末と ROS 2 受信端末でそろえるドメイン番号。既定は 78。アプリにも渡される |
| `S1_ROS_PORT` | PC の ROS 2 ルーターのポート。既定は 7458。SDK ゲートウェイの 7447 番とは用途が異なる |
| `RobotSDK::zenoh_pico` | CMake でリンクする Zenoh-Pico 1.10.2。ARMv7 用に静的リンクし、TCP とマルチスレッドの配信・購読を使用 |

### テンプレートが使うトピック

| トピック | 型 | アプリ側の動作 |
|---|---|---|
| `/sdk/raw` | `std_msgs/msg/String` | 計測 JSON を含む文字列を購読。テンプレートは 15 秒以内に有効な文字列を 3 件受信できなければエラーで終了 |
| `/user/hello` | `std_msgs/msg/String` | 受信後に `Hello from RoboMaster S1!` を 100 ms 間隔で 3 回配信 |

[実装例](../../../../../sdk/robot/s1/template/main.cpp) は `Z_CONFIG_MODE_KEY` を `client`、`Z_CONFIG_CONNECT_KEY` を `ZENOH_CONNECT` の値にして `z_open` で接続します。各トピックの Zenoh キーにはドメイン、トピック名、ROS 2 の型名と型ハッシュを含めます。データはリトルエンディアンの XCDR1 で、送信時にシーケンス番号、送信時刻、送信元 ID を添えます。ROS 2 グラフにはノードと配信・購読の情報を登録します。

別の文字列トピックに変えるときは、テンプレートの `input` または `output` と、`announce` で登録する対応する名前をそろえます。別の型に変えるときは、型名と型ハッシュ、符号化と復号の処理も変更します。利用できるセンサートピックは第 23 節を見てください。

### PC で配信結果を確認する

テンプレートは送信後すぐに終了します。初めて受信を試す場合は、`main.cpp` の送信ループの直前に `z_sleep_ms(5000);` を加え、購読を始めるための時間を確保してください。実行端末では次のコマンドを使います。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 launch ./my_s1_app my_app --seconds 60
```

別端末に次のコマンドを入力しておき、実行端末に `SDK READY` と表示されたらすぐに実行します。受信が間に合わなかった場合は `./sdk/s1 app-run --seconds 60` で再実行できます。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /user/hello std_msgs/msg/String --once
```

成功すると `data: Hello from RoboMaster S1!` が表示されます。アプリのログだけでは、PC 側で購読できたかどうかは分かりません。

### Wi-Fi の映像・マイク・IMU を一括確認する

撮影と録音ができる場所で、ROS 2 のビルド後に実行します。既存のゲートウェイは終了させておきます。この試験は映像と音声をファイルに保存せず、フレーム数、画像形式、PCM サンプル数と IMU の受信を検査します。

```bash
./sdk/tools/s1-wifi-media-test "$(./sdk/s1 id)"
```

### 実機なしでビルドを確認する

NDK r23c 用イメージを準備した PC で実行します。ARMv7 向けに C++ から Zenoh のセッション、配信、購読の API をリンクし、Android の共有ライブラリ依存関係を検査します。機体への転送やトピックの送受信はしません。

```bash
./sdk/s1 app-build sdk/tests/s1-zenoh-pico zenoh_link
```

### 実機なしで ROS 2 トピックを往復させる

PC 版テンプレートと Jazzy の `rmw_zenoh_cpp` を使います。機体用と同じ Zenoh の中継処理を通し、Wi-Fi と TLS 区間は PC 内のテスト用パイプに置き換えます。別の端末を操作する必要はありません。

```bash
./sdk/tools/s1-topic-test
./sdk/tools/s1-privilege-test
```

どちらも Linux PC で行う試験で、S1 の実機には接続しません。実機の Wi-Fi 接続とセンサーの測定は対象外です。

`s1-topic-test` は ROS 2 Jazzy と PC 版 Zenoh-Pico を使い、ドメイン 91 のルーターへ接続します。ROS 2 グラフ上に `/s1_app` が現れること、`/sdk/raw` を 3 件受信すること、`/user/hello` に 3 件返信することを照合します。

`s1-privilege-test` は、ネットワークを無効にした Docker コンテナの中で、SDK 内部の `s1_hw` とアプリの実行権限が分かれていることを調べます。SDK 内部サービスの UID が 0、App の UID が 29051 であること、App の標準入力が空で専用の通信 FD が渡されないこと、接続先とドメインが App に渡ることを確認します。

## 26. ジンバルとブラスター（GUN）の操作

ジンバルの速度指令、砲身 LED、赤外線（IR）とジェルビーズ（物理 GUN）の発射要求を、PC の Zenoh と ROS 2 から機体内の SDK まで通します。電文は公開 RoboMaster SDK のプロトコル定義に合わせた実装で、2026-12-14 に実機で、ジンバルが速度指令どおりに動くことと、砲身 LED、IR 発射、ジェル発射の電文が受理されることを確かめました（下の「実機確認の記録」）。砲身 LED の点灯、IR の発光、ビーズを装填した状態での発射も、その後に目視で確認済みです。別の機体で初めて使うときは、下の「実機確認の手順」に従ってください。

### 安全上の注意

- ジェルビーズの発射試験は、人・動物・壊れ物のない方向に向けて行い、周囲の人を含めて保護メガネを着用します。物理 GUN を使わない試験では必ずマガジンからビーズを抜きます。
- `--blaster` を付けないゲートウェイは発射要求をすべて拒否します。`--blaster ir` は IR のみ、`--blaster gel` は IR とジェルの両方を許可します。発射許可はセッション開始時に 1 回だけ設定され、途中で引き上げることはできません。
- 発射要求は 1 指令につき 1 回だけ送信します。応答がない場合も再送しません。応答待ちが時間切れになった場合（status −3）は、送信はしたが結果を確認できていない状態で、発射された可能性があります。
- ジンバル操作を有効にすると、機体は自由モード（車体がジンバルに追従しない）に切り替わります。セッション終了後も自由モードのままです。純正アプリは接続時に自身のモードを設定します。

### 経路

| 段階 | 実装 |
|---|---|
| PC クライアント | `s1-zenoh-client gimbal-speed`、`gimbal-stop`、`blaster-led`、`fire` |
| ROS 2 | `/cmd_gimbal`、`/blaster_led`、`/blaster/fire_ir`、`/blaster/fire_gel`（第 23 節） |
| PC ゲートウェイ | `cmd` の op `gimbal`、`gimbal_stop`、`blaster_led`、`fire` を検証し、`GIMBAL …`／`BLASTER …` 行として Wi-Fi エージェントへ転送 |
| 機体 SDK | `s1/turret.hpp` の `GimbalControl` と `Blaster`。電文は `s1/gimbal.hpp`、`s1/blaster.hpp` |
| 機体の送信先 | `SensorSubscription` が DUSS の純正スクリプト用ソケットから各モジュールへ送信 |

ゲートウェイは、gimbal と fire の命令の ts_ms が 250 ms より古い場合に拒否します。これは drive と同じ条件です。

### 電文

| 用途 | 送信先 | cmdset／cmd | 応答 | ペイロード |
|---|---|---|---|---|
| 自由モード | 0x09 | 0x3f／0x46 | あり | 1 バイト。0 自由、1 車体がジンバルに追従、2 ジンバルが車体に追従。SDK は 0 のみ使用 |
| ジンバル速度 | 0x04 | 0x04／0x0c | なし（push） | int16 LE で yaw、roll、pitch（0.1 deg/s 単位）、制御バイト 0xdc、予約 0。計 8 バイト |
| 発射 | 0x17 | 0x3f／0x51 | あり | 1 バイト。上位 4 ビットが種類（0 ジェル、1 IR）、下位 4 ビットが回数 |
| 砲身 LED | 0x17 | 0x3f／0x55 | なし | 0x70｜効果（0 消灯、1 点灯）、R、G、B（同一輝度）、回数 1、t1＝100、t2＝100（ms、uint16 LE） |

ジンバル速度の単位、正の向き（yaw は右回り、pitch は上向き）、送信先 0x17 が S1 のブラスターであることは、公開 SDK の定義に基づく想定です。S1 実機での照合は済んでいません。上限はジンバル速度 ±180 deg/s、発射回数 1〜5 です。

### 機体 SDK の API

| API | 引数 | 戻り値・動作 |
|---|---|---|
| s1::gimbal_speed_payload | yaw、pitch（deg/s） | 8 バイト。範囲外・非有限値は invalid_argument |
| s1::blaster_fire_payload | BlasterKind、回数 | 1 バイト。回数 1〜5 以外は invalid_argument |
| s1::blaster_led_payload | 輝度 0〜255、on | 9 バイト |
| SensorSubscription::gimbal_speed / robot_mode / blaster_fire / blaster_led | 上記ペイロード | 0 成功、−1 未購読、−2 送信失敗、−3 応答なし、−4 形式不正 |
| s1::GimbalControl::apply | `ENABLE`、`SPEED yaw pitch`、`STOP` | JSON。ENABLE で自由モードの応答を確認してから SPEED を受理。SPEED が 300 ms 途切れると速度 0 を送信。セッション終了時も停止 |
| s1::Blaster::apply | `ARM ir｜gel`、`LED 輝度 on｜off`、`FIRE ir｜gel 回数` | JSON。ARM はセッション中 1 回のみ。FIRE は 500 ms に 1 回まで（−7）。許可外の種類は −6 |

いずれの機能も、`--sensors` で純正スクリプトのセンサー購読を開始している必要があります。未購読時は −1 を返します。

### PC から操作する

```bash
# 端末 A。ジンバル操作と IR のみ許可。映像と併用可
./sdk/s1 gateway "$serial" --sensors --gimbal --blaster ir --camera 60 --seconds 120

# 端末 B
./sdk/s1 client gimbal --count 3                  # 現在角を確認
./sdk/s1 client gimbal-speed 10 0 --duration 1    # 右へ 10 deg/s を 1 秒、その後停止
./sdk/s1 client gimbal-speed 0 -5 --duration 1    # 下へ 5 deg/s
./sdk/s1 client gimbal-stop
./sdk/s1 client blaster-led 200
./sdk/s1 client blaster-led 0 --off
./sdk/s1 client fire ir
```

`gimbal-speed` は 0.1〜5 秒の間 10 Hz で指令を送り、最後に必ず `gimbal_stop` を送ります。ジェルを発射する場合はゲートウェイを `--blaster gel` で起動し、`./sdk/s1 client fire gel` を使います。`--gimbal` と `--blaster` は `--router` や接頭辞の変更と併用できません。

### ROS 2 から操作する

ゲートウェイを `--ros2` 付きで起動するか、既存のゲートウェイに `./sdk/s1 ros2 real` で接続します。`enable_drive` の設定に関係なく、ジンバルとブラスターの許可はゲートウェイのオプションで決まります。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic pub -r 10 -t 20 /cmd_gimbal robomaster_msgs/msg/GimbalCommand '{yaw_speed: 0.2}'
./sdk/s1 ros2 topic pub -1 /blaster_led robomaster_msgs/msg/BlasterLED '{brightness: 0.8}'
./sdk/s1 ros2 topic pub -1 /blaster/fire_ir std_msgs/msg/Empty '{}'
./sdk/s1 ros2 topic echo /sdk/ack --once
```

`/cmd_gimbal` の速度は ROS の座標系（yaw は左回り、pitch は下向きが正）の rad/s です。ブリッジが SDK の deg/s（yaw は右、pitch は上が正）へ符号を反転して変換します。メッセージ定義の注記には rad/m とありますが、SDK では rad/s として扱います。発射トピックは 1 件で 1 発です。`topic pub` には必ず `-1` を付けてください。SIM はジンバル角を積分して `joint_states` に反映し（yaw ±250°、pitch −20〜35°）、発射は回数の記録のみ行います。

### 実機確認の手順

1. ビーズを抜き、`--blaster` を付けずに `--gimbal` だけで起動して、`GIMBAL ENABLE` が成功するかを見ます。失敗した場合、ゲートウェイは `gimbal free mode failed` で終了します。
2. `client gimbal --count 0` で角度を記録しながら `gimbal-speed 10 0 --duration 1` を実行します。yaw がおよそ 10° 変化すれば単位は 0.1 deg/s です。100° 前後なら 1 deg/s 単位なので、`gimbal_speed_payload` の倍率を修正します。向きも同時に確かめます。
3. `blaster-led` で砲身 LED が点灯し、消灯することを確かめます。
4. `--blaster ir` で `fire ir` を実行し、ack の status と IR の発光を確かめます。発光はスマートフォンのカメラで見られます。
5. 安全を確保したうえで、`--blaster gel` と装填済みのマガジンで `fire gel` を 1 回だけ実行します。

### 実機確認の記録（2026-12-14）

新しい Launcher を `setup` で導入し、再起動後に `--sensors --gimbal` で試験しました。自由モードの切り替えは成功しました。各動作を 5 deg/s で 3 秒間指令し、sensors/gimbal の角度を記録しました。

| 指令 | 角度の変化 |
|---|---|
| yaw +5 deg/s | +15.2° |
| yaw −5 deg/s | −16.0° |
| pitch +5 deg/s | +14.9° |
| pitch −5 deg/s | −15.0° |

この結果から、単位が 0.1 deg/s で正しいことが分かりました。指令の符号と sensors/gimbal の符号は一致しています。目視での向き（右・上）の照合は記録していません。1 回目の yaw −5 deg/s では応答が 1 件遅れ、CLI が途中で停止を送りました（約 1.4 秒、−6.8°）。表は再試行の値です。

続けて `--sensors --blaster ir` で、砲身 LED（輝度 255、64、255、最後に消灯）と IR 発射を 1 秒おきに 3 回ずつ送りました。LED は 4 回とも送信に成功しました（status 0）。LED は応答のない電文なので、点灯は目視で確認済みです。IR 発射は 3 回ともブラスター（0x17）から status 0 の応答が返り、発射電文の宛先と形式が受理されることが分かりました。IR の発光も目視で確認済みです。さらに `--blaster gel` で、マガジンが空の状態でジェル発射を 1 秒おきに 3 回送り、3 回ともブラスターから status 0 の応答を得ました。ビーズを装填した状態でのジェル発射も、目視で確認済みです。

### IR 被弾

アーマーの衝撃（sensors/impact）と同じ経路で、IR 受光の通知を配信します。

| 段階 | 実装 |
|---|---|
| 機体 SDK | `SensorSubscription` が push の cmdset 0x3f／cmd 0x10 を受信し、`ir_hit` 行として送る（STREAM 時） |
| 復号 | `robot.s1.feedback.ir_hit_event`。1 バイト目の上位 4 ビットがスキル ID、下位 4 ビットがロール ID、2 バイト目が受光したアーマー番号、3 バイト目が受光ピン。元データも保持 |
| Zenoh | `robot/s1/sensors/ir_hit`。wire_seq、mono_ns、sender、value。`./sdk/s1 client ir-hit --count 1 --timeout 60` で確認 |
| ROS 2 | `/hit`（robomaster_msgs/ArmorHit）に type=IR、location はアーマー番号のビット、level=0 で配信。生の JSON は `/sdk/ir_hit` |

アーマー番号 1〜6 は衝撃と同じく後・前・左・右・上部左・上部右とみなし、ArmorHit のビット 1、2、4、8、16、32 に割り当てます。範囲外の番号は `/sdk/ir_hit` のみに出し、`/hit` には出しません。衝撃の通知（cmd 0x02）は type_raw 0 だけを COLLISION として扱います。

電文の配置は公開 RoboMaster SDK の ProtoIrHitEvent に基づく想定です。S1 実機での受信は未確認です。確かめるには、別の S1 か EP の IR ブラスターでアーマーを照射し、`client ir-hit` で受信できるかを見てください。純正ファームウェアが SDK のクライアントへ IR 通知を送らない場合、何も届きません。

### 試験

| 試験 | 内容 |
|---|---|
| samples/robomaster-s1/tests/test_feedback.py、s1_ros2/test/test_hits.py | IR 被弾の復号、6 位置の ArmorHit ビット、範囲外の扱い、衝撃との区別 |
| samples/robomaster-s1/tests/turret.cpp | 電文のバイト列、範囲外の拒否、自由モード確認前の SPEED 拒否、300 ms ウォッチドッグ、終了時の停止、ARM の 1 回制限、種類別の許可、500 ms 制限、−3 の扱い |
| sdk/robot/s1/wifi/test_media.py | ゲートウェイの許可オプション、値の検証、古い指令の拒否、起動時の ENABLE と ARM |
| s1_ros2/test/test_commands.py、test_sim.py | ROS の符号と単位の変換、180 deg/s の比例縮小、SIM のジンバル積分と時間切れ |

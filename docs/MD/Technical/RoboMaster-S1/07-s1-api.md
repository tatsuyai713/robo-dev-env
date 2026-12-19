# 07　S1 ネイティブ SDK の API

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 1　ソフトウェアの境界

対象の機体は L1860、Android 4.4.4、API 19、ARMv7 です。[機体内通信](01-s1-architecture.md) の構成で C++17 のアプリを実行します。SDK の導入・更新と復元には USB、アプリの管理には Wi-Fi を使います。ROS 2 の観測には機体内の LWRCL ノードへ Wi-Fi で直接接続します。

| 担当 | 実装 | 処理 |
|---|---|---|
| ビルド | [build-project](../../../../sdk/tools/build-project) | CMake のターゲット選択、ツールチェーンとランタイムの準備 |
| PC の転送処理 | [s1_onboard.py](../../../../sdk/tools/s1_onboard.py) | 機体との登録鍵照合、アプリと依存ライブラリの転送 |
| 機体のアプリ管理 | [s1_project_device.py](../../../../sdk/tools/s1_project_device.py) | 一般ユーザーでアプリを起動し、実行状態と登録を管理 |
| 機体の ROS 2 ノード | [onboard/main.cpp](../../../../sdk/robot/s1/onboard/main.cpp) | 計測値と指令応答の配信、指令購読 |
| 通常アプリ | [peer.hpp](../../../../sdk/robot/s1/template/peer.hpp) | 購読、ユーザー処理への入力、結果と診断の配信 |
| SIM | [s1_ros2](../../../../sdk/robot/s1/ros2/README.md) | 仮想機体と仮想センサーを接続 |

## 2　プロジェクトの入出力

通常アプリと推論アプリはいずれも `RobotSDK::rclcpp` にリンクします。指定するトピックは相対名です。例として、通常アプリの入力は実機で `/s1_シリアル番号/sdk/raw`、SIM で `/sim/sdk/raw` と表示されます。

| テンプレート | 入力 | 出力 |
|---|---|---|
| 通常アプリ | `sdk/raw` | `user/hello` |
| 目標追従の推論 | `odom`、`rl/goal` | `rl/cmd_vel` |

アプリのテンプレートは診断（`diagnostics`）を配信しません。`/diagnostics` に監視、通信、ボタン、アプリとのつながりの状態を配信するドライバー（`robomaster_driver`）は SIM だけのノードで、実機にはありません。実機の `/diagnostics` に出るのは、アプリが自分で配信した診断だけです（[診断](../../User/diagnostics.md)、[06 の第 4 節](06-s1-topics.md)）。

[標準トピックの型と単位](06-s1-topics.md) と [推論用の YAML](../../User/signals.md) を照合します。目標追従に必要な `rl/goal` は機体標準のセンサーからは配信されません。入力を配信するノードと、出力を利用するノードの担当を決めてください。

## 3　実行と管理

| 目的 | コマンド | 終了後 |
|---|---|---|
| ビルドのみ | `s1 project build NAME` | PC に実機用の成果物を保存 |
| SIM で 1 回実行 | `s1 sim NAME --live` | 一時配置を撤去して記録を保存 |
| 実機で 1 回実行 | `s1 bench NAME --raised --live` | 実機の一時配置を撤去 |
| 常駐登録 | `s1 project deploy NAME` | 停止状態で登録し、start で起動 |
| プロセス操作 | `s1 project start NAME`、`stop`、`restart` | 自動起動設定は保持 |
| 自動起動の変更 | `s1 project enable NAME`、`disable` | `--now` で現在の起動状態にも反映 |
| 登録解除 | `s1 project remove NAME` | 指定した機体内アプリを停止・削除 |

[Wi-Fi 配布と機体内実行](12-s1-deployment.md) に、実行パス、環境変数、ポート割り当て、常駐と一時実行の違いをまとめています。

**実機のアプリは車輪を動かす場合があります。** 四輪を浮かせて機体を固定し、周囲を空けてください。実機の一時実行には、転送から終了処理まで Wi-Fi が必要です。常駐登録と管理を SIM で試すには `project` の各コマンドに `--sim` を付けます。

## 4　センサーとデータ品質

機体側では [sensors.hpp](../../../../sdk/robot/s1/onboard/sensors.hpp) が車輪、ジンバル、姿勢、加速度、角速度、位置、電池の値を変換します。ジンバルの角度の定義と `cmd_gimbal` による操作は [トピックの仕様](06-s1-topics.md#ジンバルの角度) にあります。電池の温度と Android の CPU 温度は別の測定値です。取得できない値とゼロを区別してください。

## 5　比較用の公開 API 台帳

[s1-reference.json](s1-reference.json) は、ROS 2、SOLO、LAB の各ソースにある宣言について、引数、戻り値、実装位置、注記をまとめた開発用の比較資料です。対象は静的に確認した公開宣言で、非公開の通信処理、発射機構、認証、機体管理に関する制限対象と、動的に生成される API は除いています。各宣言が実機で動くことを示す一覧ではありません。

- robomaster_ros はコミット 3f0569b204a4cc993ecfd0ab6a0e7505f048c079 が対象で、ROS 2 の宣言は 152 件です。
- RoboMaster-S1-WiFi-SDK はコミット fce5ff284a1ca910b7ca93c499b95eea4813152e が対象で、宣言は SOLO が 177 件、LAB が 324 件です。

## 6　メカナム四輪の契約

配列の順序は、どの API でも FL、FR、RL、RR（左前、右前、左後、右後）です。機体座標は前方が x、左方が y で、yaw は反時計回りが正です。各輪は前進方向を正とし、モーターの配線極性は入出力層で吸収します。

| API | 引数 | 戻り値・状態 |
|---|---|---|
| s1::Mecanum::inverse | vx、vy、wz | 4 輪の角速度（rad/s）。X 配置。上限を超えると全輪を同じ倍率で縮小 |
| s1::Mecanum::forward | 四輪角速度 | vx、vy、wz の推定値 |
| s1::Mecanum::direct | 四輪角速度 | 各輪独立指令。範囲外は拒否 |
| s1::WheelIO::read | なし | 各輪の生カウント、単調時刻、有効性 |

車輪半径を r、ホイールベース半長とトレッド半幅の和を k とすると、各輪の角速度は順に
`(vx−vy−k·wz)/r`、`(vx+vy+k·wz)/r`、`(vx+vy−k·wz)/r`、`(vx−vy+k·wz)/r` です。実機に出力する前に、寸法と極性を確かめてください。

## 7　カメラから H.264 への変換

| API | 入出力 | 適用範囲 |
|---|---|---|
| s1::capture_nv12 | フレーム数、コールバック → NV12 データと stride | 互換 V4L2 カメラ用。L1860 の直接撮影は停止中 |
| s1::H264Encoder::encode | NV12 ポインター、バイト数、stride、時刻 ms → Annex B バイト列 | 1280×720 → 640×360、I420、15 fps、GOP 15 |
| s1::capture_h264 | フレーム数、出力コールバック | 取得と変換を連結。入力形式の不一致はエラー |
| s1_encode | フレーム数と入力形式 | カメラを開かず、NV12 ファイルまたは生成した試験パターンで検証 |

## 8　互換エンコーダーの利用範囲

L1860 では直接撮影中に機体が再起動した事例があるため、V4L2 の直接撮影は使わないでください。校正は [ユーザーガイドの手順](../../User/RoboMaster-S1/01-drive.md) を使います。実機での映像取得と、機体内ノードによる ROS 2 トピック配信は別の機能です。

エンコーダーの診断コードでは `RobotSDK::s1_h264` をリンクします。1280×720 の NV12 データは 1 枚 1,382,400 バイトで、Y 平面の直後に UV 交互配置の平面を置きます。

```cpp
#include <s1/h264.hpp>
// ストリームごとに一度だけ生成する
s1::H264Encoder encoder;
// フレームごとに呼び出す。時刻はミリ秒
auto packet = encoder.encode(data, bytes, stride, timestamp_ms);
```

h264.hpp の encode_planes は、Y と UV で異なる行幅を受け付けます。sdk/tools/s1-h264-planes-test では、合成した 640×360 の 30 枚を復号し、連続配置での出力と一致することと、短い入力を拒否することを検査します。実機では上の連続配置（Y 平面の直後に UV 平面）を使いました。

## 9　Wi-Fi で音声ファイルを本体スピーカーへ送る

```bash
s1 speaker play ./message.wav --volume 12
s1 speaker volume 10
s1 speaker stop
```

- `play` は PC 上のファイルの最初の音声トラックを読みます。WAV など PyAV で復号できる音源に対応します。音量は 0〜80 の整数です。`--volume` を省略すると、機体の音量設定を変更しません。
- PC で 12 kHz、モノラルに変換し、20 ms 単位の Opus に圧縮します。ペアリング済みの TLS 接続を使って最大 960 バイトずつ送り、純正の `dji_hdvt_uav` に再生を要求します。機体にユーザーアプリをデプロイする必要はありません。
- 4.8 秒を超える音声は分割します。次の区間の転送中に音が途切れるため、短い案内音に適しています。最後の区間を含め、区間の長さに 50 ms を足した時間だけ待ちます。正常終了、中断、エラーのいずれでも最後に停止を要求します。終了時の表示は、送信した区間数を示します。実際に音が出たかどうかは、機体側で確かめてください。
- 再生を途中で止めるには、Ctrl+C を押すか、同じ PC の同じユーザーの別端末で `s1 speaker stop` を実行します。別端末から止めた場合は、再生中の CLI に停止を依頼し、その CLI の接続を通して機体に停止を送ります。音量を変える場合は再生終了後に `volume` を実行するか、次の再生時に `--volume` を指定します。

Python からは、ペアリング済みの機体に対して次のように呼び出せます。スクリプトは、リポジトリ直下で `PYTHONPATH=sdk dev-env/artifacts/s1-venv/bin/python my_audio.py` のように実行します。

```python
from robot.s1 import speaker
from robot.s1.wifi.client import wifi_agent

import subprocess
import sys

unit = subprocess.check_output(
    [sys.executable, "sdk/robot/s1/wifi/units.py", "resolve"], text=True
).strip()
with wifi_agent(unit) as agent:
    if agent.request("SENSORS") != "OK":
        raise RuntimeError("S1 service unavailable")
    speaker.set_volume(agent, 12)
    speaker.play(agent, "message.wav")
```

実機確認（2026-12-14、L1860、Android 4.4.4）

音量設定 12 で PC から Wi-Fi 経由で WAV を送り、機体のマイクで 520 Hz、800 Hz の順に検出しました。別の 1.6 秒の 800 Hz 音源では、再生の途中で停止を要求すると、約 0.5 秒で対象の音が消えました。測定は 100 ms 単位です。録音には周囲の音も含まれるため、判定には対象周波数の強度を使いました。

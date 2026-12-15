# SDK 開発時の調査記録

解析に使った資料、機体ごとの観測、旧構成の試験を保存しています。本文のコマンドは調査当時の条件に依存します。現行の操作は [ユーザーガイド](../User/README.md) を確認してください。

## Microduck

| 調査対象 | 形式 |
|---|---|
| [純正 OS・robotd の調査範囲と参照版](Microduck/source-audit.md) | [PDF](../../PDF/Research/Microduck/source-audit.pdf) |

## RoboMaster-S1

| 調査対象 | 形式 |
|---|---|
| [純正プロセス・バイナリ・サービス切替試験](RoboMaster-S1/stock-analysis.md) | [PDF](../../PDF/Research/RoboMaster-S1/stock-analysis.pdf) |
| [旧 USB 構成と Android 互換試験](RoboMaster-S1/legacy-usb.md) | [PDF](../../PDF/Research/RoboMaster-S1/legacy-usb.pdf) |
| [センサー・映像・通信の解析と実測](RoboMaster-S1/measurements.md) | [PDF](../../PDF/Research/RoboMaster-S1/measurements.pdf) |
| [CPU・メモリ・NEON の処理量](RoboMaster-S1/capacity.md) | [PDF](../../PDF/Research/RoboMaster-S1/capacity.pdf) |
| [車輪を浮かせた状態での距離と通信の検証](RoboMaster-S1/raised-wheels.md) | [PDF](../../PDF/Research/RoboMaster-S1/raised-wheels.pdf) |

確認済みの事実と未検証の仮説を区別してください。個体別の PID、ファイル位置、測定値を別ファームウェアの固定仕様として使用しないでください。

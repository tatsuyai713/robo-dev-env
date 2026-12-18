# 04　S1 の登録条件、識別、純正状態への復旧

RoboMaster S1 に SDK を導入（登録）できる条件、登録で機体と PC に置かれるもの、機体の識別方法、障害の切り分け、純正状態への戻し方をまとめた資料です。復旧の操作手順は、この文書を正とします。対象は、実機を登録する人と、うまく動かない機体を調べる人です。初回の登録とアプリの転送の手順は [01 セットアップとデモ](../../User/RoboMaster-S1/01-drive.md) と [07 配布と観測](../../User/RoboMaster-S1/07-deploy.md) にあります。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 概要

登録（`s1 setup`）は、USB ADB で機体の起動処理に Wi-Fi Launcher の呼び出しを加え、PC と機体に同じペアリング鍵を置く操作です。Launcher は機体の起動時に動き、PC からの管理要求を TLS で受け付けます。登録後のアプリの配布、起動、停止、観測は Wi-Fi だけで行えます。USB を使うのは、登録、Launcher の更新、SDK の撤去、保守だけです。

純正状態に戻す方法は 3 つあります。

| 方法 | 必要な接続 | 機体のファイル | 効果 |
|---|---|---|---|
| [microSD で SDK の起動を抑止する](#microsd-で-sdk-の起動を抑止する) | なし | 変えない | 次の起動で Launcher を起動しない。純正カメラと画像認識はそのまま動く |
| [USB で停止中のサービスを再開する](#usb-で停止中のサービスを再開する) | USB | 変えない | 今の起動の間だけ、停止中の純正サービスを起動する |
| [SDK を撤去する（s1 restore）](#sdk-を撤去するs1-restore) | USB | 導入前に戻す | Launcher、鍵、配布したアプリを取り除き、起動ファイルを導入前に戻す |

## 対象機体の条件

`s1 setup` は、次の条件を 1 つでも満たさないと、機体に書き込まずに中止します（[provision.py](../../../../sdk/robot/s1/wifi/provision.py)）。

| 項目 | 条件 |
|---|---|
| 機種 | ADB で見える型番が `L1860` |
| Android | API 19（Android 4.4.4 で確認）、ARMv7 |
| USB ADB | USB 機器 2ca3:001f として認識され、ADB が `device`（許可済み）で、シェルが root（uid 0） |
| 接続台数 | 許可済みの L1860 が USB に 1 台だけ |
| Wi-Fi | 機体の `wlan0` に IPv4 アドレスがある（先に Wi-Fi に接続しておく）。PC から機体のプライベートアドレスに届くこと。端末間通信を禁止したゲスト Wi-Fi では動きません |
| 起動ファイル | `/data/dji_scratch/bin/dji_scratch.py` の SHA-256 が既知の純正版、または既知の SDK 変更を取り除くと純正版に一致する。一致しない場合は `Unknown Scratch changes` と表示し、退避だけを行って中止します |
| 旧 SDK | `/data/sdk.sh` があれば既知の版であること。`/data/sdk.disabled` がないこと |
| 起動状態 | microSD の復旧マーカーがないこと。同じ PC で `s1 restore` を実行した後に機体を再起動していること |

USB ADB の有効化は、純正アプリの LAB や側面ボタンを使う方法を検証していません。復旧をこれらの操作に頼らないでください。対象機の純正プロセスの調査結果は [純正プロセスの解析](../../Research/RoboMaster-S1/stock-analysis.md) にあります。

### 操作と必要な接続

| 操作 | PC と S1 の接続 |
|---|---|
| シミュレーション、学習、記録の再生 | 機体への接続は不要 |
| 登録（`s1 setup`）、Launcher の更新 | USB と Wi-Fi の両方。完了まで維持 |
| アプリの配布、起動、停止、観測（`s1 project`、`s1 bench`、`s1 live`） | Wi-Fi。常駐アプリは起動後に PC を切断してよい |
| SDK の撤去（`s1 restore`）、サービスの再開（`s1 services`） | USB |
| microSD による起動抑止 | 不要 |

使うポートは、管理用の TLS が TCP 38652、ソフトウェア停止が TCP 38653、機体の標準の配信プロセスが TCP 17674〜17677、常駐アプリが 17678 以降です。Wi-Fi に ADB を公開する必要はありません。通信の構成は [01 システム構成](01-s1-architecture.md)、配布の内部は [12 Wi-Fi 配布](12-s1-deployment.md) にあります。

## 登録で置かれるもの

### 機体

| パス | 中身 |
|---|---|
| `/data/dji_scratch/bin/dji_scratch.py` | 純正 Scratch の起動処理。メインループの直前に、復旧マーカーの確認、USB ADB の有効化、Launcher の起動を行うコードを追加します |
| `/data/s1-launcher/s1_wifi` | Launcher（ARMv7）。root、0700 |
| `/data/s1-launcher/key` | ペアリング鍵（32 バイト）。root、0600 |
| `/data/s1-launcher/telemetry/` | 標準の配信プロセス `s1_telemetry` と共有ライブラリ |
| `/data/s1-launcher/telemetry.key`、`unit-id`、`units.py` | 計測の認証鍵、機体 ID、アプリ管理プログラム |
| `/data/s1-launcher/work/` | 配布したアプリ（`projects/`）、ログ、カメラ校正値。uid 29051 の一般権限、0700 |

起動時に追加したコードは次の順に判定します。復旧マーカー（または `/data/sdk.disabled`）があれば何もしません。次に USB ADB を有効にし、有効にできなければ Launcher を起動しません。どちらでもなければ Launcher を起動します。**SDK 導入後は、通常の起動で USB の root ADB が有効になります。信頼できる PC だけに USB 接続してください。**

Launcher は TLS の待受を準備したあと、`dji_sw_uav`、`dji_network`、`dji_hdvt_uav` が動いていることを確かめてから `dji_vision` と `dji_camera` を停止します。この間、スマホの純正アプリの映像と画像認識は使えません。`dji_sw_uav` は止めないので、純正アプリとの通信は続きます。Launcher が終了すると、監視プロセス `s1_restore` が止めたサービスを起動し直します。サービスの構成は [02 サービス構成](02-s1-services.md) にあります。

### PC

登録情報は `workspace/settings/s1-pair/` に保存されます（KDE では `/robo-dev-env/workspace/settings/s1-pair/`）。**秘密鍵が含まれるので、公開したり共有したりしないでください。**

| パス | 中身 |
|---|---|
| `ID/key`、`ID/address`、`ID/serial` | ペアリング鍵、登録時の機体の Wi-Fi IPv4、ハードウェアのシリアル番号 |
| `ID/original/dji_scratch.py.bak` | 照合済みの導入前の起動ファイル。撤去に使います |
| `ID/setup-*/`、`ID/restore-*/` | USB 作業のたびに取る機体ファイルの退避と `manifest.json`（SHA-256 と所有者、権限） |
| `ID/versions.json`、`ID/app-ports.json` | 導入した Launcher のハッシュ、常駐アプリのポート |
| `ID/camera/` | `s1 calib` の測定値 |
| `devices.txt`、`selected` | 登録済みの一覧、`s1 select` で選んだ機体 |
| `restored-ID-*/backup/` | `s1 restore` 後に退避した以前の登録情報 |

## 機体の識別

| 項目 | 仕様 |
|---|---|
| 機体 ID | 登録時に機体から読み取ったハードウェアのシリアル番号（英大文字と数字 10〜32 文字）。読み取れない場合は、ペアリング鍵から作る `s1-` と 16 進 12 桁 |
| ROS 2 の名前空間 | `/s1_ID`（ID の `-` は `_` に置き換え）。SIM は `/sim` |
| ADB の端末番号 | 機体ごとに一意とは限りません。USB の操作は、機体の鍵が登録と一致するかで対象を確かめます |
| 選択の優先順位 | 環境変数 `S1_ID`、`s1 select` の保存値、登録が 1 台だけならその機体 |

| 状況 | 操作 |
|---|---|
| 登録が 1 台 | Wi-Fi のコマンドは自動でその機体を使います |
| 登録が複数 | `s1 list` で ID を確かめ、`s1 select ID` で選びます |
| 選択を確かめる | `s1 id`。詳細は `s1 info` |
| 機体の IP が変わった | `S1_IP` で TLS の接続先を一時的に指定できます（下の例）。観測（Zenoh）は登録時の `address` を使うので、更新するには USB で `s1 setup` をやり直します。鍵と ID は変わりません |

```bash
S1_IP=192.0.2.10 s1 wifi-status
```

`192.0.2.10` は例です。ルーターの接続端末一覧で機体の現在の IP を調べて置き換えます。

## 障害の切り分け

| 症状・表示 | 原因と対処 |
|---|---|
| `Connect exactly one authorized USB L1860` | USB の L1860 が 0 台か 2 台以上、または ADB が未許可。データ通信対応のケーブルで 1 台だけつなぎ、`s1 usb auto` と `s1 devices` で `device` を確かめます |
| `Expected L1860 API 19 with root USB shell` | 対象外の機体または Android。書き込みを進めないでください |
| `Unknown Scratch changes. Preserved backup and left device untouched.` | 起動ファイルが未知の版。機体は変更していません。退避先（`s1-pair/ID/setup-*/`）を保管します |
| `Connect the S1 to Wi-Fi before pairing` | 機体が Wi-Fi に接続していません。純正アプリで Wi-Fi に接続してから再実行します |
| `Recovery marker present or SD check failed. Launcher setup skipped.` | microSD の復旧マーカーがある、またはカードを読めません。マーカーのないカードにして起動し直します |
| `復元後に再起動していないため、セットアップを中止しました。` | `s1 restore` の後、機体を再起動していません。再起動し、ADB を有効にして USB で接続し直します |
| `Stop the active S1 session before provisioning or restoring.` | 同じ機体で一時実行や観測が動いています。終了してから再実行します |
| `Launcher did not stay running` | Launcher がすぐ終了しました。純正サービスの状態を `s1 services SERIAL status` で確かめ、機体を再起動してから `s1 setup` をやり直します |
| `Updated launcher on disk. Reboot S1 to activate this version.`、`Legacy Launcher`、`CPU profile not active` | 新しい Launcher は次の起動から有効です。機体を固定し、周囲を空けて再起動します |
| `TLS は接続済みですが、…/sdk/raw を受信できません` | TLS は通っていますが、機体の配信を受信できません。Wi-Fi の端末間通信と機体の IP を確かめます |
| `s1 wifi-status` が接続できない | 機体の電源、PC と同じ LAN か、端末間通信、IP の変更（`S1_IP`）を確かめます。機体の電源が切れていれば、登録情報があっても通信できません |
| スマホの純正アプリが機体につながらない | 直接接続では、スマホの Wi-Fi が機体の SSID につながっているか、モバイルデータを一時的に切って純正アプリを開き直します。ルーターモードでは、機体とスマホが同じ LAN にあり端末間通信が許可されているかを確かめます。電池残量が表示されれば接続はできています |
| 純正アプリの映像や画像認識を使いたい、SDK が応答しない | [microSD で起動を抑止](#microsd-で-sdk-の起動を抑止する)します。映像が出ないことだけでは、接続の失敗と区別できません |
| Launcher が終了してもサービスが止まったまま | [USB で停止中のサービスを再開](#usb-で停止中のサービスを再開する)します |
| SDK を取り除きたい | [SDK を撤去](#sdk-を撤去するs1-restore)します |

PC でユーザーアプリを終了しても、Launcher は機体に常駐したままです。純正の映像が戻るのは、Launcher が終了して監視プロセスがサービスを起動し直した後です。

## 純正状態への復旧

### microSD で SDK の起動を抑止する

ADB も PC も使わない方法です。機体のファイルは変えず、鍵、アプリ、設定も消えません。`s1 setup` が起動処理に組み込む確認に依っているので、この確認を持たない旧版の SDK を入れた機体では効きません。その場合は、先に USB で `s1 setup` を実行して更新しておきます。

1. 機体の電源を切ります。
2. FAT32 でフォーマットした microSD の最上位（ルートディレクトリ）に、空のファイル `S1SAFE.TXT` を置きます。ひな形として 0 バイトの [S1SAFE.TXT](../../../../sdk/robot/s1/S1SAFE.TXT) があります。`S1SAFE.TXT.txt` のような二重拡張子に注意します。
3. カードを機体に挿してから電源を入れます。起動した後にカードを挿しても、起動済みの SDK は止まりません。
4. 純正アプリで映像と画像認識が戻ることを確かめます。
5. 通常の起動に戻すときは、ファイルを取り除いて（またはカードを抜いて）起動し直します。

判定の仕様は次のとおりです（[sd_recovery.py](../../../../sdk/robot/s1/wifi/sd_recovery.py)）。

| 項目 | 仕様 |
|---|---|
| 確認する時点 | 起動時に Scratch が追加コードを実行したとき（0.2 秒間隔で最大 5 回） |
| 読み方 | カードをマウントせず、SD デバイスを読み取り専用で調べます。カードの中身のコードは実行せず、ファイルの内容も読みません |
| 対応する形式 | 512 バイトセクターの FAT32。パーティションなし、MBR の基本パーティション（種類 0x0B、0x0C）、GPT の先頭 16 エントリー。exFAT は対象外 |
| ファイル | ルートディレクトリの `S1SAFE.TXT`（ディレクトリやボリュームラベルは不可）。ルートディレクトリは先頭 32 クラスターまで調べます |
| ほかの抑止条件 | マウント済みの `/sdcard/S1SAFE.TXT`、`/data/sdk.disabled` |
| 抑止したときの動作 | Launcher を起動せず、SDK による USB ADB の自動有効化も行いません。USB ADB が使えるかどうかは純正の設定によります（未確認） |

効かない場合は、ファイルの場所（最上位）、名前と拡張子、FAT32 かどうか、`s1 setup` を適用済みかを見直します。同じ名前のファイルに内容があっても判定には影響しませんが、既存のファイルを上書きせず、別のカードを使うと安全です。カードを読めない場合や Scratch が起動しない場合は、USB での保守を検討します。SDK を入れていない機体にマーカーを置いても、純正ファイルの修復は行いません。

### USB で停止中のサービスを再開する

Launcher が終了した後もサービスが止まったままの場合に使います。今の起動の間だけ効き、起動ファイルは変えません。Launcher の稼働中にカメラを強制的に再開すると SDK の撮影と競合するので、Launcher が動いていないことを確かめてから使います。

1. 対象の S1 だけを USB で接続し、KDE のターミナルで ADB の一覧を確かめます。

   ```bash
   s1 usb auto
   s1 devices
   ```

2. 一覧で L1860 が `device` と表示されたら、その端末番号を `SERIAL` に入れて状態を表示します。対象を確認できない場合は先へ進まず、ケーブル、接続先、電源を見直します。

   ```bash
   SERIAL=一覧の端末番号
   s1 services "$SERIAL" status
   ```

3. 停止中のサービスがある場合だけ、再開してから状態をもう一度表示します。

   ```bash
   s1 services "$SERIAL" recover
   s1 services "$SERIAL" status
   ```

`status` は `dji_*` サービスの状態を表示するだけです。`recover` は `dji_sw_uav`、`dji_camera`、`dji_vision` のうち停止中のものだけを起動し、途中で機体が再起動した場合は中止します。機体は再起動しません。検証機では、純正の起動状態でも `dji_hdvt_cls` は stopped でした。この項目が stopped というだけでは、復旧に失敗したとは判断しません。

`s1 services SERIAL verify-boot` は保守用です。SDK の起動状態（`dji_camera` と `dji_vision` が停止、ほかの純正サービスが稼働、`s1_wifi` と `s1_restore` が存在）と計測の受信を検査します。

### SDK を撤去する（s1 restore）

**この操作で、配布したアプリと機体のペアリング鍵が削除されます。機体は自動では再起動しません。** 必要なソースや成果物は PC に残っていることを確かめてから行います。Wi-Fi や Launcher が動いていなくても実行できます。

1. 実行中のアプリの一時実行と観測（`s1 bench`、`s1 live`、`s1 record`、`s1 lichtblick real`）を終了します。
2. USB ADB が使える状態の対象の S1 だけを USB で接続します。
3. KDE のターミナルで次を実行します。

   ```bash
   s1 restore
   ```

4. 確認に半角で `Yes` と入力して Enter を押します。既定は `No` で、Enter だけなら何も変更せずに中止します。
5. `復元が完了しました。` と表示されたら、本体の電源を入れ直し、純正アプリで接続とカメラ映像を確かめます。

`s1 restore` は次の順に処理します（[provision.py](../../../../sdk/robot/s1/wifi/provision.py)）。

1. 機体のファイルを `s1-pair/ID/restore-*/` に退避し、`manifest.json` に SHA-256 を記録します。
2. 起動ファイルから既知の SDK 変更を取り除いた結果が純正版の SHA-256 と一致するかを照合します。PC にバックアップがなくても、照合できれば続けます。一致しない場合は書き込まずに中止します。
3. 導入前の `dji_scratch.py` を書き戻し、内容を照合します。
4. 配布したアプリを停止し、Launcher と配信プロセスを終了して、`dji_sw_uav`、`dji_camera`、`dji_vision` が稼働するまで待ちます。
5. SDK が置いた既知のファイル（Launcher、鍵、アプリ、計測プログラム、ログ、校正値）だけを削除します。見覚えのないファイルは残し、`Unrecognized file preserved` と表示します。
6. PC の鍵とアドレスを削除し、以前の登録情報を `s1-pair/restored-ID-*/backup/` に移します。

撤去後にもう一度 `s1 restore` を実行して `Yes` と入力すると、起動ファイル、SDK の残り、純正サービス 5 件（`dji_camera`、`dji_vision`、`dji_sw_uav`、`dji_network`、`dji_scratch`）を確かめ、正常なら `復元済みです` と表示して終了します。このとき、機体への書き込みや追加の退避は行いません。

撤去しないものは、工場出荷時のファームウェア、ADB の初期設定、アカウントと Wi-Fi の設定、ユーザーのコードが SDK の管理外に作ったファイルです。撤去後に再び Wi-Fi で開発するには、機体を再起動してから `s1 setup` をやり直します（再起動前は中止します）。撤去後の機体は登録がないので、電源操作は本体の電源ボタンで行います。

USB ADB が使えない場合や、ストレージが壊れている場合は撤去できません。microSD で起動を抑止できず、USB でも接続できない場合は、機体の型番、症状、最後に成功した操作、PC の退避先を記録し、メーカーに相談してください。

## 関連

- 操作手順: [01 セットアップとデモ](../../User/RoboMaster-S1/01-drive.md)（登録）、[07 配布と観測](../../User/RoboMaster-S1/07-deploy.md)
- コマンド: [03 s1 コマンドリファレンス](03-s1-development.md)
- 構成: [01 システム構成](01-s1-architecture.md)、[02 サービス構成](02-s1-services.md)、[12 Wi-Fi 配布](12-s1-deployment.md)
- 調査記録: [純正プロセスの解析](../../Research/RoboMaster-S1/stock-analysis.md)、[USB ADB 経路](../../Research/RoboMaster-S1/legacy-usb.md)
- 実装: [provision.py](../../../../sdk/robot/s1/wifi/provision.py)（登録と撤去）、[sd_recovery.py](../../../../sdk/robot/s1/wifi/sd_recovery.py)（microSD の判定）、[units.py](../../../../sdk/robot/s1/wifi/units.py)（識別と選択）、[s1-services](../../../../sdk/tools/s1-services)、[service_guard.hpp](../../../../sdk/robot/s1/wifi/service_guard.hpp)

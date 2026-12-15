# 04　S1 での C++ アプリの実行

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[SIM 学習から SIL、Wi-Fi 配布、実機推論、浮上試験まで](../../../../../sdk/sim/learning/s1/README.md)

初回は USB で S1 に Launcher を導入し、PC と機体をペアリングします。それ以後は、アプリの転送、起動、再実行も、センサー、H.264 映像、マイク音声の受信も、Wi-Fi で行えます。S1 の電源を入れると Launcher と映像・音声の補助プロセスが待機しますが、ユーザーアプリは PC から起動するまで動きません。

## 1. 初回登録の確認

| 作業 | PC と S1 の接続 |
|---|---|
| PC のセットアップ、シミュレーション、学習、記録の再生 | 機体への接続は不要。初回のダウンロードにはインターネットが必要 |
| 初回の機体登録 | 先に S1 を Wi-Fi に接続。PC から機体に届く状態で USB もつなぎ、登録完了まで両方を維持 |
| 登録後のアプリ転送・実行・映像受信 | Wi-Fi のみ。次回の電源投入時も USB は不要 |
| Launcher 更新・SDK 撤去 | 更新は USB と Wi-Fi、撤去は USB。microSD による起動抑止はどちらも不要 |

[03 の手順 4](03-s1-development.md) で登録済みなら、PC で `./sdk/s1 wifi-status` を実行し、`TLS paired` が出たら第 2 節に進みます。以下の登録作業は初回だけ行います。

1. 純正アプリで機体の初期設定を済ませ、PC から到達できる Wi-Fi に機体を接続します。端末間通信が禁止されたゲスト Wi-Fi では動作しません。
2. 初回導入には、USB ADB が使える機体が必要です。接続できるかどうかは、下記の第 5 節の USB 手順で確かめます。純正アプリの LAB や側面ボタンで ADB を有効にする方法は検証していません。復旧をこれらの操作に頼らないでください。
3. USB ケーブルで S1 と PC を接続します。初回導入の対象は、L1860、Android 4.4.4、API 19、ARMv7 で、管理者権限を持つ USB ADB シェルが使える機体です。純正 Scratch のハッシュが異なるファームウェアでは、書き込みを中止します。
4. PC には Ubuntu 24.04 x86_64、Docker Engine、Compose v2、Git、Python 3.12 と venv を用意します。以下のコマンドはリポジトリ直下で実行します。初回のビルドにはインターネット接続が必要です。

```bash
./sdk/s1 setup
./sdk/s1 list
./sdk/s1 wifi-status
```

### 機体を識別する

セットアップのときは、USB に S1 を 1 台だけ接続します。USB シリアルは機体間で共通なので、機体の識別には使いません。代わりに、機体に保存するランダムな鍵から公開用 ID を生成します。画面の Paired S1 行に表示された ID を、本体のラベルに控えてください。`dev-env/artifacts/s1-pair/` に機体 ID 以外の名前で保存されている登録フォルダは、list などを実行したときに、鍵とバックアップごと機体 ID の名前へ改名されます。

| 状況 | 操作 |
|---|---|
| 登録が 1 台 | 以降の Wi-Fi コマンドは機体を自動選択 |
| 登録が複数 | `./sdk/s1 list` で確認し、対象の端末で `export S1_ID=s1-xxxxxxxxxxxx` の値を実際の ID に置換 |
| 選択を確認する | `./sdk/s1 id`。指定を解除するには `unset S1_ID` |
| IP が変わった | `S1_IP=192.168.1.23 ./sdk/s1 wifi-status` の IP を現在の値に置換。以降も使う場合は S1_IP を export |
| Launcher 更新 | 鍵を維持するため同じ ID。純正復旧後の新規登録では ID が変わる |

一覧は `dev-env/artifacts/s1-pair/devices.txt` に残ります。ここに書かれている IP は登録時の値です。list は PC 上の登録一覧を表示するだけで、機体と TLS 接続できるかどうかは wifi-status で調べます。設定を誤っても、他の機体へ自動で切り替わることはありません。

setup は、ビルド環境、PC 用の Python 依存関係、機体用の Launcher を準備します。機体に対しては、起動ファイルを PC に退避し、鍵と実行ファイルを転送して再照合します。また、純正 Scratch の起動処理に Launcher の呼び出しを追加します。既存の対応済み sdk.sh はそのまま残します。Launcher は起動時に純正サービスが稼働していることを確かめ、CPU の割り当ても自動で行います。通常はビルドオプションを指定せずに使えます。

標準構成であれば、確認結果として次の 2 行が表示されます。Launcher が稼働中の機体に setup を実行して実行ファイルが置き換わると、再起動を求める表示が出ます。その場合は、機体を再起動してから `./sdk/s1 wifi-status` を実行して確かめます。`wifi-status` が Legacy Launcher と表示した場合は、稼働中の Launcher が CPU 配置の問い合わせに応答していないので、`./sdk/s1 setup` で Launcher を更新し、機体を再起動してください。fallback という表示は、読み取り補助プロセスが標準の配置と異なる状態であることを示します。

```text
TLS paired S1-WIFI-1 29051
CPU app=2,3 s1_hw=4 (automatic)
```

[自動配置とスレッド分散の仕組み](01-s1-architecture.md)

USB ケーブルを抜くのは、セットアップが完了し、`./sdk/s1 wifi-status` に `TLS paired S1-WIFI-1 29051` と表示されてからです。抜いた状態でもう一度同じコマンドを実行し、再び `TLS paired` が出たら、第 2〜4 節の通常作業は Wi-Fi だけで進めます。

Wi-Fi で ADB を公開する必要はありません。接続先は機体の wlan0、TCP 38652 番です。ペアリング鍵とバックアップは dev-env/artifacts/s1-pair/機体ID/ にあります。秘密鍵が含まれているので、公開したり共有したりしないでください。

## 2. テンプレートから初めてのアプリを作る

ユーザーアプリの通信には ROS 2 トピックを使います。PC で ROS 2 Jazzy Desktop、colcon、xacro、rmw_zenoh_cpp を用意し、[API 第 23 節の初回準備](07-s1-api.md) を済ませてください。機体に ROS 2 をインストールする必要はありません。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 build
./sdk/s1 app-new my_s1_app
./sdk/s1 launch ./my_s1_app my_app --seconds 60
```

`my_app` は CMake の実行ターゲット名です。[テンプレートの main.cpp](../../../../../sdk/robot/s1/template/main.cpp) は `/sdk/raw` を 3 件受信し、`/user/hello` に「Hello from RoboMaster S1!」を 3 回送信して終了します。どちらのトピックも型は `std_msgs/msg/String` です。作成された `my_s1_app/main.cpp` を編集したら、同じ `launch` コマンドで再ビルドできます。

```mermaid
flowchart TD
  A[PC で CMake ターゲットをビルド] --> B[Wi-Fi で暗号化転送]
  B --> C[S1 で ARM ELF と SHA-256 を照合]
  C --> D[PC の ROS 2 ルーターとブリッジを自動起動]
  D --> E[有効な車体計測とブリッジの準備完了を待つ]
  E --> F[S1 でユーザーアプリを起動]
  F --> G["/sdk/raw を購読 → /user/hello を配信"]
  G --> H[ログと終了コードを PC で受信]
  H --> I[セッション終了・次の要求を待機]
```

`SDK READY`、`USER START` に続いて次のログが出ることが、成功の目安です。ここに出る受信数と配信数は、機体上のアプリが記録した値です。別の ROS 2 ノードまで届いたことを検証するには、[API 第 25 節](07-s1-api.md) の受信手順を使います。

```text
App UID 29051
/sdk/raw received=3
/user/hello published=3 Hello from RoboMaster S1!
USER EXIT 0
```

### 機体の権限とトピックの経路

```mermaid
flowchart TD
  subgraph S1["S1 / Android 4.4.4"]
    H["s1_hw / UID 0・SDK 内部専用"] --> L["Launcher / UID 29051"]
    D["純正 HDVT・映像・音声の補助プロセス"] --> L
    L -->|起動| U["ユーザーアプリ / UID 29051"]
    U <-->|ZENOH_CONNECT| T["機体内ループバック TCP"]
  end
  subgraph PC["PC / ROS 2 Jazzy"]
    G["SDK ゲートウェイ / 7447"] <--> B["ROS 2 ブリッジ"]
    B <--> R["rmw_zenoh ルーター / 7458"]
    R <--> N["ROS 2 ユーザーノード"]
  end
  L <-->|Wi-Fi TLS| G
  T <-->|同じ TLS 接続で Zenoh を中継| R
```

`launch` と `app-run` は PC で ROS 2 を自動起動します。既定の `ROS_DOMAIN_ID` は 78、`S1_ROS_PORT` は 7458 です。Launcher がアプリに渡す `ZENOH_CONNECT` は、セッション専用の機体内 TCP 接続先です。アプリはこれを使うので、IP アドレスやポート番号をアプリに書き込む必要はありません。

機体側で特権が必要な処理は、SDK の内部だけに限っています。`s1_hw` は UID 0 で実行されますが、ユーザーアプリには公開されません。ユーザーアプリの標準入力は `/dev/null` で、標準出力と標準エラーはログ専用です。データの受け渡しは、トピックの購読と配信だけで行います。

## 3. 自分の CMake プロジェクトを使う

launch などのコマンドには、既存プロジェクトの実行ターゲットを指定します。install 規則は要りません。最初は `my_s1_app/main.cpp` を自分のプロジェクトにコピーし、次のように Zenoh-Pico を静的リンクしてください。

```cmake
cmake_minimum_required(VERSION 3.22)
project(my_robot LANGUAGES CXX)
find_package(RobotSDK CONFIG REQUIRED)
add_executable(my_controller main.cpp)
target_compile_features(my_controller PRIVATE cxx_std_17)
target_link_libraries(my_controller PRIVATE RobotSDK::zenoh_pico)
```

```bash
# 一括ビルド・転送・実行
./sdk/s1 launch ~/my_robot my_controller --seconds 60

# 個別に行う場合。追加の CMake 設定は -- の後ろに書く
./sdk/s1 app-build ~/my_robot my_controller -- -DMY_OPTION=ON
./sdk/s1 app-deploy ~/my_robot my_controller
./sdk/s1 app-run --seconds 60
```

app-build は、PC に作成したファイルのパスを返します。ビルド済みの実行ファイルだけを転送したい場合は、次のようにそのパスを wifi-deploy に渡します。

```bash
bin=$(./sdk/s1 app-build ~/my_robot my_controller)
./sdk/s1 wifi-deploy "$bin"
./sdk/s1 app-run
```

- 配布できるのは、32 MiB 以下の単一の Android ARMv7 PIE です。NDK r23c の API 16 向けにビルドし、API 19 で実行します。データファイルや共有ライブラリの自動配布には対応していないので、追加ライブラリは静的リンクしてください。
- 初回は Zenoh-Pico 1.10.2 のソース取得にインターネット接続が必要です。以後は PC に保存した ARMv7 用ライブラリを再利用します。プロジェクトのビルドコンテナのネットワークは無効なので、独自の依存ソースは事前に用意してください。
- 機体のアプリ保存先は 1 枠だけで、次の転送に成功すると中身が入れ替わります。`app-run` は、PC が記録した SHA-256 と機体の内容を照合します。
- 実行時間の既定は 300 秒で、1〜3500 秒の範囲で指定できます。この時間には起動待ちも含まれます。終了コードは PC に伝わり、時間切れの場合は 124 になります。Ctrl+C や通信断でセッションが終了すると、Launcher は子プロセスを終了させます。標準出力と標準エラーは、PC でまとめて受け取ります。

## 4. ROS 2 と Zenoh を併用する

ROS 2 Jazzy Desktop、colcon、xacro、rmw_zenoh_cpp が使える PC で実行します。初回だけ、`sudo apt install ros-jazzy-ffmpeg-image-transport ros-jazzy-ffmpeg-image-transport-msgs ros-jazzy-image-transport` で PC に映像プラグインを導入し、[API 第 23 節の ROS 2 の準備](07-s1-api.md) を済ませてください。

```bash
./sdk/s1 ros2 build
./sdk/s1 launch ./my_s1_app my_app --seconds 60
# ユーザーアプリを実行せず計測だけ行う場合
./sdk/s1 wifi-gateway --ros2 --seconds 120
```

計測用の `wifi-gateway` が動いている間に、別の端末で次のように受信します。ここで設定している値は Launcher の既定値で、通常の SIM とは分けて使います。

```bash
export ROS_DOMAIN_ID=78 S1_ROS_PORT=7458
./sdk/s1 ros2 topic echo /imu --once
./sdk/s1 ros2 topic echo /battery --once
```

PC のゲートウェイはローカルの TCP 7447 番で待機し、機体との通信には Wi-Fi を使います。既存のゲートウェイがあれば、終了してから始めてください。通常の車輪指令は、計算を確かめるためだけのものです。四輪を浮かせた状態での実出力試験は `gateway` に `--sensors --bench` を、合成映像を機体内で生成する場合は `--onboard-pattern 30` を指定し、それぞれ別々に実行します。四輪を浮かせた状態で、ROS 2 から Wi-Fi 経由で短時間回転させて停止するところまでは確認済みです。USB は、初回導入、純正復旧、個別の診断ツールに使います。実施条件は [API 一覧](07-s1-api.md) を見てください。

映像と音声は、[API 第 21〜23 節](07-s1-api.md) の手順に従って Wi-Fi で取得できます。機体は、純正の dji_camera が停止済みで、dji_hdvt_uav が稼働中のものを使ってください。純正カメラとの同時使用はできません。撮影と録音の許可を確かめ、先のゲートウェイを終了してから実行します。

```bash
./sdk/s1 wifi-gateway --ros2 --seconds 60 \
  --camera 90 --mic-camera-off --mic-seconds 10
```

映像は `--camera live` を付けると連続で取得し、枚数を指定する場合は 1〜300 枚の範囲です。音声は 1〜600 秒を指定できます。`--ros2` が自動で起動するブリッジも、購読者の一つです。PC は H.264 を `/camera/image_color/ffmpeg` に配信し、ffmpeg_image_transport で復号します。Lichtblick では `/camera/image_color` を表示します。機体がないときは、`./sdk/s1 lichtblick sim` で同じ受信経路を試せます。

## 5. トラブル時と純正起動への復旧

| 症状・目的 | 最初に行うこと | 確認する結果 |
|---|---|---|
| スマホが Wi-Fi に接続済みでもアプリがつながらない | 5.1 で通信経路を確認 | 純正アプリで電池残量を受信 |
| 純正映像や画像認識を使いたい、SDK が応答しない | 5.2 で microSD を用意して起動 | SDK が起動せず純正映像が戻る |
| Launcher 終了後もサービスが停止中 | 5.3 で USB から状態を確認 | 対象サービスが running |
| SDK を取り除きたい | 5.4 でバックアップと復元元を照合 | 再起動後に純正アプリで接続と映像を確認 |

PC でユーザーアプリを終了しても、Launcher は機体に常駐したままです。純正映像が戻るのは、Launcher が終了し、監視プロセスがサービスを再開した後です。[サービス構成](02-s1-services.md) も見てください。

Launcher は、起動して TLS 待受の準備を終えると、最初の接続を受け付ける前に dji_vision と dji_camera を停止します。dji_sw_uav は稼働させたままにします。スマホの映像や画像認識は利用できなくなる場合があります。純正サービスの起動を確認できない場合、Launcher は待機した後に終了します。通常の運用は Wi-Fi 経由で、起動時に ADB は要りません。ADB が必要なのは、初回の setup と、明示的に行う USB 保守です。純正カメラに戻す場合は、microSD で SDK の起動を抑止します。

### 5.1　接続だけが失敗する場合

1. 直接接続では、スマホの Wi-Fi 設定で機体の SSID を確かめます。インターネット接続がないと表示されても、Wi-Fi はそのまま維持します。モバイルデータ通信を一時的に切り、純正アプリを開き直します。確かめ終わったら元の設定に戻します。
2. ルーターモードでは、機体とスマホが同じ LAN にあり、端末間通信が許可されているかを調べます。直接接続時の IP は使い回さず、ルーターの接続端末一覧で機体の IP を調べます。
3. 電池残量は取得できるのに映像だけが出ない場合は、5.2 の手順で純正カメラが戻るかを確かめます。映像が出るかどうかだけでは、接続できているかを判定できません。

Wi-Fi の IP アドレスが変わったときは、ルーターで機体の現在の IP を調べ、同じ端末で次のように指定します。初回登録をやり直す必要はありません。

```bash
export S1_IP=192.168.23.5
./sdk/s1 wifi-status
```

上記の IP は例です。指定を解除するには同じ端末で `unset S1_IP` を実行します。

### 5.2　microSD で SDK を起動しない（ADB 不要）

この方法は、setup が Scratch の起動処理に組み込む microSD の確認処理に依っています。microSD を確認しない起動処理が残っている機体では効かないので、先に USB をつないで `./sdk/s1 setup` を実行しておいてください。機体の電源を切り、FAT32 の microSD の最上位に空ファイル `S1SAFE.TXT` を置いてから起動します。二重拡張子に注意してください。カードは起動前に挿入してください。ファイルを取り除いて次回起動すると、通常の起動条件に戻ります。この方法では、鍵、アプリ、設定は削除しません。

Scratch が動作し、機体がカードを認識できることが必要です。機体の電源投入後にカードを挿しても、起動済みの SDK は止まりません。カードがマウントされていない場合、機体側は L1860 の SD デバイスの FAT32 を読み取り専用で調べます。対応しているのは、512 バイトセクターで、MBR または GPT の先頭 16 エントリー内にある FAT32 です。exFAT は対象外です。カード内のコードは実行しません。

PC でカードをマウントし、次の例のパスを実際のマウント先に置き換えて実行します。どのコマンドも、対象は PC 上のカードだけです。restore は、pause と同じく自動起動を抑止します。

```bash
./sdk/s1 restore /media/user/S1
./sdk/s1 restore-check /media/user/S1
# 再開する場合のみ
./sdk/s1 resume /media/user/S1
```

`restore-check` は、PC 上でマーカーがあるかどうかだけを調べます。マーカーを作成したら「S1SAFE.TXT あり」と表示されることを確かめ、上の再開用コマンドは実行せずに、カードを安全に取り外します。カードを機体に挿して起動し、純正アプリで接続と映像を確かめます。復旧中はカードを入れたままにします。SDK を再開するときは、電源を切ってカードを PC に戻し、`resume` の後に「S1SAFE.TXT なし」と表示されることを確かめてから、再度起動します。USB 側の一時停止設定は、これとは別に残ります。

効かない場合は、ファイルがカードの最上位にあること、拡張子、容量 0 バイト、FAT32、setup を適用済みかどうかを見直します。既存の同名ファイルに内容がある場合は上書きせず、別の対応カードを使います。カードを読み取れない場合や Scratch が起動しない場合は、USB 保守を検討します。SDK 未導入の機体にマーカーを置いても、純正ファイルの修復は行われません。

### 5.3　USB で停止中のサービスを再開する

Launcher の稼働中にカメラを強制的に再開すると、SDK の撮影と競合します。この手順は、先に 5.2 で起動を抑止し、それでもまだ停止中のサービスがある場合に使います。以下のコマンドはリポジトリ直下で実行します。

```bash
./sdk/s1 usb auto
./sdk/s1 devices
```

一覧に対象の L1860 が device と表示されたら、以下の SERIAL を、表示されたシリアル番号に置き換えて実行します。対象を確認できない場合は書き込みを進めず、USB ケーブル、接続先、機体の電源を見直してください。

```bash
./sdk/s1 services SERIAL status
# 停止中の対象がある場合のみ
./sdk/s1 services SERIAL recover
./sdk/s1 services SERIAL status
```

status はサービスの状態を表示するだけです。recover は、dji_camera、dji_vision、dji_sw_uav のうち、停止中のものだけを起動します。このコマンドでは機体は再起動しません。検証機では、純正起動時にも `dji_hdvt_cls` は stopped です。この項目が stopped というだけで、復旧に失敗したとは判定しません。

`./sdk/s1 pause --usb` は SDK の起動を一時停止し、`./sdk/s1 resume --usb` は再開します。どちらも機体を再起動します。導入前から存在する確認済みの ADB 起動設定は、そのまま保持します。機体の `/data/sdk.sh` が SDK の確認済みのものと一致しない場合、setup、pause、resume は `Legacy or unknown sdk.sh` と表示して、機体を変更せずに中止します。その場合は、5.4 の `restore-check --usb` で復元元を先に照合してください。

### 5.4　SDK を撤去して導入前の起動状態に戻す

**この操作は機体を再起動します。** 配布済みのアプリと機体のペアリング鍵も削除されるので、必要なソースや成果物は PC に保存しておいてください。復旧するときは、アプリとゲートウェイを停止し、USB ADB が許可されている S1 を接続します。Wi-Fi や Launcher が動作していなくても、復旧元は確認できます。

```bash
# 退避・照合のみ。機体には書き込まない
./sdk/s1 restore-check --usb

```

表示された退避先と、復元元の SHA-256 を確かめます。退避先は `dev-env/artifacts/s1-pair/<ID>/restore-check-*/` です。照合エラーが出たら、退避したファイルと manifest.json を保管し、別機体のバックアップで上書きしないでください。次のコマンドは、照合に成功し、かつ撤去する場合だけ実行します。

```bash
./sdk/s1 restore --usb
```

restore --usb は、現在のファイルを PC に退避し、導入前の dji_scratch.py（既知の ADB 設定があればそれを含む）を復元して、SHA-256 を再照合します。さらに、Launcher、機体の鍵、配布したアプリ、既知の SDK 起動設定を取り除いて、機体を再起動します。再起動後は、純正アプリで接続と通常動作を確かめてください。もう一度 Wi-Fi 開発を行う場合は setup が必要です。

復元対象は SDK が管理するファイルです。起動ファイルに未知の変更があれば、上書きを中止します。工場出荷時のファームウェアの再書き込み、初回の ADB 設定、アカウントや Wi-Fi 設定の初期化、ユーザーコードが別に作ったファイルの消去は行いません。USB ADB が使えない場合や、ストレージが破損している場合は、USB による撤去ができません。microSD で起動を抑止できず、USB 接続もできない場合は、機体の型番、症状、最後に成功した操作、退避先を記録し、メーカーに相談してください。

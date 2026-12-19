# 12　S1 の Wi-Fi 配布と機体内実行

## 01　どこで何が動くか

**通常の開発で USB ケーブルを使うのは、SDK を導入・更新する `s1 setup` と、純正の起動状態に戻す `s1 restore` です。** 登録後は、アプリの配布・起動・停止・観測・削除を Wi-Fi で行います。PC でビルドしたプログラムは S1 の CPU 上で動きます。

ここでは、ひな形から作った `myapp` を例に、`s1 project deploy myapp` が実行される経路をたどります。プロジェクト名は `myapp`、実行ファイル名は `s1_app` です。

```mermaid
flowchart LR
  subgraph PC["PC"]
    C["ビルド・配布"]
    R["観測・記録"]
  end
  subgraph S["S1"]
    L["Launcher"] -->|専用ソケット| M["units.py"]
    M -->|展開・起動| A["myapp"]
    T["配信ノード"] <-->|機体内 Zenoh| A
    T <-->|計測・制御| H["純正サービス"]
  end
  C <-->|TLS 38652| L
  R <-->|Zenoh TCP| T
  R <-->|アプリ別ポート| A
```

| 接続 | 担当する処理 | PC を切断した場合 |
|---|---|---|
| TLS によるアプリ管理 | 配布、状態照会、起動、停止 | 登録済みの常駐プロセスは動作を継続 |
| TLS による一時実行 | `bench` の監視、走行許可、撤去 | 許可は期限切れになり、切断検出後にアプリを終了・撤去 |
| Zenoh による通信 | センサー入力、アプリ出力、PC での観測 | 機体内の通信は継続。PC が送っていた入力は途切れる |

PC に制御用の中継プロセスは不要です。常駐アプリでも、目標点などを PC から受ける設計なら、切断時に入力が古くなることを考慮します。**アプリを起動する権限と車輪を動かす許可は別です。**

## 02　導入時に置くものと、配布ごとに作るもの

### USB で準備する実行環境

`s1 setup` は機体の起動ファイルを検証・退避し、Scratch の起動処理から Launcher を呼び出せるようにします。登録時には Wi-Fi も使い、PC から機体への接続を確認します。通常のアプリ配布で次の基盤を入れ直す必要はありません。

| S1 の `/data/s1-launcher/` 以下 | 役割 |
|---|---|
| `s1_wifi` | Wi-Fi の TLS 接続を受ける Launcher |
| `key`、`unit-id` | 機体固有の事前共有鍵と、名前空間に使う識別子 |
| `units.py` | 起動時の登録確認、配布データの展開、プロセス管理 |
| `telemetry/s1_telemetry` と同階層のライブラリ | 機体情報、カメラ、音声、センサー・制御の各プロセスが使うプログラム |
| `work/` | UID 29051 が使う領域。常駐アプリと一時アプリの配置先 |

Launcher は機体内の補助プロセスを準備し、TLS 接続を受け付ける前に一般権限へ移ります。配布を扱う Python プロセスも、UID と GID を 29051 に切り替えてから `units.py` を読み込みます。PC から毎回管理用スクリプトを転送する必要はありません。

### PC で作るアプリ

開発コンテナの基準ディレクトリは `/robo-dev-env/` です。`s1 project build myapp` はビルドまで行います。`deploy` もビルドを行うので、事前の `build` は任意です。

```text
workspace/s1/app/myapp/                       ソースと io.yaml
dev-env/artifacts/bin/s1/zenoh-api19/<key>/  配布用の出力
  bin/s1_app                                ARMv7 の実行ファイル
  lib/liblwrcl.so                           依存ライブラリの例
  lib/libzenohc.so
  lib/…                                     使用するメッセージ型など
```

`<key>` はプロジェクトのパス、ビルド用イメージ ID、ABI から計算する 16 桁の識別子です。同じ場所で再ビルドすると値が同じになるため、バイナリの同一性はファイルの SHA-256 で確認します。

ビルド対象は `s1-zenoh`、ABI は `armeabi-v7a`、Android API は 19 です。ビルド処理は ELF の依存関係を再帰的に調べ、端末のシステムライブラリを除く必要な共有ライブラリを集めます。ランタイムのハッシュとリンク元との一致を確認し、配布用コピーから不要なシンボルを取り除きます。

上の構成は既定の `--backend zenoh` の場合です。`--backend native` では [native-build](../../../../sdk/tools/native-build) が次の配布物を作ります。

```text
dev-env/artifacts/bin/native/s1/myapp/android/build.XXXXXXXX/   配布用の出力
  bin/s1_app                                ARMv7（API 19）の実行ファイル。LWRCL Native でリンク
  lib/onboard_relay                         機体内中継（io.yaml に relay を書いた場合だけ）
  lib/…                                     アプリと中継が使う共有ライブラリ
dev-env/artifacts/bin/onboard-relay/s1-zenoh/build.XXXXXXXX/   中継単体のビルド結果
```

- 中継は [relay/build](../../../../sdk/robot/relay/build) が `io.yaml` から生成し、`s1-zenoh` のターゲットでビルドします。アプリ本体は `android` ターゲット、`armeabi-v7a` で LWRCL Native を使ってビルドします。native-build は中継の `onboard_relay` と共有ライブラリをアプリの `lib/` に写します。同じ名前のライブラリの中身が違えば中止します。
- 中継の契約値は、`io.yaml`、信号カタログ、`signal_io.py`、`app_io.py`、`relay/build` の各ファイルの SHA-256 をまとめた SHA-256 です。アプリにはコンパイル時の定義 `ROBOT_RELAY_CONTRACT` で、中継には `--contract` で同じ値を組み込みます。ビルド中にこれらのファイルが変わった場合は中止します。起動時にはアプリに組み込んだ起動監視（`supervise.cpp`）が値を照合します。
- `runtime.ipc_group` を書き、`relay` を書いていないアプリは、中継と起動監視を含まない配布物になります。
- `myapp` の位置のフォルダー名は機体の登録名です。ノードを持つプロジェクトのノードは `プロジェクト名-ノード名`（例 `dev-env/artifacts/bin/native/s1/duo01-plan/android/`）なので、別のプロジェクトにある同じ名前のノードとは混ざりません（[build-project](../../../../sdk/tools/build-project) の `ROBOT_NATIVE_NAME`）。
- `build.XXXXXXXX` は、ビルドのたびに `mktemp` で作る新しいフォルダー（`XXXXXXXX` は 8 文字のランダムな名前）です。ビルドが成功すると、同じアプリとターゲットの古い `build.*` を消します。送信中の `deploy` が共有ロックを持つフォルダーは残り、次のビルドで消えます。失敗したビルドのフォルダーはその場で消します。

ノードを持つプロジェクト（[01 の第 5 節](01-s1-architecture.md)）では、ノードごとに上のどちらかの配布物を 1 つ作り、機体に `プロジェクト名-ノード名` の登録名で 1 件ずつ登録します。機体の `work/projects/` 以下には、ノードの数だけ通常のアプリと同じフォルダができます。

## 03　PC から Launcher へ送るデータ

### 接続先と認証

PC は `workspace/settings/s1-pair/<機体ID>/` の `address` と `key` を使い、機体の `wlan0` の TCP 38652 番へ直接接続します。`S1_IP` は TLS 接続先の一時指定です。認証には登録した機体の 32 バイトの事前共有鍵を使います。通信方式は TLS 1.2、暗号スイートは `TLS-PSK-WITH-AES-128-GCM-SHA256` です。鍵は配布データに含めません。

```mermaid
sequenceDiagram
  participant C as PC
  participant L as Launcher
  participant M as 機体内の管理プロセス
  C->>L: TLS 接続と機体ごとの鍵による認証
  C->>L: APP1
  L-->>C: READY
  C->>L: バイト数 deploy myapp 2
  C->>L: ファイル一覧とファイル本体
  L->>M: 専用ソケットで順次転送
  M->>M: 検査・展開・切り替え・停止状態で登録
  M-->>L: 実行結果とポート一覧、またはエラー
  L-->>C: JSON 応答
```

`READY` はアプリ管理の要求を受け付けられるという応答です。配布成功の判定には最後の JSON 応答を使います。`s1 wifi-status` は TLS の疎通を確認し、`s1 project installed` は `APP1` の応答まで確認します。

### 配布データの並び

1. 操作行には「配布データのバイト数、操作名、プロジェクト名、数値引数」を空白区切りで書き、改行で終えます。`deploy` の引数 2 は停止状態での登録を要求します。対応していない機体は要求を拒否します。
2. 配布データの先頭行は JSON 配列です。たとえば `[["bin/s1_app", 120000], ["lib/libdemo.so", 8000]]` のように、相対パスとバイト数を列挙します。数値は説明用です。
3. 改行の直後に、一覧と同じ順番で各ファイルの生バイト列を連結します。境界は一覧のサイズで決まります。先頭行を含む上限は 64 MiB です。

PC は送信時に 8 KiB ずつ TLS に書き込みます。Launcher は復号した内容を最大 16 KiB のブロックにまとめ、機体内の専用ソケットへ渡します。この二つのサイズはファイルの境界と独立しています。

## 04　機体内での展開と版の切り替え

`myapp` の常駐登録先は **`/data/s1-launcher/work/projects/myapp/`** です。管理プロセスは受信した内容を順に読み、一時ディレクトリへ直接書き込みます。S1 に圧縮ファイルを保存して解凍する工程はありません。

```text
/data/s1-launcher/work/
  units.lock                        起動や切り替えを直列化
  projects/
    .upload-<一時名>/               転送・検査中の作業領域
    myapp/
      current -> tmp<識別子>        実行対象を指す相対シンボリックリンク
      tmp<識別子>/
        bin/s1_app                  実行ファイル
        lib/                        この版専用の共有ライブラリ
        sha256.json                 展開時に計算したファイル別のハッシュ
      unit.json                     自動起動設定と版番号
      process                       PID、開始時刻、ポート
      app.log                       標準出力と標準エラーの追記先
```

### 書き込む前と書き込み中の検査

- 一覧の行は改行を含めて最大 64 KiB、項目数は 1～512 件です。`bin/` には実行ファイルを 1 個だけ置きます。
- パスは `bin/` または `lib/` 直下に限定し、重複、親ディレクトリへの参照、不正なサイズ、不足・余剰データを拒否します。
- 64 KiB のバッファを再利用し、同じデータをファイルへの書き込みと SHA-256 の計算に使います。実行ファイルのモードは `0700`、ライブラリは `0600` です。

### 既存のアプリが動いている場合

1. `.upload-<一時名>/` で展開と検査を完了し、版ごとのディレクトリを `myapp/` の下へ移動します。ここまでは稼働中の版を使い続けます。
2. 旧プロセスを停止し、`os.replace` で `current` リンクを置き換えます。リンクの切り替えは原子的です。停止から起動までには中断時間があります。
3. 自動起動を無効にして unit.json を保存し、登録成功後に旧版を削除します。

転送途中の切断では作業領域を破棄します。登録情報の保存に失敗した場合は旧リンクを復元し、稼働していた旧版の再起動を試みます。停電時や旧版自体が起動できない場合まで復旧を保証する仕組みではありません。

## 05　Android が実行するファイルと起動条件

### 常駐プロセスの起動

`s1 project start myapp` が登録済みのアプリを起動します。管理プロセスは `current/bin/` 内の唯一の実行ファイルを選び、Python の `subprocess.Popen` で独立したセッションとして起動します。Android の APK インストールや systemd の登録は行いません。

`P` を `/data/s1-launcher/work/projects/myapp` と表すと、起動条件は次のとおりです。

| 項目 | 値と使い方 |
|---|---|
| 実行パス | `P/current/bin/s1_app`。実体は選択した版の `bin/s1_app` |
| 作業ディレクトリ、`HOME`、`TMPDIR` | `P`。相対パスで作成するファイルの基準 |
| `LD_LIBRARY_PATH` | `P/current/lib`。Android の動的リンカーが同じ版の共有ライブラリを探索 |
| `S1_NAMESPACE` | `/s1_<機体ID>`。ID 内のハイフンはアンダースコアに変換 |
| `S1_PROJECT_NODE` | `myapp`。登録名の `-` を `_` に置き換えた ROS 2 のノード名（[robot_units.py](../../../../sdk/tools/robot_units.py) の `launch_env`）。たとえば登録名 `P-vision` のノードは `P_vision` という名前で動きます |
| `ZENOH_CONFIG_OVERRIDE` | 待受先、接続するピア、探索と共有メモリの設定 |
| 標準入出力 | 入力は `/dev/null`、出力とエラーは `P/app.log` |

起動から約 0.3 秒後、管理プロセスはプロセスの生存と実行ファイルを確認します。`process` には PID、`/proc/<PID>/stat` の開始時刻、待受ポートを保存します。状態確認や停止時には開始時刻と `/proc/<PID>/exe` の実体も照合し、PID の再利用による取り違えを防ぎます。

### 機体内の通信と PC からの観測

アプリは TCP 17678 以降の空きポートを選びます。機体内ではループバックで配信ノードと起動済みのアプリに接続します。Wi-Fi の IPv4 アドレスが取得できれば、そのアドレスでも待ち受けます。

| TCP ポート | 接続先 | 代表的な用途 |
|---|---|---|
| 17674 | `s1_hw` | 機体情報・負荷 |
| 17675 | `s1_camera` | カメラ映像 |
| 17676 | `s1_mic` | 音声 |
| 17677 | `s1_telemetry` | 車輪・姿勢・制御 |
| 17678 以降 | ユーザーアプリ | 各アプリの入出力 |

PC は管理応答のポート一覧を機体ごとの `app-ports.json` に保存します。Zenoh のトピック通信は TLS 管理接続とは別の経路を使います。信頼できるネットワークで運用してください。

## 06　常駐登録と一時実行の使い分け

| 項目 | `s1 project deploy myapp` | `s1 bench myapp --raised` |
|---|---|---|
| 用途 | 継続運用するアプリの登録 | 四輪を浮かせた状態での単発試験 |
| 機体内の親ディレクトリ | `work/projects/myapp/` | `work/projects/once_<24桁の16進数>/` |
| 実行ファイル | `current/bin/` 内の 1 個 | 同じ構造。常駐版と別に展開 |
| 起動設定 | `unit.json` に保存 | 一時登録・自動起動無効。`S1_ONESHOT=1` |
| ログ | 機体内の `app.log` に追記 | 終了時に末尾最大 256 KiB を PC に返す |
| 終了後 | `remove` まで配置を維持 | 作業ディレクトリを撤去 |

### 常駐アプリの状態の読み方

`s1 project status myapp` の例です。値は説明用です。

```text
myapp active disabled pid=8123 port=17678 revision=2
```

`active` は現在実行中、`disabled` は次回の機体起動時に自動起動しないという意味です。`revision` は配布成功時に進む版番号です。

| 操作 | 現在のプロセス | 次回の機体起動 |
|---|---|---|
| `start`、`stop`、`restart` | 起動、停止、再起動 | 設定を維持 |
| `enable`、`disable` | そのまま。`--now` 付きで起動・停止 | 自動起動を有効・無効にする |
| `remove` | 停止して機体上のプロジェクトを削除 | 起動対象から外れる。PC のソースは残る |

自動起動は機体の起動時に `units.py` が登録を読み、対象を順に起動する仕組みです。実行中に異常終了したプロセスを常に再起動する監視機能はありません。

### 一括操作

S1 の CLI は管理操作の対象が `all` のとき、Wi-Fi で `bulk_start all 0` のように一括操作専用の要求を送ります。登録時に unit.json に保存する order が実行順を決めます。アプリの更新時も order は維持されます。管理側は登録一覧のロックを取得し、対象を確定して各アプリに個別操作を適用します。SIM も同じ処理を使います。

起動は登録順、停止・削除は逆順です。restart は逆順の停止をすべて完了してから起動します。各操作は他のアプリの失敗後も続け、最後に失敗した名前と原因を返します。成功分は取り消しません。停止に失敗した場合、restart の起動段階には進みません。ログはアプリごとに応答サイズを配分し、長い出力は末尾を返します。

### 登録済みアプリの監視付き実行

`s1 project start NAME --supervised` は転送なしで登録済みの実行ファイルとライブラリの SHA-256 を照合し、機体内で起動します。起動中は認証済み接続で BENCH_KEEP を送ります。終了・切断時には実行を終了し、登録を保持します。

### 一時実行の監視と走行許可

**車輪が回る可能性があります。** 四輪を浮かせて機体を固定し、ジンバルの周囲を空け、他の操縦アプリを終了してから試験します。

PC は観測用ポートを問い合わせ、記録の準備をしてから 一意な名前で `deploy` し、別の `supervised` 要求で起動します。試験後は `remove` を送ります。機体はポートの使用可否を再確認し、起動用のパイプを開放します。PC は `POLL` で状態を確認し、試験中に約 100 ms ごとに `BENCH_KEEP` を送ります。走行許可は 400 ms で失効します。

`POLL` だけでは走行できません。走行許可の失効と、TLS の切断検出・プロセスの終了・ファイルの撤去は時点が異なります。切断時にはログの受信も保証されません。

## 07　学習済みモデルはどこで推論するか

標準の推論プロジェクトでは、PC で学習したモデルを ONNX へ書き出し、`onnx2c` で重みと演算を含む `model.c` に変換します。生成した C コードを C++ ノードと一緒に ARMv7 用にビルドします。機体が起動するのは、推論処理を組み込んだ実行ファイルです。

```mermaid
flowchart TD
  subgraph PC["PC"]
    PT["PyTorch"] --> ON["ONNX から model.c を生成"]
    ON --> EX["ARMv7 用 s1_app"]
  end
  subgraph S["S1"]
    O["センサーと目標点"] --> X["入力の整形・鮮度確認"]
    X --> F["model::forward"]
    F --> V["推論結果の配信"]
  end
  EX -->|Wi-Fi で転送| F
```

目標追従のひな形では自己位置 `odom` に加えて目標点 `rl/goal` が必要です。推論出力の `rl/cmd_vel` は評価用です。実機の車体が購読する `cmd_vel` とは別のトピックです。モデルが推論できても、それだけで車輪が回るわけではありません。

一方、[往復試験の smooth-01](../../User/RoboMaster-S1/09-shuttle.md) は学習した 5 個の係数をビルド時に組み込み、機体上で車輪の回転量と経過時間から `cmd_vel` を計算します。PC は速度指令を逐次計算せず、試験の開始、走行許可の更新、観測、終了処理を担当します。

### 静止状態での実測例

L1860 の `widecheck01` は、隠れ層 256 × 2、重み 66,560 個の目標追従モデルを使う検証用アプリです。機体の姿勢・位置から仮想の目標点を作り、速度を配信せずに出力を記録します。この検証では目標点の外部配信は不要です。

| 測定条件 | 結果 |
|---|---|
| 8,190,201 バイトの配布データ | PC の一時実行開始から起動応答まで約 3.27 秒 |
| PyTorch の参照値 64 件との比較 | 最大絶対誤差 2.98 × 10⁻⁸ |
| 実機入力で 200 回 | 平均 20.13 Hz。推論時間の中央値 1.78 ms、95 パーセンタイル 1.95 ms、最大 2.87 ms |

推論時間は `model::forward` の前後を機体内の単調時計で測った値です。通信、車輪の応答、走行精度は含みません。

## 08　配布結果の確認と障害の切り分け

### 動作を変えずに確認する

既に登録済みの `myapp` がある場合の例です。最初の 4 行で接続先と登録一覧を確認し、続く 3 行では実際のアプリ名を使います。

```bash
s1 id
s1 wifi-status
s1 project installed
s1 info
s1 project status myapp
s1 project check myapp
s1 project logs myapp -n 50
```

`check` は機体の `current/bin` と `current/lib` を再読し、展開時の `sha256.json` と比較します。ファイルの増減も検出します。手元のビルドと同じ版かを調べるには、PC 側の実行ファイルの SHA-256 も計算し、`check` が表示する同じ相対パスの値と比較します。

| 症状 | 調べる順番 |
|---|---|
| 一覧に機体がない | `s1 list` は PC の登録一覧。ワークスペースと初回の `setup` を確認 |
| TLS 接続ができない | 選択した ID、電源、登録 IP、Wi-Fi の端末間通信、他の実行中のセッションを確認 |
| TLS は通るが `APP1` が拒否される | 対応する Launcher が必要。USB で `s1 setup` を実行し、安全を確保して機体を再起動 |
| 転送後に応答が途切れた | 再送前に `installed` と `status` で版番号と状態を確認。処理が完了して応答だけが届かなかった可能性がある |
| 起動に失敗する | `logs`、`check`、ABI、共有ライブラリ、ポート競合を確認。診断用の `s1 shell` では `df` と `ps` も使用可能 |
| 起動中だが出力がない | `s1 topic list -t`、名前空間、必要な入力と鮮度、購読者の有無、アプリ別ポートを確認 |

### 実装を追うための索引

| 処理 | リポジトリ内のソース |
|---|---|
| ビルドと依存関係 | [sdk/tools/build-project](../../../../sdk/tools/build-project)、[cmake-build](../../../../sdk/tools/cmake-build) |
| 配布データの生成・一時実行 | [sdk/tools/s1_onboard.py](../../../../sdk/tools/s1_onboard.py)、[s1_once.py](../../../../sdk/tools/s1_once.py)、[s1_session.py](../../../../sdk/tools/s1_session.py) |
| PC 側の認証・操作 | [sdk/robot/s1/wifi/client.py](../../../../sdk/robot/s1/wifi/client.py)、[projects.py](../../../../sdk/robot/s1/wifi/projects.py) |
| 機体側の受信・権限分離 | [main.cpp](../../../../sdk/robot/s1/wifi/main.cpp)、[projects.hpp](../../../../sdk/robot/s1/wifi/projects.hpp)、[onboard.hpp](../../../../sdk/robot/s1/wifi/onboard.hpp) |
| 機体の units.py の配布元 | [sdk/tools/s1_project_device.py](../../../../sdk/tools/s1_project_device.py) の `wifi_loop`、`service`、`deploy`、`start`、`once` |

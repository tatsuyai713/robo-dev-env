# 02　C++ アプリと学習プロジェクトの作成（RoboMaster S1）

SIM は標準で ROS Namespace `/sim` を使います。`io.yaml` には実機と共通の `/odom` などを指定し、SIM の通信用 CLI や MCAP では `/sim/odom` を参照します。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

この章では、自分で書いた C++ で受信データを処理し、機体からメッセージを送るアプリを作ります。機械学習を使わない場合は、手順 1〜2 で SIM での実行まで終わります。学習と推論を試す場合は、手順 1 から 4 に進んでください。手順 4〜7 のビルドとテストに、実機は要りません。

## VS Code から開発コンテナに接続

Windows では [WSL からの接続手順](../../../../VSCode-WSL.md) に従います。GUI を起動した WSL で `robo-dev-env` に移動して `code .` を実行し、F1 → **Dev Containers: Reopen in Container** を選びます。稼働中の desktop に直接 Attach する方法もあります。Linux ホストでは VS Code に Dev Containers を入れ、`robo-dev-env` を開いて同じ Reopen 操作を行います。接続後に新しい統合ターミナルを開きます。

```bash
pwd
command -v s1
```

標準では、順に `/robo-dev-env`、`/usr/local/bin/s1` と表示されます。ホストの保存場所が表示された場合は、左下の接続表示を見直し、コンテナに接続できてからターミナルを開き直してください。

### 実機なしで一度通して試す

[01](01-drive.md) の手順 1〜3 でデモまで終えたら、VS Code の統合ターミナルで次の 4 行を順に実行します。USB、機体の登録、Wi-Fi の設定は、どれも要りません。最後の行を実行する前に、ブラウザで KDE を開いておいてください。

```bash
s1 project new mytraining --training
s1 train mytraining
s1 project new mycontroller --from mytraining
s1 sim mycontroller --live
```

ここで一度実行した場合、手順 4〜7 は解説として読んでください。同じ名前でもう一度新規作成や学習をしようとすると、既存のファイルを保護するために失敗します。もう一度走らせるだけなら、最後の 1 行だけで足ります。**注意｜deploy と run で --sim を省略すると実機向けになります。**

## 1　プロジェクトの種類

| テンプレート | 目的 | 自分で編集するファイル | 次の操作 |
|---|---|---|---|
| app | 実機で動く C++ を書く | main.cpp、CMakeLists.txt | 手順 2 でビルド |
| training | 仮想機体でモデルを学習する | training.json、io.yaml、train.py、model_io.py | 手順 4 で train |
| inference | 学習済みモデルを使う C++ アプリを作る | control.hpp、main.cpp | 手順 5〜6 でビルドとテスト |

学習用パッケージは `s1 project list --training`、実行用の C++ プロジェクトは `s1 project list --app` に表示されます。学習後に `s1 project new mycontroller --from mytraining` を実行すると、学習済みの重みを組み込んだ別のプロジェクトができます。ビルド・配置・実行にはこの `mycontroller` を指定します。

`s1 project new` は、指定した名前でフォルダを作り、同時に PC 側へ登録します。名前は英小文字で始め、英小文字、数字、ハイフン、下線だけを使って 49 文字以内にします。01 の `smooth-01` は組み込みの往復サンプルで、こうした組み込みの名前や、既存のプロジェクト名は使えません。

## 2　C++ アプリを作ってビルドする

### フォルダを作る

VS Code の統合ターミナルに次の行を貼り付けて、Enter を押します。ターミナルへの貼り付けは Ctrl+Shift+V です。

```bash
s1 project new myapp
```

`myapp` は自分で決めた名前です。`--training` や `--from` を付けない場合は通常の C++ アプリが作られます。すでに作成済みなら、次の 2 行から再開してください。

```bash
s1 project list
s1 project info myapp
```

一覧に `myapp app` と出ていれば、登録されています。info は、フォルダの場所と project.json の内容を表示します。

```text
/workspace/artifacts/s1-projects/myapp/
├── project.json     種類 app と実行ターゲット my_app
├── CMakeLists.txt   コンパイルするソースとライブラリ
├── peer.hpp         LWRCL による送受信と自動診断
└── main.cpp         受信データと送信内容を扱う control()
```

### 送るメッセージを変える

1. VS Code 左側の **エクスプローラー → artifacts → s1-projects → myapp → main.cpp** を開きます。Ctrl+P を押して `artifacts/s1-projects/myapp/main.cpp` と入力しても開けます。
2. Ctrl+F で `constexpr char greeting` を探し、その行を次の行に置き換えて、Ctrl+S で保存します。

```cpp
constexpr char greeting[] = "Hello from myapp!";
```

`control(raw)` には最新の JSON が渡ります。送信する文字列を返してください。[診断配信](../diagnostics.md) は SDK が行います。SIM では `/sim/sdk/raw` の入力を受け取り、`/sim/user/hello` にメッセージを 3 回送って終了します。実機では手順 3 のとおり動作します。ひな形のままなら、車輪は回りません。

### 実機用の実行ファイルを作る

```bash
s1 project build myapp
```

`myapp` はプロジェクト名です。よく似た `my_app` のほうは、CMakeLists.txt の `add_executable(my_app main.cpp)` が定義する実行ターゲットの名前です。ソースファイルを増やしたときは、この括弧の中の main.cpp の後ろにファイル名を書き足します。ターゲット名を変えた場合は、project.json の target も同じ名前に直してください。

実機向けには Android NDK のコンテナで ARMv7（armeabi-v7a、API 19）用の実行ファイルとライブラリを用意します。ここまでの操作では、機体には何も書き込まれません。

### 実機を使わず通常の C++ アプリを試す

```bash
s1 sim myapp
```

このコマンドは、app テンプレートから作ったアプリを PC 用にコンパイルし、PC 内の deployed/my_app に配置して、仮想機体に接続します。実行すると、/sim/user/hello の送信結果がターミナルに表示されます。/sim/user/hello が何件記録されたかは、artifacts/s1-sim/myapp/app-日時/topics.json で分かります。通常のアプリの試験で調べるのは、プロセスが正常に終了したかどうかと、シミュレーターと通信できたかどうかです。目標に到達したかどうかの判定は、推論用のアプリにしかありません。実機がなければ、手順 3 は飛ばしてください。

## 3　USB で転送し、機体内で複数のアプリを動かす

新しい通常アプリと推論アプリは、`s1 project info myapp` で `"runtime": "zenoh-peer"` と表示されます。どちらも SIM と実機で同じ C++ ソースを使います。実機では機体内の LWRCL ノード同士が標準の Zenoh バックエンドで直接通信します。PC や外部ゲートウェイを常駐させる必要はありません。

**機体内と同じ Wi-Fi 上で通信できます。** 既存の機体 SDK が扱うセンサーや指令のブリッジには未接続です。トピック名を合わせても、実機のセンサー値が自動で届いたり、出力が車輪に送られたりはしません。PC での探索と Lichtblick への接続は別の操作です。

**PC でトピックを確認する**　信頼できる Wi-Fi に接続してからプロジェクトを起動してください。起動時に wlan0 の IPv4 アドレスがあれば、機体内に加えて Wi-Fi でも Zenoh の探索と TCP 通信を有効にします。アドレスが変わったらプロジェクトを停止して再起動します。

```bash
s1 node list
s1 topic list -t
s1 topic echo /diagnostics
```

標準の ROS 2 CLI も使えます。新しい Bash で次を実行します。最初の行は現在の端末に ROS 2 を読み込み、通信を rmw_zenoh_cpp、ドメインを 78 に設定します。ルーターを待たず、マルチキャストで相手を探索し、TCP で直接通信します。[ドメインと Zenoh の探索設定](../diagnostics.md) も参照してください。

```bash
source /sdk/tools/peer-ros2.bash s1
ros2 node list --no-daemon --spin-time 2
ros2 topic list -t --no-daemon --spin-time 2
ros2 topic echo /diagnostics --once
```

PC では ROS 2 Jazzy と rmw_zenoh_cpp が必要です。上のコマンドは実機用ドメイン 78 のピアとして参加します。同じドメインの他機体も対象です。select は探索範囲やトピックを分離しません。同じネットワークの端末が購読・配信できるため、複数台で共通のトピックを使う場合は送受信先を確認してください。

WSL や Docker の NAT、アクセスポイントの設定でマルチキャストが届かないときは、`s1 project run` の出力にある Wi-Fi 側の IP とポートを指定して直接接続できます。次のアドレスは例です。

```bash
ROBOT_ZENOH_PEER=192.168.1.23:17678 s1 topic list -t
```

### 機体を選ぶ

[01 の手順 4](01-drive.md) で登録した S1 を USB で 1 台だけ接続します。`s1 list --usb` は接続した機体のシリアル番号を読み取り、登録情報を更新します。通常の `s1 list` は保存された一覧を表示します。旧形式の ID が表示される機体は、1 台ずつ接続して更新してください。

```bash
s1 list --usb
# 「シリアル番号」を一覧に表示された値に置き換える
s1 select シリアル番号
s1 id
s1 info
```

登録が 1 台だけなら自動で選ばれます。`s1 list` の `*` は選択中の機体です。`s1 select` の選択はワークスペースのほかの端末にも反映されます。環境変数 `S1_ID` が設定されていればそちらが優先されます。切り替える前に `unset S1_ID` を実行してください。

`s1 info シリアル番号` は選択を変えずに照会します。表示される ROS 2 ノードは PC のブリッジから見える範囲です。機体の端末を開くには、USB 接続中に `s1 shell` または `s1 shell シリアル番号` を使います。Android の root シェルを終了するには `exit` と入力します。

### アプリを転送、起動、停止する

```bash
s1 project deploy myapp
s1 project run myapp
```

`deploy` はソースをビルドしてアプリごとに転送します。`run` は転送済みのアプリを起動します。起動後に USB を抜いても実行は続きます。別名のアプリも同じ手順で起動できます。テンプレートの `myapp` は、別のプロジェクトが `/sdk/raw` に空でない `std_msgs/msg/String` を配信するまで入力を待ちます。受信すると `/user/hello` にメッセージを配信します。

停止時も選択中の機体を USB で接続します。

```bash
s1 project stop myapp
```

ソースの変更を反映するときは、停止、再転送、起動の順に操作します。別プロジェクトから移行するときは、別名で作成し、編集内容を移してください。

## 4　学習プロジェクトを作る

### 学習から推論アプリの実行まで

この例では、現在位置から目標点に近づくための、前後と左右の速度を求めます。最初に決めるのは、何を測れるか、NN にどの順序で渡すか、出力をどう解釈するかです。重みだけからは、座標系や単位を復元できないためです。

```text
PC で学習
  シミュレーターの現在姿勢と目標点
    ↓ train.py の observe() で機体基準の 2 値に変換
  NN → 速度 2 値 → シミュレーターを進めて成績を評価
    ↓ optimize() が重みを更新
  policy.npy（重み）＋ model.json（入出力仕様）
    ↓ s1 project new mycontroller --from mytraining
  weights.hpp ＋ 推論・通信の C++ ソース
    ↓ s1 project build mycontroller --sim
  PC 用実行ファイル → deploy --sim → run --sim

実行時のデータの流れ
  /odom ＋ /rl/goal
    ↓ SIM と実機で共通の LWRCL ノードが受信
  observe() → step() → control() → model.predict()
    ↓ 速度を検査して Twist に変換
  /rl/cmd_vel → 試験側で速度指令を利用
```

### 入出力を決める場所

| 段階 | この例で使う値 | 実装箇所 |
|---|---|---|
| 受信 | 現在の x、y（m）、yaw（rad）と、同じ odom 座標系の目標 x、y（m） | 共通の main.cpp |
| NN 入力 | float32 の 2 要素。機体の前方、左方の順。無次元 | Python と C++ の observe() |
| NN 本体 | 入力 2 → 隠れ層 8 → 出力 2。各層に tanh、バイアスなし | train.py の matrices()・infer() と policy.hpp の infer() |
| NN 出力 | float32 の 2 要素。前方 vx、左方 vy の順。各軸 ±0.08 m/s 以内 | control.hpp で model.predict() の戻り値を利用 |

たとえば、現在位置が原点、yaw が 0、目標が前方 0.10 m の場合を考えます。目標との差を機体基準に回転し、距離と 0.20 m のうち大きいほうで割るので、NN への入力は [0.5, 0] になります。この値は速度ではありません。距離が 0.05 m 以下のときは入力が [0, 0] になり、step() は停止指令を返します。

[学習コード](../../../../../sdk/sim/learning/s1/train.py) と [入出力仕様の定義](../../../../../sdk/sim/learning/s1/model_io.py) の元は SDK にあり、プロジェクトの作成時に両方のソースが training フォルダにコピーされます。VS Code で編集するのは、このコピーのほうです。自分の課題に合わせて入力や出力を変える場合にどこを直すかは、手順 6 で説明します。


ここからの操作に、実機は要りません。先ほどと同じ VS Code の統合ターミナルで操作します。

```bash
s1 project new mytraining --training
s1 project info mytraining
```

```text
/workspace/artifacts/s1-training-packages/mytraining/
├── project.json     種類 training、入口 train.py
├── train.py         学習ループ。rollout() の score が報酬
├── model_io.py      重みの配置、入出力の順序と単位
├── io.yaml          推論時のロボット入出力
└── training.json    学習に使う設定
```

**エクスプローラー → artifacts → s1-training-packages → mytraining → training.json** を開きます。初回は、次の初期値のまま進めてください。

```json
{
  "engine": "mujoco",
  "seed": 43,
  "physics_generations": 3
}
```

| 設定 | 意味 | コマンドで指定する場合 |
|---|---|---|
| engine | 物理シミュレーター。mujoco または isaac | `--engine mujoco` |
| seed | 乱数の初期値。0 以上の整数 | `--seed 43` |
| physics_generations | 物理シミュレーターで追加学習する世代数。1 以上の整数 | `--physics-generations 3` |

報酬を変えたい場合は、mytraining/train.py の rollout() を開きます。prev-distance が目標に近づいた距離で、このほかに接触したときは減点、到着したときは加点しています。最初はそのまま保存して、次を実行してください。選んだシミュレーターのコンテナの中で、このプロジェクトの train.py が実行されます。

```bash
s1 train mytraining
```

優先順位はコマンドのオプション、[s1 config の保存値](../config.md)、training.json の順です。学習をやり直す場合は、新しい名前で training を作成します。Isaac を使う場合は、先に [04 の GPU と利用条件](04-isaac.md) を読んでください。

学習が終わって入力待ちに戻ったら、結果を見ます。設定を置いた s1-training-packages と、結果が入る s1-training は別のフォルダなので、間違えないようにしてください。

```bash
ls /workspace/artifacts/s1-training/mytraining
s1 project info mytraining
```

`metrics.jsonl` に進捗、`manifest.json` に学習条件と識別情報、`policy.npy` にモデルの重みが残ります。

## 5　学習結果から新しい C++ アプリを作る

**推論パッケージを作成する `s1 project new NAME --from TRAINING` の実行時に、YAML から `io.hpp` と `signals.hpp` が自動生成されます。** 学習パッケージの作成時には、編集用の `io.yaml` が配置されます。YAML の保存時や `train`、`build` の実行時には再生成されません。

VS Code で `/workspace/artifacts/s1-training-packages/mytraining/io.yaml` を開き、使う信号の行の `# ` を外して保存します。[機種ごとの選択例と C++ の使い方](../signals.md) を参照してください。追加信号は初期状態では無効です。[標準の YAML](../../../../../sdk/policy/s1_lwrcl/io.yaml) は次の 3 系統を定義しています。旧プロジェクトにこのファイルがなければ標準値を使います。

| 方向 | 名前 | 標準トピック | 型と使用する値 |
|---|---|---|---|
| 入力 | pose | /odom | nav_msgs/msg/Odometry の位置 x、y と姿勢四元数 |
| 入力 | target | /rl/goal | geometry_msgs/msg/Point の x、y（m） |
| 出力 | velocity | /rl/cmd_vel | geometry_msgs/msg/Twist の linear.x、linear.y（m/s） |

別のトピックで使う場合は各 `topic` を異なる絶対名に変更します。型とフィールド順は現行の `s1_goal_mlp_v1` 専用で、互換性のない指定は生成時に拒否します。学習アルゴリズムやネットワークの次元は変わりません。

```bash
# 保存した YAML を読み込み、LWRCL のひな形と io.hpp を作成
s1 project new mycontroller --from mytraining
# ビルド前に生成結果を確認
cat /workspace/artifacts/s1-projects/mycontroller/io.hpp
s1 project info mycontroller
s1 project build mycontroller --sim
```

任意の YAML を優先する場合は `s1 project new another --from mytraining --io ./custom.yaml` を使います。`s1 project export mytraining another --io ./custom.yaml` も同じ処理です。生成後の YAML は記録用です。変更するときは元の YAML を編集し、新しい名前で生成します。SIM は配置時のトピックに合わせて入出力と MCAP 記録を切り替えます。

mycontroller は新しく作る C++ アプリの名前、--from の後の mytraining は学習済みのプロジェクトの名前です。最初の行は内部で export を実行し、export が学習結果を読んで、重みを C++ のヘッダーに変換します。`s1 project export mytraining mycontroller` も同じ処理をするので、実行するのはどちらか片方だけにしてください。新しい app には、主に次のファイルができます。

```text
/workspace/artifacts/s1-projects/mycontroller/
├── project.json      type は app、target は s1_policy、training は mytraining
├── CMakeLists.txt    s1_policy のビルド設定
├── io.yaml、io.hpp    入出力の定義と生成された C++ 定数
├── signals.hpp       選択した信号の購読・配信コード
├── signal_control.hpp 追加信号を扱う関数 on_signals
├── main.cpp          SIM と実機で共通の LWRCL ノード
├── control.hpp       自分で編集する制御関数
├── model.json        入出力・前処理・重みの仕様
├── policy.hpp        観測値の変換と NN の計算
├── robot_policy.hpp  predict() と step()
├── weights.hpp       モデルから生成した重み
└── model.sha256      元の重みの識別値
```

制御関数を変えたい場合は、[05 の control() の例](05-application.md) を参考に mycontroller の control.hpp を編集し、ビルドし直します。mycontroller は、export した時点で独立した app になっています。SIM での実行は手順 7 で行います。実機へ転送する場合に限り、手順 3 の myapp を mycontroller に置き換えて実行します。myapp と mycontroller は別々に配置されます。推論には同じ機体上で入力を配信するプロジェクトが必要です。

## 6　重みを読み込み、受信した値で推論する

### 重みを読み込むのはいつか

このモデルのローダーは、export のときに PC 上で動きます。[s1-export-app](../../../../../sdk/tools/s1-export-app) が train.py の load_model() を呼び、manifest.json の識別値と重みの SHA-256、型、要素数、有限値かどうか、モデル仕様を検査します。そのうえで、先頭の 16 個を W1（8 行 2 列）、後半の 16 個を W2（2 行 8 列）として weights.hpp に書き出します。C++ 側では policy.hpp がこのヘッダーを include するので、重みは build のときに実行ファイルへ組み込まれます。そのため、S1 で Python を起動したり、実行のたびに .npy を開いたりする必要はありません。

### LWRCL で受けて NN に渡す箇所を追う

共通の [LWRCL 版 main.cpp](../../../../../sdk/policy/s1_lwrcl/main.cpp) を開きます。以下は、既存のコードを読むための説明です。02 の export 先に貼り付ける必要はありません。

1. create_subscription で /rl/goal（geometry_msgs/msg/Point）と /odom（nav_msgs/msg/Odometry）を購読します。コールバックは、目標の x、y と現在位置を保存し、姿勢の四元数から yaw を求めます。
2. 50 ms ごとのタイマーで、目標があるか、姿勢が妥当か、受信してから 200 ms 未満かを調べます。条件を満たしていれば次の処理を実行し、満たしていなければゼロの Twist を送ります。

```cpp
auto v = robot::step(robot::Policy{}, robot::observe(x,y,yaw,gx,gy), control);
cmd.linear.x = v.x;
cmd.linear.y = v.y;
```

3. step() は、自分で書く control() を呼びます。control.hpp の中の `auto action = model.predict(state);` が、NN を呼び出している行です。predict() は入力を policy.hpp の推論処理に渡し、その戻り値は action.x と action.y で参照できます。最後に step() が、最終的な値が有限かどうかを調べ、速度の上限を適用します。
4. out->publish(cmd) が、結果を /rl/cmd_vel に出力します。なお、アプリを起動しただけでは目標点は届きません。また、このアプリには、出力を車輪へ直接送る処理も入っていません。

### 通信や実機を使わず、同じ入力で C++ を試す

VS Code の統合ターミナルで、生成したヘッダーを使う短いテストを実行します。このテストが作るのは、PC 用の一時ファイルだけです。

```bash
app=/workspace/artifacts/s1-projects/mycontroller
testdir=$(mktemp -d)
g++ -std=c++17 -I"$app" -x c++ -o "$testdir/check" - <<'CPP'
#include "control.hpp"
#include <iostream>
int main() {
    for (float goal : {0.10f, 0.0f}) {
        auto obs = robot::observe(0, 0, 0, goal, 0);
        auto v = robot::step(robot::Policy{}, obs, control);
        std::cout << obs[0] << " " << obs[1] << " -> "
                  << v.x << " " << v.y << " m/s\n";
    }
}
CPP
"$testdir/check"
```

出力の 1 行目は、入力 0.5 と 0 に対して学習済みのモデルが返した速度です。2 行目は目標に到着した状態なので、速度は両方とも 0 になります。次に、[05 の例](05-application.md) を使って mycontroller/control.hpp を編集し、上のテストをコンパイルし直してみてください。機体用にも変更を反映するには、`s1 project build mycontroller` をもう一度実行します。

### 自分の課題で入出力が変わる場合

- 速度の使い方だけを変えるなら、control.hpp を編集します。生成された weights.hpp を手で書き換える必要はありません。
- センサーをニューラルネットの入力にも追加するなら、まず学習環境と実機の両方で同じ値を用意できるかを調べます。そのうえで、受信するトピック、値の順序、単位、欠測したときの動作を決め、main.cpp の購読と、Python と C++ の observe() をそろえます。
- たとえば入力を 3 要素にすると、W1 は 8 行 3 列になり、重みは合わせて 40 個になります。この場合は、model_io.py の定義に新しい形式名を付け、学習側の重みの数、行列への変換、ヘッダーの生成と、C++ の入力の型、推論ループ、NEON 版も対応させます。出力を変える場合は、シミュレーターに渡す処理と C++ の出力メッセージもそろえます。
- 現在の export は、この 2 入力、2 出力のモデル専用です。別の形式を使うには、それに対応する検証と変換の処理、C++ の推論器を実装し、再学習したあとで、同じ観測を与えて Python と C++ の結果を比べます。model.json は仕様を記録したファイルなので、編集してもネットワークは変わりません。

## 7　推論アプリを SIM にデプロイして走らせる

手順 5 で作った mycontroller を使います。ここでのデプロイ先は、PC の中です。S1 用の ARM バイナリと PC 用の実行ファイルは、別々に作られます。

```bash
s1 project deploy mycontroller --sim
s1 project run mycontroller --sim --live
```

1. deploy は、手順 5 の CMake ビルドをもう一度調べ、変更があればコンパイルし直します。そのあと host/s1_policy を deployed/s1_policy にコピーし、実行ファイルと重みの SHA-256 を deployment.json に記録します。この時点では、まだ何も動きません。
2. run は、配置済みのファイルの識別値を確かめてから、PC 内の ROS 2 通信、記録、MuJoCo、C++ アプリを起動します。ソースを編集しただけでは配置済みの内容は変わらないので、変更したあとは deploy からやり直してください。
3. ブラウザの KDE で、Lichtblick に映る仮想機体と映像を見ます。仮想機体は、原点から前方 20 cm、左 10 cm の位置にある目標へ進みます。試験の途中では /sim/odom をわざと一時的に止め、指令がゼロに戻ることも検査しています。画面に表示せず記録だけを取る場合は、--live だけを外します。
4. ターミナルの最後に **SIM OK** と report.json の場所が表示されたら、VS Code のエクスプローラーで次のファイルを開きます。

```text
artifacts/s1-sim/mycontroller/
├── host/s1_policy            PC 用ビルド
├── deployed/
│   ├── s1_policy             実際に起動するファイル
│   └── deployment.json       配置したバイナリと重みの識別値
└── sil-日時/
    ├── report.json           目標、最終位置、判定
    ├── topics.json           各トピックの記録件数
    └── recording/            MCAP と metadata.yaml
```

report.json の success、reached、stale_odom_zero がすべて true で、distance_m が 0.05 以下になっていれば成功です。試験は数秒で終わるので、画面を見逃した場合は [08 の記録確認](08-review.md) に進んでください。もう一度試験するときは、次のように目標を変えられます。

```bash
s1 project run mycontroller --sim --x 0.18 --y -0.08
```

x は前、y は左が正で、単位は m です。目標は、原点からの距離が 5 cm より大きく 30 cm 以下になるように指定します。目標を変えるだけなら、学習や配置をやり直す必要はありません。

## 次回の再開とコマンドの仕組み

```bash
s1 project list
s1 project info myapp
```

次回は、上の 2 行で作成済みのプロジェクトを確かめてから再開します。ホストの `dev-env/artifacts/` とコンテナ内の `/workspace/artifacts/` は、同じ保存先を指しています。この場所は標準では Git の管理対象外なので、別の PC に移す場合は、自作のソース、設定、学習結果も別に保存してください。

`s1` コマンドは、次の順に処理されます。

1. ターミナルから `s1` を起動します。
2. `s1 project build myapp` の場合、[プロジェクトを読み込むプログラム](../../../../../sdk/tools/s1-project) が myapp の project.json を開き、type と runtime を確認して、新しいアプリには `s1-zenoh` のビルドを使います。
3. `s1 train mytraining` は training.json を読み、設定を引数に変換して内部の学習処理を呼びます。`s1 project run myapp` は、USB 接続中の機体が選択した機体と一致することを確認し、指定したアプリを起動します。

[技術資料でコマンドを調べる](../../Technical/RoboMaster-S1/03-s1-development.md)

次は [03　MuJoCo での学習](03-mujoco.md) または [04　Isaac Sim での学習](04-isaac.md) に進みます。次の章からは、SIL までを順に試す別の実験です。ここで使った mytraining とは違う実験名で始めてください。

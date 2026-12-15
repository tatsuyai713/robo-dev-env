# 02　RoboMaster S1｜自作プロジェクトを登録して s1 で動かす

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

**この章で作るもの**　**機械学習を使わない場合は手順 1〜2 で SIM まで完了です。** 自分で書いた C++ で受信データを処理し、機体からメッセージを送ります。学習と推論を試す場合は手順 1 から 4 に進みます。手順 4〜7 のビルドとテストに実機は不要です。

## まずホストの VS Code で開発環境を開く

1. 01 で GUI を起動したまま、**PC 本体の VS Code** を開きます。拡張機能で Microsoft の **Dev Containers** をインストールします。
2. **ファイル → フォルダーを開く** で、このリポジトリの中の **dev-env** を選びます。この直下にある `.devcontainer/devcontainer.json` が接続設定です。
3. F1 を押し、**Dev Containers: Reopen in Container**（コンテナーで再度開く）を選びます。設定の `service` が Compose の `desktop` を、`workspaceFolder` が `/workspace` を指定しています。
4. 左下に Dev Container の接続表示が出たら、**ターミナル → 新しいターミナル** を選びます。以後のコマンドはこの統合ターミナルで実行し、映像はブラウザの KDE で見ます。

```bash
pwd
command -v s1
```

標準では順に `/workspace`、`/usr/local/bin/s1` と表示されます。ホストの保存場所が表示されたら、左下の接続表示を確認し、接続後にターミナルを開き直します。

### 実機なしで一度通して試す

[01](01-drive.md) の手順 1〜3 でデモが終わったら、VS Code の統合ターミナルで次の 6 行を順に実行します。**USB、機体登録、Wi-Fi 設定は不要です。** 最後の行の前にブラウザで KDE を開いておきます。

```bash
s1 project new training mytraining
s1 mytraining train
s1 project new inference mycontroller --from mytraining
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

ここで一度実行したら、手順 4〜7 は解説として読んでください。同じ名前での新規作成や学習は既存ファイルを保護するため失敗します。再実行だけなら最後の 1 行です。**deploy と run で --sim を省略すると実機向けになります。**

## 1　作りたいプロジェクトを選ぶ

| テンプレート | 目的 | 自分で編集するファイル | 次の操作 |
|---|---|---|---|
| app | 実機で動く C++ を書く | main.cpp、CMakeLists.txt | 手順 2 でビルド |
| training | 仮想機体でモデルを学習する | training.json、train.py、model_io.py | 手順 4 で train |
| inference | 学習済みモデルを使う C++ アプリを作る | control.hpp、main.cpp | 手順 5〜6 でビルドとテスト |

実行先は 2 種類です。PC の training には train と export、機体の app と inference には build・deploy・run が使えます。各プロジェクト名の後に `--help` を付けると、その種類で使える操作を表示します。

`s1 project new` は指定した名前でフォルダを作り、同時に PC 側へ登録します。名前は英小文字で始め、英小文字・数字・ハイフン・下線で 49 文字以内にします。01 の `shuttle` は組み込みの往復サンプルです。組み込みの名前や既存のプロジェクト名は使えません。

## 2　C++ アプリを作ってビルドする

### フォルダを作る

VS Code の統合ターミナルに次の行を貼り付けて Enter を押します。貼り付けは Ctrl+Shift+V です。

```bash
s1 project new app myapp
```

`app` が種類、`myapp` が自分で決めた名前です。すでに作成済みなら、次の 2 行から再開してください。

```bash
s1 project list
s1 project info myapp
```

一覧に `myapp app` が出ます。info ではフォルダの場所と project.json の内容を確認できます。

```text
/workspace/artifacts/s1-projects/myapp/
├── project.json     種類 app と実行ターゲット my_app
├── CMakeLists.txt   コンパイルするソースとライブラリ
└── main.cpp         実機で実行する C++ コード
```

### 送るメッセージを変える

1. VS Code 左側の **エクスプローラー → artifacts → s1-projects → myapp → main.cpp** を開きます。Ctrl+P に `artifacts/s1-projects/myapp/main.cpp` と入力しても開けます。
2. Ctrl+F で `constexpr char greeting` を探し、その行を次の行に置き換えます。Ctrl+S で保存します。

```cpp
constexpr char greeting[] = "Hello from myapp!";
```

`main()` が実行の入口です。ひな形は機体のセンサー情報を `/sdk/raw` から 3 件受信し、`/user/hello` にメッセージを 3 回送って終了します。ひな形のままなら車輪は回りません。

### 実機用の実行ファイルを作る

```bash
s1 myapp build
```

`myapp` はプロジェクト名、`my_app` は CMakeLists.txt の `add_executable(my_app main.cpp)` が定義する実行ターゲットです。ソースを増やしたら、この括弧内の main.cpp の後にファイル名を追加します。ターゲット名を変えた場合は project.json の target も合わせます。

ビルドは Android NDK のコンテナで実行されます。最後に `/workspace/artifacts/bin/s1/users/識別値/my_app` が表示されたら成功です。ここまでは機体への書き込みはありません。

### 実機を使わず通常の C++ アプリを試す

```bash
s1 myapp build --sim
s1 myapp deploy --sim
s1 myapp run --sim
```

この 3 行は新しい app テンプレートを PC 用にコンパイルし、PC 内の deployed/my_app に配置して仮想機体に接続します。/sdk/raw の受信と /user/hello の送信が端末に表示されます。artifacts/s1-sim/myapp/app-日時/topics.json で /user/hello の件数を確認します。通常アプリの試験はプロセスの正常終了とシミュレーターの通信を確認します。目標到達の判定は推論用だけです。**実機がなければ手順 3 は飛ばします。**

## 3　Wi-Fi で転送して機体で実行する

[01 の手順 4](01-drive.md) で機体を登録し、USB を外します。往復サンプルや映像配信が終了していることを確認し、同じターミナルで次を実行します。

```bash
s1 list
s1 id
s1 wifi-status
```

複数台を登録している場合は、list の出力から対象を選び、`export S1_ID=機体ID` の機体IDを実際の値に置き換えて実行します。id で対象を、wifi-status で `TLS paired` を確認します。

**転送すると機体のアプリ保存枠が置き換わります。** 機体に保存できるアプリは 1 個です。PC にあるプロジェクトは残ります。

```bash
s1 myapp deploy
```

deploy は保存済みのコードを再ビルドして転送し、成功すると myapp フォルダに `deployed-機体ID.sha256` を保存します。転送が終わったら次を実行します。

```bash
s1 myapp run --seconds 60
```

`--seconds` は実行時間の上限で、省略時は 60 秒です。端末で `/sdk/raw received=3`、`/user/hello published=3 Hello from myapp!`、`USER EXIT 0` を確認します。ソースを編集したら Ctrl+S で保存し、deploy、run の順にやり直します。run だけだと前回転送した内容が動きます。

## 4　学習プロジェクトを作る

### 先に、学習から実行までの流れを読む

この例の目的は、現在位置から目標点に近づくための前後・左右の速度を求めることです。最初に **何を測れるか、NN にどの順序で渡すか、出力をどう解釈するか** を決めます。重みだけでは座標系や単位を復元できません。

```text
PC で学習
  シミュレーターの現在姿勢と目標点
    ↓ train.py の observe() で機体基準の 2 値に変換
  NN → 速度 2 値 → シミュレーターを進めて成績を評価
    ↓ optimize() が重みを更新
  policy.npy（重み）＋ model.json（入出力仕様）
    ↓ s1 project new inference mycontroller --from mytraining
  weights.hpp ＋ 推論・通信の C++ ソース
    ↓ s1 mycontroller build --sim
  PC 用実行ファイル → deploy --sim → run --sim

実行時のデータの流れ
  /odom ＋ /rl/goal
    ↓ PC の SIL は LWRCL、S1 上は Zenoh-Pico で受信
  observe() → step() → control() → model.predict()
    ↓ 速度を検査して Twist に変換
  /rl/cmd_vel → 試験側で速度指令を利用
```

### 入出力を決める場所

| 段階 | この例で使う値 | 実装箇所 |
|---|---|---|
| 受信 | 現在の x、y（m）、yaw（rad）と、同じ odom 座標系の目標 x、y（m） | 各版の main.cpp |
| NN 入力 | float32 の 2 要素。機体の前方、左方の順。無次元 | Python と C++ の observe() |
| NN 本体 | 入力 2 → 隠れ層 8 → 出力 2。各層に tanh、バイアスなし | train.py の matrices()・infer() と policy.hpp の infer() |
| NN 出力 | float32 の 2 要素。前方 vx、左方 vy の順。各軸 ±0.08 m/s 以内 | control.hpp で model.predict() の戻り値を利用 |

例として、現在位置が原点、yaw が 0、目標が前方 0.10 m なら、目標との差を機体基準に回転し、距離と 0.20 m の大きい方で割ります。入力は **[0.5, 0]** です。これは速度ではありません。距離が 0.05 m 以下なら入力は [0, 0] となり、step() は停止指令を返します。

[学習コード](../../../../../sdk/sim/learning/s1/train.py) と [入出力仕様の定義](../../../../../sdk/sim/learning/s1/model_io.py) は SDK にあります。作成時に両方のソースが training フォルダーにコピーされます。VS Code ではコピー先を編集します。自分の課題で入力や出力を変える場合の変更箇所は手順 6 で説明します。


実機は不要です。先ほどと同じ VS Code の統合ターミナルで操作します。

```bash
s1 project new training mytraining
s1 project info mytraining
```

```text
/workspace/artifacts/s1-projects/mytraining/
├── project.json     種類 training、入口 train.py
├── train.py         学習ループ。rollout() の score が報酬
├── model_io.py      重みの配置、入出力の順序と単位
└── training.json    学習に使う設定
```

**エクスプローラー → artifacts → s1-projects → mytraining → training.json** を開きます。初回は次の初期値で進めます。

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

報酬を変える場合は mytraining/train.py の rollout() を開きます。prev-distance は目標に近づいた距離で、接触時は減点、到着時は加点します。最初はそのまま保存し、次を実行します。選んだシミュレーターのコンテナで、このプロジェクトの train.py が実行されます。

```bash
s1 mytraining train
```

コマンドに付けたオプションがその回だけ training.json より優先されます。学習をやり直す場合は新しい名前で training を作成します。Isaac を使う場合は先に [04 の GPU と利用条件](04-isaac.md) を確認します。

学習が終わって入力待ちに戻ったら、結果を確認します。設定を置いた s1-projects と結果を置く s1-training は別フォルダです。

```bash
ls /workspace/artifacts/s1-training/mytraining
s1 project info mytraining
```

`metrics.jsonl` に進捗、`manifest.json` に学習条件と識別情報、`policy.npy` にモデルの重みが残ります。

## 5　学習結果から新しい C++ アプリを作る

```bash
s1 project new inference mycontroller --from mytraining
s1 project info mycontroller
s1 mycontroller build --sim
```

mycontroller は新しい C++ アプリ名、--from の後の mytraining は学習済みのプロジェクト名です。内部で export を実行します。従来の `s1 mytraining export mycontroller` と同じ処理なので、実行は片方だけです。export が学習結果を読み、重みを C++ のヘッダーに変換します。新しい app の主なファイルを示します。

```text
/workspace/artifacts/s1-projects/mycontroller/
├── project.json      type は app、target は s1_policy、training は mytraining
├── CMakeLists.txt    s1_policy のビルド設定
├── main.cpp          通信と推論の起動
├── control.hpp       自分で編集する制御関数
├── model.json        入出力・前処理・重みの仕様
├── policy.hpp        観測値の変換と NN の計算
├── robot_policy.hpp  predict() と step()
├── weights.hpp       モデルから生成した重み
└── model.sha256      元の重みの識別値
```

制御関数を変える場合は [05 の control() の例](05-application.md) を参考に、mycontroller の control.hpp を編集して再ビルドします。export した時点で独立した app になります。SIM での実行は手順 7 です。実機へ転送するときだけ手順 3 の myapp を mycontroller に置き換えます。機体側の myapp は置き換わり、出力も推論用に変わります。

## 6　重みを読み込み、受信した値で推論する

### 重みを読み込むのはいつか

このモデルのローダーは PC 上で export 時に動きます。[s1-export-app](../../../../../sdk/tools/s1-export-app) が train.py の load_model() を呼び、manifest.json の識別値と重みの SHA-256、型、要素数、有限値、モデル仕様を検査します。先頭 16 個を W1（8 行 2 列）、後半 16 個を W2（2 行 8 列）として weights.hpp に出力します。C++ の policy.hpp がこれを include し、build 時に重みが実行ファイルに組み込まれます。S1 で Python を起動したり、実行のたびに .npy を開いたりする必要はありません。

### LWRCL で受けて NN に渡す箇所を追う

PC の [LWRCL 版 main.cpp](../../../../../sdk/policy/s1_lwrcl/main.cpp) を開きます。以下は既存コードの読み方です。02 の export 先に貼り付ける必要はありません。

1. create_subscription で /rl/goal（geometry_msgs/msg/Point）と /odom（nav_msgs/msg/Odometry）を購読します。コールバックは目標の x、y と現在位置を保存し、姿勢の四元数から yaw を求めます。
2. 50 ms ごとのタイマーで目標の有無、姿勢の妥当性、受信から 200 ms 未満かを調べます。条件を満たすと次の処理を実行します。満たさないときはゼロの Twist を送ります。

```cpp
auto v = robot::step(robot::Policy{}, robot::observe(x,y,yaw,gx,gy), control);
cmd.linear.x = v.x;
cmd.linear.y = v.y;
```

3. step() が自分で書く control() を呼びます。control.hpp の中で `auto action = model.predict(state);` が NN の呼び出しです。predict() は policy.hpp の推論処理に渡し、戻り値を action.x と action.y で参照できます。step() は最終値の有限性と速度上限を確認します。
4. out->publish(cmd) が /rl/cmd_vel に出力します。機体用の main.cpp では receive と subscribe が受信を担当します。**アプリを起動するだけでは目標点は届きません。** この出力を車輪に直接送る処理も含みません。

### 通信や実機を使わず、同じ入力で C++ を試す

VS Code の統合ターミナルで、生成したヘッダーを使う短いテストを実行します。PC 用の一時ファイルだけを作ります。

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

1 行目は入力 0.5 と 0 に対する学習済みの速度です。2 行目は目標に到着した状態で、速度は両方 0 です。次に [05 の例](05-application.md) を使って mycontroller/control.hpp を編集し、上のテストを再コンパイルします。機体用にも変更を反映するには `s1 mycontroller build` を再実行します。

### 自分の課題で入出力が変わる場合

- 速度の使い方だけを変えるなら control.hpp を編集します。生成された weights.hpp を手で書き換える必要はありません。
- センサーを追加するなら、まず学習環境と実機で同じ値を用意できるか確認します。受信するトピック、値の順序、単位、欠測時の動作を決め、両方の main.cpp の購読と Python・C++ の observe() を揃えます。
- たとえば入力を 3 要素にすると W1 は 8 行 3 列、重みは計 40 個です。model_io.py の定義に新しい形式名を付け、学習側の重み数・行列化・ヘッダー生成、C++ の入力型と推論ループ、NEON 版も対応させます。出力を変える場合はシミュレーターに渡す処理と C++ の出力メッセージも揃えます。
- 現在の export はこの 2 入力・2 出力モデル専用です。別形式には対応する検証・変換処理と C++ 推論器を実装し、再学習後に同じ観測で Python と C++ の結果を比較します。model.json は仕様の記録で、編集してもネットワークは変わりません。

## 7　推論アプリを SIM にデプロイして走らせる

手順 5 で作った mycontroller を使います。デプロイ先は PC の中です。S1 用の ARM バイナリと PC 用の実行ファイルは別に作られます。

```bash
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

1. deploy は手順 5 の CMake ビルドを再確認し、変更があれば再コンパイルします。host/s1_policy を deployed/s1_policy にコピーし、実行ファイルと重みの SHA-256 を deployment.json に記録します。ここではまだ動きません。
2. run は配置済みファイルの識別値を確認し、PC 内の ROS 2 通信、記録、MuJoCo と C++ アプリを起動します。ソースを編集しただけでは配置済みの内容は変わりません。変更後は deploy からやり直します。
3. ブラウザの KDE で Lichtblick の仮想機体と映像を確認します。仮想機体が原点から前方 20 cm、左 10 cm の目標へ進みます。試験中、意図的に /odom を一時中断し、指令がゼロに戻ることも検査します。表示なしで記録する場合は --live だけを外します。
4. 端末の最後に **SIM OK** と report.json の場所が表示されたら、VS Code のエクスプローラーで次のファイルを開きます。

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

report.json の success、reached、stale_odom_zero がすべて true、distance_m が 0.05 以下か確認します。数秒で終わるため、見逃した場合は [08 の記録確認](08-review.md) に進みます。再試験では目標を変えられます。

```bash
s1 mycontroller run --sim --x 0.18 --y -0.08
```

x は前、y は左が正で、単位は m です。原点からの距離は 5 cm より大きく 30 cm 以下にします。目標を変えても学習や再配置は不要です。

## 次回の再開とコマンドの仕組み

```bash
s1 project list
s1 project info myapp
```

ホストの `dev-env/artifacts/` とコンテナ内の `/workspace/artifacts/` は同じ保存先です。標準では Git の管理対象外なので、別の PC に移す場合は自作ソース、設定、学習結果も保存します。

1. ターミナルが PATH 上の `/usr/local/bin/s1` を起動し、引数が `/sdk/s1` に渡ります。
2. `s1 myapp build` の場合、[プロジェクトを読み込むプログラム](../../../../../sdk/tools/s1-project) が myapp の project.json を開き、type が app であることと target を確認して app-build を呼びます。
3. training の train は training.json を読み、設定を引数に変換して policy train を呼びます。app の run は転送時の識別値を照合してから機体の実行ファイルを起動します。別の app を転送した後は目的の app をもう一度 deploy します。

[技術資料でコマンドを調べる](../../Technical/RoboMaster-S1/03-s1-development.md)

次は [03　MuJoCo で学習する](03-mujoco.md) または [04　Isaac Sim で学習する](04-isaac.md) に進みます。以降は SIL まで順に試す別の実験です。ここで使った mytraining とは違う実験名で開始します。

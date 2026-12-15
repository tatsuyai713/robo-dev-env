# 05　C++ 制御コードの編集とビルド（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

入出力の決め方、重みの変換、LWRCL での受信から推論までの流れは、[02 の学習と推論の手順](02-project.md) で説明しています。

## どのプロジェクトを作るか

| 目的 | 入り口 | 自分で書くファイル |
|---|---|---|
| 名前で呼び出せる機体用アプリを作る | [02 の s1 project new app](02-project.md) | C++ の `main.cpp` と `CMakeLists.txt` |
| 03・04 の学習結果を C++ から使う | この章の 1〜3。06 の SIL に続く | 実験直下の `control.hpp` |
| 登録せずフォルダを直接指定して機体用アプリを作る | この章の 4。ここだけでも実行可能 | `main.cpp` と `CMakeLists.txt` |

### 02 の training から推論アプリを作って仮想機体で試す

ここは、コンテナに接続した VS Code のターミナルで操作します。次の例は、02 で作って学習まで終えたプロジェクトの名前が `mytraining` の場合です。02 ですでに mycontroller を作ってある場合は、1 行目を飛ばしてください。新しく作る場合は、mytraining を自分の学習プロジェクト名に置き換え、mycontroller にはまだ使っていないアプリ名を指定します。

```bash
s1 project new inference mycontroller --from mytraining
s1 project info mycontroller
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

`--sim` は、ビルド、配布、実行の 3 行すべてに付けます。deploy は PC 用にビルドし直して `/workspace/artifacts/s1-sim/mycontroller/deployed/` に保存し、run はそのファイルを仮想機体で実行して、結果を Lichtblick に表示します。どの行も、機体へは何も転送しません。結果は [08](08-review.md) で見られます。実機用の C++ ターゲットは `s1_policy` です。実機へ転送するときは、[02](02-project.md) の実機の手順に従ってください。以下の手順 1〜3 は、03 か 04 から進んできた場合の手順です。

## 1　学習で作られたファイルを確認する

手順 1〜3 のコマンドは、PC 本体の端末で実行します。場所は `sdk` と `dev-env` が並ぶリポジトリ直下です。

03 と 04 のうち、使うほうの実験名を `run` に指定します。以降の例は 03 の名前で書いてあるので、04 を使う場合は `s1-isaac-01` に変えてください。

```bash
run=s1-mujoco-01
dir=dev-env/artifacts/s1-training/$run
cat "$dir/control.hpp"
```

`run` は学習のときに指定した実験名、`dir` はその保存先です。`cat` は内容を表示するだけです。03 と 04 の `./sdk/learn train` は、学習が終わると `sdk/policy/control.hpp` をこのフォルダへコピーします。コピーするのは初回だけです。

```text
dev-env/artifacts/s1-training/s1-mujoco-01/
├── control.hpp      自分で編集する制御関数
├── manifest.json    学習条件とモデルの識別情報
├── model.json       入出力と重みの仕様
├── metrics.jsonl    学習経過
├── policy.npy       学習済みの重み
└── weights.hpp      C++ 向けに出力した重み
```

## 2　自分で書く関数 control()

`$dir/control.hpp` をホストの VS Code で開きます。Dev Container に接続中なら **artifacts → s1-training → 実験名 → control.hpp** を選びます。次の例は、学習済みの出力を使いながら、横方向の指令だけを 2 cm/s 以内に制限するものです。ただし最初の試験では、生成された関数のままビルドして、基準になる記録を残しておくことをおすすめします。

```cpp
#pragma once
#include "robot_policy.hpp"

inline robot::Velocity control(const robot::Policy& model,
                               robot::Observation state) {
    auto action = model.predict(state);
    action.y = std::clamp(action.y, -0.02f, 0.02f);
    return action;
}
```

`state` は 2 要素で、機体から見た目標の方向と近さを表します。`action.x` は前方、`action.y` は左方向の速度で、単位は m/s です。機種ごとに違うトピックや関節番号は、SDK の側で扱います。

`main()` と通信の部分は、SDK が用意しています。自分で書くのは、観測値を受け取って速度を返す `control()` です。`model.predict(state)` が学習した重みで推論し、上の例では、その戻り値のうち y 成分を制限してから返しています。返した値は `robot::step` が受け取り、有限な値かどうかを調べたうえで、速度の上限を適用します。

## 3　PC 用にコンパイルする

S1 の開発では、ここから先、PC 側にも ROS 2 Jazzy が必要になります。初回はビルドの前に、[ホストの導入手順](../../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) にある依存パッケージの導入と ROS 2 のビルドを済ませておいてください。

```bash
./sdk/learn build s1 "$run"
```

`build` はビルド処理、`s1` は対象機種、`"$run"` は読み込む実験フォルダの名前です。このコマンドは、機体への転送も、機体での実行もしません。内部では、次の順に処理が進みます。

1. `sdk/learn` が入力ファイルを検査し、以前の SIL に合格した記録 `verified.json` を無効にします。続いて `sdk/s1 policy build` が、`sdk/tools/s1-policy` を経由して `sdk/sim/learning/s1/workflow.py` を起動します。
2. `stage()` が、同じディレクトリの `onboard/` から CMake 設定や C++ ソースをコピーし、実験の `control.hpp` と SDK の共通ヘッダーを配置します。あわせて、`policy.npy` から `project/weights.hpp` を生成します。
3. `host()` が、CMake で Zenoh-Pico 版をコンパイルします。`lwrcl_host()` は、`sdk/policy/s1_lwrcl/` にある別のエントリーポイントと同じ制御関数を使い、`sdk/build --target sil` で LWRCL 版を作ります。

ビルドが終わると、実験フォルダに次のファイルが加わります。ここでは主なものだけを挙げます。

```text
project/
├── CMakeLists.txt     s1_policy ターゲットの定義
├── main.cpp           Zenoh-Pico 版の起動と通信
├── control.hpp        手順 2 のコピー
├── robot_policy.hpp   制御関数と推論処理の接続
├── policy.hpp         推論処理
├── weights.hpp        ビルドに使う重み
└── model.sha256       モデルの識別値
host/s1_policy         PC 用 Zenoh-Pico 実行ファイル
lwrcl/s1_goal_policy   PC 用 LWRCL 実行ファイル
```

次の 2 ファイルに実行権限が付いていれば、ビルドは完了しています。

```bash
ls -l "$dir/host/s1_policy" "$dir/lwrcl/s1_goal_policy"
```

06 の `sil` は、この両方をビルドし直して試験し、成功すると入力ファイルのハッシュを記録します。その後の `cross` は、この記録と照合してから、`project/` を機体の CPU 用にコンパイルします。

`project/` は再生成されるので、変更は実験フォルダ直下の `control.hpp` に保存してください。内部の処理を追いたいときは、[API と rclcpp の接続箇所](../../Technical/Environment/17-policy-api.md) を見てください。

## 4　別ルート　C++ アプリのフォルダを直接指定する

02 で app を作った方は、そちらの `s1 NAME build`、`s1 NAME deploy`、`s1 NAME run` を使えます。この節では、既存の CMake プロジェクトにも使える指定方法を、新しいフォルダで試します。

この節のコマンドは、ホストの VS Code から desktop に接続し、統合ターミナルを開いて実行します。実験名や学習結果は使いません。手順 3 から SIL へ進む場合は、この節を飛ばしてください。

```bash
s1 app-new /workspace/my_s1_app
```

`app-new` の引数には、新しく作るフォルダを指定します。実行すると、`/sdk/robot/s1/wifi/cli` がディレクトリを作り、`/sdk/robot/s1/template/` の内容をコピーします。すでにあるフォルダには上書きしません。

```text
/workspace/my_s1_app/
├── CMakeLists.txt    コンパイル対象と使用ライブラリの指定
└── main.cpp          機体で実行する自分のプログラム
```

[02 の接続手順](02-project.md) でホストの VS Code から Dev Container を開き、エクスプローラーで **my_s1_app → main.cpp** を選びます。ビルドの設定を見るときは、同じフォルダの **CMakeLists.txt** を開きます。

プログラムは `main.cpp` の `main()` から実行されます。付属の例は、`/sdk/raw` を 3 件受信し、`/user/hello` に文字列を 3 回送ります。送る文字列は `greeting` に入っています。ソースを追加する場合は、`CMakeLists.txt` の `add_executable(my_app main.cpp)` にファイル名を書き足します。括弧の先頭にある `my_app` が、ビルド対象の名前です。

```bash
s1 app-build /workspace/my_s1_app my_app
```

第 1 引数は CMakeLists.txt のあるフォルダ、第 2 引数は `add_executable` のターゲット名です。なお、`project(my_s1_app)` は CMake プロジェクトの名前で、ターゲット名とは別のものです。ビルド設定を追加する場合は、ターゲット名の後に `--` を置き、その後に `-D名前=値` を渡します。

`app-build` は、`/sdk/robot/s1/userbuild` から `/sdk/tools/build-project` を呼んで Zenoh-Pico を準備し、Android NDK r23c のコンテナの中で CMake を使って ARMv7 用にコンパイルします。最後に表示される `/workspace/artifacts/bin/s1/users/識別値/my_app` が、機体用の実行ファイルです。パスの中の識別値は、SDK が生成します。

機体への転送は、これとは別の操作です。`app-deploy` は指定したプロジェクトをビルドして機体のアプリ枠を置き換え、`app-run` は転送済みのアプリを起動します。`launch` は、ビルド、転送、起動を続けて行います。実行する前に、[配布手順とアプリ枠の説明](../../Technical/RoboMaster-S1/04-robomaster-s1.md) を読んでください。

---

[次へ　06　SIL での動作確認](06-sil.md)

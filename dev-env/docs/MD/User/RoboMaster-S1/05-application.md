# 05　RoboMaster S1｜自分の C++ を書いてビルドする

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

[02 の学習と推論の手順](02-project.md) で、入出力の決め方、重みの変換、LWRCL の受信から推論までを確認できます。

## どのプロジェクトを作るか

| 目的 | 入り口 | 自分で書くファイル |
|---|---|---|
| 名前で呼び出せる機体用アプリを作る | [02 の s1 project new app](02-project.md) | C++ の `main.cpp` と `CMakeLists.txt` |
| 03・04 の学習結果を C++ から使う | この章の 1〜3。06 の SIL に続く | 実験直下の `control.hpp` |
| 登録せずフォルダを直接指定して機体用アプリを作る | この章の 4。ここだけでも実行可能 | `main.cpp` と `CMakeLists.txt` |

### 02 の training から推論アプリを作って仮想機体で試す

VS Code のコンテナ接続済み端末で操作します。次は、02 で作成して学習を終えたプロジェクトが `mytraining` の場合です。02 ですでに mycontroller を作った場合は 1 行目を飛ばします。新規作成時は mytraining を学習プロジェクト名に置き換え、mycontroller には未使用のアプリ名を指定します。

```bash
s1 project new inference mycontroller --from mytraining
s1 project info mycontroller
s1 mycontroller build --sim
s1 mycontroller deploy --sim
s1 mycontroller run --sim --live
```

`--sim` はビルド・配布・実行の 3 行すべてに付けます。deploy は PC 用に再ビルドして `/workspace/artifacts/s1-sim/mycontroller/deployed/` に保存します。run はそのファイルを仮想機体で実行し、Lichtblick に結果を表示します。機体への転送はありません。結果は [08](08-review.md) で確認します。実機用の C++ ターゲットは `s1_policy` です。実機へ転送するときは [02](02-project.md) の実機手順に従います。以下の手順 1〜3 は、03・04 から進む場合の手順です。

## 1　学習で作られたファイルを確認する

**実行場所**　手順 1〜3 は PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。

03 と 04 のうち、使用する実験の `run` を指定します。以降の例では 03 の名前を使います。04 を使う場合は `s1-isaac-01` に変えます。

```bash
run=s1-mujoco-01
dir=dev-env/artifacts/s1-training/$run
cat "$dir/control.hpp"
```

`run` は学習時に指定した実験名、`dir` はその保存先です。`cat` は内容の表示だけを行います。03・04 の `./sdk/learn train` が学習後に `sdk/policy/control.hpp` をこのフォルダへ初回だけコピーします。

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

`$dir/control.hpp` をホストの VS Code で開きます。Dev Container に接続中なら **artifacts → s1-training → 実験名 → control.hpp** を選びます。次の例では、学習済みの出力を使い、横方向の指令だけ 2 cm/s 以内に制限します。最初の試験では生成された関数のままビルドし、基準記録を残すことを推奨します。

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

`state` は機体から見た目標方向と近さを表す 2 要素です。`action.x` は前方、`action.y` は左方向の速度で、単位は m/s です。機種ごとのトピックや関節番号は SDK が扱います。

`main()` と通信は SDK が用意します。自分で書く部分は、観測値を受け取って速度を返す `control()` です。`model.predict(state)` が学習した重みで推論し、上の例ではその戻り値の y 成分を制限して返します。`robot::step` が出力の有限性を確認し、速度上限を適用します。

## 3　PC 用にコンパイルする

S1 の開発はここから PC 側にも ROS 2 Jazzy が必要です。**初回はビルド前に** [ホストの導入手順](../../../PDF/Technical/RoboMaster-S1/08-s1-ros2.pdf) の依存パッケージ導入と ROS 2 ビルドを完了してください。

```bash
./sdk/learn build s1 "$run"
```

`build` はビルド処理、`s1` は対象機種、`"$run"` は読み込む実験フォルダの名前です。ここでは機体への転送や実行はありません。

1. `sdk/learn` が入力ファイルを確認し、以前の SIL 合格記録 `verified.json` を無効にします。`sdk/s1 policy build` が `sdk/tools/s1-policy` 経由で `sdk/sim/learning/s1/workflow.py` を起動します。
2. `stage()` が同じディレクトリの `onboard/` から CMake 設定や C++ ソースをコピーし、実験の `control.hpp` と SDK の共通ヘッダーを配置します。`policy.npy` から `project/weights.hpp` を生成します。
3. `host()` が CMake で Zenoh-Pico 版をコンパイルします。`lwrcl_host()` は `sdk/policy/s1_lwrcl/` の別のエントリーポイントと同じ制御関数を使い、`sdk/build --target sil` で LWRCL 版を作ります。

実験フォルダに以下が加わります。主要なファイルだけを示します。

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

次の 2 ファイルに実行権限があればビルド完了です。

```bash
ls -l "$dir/host/s1_policy" "$dir/lwrcl/s1_goal_policy"
```

06 の `sil` は両方を再ビルドして試験し、成功時に入力ファイルのハッシュを記録します。その後の `cross` は記録と照合して、機体の CPU 用に `project/` をコンパイルします。

`project/` は再生成されます。変更は実験フォルダ直下の `control.hpp` に保存します。[API と rclcpp の接続箇所](../../Technical/Environment/17-policy-api.md) で内部処理を追えます。

## 4　別ルート　C++ アプリのフォルダを直接指定する

02 で app を作成した方は、そちらの `s1 NAME build`、`s1 NAME deploy`、`s1 NAME run` を使えます。ここでは既存の CMake プロジェクトでも使える指定方法を、新しいフォルダで試します。

**実行場所**　ホストの VS Code から desktop に接続し、統合ターミナルを開きます。ここでは実験名や学習結果は使いません。手順 3 から SIL へ進む場合はこの節を飛ばしてください。

```bash
s1 app-new /workspace/my_s1_app
```

`app-new` の引数は新しく作るフォルダです。`/sdk/robot/s1/wifi/cli` がディレクトリを作成し、`/sdk/robot/s1/template/` の内容をコピーします。既存のフォルダには上書きしません。

```text
/workspace/my_s1_app/
├── CMakeLists.txt    コンパイル対象と使用ライブラリの指定
└── main.cpp          機体で実行する自分のプログラム
```

[02 の接続手順](02-project.md) でホストの VS Code から Dev Container を開き、エクスプローラーで **my_s1_app → main.cpp** を選びます。ビルドの設定は同じフォルダの **CMakeLists.txt** を開きます。

`main.cpp` の `main()` が実行の入口です。付属例は `/sdk/raw` を 3 件受け、`/user/hello` に文字列を 3 回送ります。送信する文字列は `greeting` にあります。ソースを追加する場合は `CMakeLists.txt` の `add_executable(my_app main.cpp)` にファイル名を追加します。先頭の `my_app` がビルド対象の名前です。

```bash
s1 app-build /workspace/my_s1_app my_app
```

第 1 引数は CMakeLists.txt のあるフォルダ、第 2 引数は `add_executable` のターゲット名です。`project(my_s1_app)` は CMake プロジェクト名です。ビルド設定を追加する場合は、ターゲット名の後に `--` を置き、その後に `-D名前=値` を渡します。

`app-build` は `/sdk/robot/s1/userbuild` から `/sdk/tools/build-project` を呼び、Zenoh-Pico を準備します。Android NDK r23c のコンテナで CMake を使い、ARMv7 用にコンパイルします。最後に表示される `/workspace/artifacts/bin/s1/users/識別値/my_app` が機体用の実行ファイルです。識別値は SDK が生成します。

機体への転送は別操作です。`app-deploy` は指定したプロジェクトをビルドして機体のアプリ枠を置き換え、`app-run` は転送済みのアプリを起動します。`launch` はビルド・転送・起動を続けて行います。実行前に [配布手順とアプリ枠の説明](../../Technical/RoboMaster-S1/04-robomaster-s1.md) を確認してください。

---

[次へ　06　SIL で動きと記録を確かめる](06-sil.md)

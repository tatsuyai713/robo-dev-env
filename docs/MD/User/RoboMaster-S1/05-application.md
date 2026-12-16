# 05　C++ 制御コードの編集とビルド（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## 1　学習結果から推論用アプリを作成する

[03](03-mujoco.md) または [04](04-isaac.md) の学習後、開発コンテナの端末を開きます。以下では 03 の学習名を使います。04 の場合は `s1-mujoco-01` を `s1-isaac-01` に変更してください。両方を比較する場合は、推論用の名前も分けてください。

```bash
s1 project list --training
s1 project new controller01 --from s1-mujoco-01
s1 project info controller01
```

作成先は `/robo-dev-env/workspace/s1/app/controller01/` です。入出力は学習時の `io.yaml` で決まっているので、通信とモデル呼び出しのコード（`node.hpp`、`policy.hpp`、`main.cpp`）は生成済みです。学習したモデル（`model.onnx`）は、作成時に onnx2c で C のコード（`model.c`）に変換され、学習時の PyTorch と同じ出力になるかを SDK が検査します。フォルダの `README.md` に、ファイルの役割と制約がまとまっています。

## 2　自分のコードを書く

まず生成されたままのアプリを [06](06-sil.md) で試し、比較用の記録を保存してください。次に VS Code で **workspace → s1 → app → controller01 → app.hpp** を開きます。自分のコードを書くのは、このファイルの `USER CODE BEGIN control` から `USER CODE END control` までの間です。この区画の中は `s1 project generate` を実行しても残り、区画の外は作り直されます。最初は `policy::step(*this);` の 1 行で、入力を読み、モデルを計算し、出力を送ります。

以下は、推論結果の横方向の速度だけを ±0.02 m/s に制限する例です。`y[0]` は前方、`y[1]` は左方向の速度です（並びは `policy.hpp` のコメントにあります）。

```cpp
// USER CODE BEGIN includes
#include <algorithm>
// USER CODE END includes

inline void App::control() {
    // USER CODE BEGIN control
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);
    y[1] = std::clamp(y[1], -0.02f, 0.02f);
    policy::publish(*this, policy::command(y));
    // USER CODE END control
}
```

モデルが使わない信号を追加するときは、`io.yaml` の行の `# ` を外して `s1 project generate controller01` を実行します。追加した信号は `App` のメンバーとして `app.hpp` から使えます。詳細は [信号の選択](../signals.md) を確認してください。

## 3　変更をビルドで確認する

```bash
s1 project build controller01 --sim
```

SIM と実機は同じソースを使います。コードは rclcpp の API だけで書かれていて、S1 と SIM では rclcpp 互換の LWRCL でビルドします。SIM と実機で使うコマンドの対応は [07 の一覧](07-deploy.md#sim-と実機のコマンド対応) にあります。コンパイルが成功したら [06　SIL での動作確認](06-sil.md) に進みます。

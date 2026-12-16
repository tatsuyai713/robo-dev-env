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

作成先は `/workspace/artifacts/s1-projects/controller01/` です。学習用の `io.yaml` から `io.hpp` と `signals.hpp` が、重みから `weights.hpp` が生成されます。入出力を変更するときは元の YAML を編集し、別名で作成します。詳細は [信号の選択](../signals.md) を確認してください。

## 2　制御関数を編集する

まず生成されたままのアプリを [06](06-sil.md) で試し、比較用の記録を保存してください。次に VS Code で **artifacts → s1-projects → controller01 → control.hpp** を開きます。

以下は、推論結果の横方向の速度だけを ±0.02 m/s に制限する例です。`action.x` は前方、`action.y` は左方向の速度です。

```cpp
#pragma once
#include <algorithm>
#include "robot_policy.hpp"

inline robot::Velocity control(const robot::Policy& model,
                               robot::Observation state) {
    auto action = model.predict(state);
    action.y = std::clamp(action.y, -0.02f, 0.02f);
    return action;
}
```

## 3　変更をビルドで確認する

```bash
s1 project build controller01 --sim
```

SIM と実機は同じ LWRCL ノードの `main.cpp` と制御関数を使います。追加信号の処理は `signal_control.hpp` に書きます。SIM と実機で使うコマンドの対応は [07 の一覧](07-deploy.md#sim-と実機のコマンド対応) にあります。コンパイルが成功したら [06　SIL での動作確認](06-sil.md) に進みます。

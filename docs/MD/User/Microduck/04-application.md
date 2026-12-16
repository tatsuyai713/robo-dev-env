# 04　C++ 制御コードの編集とビルド（Microduck）

コマンドはホスト PC の端末で、リポジトリ直下から実行します。

[機種別の YAML から信号を選び、LWRCL の購読・配信コードを生成する手順](../signals.md)

02 と 03 のうち、使うほうの実験名を `run` に指定します。以降の例は 02 の名前で書いてあるので、03 を使う場合は `microduck-isaac-01` に変えてください。

```bash
run=microduck-mujoco-01
dir=workspace/microduck/training/$run
cat "$dir/control.hpp"
```

## 編集するのは control.hpp

`$dir/control.hpp` をエディタで開きます。次の例は、学習済みの出力を使いながら、横方向の指令だけを 2 cm/s 以内に制限するものです。ただし最初の試験では、生成された関数のままビルドして、基準になる記録を残しておくことをおすすめします。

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

## ビルドする

```bash
duck learn build "$run"
```

CMake が LWRCL の rclcpp ノードを作り、続けて前方目標の推論テストを実行します。`100% tests passed` と表示されれば成功です。

生成される `project/` は `workspace/microduck/results/training/$run/` にあり、ビルドのたびに作り直されます。変更は `workspace/microduck/training/$run/control.hpp` に保存してください。内部の処理を追いたいときは、[API と rclcpp の接続箇所](../../Technical/Environment/17-policy-api.md) を見てください。

---

[次へ　05　SIL での動作確認](05-sil.md)

# 04　Microduck｜自分の C++ を書いてビルドする

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。

02 と 03 のうち、使用する実験の `run` を指定します。以降の例では 02 の名前を使います。03 を使う場合は `microduck-isaac-01` に変えます。

```bash
run=microduck-mujoco-01
dir=dev-env/artifacts/microduck-goal/$run
cat "$dir/control.hpp"
```

## 編集するのは control.hpp

`$dir/control.hpp` をエディタで開きます。次の例では、学習済みの出力を使い、横方向の指令だけ 2 cm/s 以内に制限します。最初の試験では生成された関数のままビルドし、基準記録を残すことを推奨します。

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

## ビルドする

```bash
./sdk/learn build microduck "$run"
```

CMake が LWRCL の rclcpp ノードを作り、前方目標の推論テストを実行します。`100% tests passed` を確認します。

`project/` は再生成されます。変更は実験フォルダ直下の `control.hpp` に保存します。[API と rclcpp の接続箇所](../../Technical/Environment/17-policy-api.md) で内部処理を追えます。

---

[次へ　05　SIL で動きと記録を確かめる](05-sil.md)

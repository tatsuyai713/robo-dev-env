# 02　Microduck｜MuJoCo で学習する

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。

この章では 01 で作成したコンテナを使います。Isaac Sim を使う方は 03 へ進めます。両方を比較する場合は、それぞれ別の実験名で実行します。

## 何を学習するか

前方 16～30 cm、左右のずれが最大 3.5 cm の目標を試します。既存の歩行モデルに渡す前後・左右の速度を調整します。MuJoCo の関節と接地を含むモデルで転倒の有無も評価します。

## 実験名を決めて実行する

```bash
run=microduck-mujoco-01
./sdk/learn train microduck "$run" --engine mujoco --seed 42
dir=dev-env/artifacts/microduck-goal/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

**確認**　evaluation の reached と fallen を見て、転倒がなく目標に到達した条件を確認します。 `weights.hpp` と `control.hpp` ができたら 04 へ進みます。実験名は上書きできません。再試行するときは末尾の数字を変えます。

---

[次へ　04　自分の C++ を書いてビルドする](04-application.md)

# 02　MuJoCo での学習（Microduck）

コマンドはホスト PC の端末で、リポジトリ直下から実行します。

この章では、01 で作成したコンテナをそのまま使います。Isaac Sim で学習する方は、03 へ進んで構いません。両方を試して比較する場合は、それぞれ別の実験名で実行してください。

## 学習するモデル

目標は、前方 16～30 cm、左右のずれが最大 3.5 cm の範囲で試します。学習で調整するのは、既存の歩行モデルに渡す前後と左右の速度です。MuJoCo では関節と接地を含むモデルを使い、転倒しないかどうかも評価します。

## 学習の実行

```bash
run=microduck-mujoco-01
duck project new "$run" --training
duck train "$run" --engine mujoco --seed 42
dir=workspace/microduck/results/training/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

学習が終わったら、表示された evaluation の reached と fallen を見て、転倒せずに目標へ到達した条件を確かめます。結果のフォルダに `weights.hpp`、`workspace/microduck/training/$run/` に `control.hpp` ができていれば 04 へ進めます。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。

---

[次へ　04　C++ 制御コードの編集とビルド](04-application.md)

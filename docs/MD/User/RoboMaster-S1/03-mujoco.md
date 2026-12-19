# 03　MuJoCo での学習（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[02](02-project.md) で mycontroller を仮想機体で実行できた方は、その記録を [08](08-review.md) で開けます。この章からは、別の実験として、学習条件と C++ の制御関数を調べていきます。

ほかの章と同じく、`s1` のコマンドは KDE の端末か、VS Code の統合ターミナル（開発コンテナ）で実行します。開発コンテナでは `s1` が最初から使えるので、`export PATH` は要りません。

この章では、01 で作成したコンテナをそのまま使います。Isaac Sim で学習する方は、04 へ進んで構いません。両方を試して比較する場合は、それぞれ別の実験名で実行してください。

## 学習するモデル

サンプルが学習するのは、目標との位置の差から、車体の前後と左右の速度を求めるモデルです。サンプルの `train.py` は、まず平面で基礎を学習し、そのあと物理シミュレーションで候補を比べます。この追加学習には、SIL と同じ MuJoCo の車体モデルを使います。

## 学習の実行

目標点へ向かうモデルのサンプルから、学習用プロジェクトを作成します。モデルは `model.py`（PyTorch）、報酬は `train.py`、入出力は `io.yaml` にあります。自分のモデルを書く手順は [停止課題の実装例](../../Technical/RoboMaster-S1/13-training.md) を参照してください。

```bash
run=s1-mujoco-01
s1 project new "$run" --training --example goal
s1 project info "$run"
```

次に学習を実行し、条件と成績を確認します。

```bash
s1 train "$run" --engine mujoco --seed 43
dir=workspace/s1/results/training/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

学習が終わったら、表示された内容で engine が mujoco になっていることを確かめます。保存先に `model.onnx` と `manifest.json` があれば、05 で推論プロジェクトを作成します。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。

---

[次へ　05　C++ 制御コードの編集とビルド](05-application.md)

[RoboMaster S1 開発ガイド](00-start.md)

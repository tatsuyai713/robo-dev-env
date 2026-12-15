# 04　Isaac Sim での学習（RoboMaster S1）

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

[02](02-project.md) の推論アプリを仮想機体で試すだけなら、既定の MuJoCo のままで進められます。この章では GPU を使い、別の実験名を付けて Isaac Sim で学習します。

コマンドはホスト PC の端末で、リポジトリ直下（`sdk/` と `dev-env/` がある場所）から実行します。

Isaac のイメージは、[01 のセットアップ](01-drive.md) で作成済みです。03 の MuJoCo で学習を終えている場合は、この章を飛ばして [05](05-application.md) に進めます。

この章には NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されるかどうかを見てください。次のコマンドは、イメージを作り直す場合にだけ実行します。

```bash
./dev-env/scripts/isaac build
```

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を読み、同意する場合だけ以降のコマンドを実行してください。同意の設定は、コマンドを実行するたびに指定します。

## 学習するモデル

学習するのは、目標との位置の差から、車体の前後と左右の速度を求めるモデルです。まず平面で基礎を学習し、そのあと物理シミュレーションで候補を比べます。Isaac Sim では、PhysX 上で四輪の駆動力を加える簡略シャーシを使います。カメラ画像は学習に使いません。

## 学習の実行

```bash
run=s1-isaac-01
ACCEPT_EULA=Y ./sdk/learn train s1 "$run" --engine isaac --seed 43
dir=dev-env/artifacts/s1-training/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

学習が終わったら、表示された内容で engine が isaac になっていることを確かめます。平面での評価と物理モデルの走行試験は、06 で分けて見ます。`weights.hpp` と `control.hpp` ができていれば 05 へ進めます。同じ実験名では上書きできないので、やり直すときは末尾の数字を変えてください。GPU のメモリが足りなくなった場合は、ほかの SIM を終了してから空きを調べます。

---

[次へ　05　C++ 制御コードの編集とビルド](05-application.md)

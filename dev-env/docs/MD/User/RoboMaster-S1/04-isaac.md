# 04　RoboMaster S1｜Isaac Sim で学習する

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

[02](02-project.md) の推論アプリを仮想機体で試すだけなら、既定の MuJoCo で進めます。この章では GPU を使い、別の実験名で Isaac Sim による学習を行います。

**実行場所**　この章のコマンドは PC 本体の端末で、`sdk` と `dev-env` が並ぶリポジトリ直下から実行します。KDE の `/workspace` の端末ではありません。KDE で機体登録した後は PC 本体の端末に戻ってください。

[01 のセットアップ](01-drive.md) で Isaac のイメージを作成済みです。03 の MuJoCo で学習を終えた場合は [05](05-application.md) に進めます。

NVIDIA GPU、対応ドライバー、NVIDIA Container Toolkit が必要です。PC の端末で `nvidia-smi` を実行し、GPU 名が表示されることを確認します。イメージを作り直す場合のみ、次を実行します。

```bash
./dev-env/scripts/isaac build
```

[NVIDIA の使用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) を確認し、同意する場合だけ以下を実行します。同意設定はコマンドごとに指定します。

## 何を学習するか

目標との位置の差から、車体の前後・左右の速度を求めます。平面で基礎を学んだ後に物理シミュレーションで候補を比較します。PhysX 上で四輪の駆動力を加える簡略シャーシを使います。カメラ画像は学習に使いません。

## 実験名を決めて実行する

```bash
run=s1-isaac-01
ACCEPT_EULA=Y ./sdk/learn train s1 "$run" --engine isaac --seed 43
dir=dev-env/artifacts/s1-training/$run
cat "$dir/manifest.json"
tail -n 3 "$dir/metrics.jsonl"
```

**確認**　engine が isaac であることを確認します。平面での評価と物理モデルの走行試験は 06 で分けて確認します。 `weights.hpp` と `control.hpp` ができたら 05 へ進みます。実験名は上書きできません。再試行するときは末尾の数字を変えます。 GPU のメモリが不足したら、ほかの SIM を終了して空きを確認します。

---

[次へ　05　自分の C++ を書いてビルドする](05-application.md)

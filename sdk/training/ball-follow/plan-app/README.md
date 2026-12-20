# PLAN 単独の予測を SIM で見る

学習済みの計画モデルに模擬検出値と固定のジンバル角を渡し、約 0.5 秒ごとに予測を表示します。カメラと認識ノードは使いません。車体、ジンバル、LED に指令を送りません。

## 作成と実行

リポジトリのルートで実行します。`clear20` を検査に合格した学習名に、`plansolo20` を未使用のアプリ名に置き換えてください。

```bash
sdk/training/ball-follow/plan-sim clear20 plansolo20
s1 sim plansolo20 --engine mujoco --seconds 8 --no-live
# 同じソースから実機用にビルドする。機体には送信しない。
s1 project build plansolo20
```

Isaac では利用条件への同意後に次を実行します。

```bash
ACCEPT_EULA=Y s1 sim plansolo20 --engine isaac --seconds 8 --no-live
```

作成時に標準の検査記録により、同じ学習の `vision.json`、`plan.json` と書き出した ONNX の組み合わせを確認します。`plan.json` から書き出された `plan.onnx` を SDK が `model.c` に変換します。学習結果の JSON ファイル単体では作成できません。

## ログの読み方

端末または `workspace/s1/results/sessions/plansolo20/sim-*/app.log` で `PLAN case=` を探します。中心座標と直径は 640×360 画像の画素単位、前後速度は m/s、角速度は rad/s、RGB は 0〜1 です。

| 模擬入力 | 予測の見方 |
| --- | --- |
| far / hold / near | 直径が大きくなると forward が正、ほぼ 0、負と変わります。 |
| left / right | 車体の turn とジンバルの yaw は左で正、右で負になります。 |
| above / below | ジンバルの pitch は上で負、下で正になります。 |
| lost | 座標が残っていても未検出フラグで速度がすべて 0 になり、RGB は消灯に近づきます。 |

`io.yaml` の信号定義は SDK で学習時と同じ入出力を検証するために残しています。`app.hpp` の `App::plan()` は模擬値で `model::forward` を呼び、結果だけをログに書きます。実際の追従性能は認識と駆動を含むアプリで確認してください。

模擬入力を変えるには、生成先の `workspace/s1/app/plansolo20/app.hpp` の `cases` を編集し、`s1 project build plansolo20 --sim` で再ビルドします。

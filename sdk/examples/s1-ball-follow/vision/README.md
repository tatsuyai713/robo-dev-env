# vision　認識ノード

カメラ画像を学習済みの認識モデルに通して、ボールの検出結果を計画ノード（plan）に送るプログラムです。機体には `プロジェクト名-vision` の名前で登録されます。

## 処理の流れ

1. `main.cpp`：ノード `App`（`node.hpp`）を作って `rclcpp::spin()` する。生成されたファイルで、ほかのノードと同じ形
2. `node.hpp`：`io.yaml` の `camera_yuy2`（カメラ画像）の購読と、`ball`（検出結果）の publisher を作る。画像が届くたびに `detect()` を呼ぶ（`io.yaml` の `model.trigger`）
3. `app.hpp`：`detect()` の USER CODE から `vision_step()` を呼ぶ
4. `vision.hpp`：`policy::observe`（画像を受け取る）→ `model::forward`（認識のモデル）→ `policy::command`（出力をメッセージに入れる）→ 時刻を足して `policy::publish`

## モデルの入力と出力

| | 内容 |
|---|---|
| 入力 | `camera_yuy2.data.*`：カメラ画像 640×360 YUY2 のバイト列そのまま（460800 バイト）。縮小と色の変換もモデルの中 |
| 出力 0 | `ball.action`：0 = ボールが 1 個見えている、1 = 見えていない（2 個写っている、画面の端で切れているときも 1） |
| 出力 1、2 | `ball.position.x`、`ball.position.y`：ボールの中心（画素） |
| 出力 3 | `ball.scale`：見かけの直径（画素） |
| 出力 4〜6 | `ball.fill_color.r`、`g`、`b`：ボールの色（0〜1） |

## ファイル

| ファイル | 内容 |
|---|---|
| `io.yaml` | 入力 `camera_yuy2`、出力 `ball`、タイマー `detect: 33`、`model:`、`runtime.ipc_group` |
| `main.cpp`、`signals.cmake`、`policy.hpp` | 生成。自分では書かない |
| `node.hpp` | 生成。自分のコードはない |
| `app.hpp` | 生成。USER CODE に `#include "vision.hpp"` と `vision_step(*this);` |
| `vision.hpp` | 認識処理（モデルを呼んで送る） |
| `model.c`、`model.hpp`、`model.json` | 学習結果の `vision.onnx` から書き出す（例題フォルダには入っていない） |

ログの `vision seen=1 x=… y=… size=… rgb=…` は、30 枚に 1 回の検出結果です。

## 速さ

モデルは onnx2c が作った C のコードで、SDK が `-O3`（S1 では NEON も）でビルドします。この PC（Core i7-14700K）では 1 枚 約 5 ms でした。S1 の ARM のコアでは測っていません（演算量からの見積もりは 1 枚 60〜120 ms、毎秒 8〜15 枚）。計算している間に届いた画像は待たされ、受信の待ち行列（深さ 1）には、いちばん新しい 1 枚だけが残ります。

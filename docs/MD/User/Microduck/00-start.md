# 00　Microduck 開発ガイド

[第 16 章　純正 SIM のライブ表示・MCAP と実機での試験・復帰](16-stock-operation.md)

自作の関節 PPO を純正 robotd で検証する手順は [第 15 章](15-stock-compatibility.md) にあります。

起立のみ、歩行のみ、起立から歩行までをそれぞれ作る場合は [14　3 種類の関節 PPO](14-motion.md) に進んでください。

立位から 15 関節を制御し、前後・左右・旋回の速度追従と機体用 ONNX の照合を行う場合は [13　全身 PPO](13-locomotion.md) に進みます。

座位からの 39 入力の関節方策を自分で設計する場合は、[座位から立ち上がって歩く動作を学ぶ](10-direct-joints.md) に進んでください。

初めて学習から試す場合は [はじめての Microduck　目標まで歩くモデルを作る](00-beginner.md) で、環境構築から PPO の報酬変更、両 SIM での実行と計測まで順に進められます。

学習なしで C++ を書く場合は [最初のアプリ](../quickstart.md) と [05 の 4 章](05-sil.md)（io.yaml で信号を選び、app.hpp に処理を書くアプリ）に進んでください。以下は学習したモデルを使う場合の手順です。どの順で読むかは [ユーザーガイドの Microduck のコース](../README.md#microduck-のコース) にまとめてあります。

進め方は次のとおりです。io.yaml でモデルの入出力を選び、PyTorch でモデルと報酬を書いて学習し（02 または 03）、学習結果から LWRCL の C++ アプリを作って robotd SIM で動かし（04）、同じソースを機体に配ります（09）。モデルが出すのは duck_bridge に送る速度、頭、口の指令で、関節は純正の歩行ポリシーが動かします。

ここでの「学習」は、モデルの重み（中の数値）を、SIM の中で何度も試しながら、結果が良くなるように少しずつ変えていくことです。報酬は、1 回の試行がどれだけ良かったかを表す点数で、train.py に自分で書きます。ポリシーは、読み取った値から次の動作を決めるプログラム（モデル）のことです。純正の歩行ポリシー（velstand.onnx）は、速度や頭の指令とセンサーの値から、関節をどう動かすかを決めます。

01 では、PC 上で歩行デモを実行し、保存した MCAP を再生します。実機を使う場合は 01 の最後で接続を確認し、アプリを機体で動かしてみます。06 で常駐登録と停止・削除を扱います。

[共通実習　PPO での学習と SIM 評価](../ppo.md) ｜ [初めての C++ アプリ](../quickstart.md)

- [01　セットアップとデモ](01-drive.md)　最初の操作　[PDF](../../../PDF/User/Microduck/01-drive.pdf)
- [02　学習プロジェクトの作成と学習](02-mujoco.md)　io.yaml、model.py、train.py。MuJoCo（GPU／CPU）と surrogate　[PDF](../../../PDF/User/Microduck/02-mujoco.pdf)
- [03　Isaac Sim での学習](03-isaac.md)　io.yaml のプロジェクトを Isaac Lab の PhysX で学習。NVIDIA GPU が必要　[PDF](../../../PDF/User/Microduck/03-isaac.pdf)
- [04　学習結果から C++ アプリを作り、SIM で動かす](04-application.md)　`--from` で作るアプリと robotd SIM での目標試験　[PDF](../../../PDF/User/Microduck/04-application.pdf)
- [05　SIL での動作確認](05-sil.md)　04 のアプリを PC の SIM で確かめ、常駐させる。モデルを使わない C++ アプリの作成（4 章）　[PDF](../../../PDF/User/Microduck/05-sil.pdf)
- [06　実機への配布と観測](06-deploy.md)　実機がある場合だけ実行。常駐の管理、duck_bridge、観測　[PDF](../../../PDF/User/Microduck/06-deploy.pdf)
- [07　MCAP の再生と比較](07-review.md)　実機なしでもサンプルで練習可能　[PDF](../../../PDF/User/Microduck/07-review.pdf)
- [08　純正の学習 → ONNX → SIM2SIM → 実機](08-stock.md)　upstream の学習器と robotd をそのまま使う。NVIDIA GPU が必要　[PDF](../../../PDF/User/Microduck/08-stock.pdf)
- [09　学習アプリを機体に配る](09-robot.md)　アプリと duck_bridge を一緒に常駐させる　[PDF](../../../PDF/User/Microduck/09-robot.pdf)

## コマンドの実行場所

| 場所 | 作業 |
|---|---|
| Linux PC の端末 | リポジトリ直下で `export PATH="$PWD/sdk:$PATH"` を実行します。端末を開き直したときも同じ操作が必要です |
| ブラウザの KDE | 機種別フォルダのアイコンをダブルクリックします |
| Lichtblick | 実行中の映像やグラフを見ます |
| MCAP Navigator | 保存済みのデータを開き、時刻を戻して比較します |

SIM は機体シミュレーター、SIL は制御プログラムを SIM につないで行う試験です。MuJoCo と Isaac Sim（Isaac Lab。中で物理を計算するのは PhysX）は、ロボットの体の動きを計算する物理シミュレーターです。MCAP は、センサー値と指令を時刻付きで保存するファイル形式です。ONNX は、学習したモデルを保存する共通のファイル形式です。

**S1 と Microduck の SIM は同時に動かさないでください。** どちらの SIM も `/sim` の名前空間を使うので、同時に動かすと記録や Lichtblick に相手のトピックが混ざります。片方を終えてから、もう片方を起動します。

---

[次へ　01　セットアップとデモ](01-drive.md)

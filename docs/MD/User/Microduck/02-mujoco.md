# 02　学習プロジェクトの作成と学習（Microduck）

既存の歩行モデルを使わずに脚の関節角を直接学習する場合は、[座位から立ち上がって歩く動作を学ぶ](10-direct-joints.md) に進んでください。

この章では、Microduck のモデルを PyTorch で書き、学習用 SIM で学習します。進め方は次のとおりです。ひな形を作り、`io.yaml` でモデルの入出力を決め、`duck project generate` でコードを生成し、model.py と train.py の USER CODE 区画に自分のコードを書いて、`duck train` で学習します。ここからの操作に、実機は要りません。

モデルが出すのは、duck_bridge に送る指令（前後の速度、旋回の速度、頭、口）です。関節を直接動かすモデルではありません。関節は、純正の歩行ポリシー（velstand.onnx）が robotd の中で動かします。モデルが読む値も、duck_bridge のトピック（`/microduck/odom` など）から `io.yaml` で選びます。

コマンドは、ホスト PC の端末（リポジトリ直下）、ブラウザの KDE の端末、[接続済みの VS Code](../../../../dev-env/VSCode-WSL.md) の統合ターミナルのどれからでも実行できます。VS Code の開発コンテナは KDE と同じ desktop コンテナで、`duck train` はそこから学習用の別のコンテナを Docker で起動します。

## 実機なしで一度通して試す

[01](01-drive.md) のセットアップを終えたら、次の 5 行を順に実行します。最後の行の前に、ブラウザで KDE を開いておいてください。

```bash
duck stock setup
duck project new mygoal --training --example goal
duck train mygoal
duck project new mygoalapp --from mygoal
duck sim mygoalapp --x 1.0 --y 0.5 --live
```

surrogate（サロゲート、代理モデル）は、物理を計算する代わりに、robotd SIM で測った速度の応答をまねてダックの位置と向きだけを動かす、速い近似の学習用 SIM です（4 章）。1 行目の `duck stock setup` は、MuJoCo と surrogate の学習に使うイメージ（`robot-dev-microduck:cuda12.9`）と学習用の Python 環境を作ります。`./dev-env/scripts/run-dev setup` では作られないので、最初の 1 回だけ必要です（初回はネット接続が必要で、時間がかかります）。2 回目からは 2 行目から始めます。

`--example goal` は、床の目標点まで歩いて止まり、歩いている間は頭を目標へ向けるモデルのサンプル一式（入出力、モデル、報酬、学習の方法）を入れた学習用プロジェクトを作ります。3 行目で学習し、4 行目で学習結果から C++ アプリ（LWRCL のノード）を作り、5 行目で robotd SIM に duck_bridge とアプリをつないで動かします。4 行目と 5 行目は [04](04-application.md) で説明します。作ったプロジェクトのフォルダの README.md に、各ファイルの役割と手順があります。

学習は 2 段階で、surrogate の探索は数十秒、MuJoCo の仕上げは数分かかります。学習の進み具合は「世代」で表示されます。1 世代は、モデルの重み（中の数値）の候補をいくつも同時に試し、報酬（試行の良さを表す点数。train.py に書きます）の高かった候補から次の候補を作る 1 回分です。MuJoCo の段階では 1 世代ごとの行のあいだが 1 分以上空くことがありますが、30 秒ごとに「…学習中: mujoco でダックを歩かせています」と表示されるので、止まっていないことがわかります。

同じ名前でもう一度学習しようとすると、結果を守るために「学習結果 … がすでにあります」で止まります。同じ名前で学習し直すときは、先に `duck project delete mygoal --results` で学習結果を消します（消すものを表示し、`Yes` と入力したときだけ消します）。プロジェクトごと消すときは `duck project delete mygoal` です。同じ名前で `duck project new` をもう一度実行すると、自分のコードを残して自動生成の部分だけを作り直します。

## 1　プロジェクトの種類と進め方

| 種類 | 作るコマンド | 自分で書く場所 | 全体が自動生成のファイル |
|---|---|---|---|
| 学習 | `duck project new 名前 --training` | io.yaml、training.json、model.py・train.py の USER CODE 区画 | なし |
| 学習済みモデルを使う C++ アプリ | `duck project new 名前 --from 学習名` | app.hpp の USER CODE 区画（そのままでも動きます） | node.hpp、policy.hpp、main.cpp、signals.cmake、model.c、model.hpp |
| モデルなしの C++ アプリ（[05 の 4 章](05-sil.md)） | `duck project new 名前` | io.yaml、app.hpp と node.hpp の USER CODE 区画 | main.cpp、signals.cmake |

```text
duck project new 名前 --training   ひな形と io.yaml、training.json ができる
  ↓ io.yaml を編集                   モデルの入出力を書く
duck project generate 名前          io.yaml から model.py と train.py を生成
  ↓ USER CODE 区画にコードを書く     モデルは model.py、課題と報酬は train.py
duck train 名前                     学習、評価、ONNX への書き出し
duck project new アプリ名 --from 名前
```

**自動生成の部分と自分のコードの区別**　生成されるファイルには、`# USER CODE BEGIN 区画名` と `# USER CODE END 区画名`（C++ では `//`）で挟まれた区画があります。自分のコードは区画の中にだけ書きます。`duck project generate` を実行すると、区画の中はそのまま残り、区画の外は io.yaml から作り直されます。

学習用プロジェクトは `workspace/microduck/training/名前/`、学習結果は `workspace/microduck/results/training/名前/` にできます。名前は英小文字で始め、英小文字、数字、ハイフン、下線だけを使います。

Isaac Lab の PhysX で学習するときは、[03](03-isaac.md) の手順で別のプロジェクトを作成します。

## 2　ひな形を作り、モデルの入出力を決める

```bash
duck project new mygoal2 --training
```

```text
workspace/microduck/training/mygoal2/
├── io.yaml          使う信号と、モデルの入出力（信号は全部コメントになっている）
├── training.json    学習の設定
├── project.json     種類の記録
└── README.md        このプロジェクトのファイルの説明と手順
```

**workspace → microduck → training → mygoal2 → io.yaml** を開き、`inputs:` の `odom` と `target`、`outputs:` の `velocity`、`head`、`mouth` の行頭の `# ` を外します。字下げの空白 2 個は残してください。続けて、末尾の `model:` を次のように書きます。`--example goal` で作ったプロジェクトの io.yaml も同じ内容です。

```yaml
robot: microduck

inputs:
  odom: /microduck/odom
  target: /microduck/goal

outputs:
  velocity: /microduck/cmd_vel
  head: /microduck/cmd_head
  mouth: /microduck/cmd_mouth

timers:
  control: 100

model:
  inputs: [odom.pose.pose.position.x, odom.pose.pose.position.y, odom.pose.pose.orientation.yaw, target.x, target.y]
  outputs: [velocity.linear.x, velocity.angular.z, head.data.2, mouth.data]
  timeout_ms: {odom: 300}
```

| 項目 | 書き方 |
|---|---|
| `model.inputs`、`model.outputs` | 「信号名.メッセージのフィールド」。書いた順が、モデルの入力 `x` と出力 `y` の並びになります |
| 配列 | 最後に `.番号` を付けます。`head.data.2` は `/microduck/cmd_head` の 4 値のうち頭のヨーです。ほかの 3 値は 0 を送ります |
| `orientation.yaw` | 四元数からヨー角 rad を SDK が計算して渡します（入力だけ） |
| `timeout_ms` | この時間より古い入力しかないと、アプリは推論をやめて速度 0（停止）を 1 回送り、送信をやめます。`duck project new 名前 --training` のひな形は `timeout_ms: {default: 500}`（どの入力も 500 ms）で、書かなかった入力も 500 ms で止まります。500 ms は 10 Hz の目標の 5 周期、50 Hz の odom の 25 回ぶんで、届いている入力で止まることはなく、止まった入力には 1 秒以内に気づきます。S1 のひな形は `default: 200` です（S1 の SIM の目標試験が、オドメトリが止まってから 300 ms 以内の速度 0 を求めるため） |
| `timers` | 最初の行の周期が、アプリがモデルを呼ぶ間隔になります。train.py の `DT` と同じ周期にしてください。モデルを呼ぶきっかけは、既定では `model.inputs` にある最初の `odom` か `pose` の受信です（この周期より短い間隔では呼ばないよう間引きます）。その入力が周期の 1.5 倍より長く届かない間は、タイマーがこの周期で呼びます。`model:` に `trigger: timer` と書くと、タイマーだけで呼びます |

学習用 SIM で使える信号は次のとおりです。それ以外の入力（目標点 `target` など）は、train.py から `envs.set()` で与えます。

| 向き | 信号 | 学習用 SIM での扱い |
|---|---|---|
| 入力 | `odom` | duck_bridge のオドメトリ。位置 m、向き、機体座標の速度 |
| 入力 | `pose` | 胴体の位置と姿勢 |
| 入力 | `imu` | 角速度 rad/s |
| 入力 | `joints` | 関節角。`position.7` が頭のヨー |
| 入力 | `applied` | robotd が実際に適用した速度 |
| 出力 | `velocity` | 前後 `linear.x`、左右 `linear.y`、旋回 `angular.z`。robotd を使わない SIM では ±0.4 m/s、±0.3 m/s、±1.0 rad/s に制限し、0.3 秒届かないと止まります |
| 出力 | `head` | 頭の目標 4 値 |
| 出力 | `mouth` | 口の開き 0〜1 |

## 3　コードを生成し、モデルを書く

```bash
duck project generate mygoal2
```

io.yaml を検査して `x` と `y` の並びを表示し、model.py と train.py を作ります。クラスと関数の定義、入力を変数に取り出す行、出力を返す行は自動生成です。自分で書くのは区画の中だけです。

| ファイル | 自分で書く区画 |
|---|---|
| model.py | `definitions`（import、定数）、`layers`（層）、`compute`（前処理、ネットワーク、後処理） |
| train.py | `definitions`（課題、報酬、重みの探し方）、`train`（`train(run)` の中身）、`evaluate`（`evaluate(model, run)` の中身） |

`compute` に書いた計算が、そのままロボットで動きます。学習後、SDK がモデルを ONNX（学習したモデルを保存する共通のファイル形式）に書き出し、アプリを作るときに onnx2c が C のコードへ変換します。テンソルの値による `if` は使えないので、分岐は `torch.where` で書きます。

サンプルのモデル（`--example goal` の model.py）は、次の考え方で書いてあります。

| 項目 | サンプルのモデル |
|---|---|
| 課題 | 目標点まで歩いて、0.25 m 以内で止まる。目標は全方位で、半分は 0.6〜1.8 m 先、半分は 0.35〜0.9 m 先（横や後ろの近い目標を含む）。歩いている間は、目標が前方にあれば頭を目標の方角へ向け（横や後ろのあいだは正面）、着いたら口を開ける |
| 入力（5 個） | odom の位置 x、y と向き、目標点 x、y |
| 出力（4 個） | 前後の速度、旋回の速度、頭のヨー、口の開き |
| モデルの形 | 特徴 3（目標の方角を機体から見た向きと、近さ）→ 隠れ層 8（tanh）→ 3。止まる距離の調整を含めて重みは 60 個 |
| 不感帯の扱い | 前進の指令は「0（止まる）」か「0.20〜0.40 m/s」のどちらかにする |
| 止まる距離 | odom の x と y を 1.05 で割った位置から目標までの距離が、`STOP`（0.05 m）＋学習する調整（0〜0.15 m）以内になったら止まる。1.05 は学習時の `odometry_scale`（1.0〜1.1）の中間値 |
| 学習の方法 | 交差エントロピー法（勾配を使わない探索）。surrogate で 25 世代、続けて MuJoCo で 4 世代 |

純正の歩行ポリシーは、前進の指令がおよそ 0.17 m/s 未満だと歩き出しません。その場で回ることも、後ろへ歩くこともできません。横へは上限の 0.3 m/s を指令したときだけ動きます（robotd SIM で測定。数値は [技術資料](../../Technical/Environment/06-learning.md)）。そのため、遅い指令で目標に寄せていくモデルは、目標の手前で止まったまま動かなくなります。サンプルでは、指令を不感帯の上か 0 のどちらかにして、向きは歩きながら変えます。

歩きながら回るので、回れる円には最小の半径があります。robotd SIM の記録に円を当てはめると、前進 0.2 m/s・旋回 1.0 rad/s の指令で約 0.29 m、0.3 m/s では 0.42〜0.45 m、0.4 m/s では 0.46〜0.50 m でした。頭の向きでも変わり、MuJoCo の学習用 SIM で前進 0.2 m/s・右旋回 1.0 rad/s のとき、頭が正面なら 0.30 m、頭を右へ 0.6 rad 向けると 0.40 m でした（左旋回では 0.34 m と 0.32 m で、ほとんど変わりません）。横や後ろの近い目標がこの円の内側に入ると、回り続けても届かず、目標の周りを回り続けます。サンプルの学習は、目標の半分を 0.35〜0.9 m 先の近い目標にし、頭は目標が前方 ±0.6 rad にあるときだけ目標へ向け、横や後ろにあるあいだは正面に保つように報酬を決めています。頭をいつも目標の方角へ向ける報酬にすると、真横の右の目標 (0, −0.7) では頭を右へ向けたまま半径約 0.4 m の円を回り続け、届きません。

## 4　学習の方法を書く

train.py の `train(run)` が学習した Model を返すと、SDK がそれを保存して ONNX に書き出します。`evaluate(model, run)` が返した dict は、manifest.json の `evaluation` に記録されます。使える API は train.py の先頭のコメントにもあります。

| API | 内容 |
|---|---|
| `run.envs(engine=None, count=None, tensors=False, randomize=None)` | ダックを `count` 匹まとめて進める環境。省略時は training.json の engine と parallel |
| `run.parallel`、`run.device`、`run.torch_device`、`run.seed` | 並列数、主な SIM に選んだ装置（`cpu` か `gpu`）、対応する torch.device、乱数の初期値 |
| `envs.device` | この環境の torch.device。サンプルでは、MuJoCo に GPU を使う場合も、`auto` なら 768 匹の代理モデルは CPU で動きます。各世代の `device` に、その世代で使った環境の装置が表示されます |
| `run.log(...)` | metrics.jsonl に 1 行記録 |
| `envs.reset(x, y, yaw)` | 立った姿勢で試行を始める位置と向き。数値 1 個か、長さ `envs.count` の配列 |
| `envs.set('target', x=..., y=...)` | 学習用 SIM が作らない入力を与える |
| `envs.observe()` | モデルの入力 `x`（形 `(envs.count, 入力数)`） |
| `envs.act(y)` | モデルの出力 `y` を送る。学習用 SIM は robotd と duck_bridge のプロセスを使わず、その指令の処理（0.3 秒の見張りなど）を中で再現する |
| `envs.step(dt)` | 全部のダックを `dt` 秒進める（20 ms の整数倍） |
| `envs.x`、`envs.y`、`envs.yaw`、`envs.vx`、`envs.wz`、`envs.fallen`、`envs.head_yaw`、`envs.mouth` | 真の位置と向き、速度、転倒、頭のヨー、口。報酬に使います |

### 学習用 SIM（engine）

| engine | 中身 | 向いている使い方 |
|---|---|---|
| `isaac` | Isaac Lab の PhysX と純正の歩行ポリシー | 別の物理モデルによる仕上げと評価 |
| `mujoco` | MuJoCo の 2 足の物理と純正の歩行ポリシー。GPU を使うときは mujoco_warp で全部のダックをまとめて計算し、CPU では MuJoCo の `rollout` でダックを CPU のスレッドに分けて計算 | 仕上げと評価。転倒も起こります |
| `surrogate` | robotd SIM の速度応答に合わせた近似モデル。**物理シミュレーションではありません**。点の位置と向きが、指令に対して測定どおりの遅れ、不感帯、ずれで動きます。転倒は起こりません | 最初の探索。速いので候補を多く試せます |

surrogate は、robotd SIM に速度指令を 42 通り送って測った応答に合わせてあります。合わせた後の誤差は、1 通りあたり 9 秒間（指令と静止）の位置の RMS 誤差が平均 0.054 m、終了時の位置の誤差が最大 0.404 m、終了時の向きの誤差が平均 0.073 rad です（`sdk/sim/learning/microduck/surrogate.json`）。最大の誤差は、旋回と前進を同時に強く指令したときに出ます。surrogate だけで学習したモデルも、必ず MuJoCo か robotd SIM で確かめてください。

Isaac Lab の PhysX を使う場合は [03](03-isaac.md) で USD を準備してください。

### 学習の設定（training.json）

`duck project new 名前 --training` は次の training.json を作ります。`--example goal` のサンプルでは、これに `randomize`（5 章）が加わります。

```json
{
  "engine": "mujoco",
  "device": "auto",
  "parallel": 384,
  "seed": 43
}
```

| キー | 値 | 指定の方法 |
|---|---|---|
| `engine` | `mujoco`、`surrogate`、`isaac` | `duck train 名前 --engine surrogate` |
| `device` | `auto`、`cpu`、`gpu` | `duck train 名前 --device cpu`。`auto` は、CUDA が使えて Isaac Lab を選んだ場合、MuJoCo の並列数が 128 以上、または surrogate の並列数が 8192 以上のとき GPU を使います（NumPy を使う 8192 匹未満の surrogate は、そのときも CPU で計算します） |
| `parallel` | 1〜8192 | `duck train 名前 --parallel 768`。`run.envs()` で作るダックの数 |
| `seed` | 0 以上の整数 | `duck train 名前 --seed 1` |
| `pass` | 合格の条件（任意） | `{"min": {"success_rate": 0.9}}`。満たさない学習結果は `.failed-日時` を付けた名前に移され、アプリは作れません |
| `randomize` | ばらつき（任意） | 下の「ばらつきを入れて学習する」 |

優先順位は、コマンドの指定、`duck config`、training.json の順です。いつも同じ装置を使うなら、`duck config set train.device gpu`、`duck config set train.parallel 768` のように保存できます（`duck config reset train.device` で元に戻ります）。MuJoCo と surrogate では、`gpu` を指定しても GPU が使えない環境では CPU で学習し、manifest.json の `device` と `device_reason` にその理由が残ります。

学習の世代数は train.py の区画 `train` で決めます。ひな形は surrogate で 20 世代、指定した物理シミュレーターで 3 世代、`--example goal` のサンプルはそれぞれ 25 世代と 4 世代です。`--engine surrogate` の場合は最初の探索だけを行います。回数は `search(...)` の `generations` に指定します。

### 学習する

冒頭の 5 行を実行した場合は、3 行目で学習を終えているので、次のコマンドを飛ばして結果を確認します。自分でモデルを書いた場合は、`mygoal` をそのプロジェクト名（この章の例では `mygoal2`）に置き換えます。

```bash
duck train mygoal
```

学習は 1 回に 1 つずつ動きます。別の学習が動いているときは、終わるまで待ってから始まります。終わると、結果のフォルダに次のファイルができます。

```text
workspace/microduck/results/training/mygoal/
├── manifest.json    設定、装置、GPU 名、時間、engine ごとの env-steps/s、評価、各ファイルの SHA-256
├── metrics.jsonl    run.log() の記録
├── model.onnx       学習したモデル
├── model.pt         PyTorch の重み
├── reference.npz    C のコードと照合するための入力と出力
└── io.yaml、model.py、train.py   学習に使ったファイルの写し
```

manifest.json で、まず次の値を見ます。

| 値 | 意味 |
|---|---|
| `engine`、`device`、`gpu`、`device_reason` | 使った SIM と装置。`device` は実際に使った装置です |
| `train_seconds`、`wall_seconds` | 学習の時間と、評価と書き出しを含む時間 |
| `train_env_steps`、`throughput` | 学習中に進めたダックの延べ歩数（50 Hz）と、engine ごとの速さ。`throughput` の `env_steps_per_second` は、その engine の `envs.step` の中で使った時間で割った値です。surrogate は物理ではないので、mujoco と合わせた 1 つの値にはしません。`duck train` の終わりにも engine ごとに 1 行ずつ表示されます |
| `evaluation` | `evaluate()` が返した成績。サンプルでは `success_rate`（成功率）、`falls`、`mean_distance`、`mean_seconds` と、乱れのあるダックでの `stress_success_rate` |

`duck project info mygoal` でも、同じ値を表示できます。

学習が止まったときは、次の表示が出ます。

| 表示 | 意味と直し方 |
|---|---|
| 「mygoal というプロジェクトはありません。duck project list で名前を確認してください。…」 | 名前の打ち間違いです。ない名前で学習が始まることはありません。新しく学習するときは `duck project new 名前 --training` で作ってから `duck train 名前` |
| 自分のコードの Traceback のあとに「train.py の N 行目（自分のコード）でエラーになりました: …」 | train.py か model.py の誤りです。表示された行を直して、もう一度 `duck train mygoal` を実行します。結果は残らないので、同じ名前で実行できます |
| 「Docker デーモンに接続できません（…）」 | Docker が動いていないか、`DOCKER_HOST` が違います。`systemctl status docker` で確かめます |
| 「学習イメージ robot-dev-microduck:cuda12.9 がありません。先に duck stock setup を実行してください」 | 学習用のイメージがまだありません。`./dev-env/scripts/run-dev setup` はこのイメージを作らないので、最初に一度 `duck stock setup` を実行します |
| 「学習結果 … がすでにあります」 | 同じ名前の学習結果があります。`duck project delete mygoal --results` で消してから学習し直すか、別の名前のプロジェクトで学習します |
| 「中断しました」 | Ctrl+C で止めました（終了コード 130）。学習のコンテナも止まり、途中の結果は残りません |

学習時間を比較するときは、`metrics.jsonl` のエンジン名と並列数をそろえます。探索と仕上げで並列数が違う理由やシード別の成功数は [学習の試験記録](../../Research/learning.md) にあります。

## 5　ばらつきを入れて学習する

学習用 SIM のダックは、何も指定しなければ毎回同じように動きます。実機や robotd SIM との違いに強くするには、training.json に `randomize` を書きます。`duck project new 名前 --training` で作った training.json には何も入りません。`--example goal` のサンプルの training.json には、robotd SIM のオドメトリに合わせた次の 1 項目が入っています（理由と効果は 8 の表と [04](04-application.md) の測定値）。

```json
  "randomize": {"odometry_scale": [1.0, 1.1]}
```

全部の項目を書くと次のようになります。

```json
{
  "engine": "mujoco",
  "device": "auto",
  "parallel": 384,
  "seed": 43,
  "randomize": {
    "observation_noise": 0.02,
    "command_delay": [0, 2],
    "response_gain": [0.85, 1.15],
    "deadband": [0.9, 1.15],
    "push": {"speed": [0.05, 0.15], "interval": 8.0},
    "odometry_scale": [1.0, 1.1]
  }
}
```

| キー | 内容 |
|---|---|
| `observation_noise` | モデルの入力に足す雑音の標準偏差。数値 1 個か、入力ごとのリスト |
| `command_delay` | 出力が届くまでの遅れ（`envs.act()` の回数） |
| `response_gain` | 速度指令に掛ける倍率 |
| `deadband` | 歩き出す指令の大きさに掛ける倍率 |
| `push` | 横から押される速さ m/s と平均間隔 s |
| `odometry_scale` | odom の移動量に掛ける倍率。robotd SIM のオドメトリは、歩くと実際より約 1.1 倍に読みます |

train.py から `run.randomize(...)` や `run.envs(randomize=...)` で指定することもできます。サンプルの `evaluate()` は、ばらつきのないダックと、上の設定と同じ乱れのあるダック（`STRESS`）の両方で成績を出します。

## 6　成功の判定（コマンドごとの違い）

「目標に着いた」の判定は、コマンドによって違います。どれも目標から 0.25 m 以内を「着いた」とみなしますが、いつ測るかが違います。数字を比べるときは、同じ判定どうしで比べてください。

| コマンド | 成功の条件 | なぜその条件か |
|---|---|---|
| `duck train`（`--example goal` のサンプル） | 試行（最長 45 秒）の終わりに、転ばずに目標から 0.25 m 以内で止まっている（train.py の `SUCCESS`） | 学習では多くの目標を同時に試すので、終わりの位置だけで手早く比べる |
| `duck train`（`--algorithm ppo` のプロジェクト） | 開始から 3.2 秒（32 ステップ）後に、転ばずに目標から 0.25 m 以内（task.py の `RADIUS`、`STEPS`） | PPO は短い試行を何度も繰り返して学ぶので、試行を短くしている。止まる動作は確かめない |
| `duck sim アプリ --x X --y Y` | 実行の終わり（`--seconds`、既定 60 秒）に、一度も転ばずに目標から 0.25 m 以内。`--until-reached` を付けると、0.25 m 以内に HOLD 秒とどまった時点で合格にして早く終える | 自分のアプリを 1 つの目標で確かめる試験。最後に止まっている位置を見る |
| `duck evaluate`、`duck play` | 目標から 0.25 m 以内に 1 秒続けてとどまる（`--until-reached 1` と同じ） | 学習結果のアプリを、通り過ぎただけでは合格にしない条件で確かめる |

学習中の成功率（多くの目標の平均）と、`duck sim`・`duck evaluate` の 1 回の結果は別のものです。学習の成功率が高くても、必ず `duck sim` か `duck evaluate` で確かめてください。

## 7　学習名のまま SIM で確かめる（verify、evaluate、play、review）

学習が終わったら、学習名を指定する次のコマンドで、アプリにしたときの動きを確かめられます。C++ アプリは自動で作られます。名前は学習名に `-app` を付けたもの（`mygoal` なら `mygoal-app`）で、学習名は 45 文字までです。同じ名前のアプリがすでにあるときは、学習名とモデル（ONNX）の SHA-256 を照合し、別のモデルから作ったアプリなら上書きせずに止まります。冒頭の 5 行で作った `mygoalapp` とは別のアプリになります。

```bash
duck verify mygoal --sim
duck evaluate mygoal
duck play mygoal --x 0.8 --y 0
duck review mygoal
```

| コマンド | すること |
|---|---|
| `duck verify 学習名 --sim` | アプリを PC 用にビルドし、C のモデルの自己試験（`--self-test`）を ctest で実行して、学習時の PyTorch の出力と C の出力が一致するかを確かめます。`--sim` は必ず付けます（機体の上での照合はできません） |
| `duck evaluate 学習名` | 選んだ SIM で、目標まで歩く試験を 1 回行います。画面は開きません。既定の目標は前方 0.8 m、上限は立ち上がりを含めて 30 秒で、`--x`、`--y`、`--seconds` で変えられます |
| `duck play 学習名` | evaluate と同じ試験を、Lichtblick でライブ表示しながら行います。画面が要らないときは `--no-live` を付けます |
| `duck review 学習名` | 学習時の評価（manifest.json の `evaluation`）と、verify、evaluate、play の記録（`workspace/microduck/results/evaluation/学習名/`）を表示します。`--json` を付けると JSON で表示します |

evaluate と play の合格条件は、転倒せず、目標から 0.25 m 以内に 1 秒続けてとどまることです（6 章の表）。距離は各 SIM の真値（SIM の中の本当の位置）で判定します。物理エンジンは `--engine`、保存した `sim.engine`、学習時のエンジンの順で選びます。記録した MCAP は [07](07-review.md) の手順で再生できます。

### duck workflow で学習から評価までを一度に行う

`duck workflow 学習名` は、学習用プロジェクトの作成、学習、`verify --sim`、`evaluate`、`review` を順に実行します。実機は使いません。既定は PPO のプロジェクト（`--algorithm ppo`）で、MuJoCo で学習します。

```bash
duck workflow mywalk --iterations 4
duck workflow mywalk --dry-run      # 実行するコマンドを表示するだけ
```

| 指定 | 内容 |
|---|---|
| `--algorithm ppo\|sac\|bc\|cem` | 学習の方法。既定は `ppo`。`cem` は `--example goal` のサンプルと同じ交差エントロピー法、`bc` は `--teacher 教師の学習名` が必要 |
| `--engine mujoco\|isaac` | 学習と評価に使う SIM。既定は MuJoCo。Isaac は `ACCEPT_EULA=Y duck workflow … --engine isaac` のときだけ |
| `--iterations N`、`--parallel N`、`--device`、`--seed`、`--model compact\|wide` | 学習の設定（`duck train` と同じ） |
| `--until train\|verify\|evaluate\|review` | どの工程まで行うか。既定は `review` |
| `--x`、`--y`、`--seconds`、`--live` | `evaluate` の目標と時間（既定 0.8 m、0 m、30 秒）とライブ表示 |
| `--resume` | 同じ名前のプロジェクトを続けて使う。学習済みなら、保存した学習結果とソースのハッシュを照合して学習を省く |

同じ名前のプロジェクトがあると止まります（別の名前にするか `--resume`）。`evaluate` が不合格のときも `review` は表示し、終了コードは 0 以外になります。結果は 7 章の `duck review 学習名` で、あとから何度でも見られます。S1 の `s1 workflow` とは工程の名前が違います（S1 は `--until train|evaluate|export|sim`）。

`duck build 学習名 --sim` はアプリを作って PC 用にビルドするだけ、`duck deploy 学習名 --sim` はさらに SIM の常駐アプリとして停止状態で登録します。登録したアプリ（`学習名-app`）の起動と管理は [05 の 2 章](05-sil.md#2常駐アプリとして-sim-で動かす) と同じです。**`duck deploy` で `--sim` を省くと、選んだ実機に配って停止状態で登録します。** アプリに自分で名前を付けるときは [04](04-application.md) の手順を使います。

## 8　うまくいかないときは

| 起きること | 原因 | すること |
|---|---|---|
| 目標の 20〜30 cm 手前で止まったまま動かない | 前進の指令が、歩き出せる速さ（約 0.17 m/s）より小さい | モデルの前進の指令を「0」か「0.20 m/s 以上」のどちらかにする（サンプルの model.py の `WAKE`） |
| その場で回れず、後ろの目標に向かえない | 純正の歩行ポリシーは、前進しながらでないと向きを変えられない | 旋回は前進と同時に指令する。後ろの目標も tasks() の課題に入れて学習する |
| 横や後ろの近い目標の周りを回り続ける | 歩きながら回れる円には最小の半径（約 0.3〜0.5 m）があり、目標がその内側にある | 近い目標では遅く歩き、頭を正面にする報酬にする（3 章の説明とサンプルの train.py） |
| `duck sim` で、遠い目標の手前で止まる | robotd SIM のオドメトリは、歩いた距離を約 1.1 倍長く読む | training.json の `randomize` に `"odometry_scale": [1.0, 1.1]` を入れて学習する（サンプルは入っている）。[04 の測定値](04-application.md#robotd-sim-で測った値) で目標ごとの誤差を確かめる |
| MuJoCo を GPU で動かすと、メモリ不足で止まる | 並列数（`parallel`）が GPU のメモリに対して多すぎる | `duck train 名前 --parallel 384` のように数を減らすか、`--device cpu` にする |
| surrogate を `--device gpu` にしても速くならない | 数百匹では、GPU を呼び出す手間のほうが計算より大きい | `device` は `auto` のままにする（surrogate は 8192 匹以上のときだけ GPU を使う） |
| 学習の成功率は高いのに、`duck sim` では着かない | surrogate は物理ではなく、学習用 SIM と robotd SIM にも差がある | MuJoCo で仕上げてから試す。training.json の `randomize` でばらつきを入れて学習し直す（5 章） |

---

[次へ　03　Isaac Sim での学習](03-isaac.md)　｜　[04　学習結果から C++ アプリを作る](04-application.md)

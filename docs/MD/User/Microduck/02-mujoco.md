# 02　学習プロジェクトの作成と学習（Microduck）

この章では、Microduck のモデルを PyTorch で書き、学習用 SIM で学習します。進め方は [RoboMaster S1 の 02](../RoboMaster-S1/02-project.md) と同じです。ひな形を作り、`io.yaml` でモデルの入出力を決め、`duck project generate` でコードを生成し、model.py と train.py の USER CODE 区画に自分のコードを書いて、`duck train` で学習します。ここからの操作に、実機は要りません。

モデルが出すのは、duck_bridge に送る指令（前後の速度、旋回の速度、頭、口）です。関節を直接動かすモデルではありません。関節は、純正の歩行ポリシー（velstand.onnx）が robotd の中で動かします。モデルが読む値も、duck_bridge のトピック（`/microduck/odom` など）から `io.yaml` で選びます。

コマンドは、ホスト PC の端末（リポジトリ直下）、ブラウザの KDE の端末、[接続済みの VS Code](../../../../dev-env/VSCode-WSL.md) の統合ターミナルのどれからでも実行できます。VS Code の開発コンテナは KDE と同じ desktop コンテナで、`duck train` はそこから学習用の別のコンテナを Docker で起動します。

## 実機なしで一度通して試す

[01](01-drive.md) のセットアップを終えたら、次の 4 行を順に実行します。最後の行の前に、ブラウザで KDE を開いておいてください。

```bash
duck project new mygoal --training --example goal
duck train mygoal
duck project new mygoalapp --from mygoal
duck sim mygoalapp --x 1.0 --y 0.5 --live
```

`--example goal` は、床の目標点まで歩いて止まり、歩いている間は頭を目標へ向けるモデルのサンプル一式（入出力、モデル、報酬、学習の方法）を入れた学習用プロジェクトを作ります。2 行目で学習し、3 行目で学習結果から C++ アプリ（LWRCL のノード）を作り、4 行目で robotd SIM に duck_bridge とアプリをつないで動かします。3 行目と 4 行目は [04](04-application.md) で説明します。

同じ名前でもう一度学習しようとすると、結果を守るために失敗します。同じ名前での新規作成は、自分のコードを残して自動生成の部分だけを作り直します。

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

**自動生成の部分と自分のコードの区別**　S1 と同じ決まりです。生成されるファイルには、`# USER CODE BEGIN 区画名` と `# USER CODE END 区画名`（C++ では `//`）で挟まれた区画があります。自分のコードは区画の中にだけ書きます。`duck project generate` を実行すると、区画の中はそのまま残り、区画の外は io.yaml から作り直されます。

学習用プロジェクトは `workspace/microduck/training/名前/`、学習結果は `workspace/microduck/results/training/名前/` にできます。名前は英小文字で始め、英小文字、数字、ハイフン、下線だけを使います。

**以前の形式**　以前の SDK で作った学習パッケージ（`control.hpp` と `weights.hpp` を使う前方目標の学習）も、そのまま `duck train` と `duck learn build` で使えます。新しく作るときは `duck train 名前 --legacy-package` です。以前の形式の学習と Isaac Lab での学習は [03](03-isaac.md) にあります。新しく始めるときは、この章の `duck project new 名前 --training` を使ってください。

## 2　ひな形を作り、モデルの入出力を決める

```bash
duck project new mygoal2 --training
```

```text
workspace/microduck/training/mygoal2/
├── io.yaml          使う信号と、モデルの入出力（信号は全部コメントになっている）
├── training.json    学習の設定
└── project.json     種類の記録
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
| `timers` | 最初の行の周期でアプリがモデルを呼びます。train.py の `DT` と同じ周期にしてください |

学習用 SIM で使える信号は次のとおりです。それ以外の入力（目標点 `target` など）は、train.py から `envs.set()` で与えます。

| 向き | 信号 | 学習用 SIM での扱い |
|---|---|---|
| 入力 | `odom` | duck_bridge のオドメトリ。位置 m、向き、機体座標の速度 |
| 入力 | `pose` | 胴体の位置と姿勢 |
| 入力 | `imu` | 角速度 rad/s |
| 入力 | `joints` | 関節角。`position.7` が頭のヨー |
| 入力 | `applied` | robotd が実際に適用した速度 |
| 出力 | `velocity` | 前後 `linear.x`、左右 `linear.y`、旋回 `angular.z`。duck_bridge と同じく ±0.4 m/s、±0.3 m/s、±1.0 rad/s に制限し、0.3 秒届かないと止まります |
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

`compute` に書いた計算が、そのままロボットで動きます。学習後、SDK がモデルを ONNX に書き出し、アプリを作るときに onnx2c が C のコードへ変換します。テンソルの値による `if` は使えないので、分岐は `torch.where` で書きます。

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
| `envs.act(y)` | モデルの出力 `y` を duck_bridge と同じ制限で送る |
| `envs.step(dt)` | 全部のダックを `dt` 秒進める（20 ms の整数倍） |
| `envs.x`、`envs.y`、`envs.yaw`、`envs.vx`、`envs.wz`、`envs.fallen`、`envs.head_yaw`、`envs.mouth` | 真の位置と向き、速度、転倒、頭のヨー、口。報酬に使います |

### 学習用 SIM（engine）

| engine | 中身 | 向いている使い方 |
|---|---|---|
| `mujoco` | MuJoCo の 2 足の物理と純正の歩行ポリシー。GPU を使うときは mujoco_warp で全部のダックをまとめて計算し、CPU では MuJoCo の `rollout` でダックを CPU のスレッドに分けて計算 | 仕上げと評価。転倒も起こります |
| `surrogate` | robotd SIM の速度応答に合わせた近似モデル。**物理シミュレーションではありません**。点の位置と向きが、指令に対して測定どおりの遅れ、不感帯、ずれで動きます。転倒は起こりません | 最初の探索。速いので候補を多く試せます |

surrogate は、robotd SIM に速度指令を 42 通り送って測った応答に合わせてあります。合わせた後の誤差は、10 秒間の位置の RMS 誤差が平均 0.054 m、終了時の位置の誤差が最大 0.404 m、終了時の向きの誤差が平均 0.073 rad です（`sdk/sim/learning/microduck/surrogate.json`）。最大の誤差は、旋回と前進を同時に強く指令したときに出ます。surrogate だけで学習したモデルも、必ず MuJoCo か robotd SIM で確かめてください。

Isaac Lab は、この形式の学習では使えません。`--engine isaac` を指定すると、以前の形式の学習（[03](03-isaac.md)）と `duck stock`（[08](08-stock.md)）を案内して終了します。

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
| `engine` | `mujoco`、`surrogate` | `duck train 名前 --engine surrogate` |
| `device` | `auto`、`cpu`、`gpu` | `duck train 名前 --device cpu`。`auto` は、NVIDIA GPU が使えて MuJoCo の並列数が 128 以上、または surrogate の並列数が 4096 以上のとき GPU を使います（4096 匹未満の surrogate は、そのときも CPU で計算します） |
| `parallel` | 1〜8192 | `duck train 名前 --parallel 768`。`run.envs()` で作るダックの数 |
| `seed` | 0 以上の整数 | `duck train 名前 --seed 1` |
| `pass` | 合格の条件（任意） | `{"min": {"success_rate": 0.9}}`。満たさない学習結果は `.failed-日時` を付けた名前に移され、アプリは作れません |
| `randomize` | ばらつき（任意） | 下の「ばらつきを入れて学習する」 |

優先順位は、コマンドの指定、`duck config`、training.json の順です。いつも同じ装置を使うなら、`duck config set train.device gpu`、`duck config set train.parallel 768` のように保存できます（`duck config reset train.device` で元に戻ります）。`gpu` を指定しても GPU が使えない環境では CPU で学習し、manifest.json の `device` と `device_reason` にその理由が残ります。

S1 の training.json にある `physics_generations`（`s1 train --physics-generations`、`s1 config set train.physics_generations`、train.py の `run.physics_generations`）は、Microduck にはありません。S1 の学習は、平面シミュレーターで学習したあと、物理シミュレーターで `physics_generations` 回仕上げる 2 段の流れで、その回数を SDK の設定で変えられます。Microduck では、どの学習用 SIM で何世代学習するかを train.py の区画 `train` に自分で書きます。ひな形は surrogate で 20 世代のあと MuJoCo で 3 世代、`--example goal` のサンプルは surrogate で 25 世代のあと MuJoCo で 4 世代です（`run.engine` が `surrogate` のときは MuJoCo の世代を飛ばします）。回数を変えるときは train.py の `search(...)` の `generations` を書き換えます。S1 の `s1 train --engine planar`（平面シミュレーターだけで学習）にあたるのは、`duck train 名前 --engine surrogate` です。

### 学習する

冒頭の 4 行で学習を終えた場合は、次のコマンドを飛ばして結果を確認します。自分でモデルを書いた場合は、`mygoal` をそのプロジェクト名（この章の例では `mygoal2`）に置き換えます。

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

学習が止まったときの表示は、S1 の `s1 train` と同じです。

| 表示 | 意味と直し方 |
|---|---|
| 「mygoal というプロジェクトはありません。duck project list で名前を確認してください。…」 | 名前の打ち間違いです。ない名前で学習が始まることはありません。新しく学習するときは `duck project new 名前 --training` で作ってから `duck train 名前` |
| 自分のコードの Traceback のあとに「train.py の N 行目（自分のコード）でエラーになりました: …」 | train.py か model.py の誤りです。表示された行を直して、もう一度 `duck train mygoal` を実行します。結果は残らないので、同じ名前で実行できます |
| 「Docker デーモンに接続できません（…）」 | Docker が動いていないか、`DOCKER_HOST` が違います。`systemctl status docker` で確かめます |
| 「学習イメージ robot-dev-microduck:cuda12.9 がありません。先に duck stock setup を実行してください」 | 学習用のイメージがまだありません。`duck stock setup` で作ります |
| 「中断しました」 | Ctrl+C で止めました（終了コード 130）。学習のコンテナも止まり、途中の結果は残りません |

### この PC で測った値

NVIDIA RTX A2000 Laptop GPU（8 GB）と Intel Core i7-14700K の PC で、サンプルを学習したときの値です。GPU は画面の転送と共有しているので、時間は目安です。

既定の `mujoco` と `device: auto` で、各 seed を 1 回ずつ学習しました。学習後、MuJoCo で通常の条件と乱れのある条件を各 64 回試しました。どちらの条件でも転倒はありませんでした。

| seed | 学習時間 | surrogate（CPU、env-steps/s） | MuJoCo（GPU、env-steps/s） | 通常の成功数 | 乱れありの成功数 |
|---|---:|---:|---:|---:|---:|
| 43（既定） | 239.2 秒 | 3,182,238 | 36,006 | 59 / 64 | 58 / 64 |
| 1 | 230.4 秒 | 3,566,926 | 35,752 | 64 / 64 | 62 / 64 |
| 2 | 228.3 秒 | 3,433,093 | 37,250 | 60 / 64 | 60 / 64 |

surrogate の 25 世代には 21.6〜25.1 秒、MuJoCo の 4 世代には 181.6〜192.0 秒かかりました。サンプルの train.py は、surrogate の探索のダックの数を `16 候補 × 48 試行 = 768` と自分で決めて `run.envs('surrogate', 768)` を呼びます。training.json の `parallel`（384）と `--parallel` が決めるのは、MuJoCo で仕上げる `run.envs()` のダックの数だけです。そのため metrics.jsonl では、surrogate の世代が `"parallel": 768`、MuJoCo の世代が `"parallel": 384` になります。768 匹の surrogate は CPU のほうが速く、GPU が速くなるのは 4096 匹以上です。

## 5　ばらつきを入れて学習する

学習用 SIM のダックは、何も指定しなければ毎回同じように動きます。実機や robotd SIM との違いに強くするには、training.json に `randomize` を書きます。`duck project new 名前 --training` で作った training.json には何も入りません。`--example goal` のサンプルの training.json には、robotd SIM のオドメトリに合わせた次の 1 項目が入っています（理由と効果は 6 の表と [04](04-application.md) の測定値）。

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

## 6　うまくいかなかった点と直し方

| 起きたこと | 原因 | 直し方 |
|---|---|---|
| 目標の 20〜30 cm 手前で止まったまま動かない | 前進の指令が不感帯（約 0.17 m/s）より小さい | 指令を 0 か 0.20 m/s 以上にする（サンプルの `WAKE`） |
| その場で回らず、後ろの目標に向かえない | 純正の歩行ポリシーは前進しながらでないと向きを変えられない | 旋回は前進と同時に指令し、真後ろの目標も学習の課題に入れる |
| 学習を始めた直後、ダックが座ったまま動かない | 試行の開始時にまだ立ち上がっていなかった | `envs.reset()` は立った姿勢から始めるようにした |
| 左右で曲がり方の違いが surrogate に出ない | 左旋回と右旋回で同じ係数を使っていた | 左右別に合わせた（`yaw_left`、`yaw_right`） |
| MuJoCo を GPU で動かすと、メモリが足りずに止まる | mujoco_warp の既定では、接触と拘束の領域を大きく確保する | 1 匹あたり接触 24、拘束 128 に絞った（2048 匹で動作を確認） |
| C のコードがビルドできない | 重みの 0 を `0f` と書き出していた | `0.000000000e+00f` の形で書き出すように直した |
| 目標の手前で止まる | robotd SIM では odom が移動量を約 1.1 倍に読む | サンプルでは学習時に `odometry_scale` を変え、モデル内で位置を補正する。[04 の測定値](04-application.md#robotd-sim-で測った値)で目標ごとの誤差を確認できる |
| surrogate を GPU で学習すると CPU より遅い | 768 匹では GPU の呼び出しの手間が計算より大きい | `device: auto` では、surrogate は 4096 匹以上のときだけ GPU を使う |

---

[次へ　03　Isaac Sim での学習（以前の形式）](03-isaac.md)　｜　[04　学習結果から C++ アプリを作る](04-application.md)

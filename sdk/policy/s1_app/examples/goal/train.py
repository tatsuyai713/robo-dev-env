"""学習の方法を書くファイル。課題、報酬、重みの探し方をここで決めます。

用語
  観測      モデルの入力 x。x = envs.observe() で読みます（io.yaml の model.inputs の順）
  行動      モデルの出力 y。envs.act(y) で機体に与えます（io.yaml の model.outputs の順）
  報酬      1 ステップごとの「よさ」の点数。reward() に自分で書きます。合計が大きいモデルほど良いモデルです
  試行（エピソード）  車体を開始位置に置き（envs.reset）、時間切れか壁に当たるまで動かす 1 回分
  合格基準  training.json の pass。evaluate() が返す値の下限と上限で、満たさないと s1 train がエラーで終わります
このひな形の search() は交差エントロピー法です。重みを少しずつ変えた候補を試し、成績が上位の候補を残します
（勾配は使いません）。目標点へ向かう課題なら、強化学習の PPO を使うサンプルを
s1 project new NAME --training --algorithm ppo で作れます。

s1 train NAME が train(run) を呼びます。train(run) は学習した Model（model.py）を返します。
SDK はそれを model.onnx に書き出して保存します。
evaluate(model, run) を書くと、戻り値（dict）が manifest.json の evaluation に記録されます。
  run.envs()            選んだ物理シミュレーター（training.json の engine）の車体を、並列数ぶん同時に進める環境
  run.envs('planar')    軽い平面シミュレーターの環境。速いので最初の学習に向きます
  run.parallel          並列数（training.json の parallel、または s1 train --parallel N）
  run.device            'cpu' か 'gpu'。実際に使う装置（device が auto のときは SDK が速いほうを選び、gpu でも GPU が使えない環境では 'cpu'）
  run.torch_device      モデルを置く torch.device。Model().to(run.torch_device) のように使います
  run.seed              乱数の初期値
  run.physics_generations  training.json の値。物理シミュレーターで学習する世代数に使います
  run.log(...)          metrics.jsonl に 1 行記録
  run.randomize(...)    観測ノイズ、指令の遅れ、摩擦、質量、駆動力のばらつきを与える（既定はなし。training.json の randomize でも指定可）
  run.envs(tensors=True)  値を numpy の代わりに run.torch_device 上の torch.Tensor で受け渡す環境
envs の使い方。値はどれも、車体ごとに 1 行の配列です（envs.count 行）
  envs.count            車体の数
  envs.reset(x, y, yaw) 試行を始める位置 m と向き rad。数値 1 個か、長さ envs.count の配列
  envs.set('target', x=..., y=...)  学習用 SIM が作らない入力（pose、imu、joints 以外）を与える
  envs.observe()        モデルの入力 x。形 (envs.count, 入力数)（numpy の float32。io.yaml の model.inputs の順）
  envs.act(y)           モデルの出力 y（形 (envs.count, 出力数)）を機体に与える
  envs.step(dt)         全部の車体を dt 秒進める
  envs.stop()           停止指令
  envs.x、envs.y、envs.yaw  車体の位置 m と向き rad（長さ envs.count の配列）。報酬に使えます
  envs.contact          このステップで壁に当たった車体が True の配列
  envs.gimbal_yaw、envs.gimbal_pitch  ジンバルの角度 rad（車体に対して。左と下が正）。出力に gimbal があるとき動きます
  envs.led              LED の色。形 (envs.count, 3) の r、g、b（0〜1）。出力に led_color があるとき変わります
車体を 1 台だけ動かす run.env() もあります（env.reset、env.observe、env.act、env.step、env.sim.x など。値は 1 台ぶん）。

自分で書く区画
  definitions  import、課題、報酬、重みの探し方などの関数
  train        train(run) の中身。学習した Model を返す
  evaluate     evaluate(model, run) の中身。成績の dict を返す（記録しないなら None）

「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
"""
import numpy as np
import torch

from model import Model

# USER CODE BEGIN definitions
# サンプル: 目標点へ行く課題。平面シミュレーターで探索し、物理シミュレーターで仕上げます。
from model import TOLERANCE

DT = 0.25        # 学習でモデルを呼ぶ間隔 s。アプリでモデルを呼ぶ周期は io.yaml の timers（このサンプルは
                 # control: 50 で 0.05 s）です。このモデルは今の位置だけから速度を決めるので、学習を速くするために
                 # 長めの間隔で学習し、評価（trials）は 0.1 s で確かめます。前回の値を使う課題では周期と同じにします
DURATION = 16.0  # 1 試行の最長時間 s
EVALUATION_ENGINE = None  # 評価に使うシミュレーター。None は学習したもの（training.json の engine）、'planar' は平面
# 評価のもう 1 つの条件: 滑り、力不足、重さ、遅れ、雑音のある機体（training.json の randomize と同じ書き方）
STRESS = dict(observation_noise=0.02, action_delay=[0, 3], friction=[0.3, 1.0], mass=[0.8, 1.5], drive_force=[0.3, 1.0])
torch.set_num_threads(1)  # 小さなモデルは 1 スレッドのほうが速い


def tasks(rng, count):
    """count 台ぶんの試行の条件を作ります。目標の方角は、偏らないように等間隔にします。"""
    x, y = rng.uniform(-0.8, 0.8, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    r = rng.uniform(0.15, 0.85, count)
    angle = yaw + rng.uniform(-np.pi, np.pi) + np.arange(count)*2*np.pi/count
    return dict(x=x, y=y, yaw=yaw, goal_x=x + r*np.cos(angle), goal_y=y + r*np.sin(angle))


def infer(model, x):
    """入力 x（形 (車体の数, 入力数) の numpy）をモデルに通し、出力 y（形 (車体の数, 出力数) の numpy）を返します。"""
    with torch.no_grad():
        device = next(model.parameters()).device  # モデルが置かれている装置（CPU か GPU）
        return model(torch.from_numpy(x).to(device)).cpu().numpy()


def episodes(model, envs, task, dt=DT):
    """全部の車体で同時に 1 試行ずつ走らせ、車体ごとの成績（長さ envs.count の配列）を返します。score が報酬の合計です。"""
    envs.reset(task['x'], task['y'], task['yaw'])
    envs.set('target', x=task['goal_x'], y=task['goal_y'])  # 目標点は学習用 SIM が作らない入力
    start = distance = np.hypot(task['goal_x'] - envs.x, task['goal_y'] - envs.y)
    score = np.zeros(envs.count)
    seconds = np.zeros(envs.count)
    contact = np.zeros(envs.count, dtype=bool)
    active = np.ones(envs.count, dtype=bool)  # まだ試行が続いている車体
    for _ in range(round(DURATION/dt)):
        y = infer(model, envs.observe())
        y[~active] = 0.  # 試行が終わった車体は止めておく
        envs.act(y)
        envs.step(dt)
        previous, distance = distance, np.hypot(task['goal_x'] - envs.x, task['goal_y'] - envs.y)
        hit, reached = envs.contact & active, (distance <= TOLERANCE) & active
        # 報酬: 近づいた分を加点し、時間がかかるほど少し減点。壁に当たれば減点、着けば加点
        step = (previous - distance)/start - dt*(distance/start + 0.05)/DURATION
        score += active*(step + np.where(hit, -2.0, np.where(reached, 1.0, 0.)))
        seconds += active*dt
        contact |= hit
        active &= ~(hit | reached)
        if not active.any():
            break
    envs.stop()
    return dict(score=score, distance=distance, seconds=seconds, contact=contact,
                success=(distance <= TOLERANCE) & ~contact)


def search(run, model, envs, generations, population, sigma, rng):
    """交差エントロピー法。重みを少しずつ変えた候補を試し、成績が上位の候補の平均とばらつきから次の世代を作ります。
    候補 1 つにつき、envs.count 台の車体で、条件の違う試行を同時に走らせて平均を取ります。
    終わると、model の重みは一番よかった候補になっています。"""
    parameters = list(model.parameters())

    def scores(candidates, conditions):
        result = []
        for candidate in candidates:
            torch.nn.utils.vector_to_parameters(torch.from_numpy(candidate).to(parameters[0].device), parameters)  # 候補の重みをモデルに入れる
            result.append(episodes(model, envs, conditions)['score'].mean())
        return np.array(result)

    champion = torch.nn.utils.parameters_to_vector(parameters).detach().cpu().numpy().copy()
    mean = champion.astype(np.float64)
    sigma = np.full(len(mean), sigma)
    validation = tasks(np.random.default_rng(run.seed + 1), envs.count)
    best = float(scores(champion[None], validation)[0])
    for generation in range(generations):
        conditions = tasks(rng, envs.count)  # どの候補も同じ条件で比べる
        candidates = rng.normal(mean, sigma, (population, len(mean))).astype(np.float32)
        candidates[0] = mean
        score = scores(candidates, conditions)
        elite = candidates[score.argsort()[-max(2, population//5):]]
        mean = 0.2*mean + 0.8*elite.mean(axis=0)
        sigma = np.maximum(0.02, 0.4*sigma + 0.6*elite.std(axis=0))
        # 毎世代ちがう課題で比べるので、固定の検証課題で一番よかった重みを残す
        finalists = np.stack((elite[-1], mean.astype(np.float32)))
        for candidate, value in zip(finalists, scores(finalists, validation)):
            if value > best:
                best, champion = float(value), candidate.copy()
        run.log(generation=generation + 1, engine=envs.engine, parallel=envs.count,
                batch_return=float(score.mean()), best_validation=best)
    torch.nn.utils.vector_to_parameters(torch.from_numpy(champion).to(parameters[0].device), parameters)


def trials(model, run, engine, randomize):
    """評価用の試行を 64 回、64 台で同時に。randomize=False はばらつきのない機体、STRESS は乱れのある機体です。"""
    envs = run.envs(engine, 64, randomize=randomize)
    return episodes(model, envs, tasks(np.random.default_rng(20261214), 64), dt=0.1)
# USER CODE END definitions


def train(run):
    """学習して、学習済みの Model を返します。s1 train が呼びます。"""
    # USER CODE BEGIN train
    torch.manual_seed(run.seed)  # 同じ seed なら最初の重みも同じ（学習をやり直しても同じ結果）
    model = Model().to(run.torch_device)  # device が gpu のときは GPU に置く
    search(run, model, run.envs('planar'), generations=20, population=24, sigma=0.65,
           rng=np.random.default_rng(run.seed))
    if run.engine != 'planar':  # 物理シミュレーターで仕上げる
        search(run, model, run.envs(), run.physics_generations, population=8, sigma=0.12,
               rng=np.random.default_rng(run.seed + 2))
    return model
    # USER CODE END train


def evaluate(model, run):
    """学習後の成績を dict で返します。manifest.json の evaluation に記録されます。"""
    # USER CODE BEGIN evaluate
    engine = EVALUATION_ENGINE or run.engine
    nominal = trials(model, run, engine, randomize=False)  # ばらつきのない機体
    stress = trials(model, run, engine, randomize=STRESS)   # 滑り、遅れ、雑音のある機体
    return dict(engine=engine, episodes=64, successes=int(nominal['success'].sum()),
                contacts=int(nominal['contact'].sum()), mean_distance=float(nominal['distance'].mean()),
                mean_seconds=float(nominal['seconds'].mean()), stress_successes=int(stress['success'].sum()),
                stress_contacts=int(stress['contact'].sum()), stress_mean_seconds=float(stress['seconds'].mean()))
    # USER CODE END evaluate

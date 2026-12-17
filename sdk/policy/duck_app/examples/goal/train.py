"""学習の方法を書くファイル。課題、報酬、重みの探し方をここで決めます。

duck train NAME が train(run) を呼びます。train(run) は学習した Model（model.py）を返します。
SDK はそれを model.onnx に書き出して保存します。
evaluate(model, run) を書くと、戻り値（dict）が manifest.json の evaluation に記録されます。
  run.envs()              選んだシミュレーター（training.json の engine）のダックを、並列数ぶん同時に進める環境
  run.envs('surrogate')   robotd SIM の速度応答に合わせた軽いモデル（物理ではない）。速いので最初の学習に向きます
  run.envs('mujoco')      MuJoCo の 2 足の物理と純正の歩行ポリシー。GPU があれば GPU でまとめて計算
  run.parallel            並列数（training.json の parallel、または duck train --parallel N）
  run.device              'cpu' か 'gpu'。実際に使う装置（gpu を指定しても GPU が使えない環境では 'cpu'）
  run.torch_device        GPU で計算するときの torch.device。大きなモデルを Model().to(run.torch_device) のように置くとき
  run.seed                乱数の初期値
  run.log(...)            metrics.jsonl に 1 行記録
envs の使い方。値はどれも、ダックごとに 1 行の配列です（envs.count 行）
  envs.reset(x, y, yaw)   立った姿勢で試行を始める位置 m と向き rad。数値 1 個か、長さ envs.count の配列
  envs.set('target', x=..., y=...)  学習用 SIM が作らない入力（odom、pose、imu、joints、applied 以外）を与える
  envs.observe()          モデルの入力 x。形 (envs.count, 入力数)（numpy の float32。io.yaml の model.inputs の順）
  envs.act(y)             モデルの出力 y（形 (envs.count, 出力数)）を duck_bridge 経由で送る（0.3 秒以上送らないと止まる）
  envs.step(dt)           全部のダックを dt 秒進める（robotd の 20 ms 周期の整数倍）
  envs.stop()             停止（速度 0）
  envs.x、envs.y、envs.yaw  真の位置 m と向き rad。報酬に使えます
  envs.vx、envs.wz        前後の速度 m/s とヨー角速度 rad/s
  envs.fallen             転んだダックが True の配列（surrogate では転びません）
  envs.head_yaw           頭のヨー角 rad（関節の実際の角度）
  envs.mouth              送った口の開き 0〜1

自分で書く区画
  definitions  import、課題、報酬、重みの探し方などの関数
  train        train(run) の中身。学習した Model を返す
  evaluate     evaluate(model, run) の中身。成績の dict を返す（記録しないなら None）

「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
duck project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
"""
import numpy as np
import torch

from model import Model

# USER CODE BEGIN definitions
# サンプル: 床の目標点まで歩いて止まる課題。軽い surrogate で探索し、MuJoCo の物理（GPU）で仕上げます。
# 候補（重みの組）を全部同時に試します。ダックを候補の数に分け、候補ごとに別の重みでモデルを呼びます。
from model import STOP

DT = 0.1          # モデルを呼ぶ間隔 s（io.yaml の timers と同じ 100 ms）
DURATION = 45.0   # 1 試行の最長時間 s
SUCCESS = 0.25    # 試行の終わりに目標からこの距離 m 以内で止まっていれば成功
TRIALS = 48       # 候補 1 つあたりの試行（ダック）の数
EVALUATION = 64   # evaluate() の試行の数
# 評価のもう 1 つの条件: 雑音、遅れ、弱い・強い応答、ずれた不感帯、押されるダック、長めに読むオドメトリ
# （training.json の randomize と同じ書き方）
STRESS = dict(observation_noise=0.02, command_delay=[0, 2], response_gain=[0.85, 1.15], deadband=[0.9, 1.15],
              push=dict(speed=[0.05, 0.15], interval=8.0), odometry_scale=[1.0, 1.1])
torch.set_num_threads(1)  # 小さなモデルは 1 スレッドのほうが速い


def tasks(rng, count):
    """count 匹ぶんの試行の条件。目標の方角は、偏らないように等間隔にします（真後ろもあります）。
    半分は 0.6〜1.8 m 先、残りの半分は 0.35〜0.9 m 先の近い目標です。ダックはその場で回れず、回れる円の半径は
    遅く歩いて約 0.3 m、速く歩くと約 0.5 m です（右へ曲がりながら頭を右へ向けると、遅くても約 0.4 m）。
    横や後ろの近い目標には、遅く歩き、頭を正面にして小さく回らないと届きません。"""
    x, y = rng.uniform(-0.3, 0.3, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    r = np.where(np.arange(count) % 2 == 0, rng.uniform(0.6, 1.8, count), rng.uniform(0.35, 0.9, count))
    angle = yaw + rng.uniform(-np.pi, np.pi) + np.arange(count)*2*np.pi/count
    return dict(x=x, y=y, yaw=yaw, goal_x=x + r*np.cos(angle), goal_y=y + r*np.sin(angle))


def repeat(task, times):
    """同じ試行を times 回並べます（候補ごとに同じ条件で比べるため）。"""
    return {key: np.tile(value, times) for key, value in task.items()}


def load(model, weights):
    parameters = list(model.parameters())
    torch.nn.utils.vector_to_parameters(torch.from_numpy(weights).to(parameters[0].device), parameters)


def stacked(model, candidates):
    """候補の重み（形 (候補の数, 重みの数)）を、層の重みごとに形 (候補の数, ...) のテンソルに分けます。"""
    flat = torch.from_numpy(np.ascontiguousarray(candidates, dtype=np.float32))
    weights, offset = {}, 0
    for name, parameter in model.named_parameters():
        weights[name] = flat[:, offset:offset + parameter.numel()].reshape(len(flat), *parameter.shape)
        offset += parameter.numel()
    return weights


def infer(model, x, weights=None):
    """入力 x（形 (ダックの数, 入力数) の numpy）から出力 y を返します。weights（stacked() の戻り値）があれば、
    ダックを候補の数に等分し、候補ごとの重みで計算します。torch.func.vmap で全部の候補を 1 回で計算します。
    小さなモデルは CPU で計算します。入力も出力も numpy なので、GPU との往復がなくなり速くなります。"""
    with torch.no_grad():
        x = torch.from_numpy(x)
        if weights is None:
            return model(x).numpy()
        count = len(next(iter(weights.values())))
        y = torch.func.vmap(lambda w, xs: torch.func.functional_call(model, w, (xs,)))(
            weights, x.reshape(count, -1, x.shape[1]))
        return y.reshape(len(x), -1).numpy()


def episodes(model, envs, task, candidates=None):
    """全部のダックで同時に 1 試行ずつ歩かせ、ダックごとの成績を返します。score が報酬の合計です。
    candidates（形 (候補の数, 重みの数)）があれば、ダックを候補の数に等分して、候補ごとの重みで歩かせます。"""
    weights = None if candidates is None else stacked(model, candidates)
    envs.reset(task['x'], task['y'], task['yaw'])
    envs.set('target', x=task['goal_x'], y=task['goal_y'])  # 目標点は学習用 SIM が作らない入力
    start = distance = np.hypot(task['goal_x'] - envs.x, task['goal_y'] - envs.y)
    score = np.zeros(envs.count)
    seconds = np.full(envs.count, DURATION)  # 着いて止まった時刻
    fallen = np.zeros(envs.count, dtype=bool)
    look = np.zeros(envs.count)
    for step in range(round(DURATION/DT)):
        y = infer(model, envs.observe(), weights)
        envs.act(y)
        envs.step(DT)
        previous, distance = distance, np.hypot(task['goal_x'] - envs.x, task['goal_y'] - envs.y)
        fallen |= envs.fallen
        alive = ~fallen
        # 報酬: 近づいた分を加点。歩いている間は、頭が目標の方角を向いているほど加点
        score += alive*(previous - distance)/start
        # 頭の向き: 目標が前方 ±0.6 rad にあればその方角、横や後ろにあるあいだは正面（右へ曲がりながら頭を
        # 右へ向けると回れる円が大きくなり、右の近い目標に届かなくなる）
        bearing = np.arctan2(task['goal_y'] - envs.y, task['goal_x'] - envs.x) - envs.yaw
        bearing = np.arctan2(np.sin(bearing), np.cos(bearing))
        bearing = np.where(np.abs(bearing) <= 0.6, bearing, 0.0)
        walking = distance > STOP + 0.15
        look += alive*walking*np.abs(envs.head_yaw - bearing)*DT
        arrived = (distance < SUCCESS) & (np.abs(envs.vx) < 0.05) & alive
        seconds = np.where(arrived & (seconds == DURATION), (step + 1)*DT, seconds)
        if (arrived | fallen).all():
            break
    envs.stop()
    success = (distance < SUCCESS) & ~fallen
    # 試行の終わり: 成功なら加点（早いほど多く）、転べば減点、頭が目標を向いていなかった時間だけ少し減点
    score += np.where(success, 1.0 - 0.5*seconds/DURATION, 0.) - 2.0*fallen - 0.05*look
    return dict(score=score, distance=distance, seconds=seconds, fallen=fallen, success=success, look=look)


def search(run, model, envs, generations, population, sigma, rng):
    """交差エントロピー法。候補 population 個を同じ試行で同時に比べ、上位の平均とばらつきから次の世代を作ります。
    終わると、model の重みは固定の検証課題で一番よかった候補になっています。"""
    parameters = list(model.parameters())
    if envs.count % population:
        raise ValueError(f'ダックの数 {envs.count} を候補の数 {population} で割り切れません（training.json の parallel）')
    per = envs.count//population

    def scores(candidates, task):
        # 毎回 envs.count 匹すべてを歩かせます。候補が population より少ないときは、同じ候補をくり返して埋めます
        padded = np.resize(candidates, (population, candidates.shape[1]))
        result = episodes(model, envs, repeat(task, population), padded)['score']
        return result.reshape(population, per).mean(axis=1)[:len(candidates)]

    champion = torch.nn.utils.parameters_to_vector(parameters).detach().cpu().numpy().copy()
    mean = champion.astype(np.float64)
    sigma = np.full(len(mean), sigma)
    validation = tasks(np.random.default_rng(run.seed + 1), per)
    best = -np.inf
    for generation in range(generations):
        task = tasks(rng, per)  # どの候補も同じ条件で比べる
        candidates = rng.normal(mean, sigma, (population, len(mean))).astype(np.float32)
        candidates[0] = mean
        candidates[1] = champion
        score = scores(candidates, task)
        elite = candidates[score.argsort()[-max(2, population//5):]]
        mean = 0.2*mean + 0.8*elite.mean(axis=0)
        sigma = np.maximum(0.02, 0.4*sigma + 0.6*elite.std(axis=0))
        # 毎世代ちがう課題で比べるので、固定の検証課題で一番よかった重みを残す
        finalists = np.stack([elite[-1], mean.astype(np.float32)] + ([champion] if generation == 0 else []))
        for candidate, value in zip(finalists, scores(finalists, validation)):
            if value > best:
                best, champion = float(value), candidate.copy()
        run.log(generation=generation + 1, engine=envs.engine, parallel=envs.count,
                device='gpu' if envs.device.type == 'cuda' else 'cpu',
                batch_return=float(score.mean()), best_validation=best)
    load(model, champion)


def trials(model, run, engine, randomize):
    """評価用の試行を EVALUATION 回、同時に。randomize=False はばらつきなし、STRESS は乱れのあるダックです。"""
    envs = run.envs(engine, EVALUATION, randomize=randomize)
    return episodes(model, envs, tasks(np.random.default_rng(20261217), EVALUATION))
# USER CODE END definitions


def train(run):
    """学習して、学習済みの Model を返します。duck train が呼びます。"""
    # USER CODE BEGIN train
    torch.manual_seed(run.seed)  # 同じ seed なら最初の重みも同じ
    model = Model()  # 小さなモデルは CPU に置く（入力と出力は numpy。SIM が GPU でも、このほうが速い）
    population = 16
    search(run, model, run.envs('surrogate', population*TRIALS), generations=25, population=population, sigma=0.6,
           rng=np.random.default_rng(run.seed))
    if run.engine != 'surrogate':  # 物理（MuJoCo、純正の歩行ポリシー）で仕上げる
        # run.envs() は training.json の parallel 匹（duck train --parallel N）。8 候補で等分します
        search(run, model, run.envs(), generations=4, population=8, sigma=0.1, rng=np.random.default_rng(run.seed + 2))
    return model
    # USER CODE END train


def evaluate(model, run):
    """学習後の成績を dict で返します。manifest.json の evaluation に記録されます。"""
    # USER CODE BEGIN evaluate
    nominal = trials(model, run, run.engine, randomize=False)  # ばらつきのないダック
    stress = trials(model, run, run.engine, randomize=STRESS)   # 雑音、遅れ、応答のばらつき、押されるダック
    return dict(engine=run.engine, episodes=EVALUATION, success_rate=float(nominal['success'].mean()),
                successes=int(nominal['success'].sum()), falls=int(nominal['fallen'].sum()),
                mean_distance=float(nominal['distance'].mean()), mean_seconds=float(nominal['seconds'].mean()),
                stress_success_rate=float(stress['success'].mean()), stress_falls=int(stress['fallen'].sum()),
                stress_mean_distance=float(stress['distance'].mean()))
    # USER CODE END evaluate

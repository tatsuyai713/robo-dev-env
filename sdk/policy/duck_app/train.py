DT = 0.1         # モデルを呼ぶ間隔 s（推論アプリのタイマーと同じにする。duck_bridge は 0.3 s 指令がないと止める）
DURATION = 20.0  # 1 試行の最長時間 s
torch.set_num_threads(1)  # 小さなモデルは 1 スレッドのほうが速い


def tasks(rng, count):
    """count 匹ぶんの試行の条件を作ります。TODO 自分の課題に合わせる"""
    return dict(x=rng.uniform(-0.5, 0.5, count), y=rng.uniform(-0.5, 0.5, count),
                yaw=rng.uniform(-np.pi, np.pi, count))


def reward(envs, conditions):
    """1 ステップの報酬。ダックごとの値（長さ envs.count の配列）を返します。TODO 自分の課題に合わせる"""
    raise NotImplementedError('train.py の reward() に報酬を書いてください')


def infer(model, x):
    """入力 x（形 (ダックの数, 入力数) の numpy）をモデルに通し、出力 y（形 (ダックの数, 出力数) の numpy）を返します。"""
    with torch.no_grad():
        device = next(model.parameters()).device  # モデルが置かれている装置（CPU か GPU）
        return model(torch.from_numpy(x).to(device)).cpu().numpy()


def episodes(model, envs, conditions):
    """全部のダックで同時に 1 試行ずつ歩かせ、ダックごとの報酬の合計（長さ envs.count の配列）を返します。"""
    envs.reset(conditions['x'], conditions['y'], conditions['yaw'])
    total = np.zeros(envs.count)
    active = np.ones(envs.count, dtype=bool)  # まだ試行が続いているダック
    for _ in range(round(DURATION/DT)):
        # envs.set('target', x=..., y=...)  # 学習用 SIM が作らない入力はここで与える
        y = infer(model, envs.observe())
        y[~active] = 0.  # 試行が終わったダックは止めておく
        envs.act(y)
        envs.step(DT)
        total += reward(envs, conditions)*active
        active &= ~envs.fallen  # 転んだダックは、そこで試行を終える
        if not active.any():
            break
    envs.stop()
    return total


def search(run, model, envs, generations, population, sigma, rng):
    """交差エントロピー法。重みを少しずつ変えた候補を試し、成績が上位の候補の平均とばらつきから次の世代を作ります。
    候補 1 つにつき、envs.count 匹のダックで、条件の違う試行を同時に走らせて平均を取ります。
    終わると、model の重みは見つけた平均になっています。勾配を使う方法（PPO など）に書き換えてもかまいません。"""
    parameters = list(model.parameters())
    mean = torch.nn.utils.parameters_to_vector(parameters).detach().cpu().numpy().astype(np.float64)
    sigma = np.full(len(mean), sigma)
    for generation in range(generations):
        conditions = tasks(rng, envs.count)  # どの候補も同じ条件で比べる
        candidates = rng.normal(mean, sigma, (population, len(mean))).astype(np.float32)
        candidates[0] = mean
        scores = []
        for candidate in candidates:
            torch.nn.utils.vector_to_parameters(torch.from_numpy(candidate).to(parameters[0].device), parameters)
            scores.append(episodes(model, envs, conditions).mean())
        scores = np.array(scores)
        elite = candidates[scores.argsort()[-max(2, population//5):]]
        mean, sigma = elite.mean(axis=0), np.maximum(0.02, elite.std(axis=0))
        run.log(generation=generation+1, engine=envs.engine, parallel=envs.count, mean_score=float(scores.mean()),
                best_score=float(scores.max()))
    torch.nn.utils.vector_to_parameters(torch.from_numpy(mean.astype(np.float32)).to(parameters[0].device), parameters)

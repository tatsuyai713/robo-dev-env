DT = 0.1         # モデルを呼ぶ間隔 s（推論アプリのタイマーと同じにする。duck_bridge は 0.3 s 指令がないと止める）
DURATION = 20.0  # 1 試行の最長時間 s
TRIALS = 32      # 候補 1 つあたりの試行（ダック）の数
torch.set_num_threads(1)  # 小さなモデルは 1 スレッドのほうが速い


def tasks(rng, count):
    """count 匹ぶんの試行の条件を作ります。TODO 自分の課題に合わせる

    ここに何を書くか: 試行ごとに変えたい値を、長さ count の配列にして dict で返します。
    x、y、yaw（開始位置 m と向き rad）は必ず返します。episodes() が envs.reset() に渡します。
    目標点まで歩く課題にするときは、目標点も足します（例。開始位置から 0.5〜1.5 m 先の、いろいろな方角）:
        r = rng.uniform(0.5, 1.5, count)
        angle = rng.uniform(-np.pi, np.pi, count)
        return dict(x=x, y=y, yaw=yaw, goal_x=x + r*np.cos(angle), goal_y=y + r*np.sin(angle))
    目標点をモデルの入力にするには、io.yaml の inputs で target を選び、model.inputs に target.x と target.y を
    書いてから duck project generate を実行し、episodes() の envs.set('target', ...) の行のコメントを外します。"""
    x, y = rng.uniform(-0.5, 0.5, count), rng.uniform(-0.5, 0.5, count)
    yaw = rng.uniform(-np.pi, np.pi, count)
    return dict(x=x, y=y, yaw=yaw)


def reward(envs, conditions):
    """1 ステップの報酬。ダックごとの値（長さ envs.count の配列）を返します。TODO 自分の課題に合わせる

    ここに何を書くか: そのステップでの「よさ」を数値にします。大きいほど良いと判断されます。
    使える値: envs.x、envs.y、envs.yaw（真の位置と向き）、envs.vx、envs.wz（速度）、envs.fallen（転んだか）、
    conditions（tasks() が返した dict。値は長さ envs.count の配列）。
    例 1（まっすぐ前へ歩く）:  return envs.vx*DT - 1.0*envs.fallen
    例 2（目標点に近づく。tasks() に goal_x、goal_y を足したとき）:
        distance = np.hypot(conditions['goal_x'] - envs.x, conditions['goal_y'] - envs.y)
        return -distance*DT - 1.0*envs.fallen
    決め方のこつは README.md の「報酬の決め方」にあります。"""
    raise NotImplementedError('train.py の reward() に報酬を書いてください（例は reward() の説明にあります）')


def stacked(model, candidates):
    """候補の重み（形 (候補の数, 重みの数)）を、層の重みごとに形 (候補の数, ...) のテンソルに分けます。"""
    flat = torch.from_numpy(np.ascontiguousarray(candidates, dtype=np.float32))
    weights, offset = {}, 0
    for name, parameter in model.named_parameters():
        weights[name] = flat[:, offset:offset + parameter.numel()].reshape(len(flat), *parameter.shape)
        offset += parameter.numel()
    return weights


def infer(model, x, weights=None):
    """入力 x（形 (ダックの数, 入力数) の numpy）をモデルに通し、出力 y（形 (ダックの数, 出力数) の numpy）を返します。
    weights（stacked() の戻り値）があれば、ダックを候補の数に等分し、候補ごとの重みで計算します。
    torch.func.vmap で全部の候補を 1 回で計算します。モデルは CPU に置きます。小さなモデルは、入力も出力も numpy なので、
    SIM が GPU でも CPU で計算するほうが速くなります（GPU との往復がない）。"""
    with torch.no_grad():
        x = torch.from_numpy(x)
        if weights is None:
            return model(x).numpy()
        count = len(next(iter(weights.values())))
        y = torch.func.vmap(lambda w, xs: torch.func.functional_call(model, w, (xs,)))(
            weights, x.reshape(count, -1, x.shape[1]))
        return y.reshape(len(x), -1).numpy()


def episodes(model, envs, conditions, candidates=None):
    """全部のダックで同時に 1 試行ずつ歩かせ、ダックごとの報酬の合計（長さ envs.count の配列）を返します。
    candidates（形 (候補の数, 重みの数)）があれば、ダックを候補の数に等分して、候補ごとの重みで歩かせます。"""
    weights = None if candidates is None else stacked(model, candidates)
    envs.reset(conditions['x'], conditions['y'], conditions['yaw'])
    total = np.zeros(envs.count)
    active = np.ones(envs.count, dtype=bool)  # まだ試行が続いているダック
    for _ in range(round(DURATION/DT)):
        # 目標点をモデルの入力にするとき（io.yaml の inputs で target を選んだとき）は、次の行の先頭の # を外します。
        # 学習用 SIM は target を作らないので、tasks() で決めた目標点をここで与えます。
        # envs.set('target', x=conditions['goal_x'], y=conditions['goal_y'])
        y = infer(model, envs.observe(), weights)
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
    """交差エントロピー法。重みを少しずつ変えた候補 population 個を同時に試し、成績が上位の候補の平均とばらつきから
    次の世代を作ります。envs のダックを候補の数に等分し、どの候補も同じ条件の試行（envs.count/population 個）で比べます。
    終わると、model の重みは見つけた平均になっています。勾配を使う方法（PPO など）に書き換えてもかまいません。"""
    if envs.count % population:
        raise ValueError(f'ダックの数 {envs.count} を候補の数 {population} で割り切れません（training.json の parallel）')
    per = envs.count//population
    parameters = list(model.parameters())
    mean = torch.nn.utils.parameters_to_vector(parameters).detach().cpu().numpy().astype(np.float64)
    sigma = np.full(len(mean), sigma)
    for generation in range(generations):
        conditions = tasks(rng, per)  # どの候補も同じ条件で比べる
        candidates = rng.normal(mean, sigma, (population, len(mean))).astype(np.float32)
        candidates[0] = mean
        repeated = {key: np.tile(value, population) for key, value in conditions.items()}
        scores = episodes(model, envs, repeated, candidates).reshape(population, per).mean(axis=1)
        elite = candidates[scores.argsort()[-max(2, population//5):]]
        mean, sigma = elite.mean(axis=0), np.maximum(0.02, elite.std(axis=0))
        run.log(generation=generation+1, engine=envs.engine, parallel=envs.count, mean_score=float(scores.mean()),
                best_score=float(scores.max()))
    torch.nn.utils.vector_to_parameters(torch.from_numpy(mean.astype(np.float32)).to(parameters[0].device), parameters)

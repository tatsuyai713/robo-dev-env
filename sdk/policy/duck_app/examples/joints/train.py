"""交差エントロピー法で、全係数ゼロから関節ごとの角度と姿勢補正を探索します。"""
import numpy as np
import model
import reward


def _checked_scores(scores, count, name):
    # 最良候補を選ぶ前に、長時間の試行でも機体ごとに有効な点数があるか確認します。
    scores = np.asarray(scores)
    if scores.shape != (count,) or not np.isfinite(scores).all():
        raise ValueError(f'{name} は機体ごとに有限な数を 1 個返してください')
    return scores


def train(sim, count, iterations, seed, record):
    rng = np.random.default_rng(seed)
    best = np.zeros(22)
    isaac = getattr(sim, "engine", None) == "isaac"
    # 各段階で試行時間を延ばします。毎回座位からやり直し、前段の最良候補も再評価します。
    for stage, ticks in enumerate((48, 110, 140, 230)):
        if isaac and stage == 2:
            return train_gait(sim, best, count, iterations, seed, record)
        walking = stage >= 2
        mean = best.copy()
        spread = np.array([.02, .08, .13, .15, .15, .02, .08, .09, .18, .09] + [.04, .06, .08, .12, .09]*2 + [.25, .04])
        if stage == 0:
            # 膝を伸ばす向きに探索範囲を広げます。起立の正解角や歩行データは与えません。
            mean[1] = .10
            mean[6] = .10
            mean[2] = -.5
            mean[7] = -.2
            mean[9] = .45
            mean[8] = -model.SIT[3] - .2
            mean[20:] = [.7, .33]
        elif stage == 1:
            spread[:10] *= .12
        else:
            # 起立中の動きを大きく崩さず、周期運動とバランスを一緒に改善します。
            # 試行回数を変えても各段階の最初の乱数列が変わらないようにします。
            rng = np.random.default_rng(seed)
            if stage == 2:
                spread = np.array([.0003]*10 + [.04, .08, .13, .2, .15]*2 + [.09, .04])
            else:
                spread = np.array([.0001]*10 + [.005, .01, .012, .02, .02]*2 + [.01, .002])
        # Isaac の位置サーボは剛性が高いので、足首の補正量の探索幅を小さくします。
        if isaac:
            if stage == 0:
                mean[20:] = [.15, .015]
            spread[20:] *= .15
        if not walking:
            spread[10:20] = 0
        # 歩き始めの探索は起立より少し長くします。
        rounds = iterations + 2 if stage == 2 else iterations
        for i in range(rounds):
            pop = rng.normal(mean, spread, (count, 22))
            if not walking:
                # 起立中は膝の伸ばしすぎと過剰な姿勢補正を抑えます。
                pop[:, 8] = np.clip(pop[:, 8], -1.8, -.8)
                if not isaac:
                    pop[:, 20] = np.clip(pop[:, 20], .4, 1.3)
                    pop[:, 21] = np.clip(pop[:, 21], .22, .38)
            if isaac and not walking:
                # 起立後は足裏を水平に近づけ、股関節の開きすぎを抑えます。
                pop[:, 6] = np.clip(pop[:, 6], -.13, .13)
                pop[:, 9] = model.SIT[3] + pop[:, 8] - model.SIT[2] - pop[:, 7] + rng.normal(-.06, .035 if stage == 0 else .005, count)
            pop[0] = best
            body, feet = sim.run(pop, ticks)
            scores = _checked_scores(reward.score(body, feet, walking), count, 'score')
            elite = pop[scores.argsort()[-max(2, count//16):]]
            # 上位候補の分布を次の探索に使います。最良の候補を重視します。
            k = scores.argmax()
            best = pop[k].copy()
            if stage == 3:
                # 最後は最良の歩容の近傍で、一定幅の小さな変更を試し続けます。
                mean = best
            else:
                mean = .5 * elite.mean(0) + .5 * elite[-1]
                spread = .5 * spread + .5 * elite.std(0)
            record(stage, i, scores[k], body[k], best, i+1 == rounds)
    # 歩行中だけに効く補正を追加します。これまでの 22 係数は固定し、残り 3 個を探索します。
    rng = np.random.default_rng(seed)
    best = np.append(best, [0., 0., 0.])
    center = [.4, .16, .01]
    width = [.3, .015, .03]
    for i in range(4):
        pop = np.tile(best, (count, 1))
        pop[:, 22:] = rng.normal(center, width, (count, 3))
        pop[0] = best
        body, feet = sim.run(pop, 500)
        scores = _checked_scores(reward.endurance(body), count, 'endurance')
        k = scores.argmax()
        best = pop[k].copy()
        center = best[22:]
        record(4, i, scores[k], body[k], best, False)
    return refine_mujoco(sim, best, count, seed, record)


def refine_mujoco(sim, best, count, seed, record):
    # 10 秒では遅い姿勢の崩れを発見できないため、最後に 30 秒間の耐久試験を行います。
    # 同じ歩容のまま、歩行時の姿勢補正 3 係数だけを探索します。
    rng = np.random.default_rng(seed)
    pop = np.tile(best, (count, 1))
    pop[:, 22:] += rng.normal(0, [.3, .015, .03], (count, 3))
    pop[0] = best
    body, feet = sim.run(pop, 1500)
    scores = _checked_scores(reward.long_walk(body, feet), count, 'long_walk')
    k = scores.argmax()
    record(4, 4, scores[k], body[k], pop[k], True)
    return pop[k].copy()


def train_gait(sim, best, count, iterations, seed, record):
    """Isaac の位置サーボに合わせて脚の振幅と姿勢補正を同時に調整する。"""
    rng = np.random.default_rng(seed)
    # 立位の係数から出発。短時間の試行で歩き始めを探し、徐々に評価時間を延ばす。
    steps = max(1, round(iterations * 13 / 18))
    stride = max(1, iterations - steps)
    short = round(steps * 7 / 13)
    total = steps + stride
    for i in range(total + 4):
        # 振幅は探索の初期に大きく変え、終盤では直前に得た歩容の周辺で試す。
        scale = (.85, .55, .26, .14, .06)[min(4, i * 18 // (4 * total))]
        pop = np.tile(best, (count, 1))
        spread = np.array([.015, .09, .12, .20, .015] * 2) * scale
        pop[:, 10:20] += rng.normal(0, spread, (count, 10))
        # 股関節 − 膝 ＋ 足首の角度変化を小さくし、足裏を水平に近づける。
        for start in (10, 15):
            pop[:, start+4] = pop[:, start+3] - pop[:, start+2] + rng.normal(0, .015*scale, count)
        pop[:, 9] += rng.normal(0, .035*scale, count)
        pop[:, 20:22] += rng.normal(0, [.175*scale, .015*scale], (count, 2))
        pop[0] = best
        if i < steps:
            stage, index, ticks, last = 2, i, 110 if i < short else 155, i+1 == steps
        elif i < total:
            stage, index, ticks, last = 3, i-steps, 230, i+1 == total
        else:
            stage, index, ticks, last = 4, i-total, 500, False
        body, feet = sim.run(pop, ticks)
        scores = _checked_scores(reward.gait(body, feet), count, 'gait')
        k = scores.argmax()
        best = pop[k].copy()
        record(stage, index, scores[k], body[k], best, last)
    return refine_isaac(sim, best, count, seed, record)


def refine_isaac(sim, best, count, seed, record):
    # 全 22 係数の歩容は固定し、前傾角と角速度による足首の補正を追加で学ぶ。
    # 1 秒間の起立と、その後の 30 秒間の歩行を全候補について物理 SIM で再生する。
    rng = np.random.default_rng(seed)
    best = np.append(best, [0., 0., 0.])
    for i in range(2):
        pop = np.tile(best, (count, 1))
        if i == 0:
            pop[:, 22:] = rng.normal([.08, .03, .002], [.14, .025, .012], (count, 3))
        else:
            pop[:, 22:] += rng.normal(0, [.035, .008, .005], (count, 3))
        pop[0] = best
        body, feet = sim.run(pop, 1550)
        scores = _checked_scores(reward.sustained_gait(body, feet), count, 'sustained_gait')
        k = scores.argmax()
        best = pop[k].copy()
        record(4, i+4, scores[k], body[k], best, i == 1)
    return best

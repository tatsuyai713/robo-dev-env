"""学習用の報酬。CPU と GPU の両方で同じテンソル演算を使います。"""


def reward(previous, distance, reached, speed, dt):
    """前後の距離 m と到達マスクから、車体ごとの報酬 (N,) を返します。"""
    progress = (previous - distance) / (speed * dt)
    return progress + 2 * reached

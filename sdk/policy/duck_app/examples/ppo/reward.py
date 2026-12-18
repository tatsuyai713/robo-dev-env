"""目標に近づいた距離（m）に成功ボーナスと転倒ペナルティを加えます。"""


def reward(envs, previous, distance, success, terminated, truncated):
    """長さ envs.count のテンソルを返します。終了済みの機体の報酬は SDK がゼロにします。"""
    return previous - distance - envs.fallen.float() + success.float()

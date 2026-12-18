# USER CODE BEGIN definitions
# 純正の歩行ポリシーに渡す指令を学習します。課題と報酬は task.py と reward.py を参照。
# USER CODE END definitions


def train(run):
    # USER CODE BEGIN train
    from duck_ppo import train as learn
    return learn(run)
    # USER CODE END train


def evaluate(model, run):
    # USER CODE BEGIN evaluate
    from duck_ppo import evaluate as score
    return score(model, run)
    # USER CODE END evaluate

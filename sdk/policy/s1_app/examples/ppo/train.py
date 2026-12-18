# USER CODE BEGIN definitions
# 学習用の目標と終了条件は task.py、報酬は reward.py で指定します。
# USER CODE END definitions

def train(run):
    # USER CODE BEGIN train
    from ppo_isaac import train as train_ppo
    return train_ppo(run)
    # USER CODE END train

def evaluate(model, run):
    # USER CODE BEGIN evaluate
    return run.ppo_evaluation
    # USER CODE END evaluate

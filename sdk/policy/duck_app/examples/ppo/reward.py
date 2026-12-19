"""報酬を書くファイル。目標に近づいた距離（m）に、成功ボーナスと転倒ペナルティを加えます。

報酬は、0.1 秒の 1 ステップごとにダック 1 匹ずつにつける「よさ」の点数です。PPO は、試行（task.py の STEPS
ステップ）の報酬の合計が大きくなる向きにモデル（model.py）の重みを少しずつ直します。
duck train NAME が、1 ステップ進めるたびに下の reward() を呼びます（SDK の duck_ppo.GoalEnv.step）。

引数（テンソルはどれも長さ envs.count。1 行が 1 匹のダック）
  envs        学習用 SIM のダック全部。報酬に使える値:
                envs.x、envs.y、envs.yaw  真の位置 m と向き rad
                envs.vx、envs.wz          前後の速度 m/s とヨー角速度 rad/s
                envs.fallen               転んだダックが True
                envs.head_yaw、envs.mouth 頭のヨー角 rad と、送った口の開き 0〜1
  previous    1 ステップ前の、目標点までの距離 m
  distance    いまの、目標点までの距離 m（previous - distance が、このステップで近づいた距離）
  success     成功したダックが True（task.py の outcome() の判定。転んだダックは成功になりません）
  terminated  このステップで試行が終わったダックが True（成功、転倒、outcome() の終了）
  truncated   時間切れ（STEPS に届いた）で終わったダックが True

戻り値は長さ envs.count のテンソルです。試行が終わった後のダックの報酬は、SDK が 0 にします。

学習の後の成績（duck train の「評価」、manifest.json の evaluation）は、このファイルではなく SDK の
元のひな形の task.py と reward.py で測ります。報酬を変えても、ほかの学習と同じ条件で比べられます。
"""


def reward(envs, previous, distance, success, terminated, truncated):
    """長さ envs.count のテンソルを返します。終了済みの機体の報酬は SDK がゼロにします。"""
    # 1. 近づいた距離 m を加点（遠ざかると減点）。1 試行の合計は「最初の距離 - 最後の距離」になります
    progress = previous - distance
    # 2. 転んだら 1 点の減点（envs.fallen は bool なので float にして 0 か 1 にします）
    fall = envs.fallen.float()
    # 3. 成功したら 1 点の加点（task.py の outcome() が成功とした行だけ 1）
    bonus = success.float()
    return progress - fall + bonus

    # 調整の例（上の return を消して、使う行の # を外します）
    # 例 1. 転倒をもっと強く避ける。転倒の減点を 2 倍にします
    # return progress - 2.0*fall + bonus
    # 例 2. 速く着くほどよくする。1 ステップごとに 0.01 点ずつ減点します（長く歩くほど合計が減る）
    # return progress - fall + bonus - 0.01
    # 例 3. 目標の近くでは止まってほしい。0.3 m 以内で前後に動いているあいだ、速さに比例して減点します
    # near = (distance < 0.3).float()
    # return progress - fall + bonus - 0.05*near*envs.vx.abs()
    # 変えたら duck train NAME をやり直します（前の学習結果があるときは duck project delete NAME --results で消してから）

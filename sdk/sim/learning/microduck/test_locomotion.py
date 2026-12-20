"""立位 PPO と機体用推論コードの境界を、通信やサーボなしで照合する。"""
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np
import pytest
import torch

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
sys.path[:0] = [str(HERE), str(SDK/'tools')]
import duck_project as project


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_project(monkeypatch, tmp_path):
    for key in ('ROOT', 'TRAINING', 'RESULTS'):
        monkeypatch.setattr(project, key, tmp_path/key)
    monkeypatch.setattr(project, 'WORK', tmp_path)
    monkeypatch.setattr(project.cfg, 'read', lambda robot: {})
    project.route(['project', 'new', 'legs', '--training', '--example', 'locomotion', '--algorithm', 'ppo'], None)
    folder = project.TRAINING/'legs'
    assert project.spec_of('legs')['profile'] == 'locomotion'
    assert 'train_locomotion' in (folder/'train.py').read_text()
    assert '13-locomotion' in (folder/'README.md').read_text()
    assert not (folder/'initial.onnx').exists()


def test_body_velocity():
    reward = load(SDK/'policy/duck_app/examples/locomotion/reward.py')
    body = np.zeros((2, 30, 7))
    time = np.arange(30)/50
    yaw = np.stack([np.full_like(time, np.pi/2), np.pi-.05+.2*time])
    body[:, :, 3] = np.cos(yaw/2)
    body[:, :, 6] = np.sin(yaw/2)
    body[0, :, 1] = .1*time
    twist = reward.velocity(body)
    np.testing.assert_allclose(twist[0, :, 0], .1)
    np.testing.assert_allclose(twist[1, :, 2], .2)


@pytest.mark.parametrize('transfer, rhythm', [(False, False), (True, False), (False, True)])
def test_native_replay(tmp_path, transfer, rhythm):
    pytest.importorskip('onnxruntime')
    model = load(SDK/'policy/duck_app/examples/locomotion/model.py')
    native = load(SDK/'robot/microduck/nodes/policy.py')
    policy = model.Policy(transfer, rhythm)
    if rhythm:
        with torch.no_grad():
            policy.actor.ranges.fill_(.1)
            # 周期の入力だけでは動かない。PPO による振幅の学習が必要。
            assert torch.count_nonzero(policy(torch.randn(4, 65))) == 0
            policy.actor.drive[-1].bias.fill_(.6)
    elif transfer:
        if not model.physics.POLICY.exists():
            pytest.skip('velstand.onnx が未取得')
        policy.actor.initialize(model.physics.POLICY)
        assert all(p.requires_grad for p in policy.actor.parameters())
    else:
        torch.nn.init.normal_(policy.actor.net[-1].weight, std=.01)
    policy.save(tmp_path/'test.npz')
    policy = model.Policy.load(tmp_path/'test.npz')
    policy.export(tmp_path)
    policy.command = np.array([.1, -.01, .1])
    policy.reset(1)
    targets = []
    for t in range(48):
        targets.append(policy.step(np.array([[1., 0., 0., 0.]]), np.array([[.0, t*.01, .0]]),
                                   model.START_ANGLES[None], np.zeros((1, 15)))[0])
    lines = [json.dumps({'topic': 'microduck/control/trace'}), *map(json.dumps, policy.samples)]
    reader = native.Policy(tmp_path/'joint_policy.onnx')
    import duck_stock
    assert duck_stock.validate_onnx(tmp_path/'joint_policy.onnx')['recurrent'] is rhythm
    outputs = list(native.shadow(reader, lines))
    if rhythm:
        # 外部の首・頭指令を時計に流用せず、状態は試行開始ごとにゼロに戻る。
        assert np.count_nonzero(np.array([x['observation'][54:57] for x in outputs])) == 0
        assert reader.state['c_in'].item() == len(targets)
        reader.reset()
        assert next(native.shadow(reader, lines))['targets'] == outputs[0]['targets']
    np.testing.assert_allclose([row['targets'] for row in outputs], targets, atol=1e-5)
    sample = policy.samples[0]
    del sample['home'], sample['command']
    assert next(native.shadow(reader, [json.dumps(sample)]))['command'] == [0., 0., 0.]
    sample['names'] = sample['names'][::-1]
    with pytest.raises(ValueError, match='joint order'):
        list(native.shadow(reader, [json.dumps(sample)]))


def test_heading_hold_wrap_and_limit(tmp_path):
    from joint_runtime import Controller
    model = load(SDK/'policy/duck_app/examples/locomotion/model.py')
    model.Policy().export(tmp_path)
    controller = Controller(tmp_path/'joint_policy.onnx', np.array([.1, 0., 0.]), True)
    node = type(controller.policy)(tmp_path/'joint_policy.onnx', hold_heading=True)

    def drive(yaw):
        q = np.array([[np.cos(yaw/2), 0., 0., np.sin(yaw/2)]])
        controller.step(q, np.zeros((1, 3)), model.START_ANGLES[None], np.zeros((1, 15)))
        return node.step(controller.samples[-1])['observation'][53]

    assert drive(np.pi-.01) == 0.
    assert drive(-np.pi+.01) == pytest.approx(-.08)
    assert drive(np.pi-.2) == .3


def test_stride_reward():
    reward = load(SDK/'policy/duck_app/examples/locomotion/reward.py')
    body = np.zeros((4, 150, 7))
    body[:, :, 2] = .12
    body[1:, :, 0] = np.arange(150)*.001
    body[3, 30, 2] = .05
    feet = np.zeros((4, 150, 2, 3))
    feet[:, :, 0, 2] = .008*np.sin(np.arange(150)*np.pi/10)
    feet[1] = 0
    # 同じ速度で滑るだけの試行と、途中で倒れた試行を歩行より低く評価する。
    scores = reward.stride_score(body, feet, 20)
    assert scores[2] > max(scores[0], scores[1], scores[3])


def test_rhythm_updates_both_networks(monkeypatch):
    folder = SDK/'policy/duck_app/examples/locomotion'
    model = load(folder/'model.py')
    reward = load(folder/'reward.py')
    monkeypatch.setitem(sys.modules, 'model', model)
    monkeypatch.setitem(sys.modules, 'reward', reward)
    train = load(folder.parent/'joints/train.py')
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(50)
        policy = model.Policy(rhythm=True)
        policy.actor.ranges.fill_(.1)
        stride = train.StridePolicy(policy.actor.drive)
        obs = torch.tensor([[1., 0., 0.]]).expand(8, -1)
        dist = stride.distribution(obs)
        actions = dist.sample()
        stride.history = [(obs, actions, dist.log_prob(actions).sum(-1).detach())]
        opt = torch.optim.Adam(list(stride.actor.parameters())+list(stride.critic.parameters()), lr=.001)
        train.update(stride, opt, actions[:, :1].numpy())
        assert torch.count_nonzero(stride.actor[-1].weight) > 0
        policy.reset(8, explore=True)
        for _ in range(12):
            policy.step(np.tile([1., 0., 0., 0.], (8, 1)), np.zeros((8, 3)),
                        np.tile(model.START_ANGLES, (8, 1)), np.zeros((8, 15)))
        train.update(policy, torch.optim.Adam(policy.parameters()), np.ones((8, 12)))
        assert torch.count_nonzero(policy.actor.net[-1].weight) > 0


@pytest.mark.parametrize('engine', ['mujoco', 'isaac'])
@pytest.mark.parametrize('lesson', ['stand', 'walk', 'rise_walk'])
def test_demo_artifact(engine, lesson):
    """教材の成果物と測定記録の取り違えを検出する。学習プロジェクトは不要。"""
    pytest.importorskip('onnxruntime')
    folder = SDK/'training/microduck/demos'/engine/lesson
    record = json.loads((folder/'manifest.json').read_text())
    policy = load(SDK/'robot/microduck/nodes/policy.py').Policy(folder/'joint_policy.onnx')
    assert (record['engine'], record['policy_sha256'], record['layout']) == (engine, policy.sha, policy.layout)
    import duck_stock
    contract = duck_stock.validate_onnx(folder/'joint_policy.onnx')
    assert contract['recurrent'] and contract['layout'] == 'mouth-v1'
    # 時計が外部の頭部指令に依存せず、座位保持中は進まないことを確認する。
    obs = np.zeros((1, 65), dtype=np.float32)
    obs[0, 51] = 1.
    obs[0, 54:57] = [.1, .2, .3]
    _, h, c = policy.session.run(policy.outputs, {'obs': obs, **policy.state})
    expected = 1 if lesson == 'walk' else 0
    assert h.item() == c.item() == expected
    result = record['evaluation']
    assert result['standing']
    assert result.get('rose', False) == (lesson != 'walk')
    assert record['initialization'] == ('standing' if lesson == 'walk' else 'seated')
    assert result['walking'] == (lesson != 'stand')


def test_stock_sim_uses_device_policy(monkeypatch):
    """純正歩行モデルでも、観測から絶対角まで機体ノードを通す。"""
    pytest.importorskip('mujoco')
    pytest.importorskip('onnxruntime')
    vendor = SDK.parent/'dev-env/vendor'
    path = vendor/'microduck-policies/velstand.onnx'
    source = vendor/'microduck_rl'
    if not path.is_file() or not (source/'scripts/infer_policy.py').is_file():
        pytest.skip('純正モデルと MuJoCo 資産が未取得')
    monkeypatch.syspath_prepend(str(SDK))
    from robot.microduck.runtime import Microduck
    from robot.microduck.nodes.policy import Policy
    robot = Microduck(source, path, (.2, 0., 0.))
    assert type(robot.actor) is Policy
    # 上流ライブラリに残る別の推論経路を呼んだ場合は失敗させる。
    monkeypatch.setattr(robot.policy, 'infer', lambda: pytest.fail('unexpected upstream inference'))
    for _ in range(20):
        robot.step()
    assert robot.actor.tick == 20
    assert np.isfinite(robot.policy.bam_delay.command).all()
    robot.actor.reset()
    assert robot.actor.tick == 0 and not robot.actor.last.any()

"""関節学習の形、判定、標準 CLI の回帰試験。物理エンジンは起動しません。"""
import argparse
import importlib.util
from pathlib import Path
import sys

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
SDK = HERE.parents[2]
sys.path[:0] = [str(HERE), str(SDK/'tools')]
import duck_project as project
import joint_train


def load(name):
    path = SDK/'policy/duck_app/examples/joints'/(name+'.py')
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_direct_targets():
    model = load('model')
    weights = np.zeros((2, 22))
    weights[1, :20] = 10
    targets = model.targets(weights, 80)
    assert targets.shape == (2, 80, 15)
    np.testing.assert_allclose(targets[0], np.tile(model.SIT, (80, 1)))
    np.testing.assert_allclose(targets[1, 0], model.SIT)
    assert (abs(targets[:, :, :5]) <= model.LIMIT).all()
    assert (abs(targets[:, :, 10:]) <= model.LIMIT).all()
    model.balance(targets[:, 50], np.ones((2, 2)), np.ones(2), np.ones(2), 50)
    assert abs(targets[:, 50]).max() <= 1.55


def test_walking_requires_rise_distance_and_alternation():
    body = np.zeros((150, 7))
    feet = np.zeros((150, 2, 3))
    body[:, 2] = .12
    body[:, 0] = np.linspace(0, .25, len(body))
    assert not joint_train.metrics(body, feet)['walking']
    feet[:, 0, 2] = .01*np.sin(np.arange(len(body))*.3)
    assert joint_train.metrics(body, feet)['walking']
    body[-1, 2] = .04
    assert not joint_train.metrics(body, feet)['walking']
    reward = load('reward')
    score = reward.score(body[None], feet[None], True)
    body[-1, 0] += 1
    np.testing.assert_equal(score, reward.score(body[None], feet[None], True))


def test_zero_policy_holds_seat_and_observes_speed():
    model = load('model')
    policy = model.Policy()
    policy.speed = np.array([0., .12])
    base = model.targets(policy.reset(2), 50)
    joints = np.tile(model.SIT, (2, 1))
    root = np.tile([0., 0., .06, 1., 0., 0., 0.], (2, 1))
    for tick in range(50):
        policy.command(tick, base[:, tick], root, np.zeros(2), joints)
        np.testing.assert_allclose(base[:, tick], joints)
    policy.reset(2, explore=True)
    policy.command(0, base[:, 0], root, np.zeros(2), joints)
    obs, action, logp = policy.history[0]
    assert obs.shape == (2, 39) and action.shape == (2, 15) and logp.shape == (2,)
    np.testing.assert_allclose(obs[:, 0], [0., 1.2])
    np.testing.assert_array_equal(obs[:, 9:], 0.)
    assert np.any(policy.offset)
    policy.reset(2)
    np.testing.assert_array_equal(policy.offset, 0.)
    assert policy.history is None


@pytest.mark.parametrize('use_prior', [False, True])
def test_onnx_matches_policy_commands(tmp_path, use_prior):
    pytest.importorskip('onnx')
    ort = pytest.importorskip('onnxruntime')
    torch = pytest.importorskip('torch')
    model = load('model')
    prior = np.linspace(-.01, .01, 25) if use_prior else None
    with torch.random.fork_rng(devices=[]):
        torch.manual_seed(12)
        policy = model.Policy(prior)
        torch.nn.init.normal_(policy.actor[-1].weight, std=.1)
    policy.save(tmp_path/'walk.npz')
    restored = model.Policy.load(tmp_path/'walk.npz')
    if use_prior:
        np.testing.assert_array_equal(restored.prior, prior)
    restored.export(tmp_path)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    session = ort.InferenceSession(str(tmp_path/'joint_policy.onnx'), opts, providers=['CPUExecutionProvider'])
    assert session.get_inputs()[0].shape == [1, 39]
    assert session.get_outputs()[0].shape == [1, 15]

    def predict(obs):
        return session.run(['offset_rad'], {'observation': obs})[0]

    with np.load(tmp_path/'reference.npz') as data:
        np.testing.assert_allclose(np.vstack([predict(x[None]) for x in data['x']]), data['y'], atol=1e-6)
    policy.speed = np.array([.08])
    policy.reset(1)
    offset = np.zeros(15)
    joints = model.SIT + np.linspace(-.1, .1, 15)
    root = np.array([[0., 0., .12, .8, 0., .6, 0.]])
    for tick in range(45):
        phase = 2*np.pi*tick/22
        obs = np.r_[.8, root[0, 3:], -.04, min(tick/40, 1), np.sin(phase), np.cos(phase),
                    joints-model.SIT, offset].astype(np.float32)
        offset = predict(obs[None])[0]
        policy.command(tick, model.SIT[None].copy(), root, np.array([-.4]), joints[None])
        np.testing.assert_allclose(offset, policy.offset[0], atol=1e-6)


def test_joint_cli(tmp_path, monkeypatch):
    for key in ('ROOT', 'TRAINING', 'RESULTS'):
        monkeypatch.setattr(project, key, tmp_path/key)
    monkeypatch.setattr(project, 'WORK', tmp_path)
    monkeypatch.setattr(project.cfg, 'read', lambda robot: {})
    project.route(['project', 'new', 'sit', '--training', '--example', 'joints'], None)
    folder = project.TRAINING/'sit'
    assert (folder/'reward.py').exists()
    assert joint_train.joint_world.load(folder) == []
    assert (folder/'world.json').exists()
    assert not (folder/'io.yaml').exists()
    args = argparse.Namespace(engine='isaac', parallel=96, iterations=3)
    settings, _ = project.settings_of('sit', args, argparse.ArgumentParser())
    cmd = project.train_command('sit', project.RESULTS/'test/output', settings, True)
    assert '/sdk/sim/learning/microduck/joint_train.py' in cmd
    assert 'microduck-policies' not in ' '.join(cmd)
    args.engine = 'surrogate'
    with pytest.raises(SystemExit):
        project.settings_of('sit', args, argparse.ArgumentParser())
    with pytest.raises(SystemExit):
        project.route(['project', 'new', 'bad', '--from', 'sit'], None)


def test_seated_rollout_without_walk_policy(monkeypatch, tmp_path):
    from xml.etree import ElementTree
    pytest.importorskip('mujoco')
    if not joint_train.physics.SCENE.exists():
        pytest.skip('MuJoCo の機体データが未準備')
    monkeypatch.setattr(joint_train.control, 'walk_policy', lambda *a: pytest.fail('歩行器を使用しました'))
    sim = joint_train.Mujoco(1, load('model'))
    body, feet = sim.run(np.zeros((1, 22)), 75)
    assert body.shape == (1, 75, 7) and feet.shape == (1, 75, 2, 3)
    assert not joint_train.metrics(body[0], feet[0])['standing']
    rows = np.column_stack((np.arange(1, 76)*.02, body[0], feet[0].reshape(75, 6)))
    joint_train.plot(tmp_path/'trace.svg', rows)
    ElementTree.parse(tmp_path/'trace.svg')


def test_saved_world_replay(tmp_path):
    import json
    from joint_world import load as load_world
    source, saved, replay = [tmp_path/name for name in ('source', 'saved', 'replay')]
    for folder in (source, saved, replay):
        folder.mkdir()
    assert load_world(source, output=replay) == []  # historical results have no world.json
    blocks = [dict(position=[.35, 0, .01], size=[.2, .6, .02])]
    (source/'world.json').write_text(json.dumps(dict(blocks=blocks)))
    assert load_world(source, output=saved) == blocks
    (source/'world.json').write_text('{"blocks":[]}')
    assert load_world(saved, output=replay) == blocks
    assert (saved/'world.json').read_bytes() == (replay/'world.json').read_bytes()


@pytest.mark.parametrize('world', [
    {}, {'blocks': 1}, {'blocks': [{}]},
    {'blocks': [dict(position=[0, 0], size=[1, 1, 1])]},
    {'blocks': [dict(position=[0, 0, True], size=[1, 1, 1])]},
    {'blocks': [dict(position=[0, 0, float('inf')], size=[1, 1, 1])]},
    {'blocks': [dict(position=[0, 0, 0], size=[1, 1, 0])]},
])
def test_invalid_world(tmp_path, world):
    import json
    from joint_world import load
    (tmp_path/'world.json').write_text(json.dumps(world))
    with pytest.raises(ValueError, match='world.json'):
        load(tmp_path)


def test_static_box_in_isaac_clone_source():
    from unittest.mock import Mock
    from joint_world import add_isaac
    sim = Mock()
    blocks = [dict(position=[.35, 0, .01], size=[.2, .6, .02])]
    add_isaac(sim, blocks)
    box = sim.CuboidCfg.return_value
    sim.CuboidCfg.assert_called_once_with(size=(.2, .6, .02), collision_props=sim.CollisionPropertiesCfg.return_value)
    box.func.assert_called_once_with('/World/envs/env_0/world_object_0', box, translation=(.35, 0, .01))


def test_box_supports_seated_duck():
    pytest.importorskip('mujoco')
    if not joint_train.physics.SCENE.exists():
        pytest.skip('MuJoCo の機体データが未準備')
    blocks = [dict(position=[0, 0, .005], size=[1., 1., .01])]
    heights = []
    for world in ([], blocks):
        sim = joint_train.Mujoco(1, load('model'), world)
        body, _ = sim.run(np.zeros((1, 22)), 75)
        heights.append(body[0, -1, 2])
    assert heights[1] - heights[0] == pytest.approx(.01, abs=.001)


def colored_scene():
    return [dict(type='sphere', radius=.06, position=[.7, .17, .06], color=[255, 32, 16], id='red'),
            dict(type='box', size=[.12, .12, .16], position=[.72, 0, .08], color=[20, 48, 255], id='blue'),
            dict(type='sphere', radius=.05, position=[.65, -.16, .05], color=[16, 255, 64], id='green')]


def test_objects_with_legacy_blocks(tmp_path):
    import json
    from joint_world import load
    step = dict(position=[1., 0., .01], size=[.2, .6, .02])
    scene = dict(blocks=[step], objects=colored_scene())
    (tmp_path/'world.json').write_text(json.dumps(scene))
    saved = tmp_path/'saved'
    saved.mkdir()
    assert load(tmp_path, output=saved) == [step, *colored_scene()]
    assert json.loads((saved/'world.json').read_text()) == scene
    assert load(saved) == [step, *colored_scene()]


@pytest.mark.parametrize('change', [
    dict(type='cylinder'), dict(radius=0), dict(radius=-.2), dict(radius=True), dict(radius=float('nan')),
    dict(size=[1, 1, 1]), dict(position=[]), dict(color=[0, 255, 256]), dict(color=[0, True, 1]),
    dict(color=[1, 2]), dict(id='green'), dict(id=''),
])
def test_invalid_objects(tmp_path, change):
    import json
    from joint_world import load
    scene = colored_scene()
    scene[0].update(change)
    (tmp_path/'world.json').write_text(json.dumps(dict(objects=scene)))
    with pytest.raises(ValueError, match='world.json'):
        load(tmp_path)


def test_isaac_colored_objects():
    from unittest.mock import Mock
    from joint_world import add_isaac
    sim = Mock()
    objects = colored_scene()
    add_isaac(sim, objects)
    assert sim.SphereCfg.call_count == 2
    assert sim.CuboidCfg.call_args.kwargs['size'] == (.12, .12, .16)
    assert sim.SphereCfg.call_args.kwargs['radius'] == .05
    assert sim.PreviewSurfaceCfg.call_args.kwargs['diffuse_color'] == (16/255, 1., 64/255)


def test_head_camera_follows_pose_and_sees_objects(tmp_path):
    mj = pytest.importorskip('mujoco')
    if not joint_train.physics.SCENE.exists():
        pytest.skip('MuJoCo の機体データが未準備')
    sim = joint_train.Mujoco(1, load('model'), colored_scene())
    camera = sim.create_camera()
    body, _ = sim.run(np.zeros((1, 22)), 10, camera=camera)
    camera.save(tmp_path/'camera.npz')
    with np.load(tmp_path/'camera.npz') as data:
        assert data['rgb'].shape == (2, 90, 160, 3)
        assert data['rgb'].dtype == np.uint8
        np.testing.assert_allclose(data['time_s'], [.1, .2])
        assert data['position_m'][0, 2] > body[0, 4, 2]
        np.testing.assert_allclose(np.linalg.det(data['rotation']), 1.)
        rgb = data['rgb'][0]
        centers = []
        for channel in (0, 2, 1):
            mask = (rgb[..., channel] > 180) & (np.delete(rgb, channel, axis=-1).max(axis=-1) < 100)
            assert mask.sum() > 200
            centers.append(np.where(mask)[1].mean())
        assert centers[0] < centers[1] < centers[2]
    first = camera.pose(sim.start)[1]
    turned = sim.start.copy()
    yaw = sim.m.joint('head_yaw').qposadr[0]
    turned[1+yaw] += .3
    assert not np.allclose(camera.pose(turned)[1], first)
    assert sim.m.geom('world_object_0').type[0] == mj.mjtGeom.mjGEOM_SPHERE
    np.testing.assert_allclose(sim.m.geom('world_object_1').size, [.06, .06, .08])


@pytest.mark.parametrize('prior', [False, True])
def test_seated_device_inference_without_checkpoint(tmp_path, prior):
    from joint_runtime import Controller, export
    model = load('model')
    weights = np.linspace(-.025, .025, 25) if prior else None
    net = model.Policy(weights)
    export(net, tmp_path, 'rise', model)
    assert [path.name for path in tmp_path.iterdir()] == ['rise.onnx']
    controller = Controller(tmp_path/'rise.onnx', np.array([.05, 0., 0.]))
    assert controller.policy.layout == 'seated-v1'
    base = model.targets(net.reset(1), 105)
    for tick in range(105):
        pose = np.array([[0., 0., .06, 1., 0., .01, 0.]])
        rate = np.array([.3])
        joints = model.SIT[None]
        if prior:
            model.balance(base[:, tick], weights[None, 20:], np.array([.02]), rate, tick)
        net.command(tick, base[:, tick], pose, rate, joints)
        targets = controller.step(pose[:, 3:], np.array([[0., .3, 0.]]), joints, np.zeros_like(joints))
        np.testing.assert_allclose(targets, base[:, tick], atol=1e-6)


def test_onnx_only_replay(tmp_path, monkeypatch):
    import json
    from joint_runtime import export
    fixture, output = tmp_path/'source', tmp_path/'result'
    fixture.mkdir()
    model = load('model')
    export(model.Policy(), fixture, 'walk', model)
    (fixture/'manifest.json').write_text(json.dumps(dict(algorithm='ppo', example='joints')))
    # 推論時にユーザーの学習用コードや NPZ が読み込まれると失敗する。
    (fixture/'model.py').write_text('raise AssertionError()')
    (fixture/'walk.npz').write_bytes(b'not a checkpoint')
    monkeypatch.setattr(sys, 'argv', ['joint_train', str(fixture), '--output', str(output),
                        '--replay', 'walk', '--engine', 'mujoco', '--seconds', '1.2', '--parallel', '1'])
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    joint_train.main()
    manifest = json.loads((output/'manifest.json').read_text())
    assert manifest['runtime'] == 'duck_policy'
    assert manifest['policy_file'] == 'joint_policy.onnx'
    assert len((output/'samples.jsonl').read_text().splitlines()) == 60

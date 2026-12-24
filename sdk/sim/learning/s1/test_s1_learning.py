"""Projects with their own model: interface parsing, generated C++, training and export."""
from pathlib import Path
import re
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest

import s1_learning
from s1_learning import app_io

GOAL = app_io.TEMPLATE/'examples/goal'
GUIDE = Path(__file__).resolve().parents[4]/'docs/MD/Technical/RoboMaster-S1/13-training.md'


class FakeIsaac:
    """Stands in for engines.Isaac: the Isaac Lab calls IsaacBody makes, on a plain rigid body integrator.

    Checks the commands, frames and signs of IsaacBody. It cannot check Isaac Lab itself.
    """
    count, dt = 2, .05

    def __init__(self, count=2):
        import torch
        from engines import Isaac
        self.count = count
        self.mass, self.inertia, self.turn = Isaac.mass, Isaac.inertia, Isaac.turn
        self.origins = torch.tensor([[5.*i, 0.] for i in range(count)])
        self.rollers = torch.tensor([[1., -1.], [1., 1.], [1., 1.], [1., -1.]])
        self.robot = self.sim = self
        fake = self

        class Data(NS):
            root_state_w = property(lambda data: fake.root_state_w)
        self.data = Data(default_root_state=torch.zeros(self.count, 13), root_pos_w=torch.zeros(self.count, 3),
                         root_quat_w=torch.zeros(self.count, 4), root_lin_vel_b=torch.zeros(self.count, 3),
                         root_ang_vel_b=torch.zeros(self.count, 3))
        self.yaw = torch.zeros(self.count)

    def write_root_state_to_sim(self, state, env_ids=None):
        import torch
        ids = torch.arange(self.count) if env_ids is None else env_ids
        data = self.data
        data.root_pos_w, data.root_lin_vel_b, data.root_ang_vel_b = (
            data.root_pos_w.clone(), data.root_lin_vel_b.clone(), data.root_ang_vel_b.clone())
        data.root_pos_w[ids] = state[:, :3]
        self.yaw = self.yaw.clone()
        self.yaw[ids] = 2*torch.atan2(state[:, 6], state[:, 3])
        c, s = torch.cos(self.yaw[ids]), torch.sin(self.yaw[ids])
        vx, vy = state[:, 7], state[:, 8]  # world frame in, body frame kept
        data.root_lin_vel_b[ids] = torch.stack([c*vx + s*vy, -s*vx + c*vy, state[:, 9]], dim=1)
        data.root_ang_vel_b[ids] = state[:, 10:13]
        self.writes = getattr(self, 'writes', 0) + 1

    @property
    def root_state_w(self):
        import torch
        data = self.data
        c, s = torch.cos(self.yaw), torch.sin(self.yaw)
        vx, vy = data.root_lin_vel_b[:, 0], data.root_lin_vel_b[:, 1]
        world = torch.stack([c*vx - s*vy, s*vx + c*vy, data.root_lin_vel_b[:, 2]], dim=1)
        return torch.cat([data.root_pos_w, data.root_quat_w, world, data.root_ang_vel_b], dim=1)

    def reset(self):
        pass

    def set_external_force_and_torque(self, forces, torques):
        self.force, self.torque = forces[:, 0].clone(), torques[:, 0].clone()

    def write_data_to_sim(self):
        pass

    def step(self, render):
        import torch
        data = self.data
        data.root_lin_vel_b = data.root_lin_vel_b + self.force/self.mass*self.dt  # force in the body frame
        data.root_ang_vel_b = data.root_ang_vel_b + self.torque/self.inertia*self.dt
        c, s = torch.cos(self.yaw), torch.sin(self.yaw)
        vx, vy = data.root_lin_vel_b[:, 0], data.root_lin_vel_b[:, 1]
        data.root_pos_w[:, 0] += (c*vx - s*vy)*self.dt
        data.root_pos_w[:, 1] += (s*vx + c*vy)*self.dt
        self.yaw = self.yaw + data.root_ang_vel_b[:, 2]*self.dt

    def update(self, dt):
        import torch
        zero = torch.zeros(self.count)
        self.data.root_quat_w = torch.stack([torch.cos(self.yaw/2), zero, zero, torch.sin(self.yaw/2)], dim=1)


class LearningTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root/'project'
        shutil.copytree(GOAL, self.project)
        self.io = self.project/'io.yaml'
        self.addCleanup(self.forget)

    def forget(self):
        # main() imports the project's model and train by name, like the trainer process does.
        for name in ('model', 'train'):
            sys.modules.pop(name, None)
        while str(self.project) in sys.path:
            sys.path.remove(str(self.project))

    def test_interface_errors(self):
        text = self.io.read_text()
        for bad in (text.replace('target.x', 'imu.angular_velocity.z'),        # signal not selected
                    text.replace('target.x, target.y', 'target.x, target.x'),  # duplicate
                    text.replace('velocity.linear.x', 'pose.pose.pose.position.x'),  # input as output
                    text.replace('{pose: 200}', '{velocity: 200}'),
                    text.replace('target.x', 'target'),
                    text.replace('model:', 'model: s1_goal_mlp_v1\nold:'),
                    text.replace('  pose:', '  nosuch: /x\n  pose:')):
            with self.subTest(bad=bad[-200:]), self.assertRaises(ValueError):
                self.io.write_text(bad)
                app_io.parse(self.io)
        self.io.write_text(text.replace('inputs: [pose', 'inputs: [] #').replace('pose: 200', ''))
        with self.assertRaises(ValueError):
            app_io.require_model(self.io)

    def test_starter_names(self):
        fields = [app_io.Field(text, 'outputs') for text in
                  ('velocity.linear.x', 'velocity.angular.x', 'wheel_rates.data.2')]
        self.assertEqual(app_io.names(fields), ['velocity_linear_x', 'velocity_angular_x', 'wheel_rates_data_2'])

    def test_env_follows_io(self):
        selected, model = app_io.require_model(self.io)
        from s1_ros2.simulation import Simulation
        env = s1_learning.Env(Simulation, model, 'planar')
        env.reset(.1, -.2, .5)
        with self.assertRaises(ValueError):  # target is not produced by the simulator
            env.observe()
        env.set('target', x=1., y=2.)
        self.assertEqual([round(float(v), 4) for v in env.observe()], [.1, -.2, .5, 1., 2.])
        env.act([.05, 0.])
        env.step(1.)
        self.assertAlmostEqual(float(env.observe()[0]), .1 + .05*0.8775825618903728, places=4)
        with self.assertRaises(ValueError):
            env.act([float('nan'), 0.])
        with self.assertRaises(ValueError):
            env.act([0.])

    def test_envs_follow_io(self):
        """Envs is Env with one row per chassis, and the vectorised planar simulator matches the single one."""
        import batch
        import numpy as np
        _, model = app_io.require_model(self.io)
        rng = np.random.default_rng(1)
        count = 7
        from s1_ros2.simulation import Simulation
        start = rng.uniform(-.99, .99, (2, count))*Simulation.limit, rng.uniform(-3., 3., count)
        start[0][:, :3] = Simulation.limit - .03  # these start next to a wall
        target = rng.uniform(-1., 1., (2, count))
        commands = rng.uniform(-.09, .09, (12, count, 2))
        seen = []
        for bodies in (batch.PlanarBodies(count), batch.Bodies('planar', count)):
            envs = s1_learning.Envs(bodies, model, 'planar')
            with self.assertRaises(ValueError):
                envs.observe()  # before reset
            envs.reset(start[0][0], start[0][1], start[1])
            with self.assertRaises(ValueError):  # target is not produced by the simulator
                envs.observe()
            envs.set('target', x=target[0], y=target[1])
            rows, contacts = [envs.observe()], []
            for command in commands:
                envs.act(command)
                envs.step(.25)
                rows.append(envs.observe())
                contacts.append(envs.contact.copy())
            self.assertEqual(rows[0].shape, (count, 5))
            self.assertEqual(rows[0].dtype, np.float32)
            np.testing.assert_allclose(rows[0][:, 3], target[0], atol=1e-6)
            np.testing.assert_allclose(np.stack([envs.x, envs.y, envs.yaw], 1), rows[-1][:, :3], atol=1e-6)
            seen.append((np.stack(rows), np.stack(contacts)))
            for bad in (commands[0][:3], commands[0][0], np.full((count, 2), np.nan)):
                with self.assertRaises(ValueError):
                    envs.act(bad)
            with self.assertRaises(ValueError):
                envs.reset(x=[0., 1.])  # neither one number nor one per chassis
            envs.reset(.5)  # one number places every chassis
            envs.set('target', x=0., y=0.)  # reset() forgets the values of the last episode
            self.assertEqual(envs.observe()[:, 0].tolist(), [.5]*count)
            envs.stop()
        np.testing.assert_allclose(seen[0][0], seen[1][0], atol=1e-4)
        self.assertTrue(seen[0][1].any())  # some chassis did hit a wall
        self.assertEqual(seen[0][1].tolist(), seen[1][1].tolist())

    def test_workers(self):
        """Worker processes give the same result as the same simulators run in this process."""
        import batch
        import numpy as np
        _, model = app_io.require_model(self.io)
        count = 5
        x, yaw = np.linspace(-.5, .5, count), np.linspace(-2., 2., count)
        command = np.stack([np.linspace(-.1, .1, count), np.full(count, .05)], axis=1)
        seen = []
        workers = batch.Workers('planar', count, processes=2)
        children = list(workers.children)
        for bodies in (workers, batch.Bodies('planar', count)):
            try:
                self.assertEqual(bodies.count, count)
                envs = s1_learning.Envs(bodies, model, 'planar')
                envs.reset(x, 0., yaw)
                envs.set('target', x=0., y=0.)
                for _ in range(4):
                    envs.act(command)
                    envs.step(.25)
                seen.append(envs.observe())
            finally:
                bodies.close()
        workers.close()  # shutdown is idempotent
        for child in children:
            self.assertTrue(child.stdin.closed and child.stdout.closed)
            self.assertEqual(child.returncode, 0)
        self.assertEqual(seen[0].tolist(), seen[1].tolist())

    def test_parallel_setting(self):
        _, model = app_io.require_model(self.io)
        run = s1_learning.Run(NS(engine='planar', seed=43, physics_generations=3, parallel=5), model, None)
        try:
            self.assertEqual(run.parallel, 5)
            self.assertEqual((run.device, run.isaac_device), ('cpu', 'cpu'))  # without a device argument
            gpu = s1_learning.Run(NS(engine='isaac', seed=1, physics_generations=1, parallel=2, device='gpu'), model, None)
            self.assertEqual((gpu.device, gpu.isaac_device), ('gpu', 'cuda:0'))
            try:
                import torch
            except ImportError:
                torch = None
            if torch:  # where the user's model goes: Model().to(run.torch_device)
                self.assertEqual(run.torch_device, torch.device('cpu'))
                self.assertEqual(gpu.torch_device, torch.device('cuda:0'))
            self.assertEqual(run.envs().count, 5)
            self.assertEqual(run.envs('planar', 3).count, 3)
            for bad in (0, 2.5, True):
                with self.assertRaises(ValueError):
                    run.envs('planar', bad)
        finally:
            run.close()

    def test_train_export_and_conversion(self):
        self.torch_or_skip()  # training needs PyTorch (run it in s1-sim)
        out = self.root/'result'
        train = self.project/'train.py'
        train.write_text(train.read_text().replace('generations=20, population=24', 'generations=2, population=6'))
        s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar', '--seed', '1'])
        manifest = s1_learning.load(out)
        self.assertEqual(manifest['parameters'], 32)
        for name in ('model.onnx', 'model.pt', 'reference.npz', 'metrics.jsonl'):
            self.assertTrue((out/name).is_file(), name)
        self.assertEqual(manifest['io']['outputs'], ['velocity.linear.x', 'velocity.linear.y'])
        app = self.root/'app'
        app.mkdir()
        s1_learning.export_app(out, app)
        for name in ('app.hpp', 'main.cpp', 'policy.hpp', 'node.hpp', 'model.hpp', 'model.c', 'model.json'):
            self.assertTrue((app/name).is_file(), name)
        policy = (app/'policy.hpp').read_text()
        self.assertIn('if (app.pose_age_ms() >= 200) return false;', policy)
        self.assertNotIn('target_age_ms', policy)
        self.assertIn('x[2] = yaw(app.pose->pose.pose.orientation);', policy)
        self.assertIn('out.velocity.linear.y = y[1];', policy)
        self.assertIn('extern "C" void model_entry(const float x[1][5], float y[1][2]);', (app/'model.hpp').read_text())
        self.assertIn('void model_entry(const float tensor_x[1][5], float tensor_y[1][2])', (app/'model.c').read_text())
        self.assertNotIn(str(self.root), (app/'model.c').read_text())  # no path of this PC in the generated code
        self.assertIn('set(ROBOT_MODEL_SOURCES model.c)', (app/'signals.cmake').read_text())
        # The first timer of io.yaml runs the model. Its period can be changed in the app.
        self.assertIn('inline void App::control() {\n    // USER CODE BEGIN control\n    policy::step(*this);', (app/'app.hpp').read_text())
        io = app/'io.yaml'
        io.write_text(io.read_text().replace('  control: 50\n', '  control: 20\n  report: 500\n'))
        app_io.generate_app(app)
        s1_learning.verify_app(app)
        node = (app/'node.hpp').read_text()
        # control() runs on each pose (model.trigger), decimated to 20 ms; the 20 ms timer is the watchdog
        self.assertIn('std::chrono::milliseconds(20), [this] { control_on_timer_(); }', node)
        self.assertIn('static constexpr int64_t control_period_ns_ = 20000000LL;', node)
        self.assertIn('pose_ns_ = now().nanoseconds(); control_on_input_(); if (on_pose_) on_pose_(*msg); }', node)
        self.assertIn('std::chrono::milliseconds(500), [this] { report(); }', node)
        region = re.search(r'inline void App::report\(\) \{\n    // USER CODE BEGIN report\n(.*?)    // USER CODE END report',
                           (app/'app.hpp').read_text(), re.S).group(1)
        self.assertTrue(all(line.strip().startswith('//') for line in region.splitlines()))  # a commented starter only
        io.write_text(io.read_text().replace('  control: 20\n  report: 500\n', ''))
        with self.assertRaises(ValueError):  # an inference app needs a timer for the model
            app_io.generate_app(app)
        io.write_text(io.read_text().replace('timers:\n', 'timers:\n  control: 50\n'))
        app_io.generate_app(app)
        s1_learning.verify_app(app)
        app_io.generate_app(app, check=True)
        mine = '    // USER CODE BEGIN control\n    policy::step(*this);  // mine\n    // USER CODE END control\n'
        hpp = app/'app.hpp'
        hpp.write_text(app_io.USER.sub(lambda m: mine.rstrip('\n') if m[1] == 'control' else m[0], hpp.read_text()))
        app_io.generate_app(app, check=True)  # editing a user region does not make the project stale
        (app/'node.hpp').write_text('')
        with self.assertRaises(ValueError):
            app_io.generate_app(app, check=True)
        app_io.generate_app(app)
        self.assertIn(mine, hpp.read_text())
        self.assertEqual((app/'node.hpp.bak').read_text(), '')
        s1_learning.export_app(out, app)  # same folder again: model refreshed, user code kept
        self.assertIn(mine, hpp.read_text())
        model_c = app/'model.c'
        model_c.write_text(model_c.read_text() + '\n')
        with self.assertRaises(ValueError):  # the generated model must not be edited
            s1_learning.verify_app(app)
        # Reference outputs that the C code does not reproduce must stop the export.
        import numpy as np
        with np.load(out/'reference.npz') as reference:
            x, y = reference['x'], reference['y'].copy()
        y[3, 1] += 0.01
        np.savez(out/'reference.npz', x=x, y=y)
        with self.assertRaises(ValueError):  # changed after training
            s1_learning.load(out)
        manifest_path = out/'manifest.json'
        import json
        manifest = json.loads(manifest_path.read_text())
        manifest['files']['reference.npz'] = s1_learning._digest(out/'reference.npz')
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, '一致しません'):
            s1_learning.convert(out)
        shutil.rmtree(out)
        train.write_text(train.read_text().replace('    return model\n    # USER CODE END train', '    return None\n    # USER CODE END train'))
        self.forget()
        with self.assertRaises(ValueError):  # train() must return the model
            s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar'])
        self.assertFalse(out.exists())
        self.ros2_build(app)  # last: skips the test where ROS 2 is missing

    def test_model_must_export(self):
        """A model whose forward() cannot become ONNX, or returns the wrong shape, fails at the end of training."""
        self.torch_or_skip()
        model = self.project/'model.py'
        train = self.project/'train.py'
        train.write_text(train.read_text().replace('generations=20, population=24', 'generations=1, population=3'))
        original = model.read_text()
        for change, message in ((('distance = torch.sqrt(dx*dx + dy*dy)', 'distance = torch.hypot(dx, dy)'), 'ONNX に書き出せません'),
                                (('return torch.stack([velocity_x, velocity_y], dim=1)', 'return velocity_x'), r'act\(y\)|テンソルを返してください')):
            self.assertIn(change[0], original)
            model.write_text(original.replace(*change))
            self.forget()
            out = self.root/'bad'
            # checked before training (check_model, SystemExit) or at the export (ValueError)
            with self.assertRaisesRegex((ValueError, SystemExit), message):
                s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar'])
            self.assertFalse(out.exists())

    def ros2_build(self, app):
        """The generated app must also build with ROS 2's own rclcpp."""
        import os
        import subprocess
        setup = '/opt/ros/jazzy/setup.bash'
        if not os.path.exists(setup) or not shutil.which('cmake'):
            self.skipTest('ROS 2 Jazzy or cmake is not installed: the ROS 2 build of the app is not checked')
        if 'set(ROBOT_ROS2_PACKAGES robomaster_msgs)' in (app/'signals.cmake').read_text():
            # robomaster_msgs is not part of ROS 2: use the workspace this repository builds for it
            # s1 ros2 build makes s1-ros2-jazzy on the host and s1-ros2-container-jazzy in the desktop container.
            artifacts = Path(__file__).resolve().parents[4]/'dev-env/artifacts'
            overlay = next((artifacts/name/'install/local_setup.bash' for name in ('s1-ros2-jazzy', 's1-ros2-container-jazzy')
                            if (artifacts/name/'install/robomaster_msgs/share/robomaster_msgs/local_setup.bash').is_file()),
                           None)
            if overlay is None:
                self.skipTest(f'no built ROS 2 workspace with robomaster_msgs under {artifacts} (s1 ros2 build): '
                              'the ROS 2 build of the app is not checked')
            setup = f'{setup} && source {overlay}'
        shutil.copyfile(app_io.TEMPLATE/'CMakeLists.txt', app/'CMakeLists.txt')
        build = self.root/'ros2'
        result = subprocess.run(['bash', '-c', f'source {setup} && cmake -S "{app}" -B "{build}" && cmake --build "{build}"'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-3000:])
        self.assertTrue((build/'s1_app').is_file())

    def test_no_sdk_api_in_generated_code(self):
        text = app_io.io_template(False).replace('\n  # ', '\n  ')
        head, tail = text.rsplit('\noutputs:', 1)  # ball: a node either sends it or receives it
        text = head + '\noutputs:' + tail.replace('\n  ball:', '\n  # ball:', 1)
        self.io.write_text(text + '\nrelay:\n  zenoh_to_native: [camera_gray, camera_patches, camera_small]\n')
        app_io.generate_app(self.project)
        for name in ('node.hpp', 'main.cpp', 'app.hpp'):
            source = (self.project/name).read_text()
            # Nothing but rclcpp, and no limit on how long the app runs.
            for word in ('robot::', 'lwrcl', 'zenoh', 'diagnostics.hpp', 'sim_clock.hpp', 'RobotSignals',
                         'getenv("S1_ONESHOT', 'steady_clock', '__ANDROID__'):
                self.assertNotIn(word, source.replace('LWRCL', ''), name)

    def test_timers(self):
        """Each line of timers in io.yaml becomes one wall timer and one user function."""
        base = app_io.io_template(False)
        self.assertIn('timers:\n  control: 50\n', base)
        self.io.write_text(base.replace('  control: 50\n', '  control: 20\n  slow: 1000\n  fast: 2.5\n'))
        info = app_io.generate_app(self.project)
        self.assertEqual(info['timers'], dict(control=20, slow=1000, fast=2.5))
        node = (self.project/'node.hpp').read_text()
        self.assertIn('control_timer_ = create_wall_timer(std::chrono::milliseconds(20), [this] { control(); });', node)
        self.assertIn('fast_timer_ = create_wall_timer(std::chrono::microseconds(2500), [this] { fast(); });', node)
        self.assertIn('    void slow();  // 1000 ms ごと', node)
        app = self.project/'app.hpp'
        mine = '    // USER CODE BEGIN slow\n    count_++;\n    // USER CODE END slow\n'
        app.write_text(re.sub(r'    // USER CODE BEGIN slow\n.*?    // USER CODE END slow\n', lambda _: mine,
                              app.read_text(), flags=re.S))
        self.io.write_text(self.io.read_text().replace('  control: 20\n', '  control: 100\n').replace('  fast: 2.5\n', ''))
        app_io.generate_app(self.project)  # a new period and one timer less: user code of the others stays
        self.assertIn(mine, app.read_text())
        self.assertNotIn('App::fast', app.read_text())
        self.assertIn('std::chrono::milliseconds(100), [this] { control(); }', (self.project/'node.hpp').read_text())
        self.io.write_text(self.io.read_text().replace('  slow: 1000\n', ''))
        app_io.generate_app(self.project)  # the removed function's code is kept in a backup
        self.assertIn('count_++;', (self.project/'app.hpp.bak').read_text())
        self.io.write_text(base[:base.index('timers:')])  # written before timers existed
        self.assertEqual(app_io.parse_all(self.io)[2], dict(control=50))
        for bad in ('  pose: 50\n', '  if: 50\n', '  members: 50\n', '  Slow: 50\n', '  slow: 0\n', '  slow: fast\n', '  slow_: 5\n'):
            self.io.write_text(base.replace('  control: 50\n', bad))
            with self.assertRaises(ValueError, msg=bad):
                app_io.parse_all(self.io)
        self.io.write_text(base.replace('  control: 50\n', '  {}\n').replace('timers:\n  {}', 'timers: {}'))
        self.assertEqual(app_io.generate_app(self.project)['timers'], {})  # no timer is allowed in a plain app
        self.assertNotIn('create_wall_timer(std', (self.project/'node.hpp').read_text())

    def all_io(self, inputs, outputs):
        """io.yaml with the chassis pose, the gimbal joints, the wheels, the gimbal and the LEDs selected."""
        text = app_io.io_template(True)
        for name in ('pose', 'joints', 'wheel_rates', 'gimbal', 'led_color', 'cmd_vel'):
            self.assertIn(f'  # {name}:', text)
            text = text.replace(f'  # {name}:', f'  {name}:')
        self.io.write_text(text.replace('inputs: []', f'inputs: [{", ".join(inputs)}]')
                               .replace('outputs: []', f'outputs: [{", ".join(outputs)}]'))
        return app_io.require_model(self.io)

    def test_gimbal(self):
        """Envs turns the gimbal at the commanded rate, with the limits and the watchdog of the robot."""
        import batch
        import numpy as np
        selected, model = self.all_io(
            ['joints.position.4', 'joints.position.5', 'joints.velocity.4', 'joints.velocity.5'],
            ['wheel_rates.data.0', 'gimbal.yaw_speed', 'gimbal.pitch_speed'])
        app_io.check_training(selected, model)
        envs = s1_learning.Envs(batch.PlanarBodies(3), model, 'planar')
        envs.reset()
        self.assertEqual(envs.observe().tolist(), [[0.]*4]*3)
        envs.act([[0., .5, .2], [0., -1., -.4], [0., 0., 0.]])
        envs.step(.2)
        np.testing.assert_allclose(envs.gimbal_yaw, [.1, -.2, 0.], atol=1e-9)    # left is positive
        np.testing.assert_allclose(envs.gimbal_pitch, [.04, -.08, 0.], atol=1e-9)  # down is positive
        np.testing.assert_allclose(envs.observe(), [[.1, .04, .5, .2], [-.2, -.08, -1., -.4], [0.]*4], atol=1e-6)
        # A command lasts 0.3 s: 0.1 s of this step still turn, then the gimbal stands.
        envs.step(.2)
        np.testing.assert_allclose(envs.gimbal_yaw, [.15, -.3, 0.], atol=1e-9)
        np.testing.assert_allclose(envs.observe()[:, 2], [.25, -.5, 0.], atol=1e-6)  # measured speed of this step
        envs.step(.2)
        np.testing.assert_allclose(envs.gimbal_yaw, [.15, -.3, 0.], atol=1e-9)
        self.assertEqual(envs.observe()[:, 2:].tolist(), [[0., 0.]]*3)
        # A faster command keeps its direction and is scaled to 180 deg/s.
        envs.reset()
        fast = s1_learning.GIMBAL_RATE
        envs.act([[0., 4*fast, 2*fast], [0., -fast/2, 3*fast], [0., fast, 0.]])
        np.testing.assert_allclose(envs._gimbal_rate, [[fast, fast/2], [-fast/6, fast], [fast, 0.]], atol=1e-9)
        # The joints stop at their limits: yaw 250 deg either side, pitch 35 deg up and 20 deg down.
        envs.reset()
        for _ in range(12):
            envs.act([[0., 3., 1.], [0., -3., -1.], [0., 0., 1.]])
            envs.step(.2)
        np.testing.assert_allclose(envs.gimbal_yaw, np.radians([250., -250., 0.]), atol=1e-9)
        np.testing.assert_allclose(envs.gimbal_pitch, np.radians([20., -35., 20.]), atol=1e-9)
        self.assertEqual(envs.observe()[:, 2:].tolist(), [[0., 0.]]*3)  # no speed at the limit
        envs.act([[0., -1., -1.]]*3)
        envs.stop()  # stop() also stops the gimbal
        envs.step(.2)
        np.testing.assert_allclose(envs.gimbal_pitch, np.radians([20., -35., 20.]), atol=1e-9)
        envs.reset()  # a new episode starts with the gimbal ahead
        self.assertEqual(envs.gimbal_yaw.tolist() + envs.gimbal_pitch.tolist(), [0.]*6)
        # The wheel joints are not simulated, and say so.
        for field in ('joints.position.0', 'joints.velocity.3'):
            _, bad = self.all_io([field], ['wheel_rates.data.0'])
            envs = s1_learning.Envs(batch.PlanarBodies(2), bad, 'planar')
            envs.reset()
            with self.assertRaisesRegex(ValueError, '4（gimbal_joint）'):
                envs.observe()
        _, bad = self.all_io(['joints.position.6'], ['wheel_rates.data.0'])
        envs = s1_learning.Envs(batch.PlanarBodies(2), bad, 'planar')
        envs.reset()
        with self.assertRaisesRegex(ValueError, '番号 6'):
            envs.observe()

    def test_led(self):
        """Envs keeps the colour the model commanded. A colour outside 0 to 1 is ignored, as on the robot."""
        import batch
        import numpy as np
        _, model = self.all_io(['pose.pose.pose.position.x'],
                               ['led_color.r', 'led_color.g', 'led_color.b', 'wheel_rates.data.0'])
        envs = s1_learning.Envs(batch.PlanarBodies(3), model, 'planar')
        envs.reset()
        start = list(s1_learning.LED_START)
        self.assertEqual(envs.led.tolist(), [start]*3)
        envs.act([[1., 0., .25, 0.], [0., 1.5, 0., 0.], [-.1, 0., 0., 0.]])
        self.assertEqual(envs.led.tolist(), [[1., 0., .25], start, start])
        envs.act([[0., 0., 1., 2.], [0., 1., 0., 2.], [0., 0., 2., 2.]])
        self.assertEqual(envs.led.tolist(), [[0., 0., 1.], [0., 1., 0.], start])
        envs.step(.2)
        self.assertGreater(float(envs.x.min()), 0.)  # the wheels turned as well
        self.assertEqual(envs.led.tolist(), [[0., 0., 1.], [0., 1., 0.], start])  # the colour stays without a command
        envs.reset()
        self.assertEqual(envs.led.tolist(), [start]*3)
        # Alpha is a field too: an invalid alpha makes the whole command invalid.
        _, model = self.all_io(['pose.pose.pose.position.x'], ['led_color.r', 'led_color.a', 'wheel_rates.data.0'])
        envs = s1_learning.Envs(batch.PlanarBodies(2), model, 'planar')
        envs.reset()
        envs.act([[1., 1., 0.], [1., 3., 0.]])
        np.testing.assert_allclose(envs.led, [[1., start[1], start[2]], start])

    def test_camera_training_starter(self):
        import torch
        self.io.write_text("""robot: s1
inputs: {camera_yuy2: /camera/image_yuy2}
outputs: {ball: /local/ball}
timers: {detect: 50}
model:
  inputs: [camera_yuy2.data.*]
  outputs: [ball.action, ball.position.x]
  trigger: camera_yuy2
""")
        selected, model = app_io.require_model(self.io)
        app_io.check_training(selected, model)
        source = app_io.model_starters(model)['model.py']
        self.assertIn('camera_yuy2_data = x\n', source)
        self.assertIn('(N, 460800)', source)

        class Net(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.layer = torch.nn.Linear(2, 2)

            def forward(self, x):
                return self.layer(x.reshape(-1, 360, 1280)[:, 0, :2])

        self.assertIsNone(app_io.check_model(Net, model, 's1', 'eye'))
        model['inputs'] = [app_io.Field('camera_yuy2.data.0', 'inputs')]
        self.assertEqual(app_io.training_input_width(model), 1)
        with self.assertRaises(ValueError):
            app_io.check_training(selected, model)

    def test_training_outputs(self):
        """What a model may command in training, and where a single Env is not enough."""
        import batch
        from s1_ros2.simulation import Simulation
        cases = ((['gimbal.yaw'], 'gimbal で使えるのは'),
                 (['gimbal.yaw_speed.0'], 'gimbal で使えるのは'),
                 (['led_color.w'], 'led_color で使えるのは'),
                 (['wheel_rates.data.0', 'cmd_vel.linear.x'], '1 つの信号にまとめてください'),
                 (['wheel_rates.data.4'], 'data.0〜data.3'),
                 (['cmd_vel.linear.z'], 'linear.x、linear.y、angular.z'))
        for outputs, message in cases:
            with self.subTest(outputs=outputs):
                selected, model = self.all_io(['pose.pose.pose.position.x'], outputs)
                with self.assertRaisesRegex(ValueError, message):
                    app_io.check_training(selected, model)
                    s1_learning.Envs(batch.PlanarBodies(1), model, 'planar')
        text = self.io.read_text()  # an output the training simulator cannot take
        self.io.write_text(text.replace('  # sound:', '  sound:').replace('outputs: [cmd_vel.linear.z]', 'outputs: [sound.id]'))
        selected, model = app_io.require_model(self.io)
        with self.assertRaisesRegex(ValueError, '学習用 SIM が扱える出力は .*gimbal、led_color'):
            app_io.check_training(selected, model)
        # Without an output that moves the chassis, or with gimbal, LEDs or joints: Envs works, Env says what to use.
        for inputs, outputs in ((['pose.pose.pose.position.x'], ['gimbal.yaw_speed', 'led_color.g']),
                                (['pose.pose.pose.position.x'], ['wheel_rates.data.0', 'led_color.g']),
                                (['joints.position.4'], ['wheel_rates.data.0'])):
            with self.subTest(inputs=inputs, outputs=outputs):
                selected, model = self.all_io(inputs, outputs)
                app_io.check_training(selected, model)
                envs = s1_learning.Envs(batch.PlanarBodies(2), model, 'planar')
                envs.reset()
                envs.act([[.5]*len(outputs)]*2)
                envs.step(.1)
                self.assertEqual(envs.observe().shape, (2, 1))
                with self.assertRaisesRegex(ValueError, r'run\.env\(\) ではなく run\.envs\(\)'):
                    s1_learning.Env(Simulation, model, 'planar')

    def test_isaac_envs_with_gimbal_and_led(self):
        """run.envs() on Isaac takes a model with gimbal and LED outputs: it must not build a single Env first."""
        try:
            import torch  # noqa: F401
        except ImportError:
            self.skipTest('torch is not installed')
        import contextlib
        from unittest import mock
        import engines
        import numpy as np
        _, model = self.all_io(['pose.pose.pose.position.x', 'joints.position.4'],
                               ['wheel_rates.data.0', 'wheel_rates.data.1', 'wheel_rates.data.2', 'wheel_rates.data.3',
                                'gimbal.yaw_speed', 'led_color.r', 'led_color.g', 'led_color.b'])
        started = []

        @contextlib.contextmanager
        def fake(name, count=None, device='cpu'):
            started.append((name, count, device))
            yield FakeIsaac()

        run = s1_learning.Run(NS(engine='isaac', seed=1, physics_generations=1, parallel=2, device='cpu'), model, None)
        with mock.patch.object(engines, 'make_engine', fake):
            try:
                envs = run.envs()
                self.assertEqual((envs.count, envs.engine), (2, 'isaac'))
                envs.reset([0., .3], 0., 0.)
                for _ in range(10):
                    envs.act([[2., 2., 2., 2., .5, 1., 0., 0.]]*2)
                    envs.step(.2)
                self.assertGreater(float(envs.x.min()), .1)  # the Isaac chassis drove forward
                np.testing.assert_allclose(envs.gimbal_yaw, [1., 1.], atol=1e-6)
                self.assertEqual(envs.led.tolist(), [[1., 0., 0.]]*2)
                np.testing.assert_allclose(envs.observe()[:, 1], [1., 1.], atol=1e-6)
                self.assertEqual(run.envs().count, 2)
                # one scene for the whole run, with room for an evaluation of 64 chassis
                self.assertEqual(started, [('isaac', max(2, s1_learning.ISAAC_SCENE), 'cpu')])
                with self.assertRaisesRegex(ValueError, r'run\.envs\(\)'):
                    run.env()  # one chassis alone has no gimbal or LEDs
            finally:
                run.close()

    def test_gimbal_and_led_app(self):
        """The app of a model with gimbal, LED and joint signals: messages, array input and link libraries."""
        selected, model = self.all_io(
            ['pose.pose.pose.position.x', 'joints.position.4', 'joints.position.5'],
            ['wheel_rates.data.0', 'gimbal.yaw_speed', 'gimbal.pitch_speed', 'led_color.r', 'led_color.g', 'led_color.b'])
        policy = app_io.policy_header(selected, model)
        self.assertIn('x[1] = app.joints->position.size() > 4 ? float(app.joints->position[4]) : NAN;', policy)
        self.assertIn('x[2] = app.joints->position.size() > 5 ? float(app.joints->position[5]) : NAN;', policy)
        self.assertIn('out.gimbal.yaw_speed = y[1];', policy)
        self.assertIn('out.gimbal.pitch_speed = y[2];', policy)
        self.assertIn('out.led_color.r = y[3];', policy)
        self.assertIn('out.led_color.b = y[5];', policy)
        self.assertIn('app.gimbal->publish(out.gimbal);', policy)
        self.assertIn('app.led_color->publish(out.led_color);', policy)
        app_io.generate_app(self.project)
        node = (self.project/'node.hpp').read_text()
        self.assertIn('create_publisher<robomaster_msgs::msg::GimbalCommand>("cmd_gimbal", 1);', node)
        self.assertIn('create_publisher<std_msgs::msg::ColorRGBA>("leds/color", 1);', node)
        self.assertIn('create_subscription<sensor_msgs::msg::JointState>("joint_states", 1,', node)
        # nav_msgs and sensor_msgs messages contain geometry_msgs and std_msgs messages: those are linked too.
        cmake = (self.project/'signals.cmake').read_text()
        self.assertIn('set(ROBOT_SIGNAL_LIBS geometry_msgs nav_msgs sensor_msgs std_msgs)', cmake)

    def test_message_packages(self):
        """A message package brings the packages of the messages it contains."""
        text = app_io.io_template(False)
        for names, wanted in ((('pose',), 'geometry_msgs nav_msgs std_msgs'),
                              (('imu',), 'geometry_msgs sensor_msgs std_msgs'),
                              (('connected',), 'std_msgs')):
            chosen = text
            for name in names:
                self.assertIn(f'  # {name}:', chosen)
                chosen = chosen.replace(f'  # {name}:', f'  {name}:')
            self.io.write_text(chosen)
            app_io.generate_app(self.project)
            self.assertIn(f'set(ROBOT_SIGNAL_LIBS {wanted})', (self.project/'signals.cmake').read_text(), names)

    def test_device(self):
        """cpu and gpu are used as asked, auto (the default) by choose_device. Where PyTorch cannot use CUDA the run
        falls back to the CPU and says so."""
        try:
            import torch
        except ImportError:
            self.skipTest('torch is not installed')
        import contextlib
        import io
        # The starter of a new project puts its model on run.torch_device and trains as it is.
        shutil.rmtree(self.project)
        self.project.mkdir()
        text = app_io.io_template(True).replace('  # pose:', '  pose:').replace('  # cmd_vel:', '  cmd_vel:')
        self.io.write_text(text.replace('inputs: []', 'inputs: [pose.pose.pose.orientation.yaw]')
                               .replace('outputs: []', 'outputs: [cmd_vel.angular.z]'))
        app_io.generate_training(self.project)
        train = self.project/'train.py'
        self.assertIn('    model = Model().to(run.torch_device)', train.read_text())
        self.assertIn("run.torch_device", app_io.TRAIN_HELP)
        train.write_text(train.read_text().replace('generations=20, population=24', 'generations=1, population=3')
                         .replace("    raise NotImplementedError('train.py の reward() に報酬を書いてください')", '    return -np.abs(envs.yaw)*DT'))
        self.assertIn('return -np.abs(envs.yaw)*DT', train.read_text())
        model = self.project/'model.py'
        model.write_text(model.read_text()
                         .replace('        # TODO 層を作る。例  self.hidden = torch.nn.Linear(2, 8)', '        self.out = torch.nn.Linear(1, 1)')
                         .replace("        raise NotImplementedError('model.py の区画 compute にモデルを書いてください')",
                                  '        cmd_vel_z = 0.3*torch.tanh(self.out(torch.stack([pose_yaw], dim=1))[:, 0])'))
        self.assertIn('self.out = torch.nn.Linear(1, 1)', model.read_text())
        self.assertIn('cmd_vel_z = 0.3*torch.tanh(self.out(', model.read_text())
        for wanted, argv in ((None, []), ('cpu', ['--device', 'cpu']), ('gpu', ['--device', 'gpu'])):
            out = self.root/f'result-{wanted}'
            self.forget()
            shown = io.StringIO()
            with contextlib.redirect_stdout(shown):
                s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar', *argv])
            used = s1_learning.load(out)['device']
            self.assertEqual(s1_learning.load(out)['requested_device'], wanted or 'auto')
            if wanted == 'cpu':
                self.assertEqual(used, 'cpu')
                self.assertNotIn('CPU で計算します', shown.getvalue())
            elif not torch.cuda.is_available():  # asked for (or by auto) the GPU where there is none
                self.assertEqual(used, 'cpu')
                self.assertIn('CPU で計算します', shown.getvalue())
            elif wanted == 'gpu':
                self.assertEqual(used, 'gpu')
            else:  # auto: planar with 16 chassis computes faster on the CPU
                self.assertEqual(used, s1_learning.choose_device('auto', 'planar', 16, True)[0])
            self.assertIn(f'計算に使う装置: {used}' if used == 'gpu' or wanted != 'gpu' else 'CPU で計算します',
                          shown.getvalue())
            self.assertTrue((out/'model.onnx').is_file())

    def test_array_fields(self):
        text = app_io.io_template(True).replace('  # joints:', '  joints:').replace('  # wheel_rates:', '  wheel_rates:')
        self.io.write_text(text.replace('inputs: []', 'inputs: [joints.velocity.1]')
                               .replace('outputs: []', 'outputs: [wheel_rates.data.0, wheel_rates.data.3]'))
        selected, model = app_io.require_model(self.io)
        policy = app_io.policy_header(selected, model)
        self.assertIn('app.joints->velocity.size() > 1 ? float(app.joints->velocity[1]) : NAN', policy)
        self.assertIn('out.wheel_rates.data.resize(4);', policy)
        self.assertIn('out.wheel_rates.data[3] = y[1];', policy)


    @unittest.skipUnless(GUIDE.is_file(), 'the user guide is not part of this tree')
    def test_guide_example(self):
        """The worked example of the user guide, typed in as a reader would, trains and becomes an app."""
        try:
            import torch  # noqa: F401
        except ImportError:
            self.skipTest('torch is not installed')
        guide = GUIDE.read_text()
        guide = guide[guide.index('### モデルの入出力を決める'):guide.index('## Isaac Lab と平面環境の比較')]
        code = lambda language: re.findall(rf'```{language}\n(.*?)```', guide, re.S)
        shutil.rmtree(self.project)
        self.project.mkdir()
        text = app_io.io_template(True)
        for name in ('pose', 'joints', 'wheel_rates', 'gimbal', 'led_color'):
            self.assertIn(f'  # {name}:', text)
            text = text.replace(f'  # {name}:', f'  {name}:')
        wanted = next(block for block in code('yaml') if 'model:' in block)
        model = wanted[wanted.index('model:'):]
        self.io.write_text(text[:text.rindex('model:')] + model)
        for line in wanted.splitlines():  # the listing shows the file without its comments
            self.assertIn(line, [row.split('  #')[0] for row in self.io.read_text().splitlines()] + [''])
        self.assertEqual(app_io.generate_training(self.project), ['model.py', 'train.py'])
        for name, heading, language in (('model.py', '### モデルを書く', 'python'),
                                        ('train.py', '### 学習の方法を書く', 'python')):
            part = guide[guide.index(heading):]
            part = part[:part.index('\n### ', 5)]
            path = self.project/name
            text = path.read_text()
            wanted = {m[1] for m in app_io.USER.finditer(text)}
            for block in re.findall(rf'```{language}\n(.*?)```', part, re.S):
                wanted -= {m[1] for m in app_io.USER.finditer(block)}
                text = app_io.keep_user_code(text, block)[0]
            self.assertFalse(wanted, name)  # the guide fills every region
            path.write_text(text)
        self.assertIn('iterations=300', (self.project/'train.py').read_text())  # trained as the guide says, about a minute
        out = self.root/'result'
        s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar', '--seed', '43', '--device', 'cpu'])
        manifest = s1_learning.load(out)
        evaluation = manifest['evaluation']
        self.assertEqual(manifest['io']['outputs'][4:], ['gimbal.yaw_speed', 'gimbal.pitch_speed',
                                                         'led_color.r', 'led_color.g', 'led_color.b'])
        # Every chassis stops at the goal. A seed can leave one or two of 32 outside the LED or gimbal limit.
        self.assertEqual(evaluation['arrived'], evaluation['episodes'])
        self.assertGreaterEqual(evaluation['successes'], .9*evaluation['episodes'])
        app = self.root/'app'
        app.mkdir()
        s1_learning.export_app(out, app)
        policy = (app/'policy.hpp').read_text()
        self.assertIn('x[3] = app.joints->position.size() > 4 ? float(app.joints->position[4]) : NAN;', policy)
        self.assertIn('out.gimbal.yaw_speed = y[4];', policy)
        self.assertIn('out.led_color.b = y[8];', policy)
        hpp = app/'app.hpp'
        for block in code('cpp'):  # the app-side change of the guide
            if {m[1] for m in app_io.USER.finditer(block)} & {'includes', 'control'}:
                hpp.write_text(app_io.keep_user_code(hpp.read_text(), block)[0])
        self.assertIn('std::clamp(y[i]', hpp.read_text())
        app_io.generate_app(app, check=True)
        self.isaac_follows()
        self.ros2_build(app)  # last: skips the test where ROS 2 is missing

    def isaac_follows(self):
        """The guide's model, trained on the planar simulator, also stops the Isaac chassis at its goal."""
        import engines  # noqa: F401
        import torch
        import train
        from model import Model
        _, model = app_io.require_model(self.io)
        theta = Model()
        theta.load_state_dict(torch.load(self.root/'result/model.pt'))
        import batch
        import numpy as np
        envs = s1_learning.Envs(batch.IsaacBodies(FakeIsaac(), 2), model, 'isaac')
        for yaw in ([0., .5], [-.5, .2]):
            conditions = dict(x=np.array([0., .4]), y=np.array([.05, -.05]), yaw=np.array(yaw))
            result = train.rollout(theta, envs, conditions)
            self.assertTrue(result['arrived'].all(), (yaw, result['distance']))
            self.assertLess(result['distance'].max(), .08)             # stopped at the goal
            self.assertLess(np.abs(envs.led - [1., 0., 0.]).max(), .2)  # red once it stands
            self.assertLess(np.abs(envs.gimbal_pitch - np.radians(20.)).max(), .1)  # looking down at the goal

    def test_isaac_body(self):
        try:
            import torch  # noqa: F401
        except ImportError:
            self.skipTest('torch is not installed')
        import engines
        from s1_ros2.simulation import Simulation
        body = engines.IsaacBody(FakeIsaac())
        body.place(.1, .2, 1.5707963)  # facing +y
        body.apply('drive', vx=.2, vy=0., wz=0.)
        for _ in range(8):
            packet = body.step(.25)
        self.assertAlmostEqual(body.x, .1, delta=.01)
        self.assertAlmostEqual(body.y, .2 + .2*2 - .2*.1, delta=.02)  # 2 s at 0.2 m/s, 100 ms response
        self.assertAlmostEqual(packet['velocity_raw'][3], .2, delta=.005)
        body.place(0., 0., 0.)
        body.apply('drive', vx=0., vy=0., wz=.5)
        for _ in range(8):
            packet = body.step(.25)
        self.assertAlmostEqual(body.yaw, .5*2 - .5*.1, delta=.03)
        self.assertAlmostEqual(-packet['imu']['gyro_raw'][2], .5, delta=.01)  # same sign convention as the planar packet
        # Wheel rates move the chassis like the planar simulator does.
        for rates in ([2., 2., 2., 2.], [-1., 1., 1., -1.], [-1.5, 1.5, -1.5, 1.5], [2., 1., .5, 1.5]):
            planar = Simulation()
            body.place(0., 0., 0.)
            planar.apply('wheels', rad_s=rates)
            body.apply('wheels', rad_s=rates)
            for _ in range(8):
                planar.step(.25)
                body.step(.25)
            for name, tolerance in (('x', .03), ('y', .03), ('yaw', .06)):
                self.assertAlmostEqual(getattr(body, name), getattr(planar, name), delta=tolerance, msg=(rates, name))
        body.apply('stop')
        with self.assertRaises(ValueError):
            body.apply('wheels', rad_s=[9., 0., 0., 0.])
        body.place(1.9, 0., 0.)
        body.apply('drive', vx=.3, vy=0., wz=0.)
        for _ in range(8):
            body.step(.25)
        self.assertIsNotNone(body.contact)


    def torch_or_skip(self):
        try:
            import torch
        except ImportError:
            self.skipTest('torch is not installed')
        return torch

    def test_planar_torch(self):
        """The planar simulator in PyTorch computes what the numpy one does, walls and curved paths included."""
        torch = self.torch_or_skip()
        import batch
        import numpy as np
        rng = np.random.default_rng(5)
        count = 40
        start = [rng.uniform(-1.74, 1.74, count), rng.uniform(-1.74, 1.74, count), rng.uniform(-3., 3., count)]
        commands = rng.uniform(-.06, .06, (30, count, 3))*[1., 1., 5.]
        devices = ['cpu'] + (['cuda:0'] if torch.cuda.is_available() else [])
        for params in (None, rng.uniform(.3, 1.5, (count, 3))):  # ideal kinematics, then the traction model
            seen = []
            for bodies in [batch.PlanarBodies(count)] + [batch.PlanarBodies(count, batch.Torch(d)) for d in devices]:
                o = bodies.ops
                bodies.configure(params)
                states = [bodies.place(*start)]
                for i, command in enumerate(commands):
                    if i % 9 == 4:
                        bodies.stop()
                    else:
                        bodies.drive(o.array(command))
                    states.append(bodies.step(.25 if i % 2 else .1))
                seen.append([{k: o.numpy(v) for k, v in state.items()} for state in states])
            for other in seen[1:]:
                for a, b in zip(seen[0], other):
                    self.assertEqual(a['contact'].tolist(), b['contact'].tolist())
                    for key in batch.KEYS[:-1]:
                        np.testing.assert_allclose(a[key], b[key], atol=1e-9, err_msg=key)
            self.assertTrue(any(state['contact'].any() for state in seen[0]))  # some reached a wall

    def test_tensor_envs(self):
        """run.envs(tensors=True): tensors on run.torch_device in and out, the same numbers as numpy envs."""
        torch = self.torch_or_skip()
        import numpy as np
        _, model = app_io.require_model(self.io)
        run = s1_learning.Run(NS(engine='planar', seed=4, physics_generations=1, parallel=6, device='cpu'), model, None)
        try:
            seen = []
            for tensors in (False, True):
                envs = run.envs(tensors=tensors)
                self.assertEqual(envs.device, torch.device('cpu') if tensors else None)
                envs.reset(np.linspace(.9, 1.7, 6), torch.zeros(6) if tensors else 0., .3)
                envs.set('target', x=1.7, y=np.linspace(-1., 1., 6))
                rows, contacts = [], []
                for i in range(12):
                    x = envs.observe()
                    self.assertEqual(type(x), torch.Tensor if tensors else np.ndarray)
                    self.assertEqual(x.dtype, torch.float32 if tensors else np.float32)
                    y = 0.08*torch.ones(6, 2) if tensors else np.full((6, 2), .08)
                    envs.act(y)
                    envs.step(.25)
                    rows.append(np.asarray(x.cpu() if tensors else x))
                    contacts.append(np.asarray(envs.contact.cpu() if tensors else envs.contact).tolist())
                self.assertEqual(type(envs.x), torch.Tensor if tensors else np.ndarray)
                self.assertEqual(envs.contact.dtype, torch.bool if tensors else bool)
                seen.append((np.stack(rows), contacts))
                with self.assertRaises(ValueError):
                    envs.act(torch.full((6, 2), float('nan')) if tensors else np.full((6, 2), np.nan))
            np.testing.assert_allclose(seen[0][0], seen[1][0], atol=1e-6)
            self.assertEqual(seen[0][1], seen[1][1])
            self.assertTrue(any(map(any, seen[0][1])))  # driven into the east wall
        finally:
            run.close()

    def test_randomization(self):
        """Opt-in randomization: no setting changes nothing, each setting does what it says."""
        import batch
        import numpy as np
        _, model = app_io.require_model(self.io)

        def drive(settings, steps=8, seed=0, command=(.08, 0.)):
            envs = s1_learning.Envs(batch.PlanarBodies(4), model, 'planar', randomize=settings, seed=seed)
            envs.reset(0., np.linspace(-1., 1., 4), 0.)
            envs.set('target', x=1., y=0.)
            xs, observed = [], []
            for _ in range(steps):
                observed.append(envs.observe())
                envs.act(np.tile(command, (4, 1)))
                envs.step(.25)
                xs.append(envs.x.copy())
            return np.array(xs), np.array(observed)

        plain = drive(None)
        for empty in ({}, False, dict(friction=None)):
            same = drive(empty)
            self.assertTrue(np.array_equal(plain[0], same[0]) and np.array_equal(plain[1], same[1]), empty)
        np.testing.assert_allclose(plain[0][-1], .08*2)  # ideal kinematics: 2 s at 0.08 m/s
        # Observation noise: what the model sees, not the chassis. Reproducible for the same seed.
        noisy = drive(dict(observation_noise=.05), seed=3)
        self.assertTrue(np.array_equal(noisy[0], plain[0]))
        self.assertAlmostEqual(float((noisy[1] - plain[1]).std()), .05, delta=.015)
        self.assertTrue(np.array_equal(noisy[1], drive(dict(observation_noise=.05), seed=3)[1]))
        self.assertFalse(np.array_equal(noisy[1], drive(dict(observation_noise=.05), seed=4)[1]))
        # Action delay: a command reaches the chassis that many calls of act() later.
        late = drive(dict(action_delay=2))[0]
        np.testing.assert_allclose(late[:2], 0.)
        np.testing.assert_allclose(late[-1], .08*(2 - .5))
        spread = drive(dict(action_delay=[0, 3]), seed=1)[0]
        self.assertGreater(len({round(v, 6) for v in spread[-1]}), 1)  # one delay per chassis
        # Dynamics: nominal multipliers are the traction model, slower to start than ideal kinematics.
        nominal = drive(dict(friction=1.))[0][-1]
        np.testing.assert_allclose(nominal, .08*2 - .08*.1, atol=2e-3)  # 100 ms response
        weak = drive(dict(drive_force=.03), steps=8)[0][-1]
        slippery = drive(dict(friction=.1), steps=8)[0][-1]
        heavy = drive(dict(mass=4.), steps=8)[0][-1]
        for slower in (weak, slippery, heavy):
            self.assertTrue((slower < nominal - 5e-3).all(), slower)
        for bad in (dict(noise=1.), dict(friction=[1., .5]), dict(friction=0.), dict(action_delay=1.5),
                    dict(observation_noise=-1.), dict(observation_noise=[.1, .1]), dict(mass='x'), [1.]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                s1_learning.randomization(bad, inputs=5)
        envs = s1_learning.Envs(batch.Bodies('planar', 2), model, 'planar', randomize=dict(mass=[1., 2.]))
        with self.assertRaisesRegex(ValueError, 'ばらつきに対応していません'):
            envs.reset()

    def test_randomize_setting(self):
        """randomize in training.json reaches the envs and the manifest; run.randomize() replaces it."""
        self.torch_or_skip()
        import json
        train = self.project/'train.py'
        train.write_text(train.read_text().replace('generations=20, population=24', 'generations=1, population=3')
                         .replace('    return model\n    # USER CODE END train',
                                  '    run.log(setting=run.randomization, envs=run.envs(\'planar\', 2).randomize)\n'
                                  '    run.randomize(action_delay=1)\n'
                                  '    run.log(changed=run.envs(\'planar\', 2).randomize, off=run.envs(\'planar\', 2, randomize=False).randomize)\n'
                                  '    return model\n    # USER CODE END train'))
        settings = dict(observation_noise=.01, action_delay=[0, 2], friction=[.5, 1.], mass=[.9, 1.2], drive_force=1)
        (self.project/'training.json').write_text(json.dumps(dict(engine='mujoco', randomize=settings)))
        out = self.root/'randomized'
        s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar', '--device', 'cpu'])
        rows = [json.loads(line) for line in (out/'metrics.jsonl').read_text().splitlines()]
        wanted = dict(settings, drive_force=[1., 1.])
        self.assertEqual(s1_learning.load(out)['randomize'], wanted)
        self.assertIn(dict(setting=wanted, envs=wanted), rows)
        self.assertIn(dict(changed=dict(action_delay=[1, 1]), off=None), rows)
        (self.project/'training.json').write_text(json.dumps(dict(randomize=dict(friction=[2., 1.]))))
        self.forget()
        with self.assertRaisesRegex(SystemExit, 'training.json: randomize.friction'):
            s1_learning.main([str(self.project), '--output', str(self.root/'bad'), '--engine', 'planar'])
        self.assertFalse((self.root/'bad').exists())

    def test_isaac_walls_dt_and_randomization(self):
        """Isaac chassis stop at the wall square like the planar ones, refuse a dt that is not whole physics steps,
        and take the per-chassis friction, mass and drive force."""
        torch = self.torch_or_skip()
        import batch
        from s1_ros2.simulation import Simulation
        bodies = batch.IsaacBodies(FakeIsaac(3), 3)
        bodies.place(torch.tensor([1.5, 0., 0.]), torch.zeros(3), torch.zeros(3))
        bodies.drive(torch.tensor([[.3, 0., 0.], [-.3, 0., 0.], [0., .2, 0.]]))
        contacts = []
        for _ in range(12):
            state = bodies.step(.25)
            contacts.append(state['contact'].tolist())
        self.assertAlmostEqual(float(state['x'][0]), Simulation.limit, places=5)  # stopped at the east wall
        self.assertEqual(float(state['vx'][0]), 0.)
        self.assertEqual([row[0] for row in contacts].count(True), 1)     # reported once
        self.assertGreater(float(state['x'][1]), -Simulation.limit)       # still driving west
        self.assertEqual(bodies.target[0].tolist(), [0., 0., 0.])         # the wall clears the command
        bodies.drive(torch.tensor([[.1, 0., 0.]]*3))
        state = bodies.step(.25)
        self.assertFalse(bool(state['contact'][0]))                       # already at that wall
        self.assertAlmostEqual(float(state['x'][0]), Simulation.limit, places=5)
        for dt in (.12, .01, 0.):
            with self.assertRaisesRegex(ValueError, '0.05 秒の倍数'):
                bodies.step(dt)
        reached = []
        for params in (None, [[1., 1., 1.], [.1, 1., 1.], [1., 3., .2]]):
            bodies.configure(params)
            bodies.place(torch.zeros(3), torch.zeros(3), torch.zeros(3))
            bodies.drive(torch.tensor([[.2, 0., 0.]]*3))
            state = bodies.step(.5)
            reached.append(state['x'].tolist())
        self.assertEqual(reached[0][0], reached[1][0])  # multipliers of 1 change nothing
        self.assertLess(reached[1][1], reached[1][0] - .01)
        self.assertLess(reached[1][2], reached[1][0] - .01)

    def test_isaac_tensors_stay(self):
        """Tensor envs on Isaac take IsaacBodies' tensors as they are; numpy envs get numpy arrays."""
        torch = self.torch_or_skip()
        import contextlib
        from unittest import mock
        import engines
        import numpy as np
        _, model = app_io.require_model(self.io)

        @contextlib.contextmanager
        def fake(name, count=None, device='cpu'):
            yield FakeIsaac(count)

        run = s1_learning.Run(NS(engine='isaac', seed=1, physics_generations=1, parallel=3, device='cpu'), model, None)
        with mock.patch.object(engines, 'make_engine', fake):
            try:
                seen = []
                for tensors in (True, False):
                    envs = run.envs(tensors=tensors)
                    self.assertEqual(type(envs.bodies).__name__, 'IsaacBodies' if tensors else 'NumpyView')
                    envs.reset(0., 0., 0.)
                    envs.set('target', x=1., y=0.)
                    for _ in range(4):
                        envs.act(envs.observe()[:, 3:5]*.05)
                        envs.step(.25)
                    seen.append(np.asarray(envs.x))
                    self.assertEqual(type(envs.x), torch.Tensor if tensors else np.ndarray)
                np.testing.assert_allclose(seen[0], seen[1], atol=1e-6)
                self.assertGreater(float(seen[0].min()), .03)  # drove towards the target
            finally:
                run.close()

    def test_choose_device(self):
        """cpu and gpu are taken as asked (gpu falls back to the CPU without CUDA); auto follows the measurements."""
        choose = s1_learning.choose_device
        self.assertEqual(choose('cpu', 'isaac', 4096, True)[0], 'cpu')
        self.assertEqual(choose('gpu', 'planar', 16, True)[0], 'gpu')
        device, reason = choose('gpu', 'mujoco', 16, False)
        self.assertEqual(device, 'cpu')
        self.assertIn('CPU で計算します', reason)
        for engine in ('planar', 'mujoco', 'isaac'):
            for parallel in (1, 16, 256, 4096, 8192, 65536):
                if parallel > s1_learning.PARALLEL[engine]:
                    continue
                device, reason = choose('auto', engine, parallel, False)
                self.assertEqual(device, 'cpu')
                self.assertIn('CPU で計算します', reason)
                limit = s1_learning.AUTO_GPU[engine]
                device, reason = choose('auto', engine, parallel, True)
                wanted = 'gpu' if limit is not None and parallel >= limit else 'cpu'
                self.assertEqual(device, wanted, (engine, parallel))
                self.assertIn(str(parallel), reason)
        # Where the GPU would pay off but PyTorch is the CPU build, auto says how to get the CUDA build.
        big = s1_learning.AUTO_GPU['planar']
        self.assertIn('S1_SIM_TORCH=cu128', choose('auto', 'planar', big, False, cuda_build=False)[1])
        self.assertNotIn('S1_SIM_TORCH', choose('auto', 'planar', 16, False, cuda_build=False)[1])
        self.assertIn('S1_SIM_TORCH=cu128', choose('gpu', 'planar', 16, False, cuda_build=False)[1])

    def test_kit_device(self):
        """isaac_train starts Kit on the device s1_learning will use, also after the CPU fallback."""
        torch = self.torch_or_skip()
        from unittest import mock
        import isaac_train
        for cuda, options, wanted in ((False, ['--device', 'gpu'], 'cpu'), (True, ['--device', 'gpu'], 'cuda:0'),
                                      (True, ['--device', 'cpu'], 'cpu'), (False, [], 'cpu'),
                                      (True, ['--parallel', '16', '--device', 'auto'], 'cpu')):
            with mock.patch.object(torch.cuda, 'is_available', return_value=cuda):
                self.assertEqual(isaac_train.kit_device(options), wanted, (cuda, options))

    def test_isaac_failure_cleanup(self):
        """A failed Isaac training empties its result folder (a mount), folders inside included."""
        self.torch_or_skip()
        out = self.root/'isaac-result'
        out.mkdir()
        train = self.project/'train.py'
        train.write_text(train.read_text().replace(
            '    model = Model().to(run.torch_device)',
            f'    (Path({str(out)!r})/"cache/deep").mkdir(parents=True)\n'
            f'    (Path({str(out)!r})/"partial.txt").write_text("x")\n'
            '    raise ValueError("training failed")\n    model = Model().to(run.torch_device)')
            .replace('import torch\n', 'import torch\nfrom pathlib import Path\n', 1))
        with self.assertRaisesRegex(ValueError, 'training failed'):
            s1_learning.main([str(self.project), '--output', str(out), '--engine', 'isaac', '--device', 'cpu'])
        self.assertTrue(out.is_dir())
        self.assertEqual(list(out.iterdir()), [])

    def test_mujoco_randomization(self):
        """MuJoCo workers take the multipliers; nominal ones give exactly the unrandomized result."""
        try:
            import mujoco  # noqa: F401
        except ImportError:
            self.skipTest('Run in s1-sim to test MuJoCo')
        import batch
        import numpy as np
        workers = batch.Workers('mujoco', 2, processes=2)
        try:
            ends = []
            for params in (None, np.ones((2, 3)), [[.05, 1., 1.], [1., 1., .1]]):
                workers.configure(params)
                workers.place(np.zeros(2), np.zeros(2), np.zeros(2))
                workers.drive(np.tile([.15, 0., 0.], (2, 1)))
                for _ in range(4):
                    state = workers.step(.25)
                ends.append(state['x'])
            self.assertEqual(ends[0].tolist(), ends[1].tolist())
            self.assertTrue((ends[2] < ends[0] - .01).all(), ends)
        finally:
            workers.close()

    def test_mujoco_camera(self):
        """With a ball world, observe() of an image model is the camera frame: red where the ball is in view."""
        try:
            import mujoco  # noqa: F401
        except ImportError:
            self.skipTest('Run in s1-sim to test MuJoCo')
        import numpy as np
        self.io.write_text("""robot: s1
inputs: {camera_yuy2: /camera/image_yuy2}
outputs: {cmd_vel: /cmd_vel}
timers: {control: 50}
model:
  inputs: [camera_yuy2.data.*]
  outputs: [cmd_vel.linear.x, cmd_vel.angular.z]
  trigger: camera_yuy2
""")
        _, model = app_io.require_model(self.io)
        run = s1_learning.Run(NS(engine='planar', seed=1, physics_generations=1, parallel=2, device='cpu'), model, None)
        try:
            for engine, world in (('planar', 'ball'), ('mujoco', 'arena')):
                with self.assertRaises(ValueError):
                    run.envs(engine, world=world)
            plain = run.envs('planar')
            plain.reset()
            with self.assertRaisesRegex(ValueError, 'MuJoCo'):
                plain.ball(.9, 0.)
            envs = run.envs('mujoco', world='ball')
            envs.reset(0., 0., [0., np.pi])  # the second chassis faces away from the ball
            with self.assertRaisesRegex(ValueError, 'envs.ball'):
                envs.observe()
            with self.assertRaises(ValueError):
                envs.ball(2.5, 0.)
            envs.ball(.9, [.15, .15])
            frames = envs.observe()
            self.assertEqual((frames.shape, frames.dtype), ((2, 360*1280), np.float32))
            red = frames.reshape(2, 360, 320, 4)[..., 3]  # V of every two pixels
            self.assertGreater(red[0].max(), 200.)
            self.assertLess(red[1].max(), 150.)
            column = np.argwhere(red[0] > 200.)[:, 1].mean()*2
            self.assertTrue(200. < column < 320., column)  # left of the image centre: the ball is at y = +0.15 m
            np.testing.assert_allclose(envs.ball_y, [.15, .15])
            envs.act(np.array([[.2, 0.], [0., 0.]], np.float32))
            envs.step(.5)
            self.assertGreater(envs.x[0], .05)
            self.assertGreater(envs.observe().reshape(2, 360, 320, 4)[0, ..., 3].max(), 200.)  # the ball stays
            # marker(): where the ball is in each image, as local/ball carries it
            envs.reset(0., 0., [0., np.pi])
            with self.assertRaisesRegex(ValueError, 'envs.ball'):
                envs.marker()
            envs.ball(.9, [.15, .15])
            marker = envs.marker()
            self.assertEqual(marker.shape, (2, 4))
            self.assertEqual(marker[1].tolist(), [1., 0., 0., 0.])  # not in view: REMOVE and zeros
            action, x, y, scale = marker[0]
            self.assertEqual(action, 0.)
            self.assertTrue(200. < x < 320. and 180. < y < 360. and 25. < scale < 60., marker[0])
            red = envs.observe().reshape(2, 360, 320, 4)[0, ..., 3]
            self.assertLess(abs(np.argwhere(red > 200.)[:, 1].mean()*2 - x), 6.)  # the red pixels of the frame
            envs.ball(1.3, [0., 0.])
            self.assertLess(envs.marker()[0, 3], scale)  # farther: smaller
        finally:
            run.close()

    def test_mujoco_ball_signal(self):
        """In a ball world the input ball is what a perfect detector publishes, and a detector's outputs move nothing."""
        try:
            import mujoco  # noqa: F401
        except ImportError:
            self.skipTest('Run in s1-sim to test MuJoCo')
        import numpy as np
        self.io.write_text("""robot: s1
inputs: {ball: /local/ball}
outputs: {cmd_vel: /cmd_vel}
timers: {control: 50}
model:
  inputs: [ball.action, ball.position.x, ball.scale]
  outputs: [cmd_vel.linear.x, cmd_vel.angular.z]
""")
        _, model = app_io.require_model(self.io)
        run = s1_learning.Run(NS(engine='planar', seed=1, physics_generations=1, parallel=2, device='cpu'), model, None)
        try:
            plain = run.envs('planar')
            plain.reset()
            with self.assertRaisesRegex(ValueError, 'envs.set'):
                plain.observe()  # without a ball world the input is the user's to set
            envs = run.envs('mujoco', world='ball')
            envs.reset(0., 0., [0., np.pi])
            envs.ball(.9, [.15, .15])
            x = envs.observe()
            self.assertEqual((x.shape, x.dtype), ((2, 3), np.float32))
            np.testing.assert_allclose(x, envs.marker()[:, [0, 1, 3]], rtol=1e-6)
            self.assertEqual(x[1].tolist(), [1., 0., 0.])
        finally:
            run.close()
        self.io.write_text("""robot: s1
inputs: {camera_yuy2: /camera/image_yuy2}
outputs: {ball: /local/ball}
timers: {detect: 50}
model:
  inputs: [camera_yuy2.data.*]
  outputs: [ball.action, ball.position.x, ball.position.y, ball.scale]
  trigger: camera_yuy2
""")
        _, model = app_io.require_model(self.io)
        run = s1_learning.Run(NS(engine='planar', seed=1, physics_generations=1, parallel=2, device='cpu'), model, None)
        try:
            envs = run.envs('mujoco', world='ball')  # a detector: trained against marker(), never acts
            envs.reset()
            envs.ball(.9, 0.)
            self.assertEqual(envs.observe().shape, (2, 360*1280))
        finally:
            run.close()
        # The generated node says "not seen" without a model output, and nothing before its first image.
        policy = app_io.policy_header(*app_io.require_model(self.io))
        self.assertIn('if (unseen) y[0] = 1;', policy)
        self.assertIn('if (!started) return;', policy)


if __name__ == '__main__':
    unittest.main()

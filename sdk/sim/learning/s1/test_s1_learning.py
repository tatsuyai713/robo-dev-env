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
GUIDE = Path(__file__).resolve().parents[4]/'docs/MD/User/RoboMaster-S1/02-project.md'


class FakeIsaac:
    """Stands in for engines.Isaac: the Isaac Lab calls IsaacBody makes, on a plain rigid body integrator.

    Checks the commands, frames and signs of IsaacBody. It cannot check Isaac Lab itself.
    """
    count, dt = 2, .05

    def __init__(self):
        import torch
        from engines import Isaac
        self.mass, self.inertia, self.turn = Isaac.mass, Isaac.inertia, Isaac.turn
        self.origins = torch.tensor([[0., 0.], [5., 0.]])
        self.rollers = torch.tensor([[1., -1.], [1., 1.], [1., 1.], [1., -1.]])
        self.robot = self.sim = self
        self.data = NS(default_root_state=torch.zeros(self.count, 13), root_pos_w=torch.zeros(self.count, 3),
                       root_quat_w=torch.zeros(self.count, 4), root_lin_vel_b=torch.zeros(self.count, 3),
                       root_ang_vel_b=torch.zeros(self.count, 3))
        self.yaw = torch.zeros(self.count)

    def write_root_state_to_sim(self, state):
        import torch
        self.data.root_pos_w = state[:, :3].clone()
        self.yaw = 2*torch.atan2(state[:, 6], state[:, 3])
        self.data.root_lin_vel_b = torch.zeros(self.count, 3)
        self.data.root_ang_vel_b = torch.zeros(self.count, 3)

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
        for bodies in (batch.Workers('planar', count, processes=2), batch.Bodies('planar', count)):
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
        self.assertIn('std::chrono::milliseconds(20), [this] { control(); }', (app/'node.hpp').read_text())
        self.assertIn('inline void App::report() {\n    // USER CODE BEGIN report\n    // USER CODE END report', (app/'app.hpp').read_text())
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
        self.ros2_build(app)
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

    def test_model_must_export(self):
        """A model whose forward() cannot become ONNX, or returns the wrong shape, fails at the end of training."""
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
            with self.assertRaisesRegex(ValueError, message):
                s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar'])
            self.assertFalse(out.exists())

    def ros2_build(self, app):
        """The generated app must also build with ROS 2's own rclcpp."""
        import os
        import subprocess
        setup = '/opt/ros/jazzy/setup.bash'
        if not os.path.exists(setup) or not shutil.which('cmake'):
            return
        if 'set(ROBOT_ROS2_PACKAGES robomaster_msgs)' in (app/'signals.cmake').read_text():
            # robomaster_msgs is not part of ROS 2: use the workspace this repository builds for it
            overlay = Path(__file__).resolve().parents[4]/'dev-env/artifacts/s1-ros2-jazzy/install/local_setup.bash'
            if not overlay.is_file():
                return
            setup = f'{setup} && source {overlay}'
        shutil.copyfile(app_io.TEMPLATE/'CMakeLists.txt', app/'CMakeLists.txt')
        build = self.root/'ros2'
        result = subprocess.run(['bash', '-c', f'source {setup} && cmake -S "{app}" -B "{build}" && cmake --build "{build}"'],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout[-3000:] + result.stderr[-3000:])
        self.assertTrue((build/'s1_app').is_file())

    def test_no_sdk_api_in_generated_code(self):
        text = app_io.io_template(False).replace('\n  # ', '\n  ')
        self.io.write_text(text)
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
        app.write_text(app.read_text().replace('    // USER CODE BEGIN slow\n    // USER CODE END slow\n', mine))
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
                self.assertEqual(started, [('isaac', 2, 'cpu')])  # one scene for the whole run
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
        """The GPU is preferred. Where PyTorch cannot use CUDA the run falls back to the CPU and records that."""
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
            if wanted == 'cpu':
                self.assertEqual(used, 'cpu')
                self.assertNotIn('CPU で計算します', shown.getvalue())
            elif torch.cuda.is_available():
                self.assertEqual(used, 'gpu')
            else:  # asked for (or defaulted to) the GPU where there is none
                self.assertEqual(used, 'cpu')
                self.assertIn('CPU で計算します', shown.getvalue())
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
        guide = guide[guide.index('## 4　'):guide.index('## 5　')]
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
        self.ros2_build(app)

        self.isaac_follows()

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


if __name__ == '__main__':
    unittest.main()

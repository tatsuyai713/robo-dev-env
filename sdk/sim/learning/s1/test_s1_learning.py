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
            self.assertEqual((run.device, run.isaac_device), ('cpu', 'cpu'))  # the default
            gpu = s1_learning.Run(NS(engine='isaac', seed=1, physics_generations=1, parallel=2, device='gpu'), model, None)
            self.assertEqual((gpu.device, gpu.isaac_device), ('gpu', 'cuda:0'))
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
        guide = GUIDE.read_text()
        guide = guide[guide.index('## 4　'):guide.index('## 5　')]
        code = lambda language: re.findall(rf'```{language}\n(.*?)```', guide, re.S)
        shutil.rmtree(self.project)
        self.project.mkdir()
        text = app_io.io_template(True)
        for name in ('pose', 'imu', 'cmd_vel'):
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
        train = self.project/'train.py'
        train.write_text(train.read_text().replace('generations=20, population=24', 'generations=8, population=16'))
        out = self.root/'result'
        s1_learning.main([str(self.project), '--output', str(out), '--engine', 'planar', '--seed', '43'])
        evaluation = s1_learning.load(out)['evaluation']
        self.assertEqual(evaluation['successes'], evaluation['episodes'])
        app = self.root/'app'
        app.mkdir()
        s1_learning.export_app(out, app)
        hpp = app/'app.hpp'
        for block in code('cpp'):  # the app-side change of the guide
            if {m[1] for m in app_io.USER.finditer(block)} & {'includes', 'control'}:
                hpp.write_text(app_io.keep_user_code(hpp.read_text(), block)[0])
        self.assertIn('std::clamp(y[0]', hpp.read_text())
        app_io.generate_app(app, check=True)
        self.ros2_build(app)

        self.isaac_follows(evaluation)

    def isaac_follows(self, evaluation):
        """The guide's model, trained on the planar simulator, also turns the Isaac chassis to its target."""
        try:
            import torch
        except ImportError:
            return
        import engines
        import train
        from model import Model
        _, model = app_io.require_model(self.io)
        theta = Model()
        theta.load_state_dict(torch.load(self.root/'result/model.pt'))
        import batch
        import numpy as np
        envs = s1_learning.Envs(batch.IsaacBodies(FakeIsaac(), 2), model, 'isaac')
        for yaw in ([0., 3.], [-2., 1.]):
            train.episodes(theta, envs, dict(x=np.array([.2, -.4]), y=np.array([-.3, .5]), yaw=np.array(yaw)))
            self.assertLess(np.abs(train.heading_error(envs)).max(), .1, yaw)
            self.assertLess(np.abs(envs.x - [.2, -.4]).max() + np.abs(envs.y - [-.3, .5]).max(), .02)  # turn on the spot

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

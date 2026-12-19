"""model.trigger of io.yaml: generated apps run the model when the designated input arrives.

The node calls the model's timer function on that input, thinned out to the timer's period, and the timer
only covers a late input. Apps generated before (timer only) still pass the build check and are brought
over by project migrate. The decimation itself is compiled and driven with a fake clock when g++ exists.
"""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'policy'))
import app_io  # noqa: E402
import duck_app_io  # noqa: E402

DUCK_IO = SDK/'policy/duck_app/examples/goal/io.yaml'
S1_IO = SDK/'policy/s1_app/examples/goal/io.yaml'


class Trigger(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def io(self, source, extra=''):
        text = source.read_text()
        path = self.dir/'io.yaml'
        path.write_text(text + extra)
        return path

    def test_default_is_the_position_input(self):
        self.assertEqual(app_io.parse_all(self.io(DUCK_IO), 'microduck')[1]['trigger'], 'odom')
        self.assertEqual(app_io.parse_all(self.io(S1_IO), 's1')[1]['trigger'], 'pose')
        self.assertIsNone(app_io.parse_all(self.io(DUCK_IO, '  trigger: timer\n'), 'microduck')[1]['trigger'])
        self.assertEqual(app_io.parse_all(self.io(DUCK_IO, '  trigger: target\n'), 'microduck')[1]['trigger'], 'target')
        for bad in ('imu', 'odom.pose', '5'):
            with self.subTest(trigger=bad), self.assertRaises(ValueError):
                app_io.parse_all(self.io(DUCK_IO, f'  trigger: {bad}\n'), 'microduck')
        # the model interface recorded with a training result does not change
        model = app_io.parse_all(self.io(DUCK_IO), 'microduck')[1]
        self.assertEqual(set(app_io.describe(model)), {'inputs', 'outputs', 'timeout_ms'})

    def test_invalid_timeout_cannot_silently_restore_defaults(self):
        for source, robot in ((DUCK_IO, 'microduck'), (S1_IO, 's1')):
            for value in ('0', 'false', '[]', 'null', '{default: 0}', '{default: true}'):
                with self.subTest(robot=robot, value=value), self.assertRaisesRegex(ValueError, 'model.timeout_ms'):
                    path = self.io(source)
                    lines = [f'  timeout_ms: {value}' if line.startswith('  timeout_ms:') else line
                             for line in path.read_text().splitlines()]
                    path.write_text('\n'.join(lines))
                    app_io.parse_all(path, robot)

    def app(self, source, robot, extra=''):
        folder = self.dir/'app'
        folder.mkdir(exist_ok=True)
        shutil.copyfile(self.io(source, extra), folder/'io.yaml')
        (folder/'model.hpp').write_text('// model\n')
        return folder

    def generate(self, folder, robot, check=False):
        if robot == 'microduck':
            return duck_app_io.generate_app(folder, check)
        return app_io.generate_app(folder, check)

    def test_node_runs_the_model_on_the_trigger(self):
        for source, robot, trigger, ms in ((DUCK_IO, 'microduck', 'odom', 100), (S1_IO, 's1', 'pose', 50)):
            with self.subTest(robot=robot):
                folder = self.app(source, robot)
                info = self.generate(folder, robot)
                self.assertEqual((info['trigger'], info['timer_only_template']), (trigger, False))
                node = (folder/'node.hpp').read_text()
                self.assertIn(f'{trigger}_ns_ = now().nanoseconds(); control_on_input_(); '
                              f'if (on_{trigger}_) on_{trigger}_(*msg); }});', node)
                self.assertIn(f'create_wall_timer(std::chrono::milliseconds({ms}), [this] {{ control_on_timer_(); }});', node)
                self.assertIn(f'static constexpr int64_t control_period_ns_ = {ms}000000LL;', node)
                self.assertIn('policy::step(*this);', (folder/'app.hpp').read_text())
                self.assertIn(f'{trigger} を受信したときに呼ばれます', (folder/'app.hpp').read_text())
                shutil.rmtree(folder)
        folder = self.app(DUCK_IO, 'microduck', '  trigger: timer\n')
        self.generate(folder, 'microduck')
        node = (folder/'node.hpp').read_text()
        self.assertIn('[this] { control(); });', node)
        self.assertNotIn('on_input', node)

    def test_timer_only_apps_still_build_and_migrate(self):
        folder = self.app(DUCK_IO, 'microduck', '  trigger: timer\n')
        self.generate(folder, 'microduck')  # what the earlier template wrote
        (folder/'io.yaml').write_text(DUCK_IO.read_text())  # io.yaml as before: no trigger line
        app = folder/'app.hpp'
        mine = '    // USER CODE BEGIN control\n    policy::step(*this);  // mine\n    // USER CODE END control\n'
        app.write_text(app.read_text().replace(
            '    // USER CODE BEGIN control\n    policy::step(*this);  // 入力を読む → 学習済みモデル → 出力を送信\n'
            '    // USER CODE END control\n', mine))
        before = {p.name: p.read_text() for p in folder.iterdir()}
        info = self.generate(folder, 'microduck', check=True)  # the build's check passes as it is
        self.assertEqual((info['timer_only_template'], info['trigger']), (True, None))
        out = []
        self.assertFalse(app_io.migrate_trigger(folder, duck_app_io.generate_app, 'duck', dry_run=True, out=out.append))
        self.assertIn('odom の受信で呼ぶ', out[0])
        self.assertEqual({p.name: p.read_text() for p in folder.iterdir()}, before)  # dry run writes nothing
        self.assertTrue(app_io.migrate_trigger(folder, duck_app_io.generate_app, 'duck', out=out.append))
        self.assertIn('control_on_input_', (folder/'node.hpp').read_text())
        self.assertIn(mine, app.read_text())  # the user's region stays
        self.assertFalse(self.generate(folder, 'microduck', check=True)['timer_only_template'])
        self.assertTrue(app_io.migrate_trigger(folder, duck_app_io.generate_app, 'duck', out=out.append))  # current
        # an app whose generated parts are stale for another reason is not taken for a timer-only one
        (folder/'node.hpp').write_text((folder/'node.hpp').read_text().replace('control_on_timer_(); });', ''))
        with self.assertRaises(ValueError):
            self.generate(folder, 'microduck', check=True)

    @unittest.skipUnless(shutil.which('g++'), 'g++ is not installed')
    def test_decimation_with_a_fake_clock(self):
        """50 Hz input with jitter and 100 ms: every 5th input. 20 Hz and 50 ms: every input. Input lost: the timer."""
        for period, input_ms in ((100, 20), (50, 50)):
            with self.subTest(period=period):
                source = self.dir/f't{period}.cpp'
                source.write_text(HARNESS.replace('MEMBERS', '\n'.join(app_io.trigger_members('control', 'odom', period))))
                binary = self.dir/f't{period}'
                subprocess.run(['g++', '-std=c++17', '-O1', '-o', str(binary), str(source)], check=True)
                us = [int(v) for v in subprocess.run([str(binary), str(input_ms)], capture_output=True, text=True,
                                                     check=True).stdout.split()]
                live = [c for c in us if c < 2000000]
                gaps = [b - a for a, b in zip(live, live[1:])]
                self.assertTrue(all(abs(gap - period*1000) <= 3000 for gap in gaps), gaps)
                self.assertAlmostEqual(len(live), 2000//period, delta=1)
                # inputs stop at 2 s: the timer takes over 1.5 to 2.5 periods after the last one, then every period
                after = [c for c in us if c >= 2000000]
                self.assertTrue(1.5*period*1000 <= after[0] - live[-1] <= 2.6*period*1000, (live[-1], after[:3]))
                self.assertTrue(all(abs(b - a - period*1000) < 1000 for a, b in zip(after, after[1:])), after[:5])


# The generated members in a class with a fake clock: inputs every N ms (+-1.5 ms jitter) until 2 s, the timer
# from 37 ms on at its period, until 3 s. Prints the times (us) at which control() ran.
HARNESS = '''
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
namespace rclcpp { struct TimerBase { using SharedPtr = void*; }; }
struct Clock { int64_t v; int64_t nanoseconds() const { return v; } };
struct App {
    int64_t t = 0;
    std::vector<int64_t> calls;
    Clock now() const { return {t}; }
    void control() { calls.push_back(t); }
MEMBERS
};
int main(int argc, char** argv) {
    const int64_t ms = 1000000, input = std::atoll(argv[1]) * ms, end = 3000 * ms, lost = 2000 * ms;
    App app;
    int64_t next_input = 3 * ms, next_timer = 37 * ms;
    std::srand(1);
    while (app.t < end) {
        const int64_t t = std::min(next_input, next_timer);
        app.t = t;
        if (t == next_input) {
            if (t < lost) app.control_on_input_();
            next_input += input + (std::rand() % 3001 - 1500) * 1000;
        } else {
            app.control_on_timer_();
            next_timer += App::control_period_ns_;
        }
    }
    for (int64_t c : app.calls) std::printf("%lld\\n", (long long)(c / 1000));
}
'''


if __name__ == '__main__':
    unittest.main()

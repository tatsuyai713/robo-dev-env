"""duck sim APP's terminal filter (sdk/tools/duck_sim_output.py): what is shown, what goes only to the log."""
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import duck_sim_output as out  # noqa: E402

SESSION = '''\
 Container robot-dev-env-router-1 Running 
 Container robot-dev-robotd-session Created 
artifacts/bin/yocto/x86_64/simapp_a SHA256=431d
[duck_bridge] duck_bridge 1.0 starting: node /sim/duck_bridge, robotd /tmp/x/robotd.sock
[duck_bridge] waiting for robotd (/tmp/x/robotd.sock: No such file or directory)
\x1b[2m2026-12-19T00:38:34.771027Z\x1b[0m \x1b[33m WARN\x1b[0m ThreadId(11) \x1b[2mzenoh::net::runtime::orchestrator\x1b[0m: Scouting delay elapsed before start conditions are met.
[INFO] [1797640714.778654918] [rosbag2_recorder]: Subscribed to topic '/sim/tf'
== duck 0: daemon connected from ('127.0.0.1', 47574)
Connected to /tmp/x/robotd.sock. Recording /robo-dev-env/workspace/microduck/results/recordings/r
2026-12-19T00:38:35.999993Z  WARN duck_control::safety: intents went stale — the velocity command is zeroed intent_age_ms=507
\x1b[0;37m[INFO]\x1b[0m [2026-12-19 00:38:36.224] [app_a]: 動いています
2026-12-19T00:38:36.979632Z  WARN duck_control::safety: intents went stale — the velocity command is zeroed intent_age_ms=1486
2026-12-19T00:38:37.000000Z ERROR robotd: something broke
2026-12-19T00:38:34.100000Z  WARN robotd: posture: seated at torque on — ramping to the seat height=40% tilt=0°
2026-12-19T00:38:34.200000Z  WARN Watchdog Validator ThreadId(9) zenoh_shm::watchdog::periodic_task: Some("Watchdog Validator"): error setting scheduling priority for thread: OS(1), will run with priority 0.
2026-12-19T00:38:34.300000Z  WARN robotd::imu: IMU sample late age_ms=250
[duck_bridge] warning: 2 publishers on microduck/cmd_vel. LWRCL cannot tell their samples apart
plain output of the app
SIGINT/SIGTERM received, shutting down...
MCAP /robo-dev-env/workspace/microduck/results/recordings/r/r_0.mcap
'''


class Filter(unittest.TestCase):
    def run_session(self, verbose=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        terminal = io.StringIO()
        sink = out.SimOutput(Path(tmp.name)/'s/sim.log', verbose, terminal)
        for line in SESSION.splitlines(keepends=True):
            sink(line.encode())
        sink.close()
        return terminal.getvalue(), sink

    def test_default(self):
        shown, sink = self.run_session()
        self.assertEqual(sink.mcap, '/robo-dev-env/workspace/microduck/results/recordings/r/r_0.mcap')
        for hidden in ('Container', 'SHA256', 'starting', 'waiting for robotd', 'Scouting', 'rosbag2', '== duck',
                       'Connected to', 'SIGINT', 'MCAP /', 'posture: seated', 'Watchdog Validator'):
            self.assertNotIn(hidden, shown)
        for kept in ('[app_a]: 動いています', 'ERROR robotd: something broke', '2 publishers', 'plain output of the app',
                     'WARN robotd::imu: IMU sample late'):  # a WARN not on the routine list is shown
            self.assertIn(kept, shown)
        self.assertNotIn('intents went stale — the velocity command is zeroed intent_age', shown)
        self.assertEqual(shown.count('メモ: robotd の「intents went stale'), 1)  # explained once
        log = sink.path.read_text()
        self.assertEqual(log.count('intents went stale'), 2)  # every line stays in the log
        self.assertIn('Scouting delay', log)
        self.assertTrue(sink.tail(3)[-1].startswith('MCAP '))

    def test_verbose(self):
        shown, _ = self.run_session(verbose=True)
        self.assertEqual(shown, SESSION)

    def test_muted_after_interrupt(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        terminal = io.StringIO()
        sink = out.SimOutput(Path(tmp.name)/'sim.log', False, terminal)
        sink(b'plain\n', True)
        sink(b'MCAP /x/y_0.mcap\n', True)
        self.assertEqual(terminal.getvalue(), '')
        self.assertEqual(sink.mcap, '/x/y_0.mcap')  # the path is still known after Ctrl-C

    def test_mcap_path_with_spaces(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        terminal = io.StringIO()
        sink = out.SimOutput(Path(tmp.name)/'sim.log', False, terminal)
        sink(b'MCAP /home/a user/my work/r/r_0.mcap\n')
        self.assertEqual(sink.mcap, '/home/a user/my work/r/r_0.mcap')
        self.assertEqual(terminal.getvalue(), '')

    def test_benign_warn_list(self):
        self.assertFalse(out.shown('2026-12-19T00:38:34.1Z  WARN robotd::sound: no voice bank — sounds are skipped'))
        self.assertFalse(out.shown('2026-12-19T00:38:34.1Z  WARN robotd: control loop running joints=14 hz=50.0'))
        self.assertTrue(out.shown('2026-12-19T00:38:34.1Z  WARN robotd: joint 3 over temperature'))
        self.assertFalse(out.shown('2026-12-19T00:38:34.1Z  INFO robotd: anything'))

    def test_build(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        terminal = io.StringIO()
        sink, kept = out.build_filter(Path(tmp.name)/'build.log', False, terminal)
        lines = ['-- Configuring done (0.2s)\n', '[1/5] Building CXX object main.cpp.o\n',
                 'workspace/microduck/app/a/app.hpp:17:9: warning: unused variable ‘x’ [-Wunused-variable]\n',
                 '   17 |     int x;\n', '      |         ^\n', '[5/5] Linking CXX executable simapp_a\n',
                 '100% tests passed, 0 tests failed out of 1\n']
        for line in lines:
            sink(line)
        sink.close()
        self.assertEqual(terminal.getvalue(), ''.join(lines[2:5]))
        self.assertEqual(kept, lines)
        self.assertEqual((Path(tmp.name)/'build.log').read_text(), ''.join(lines))


if __name__ == '__main__':
    unittest.main()

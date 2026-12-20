"""s1 teleop / duck teleop without ROS or a robot: keys, hold timing (fake clock), limits, terminal restore, refusals."""
import fcntl
import io
import math
import os
from pathlib import Path
import pty
import signal
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest import mock

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK/'tools'))
sys.path.insert(1, str(SDK))  # observation.observe
import teleop_core as core
import robot_teleop


class Keys(unittest.TestCase):
    def test_letters_arrows_and_shift_arrows(self):
        self.assertEqual(core.decode('w\x1b[A\x1b[1;2D q'), ['w', 'up', 'S-left', ' ', 'q'])
        self.assertEqual(core.decode('\x1bOB'), ['down'])

    def test_unknown_sequences_are_one_key(self):
        self.assertEqual(core.decode('\x1b[15~w'), ['unknown', 'w'])
        self.assertEqual(core.decode('\x1b'), ['esc'])

    def test_s1_mapping(self):
        d = core.Driver(core.S1)
        for key, axis, sign in (('w', 'vx', 1), ('up', 'vx', 1), ('s', 'vx', -1), ('a', 'wz', 1), ('right', 'wz', -1),
                                ('z', 'vy', 1), ('D', 'vy', -1), ('S-left', 'vy', 1), ('i', 'pitch', -1),
                                ('k', 'pitch', 1), ('j', 'yaw', 1), ('l', 'yaw', -1)):
            d.stop_all()
            d.key(key, 0.0)
            command = d.command(0.01)
            self.assertEqual(math.copysign(1, command[axis]), sign, key)
            self.assertEqual([a for a, v in command.items() if v], [axis], key)

    def test_default_speeds(self):
        d = core.Driver(core.S1)
        d.key('w', 0)
        d.key('a', 0)
        c = d.command(0.01)
        self.assertAlmostEqual(c['vx'], 0.3)
        self.assertAlmostEqual(c['wz'], math.radians(60))
        duck = core.Driver(core.DUCK)
        duck.key('w', 0)
        self.assertAlmostEqual(duck.command(0.01)['vx'], 0.25)

    def test_actions(self):
        d = core.Driver(core.S1)
        self.assertEqual(d.key('q', 0), core.QUIT)
        self.assertEqual(d.key('\x03', 0), core.QUIT)
        self.assertEqual(d.key('?', 0), core.HELP)
        self.assertIsNone(d.key('x', 0))  # unused keys do nothing


class Timing(unittest.TestCase):
    def test_a_tap_moves_until_the_repeat_would_start_then_stops(self):
        d = core.Driver(core.S1)
        d.key('w', 10.0)
        self.assertGreater(d.command(10.59)['vx'], 0)
        self.assertEqual(d.command(10.61)['vx'], 0)

    def test_held_key_keeps_moving_and_stops_shortly_after_the_last_repeat(self):
        d = core.Driver(core.S1)
        t = 0.0
        d.key('w', t)
        t = 0.5                     # the keyboard's repeat delay
        while t < 3.0:
            d.key('w', t)
            self.assertGreater(d.command(t+0.01)['vx'], 0)
            t += 0.033
        last = t-0.033
        self.assertGreater(d.command(last+0.19)['vx'], 0)
        self.assertEqual(d.command(last+0.201)['vx'], 0)   # released: zero within REPEAT_HOLD_S

    def test_repeat_delay_is_learned(self):
        d = core.Driver(core.S1)
        d.key('w', 0.0)
        d.key('w', 0.25)            # a fast repeat delay
        self.assertAlmostEqual(d.learned, 0.35)
        d.stop_all()
        d.key('w', 5.0)
        self.assertEqual(d.command(5.36)['vx'], 0)       # the next tap uses the learned wait

    def test_slow_repeat_delay_does_not_stall_twice(self):
        d = core.Driver(core.S1)
        d.key('w', 0.0)
        d.command(0.61)              # first wait over, stopped
        d.key('w', 0.66)             # X default repeat delay: treated as the first repeat
        self.assertAlmostEqual(d.learned, 0.76)
        self.assertGreater(d.command(0.7)['vx'], 0)

    def test_space_stops_at_once_and_forgets_the_hold(self):
        d = core.Driver(core.S1)
        d.key('w', 0.0)
        d.key('w', 0.5)
        self.assertEqual(d.key(' ', 0.52), core.STOP)
        self.assertEqual(d.command(0.53)['vx'], 0)
        d.key('w', 0.6)              # a press after Space is a new press, not a repeat
        self.assertGreater(d.command(1.0)['vx'], 0)

    def test_two_axes_expire_separately(self):
        d = core.Driver(core.S1)
        d.key('w', 0.0)
        d.key('a', 0.1)
        c = d.command(0.2)
        self.assertTrue(c['vx'] and c['wz'])
        self.assertEqual(d.command(0.65)['vx'], 0)
        self.assertNotEqual(d.command(0.65)['wz'], 0)

    def test_opposite_key_replaces_the_direction(self):
        d = core.Driver(core.S1)
        d.key('w', 0.0)
        d.key('s', 0.1)
        self.assertLess(d.command(0.2)['vx'], 0)


class Limits(unittest.TestCase):
    def test_levels_never_exceed_the_robot_limits(self):
        for profile in (core.S1, core.DUCK):
            for level in range(len(profile.levels)):
                d = core.Driver(profile, level=level)
                for key in profile.axes:
                    d.stop_all()
                    d.key(key, 0)
                    for axis, value in d.command(0.01).items():
                        limit = profile.limits.get(axis)
                        if limit is not None:
                            self.assertLessEqual(abs(value), limit+1e-12, (profile.robot, level, key, axis))

    def test_s1_limits_match_the_robot(self):
        self.assertEqual(core.S1.limits['vx'], 1.5)          # mecanum.hpp drive_speed_mps
        self.assertAlmostEqual(core.S1.limits['wz'], math.pi/2)  # drive_yaw_rad_s
        self.assertAlmostEqual(core.S1.limits['yaw'], math.pi)   # gimbal_max_dps 180

    def test_level_keys_saturate(self):
        d = core.Driver(core.S1)
        for _ in range(20):
            d.key('+', 0)
        self.assertEqual(d.level, len(core.S1.levels)-1)
        d.key('w', 0)
        self.assertAlmostEqual(d.command(0.01)['vx'], 1.5)
        for _ in range(20):
            d.key('-', 0)
        self.assertEqual(d.level, 0)

    def test_duck_head_target_is_bounded(self):
        d = core.Driver(core.DUCK)
        t = 0.0
        d.command(t)
        d.key('j', t)
        while t < 3:
            d.key('j', t)
            t += 0.05
            d.command(t)
        self.assertAlmostEqual(d.head['head_yaw'], core.DUCK.limits['head_yaw_pos'])
        d.key('o', t)
        self.assertEqual(d.head['head_yaw'], 0.0)

    def test_gamepad_needs_the_deadman_and_is_clamped(self):
        pad = core.Gamepad.__new__(core.Gamepad)
        pad.axes, pad.buttons = {1: -1.0, 0: 0.05}, {}
        self.assertEqual(pad.command(core.S1), {})
        pad.buttons[4] = True
        c = pad.command(core.S1)
        self.assertEqual(c['vx'], 1.0)
        self.assertEqual(c['wz'], 0.0)   # inside the dead zone
        d = core.Driver(core.S1)
        d.gamepad({'vx': 3.0})
        self.assertAlmostEqual(d.command(0)['vx'], 0.3)


class TerminalRestore(unittest.TestCase):
    def test_mode_is_restored_after_an_exception(self):
        master, slave = pty.openpty()
        try:
            before = termios.tcgetattr(slave)
            out = io.StringIO()
            with self.assertRaises(RuntimeError):
                with core.Terminal(fd=slave, out=out):
                    during = termios.tcgetattr(slave)
                    self.assertFalse(during[3] & termios.ICANON)
                    self.assertFalse(during[3] & termios.ECHO)
                    self.assertTrue(during[3] & termios.ISIG)   # Ctrl+C stays a signal
                    raise RuntimeError('boom')
            self.assertEqual(termios.tcgetattr(slave), before)
            self.assertIn('\x1b[?25h', out.getvalue())
        finally:
            os.close(master)
            os.close(slave)

    def test_reads_keys_and_reports_a_closed_terminal(self):
        master, slave = pty.openpty()
        try:
            with core.Terminal(fd=slave, out=io.StringIO()) as term:
                os.write(master, b'w')
                self.assertEqual(term.read(1.0), 'w')
                self.assertEqual(term.read(0.01), '')
        finally:
            os.close(master)
            os.close(slave)

    def test_sigterm_and_sighup_raise_stop(self):
        previous = core.install_signals()
        try:
            with self.assertRaises(core.Stop):
                os.kill(os.getpid(), signal.SIGHUP)
                time.sleep(1)
            self.assertEqual(signal.getsignal(signal.SIGTSTP), signal.SIG_IGN)
        finally:
            core.restore_signals(previous)
        self.assertNotEqual(signal.getsignal(signal.SIGTSTP), signal.SIG_IGN)

    def test_clip_counts_wide_characters(self):
        self.assertEqual(core.clip('前進abc', 5), '前進a')


class Refusals(unittest.TestCase):
    def run_cli(self, robot, *args, stdin=None):
        env = dict(os.environ)
        env.pop('ROBOT_TELEOP_STAGE', None)
        return subprocess.run([sys.executable, '-B', str(SDK/'tools/robot_teleop.py'), robot, *args],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=60)

    def test_no_tty(self):
        for robot in ('s1', 'duck'):
            r = self.run_cli(robot, '--sim')
            self.assertEqual(r.returncode, 1)
            self.assertIn('端末（TTY）が必要', r.stderr)

    def test_bad_arguments(self):
        r = self.run_cli('s1', '--world', 'ball')
        self.assertEqual(r.returncode, 2)
        self.assertIn('--sim と一緒に', r.stderr)
        r = self.run_cli('duck', '--sim', '--level', '9')
        self.assertIn('--level は 1〜4', r.stderr)
        r = self.run_cli('s1', '--sim', 'S1ID')
        self.assertIn('実機を指定しません', r.stderr)

    def test_s1_ball_worlds(self):
        for world in ('ball', 'ball-panels', 'ball-dark', 'ball-court'):
            parser = robot_teleop.parser('s1')
            args = parser.parse_args(['--sim', '--world', world, '--ball', 'circle',
                                      '--ball-at', '1.0,0.2', '--ball-color', 'blue'])
            robot_teleop.check_args('s1', parser, args)
            self.assertTrue(robot_teleop.wants_start(args))
        self.assertEqual(self.run_cli('s1', '--sim', '--world', 'arena', '--ball', 'circle').returncode, 2)

    def test_other_session_lease_is_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'12345'
            fd = os.open(path, os.O_RDWR | os.O_CREAT)
            try:
                os.pwrite(fd, b'%20.6f\n' % time.monotonic(), 0)
                self.assertFalse(robot_teleop.other_lease_open(folder))   # unlocked: a killed session
                fcntl.flock(fd, fcntl.LOCK_EX)
                child = os.fork()
                if child == 0:   # another process sees the lock
                    os._exit(0 if robot_teleop.other_lease_open(folder) else 1)
                self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 0)
                stale = os.fork()
                if stale == 0:
                    os._exit(0 if not robot_teleop.other_lease_open(folder, now=time.monotonic()+1) else 1)
                self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(stale, 0)[1]), 0)
            finally:
                os.close(fd)

    def test_sim_not_running_refuses_with_how_to_start(self):
        import s1_sim_units
        args = robot_teleop.parser('s1').parse_args(['--sim'])
        with mock.patch.object(s1_sim_units, 'driver_running', return_value=False), \
             mock.patch('observation.observe.sim_session', return_value=None):
            with self.assertRaises(robot_teleop.Refusal) as caught:
                robot_teleop.S1Sim(args)
        self.assertIn('s1 teleop --sim --live', str(caught.exception))
        args = robot_teleop.parser('duck').parse_args(['--sim'])
        with mock.patch('observation.observe.sim_session', return_value=None):
            with self.assertRaises(robot_teleop.Refusal) as caught:
                robot_teleop.DuckSim(args)
        self.assertIn('duck teleop --sim --live', str(caught.exception))

    def test_one_shot_s1_sim_is_refused(self):
        args = robot_teleop.parser('s1').parse_args(['--sim'])
        with mock.patch('observation.observe.sim_session', return_value='isolated'):
            with self.assertRaises(robot_teleop.Refusal) as caught:
                robot_teleop.S1Sim(args)
        self.assertIn('一時実行', str(caught.exception))

    def test_other_robots_sim(self):
        with mock.patch('observation.observe.sim_session', side_effect=lambda r: 'shared' if r == 'microduck' else None):
            self.assertTrue(robot_teleop.other_robot_sim('s1'))
            self.assertFalse(robot_teleop.other_robot_sim('duck'))

    def test_real_robot_needs_yes(self):
        args = robot_teleop.parser('s1').parse_args([])
        with mock.patch('builtins.input', return_value='yes'), mock.patch('sys.stdout', new=io.StringIO()) as out:
            with self.assertRaises(robot_teleop.Refusal) as caught:
                robot_teleop.confirm_robot('s1', args)
        self.assertIn('中止しました', str(caught.exception))
        self.assertIn('車輪とジンバルが動きます', out.getvalue())
        with mock.patch('builtins.input', return_value='Yes'), mock.patch('sys.stdout', new=io.StringIO()):
            robot_teleop.confirm_robot('s1', args)
        args = robot_teleop.parser('duck').parse_args(['--yes'])
        with mock.patch('builtins.input', side_effect=AssertionError('asked')), mock.patch('sys.stdout', new=io.StringIO()):
            robot_teleop.confirm_robot('duck', args)

    def test_bench_lease_lost_when_renewals_stop(self):
        perm = robot_teleop.S1RobotPermission('S1TEST00000')
        perm.last_ok = 100.0
        self.assertTrue(perm.keep(100.3))
        self.assertFalse(perm.keep(100.36))
        perm.error = 'x'
        self.assertFalse(perm.keep(100.0))

    def test_host_link_follows_the_host_side_lock(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'host.lock'
            ready_r, ready_w = os.pipe()
            go_r, go_w = os.pipe()
            child = os.fork()
            if child == 0:   # the host side: holds the lock until told to go
                with path.open('a') as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    os.write(ready_w, b'x')
                    os.read(go_r, 1)
                os._exit(0)
            os.read(ready_r, 1)
            link = robot_teleop.HostLink(str(path))
            self.assertTrue(link.alive(10.0))
            os.write(go_w, b'x')
            os.waitpid(child, 0)
            self.assertTrue(link.alive(10.1))     # checked at most every 0.2 s
            self.assertFalse(link.alive(10.3))
            self.assertTrue(robot_teleop.HostLink(None).alive(0.0))   # started inside the desktop

    def test_one_teleop_per_robot(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(robot_teleop, 'ART', Path(folder)):
            first = robot_teleop.teleop_lock('duck')
            try:
                child = os.fork()
                if child == 0:
                    try:
                        robot_teleop.teleop_lock('duck')
                    except robot_teleop.Refusal:
                        try:
                            robot_teleop.teleop_lock('s1').close()   # the other robot is independent
                        except robot_teleop.Refusal:
                            os._exit(2)
                        os._exit(0)
                    os._exit(1)
                self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 0)
            finally:
                first.close()

if __name__ == '__main__':
    unittest.main()

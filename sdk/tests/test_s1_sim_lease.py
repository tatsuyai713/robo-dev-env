"""The motion permission of the shared S1 SIM and the supervised start (sdk/tools/s1_sim_units.py).

As the robot's bench lease: wheels and gimbal of the shared SIM move only while a live, running
s1 project start NAME --supervised --sim holds it, and that command stops its app however it ends."""
import fcntl
import io
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

SDK = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SDK/'tools'), str(SDK/'robot/s1/ros2/s1_ros2')]
import s1_sim_units  # noqa: E402
from s1_ros2.onboard import Onboard, LEASE_FRESH_S  # noqa: E402

session_open = Onboard._session_open


def stamp(seconds):
    """Lease file content: a CLOCK_MONOTONIC time, as s1_sim_units.Lease writes it."""
    return '%20.6f\n' % seconds


def written(lease):
    """The time in LEASE's file, read back (the test then checks at a time it controls)."""
    return float(lease.path.read_text())


class Lease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'leases'
        patcher = mock.patch.object(s1_sim_units, 'LEASES', self.folder)
        patcher.start()
        self.addCleanup(patcher.stop)

    def locked(self, name, age=0.):
        """A lease file NAME held by an open, locked file of this process, AGE seconds old."""
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder/name
        handle = path.open('w')
        self.addCleanup(handle.close)
        fcntl.flock(handle, fcntl.LOCK_EX)
        handle.write(stamp(time.monotonic()-age))
        handle.flush()
        return path, handle

    def test_same_value_on_both_sides(self):
        self.assertEqual(LEASE_FRESH_S, s1_sim_units.LEASE_FRESH_S)

    def test_lease_of_a_live_session(self):
        self.assertFalse(session_open(str(self.folder)))  # no folder
        self.folder.mkdir()
        self.assertFalse(session_open(str(self.folder)))  # empty
        lease = s1_sim_units.Lease()
        self.assertEqual(lease.path.name, str(os.getpid()))
        self.assertTrue(session_open(str(self.folder)))
        lease.refresh()
        self.assertTrue(session_open(str(self.folder)))
        lease.close()
        self.assertFalse(session_open(str(self.folder)))
        self.assertEqual([p.name for p in self.folder.iterdir()], ['.lock'])  # only the creation lock stays
        lease.close()  # twice is harmless

    def test_stopped_session_expires(self):
        # Ctrl+Z on the supervising command: the lock stays, the time is no longer refreshed.
        lease = s1_sim_units.Lease()
        self.addCleanup(lease.close)
        now = written(lease)
        self.assertTrue(session_open(str(self.folder), now))
        self.assertTrue(session_open(str(self.folder), now+LEASE_FRESH_S-.01))
        self.assertFalse(session_open(str(self.folder), now+LEASE_FRESH_S+.01))
        self.assertFalse(session_open(str(self.folder), now-.2))  # a time in the future does not count either
        self.assertFalse(session_open(str(self.folder), now-5))

    def test_wall_clock_step_changes_nothing(self):
        # The lease carries CLOCK_MONOTONIC: neither the wall clock nor the file times decide.
        lease = s1_sim_units.Lease()
        self.addCleanup(lease.close)
        now = written(lease)
        os.utime(lease.path, (0, 0))
        self.assertTrue(session_open(str(self.folder), now))
        os.utime(lease.path, (time.time()+3600,)*2)
        self.assertFalse(session_open(str(self.folder), now+1))  # a fresh file time does not revive it

    def test_unreadable_content_grants_nothing(self):
        for content in ('', 'x', 'nan', 'inf', '-inf', '1e999'):
            with self.subTest(content=content):
                path, handle = self.locked('4242')
                handle.seek(0)
                handle.truncate()
                handle.write(content)
                handle.flush()
                self.assertFalse(session_open(str(self.folder)))
                handle.close()
                path.unlink()

    def test_killed_session_grants_nothing(self):
        # SIGKILL leaves the file, unlocked. Its PID (here: this live process) may belong to anything now.
        self.folder.mkdir()
        (self.folder/str(os.getpid())).write_text(stamp(time.monotonic()))  # fresh, but no lock
        self.assertFalse(session_open(str(self.folder)))
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
        self.addCleanup(lambda: (child.kill(), child.wait()))
        (self.folder/str(child.pid)).write_text(stamp(time.monotonic()))  # a live PID, but no lock
        self.assertFalse(session_open(str(self.folder)))

    def test_dead_leases_are_removed(self):
        # The next session removes what killed sessions left; a live session's file stays.
        _, handle = self.locked('4242')
        (self.folder/'4343').write_text(stamp(time.monotonic()))  # killed: unlocked
        (self.folder/'.lease-stray').write_text('')
        (self.folder/'4444').mkdir()
        lease = s1_sim_units.Lease()
        self.addCleanup(lease.close)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()),
                         sorted(['.lock', '4242', '4444', str(os.getpid())]))
        handle.close()

    def test_lock_held_by_another_process(self):
        # As in the SIM: the probe runs in another process than the supervising command. It checks at the
        # time it is sent (the lease's own stamp), so neither its start-up nor a slow runner matters.
        probe = ('import sys; sys.path.insert(0, sys.argv[2]); from s1_ros2.onboard import Onboard\n'
                 'print("ready", flush=True)\n'
                 'for line in sys.stdin: print(int(Onboard._session_open(sys.argv[1], float(line))), flush=True)\n')
        child = subprocess.Popen([sys.executable, '-c', probe, str(self.folder), str(SDK/'robot/s1/ros2/s1_ros2')],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (child.kill(), child.wait(), child.stdin.close(), child.stdout.close()))
        self.assertEqual(child.stdout.readline(), 'ready\n')
        lease = s1_sim_units.Lease()
        self.addCleanup(lease.close)

        def ask(now):
            child.stdin.write(f'{now!r}\n')
            child.stdin.flush()
            return child.stdout.readline()
        now = written(lease)
        self.assertEqual(ask(now), '1\n')
        lease.close()
        self.assertEqual(ask(now), '0\n')

    def test_names_that_never_grant(self):
        for name in ('0', '-1', '00', 'abc', '.lease-x', '1x', '99999999999'):
            with self.subTest(name=name):
                path, handle = self.locked(name)
                self.assertFalse(session_open(str(self.folder)))
                handle.close()
                path.unlink()
        self.locked('12345')
        self.assertTrue(session_open(str(self.folder)))

    def test_links_and_folders_never_grant(self):
        lease = s1_sim_units.Lease()
        self.addCleanup(lease.close)
        (self.folder/'4242').symlink_to(lease.path)
        (self.folder/'4343').mkdir()
        os.rename(lease.path, self.folder/'.moved')  # only the link and the folder carry PID names now
        self.assertFalse(session_open(str(self.folder)))


class Authorize(unittest.TestCase):
    """The SIM's lease thread (Onboard._authorize) survives an unexpected failure and denies motion meanwhile."""

    def test_failure_denies_and_the_thread_lives_on(self):
        read, write = os.pipe()
        self.addCleanup(os.close, read)
        onboard = Onboard.__new__(Onboard)
        onboard.processes = {'s1_telemetry': mock.Mock(stdin=os.fdopen(write, 'wb'))}
        self.addCleanup(onboard.processes['s1_telemetry'].stdin.close)
        onboard.stopping = threading.Event()
        onboard.authorized = True
        answers = iter([OSError, RuntimeError('boom'), True, True, True, True, True, True])

        def fake(folder, now=None):
            answer = next(answers, True)
            if not isinstance(answer, bool):
                raise answer
            return answer
        with mock.patch.dict(os.environ, {'S1_SIM_LEASE_DIR': '/nonexistent'}), \
                mock.patch.object(Onboard, '_session_open', staticmethod(fake)), \
                mock.patch('sys.stderr', new_callable=io.StringIO) as err:
            thread = threading.Thread(target=onboard._authorize)
            thread.start()
            try:
                data = b''
                while data.count(b'\n') < 3:  # a dead thread fails the test instead of hanging it
                    self.assertTrue(select.select([read], [], [], 5)[0], 'the lease thread stopped writing')
                    data += os.read(read, 64)
            finally:
                onboard.stopping.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(data.splitlines()[:3], [b'IDLE', b'IDLE', b'BENCH'])
        self.assertIn('モーション許可の確認に失敗しました', err.getvalue())


class Supervised(unittest.TestCase):
    """s1 project start NAME --supervised --sim stops the app it started, whenever the command ends."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.state = base/'state'
        self.folder = self.state/'projects'/'demo'
        self.folder.mkdir(parents=True)
        self.app = base/'app.sh'
        hold = base/'hold'
        hold.write_text('')
        self.children = []
        real = subprocess.Popen

        self.open_at_start = []

        def popen(*args, **kwargs):
            self.open_at_start.append(session_open(str(self.state/'leases')))
            child = real(*args, **kwargs)
            self.children.append(child)
            return child
        units = s1_sim_units.units
        for target, name, value in (
                (s1_sim_units, 'require_desktop', lambda: None), (s1_sim_units, 'ART', base/'art'),
                (s1_sim_units, 'STATE', self.state), (s1_sim_units, 'ROOT', self.state/'projects'),
                (s1_sim_units, 'LEASES', self.state/'leases'), (s1_sim_units, 'ready', lambda: hold),
                (units, 'names', lambda root: ['demo']), (units, 'running', lambda folder: False),
                (units, 'check', lambda folder, name: None), (units, 'executable', lambda folder: str(self.app)),
                (s1_sim_units.subprocess, 'Popen', popen)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.reap)

    def reap(self):
        for child in self.children:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()

    def script(self, text):
        self.app.write_text('#!/bin/sh\n' + text)
        self.app.chmod(0o755)

    def test_interrupt_right_after_the_start(self):
        # Ctrl+C before the process record is written: the app must not be left running.
        self.script('sleep 30\n')
        with mock.patch.object(s1_sim_units.units, 'identity', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                s1_sim_units.supervised('demo')
        self.assertEqual(len(self.children), 1)
        self.assertIsNotNone(self.children[0].poll())
        self.assertFalse((self.state/'leases').exists() and
                         any(p.name != '.lock' for p in (self.state/'leases').iterdir()))

    def test_terminal_closed_during_the_run(self):
        # SIGTERM (or SIGHUP) to the supervising command stops the app and drops the lease, as Ctrl+C does.
        self.script(f'sleep 1\nkill -TERM {os.getpid()}\nsleep 30\n')
        seen = []
        stop = threading.Event()

        def watch():
            while not stop.is_set():
                seen.append(session_open(str(self.state/'leases')))
                time.sleep(.05)
        watcher = threading.Thread(target=watch)
        before = signal.getsignal(signal.SIGTERM)
        watcher.start()
        try:
            with mock.patch.object(s1_sim_units.units, 'identity', return_value=None):
                s1_sim_units.supervised('demo')
        finally:
            stop.set()
            watcher.join()
        self.assertIs(signal.getsignal(signal.SIGTERM), before)
        self.assertIsNotNone(self.children[0].poll())
        self.assertTrue(any(seen))  # the motion permission was open while the app ran
        self.assertFalse(session_open(str(self.state/'leases')))

    def test_lease_open_when_the_app_starts(self):
        # The app's first commands must not meet "bench session required".
        self.script('exit 0\n')
        with mock.patch.object(s1_sim_units.units, 'identity', return_value=None):
            s1_sim_units.supervised('demo')
        self.assertEqual(self.open_at_start, [True])
        self.assertFalse(session_open(str(self.state/'leases')))

    def test_error_ends_the_run(self):
        self.script('exit 3\n')
        with mock.patch.object(s1_sim_units.units, 'identity', return_value=None):
            with self.assertRaisesRegex(RuntimeError, '終了コード 3'):
                s1_sim_units.supervised('demo')
        self.assertFalse(session_open(str(self.state/'leases')))


if __name__ == '__main__':
    unittest.main()

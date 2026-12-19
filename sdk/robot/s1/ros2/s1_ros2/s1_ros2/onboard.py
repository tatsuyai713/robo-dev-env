"""Run the robot's publisher processes beside the simulation.

The S1 Launcher starts s1_telemetry, s1_hw, s1_mic and s1_camera. The same sources are compiled into
s1_onboard for the PC, and this module takes the Launcher's place: one process per role,
the namespace in the environment, the bench lease on standard input and, for s1_camera, the
camera HAL socket in S1_PREVIEW_FD (sim_camera.Broker answers on its other end).
"""
import ctypes
import fcntl
import itertools
import mmap
import os
import re
import stat
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from .duss import Bus

ROLES = 's1_telemetry', 's1_hw', 's1_mic'
CAMERA = 's1_camera'
TONES = {'success': 880., 'c': 523.25, 'e': 659.25, 'g': 783.99}
_instance = itertools.count()
LEASE_FRESH_S = .4  # the robot's bench lease; the same as sdk/tools/s1_sim_units.py
LEASE_SKEW_S = .05  # a lease time this far ahead of now still counts (rounding); more never does


class Sound(ctypes.Structure):
    """Shared with s1::Sound in onboard/main.cpp."""
    _fields_ = [('wheels', ctypes.c_double*4), ('frequency', ctypes.c_double), ('tone', ctypes.c_uint64)]


def remap_rules(argv):
    """Topic remapping rules of a ROS command line. Node name and namespace stay with the robot."""
    return [value for flag, value in zip(argv, argv[1:])
            if flag in ('-r', '--remap') and ':=' in value and not value.startswith('__')]


class Onboard:
    def __init__(self, namespace, handle, rules=(), executable=None, roles=ROLES, suffix=None, camera=None):
        """executable and suffix let the contract test run the robot's LWRCL build instead.

        camera: the s1_camera end of the camera HAL socket. With it, s1_camera runs as well.
        """
        if executable is None:
            from ament_index_python.packages import get_package_prefix
            executable = Path(get_package_prefix('s1_ros2'))/'lib/s1_ros2/s1_onboard'
        if suffix is None:
            suffix = f'-{os.getpid()}-{next(_instance)}'
        self.root = Path(tempfile.mkdtemp(prefix='s1-sim-'))
        with (self.root/'sound').open('w+b') as file:
            file.truncate(ctypes.sizeof(Sound))
            self.memory = mmap.mmap(file.fileno(), 0)
        self.sound = Sound.from_buffer(self.memory)
        self.bus = Bus(handle, suffix)
        arguments = ['--ros-args', '--disable-rosout-logs', *(v for rule in rules for v in ('-r', rule))]
        env = dict(os.environ, S1_NAMESPACE=namespace, S1_SIM_BUS=suffix, S1_SIM_ROOT=str(self.root),
                   S1_SIM_ROS_ARGS='\n'.join(arguments))
        if camera is not None:
            roles = (*roles, CAMERA)
        # A separate session: Ctrl+C reaches only the driver, which then stops them in order.
        self.processes = {}
        for role in roles:
            fds = (camera,) if role == CAMERA else ()
            self.processes[role] = subprocess.Popen(
                [role], executable=str(executable), stdin=subprocess.PIPE, start_new_session=True, pass_fds=fds,
                env=dict(env, S1_PREVIEW_FD=str(camera)) if fds else env)
        self.stopping = threading.Event()
        self.authorized = True
        self.lease = threading.Thread(target=self._authorize, name='lease', daemon=True)
        self.lease.start()
        if 's1_telemetry' in roles and not self.bus.wait_subscribed(15):
            self.close()
            raise RuntimeError('s1_telemetry did not subscribe to the simulated sensors')

    @staticmethod
    def _session_open(folder, now=None):
        """True while a --supervised session holds the motion permission of the shared SIM.

        The session (sdk/tools/s1_sim_units.py, Lease) keeps an flock on the file FOLDER/PID and writes the
        CLOCK_MONOTONIC time into it every 0.1 s (the SIM and the session share the host's clock, which never
        steps back, unlike the wall clock and the file times). A file counts only while it is locked (its session
        is alive, whatever became of the PID) and its time is at most LEASE_FRESH_S old (a stopped session,
        Ctrl+Z, expires as the robot's lease does). A time ahead of now (another clock) never counts."""
        try:
            names = os.listdir(folder)
        except OSError:
            return False
        now = time.monotonic() if now is None else now
        for name in names:
            if not re.fullmatch('[1-9][0-9]{0,9}', name):
                continue  # 0, -1 and other names never grant
            try:
                fd = os.open(os.path.join(folder, name), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    continue
                try:
                    stamp = float(os.pread(fd, 64, 0).decode('ascii'))
                except (OSError, ValueError):
                    continue  # empty, torn or foreign content: no grant this time
                if not -LEASE_SKEW_S <= now-stamp < LEASE_FRESH_S:
                    continue
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True  # locked by the live session that wrote it
                except OSError:
                    continue
                # Unlocked: its session ended without removing it (killed). It grants nothing.
            finally:
                os.close(fd)
        return False

    def _authorize(self):
        # On the robot this line comes from a PC session that the user has to start: s1 bench or
        # s1 project start NAME --supervised keep it open, and wheels and gimbal answer
        # "bench session required" without it. s1 sim is such a session, so it always grants the
        # permission. The shared SIM of s1 project start --sim names a folder in
        # S1_SIM_LEASE_DIR and grants it only while a --supervised session has a file there.
        folder = os.getenv('S1_SIM_LEASE_DIR')
        pipe = self.processes['s1_telemetry'].stdin if 's1_telemetry' in self.processes else None
        reported = 0.
        while pipe and not self.stopping.wait(.1):
            try:
                granted = self.authorized and (not folder or self._session_open(folder))
            except Exception as error:  # an unexpected failure denies motion this time; the thread lives on
                granted = False
                if time.monotonic() >= reported:
                    print(f'モーション許可の確認に失敗しました（停止扱い）: {error!r}', file=sys.stderr, flush=True)
                    reported = time.monotonic()+5
            try:
                os.write(pipe.fileno(), b'BENCH\n' if granted else b'IDLE\n')
            except OSError:
                return

    def check(self):
        for role, process in self.processes.items():
            if process.poll() is not None:
                raise RuntimeError(f'{role} exited with status {process.returncode}')

    def wheels(self, rates):
        self.sound.wheels[:] = rates

    def tone(self, note):
        self.sound.frequency = TONES[note]
        self.sound.tone += 1

    def close(self):
        self.stopping.set()
        self.lease.join()
        for process in self.processes.values():
            process.stdin.close()  # End of file is the robot's stop request.
        for process in self.processes.values():
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        self.bus.close()
        shutil.rmtree(self.root, ignore_errors=True)

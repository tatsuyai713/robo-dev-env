"""Run the robot's publisher processes beside the simulation.

The S1 Launcher starts s1_telemetry, s1_hw and s1_mic. The same sources are compiled into
s1_onboard for the PC, and this module takes the Launcher's place: one process per role,
the namespace in the environment and the bench lease on standard input.
"""
import ctypes
import itertools
import mmap
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from .duss import Bus

ROLES = 's1_telemetry', 's1_hw', 's1_mic'
TONES = {'success': 880., 'c': 523.25, 'e': 659.25, 'g': 783.99}
_instance = itertools.count()


class Sound(ctypes.Structure):
    """Shared with s1::Sound in onboard/main.cpp."""
    _fields_ = [('wheels', ctypes.c_double*4), ('frequency', ctypes.c_double), ('tone', ctypes.c_uint64)]


def remap_rules(argv):
    """Topic remapping rules of a ROS command line. Node name and namespace stay with the robot."""
    return [value for flag, value in zip(argv, argv[1:])
            if flag in ('-r', '--remap') and ':=' in value and not value.startswith('__')]


class Onboard:
    def __init__(self, namespace, handle, rules=(), executable=None, roles=ROLES, suffix=None):
        """executable and suffix let the contract test run the robot's LWRCL build instead."""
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
        # A separate session: Ctrl+C reaches only the driver, which then stops them in order.
        self.processes = {role: subprocess.Popen([role], executable=str(executable), env=env,
                                                 stdin=subprocess.PIPE, start_new_session=True)
                          for role in roles}
        self.stopping = threading.Event()
        self.authorized = True
        self.lease = threading.Thread(target=self._authorize, name='lease', daemon=True)
        self.lease.start()
        if 's1_telemetry' in roles and not self.bus.wait_subscribed(15):
            self.close()
            raise RuntimeError('s1_telemetry did not subscribe to the simulated sensors')

    def _authorize(self):
        # On the robot this line comes from a PC session that the user has to start. It
        # protects people from real motors, so the SIM always grants it.
        pipe = self.processes['s1_telemetry'].stdin if 's1_telemetry' in self.processes else None
        while pipe and not self.stopping.wait(.1):
            try:
                os.write(pipe.fileno(), b'BENCH\n' if self.authorized else b'IDLE\n')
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

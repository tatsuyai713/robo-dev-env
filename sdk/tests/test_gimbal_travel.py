"""s1/gimbal_travel.hpp, the gimbal travel limits of the robot's gimbal commands, compiled on this PC."""
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent


class GimbalTravelTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('c++'), 'c++ is not installed')
    def test_gimbal_travel(self):
        subprocess.run(['bash', HERE/'gimbal_travel/run.sh'], check=True)


if __name__ == '__main__':
    unittest.main()

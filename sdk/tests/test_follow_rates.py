"""s1/follow_rates.hpp, the check of local/follow_rates on the robot, compiled on this PC."""
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent


class FollowRatesTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('c++'), 'c++ is not installed')
    def test_follow_rates(self):
        subprocess.run(['bash', HERE/'follow_rates/run.sh'], check=True)


if __name__ == '__main__':
    unittest.main()

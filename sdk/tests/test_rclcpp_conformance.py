"""LWRCL's rclcpp conformance test, built against the vendored LWRCL as a SIM project builds it
(Zenoh and Native) and, with ROS 2 Jazzy installed, against real rclcpp."""
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
LWRCL = HERE.parents[1]/'dev-env/vendor/lwrcl/lwrcl'
# The conformance source ships with LWRCL from the revision that added it; an older pinned submodule
# has no such file, and then there is nothing to run (run.sh would exit 1 on the missing source).
TEST_SRC = LWRCL.parent/'test/src/test_rclcpp_conformance.cpp'


class RclcppConformanceTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('c++'), 'c++ is not installed')
    @unittest.skipUnless(Path('/opt/zenoh-libs/lib/libstd_srvs.so').exists() and Path('/opt/zenoh/lib/libzenohc.so').exists(),
                         'the SIM LWRCL libraries (/opt/zenoh-libs, /opt/zenoh) are not installed')
    @unittest.skipUnless((LWRCL/'common/include/rclcpp/rclcpp.hpp').exists(), 'the vendored LWRCL is not checked out')
    @unittest.skipUnless(TEST_SRC.exists(),
                         f'{TEST_SRC.relative_to(HERE.parents[1])} is absent: the checked-out LWRCL predates the '
                         'rclcpp conformance test (update the dev-env/vendor/lwrcl submodule)')
    def test_rclcpp_conformance(self):
        subprocess.run(['bash', HERE/'rclcpp_conformance/run.sh'], check=True)


if __name__ == '__main__':
    unittest.main()

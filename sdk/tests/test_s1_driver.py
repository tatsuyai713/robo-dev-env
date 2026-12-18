"""A stop during ROS startup must not hang the shared simulator."""
from pathlib import Path
import signal
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import s1_sim_units as units


class Driver(unittest.TestCase):
    def test_retry_at_startup(self):
        proc = Mock()
        proc.poll.return_value = None
        proc.wait.side_effect = [subprocess.TimeoutExpired('driver', 6), 0]
        with patch.object(units.os, 'killpg') as group:
            units.stop_driver(proc)
            group.assert_not_called()
        self.assertEqual(proc.send_signal.call_count, 2)
        proc.send_signal.assert_called_with(signal.SIGINT)

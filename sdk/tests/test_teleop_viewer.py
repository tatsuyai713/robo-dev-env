"""実機や ROS を使わずに監視・記録の子プロセス管理を検証する。"""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import robot_teleop


class ViewerLifecycle(unittest.TestCase):
    def setUp(self):
        self.args = SimpleNamespace(live=True, record=True, sim=True)
        self.live = Mock()
        self.live.close.return_value = ''

    def test_record_start_failure_stops_live(self):
        with patch.object(robot_teleop, 'Child', side_effect=[self.live, OSError('record start')]):
            with self.assertRaisesRegex(OSError, 'record start'):
                robot_teleop.Viewer('s1', self.args, None)
        self.live.close.assert_called_once_with()

    def test_record_cleanup_failure_still_stops_live(self):
        record = Mock()
        record.close.side_effect = OSError('record log')
        with patch.object(robot_teleop, 'Child', side_effect=[self.live, record]):
            viewer = robot_teleop.Viewer('duck', self.args, None)
        with self.assertRaisesRegex(OSError, 'record log'):
            viewer.close()
        self.live.close.assert_called_once_with()

    def test_summary_preserves_reverse_order_and_only_closes_once(self):
        record = Mock()
        record.close.return_value = 'MCAP: sample'
        self.live.close.return_value = 'live'
        with patch.object(robot_teleop, 'Child', side_effect=[self.live, record]):
            viewer = robot_teleop.Viewer('s1', self.args, None)
        self.assertEqual(viewer.close(), 'MCAP: sample\nlive')
        viewer.close()
        record.close.assert_called_once_with()
        self.live.close.assert_called_once_with()

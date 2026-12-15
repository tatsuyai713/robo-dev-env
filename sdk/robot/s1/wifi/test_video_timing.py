import unittest
from unittest.mock import Mock, patch

from robot.s1.wifi.video_timing import VideoTiming


class VideoTimingTest(unittest.TestCase):
    def test_arrival_and_publish_times_are_independent(self):
        callback = Mock()
        timing = VideoTiming(callback, 'camera')
        self.assertIsNone(timing.snapshot()['receive_fps'])
        # Simulate one delayed input frame and a slow final publication.
        with patch('time.monotonic_ns', side_effect=[0, 1000, 66_666_667, 66_667_667,
                                                     200_000_001, 205_000_001]):
            timing(b'0')
            self.assertIsNone(timing.snapshot()['interval_p95_ms'])
            timing(b'12')
            timing(b'345', {'frame_index': 2})
        callback.assert_called_with(b'345', {'frame_index': 2})
        self.assertEqual(timing.snapshot(), dict(source='camera', received_frames=3,
                         received_bytes=6, receive_fps=10, gaps_ge_2_periods=1, publish_failures=0,
                         interval_p95_ms=133.333, publish_p95_ms=5,
                         poll_to_first_chunk_p95_ms=None, first_chunk_to_frame_p95_ms=None))

    def test_publish_failure_propagates(self):
        timing = VideoTiming(Mock(side_effect=RuntimeError('failed')), 'pattern')
        with self.assertRaisesRegex(RuntimeError, 'failed'):
            timing(b'frame')
        self.assertEqual(timing.snapshot()['publish_failures'], 1)
        self.assertIsNone(timing.snapshot()['publish_p95_ms'])

    def test_bounded_history_and_reporting(self):
        timing = VideoTiming(lambda *_: None, 'pattern')
        with patch('time.monotonic_ns', side_effect=(n*40_000_000 for n in range(400))), \
                patch.object(timing, 'report') as report:
            for _ in range(200):
                timing(b'x')
        report.assert_called_once()
        self.assertEqual(len(timing.intervals), 150)
        self.assertEqual(len(timing.publish_times), 150)
        self.assertEqual(timing.snapshot()['received_frames'], 200)

    def test_split_tls_video_reply_excludes_wait_and_end(self):
        from robot.s1.wifi.client import Transport
        from threading import Event
        stream = Mock()
        stream.recv.side_effect = [b'OK\n', b'WAIT\n', b'FRAME 0 ', b'0000', b'0165\n', b'END 1\n']
        callback = Mock()
        timing = VideoTiming(callback, 'camera')
        # A 100 ms WAIT and 90 ms END surround a frame that takes 4+6 ms.
        times = [0, 100, 101, 105, 111, 111, 112, 115, 205]
        with patch('time.monotonic_ns', side_effect=[ms * 1_000_000 for ms in times]):
            Transport(stream).publish_camera(1, timing, Event())
        callback.assert_called_once_with(bytes.fromhex('00000165'), None)
        data = timing.snapshot()
        self.assertEqual(data['poll_to_first_chunk_p95_ms'], 4)
        self.assertEqual(data['first_chunk_to_frame_p95_ms'], 6)
        self.assertEqual(data['publish_p95_ms'], 1)
        self.assertEqual(data['received_frames'], 1)

"""Exercise connection loss without touching a network or real pairing."""
from contextlib import contextmanager
import errno
import unittest
from unittest.mock import Mock, patch

from robot.s1.wifi import client


class StatusRetryTest(unittest.TestCase):
    def setUp(self):
        self.sleep = self.enterContext(patch.object(client.time, 'sleep'))
        self.agent = Mock()
        self.connections = 0

        @contextmanager
        def connection(serial):
            self.assertEqual(serial, 'fake')
            self.connections += 1
            yield self.agent

        self.enterContext(patch.object(client, 'connection', connection))

    def test_reconnect_after_lost_cpu_reply(self):
        self.agent.request.side_effect = ['S1-WIFI-1 29051', ConnectionResetError(),
                                          'S1-WIFI-1 29051', 'REJECTED']
        status, placement = client.paired_status('fake')
        self.assertEqual(status, 'S1-WIFI-1 29051')
        self.assertIn('Legacy', placement)
        self.assertEqual(self.connections, 4)
        self.assertEqual([c.args[0] for c in self.agent.request.call_args_list],
                         ['STATUS','CPU_STATUS','STATUS','CPU_STATUS'])
        self.sleep.assert_called_once()

    def test_network_unreachable_stops_after_three_attempts(self):
        self.agent.request.side_effect = OSError(errno.ENETUNREACH, 'offline')
        with self.assertRaises(OSError) as error:
            client.paired_status('fake')
        self.assertEqual(error.exception.errno, errno.ENETUNREACH)
        self.assertEqual(self.connections, 3)
        self.assertEqual(self.sleep.call_count, 2)

    def test_fail_fast(self):
        for exc in (PermissionError(), FileNotFoundError(), ValueError(), RuntimeError()):
            self.agent.request.side_effect = exc
            with self.assertRaises(type(exc)):
                client.paired_status('fake')
        self.agent.request.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            client.paired_status('fake', verify_cpu=True)
        self.sleep.assert_not_called()
        self.assertEqual(self.connections, 5)

    def test_app_start_not_replayed(self):
        self.agent.request.side_effect = ConnectionResetError()
        with self.assertRaises(ConnectionResetError):
            with client.wifi_agent('fake', '0'*64):
                self.fail('unexpected application start')
        self.assertEqual(self.connections, 1)
        self.agent.request.assert_called_once()
        self.sleep.assert_not_called()

    def test_quit_failure_keeps_original_error(self):
        self.agent.request.side_effect = ['READY', ConnectionResetError()]
        with self.assertRaisesRegex(ValueError, 'original'):
            with client.wifi_agent('fake', None):
                raise ValueError('original')
        self.assertEqual([c.args[0] for c in self.agent.request.call_args_list], ['SDK', 'QUIT'])
        self.agent.request.reset_mock()
        self.agent.request.side_effect = ['READY', 'unexpected']
        with self.assertRaisesRegex(RuntimeError, 'SDK shutdown failed'):
            with client.wifi_agent('fake', None):
                pass
        self.agent.request.side_effect = ['READY', ConnectionResetError()]
        with self.assertRaises(ConnectionResetError):
            with client.wifi_agent('fake', None):
                pass

    def fake_clock(self):
        clock = self.enterContext(patch.object(client.time, 'monotonic', return_value=0.0))
        def advance(seconds):
            clock.return_value += seconds
        self.sleep.side_effect = advance
        return clock

    def test_watch_resumes_after_disconnect_and_resets_failure_limit(self):
        clock = self.fake_clock()
        self.agent.request.side_effect = [
            'S1-WIFI-1 29051', 'REJECTED', TimeoutError(), ConnectionResetError(),
            'S1-WIFI-1 29051', 'REJECTED', ConnectionError(), 'S1-WIFI-1 29051', 'REJECTED']
        with patch('builtins.print') as output:
            client.watch_status('fake', 11)
        self.assertEqual(clock.return_value, 11)
        self.assertEqual(self.connections, 9)
        self.assertEqual(sum(c.args[0]=='Wi-Fi reconnected' for c in output.call_args_list), 2)
        self.assertTrue(all(c.args[0] in ('STATUS','CPU_STATUS')
                            for c in self.agent.request.call_args_list))

    def test_watch_stops_on_sustained_outage(self):
        self.fake_clock()
        self.agent.request.side_effect = TimeoutError()
        with patch('builtins.print'), self.assertRaisesRegex(SystemExit, 'offline'):
            client.watch_status('fake', 300)
        self.assertEqual(self.connections, 3)

    def test_watch_does_not_retry_wrong_identity(self):
        self.fake_clock()
        self.agent.request.return_value = 'unexpected'
        with self.assertRaisesRegex(RuntimeError, 'unexpected'):
            client.watch_status('fake', 300)
        self.assertEqual(self.connections, 1)

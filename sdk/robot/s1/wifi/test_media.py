"""Exercise the TLS transport without a paired robot or a running Zenoh router."""
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import json
import runpy
import time
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from robot.s1.wifi import client


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.agent = client.Transport(None)
        self.done = threading.Event()
        self.packets = []

    def replies(self, *lines):
        self.agent.request = Mock(side_effect=lines)

    def commands(self):
        return [item.args[0] for item in self.agent.request.call_args_list]

    def test_cpu_profile(self):
        profile = dict(app_mask=12,app_policy=0,uid=29051,
                       hw=dict(service='s1_hw',mask=16,policy=0,uid=0))
        with patch.object(client,'connection',return_value=nullcontext(self.agent)):
            self.replies(json.dumps(profile))
            self.assertEqual(client.cpu_status('fake',required=True),
                             'CPU app_probe=2,3 s1_hw_query=4 (automatic)')
            profile['hw']['mask']=3
            self.replies(json.dumps(profile))
            self.assertIn('fallback',client.cpu_status('fake'))
            profile['uid']=0
            self.replies(json.dumps(profile))
            with self.assertRaises(SystemExit):
                client.cpu_status('fake',required=True)
            self.replies('REJECTED','REJECTED')
            self.assertIn('Legacy',client.cpu_status('fake'))
            with self.assertRaises(SystemExit):
                client.cpu_status('fake',required=True)

    def test_camera(self):
        self.replies('OK', 'WAIT', 'FRAME 0 0000000167', 'FRAME 1 00000165', 'END 2')
        self.agent.publish_camera(2, self.packets.append, self.done)
        self.assertEqual(self.packets, [bytes.fromhex('0000000167'), bytes.fromhex('00000165')])
        self.assertEqual(self.commands(), ['CAMERA 2'] + ['VIDEO'] * 4)

    def test_live_camera_shutdown(self):
        for size,command in [('1280x720','CAMERA_LIVE'),('640x360','CAMERA_SMALL_LIVE')]:
            self.done.clear()
            self.replies('OK','FRAME 0 0000000167','OK')
            self.agent.stream_camera(lambda packet: self.done.set(), self.done, size)
            self.assertEqual(self.commands(),[command,'VIDEO','VIDEO_STOP'])

    def test_pattern(self):
        self.replies('OK', 'FRAME 0 00000165', 'END 1')
        self.agent.publish_pattern(1, self.packets.append, self.done)
        self.assertEqual(self.packets, [bytes.fromhex('00000165')])
        self.assertEqual(self.commands(), ['PATTERN 1', 'VIDEO', 'VIDEO'])

    def test_media_without_telemetry(self):
        self.agent.last_read -= 6
        replies = iter(['OK', '{}', 'FRAME 0 00000165', 'END 1'])
        def request(cmd):
            if cmd == 'READ':
                self.agent.last_read = time.monotonic()
            return next(replies)
        self.agent.request = Mock(side_effect=request)
        self.agent.publish_camera(1,self.packets.append,self.done)
        self.assertEqual(self.commands(),['CAMERA 1','READ','VIDEO','VIDEO'])

    def test_camera_sizes(self):
        for method, source in ((self.agent.publish_camera,'CAMERA'), (self.agent.publish_pattern,'PATTERN')):
            for size, suffix in (('1280x720',''), ('640x360','_SMALL')):
                with self.subTest(source=source, size=size):
                    self.replies('OK','FRAME 0 00000165','END 1')
                    method(1,self.packets.append,self.done,camera_size=size)
                    self.assertEqual(self.commands(),[source+suffix+' 1','VIDEO','VIDEO'])
            self.replies()
            with self.assertRaises(ValueError):
                method(1,self.packets.append,self.done,camera_size='320x180')
            self.assertEqual(self.commands(),[])

    def test_vision(self):
        for method, source in ((self.agent.publish_camera,'CAMERA'), (self.agent.publish_pattern,'PATTERN')):
            for size, suffix in (('1280x720',''), ('640x360','_SMALL')):
                with self.subTest(source=source, size=size):
                    self.replies('OK','WAIT','VISION 0 0 0.25 1.0 42 00000165','END 1')
                    publish = Mock()
                    method(1,publish,self.done,camera_size=size,vision='bright')
                    self.assertEqual(self.commands(),[source+suffix+'_VISION 1','VIDEO','VIDEO','VIDEO'])
                    publish.assert_called_once_with(bytes.fromhex('00000165'),
                        dict(frame_index=0,x=0.,y=.25,confidence=1.,inference_us=42))

    def test_invalid_vision(self):
        for line in ('FRAME 0 00000165', 'VISION 0 0 0 0', 'VISION 0 NaN 0 0 2 00000165',
                     'VISION 0 0 1.1 0 3 00000165', 'VISION 0 0 0 -1 2 00000165',
                     'VISION 0 0 0 0 4294967296 00000165', 'VISION 0 0 0 0 42 ff'):
            self.replies('OK',line,'OK')
            publish = Mock()
            with self.subTest(reply=line), self.assertRaises((ValueError,RuntimeError)):
                self.agent.publish_camera(1,publish,self.done,vision='bright')
            publish.assert_not_called()
            self.assertEqual(self.commands()[-1],'VIDEO_STOP')

    def test_mic(self):
        self.replies('OK', 'WAIT', *(f'PCM {index} ' + 'ab' * 1920 for index in range(100)), 'END 100')
        self.agent.publish_mic(1, self.packets.append, self.done)
        self.assertEqual(self.packets, [b'\xab' * 1920] * 100)
        self.assertEqual(self.commands(), ['MIC 1'] + ['AUDIO'] * 102)

    def test_bad_streams(self):
        for reply in ('FRAME 1 00000165', 'FRAME 0 xy', 'FRAME 0 000001', 'FRAME 0 ff', 'END 1', 'ERR'):
            self.replies('OK', reply, 'OK')
            with self.subTest(reply=reply), self.assertRaises((RuntimeError, ValueError)):
                self.agent.publish_camera(1, self.packets.append, self.done)
            self.assertEqual(self.commands()[-1], 'VIDEO_STOP')
        self.replies('OK', 'PCM 0 aa', 'OK')
        with self.assertRaisesRegex(ValueError, 'PCM'):
            self.agent.publish_mic(1, self.packets.append, self.done)
        self.assertEqual(self.commands()[-1], 'AUDIO_STOP')
        self.assertEqual(self.packets, [])

    def test_cancel(self):
        for method, line, stop in ((self.agent.publish_camera, 'FRAME 0 00000165', 'VIDEO_STOP'),
                                   (self.agent.publish_mic, 'PCM 0 ' + 'ab' * 1920, 'AUDIO_STOP')):
            self.done.clear()
            self.replies('OK', line, 'OK')
            method(1, lambda packet: self.done.set(), self.done)
            self.assertEqual(self.commands()[-1], stop)

    def test_rejected_before_start(self):
        self.replies('ERR busy')
        for method, limit in ((self.agent.publish_camera, 300), (self.agent.publish_pattern, 300), (self.agent.publish_mic, 600)):
            for value in (0, True, 1.1, limit + 1):
                with self.assertRaises(ValueError):
                    method(value, self.packets.append, self.done)
        with self.assertRaisesRegex(RuntimeError, 'busy'):
            self.agent.publish_camera(1, self.packets.append, self.done)
        self.assertEqual(self.commands(), ['CAMERA 1'])

    def test_tls_record_limits(self):
        raw = Mock()
        agent = client.Transport(raw)
        raw.recv.side_effect = [b'FRAME 0 ', b'0'*16000, b'1\n']
        self.assertEqual(agent.request('VIDEO'), 'FRAME 0 ' + '0' * 16000 + '1')
        for command, parts in [('AUDIO', [b'x'*8192+b'\n']), ('READ', [b'x\ny\n']),
                               ('VIDEO', [b'x'*16384]*256 + [b'\n'])]:
            raw.recv.side_effect = parts
            with self.assertRaises(ValueError):
                agent.request(command)

    def test_handshake_modes(self):
        for bench, command in ((False, 'SDK'), (True, 'BENCH')):
            self.replies('READY', 'BYE')
            with patch.object(client, 'connection', return_value=nullcontext(self.agent)):
                with client.wifi_agent('fake', bench=bench):
                    pass
            self.assertEqual(self.commands(), [command, 'QUIT'])
        with patch.object(client, 'connection') as connect, self.assertRaises(ValueError):
            with client.wifi_agent('fake', bench='true'):
                pass
        connect.assert_not_called()

    def test_ir_hit_rows(self):
        self.replies(json.dumps([['ir_hit', 7, 123, 23, '230504'], ['impact', 8, 124, 2, '230000']]))
        done = threading.Event()
        rows = []
        for row in self.agent.frames(done):
            rows.append(row)
            if len(rows) == 2:
                done.set()
        self.assertEqual(rows, [['ir_hit', 7, 123, 23, '230504'], ['impact', 8, 124, 2, '230000']])

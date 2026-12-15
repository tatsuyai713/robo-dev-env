"""Exercise the Wi-Fi gateway without a paired robot or a running Zenoh router."""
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

    def test_shutdown_during_read_preserves_reply_order(self):
        import signal
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        handler = gateway['request_shutdown']
        stream = Mock()
        transport = client.Transport(stream)

        def interrupt(_):
            signal.raise_signal(signal.SIGINT)
            return b'{"seq": 1}\n'

        stream.recv.side_effect = interrupt
        previous = signal.signal(signal.SIGINT, handler)
        try:
            self.assertEqual(transport.read(), {'seq': 1})
            self.assertTrue(handler.__globals__['stopping'])
            stream.recv.side_effect = [b'BYE\n']
            self.assertEqual(transport.request('QUIT'), 'BYE')
        finally:
            signal.signal(signal.SIGINT, previous)

    def test_cpu_profile(self):
        profile = dict(app_mask=12,app_policy=0,uid=29051,
                       hw=dict(service='s1_hw',mask=16,policy=0,uid=0))
        with patch.object(client,'connection',return_value=nullcontext(self.agent)):
            self.replies(json.dumps(profile))
            self.assertEqual(client.cpu_status('fake',required=True),
                             'CPU app=2,3 s1_hw=4 (automatic)')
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

    def test_wifi_cli_forwards_media(self):
        flags = ['--camera', '60', '--mic-camera-off', '--mic-seconds', '3']
        with TemporaryDirectory() as root:
            directory = Path(root)
            (directory / 'key').touch()
            with (directory / 'lock').open('a') as lock, patch.object(Path, 'open', return_value=lock), \
                    patch.object(client, 'pairing', return_value=directory), \
                    patch('sys.argv', ['client', 'gateway', 'fake', *flags]), \
                    patch.object(client.os, 'execv') as execute:
                client.main()
            args = execute.call_args.args[1]
            self.assertEqual(args[1:4], ['gateway', 'fake', '--wifi'])
            self.assertEqual(args[-len(flags):], flags)

    def test_launch_forwards_scaled_camera(self):
        flags = ['--camera','20','--camera-size','640x360','--vision','bright']
        with TemporaryDirectory() as root:
            directory = Path(root)
            (directory/'key').touch()
            image = directory/'image'
            image.write_bytes(b'fake')
            transport = Mock()
            transport.request.return_value = 'STORED ' + client.hashlib.sha256(b'fake').hexdigest()
            with (directory/'lock').open('a') as lock, patch.object(Path, 'open', return_value=lock), \
                    patch.object(Path, 'read_bytes', return_value=b'fake'), patch.object(Path, 'write_text'), \
                    patch.object(client, 'pairing', return_value=directory), \
                    patch.object(client, 'connection', return_value=nullcontext(transport)), \
                    patch('sys.argv', ['client','launch','fake',str(image),*flags]), \
                    patch.object(client.os, 'execv') as execute, redirect_stdout(StringIO()):
                client.main()
            args = execute.call_args.args[1]
            self.assertIn('--ros2',args)
            self.assertEqual(args[-len(flags):], flags)

    def test_lichtblick_real_video(self):
        main = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-lichtblick'))['main']
        with TemporaryDirectory() as root:
            for source in ('--camera','--onboard-pattern'):
                flags = [source, '3', '--camera-size', '640x360','--vision','bright']
                run = Mock()
                with patch('sys.argv', ['lichtblick','real','fake',*flags]), \
                        patch.dict(main.__globals__, {'STAGE': Path(root), 'run':run}):
                    main()
                self.assertEqual(client.video_options.video_args(run.call_args.args[0]),flags)
            with patch('sys.argv',['lichtblick','sim','--camera','3']), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                main()

    def test_gateway_transport(self):
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        main = gateway['main']
        for flags in ([], ['--camera', '12', '--mic-camera-off'], ['--onboard-pattern', '12'],
                      ['--onboard-pattern', '12','--camera-size','640x360'], ['--sensors', '--bench']):
            with patch('sys.argv', ['gateway', 'fake', *flags]), \
                    patch('zenoh.open', return_value=nullcontext()), \
                    patch.object(client, 'wifi_agent', return_value=nullcontext()) as paired, \
                    patch.dict(main.__globals__, {'run': Mock()}):
                main()
                paired.assert_called_once_with('fake', None, bench='--bench' in flags)
                args = main.__globals__['run'].call_args.args[0]
                self.assertEqual(args.camera_size,'640x360' if '--camera-size' in flags else '1280x720')
        invalid = [['--camera', '301'], ['--mic-seconds', '601'], ['--onboard-pattern', '0'],
                   ['--camera-size', '640x360'], ['--camera', '1', '--camera-size', '1920x1080'],
                   ['--vision','bright'], ['--vision','bad','--camera','10'],
                   ['--usb'], ['--mic-pause-camera'], ['--bench']]
        for extra in (['--ros2'], ['--mic-camera-off'], ['--camera', '1'], ['--onboard-pattern', '2'],
                      ['--h264', __file__], ['--pcm', __file__], ['--user-image', 'a' * 64],
                      ['--router', 'tcp/127.0.0.1:7447'], ['--prefix', 'other']):
            invalid.append(['--bench', '--sensors', *extra])
        for flags in invalid:
            with self.subTest(flags=flags), patch('sys.argv', ['gateway', 'fake', *flags]), \
                    redirect_stderr(StringIO()), patch('zenoh.open') as opened, self.assertRaises(SystemExit):
                main()
            opened.assert_not_called()

    def test_topic_framing(self):
        stream=Mock()
        agent=client.Transport(stream)
        stream.recv.side_effect=[b'WA',b'IT\n',b'4\n\x00',b'\nhi',b'CLOSED\n',b'16385\n']
        self.assertEqual(agent.zenoh_exchange(b''),('WAIT',b''))
        self.assertEqual(agent.zenoh_exchange(b'\n'),('DATA',b'\x00\nhi'))
        self.assertEqual(agent.zenoh_exchange(b''),('CLOSED',b''))
        with self.assertRaises(ValueError):
            agent.zenoh_exchange(b'')

    @patch.dict(client.os.environ,{'ROS_DOMAIN_ID':'78'})
    def test_handshake_modes(self):
        for bench, image, command in ((False, None, 'SDK'), (True, None, 'BENCH'), (False, 'abc', 'RUN abc 78')):
            self.replies('READY', 'BYE')
            with patch.object(client, 'connection', return_value=nullcontext(self.agent)):
                with client.wifi_agent('fake', image, bench=bench):
                    pass
            self.assertEqual(self.commands(), [command, 'QUIT'])
        with patch.object(client, 'connection') as connect, self.assertRaises(ValueError):
            with client.wifi_agent('fake', 'abc', bench=True):
                pass
        connect.assert_not_called()

    def test_normal_mode_preview_only(self):
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        self.replies('{"applied":false}')
        handler = gateway['Gateway'](self.agent, 20)
        msg = dict(id='0'*32, op='drive', vx=0.01, vy=0, wz=0, ts_ms=time.time_ns()//1000000)
        self.assertFalse(handler.command(json.dumps(msg))['ok'])
        self.assertEqual(self.commands(), [])
        msg.update(id='1'*32, preview=True)
        self.assertTrue(handler.command(json.dumps(msg))['ok'])
        self.assertEqual(self.commands(), ['DRIVE 0.01 0 0'])

    def test_wheel_rate_limit_matches_robot(self):
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        ok = '{"applied":true,"status":0,"error":null}'
        self.replies(ok, ok)
        handler = gateway['Gateway'](self.agent, 20, bench=True)
        ids = iter(f'{n:032x}' for n in range(1, 100))

        def command(**fields):
            return handler.command(json.dumps(dict(id=next(ids), ts_ms=time.time_ns()//1000000, **fields)))

        self.assertTrue(command(op='wheels', rad_s=[4, -4, 4, -4])['ok'])
        self.assertTrue(command(op='drive', vx=.1, vy=.05, wz=.25)['ok'])
        for bad in (dict(op='wheels', rad_s=[4.01, 0, 0, 0]), dict(op='wheels', rad_s=[0, 0, 0, -8]),
                    dict(op='drive', vx=.15, vy=.15, wz=0), dict(op='drive', vx=.15, vy=0, wz=.4, preview=True)):
            self.assertFalse(command(**bad)['ok'], bad)
        self.assertEqual(self.commands(), ['OUTPUT WHEELS 4 -4 4 -4', 'OUTPUT DRIVE 0.1 0.05 0.25'])

    def test_gimbal_and_blaster_commands(self):
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        ok = '{"applied":true,"status":0,"error":null}'
        ids = iter(f'{n:032x}' for n in range(1, 100))

        def command(handler, op, age_ms=0, **fields):
            msg = dict(id=next(ids), op=op, ts_ms=time.time_ns()//1000000 - age_ms, **fields)
            return handler.command(json.dumps(msg))

        # Without --gimbal and --blaster only the barrel LED reaches the robot.
        self.replies(ok)
        plain = gateway['Gateway'](self.agent, 20)
        self.assertFalse(command(plain, 'gimbal', yaw=10, pitch=0)['ok'])
        self.assertFalse(command(plain, 'gimbal_stop')['ok'])
        self.assertFalse(command(plain, 'fire', kind='ir')['ok'])
        self.assertTrue(command(plain, 'blaster_led', brightness=128)['ok'])
        self.assertEqual(self.commands(), ['BLASTER LED 128 on'])

        self.replies(*[ok] * 5)
        armed = gateway['Gateway'](self.agent, 20, gimbal=True, blaster='ir')
        self.assertTrue(command(armed, 'gimbal', yaw=30, pitch=-12.5)['ok'])
        self.assertTrue(command(armed, 'gimbal_stop')['ok'])
        self.assertTrue(command(armed, 'fire', kind='ir', count=2)['ok'])
        self.assertTrue(command(armed, 'blaster_led', brightness=0, effect='off')['ok'])
        for bad in (dict(op='gimbal', yaw=181, pitch=0), dict(op='gimbal', yaw=float('nan'), pitch=0),
                    dict(op='gimbal', yaw=1, pitch=0, age_ms=400), dict(op='fire', kind='gel'),
                    dict(op='fire', kind='ir', count=6), dict(op='fire', kind='ir', age_ms=400),
                    dict(op='blaster_led', brightness=256), dict(op='blaster_led', brightness=1, effect='flash')):
            with self.subTest(bad=bad):
                self.assertFalse(command(armed, **bad)['ok'])
        self.assertEqual(self.commands(), ['GIMBAL SPEED 30 -12.5', 'GIMBAL STOP', 'BLASTER FIRE ir 2',
                                           'BLASTER LED 0 off'])

        # A robot-side rejection or a missing acknowledgement is reported, never retried.
        self.replies('{"applied":false,"status":-3,"error":"shot sent but not acknowledged"}')
        gel = gateway['Gateway'](self.agent, 20, blaster='gel')
        reply = command(gel, 'fire', kind='gel')
        self.assertFalse(reply['ok'])
        self.assertIn('not acknowledged', reply['error'])
        self.assertEqual(self.commands(), ['BLASTER FIRE gel 1'])

    def test_gimbal_and_blaster_flags(self):
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        main = gateway['main']
        for flags in (['--sensors', '--gimbal'], ['--sensors', '--blaster', 'gel', '--ros2'],
                      ['--sensors', '--gimbal', '--blaster', 'ir', '--camera', '10']):
            with self.subTest(flags=flags), patch('sys.argv', ['gateway', 'fake', *flags]), \
                    patch('zenoh.open', return_value=nullcontext()), \
                    patch.object(client, 'ros_bridge', return_value=nullcontext()), \
                    patch.object(client, 'wifi_agent', return_value=nullcontext()), \
                    patch.dict(main.__globals__, {'run': Mock()}):
                main()
                args = main.__globals__['run'].call_args.args[0]
                self.assertEqual((args.gimbal, args.blaster),
                                 ('--gimbal' in flags, flags[flags.index('--blaster')+1] if '--blaster' in flags else None))
        for flags in (['--gimbal'], ['--blaster', 'ir'], ['--blaster', 'water', '--sensors'],
                      ['--sensors', '--gimbal', '--router', 'tcp/127.0.0.1:7447'],
                      ['--sensors', '--blaster', 'ir', '--prefix', 'other']):
            with self.subTest(flags=flags), patch('sys.argv', ['gateway', 'fake', *flags]), \
                    redirect_stderr(StringIO()), patch('zenoh.open') as opened, self.assertRaises(SystemExit):
                main()
            opened.assert_not_called()

    def test_ir_hit_rows(self):
        self.replies(json.dumps([['ir_hit', 7, 123, 23, '230504'], ['impact', 8, 124, 2, '230000']]))
        done = threading.Event()
        rows = []
        for row in self.agent.frames(done):
            rows.append(row)
            if len(rows) == 2:
                done.set()
        self.assertEqual(rows, [['ir_hit', 7, 123, 23, '230504'], ['impact', 8, 124, 2, '230000']])

    def test_gimbal_and_blaster_startup(self):
        gateway = runpy.run_path(str(Path(__file__).resolve().parents[3] / 'tools/s1-zenoh-gateway'))
        args = Mock(sensors=True, bench=False, gimbal=True, blaster='ir')
        self.replies('OK', '{"applied":false,"status":-3,"error":"free mode not acknowledged"}')
        with self.assertRaises(RuntimeError):
            gateway['run'](args, Mock(), self.agent)
        self.assertEqual(self.commands(), ['SENSORS', 'GIMBAL ENABLE'])
        args.gimbal = False
        self.replies('OK', '{"applied":false,"status":-6}')
        with self.assertRaises(RuntimeError):
            gateway['run'](args, Mock(), self.agent)
        self.assertEqual(self.commands(), ['SENSORS', 'BLASTER ARM ir'])


if __name__ == '__main__':
    unittest.main()
